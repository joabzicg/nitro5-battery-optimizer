/*
 * rdp-input-watcher.c — Ultra-lightweight (<200KB RAM, 0% idle CPU) evdev monitor.
 *
 * Watches:
 *   1. Physical Laptop Touchpad ("Touchpad", e.g. ELAN050A)
 *      -> Sends "WAKE_LOCAL" to rdp-smart-display Unix socket (turns laptop screen ON!)
 *   2. Other physical laptop inputs (built-in keyboard, USB mouse)
 *      -> Sends "LOCAL_INPUT" (does NOT wake dark screen; tells daemon local input is active
 *         so remote-RDP IdleMonitor detection never mistakes laptop typing for remote input!)
 *   3. Remote PC Sunshine input ("libvirtualhid Mouse", "libvirtualhid Keyboard")
 *      -> Sends "FOCUS_REMOTE" (turns laptop screen OFF immediately!)
 *
 * Automatically re-scans /dev/input/event* every 3s for hotplugged/restarted devices.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define MAX_DEVS 24
#define ROLE_TOUCHPAD    1
#define ROLE_LOCAL_OTHER 2
#define ROLE_REMOTE      3

static volatile sig_atomic_t g_running = 1;
static void on_sig(int s) { (void)s; g_running = 0; }

typedef struct {
    int fd;
    int role;
    char path[300];
    char name[128];
} WatchedDev;

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void send_cmd(const char *sock_path, const char *cmd) {
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    if (s < 0) return;
    struct timeval tv = { .tv_sec = 0, .tv_usec = 300000 };
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sock_path);
    if (connect(s, (struct sockaddr *)&addr, sizeof(addr)) == 0) {
        ssize_t r = write(s, cmd, strlen(cmd));
        if (r > 0) {
            char buf[64];
            ssize_t rr = read(s, buf, sizeof(buf));
            (void)rr;
        }
    }
    close(s);
}

static int classify_name(const char *name) {
    if (strstr(name, "Touchpad") != NULL)
        return ROLE_TOUCHPAD;
    if (strstr(name, "libvirtualhid Mouse") != NULL ||
        strstr(name, "libvirtualhid Keyboard") != NULL)
        return ROLE_REMOTE;
    if (strstr(name, "AT Translated Set 2 keyboard") != NULL ||
        strstr(name, "Win11 EPP Mouse") != NULL ||
        strstr(name, "NACODEX") != NULL)
        return ROLE_LOCAL_OTHER;
    return 0;
}

static const char *role_str(int role) {
    if (role == ROLE_TOUCHPAD) return "TOUCHPAD";
    if (role == ROLE_REMOTE) return "REMOTE";
    return "LOCAL";
}

static void remove_dev(WatchedDev *devs, size_t *cnt, size_t idx) {
    if (idx >= *cnt) return;
    if (devs[idx].fd >= 0) close(devs[idx].fd);
    for (size_t j = idx; j + 1 < *cnt; j++) {
        devs[j] = devs[j + 1];
    }
    (*cnt)--;
}

static void close_all(WatchedDev *devs, size_t *cnt) {
    for (size_t i = 0; i < *cnt; i++) {
        if (devs[i].fd >= 0) close(devs[i].fd);
    }
    *cnt = 0;
}

static void scan_devices(WatchedDev *devs, size_t *cnt) {
    DIR *d = opendir("/dev/input");
    if (!d) return;

    struct dirent *ent;
    while ((ent = readdir(d)) != NULL && *cnt < MAX_DEVS) {
        if (strncmp(ent->d_name, "event", 5) != 0) continue;
        char path[300];
        int n = snprintf(path, sizeof(path), "/dev/input/%s", ent->d_name);
        if (n < 0 || (size_t)n >= sizeof(path)) continue;

        bool exists = false;
        for (size_t i = 0; i < *cnt; i++) {
            if (strcmp(devs[i].path, path) == 0) { exists = true; break; }
        }
        if (exists) continue;

        int fd = open(path, O_RDONLY | O_NONBLOCK);
        if (fd < 0) continue;

        char name[128] = {0};
        if (ioctl(fd, EVIOCGNAME(sizeof(name) - 1), name) < 0) {
            close(fd);
            continue;
        }
        int role = classify_name(name);
        if (role == 0) {
            close(fd);
            continue;
        }

        WatchedDev *w = &devs[(*cnt)++];
        w->fd = fd;
        w->role = role;
        snprintf(w->path, sizeof(w->path), "%s", path);
        snprintf(w->name, sizeof(w->name), "%s", name);
        fprintf(stderr, "Watching [%s] %s (%s)\n", role_str(role), path, name);
    }
    closedir(d);
}

int main(int argc, char **argv) {
    const char *sock_path = "/run/user/1000/rdp-smart-display.sock";
    if (argc >= 2) sock_path = argv[1];

    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    signal(SIGPIPE, SIG_IGN);

    WatchedDev devs[MAX_DEVS];
    size_t cnt = 0;
    double last_scan = 0.0;
    double last_wake_sent = 0.0;
    double last_local_sent = 0.0;
    double last_remote_sent = 0.0;

    while (g_running) {
        double now = now_sec();
        if (cnt == 0 || (now - last_scan) >= 3.0) {
            scan_devices(devs, &cnt);
            last_scan = now;
        }
        if (cnt == 0) {
            usleep(500000);
            continue;
        }

        size_t n_poll = cnt <= MAX_DEVS ? cnt : MAX_DEVS;
        struct pollfd pfds[MAX_DEVS];
        for (size_t i = 0; i < n_poll; i++) {
            pfds[i].fd = devs[i].fd;
            pfds[i].events = POLLIN;
            pfds[i].revents = 0;
        }

        int pr = poll(pfds, (nfds_t)n_poll, 1000);
        if (pr <= 0) continue;

        now = now_sec();
        for (size_t i = n_poll; i > 0; i--) {
            size_t idx = i - 1;
            if (pfds[idx].revents & (POLLERR | POLLHUP | POLLNVAL)) {
                fprintf(stderr, "Device closed: %s (%s)\n", devs[idx].path, devs[idx].name);
                remove_dev(devs, &cnt, idx);
                last_scan = 0.0;
                continue;
            }
            if (!(pfds[idx].revents & POLLIN)) continue;

            struct input_event evs[64];
            ssize_t n = read(devs[idx].fd, evs, sizeof(evs));
            if (n <= 0) {
                if (errno != EAGAIN && errno != EINTR) {
                    remove_dev(devs, &cnt, idx);
                    last_scan = 0.0;
                }
                continue;
            }

            bool meaningful = false;
            size_t count = (size_t)n / sizeof(struct input_event);
            for (size_t k = 0; k < count; k++) {
                if (evs[k].type == EV_ABS || evs[k].type == EV_REL || evs[k].type == EV_KEY) {
                    meaningful = true;
                    break;
                }
            }
            if (!meaningful) continue;

            if (devs[idx].role == ROLE_TOUCHPAD) {
                if (now - last_wake_sent >= 0.30) {
                    send_cmd(sock_path, "WAKE_LOCAL\n");
                    last_wake_sent = now;
                    last_local_sent = now;
                }
            } else if (devs[idx].role == ROLE_LOCAL_OTHER) {
                if (now - last_local_sent >= 0.30) {
                    send_cmd(sock_path, "LOCAL_INPUT\n");
                    last_local_sent = now;
                }
            } else if (devs[idx].role == ROLE_REMOTE) {
                if (now - last_remote_sent >= 0.45) {
                    send_cmd(sock_path, "FOCUS_REMOTE\n");
                    last_remote_sent = now;
                }
            }
        }
    }

    close_all(devs, &cnt);
    return 0;
}
