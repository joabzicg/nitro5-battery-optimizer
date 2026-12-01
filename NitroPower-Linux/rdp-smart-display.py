#!/usr/bin/env python3
"""
rdp-smart-display — Smart Virtual Display + Touchpad-Wake Privacy Daemon (GNOME Wayland)

1) Windows Native RDP (mstsc.exe -> port :3390 Desktop Sharing, screen-share-mode='extend'):
   - gnome-remote-desktop automatically creates a Mutter virtual monitor (`Meta-*`)
     at the EXACT resolution of the connecting host PC (e.g. 2560x1440, 3440x1440, 4K)
     with exact ABNT2 keyboard layout.
   - As soon as `:3390` connects and `Meta-*` appears:
     -> Disables laptop display `eDP-1` via `ApplyMonitorsConfig` (ONLY `Meta-*` active!)
        so all open windows jump to the host PC's exact resolution, and turns laptop
        backlight OFF (`brightness=0`, `bl_power=4`).
   - Touch the laptop's physical TOUCHPAD (`WAKE_LOCAL`):
     -> Immediately enables `eDP-1` (1920x1080@144Hz, primary) alongside `Meta-*`
        (crash-free: never omits active `Meta-*`!) and turns laptop backlight ON!
   - Click, move mouse, or type on the HOST PC (remote RDP):
     -> Detected within ~150ms via `org.gnome.Mutter.IdleMonitor.GetIdletime()` while no
        physical laptop input (`WAKE_LOCAL`/`LOCAL_INPUT`) occurred.
     -> Immediately disables `eDP-1` again (ONLY `Meta-*` at host PC's exact resolution!)
        and turns laptop backlight OFF!
   - On RDP disconnect:
     -> gnome-remote-desktop removes `Meta-*`, Mutter restores `eDP-1`, and backlight turns ON!

2) Sunshine + Moonlight (`START` / `STOP`):
   - Keeps `eDP-1` enabled (for zero-copy 120 FPS KMS VAAPI) while turning laptop
     backlight completely OFF (`brightness=0`, `bl_power=4`) and locking ABNT2 layout.
   - Touching the laptop TOUCHPAD (`WAKE_LOCAL`) turns laptop backlight ON immediately.
   - Clicking/moving/typing from Moonlight (`FOCUS_REMOTE`) turns laptop backlight OFF immediately.
   - Disconnect (`STOP`) restores backlight and locks the session.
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


def has_active_rdp_tcp() -> tuple[bool, bool]:
    """Returns (desktop_sharing_3390_active, remote_login_3389_active)."""
    # 3389 = 0x0D3D, 3390 = 0x0D3E; state 01 = ESTABLISHED
    has_3390 = False
    has_3389 = False
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path, "r", encoding="utf-8") as f:
                next(f, None)
                for line in f:
                    cols = line.split()
                    if len(cols) >= 4 and cols[3] == "01":
                        local = cols[1]
                        if local.endswith(":0D3E"):
                            has_3390 = True
                        elif local.endswith(":0D3D"):
                            has_3389 = True
        except OSError:
            pass
    return has_3390, has_3389


class SmartDisplayDaemon:
    def __init__(self):
        self.lock = threading.RLock()
        self.saved_br = -1
        self.last_local_input_ts = 0.0
        self.last_switch_ts = 0.0

        # Sunshine state
        self.sunshine_active = False
        self.sunshine_mode = "idle"  # idle | remote | local

        # Native RDP (:3390 / :3389) state
        self.rdp_active = False
        self.rdp_mode = "idle"  # idle | remote | local
        self.rdp_has_meta = False

        # Cached session D-Bus proxies (recreated lazily if GNOME Shell restarts)
        self._bus = None
        self._dc = None
        self._idle = None

    def _get_proxies(self):
        from gi.repository import Gio
        if self._bus is None:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        if self._dc is None:
            self._dc = Gio.DBusProxy.new_sync(
                self._bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.DisplayConfig",
                "/org/gnome/Mutter/DisplayConfig",
                "org.gnome.Mutter.DisplayConfig",
                None,
            )
        if self._idle is None:
            self._idle = Gio.DBusProxy.new_sync(
                self._bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.IdleMonitor",
                "/org/gnome/Mutter/IdleMonitor/Core",
                "org.gnome.Mutter.IdleMonitor",
                None,
            )
        return self._dc, self._idle

    def _reset_proxies(self):
        self._dc = None
        self._idle = None

    def _get_idle_ms(self) -> int:
        try:
            from gi.repository import Gio
            _, idle = self._get_proxies()
            return int(idle.call_sync("GetIdletime", None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0])
        except Exception:
            self._reset_proxies()
            return 999999

    def _get_display_state(self):
        try:
            from gi.repository import Gio
            dc, _ = self._get_proxies()
            return dc.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 2000, None).unpack()
        except Exception as e:
            self._reset_proxies()
            log(f"DisplayConfig GetCurrentState err: {e}")
            return None

    def _find_monitors(self, state):
        serial, monitors, logical, _props = state
        edp_mode = None
        edp_w = 1920
        metas = []
        for m in monitors:
            conn = m[0][0]
            modes = m[1]
            if not modes:
                continue
            cur = [md for md in modes if md[6].get("is-current")]
            pref = [md for md in modes if md[6].get("is-preferred")]
            best = cur[0] if cur else (pref[0] if pref else modes[0])
            if conn == "eDP-1":
                # Prefer 1920x1080@144 or preferred mode
                edp_mode = pref[0][0] if pref else best[0]
                edp_w = pref[0][1] if pref else best[1]
            elif conn.startswith("Meta-"):
                metas.append((conn, best[0], best[1], best[2]))
        active_conns = set()
        for l in logical:
            for c in l[5]:
                active_conns.add(c[0])
        return serial, edp_mode, edp_w, metas, active_conns

    def _apply_only_meta(self) -> bool:
        """Disables eDP-1 so ONLY the host PC's virtual monitor (Meta-*) is active."""
        from gi.repository import Gio, GLib
        state = self._get_display_state()
        if not state:
            return False
        serial, _edp_mode, _edp_w, metas, active_conns = self._find_monitors(state)
        if not metas:
            return False
        if "eDP-1" not in active_conns and all(m[0] in active_conns for m in metas):
            return True
        logical_cfg = []
        x = 0
        for idx, (conn, mode_id, w, _h) in enumerate(metas):
            logical_cfg.append((x, 0, 1.0, 0, idx == 0, [(conn, mode_id, {})]))
            x += int(w)
        try:
            dc, _ = self._get_proxies()
            dc.call_sync(
                "ApplyMonitorsConfig",
                GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, logical_cfg, {})),
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            log(f"Applied ONLY virtual monitor(s) {[f'{m[0]}({m[1]})' for m in metas]} — eDP-1 OFF")
            return True
        except Exception as e:
            log(f"ApplyMonitorsConfig(only_meta) err: {e}")
            return False

    def _apply_edp_and_meta(self) -> bool:
        """Turns eDP-1 ON as primary (1920x1080@144Hz) while keeping Meta-* alive (crash-free)."""
        from gi.repository import Gio, GLib
        state = self._get_display_state()
        if not state:
            return False
        serial, edp_mode, edp_w, metas, active_conns = self._find_monitors(state)
        if not edp_mode:
            return False
        if "eDP-1" in active_conns:
            return True
        logical_cfg = [(0, 0, 1.0, 0, True, [("eDP-1", edp_mode, {})])]
        x = int(edp_w)
        for conn, mode_id, w, _h in metas:
            logical_cfg.append((x, 0, 1.0, 0, False, [(conn, mode_id, {})]))
            x += int(w)
        try:
            dc, _ = self._get_proxies()
            dc.call_sync(
                "ApplyMonitorsConfig",
                GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, logical_cfg, {})),
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            log(f"Applied eDP-1({edp_mode}) PRIMARY + {[m[0] for m in metas]} — laptop screen ON")
            return True
        except Exception as e:
            log(f"ApplyMonitorsConfig(edp+meta) err: {e}")
            return False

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

    # --- Sunshine handlers ---
    def handle_start(self, w: int, h: int, fps: int):
        with self.lock:
            self.sunshine_active = True
            self.sunshine_mode = "remote"
            self.last_switch_ts = time.monotonic()
            self._save_backlight()
            self._ensure_abnt2()
            self._backlight_off()
            log(f"START Sunshine session ({w}x{h}@{fps}) -> laptop screen OFF, ABNT2 locked")
            return "OK"

    def handle_stop(self, lock_screen: bool = True):
        with self.lock:
            log(f"STOP Sunshine session (lock={lock_screen})")
            self.sunshine_active = False
            self.sunshine_mode = "idle"
            self._backlight_on()
            if lock_screen:
                subprocess.run(["loginctl", "lock-session"], capture_output=True, timeout=3)
            return "STOPPED"

    # --- Input event handlers ---
    def handle_local_input(self):
        with self.lock:
            self.last_local_input_ts = time.monotonic()
            return "OK"

    def handle_wake_local(self):
        now = time.monotonic()
        with self.lock:
            self.last_local_input_ts = now
            # 1) Active native GNOME RDP (:3390 / :3389)
            if self.rdp_active and self.rdp_mode == "remote":
                if now - self.last_switch_ts < 0.7:
                    return "COOLDOWN"
                log("TOUCHPAD detected during RDP! Turning laptop screen ON (eDP-1 1080p@144Hz)")
                self.rdp_mode = "local"
                self.last_switch_ts = now
                if self.rdp_has_meta:
                    self._apply_edp_and_meta()
                self._backlight_on()
                return "WOKE_RDP"
            # 2) Active Sunshine / Moonlight
            if self.sunshine_active and self.sunshine_mode == "remote":
                if now - self.last_switch_ts < 0.7:
                    return "COOLDOWN"
                log("TOUCHPAD detected during Moonlight! Turning laptop screen ON")
                self.sunshine_mode = "local"
                self.last_switch_ts = now
                self._backlight_on()
                return "WOKE_SUNSHINE"
            return "NOOP"

    def handle_focus_remote(self):
        now = time.monotonic()
        with self.lock:
            if now - self.last_local_input_ts < 0.75:
                return "LOCAL_RECENT"
            if now - self.last_switch_ts < 0.9:
                return "COOLDOWN"
            # 1) Active Sunshine / Moonlight
            if self.sunshine_active and self.sunshine_mode == "local":
                log("REMOTE Moonlight input detected! Turning laptop screen OFF immediately")
                self.sunshine_mode = "remote"
                self.last_switch_ts = now
                self._backlight_off()
                return "BACK_TO_SUNSHINE"
            # 2) Active native GNOME RDP
            if self.rdp_active and self.rdp_mode == "local":
                log("REMOTE RDP input detected! Turning laptop screen OFF & restoring host resolution")
                self.rdp_mode = "remote"
                self.last_switch_ts = now
                self._backlight_off()
                if self.rdp_has_meta:
                    self._apply_only_meta()
                return "BACK_TO_RDP"
            return "NOOP"

    def rdp_monitor_loop(self):
        """Monitors native GNOME RDP (:3390/:3389), enforces ONLY Meta-* while remote,
        and instantly detects host PC clicks/typing via Mutter IdleMonitor when woken locally."""
        while True:
            try:
                has_3390, has_3389 = has_active_rdp_tcp()
                is_rdp = has_3390 or has_3389
                now = time.monotonic()

                with self.lock:
                    if is_rdp:
                        state = self._get_display_state()
                        has_meta = False
                        eDP_active = True
                        if state:
                            _, _, _, metas, active_conns = self._find_monitors(state)
                            has_meta = len(metas) > 0
                            eDP_active = "eDP-1" in active_conns
                        self.rdp_has_meta = has_meta

                        if not self.rdp_active:
                            log(f"Native RDP connected (3390={has_3390}, 3389={has_3389}, Meta={has_meta})")
                            self.rdp_active = True
                            self.rdp_mode = "remote"
                            self.last_switch_ts = now
                            self._save_backlight()
                            self._ensure_abnt2()
                            self._backlight_off()
                            if has_meta:
                                self._apply_only_meta()
                        elif self.rdp_mode == "remote":
                            # If Meta-* appeared slightly after TCP handshake, enforce ONLY Meta-* now!
                            if has_meta and eDP_active and (now - self.last_switch_ts >= 0.4):
                                self._backlight_off()
                                self._apply_only_meta()
                                self.last_switch_ts = now
                        elif self.rdp_mode == "local":
                            # Poll IdleMonitor: if recent input occurred (<350ms) and NO physical laptop input
                            # happened in the last 0.85s, it was 100% remote input from the host PC!
                            if (now - self.last_local_input_ts) >= 0.85 and (now - self.last_switch_ts) >= 1.0:
                                idle_ms = self._get_idle_ms()
                                if idle_ms < 350:
                                    log(f"HOST PC RDP input detected (idle={idle_ms}ms, local={now - self.last_local_input_ts:.2f}s ago) -> laptop OFF!")
                                    self.rdp_mode = "remote"
                                    self.last_switch_ts = now
                                    self._backlight_off()
                                    if has_meta:
                                        self._apply_only_meta()
                    elif self.rdp_active:
                        log("Native RDP disconnected -> restoring laptop screen (eDP-1)")
                        self.rdp_active = False
                        self.rdp_mode = "idle"
                        self.rdp_has_meta = False
                        self._backlight_on()

                # Poll fast (150ms) while RDP is awake locally for instant remote-click response;
                # poll gently (1.0s) otherwise for ~0% CPU usage.
                time.sleep(0.15 if (self.rdp_active and self.rdp_mode == "local") else 1.0)
            except Exception as e:
                log(f"RDP monitor err: {e}")
                time.sleep(1.0)

    def serve(self):
        os.makedirs(os.path.dirname(SOCK_PATH), exist_ok=True)
        if os.path.exists(SOCK_PATH):
            os.unlink(SOCK_PATH)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCK_PATH)
        os.chmod(SOCK_PATH, 0o666)
        srv.listen(32)

        threading.Thread(target=self.rdp_monitor_loop, daemon=True).start()
        log(f"rdp-smart-display listening on {SOCK_PATH}")

        while True:
            conn, _ = srv.accept()
            try:
                raw = conn.recv(512).decode("utf-8", errors="ignore").strip()
                parts = raw.split()
                if not parts:
                    resp = "EMPTY"
                elif parts[0] == "START":
                    w = int(parts[1]) if len(parts) > 1 else 1920
                    h = int(parts[2]) if len(parts) > 2 else 1080
                    fps = int(parts[3]) if len(parts) > 3 else 120
                    resp = self.handle_start(w, h, fps)
                elif parts[0] == "LOCAL_INPUT":
                    resp = self.handle_local_input()
                elif parts[0] == "WAKE_LOCAL":
                    resp = self.handle_wake_local()
                elif parts[0] == "FOCUS_REMOTE":
                    resp = self.handle_focus_remote()
                elif parts[0] == "STOP":
                    lock = "--no-lock" not in parts
                    resp = self.handle_stop(lock_screen=lock)
                elif parts[0] == "STATUS":
                    resp = (
                        f"rdp={self.rdp_active}({self.rdp_mode},meta={self.rdp_has_meta}) "
                        f"sunshine={self.sunshine_active}({self.sunshine_mode})"
                    )
                else:
                    resp = f"UNKNOWN:{raw}"
                try:
                    conn.sendall((resp + "\n").encode("utf-8"))
                except (BrokenPipeError, ConnectionResetError):
                    pass
            except Exception as e:
                log(f"Socket handler err: {e}")
            finally:
                conn.close()


if __name__ == "__main__":
    SmartDisplayDaemon().serve()
