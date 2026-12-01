#!/usr/bin/env python3
"""
rdp-smart-display — Smart Virtual Display + Touchpad-Wake Privacy Daemon (GNOME Wayland)

Behavior:
- On Moonlight/Sunshine connect (`START W H FPS`):
  - Creates a native GNOME Mutter virtual monitor (`Meta-0`) via
    `org.gnome.Mutter.ScreenCast.RecordVirtual` + PipeWire at the EXACT
    resolution & FPS requested by the remote PC (e.g. 2560x1440@120).
  - Mutter automatically disables the physical laptop display (`eDP-1`) and
    switches the entire desktop to `Meta-0`; backlight is also powered off.
  - Note: on the very first run with `capture = portal` before Sunshine saves
    `~/.config/sunshine/portal_token`, waits until the 1-time Share dialog is
    accepted before blanking `eDP-1`, then immediately switches to `Meta-0`.
- When you touch the laptop's physical TOUCHPAD (`WAKE_LOCAL`):
  - Immediately destroys `Meta-0` so Mutter lights up `eDP-1` (1920x1080@144Hz)
    and restores the laptop backlight so you can use the laptop screen directly.
- When you click/move/type from the REMOTE PC (`FOCUS_REMOTE`):
  - Immediately recreates `Meta-0` at the remote PC's EXACT resolution & FPS
    and turns `eDP-1` + backlight OFF again!
- On disconnect (`STOP`):
  - Destroys `Meta-0`, restores `eDP-1` + backlight, and locks the laptop session.
- Also monitors active GNOME RDP connections (TCP :3389 / :3390): darkens laptop
  backlight while RDP is connected, wakes on touchpad touch, re-dims after 15s idle.
"""
import glob
import os
import socket
import subprocess
import sys
import threading
import time

SOCK_PATH = f"/run/user/{os.getuid()}/rdp-smart-display.sock"
LOG_FILE = "/tmp/rdp-smart-display.log"
PORTAL_TOKEN = os.path.expanduser("~/.config/sunshine/portal_token")


def log(msg: str):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    sys.stderr.write(line)
    sys.stderr.flush()


def get_backlight_dir():
    for bd in sorted(glob.glob("/sys/class/backlight/*")):
        return bd
    return None


def read_int(path: str, default: int = -1) -> int:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return default


def sudo_write(path: str, val: str):
    if not os.path.exists(path):
        return
    subprocess.run(
        ["sudo", "-n", "tee", path],
        input=f"{val}\n",
        text=True,
        capture_output=True,
        timeout=3,
    )


def has_active_rdp_tcp() -> bool:
    """Checks /proc/net/tcp and /proc/net/tcp6 for ESTABLISHED connections on local port 3389 or 3390."""
    # 3389 = 0x0D3D, 3390 = 0x0D3E; state 01 = ESTABLISHED
    ports = {":0D3D", ":0D3E"}
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path, "r", encoding="utf-8") as f:
                next(f, None)
                for line in f:
                    cols = line.split()
                    if len(cols) >= 4 and cols[3] == "01":
                        local = cols[1]
                        if any(local.endswith(p) for p in ports):
                            return True
        except OSError:
            pass
    return False


