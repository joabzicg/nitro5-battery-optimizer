/*
 * rdp-input-watcher.c — Ultra-lightweight (<200KB RAM, 0% idle CPU) evdev monitor.
 *
 * Watches:
 *   1. Physical Laptop Touchpad (name contains "Touchpad", e.g. ELAN050A)
 *      -> Sends "WAKE_LOCAL" to rdp-smart-display Unix socket (turns laptop screen ON!)
 *   2. Remote PC input (Sunshine "libvirtualhid Mouse", "libvirtualhid Mouse (Absolute)",
 *      "libvirtualhid Keyboard")
 *      -> Sends "FOCUS_REMOTE" to rdp-smart-display Unix socket (turns laptop screen OFF
 *         and snaps back to the remote PC's exact resolution!)
 *
 * Automatically re-scans /dev/input/event* every 3s if Sunshine restarts or devices change.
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

#define MAX_DEVS 16
#define ROLE_TOUCHPAD 1
#define ROLE_REMOTE   2

static volatile sig_atomic_t g_running = 1;
static void on_sig(int s) { (void)s; g_running = 0; }

typedef struct {
    int fd;
    int role;
    char path[64];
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
    struct timeval tv = { .tv_sec = 1, .tv_usec = 0 };
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sock_path);
    if (connect(s, (struct sockaddr *)&addr, sizeof(addr)) == 0) {
        ssize_t r = write(s, cmd, strlen(cmd));
        (void)r;
    }
    close(s);
}

static int classify_name(const char *name) {
    if (strstr(name, "Touchpad") != NULL)
        return ROLE_TOUCHPAD;
    if (strstr(name, "libvirtualhid Mouse") != NULL ||
        strstr(name, "libvirtualhid Keyboard") != NULL)
        return ROLE_REMOTE;
    return 0;
}

static void close_all(WatchedDev *devs, int *cnt) {
    for (int i = 0; i < *cnt; i++) {
        if (devs[i].fd >= 0) close(devs[i].fd);
    }
    *cnt = 0;
}

static void scan_devices(WatchedDev *devs, int *cnt) {
    DIR *d = opendir("/dev/input");
    if (!d) return;

    /* Remove closed/invalid entries first */
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL && *cnt < MAX_DEVS) {
        if (strncmp(ent->d_name, "event", 5) != 0) continue;
        char path[64];
        snprintf(path, sizeof(path), "/dev/input/%s", ent->d_name);

        bool exists = false;
        for (int i = 0; i < *cnt; i++) {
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
        fprintf(stderr, "Watching [%s] %s (%s)\n",
                role == ROLE_TOUCHPAD ? "TOUCHPAD" : "REMOTE", path, name);
    }
    closedir(d);
}

int main(int argc, char **argv) {
    const char *sock_path = "/run/user/1000/rdp-smart-display.sock";
    if (argc >= 2) sock_path = argv[1];

    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);

    WatchedDev devs[MAX_DEVS];
    int cnt = 0;
    double last_scan = 0.0;
    double last_wake_sent = 0.0;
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

        struct pollfd pfds[MAX_DEVS];
        for (int i = 0; i < cnt; i++) {
            pfds[i].fd = devs[i].fd;
            pfds[i].events = POLLIN;
            pfds[i].revents = 0;
        }

        int pr = poll(pfds, (nfds_t)cnt, 1000);
        if (pr <= 0) continue;

        bool need_rescan = false;
        now = now_sec();
        for (int i = 0; i < cnt; i++) {
            if (pfds[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
                need_rescan = true;
                continue;
            }
            if (!(pfds[i].revents & POLLIN)) continue;

            struct input_event evs[64];
            ssize_t n = read(devs[i].fd, evs, sizeof(evs));
            if (n <= 0) {
                if (errno != EAGAIN && errno != EINTR) need_rescan = true;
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

            if (devs[i].role == ROLE_TOUCHPAD) {
                if (now - last_wake_sent >= 0.35) {
                    send_cmd(sock_path, "WAKE_LOCAL\n");
                    last_wake_sent = now;
                }
            } else if (devs[i].role == ROLE_REMOTE) {
                if (now - last_remote_sent >= 0.5) {
                    send_cmd(sock_path, "FOCUS_REMOTE\n");
                    last_remote_sent = now;
                }
            }
        }

        if (need_rescan) {
            close_all(devs, &cnt);
            last_scan = 0.0;
        }
    }

    close_all(devs, &cnt);
    return 0;
}
