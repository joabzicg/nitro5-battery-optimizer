/*
 * win11-mouse-epp.c — Exact Windows 10/11 Enhance Pointer Precision (win32k)
 * SmoothMouseXCurve / SmoothMouseYCurve userspace evdev -> uinput engine.
 *
 * - Exclusively grabs the physical USB mouse (e.g. AJAZZ/NACODEX NJ08 1000Hz)
 * - Uses the exact 5-point 16.16 fixed-point curves extracted from Windows 11 NTUSER.DAT
 * - Smooth 6ms velocity estimator prevents 1000Hz single-count quantization jitter
 * - Subpixel remainder accumulation preserves every micro-movement
 * - Pair with GNOME accel-profile='flat', speed=0.0 for 1:1 identity passthrough
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t g_running = 1;

static void on_signal(int sig) {
    (void)sig;
    g_running = 0;
}

/* Exact curves decoded from user's Windows 11 NTUSER.DAT (16.16 fixed-point) */
static const double WIN_X[5] = {
    0.000000,
    0.430008,  /* 0x00006E15 / 65536 */
    1.250000,  /* 0x00014000 / 65536 */
    3.860001,  /* 0x0003DC29 / 65536 */
    40.000000, /* 0x00280000 / 65536 */
};

static const double WIN_Y[5] = {
    0.000000,
    1.070267,  /* 0x000111FD / 65536 */
    4.140625,  /* 0x00042400 / 65536 */
    18.984375, /* 0x0012FC00 / 65536 */
    443.750000,/* 0x01BBC000 / 65536 */
};

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

/* Piecewise-linear interpolation of SmoothMouseXCurve -> SmoothMouseYCurve */
static double eval_win_curve(double x) {
    if (x <= 0.0)
        return 0.0;
    for (int i = 0; i < 4; i++) {
        if (x <= WIN_X[i + 1]) {
            double dx = WIN_X[i + 1] - WIN_X[i];
            if (dx <= 0.0)
                return WIN_Y[i];
            double slope = (WIN_Y[i + 1] - WIN_Y[i]) / dx;
            return WIN_Y[i] + slope * (x - WIN_X[i]);
        }
    }
    /* Linear extrapolation beyond P4 using last segment slope */
    double slope = (WIN_Y[4] - WIN_Y[3]) / (WIN_X[4] - WIN_X[3]);
    return WIN_Y[4] + slope * (x - WIN_X[4]);
}

/*
 * Exact Windows 10/11 win32k EPP gain:
 *   x = counts_per_frame_60hz / 3.5 = (counts_per_sec / 60.0) / 3.5
 *   gain = (Y(x) / x) * (display_dpi / (150.0 * 3.5)) * sens_mult
 */
static double win11_epp_gain(double counts_per_sec, double display_dpi, double sens_mult) {
    const double scale = (display_dpi / (150.0 * 3.5)) * sens_mult;
    if (counts_per_sec <= 1e-6) {
        return (WIN_Y[1] / WIN_X[1]) * scale;
    }
    double x = counts_per_sec / (60.0 * 3.5);
    double y = eval_win_curve(x);
    return (y / x) * scale;
}

static int create_uinput_mouse(const char *name) {
    int ufd = open("/dev/uinput", O_WRONLY | O_NONBLOCK);
    if (ufd < 0) {
        perror("open /dev/uinput");
        return -1;
    }

    ioctl(ufd, UI_SET_EVBIT, EV_KEY);
    ioctl(ufd, UI_SET_EVBIT, EV_REL);
    ioctl(ufd, UI_SET_EVBIT, EV_SYN);

    for (int b = BTN_LEFT; b <= BTN_TASK; b++) {
        ioctl(ufd, UI_SET_KEYBIT, b);
    }
    ioctl(ufd, UI_SET_RELBIT, REL_X);
    ioctl(ufd, UI_SET_RELBIT, REL_Y);
    ioctl(ufd, UI_SET_RELBIT, REL_WHEEL);
    ioctl(ufd, UI_SET_RELBIT, REL_HWHEEL);
    ioctl(ufd, UI_SET_RELBIT, REL_WHEEL_HI_RES);
    ioctl(ufd, UI_SET_RELBIT, REL_HWHEEL_HI_RES);

    struct uinput_setup usetup;
    memset(&usetup, 0, sizeof(usetup));
    usetup.id.bustype = BUS_VIRTUAL;
    usetup.id.vendor = 0x1234;
    usetup.id.product = 0x5678;
    usetup.id.version = 1;
    snprintf(usetup.name, UINPUT_MAX_NAME_SIZE, "%s", name);

    if (ioctl(ufd, UI_DEV_SETUP, &usetup) < 0 || ioctl(ufd, UI_DEV_CREATE) < 0) {
        perror("uinput setup/create");
        close(ufd);
        return -1;
    }
    return ufd;
}

static void emit(int ufd, uint16_t type, uint16_t code, int32_t val) {
    struct input_event ev;
    memset(&ev, 0, sizeof(ev));
    ev.type = type;
    ev.code = code;
    ev.value = val;
    (void)write(ufd, &ev, sizeof(ev));
}

static int find_mouse_device(const char *pattern, char *out_path, size_t out_len) {
    glob_t g;
    memset(&g, 0, sizeof(g));
    if (glob(pattern, 0, NULL, &g) == 0 && g.gl_pathc > 0) {
        snprintf(out_path, out_len, "%s", g.gl_pathv[0]);
        globfree(&g);
        return 0;
    }
    globfree(&g);
    return -1;
}