class SmartDisplayDaemon:
    def __init__(self):
        self.lock = threading.RLock()
        self.sunshine_active = False
        self.mode = "idle"  # idle | remote | local
        self.req_w = 2560
        self.req_h = 1440
        self.req_fps = 120
        self.saved_br = -1
        self.last_touchpad_ts = 0.0
        self.last_switch_ts = 0.0

        # Active Mutter RecordVirtual session + gstreamer consumer
        self._sc_sess = None
        self._gst = None

        # Native RDP (mstsc.exe :3389/:3390) backlight privacy state
        self._rdp_dimmed = False
        self._rdp_touchpad_until = 0.0

    def _save_backlight(self):
        bd = get_backlight_dir()
        if not bd:
            return
        cur = read_int(os.path.join(bd, "brightness"), -1)
        mx = read_int(os.path.join(bd, "max_brightness"), 65535)
        if cur > 0:
            self.saved_br = cur
        elif self.saved_br <= 0:
            self.saved_br = mx

    def _backlight_off(self):
        bd = get_backlight_dir()
        if not bd:
            return
        self._save_backlight()
        sudo_write(os.path.join(bd, "brightness"), "0")
        sudo_write(os.path.join(bd, "bl_power"), "4")

    def _backlight_on(self):
        bd = get_backlight_dir()
        if not bd:
            return
        mx = read_int(os.path.join(bd, "max_brightness"), 65535)
        br = self.saved_br if self.saved_br > 0 else mx
        sudo_write(os.path.join(bd, "bl_power"), "0")
        sudo_write(os.path.join(bd, "brightness"), str(br))

    def _ensure_abnt2(self):
        try:
            subprocess.run(
                ["gsettings", "set", "org.gnome.desktop.input-sources", "sources", "[('xkb', 'br')]"],
                capture_output=True, timeout=2,
            )
        except Exception:
            pass

    def _stop_virtual_monitor(self):
        if self._gst is not None:
            try:
                self._gst.terminate()
                self._gst.wait(timeout=2)
            except Exception:
                try:
                    self._gst.kill()
                except Exception:
                    pass
            self._gst = None
        if self._sc_sess is not None:
            try:
                from gi.repository import Gio
                self._sc_sess.call_sync("Stop", None, Gio.DBusCallFlags.NONE, 2000, None)
            except Exception:
                pass
            self._sc_sess = None

    def _start_virtual_monitor(self, w: int, h: int, fps: int) -> bool:
        self._stop_virtual_monitor()
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sc = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.ScreenCast", "/org/gnome/Mutter/ScreenCast",
                "org.gnome.Mutter.ScreenCast", None,
            )
            sess_path = sc.call_sync(
                "CreateSession", GLib.Variant("(a{sv})", ({},)),
                Gio.DBusCallFlags.NONE, 2500, None,
            ).unpack()[0]
            sess = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.ScreenCast", sess_path,
                "org.gnome.Mutter.ScreenCast.Session", None,
            )
            stream_path = sess.call_sync(
                "RecordVirtual",
                GLib.Variant("(a{sv})", ({
                    "cursor-mode": GLib.Variant("u", 1),
                    "is-platform": GLib.Variant("b", False),
                },)),
                Gio.DBusCallFlags.NONE, 2500, None,
            ).unpack()[0]

            node_id = [None]
            stream = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.ScreenCast", stream_path,
                "org.gnome.Mutter.ScreenCast.Stream", None,
            )

            def _on_sig(_p, _s, sig, params):
                if sig == "PipeWireStreamAdded":
                    node_id[0] = params.unpack()[0]

            stream.connect("g-signal", _on_sig)
            sess.call_sync("Start", None, Gio.DBusCallFlags.NONE, 2500, None)

            ctx = GLib.MainContext.default()
            t0 = time.monotonic()
            while node_id[0] is None and (time.monotonic() - t0) < 2.5:
                ctx.iteration(False)
                time.sleep(0.02)

            if node_id[0] is None:
                log("Timed out waiting for PipeWireStreamAdded")
                try:
                    sess.call_sync("Stop", None, Gio.DBusCallFlags.NONE, 2000, None)
                except Exception:
                    pass
                return False

            w = max(800, min(7680, int(w)))
            h = max(600, min(4320, int(h)))
            fps = max(30, min(240, int(fps)))
            caps = f"video/x-raw,width={w},height={h},framerate=0/1,max-framerate={fps}/1"
            gst = subprocess.Popen(
                [
                    "gst-launch-1.0", "-q",
                    "pipewiresrc", f"path={node_id[0]}",
                    "!", caps,
                    "!", "fakesink", "sync=false", "silent=true",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._sc_sess = sess
            self._gst = gst
            time.sleep(0.55)
            log(f"Virtual monitor Meta-0 ACTIVE at {w}x{h}@{fps}Hz (node={node_id[0]}, eDP-1 OFF)")
            return True
        except Exception as e:
            log(f"Failed creating Meta-0: {e}")
            self._stop_virtual_monitor()
            return False

    def _wait_portal_token_then_engage(self):
        """First-time helper: waits until Sunshine saves portal_token, then switches to Meta-0."""
        log("First-time portal authorization pending: keeping eDP-1 visible until portal_token is saved...")
        for _ in range(120):
            if not self.sunshine_active:
                return
            if os.path.exists(PORTAL_TOKEN):
                log("portal_token detected! Engaging Meta-0 virtual display now.")
                with self.lock:
                    if self.sunshine_active and self.mode != "remote":
                        if self._start_virtual_monitor(self.req_w, self.req_h, self.req_fps):
                            self._backlight_off()
                            self.mode = "remote"
                            self.last_switch_ts = time.monotonic()
                return
            time.sleep(0.5)

    def handle_start(self, w: int, h: int, fps: int):
        with self.lock:
            self.req_w, self.req_h, self.req_fps = w, h, fps
            self.sunshine_active = True
            self._save_backlight()
            self._ensure_abnt2()
            log(f"START Sunshine session: {w}x{h}@{fps}")
            if not os.path.exists(PORTAL_TOKEN):
                self.mode = "local"
                threading.Thread(target=self._wait_portal_token_then_engage, daemon=True).start()
                return "OK_WAIT_PORTAL"
            if self._start_virtual_monitor(w, h, fps):
                self._backlight_off()
                self.mode = "remote"
                self.last_switch_ts = time.monotonic()
                return "OK_META0"
            self._backlight_off()
            self.mode = "remote"
            return "OK_FALLBACK"

    def handle_wake_local(self):
        now = time.monotonic()
        with self.lock:
            self.last_touchpad_ts = now
            # Case 1: Sunshine/Moonlight active and currently in remote (Meta-0 / dark) mode
            if self.sunshine_active and self.mode == "remote":
                if now - self.last_switch_ts < 0.8:
                    return "COOLDOWN"
                log("TOUCHPAD detected! Turning laptop screen ON (eDP-1 1080p@144Hz)")
                self.mode = "local"
                self.last_switch_ts = now
                self._stop_virtual_monitor()
                self._backlight_on()
                return "WOKE_LOCAL"
            # Case 2: Native Windows RDP (3389/3390) dimmed laptop screen
            if self._rdp_dimmed:
                log("TOUCHPAD detected during RDP! Turning laptop screen ON for 20s")
                self._rdp_dimmed = False
                self._rdp_touchpad_until = now + 20.0
                self._backlight_on()
                return "WOKE_RDP"
            if self._rdp_touchpad_until > now:
                self._rdp_touchpad_until = now + 20.0
            return "NOOP"

    def handle_focus_remote(self):
        now = time.monotonic()
        with self.lock:
            if not self.sunshine_active or self.mode != "local":
                return "NOOP"
            # Wait 0.8s after last touchpad touch so hand lifting doesn't bounce
            if now - self.last_touchpad_ts < 0.8:
                return "TOUCHPAD_RECENT"
            if now - self.last_switch_ts < 1.0:
                return "COOLDOWN"
            if not os.path.exists(PORTAL_TOKEN):
                return "WAIT_PORTAL"
            log(f"REMOTE PC input detected! Turning laptop OFF and restoring {self.req_w}x{self.req_h}@{self.req_fps}Hz")
            if self._start_virtual_monitor(self.req_w, self.req_h, self.req_fps):
                self._backlight_off()
                self.mode = "remote"
                self.last_switch_ts = now
                return "BACK_TO_REMOTE"
            return "ERR"

    def handle_stop(self, lock_screen: bool = True):
        with self.lock:
            log(f"STOP Sunshine session (lock={lock_screen})")
            self.sunshine_active = False
            self.mode = "idle"
            self._stop_virtual_monitor()
            self._backlight_on()
            if lock_screen:
                subprocess.run(["loginctl", "lock-session"], capture_output=True, timeout=3)
            return "STOPPED"

    def rdp_tcp_monitor_loop(self):
        """Also handles backlight privacy for native GNOME RDP (mstsc.exe :3389/:3390)."""
        was_rdp = False
        while True:
            time.sleep(2.0)
            try:
                is_rdp = has_active_rdp_tcp()
                now = time.monotonic()
                with self.lock:
                    if self.sunshine_active:
                        was_rdp = is_rdp
                        continue
                    if is_rdp:
                        if not was_rdp:
                            log("Native RDP (:3389/:3390) connected -> darkening laptop screen")
                            self._save_backlight()
                            self._backlight_off()
                            self._rdp_dimmed = True
                            self._rdp_touchpad_until = 0.0
                        elif not self._rdp_dimmed and now >= self._rdp_touchpad_until:
                            log("Touchpad idle 20s during RDP -> re-darkening laptop screen")
                            self._backlight_off()
                            self._rdp_dimmed = True
                    elif was_rdp:
                        log("Native RDP (:3389/:3390) disconnected -> restoring laptop screen")
                        self._rdp_dimmed = False
                        self._backlight_on()
                    was_rdp = is_rdp
            except Exception as e:
                log(f"RDP monitor err: {e}")

    def serve(self):
        os.makedirs(os.path.dirname(SOCK_PATH), exist_ok=True)
        if os.path.exists(SOCK_PATH):
            os.unlink(SOCK_PATH)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCK_PATH)
        os.chmod(SOCK_PATH, 0o666)
        srv.listen(16)

        threading.Thread(target=self.rdp_tcp_monitor_loop, daemon=True).start()
        log(f"rdp-smart-display listening on {SOCK_PATH}")

        while True:
            conn, _ = srv.accept()
            try:
                raw = conn.recv(512).decode("utf-8", errors="ignore").strip()
                parts = raw.split()
                if not parts:
                    resp = "EMPTY"
                elif parts[0] == "START":
                    w = int(parts[1]) if len(parts) > 1 else 2560
                    h = int(parts[2]) if len(parts) > 2 else 1440
                    fps = int(parts[3]) if len(parts) > 3 else 120
                    resp = self.handle_start(w, h, fps)
                elif parts[0] == "WAKE_LOCAL":
                    resp = self.handle_wake_local()
                elif parts[0] == "FOCUS_REMOTE":
                    resp = self.handle_focus_remote()
                elif parts[0] == "STOP":
                    lock = "--no-lock" not in parts
                    resp = self.handle_stop(lock_screen=lock)
                elif parts[0] == "STATUS":
                    resp = f"sunshine={self.sunshine_active} mode={self.mode} res={self.req_w}x{self.req_h}@{self.req_fps} rdp_dim={self._rdp_dimmed}"
                else:
                    resp = f"UNKNOWN:{raw}"
                conn.sendall((resp + "\n").encode("utf-8"))
            except Exception as e:
                log(f"Socket handler err: {e}")
            finally:
                conn.close()


if __name__ == "__main__":
    SmartDisplayDaemon().serve()