int main(int argc, char **argv) {
    const char *pattern = "/dev/input/by-id/*NACODEX*event-mouse";
    double display_dpi = 120.0; /* 125% scaling on 15.6" 1080p Nitro 5 in Windows 11 */
    double sens_mult = 1.0;     /* MouseSensitivity=10 (6/11) */
    double tau_sec = 0.008;     /* 8ms smoothing window for clean 1000Hz velocity */
    /* Output device name; the Moonlight instance keeps "libvirtualhid Mouse" in it so
       rdp-input-watcher still treats its movement as remote (host PC) input */
    const char *out_name = "Win11 EPP Mouse (AJAZZ NJ08)";

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--pattern") == 0 && i + 1 < argc) {
            pattern = argv[++i];
        } else if (strcmp(argv[i], "--dpi") == 0 && i + 1 < argc) {
            display_dpi = atof(argv[++i]);
        } else if (strcmp(argv[i], "--sens") == 0 && i + 1 < argc) {
            sens_mult = atof(argv[++i]);
        } else if (strcmp(argv[i], "--tau-ms") == 0 && i + 1 < argc) {
            tau_sec = atof(argv[++i]) * 1e-3;
        } else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) {
            out_name = argv[++i];
        }
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    int ufd = create_uinput_mouse(out_name);
    if (ufd < 0)
        return 1;

    fprintf(stderr, "win11-mouse-epp started (dpi=%.1f, sens=%.2f, tau=%.1fms, pattern=%s)\n",
            display_dpi, sens_mult, tau_sec * 1000.0, pattern);

    while (g_running) {
        char dev_path[512];
        if (find_mouse_device(pattern, dev_path, sizeof(dev_path)) != 0) {
            usleep(500000);
            continue;
        }

        int fd = open(dev_path, O_RDONLY | O_NONBLOCK);
        if (fd < 0) {
            usleep(500000);
            continue;
        }

        if (ioctl(fd, EVIOCGRAB, 1) < 0) {
            perror("EVIOCGRAB");
            close(fd);
            usleep(500000);
            continue;
        }

        fprintf(stderr, "Grabbed physical mouse: %s\n", dev_path);

        double rem_x = 0.0, rem_y = 0.0;
        double vel_ema = 0.0;
        double last_move_t = now_sec();
        int32_t acc_dx = 0, acc_dy = 0;
        bool has_non_move = false;

        struct pollfd pfd = { .fd = fd, .events = POLLIN };

        while (g_running) {
            int pr = poll(&pfd, 1, 250);
            if (pr < 0) {
                if (errno == EINTR)
                    continue;
                break;
            }
            if (pr == 0) {
                /* Idle decay so next movement starts crisp from rest */
                double now = now_sec();
                if (now - last_move_t > 0.05) {
                    vel_ema = 0.0;
                }
                continue;
            }
            if (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)) {
                fprintf(stderr, "Mouse disconnected, waiting for reconnect...\n");
                break;
            }

            struct input_event evs[64];
            ssize_t n = read(fd, evs, sizeof(evs));
            if (n <= 0) {
                if (errno == EAGAIN || errno == EINTR)
                    continue;
                break;
            }

            size_t count = (size_t)n / sizeof(struct input_event);
            for (size_t i = 0; i < count; i++) {
                const struct input_event *e = &evs[i];
                if (e->type == EV_REL && e->code == REL_X) {
                    acc_dx += e->value;
                } else if (e->type == EV_REL && e->code == REL_Y) {
                    acc_dy += e->value;
                } else if (e->type == EV_SYN && e->code == SYN_REPORT) {
                    bool emitted = has_non_move;
                    if (acc_dx != 0 || acc_dy != 0) {
                        double t = now_sec();
                        double dt = t - last_move_t;
                        last_move_t = t;

                        /* Clamp dt for idle wakeups / burst packets */
                        if (dt > 0.05) {
                            vel_ema = 0.0;
                            dt = 0.008;
                        } else if (dt < 0.0005) {
                            dt = 0.0005;
                        }

                        /* Windows octagonal distance metric: max(|dx|,|dy|) + 0.5*min(|dx|,|dy|) */
                        double adx = fabs((double)acc_dx);
                        double ady = fabs((double)acc_dy);
                        double mag = (adx > ady) ? (adx + 0.5 * ady) : (ady + 0.5 * adx);
                        double inst_vel = mag / dt; /* counts per second */

                        /* Time-constant EMA so 1000Hz quantization never stutters */
                        double alpha = 1.0 - exp(-dt / tau_sec);
                        vel_ema = (vel_ema == 0.0) ? inst_vel : (vel_ema + alpha * (inst_vel - vel_ema));

                        double gain = win11_epp_gain(vel_ema, display_dpi, sens_mult);
                        rem_x += (double)acc_dx * gain;
                        rem_y += (double)acc_dy * gain;

                        int32_t out_x = (int32_t)trunc(rem_x);
                        int32_t out_y = (int32_t)trunc(rem_y);
                        rem_x -= (double)out_x;
                        rem_y -= (double)out_y;

                        if (out_x != 0) {
                            emit(ufd, EV_REL, REL_X, out_x);
                            emitted = true;
                        }
                        if (out_y != 0) {
                            emit(ufd, EV_REL, REL_Y, out_y);
                            emitted = true;
                        }
                        acc_dx = 0;
                        acc_dy = 0;
                    }
                    if (emitted) {
                        emit(ufd, EV_SYN, SYN_REPORT, 0);
                    }
                    has_non_move = false;
                } else if (e->type == EV_KEY || e->type == EV_REL) {
                    emit(ufd, e->type, e->code, e->value);
                    has_non_move = true;
                }
            }
        }

        ioctl(fd, EVIOCGRAB, 0);
        close(fd);
    }

    ioctl(ufd, UI_DEV_DESTROY);
    close(ufd);
    return 0;
}
