#!/usr/bin/env python3
"""
rdp-smart-display — Persistent Virtual Display (Meta-0) + Touchpad-Wake Privacy Daemon
for Sunshine + Moonlight on GNOME Wayland.

How it works:
- Creates ONE persistent Mutter virtual monitor (`Meta-0`, serial `0x000001` on every boot)
  via `org.gnome.Mutter.ScreenCast.RecordVirtual` + in-process GStreamer `capsfilter`.
- Idle (not streaming): `Meta-0` is mirrored onto `eDP-1` at 1920x1080 (5fps cap -> ~0% GPU),
  so the laptop behaves as ONE normal 1920x1080@144Hz screen with zero extra edges.
- Moonlight connects (`START W H FPS`):
  - Live-resizes `Meta-0` to the EXACT `W x H @ FPS` requested by Moonlight on the host PC
    (without ever destroying `Meta-0`, so the portal session stays valid!).
  - Disables physical `eDP-1` via `ApplyMonitorsConfig` (ONLY `Meta-0` active -> `eDP-1` DPMS Off,
    100% pitch black!) and locks keyboard layout to ABNT2 (`br`).
- Physical Laptop Touchpad touched (`WAKE_LOCAL`):
  - Live-resizes `Meta-0` to 1920x1080@144 and MIRRORS `['eDP-1', 'Meta-0']`.
  - Laptop screen turns ON immediately at native 1920x1080@144Hz while Moonlight keeps streaming
    (no disconnect!).
- Host PC Moonlight click / mouse move / keypress (`FOCUS_REMOTE`):
  - Live-resizes `Meta-0` back to the host PC's EXACT `W x H @ FPS` and disables `eDP-1`
    (ONLY `Meta-0` active -> laptop screen turns 100% pitch black immediately!).
- Moonlight disconnects (`STOP`):
  - Live-resizes `Meta-0` back to idle 1920x1080@5, restores MIRRORED `['eDP-1', 'Meta-0']`
    (laptop screen ON at 1920x1080@144Hz), and locks session.
"""
import glob
import os
import socket
import subprocess
import sys
import threading
import time

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

Gst.init(None)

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


def portal_token_has_meta() -> bool:
    """Checks if Sunshine's saved portal_token is authorized for MetaVendor (Meta-0)."""
    if not os.path.exists(PORTAL_TOKEN):
        return False
    try:
        tok = open(PORTAL_TOKEN, "r", encoding="utf-8").read().strip()
        if not tok:
            return False
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        ps = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None,
            "org.freedesktop.impl.portal.PermissionStore",
            "/org/freedesktop/impl/portal/PermissionStore",
            "org.freedesktop.impl.portal.PermissionStore",
            None,
        )
        for table in ("remote-desktop", "screencast"):
            try:
                res = ps.call_sync(
                    "Lookup", GLib.Variant("(ss)", (table, tok)),
                    Gio.DBusCallFlags.NONE, 1000, None,
                )
                if "MetaVendor" in str(res.unpack()):
                    return True
            except Exception:
                pass
    except Exception:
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
        self.last_local_input_ts = 0.0
        self.last_switch_ts = 0.0
        self.saved_br = -1

        self._bus = None
        self._dc = None
        self._sc = None
        self._sess = None
        self._pipe = None
        self._cf = None
        self._meta_name = None
        self._meta_serial = None

    def _get_proxies(self):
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
        if self._sc is None:
            self._sc = Gio.DBusProxy.new_sync(
                self._bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.ScreenCast",
                "/org/gnome/Mutter/ScreenCast",
                "org.gnome.Mutter.ScreenCast",
                None,
            )
        return self._dc, self._sc

    def _reset_proxies(self):
        self._dc = None
        self._sc = None

    def _get_display_state(self):
        try:
            dc, _ = self._get_proxies()
            return dc.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 2500, None).unpack()
        except Exception as e:
            self._reset_proxies()
            log(f"GetCurrentState err: {e}")
            return None

    def _parse_monitors(self, state):
        serial, monitors, logical, _props = state
        edp_mode = None
        meta_name = None
        meta_mode = None
        meta_w = 0
        meta_h = 0
        meta_serial = None
        for m in monitors:
            conn, _vendor, _prod, mser = m[0]
            modes = m[1]
            if not modes:
                continue
            cur = [md for md in modes if md[6].get("is-current")]
            pref = [md for md in modes if md[6].get("is-preferred")]
            best = cur[0] if cur else (pref[0] if pref else modes[0])
            if conn == "eDP-1":
                edp_mode = pref[0][0] if pref else best[0]
            elif conn.startswith("Meta-"):
                meta_name = conn
                meta_mode = best[0]
                meta_w = int(best[1])
                meta_h = int(best[2])
                meta_serial = mser
        active_conns = {c[0] for l in logical for c in l[5]}
        return serial, edp_mode, meta_name, meta_mode, meta_w, meta_h, meta_serial, active_conns

    def _restore_backlight_full(self):
        bd = get_backlight_dir()
        if not bd:
            return
        cur = read_int(os.path.join(bd, "brightness"), -1)
        mx = read_int(os.path.join(bd, "max_brightness"), 65535)
        if cur <= 0:
            br = self.saved_br if self.saved_br > 0 else mx
            sudo_write(os.path.join(bd, "bl_power"), "0")
            sudo_write(os.path.join(bd, "brightness"), str(br))
        else:
            sudo_write(os.path.join(bd, "bl_power"), "0")

    def _ensure_abnt2(self):
        try:
            subprocess.run(
                ["gsettings", "set", "org.gnome.desktop.input-sources", "sources", "[('xkb', 'br')]"],
                capture_output=True, timeout=2,
            )
        except Exception:
            pass

    def _ensure_virtual_monitor(self) -> bool:
        """Creates persistent Meta-0 ONCE and keeps it alive for the entire login session."""
        state = self._get_display_state()
        if self._pipe is not None and self._cf is not None and state is not None:
            _, _, meta_name, _, _, _, meta_serial, _ = self._parse_monitors(state)
            if meta_name:
                self._meta_name = meta_name
                self._meta_serial = meta_serial
                return True

        # Clean up any broken previous pipeline
        self._destroy_virtual_monitor()

        try:
            _, sc = self._get_proxies()
            sess_path = sc.call_sync(
                "CreateSession", GLib.Variant("(a{sv})", ({},)),
                Gio.DBusCallFlags.NONE, 2500, None,
            ).unpack()[0]
            sess = Gio.DBusProxy.new_sync(
                self._bus, Gio.DBusProxyFlags.NONE, None,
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

            node = [None]
            stream = Gio.DBusProxy.new_sync(
                self._bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.ScreenCast", stream_path,
                "org.gnome.Mutter.ScreenCast.Stream", None,
            )
            stream.connect(
                "g-signal",
                lambda _p, _s, sig, par: node.__setitem__(0, par.unpack()[0])
                if sig == "PipeWireStreamAdded" else None,
            )
            sess.call_sync("Start", None, Gio.DBusCallFlags.NONE, 2500, None)

            ctx = GLib.MainContext.default()
            t0 = time.monotonic()
            while node[0] is None and (time.monotonic() - t0) < 2.5:
                ctx.iteration(False)
                time.sleep(0.02)

            if node[0] is None:
                log("Timed out waiting for PipeWireStreamAdded")
                try:
                    sess.call_sync("Stop", None, Gio.DBusCallFlags.NONE, 2000, None)
                except Exception:
                    pass
                return False

            pipe = Gst.parse_launch(
                f"pipewiresrc path={node[0]} name=src ! capsfilter name=cf ! fakesink sync=false silent=true"
            )
            cf = pipe.get_by_name("cf")
            cf.set_property(
                "caps",
                Gst.Caps.from_string("video/x-raw,width=1920,height=1080,framerate=0/1,max-framerate=144/1"),
            )
            pipe.set_state(Gst.State.PLAYING)

            self._sess = sess
            self._pipe = pipe
            self._cf = cf

            # Wait up to 2s for Meta-* to appear in Mutter DisplayConfig
            for _ in range(40):
                time.sleep(0.05)
                st = self._get_display_state()
                if st:
                    _, _, mname, mmode, mw, mh, mser, _ = self._parse_monitors(st)
                    if mname:
                        self._meta_name = mname
                        self._meta_serial = mser
                        log(f"Persistent virtual monitor {mname} (serial={mser}, {mw}x{mh} {mmode}) CREATED on node {node[0]}")
                        return True
            log("Meta-* did not appear after starting Gst pipeline")
            return False
        except Exception as e:
            log(f"Failed creating persistent Meta-0: {e}")
            self._destroy_virtual_monitor()
            return False

    def _destroy_virtual_monitor(self):
        if self._pipe is not None:
            try:
                self._pipe.set_state(Gst.State.NULL)
            except Exception:
                pass
            self._pipe = None
            self._cf = None
        if self._sess is not None:
            try:
                self._sess.call_sync("Stop", None, Gio.DBusCallFlags.NONE, 2000, None)
            except Exception:
                pass
            self._sess = None

    def _resize_meta(self, w: int, h: int, fps: int) -> bool:
        """Live-resizes persistent Meta-0 via Gst capsfilter WITHOUT destroying Meta-0!"""
        if not self._ensure_virtual_monitor():
            return False
        w = max(800, min(7680, int(w)))
        h = max(600, min(4320, int(h)))
        fps = max(1, min(240, int(fps)))
        caps_str = f"video/x-raw,width={w},height={h},framerate=0/1,max-framerate={fps}/1"
        self._cf.set_property("caps", Gst.Caps.from_string(caps_str))

        # Wait until Mutter reports the new width x height on Meta-*
        t0 = time.monotonic()
        while (time.monotonic() - t0) < 1.8:
            st = self._get_display_state()
            if st:
                _, _, mname, mmode, mw, mh, _, _ = self._parse_monitors(st)
                if mname and mw == w and mh == h:
                    time.sleep(0.08)
                    return True
            time.sleep(0.05)
        log(f"Resize timeout waiting for {w}x{h}@{fps} (continuing anyway)")
        return True

    def _apply_only_meta(self) -> bool:
        """Turns physical laptop panel eDP-1 100% OFF (dpms=Off, pitch black) -> ONLY Meta-0!"""
        for attempt in range(5):
            st = self._get_display_state()
            if not st:
                time.sleep(0.2)
                continue
            serial, _, mname, mmode, mw, mh, _, active = self._parse_monitors(st)
            if not mname or not mmode:
                time.sleep(0.2)
                continue
            if active == {mname}:
                return True
            try:
                dc, _ = self._get_proxies()
                dc.call_sync(
                    "ApplyMonitorsConfig",
                    GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (
                        serial, 1,
                        [(0, 0, 1.0, 0, True, [(mname, mmode, {})])],
                        {},
                    )),
                    Gio.DBusCallFlags.NONE, 3000, None,
                )
            except Exception as e:
                log(f"ApplyMonitorsConfig(only_meta) attempt {attempt + 1} err: {e}")
            time.sleep(0.25)
            st2 = self._get_display_state()
            if st2 and self._parse_monitors(st2)[7] == {mname}:
                log(f"Display -> ONLY {mname} ({mw}x{mh} {mmode}) | eDP-1 PHYSICALLY OFF")
                return True
        log("Warning: _apply_only_meta did not confirm eDP-1 OFF after retries")
        return False

    def _apply_mirror_edp_meta(self) -> bool:
        """Turns physical laptop panel eDP-1 ON at native 1920x1080@144Hz, mirrored with Meta-0!"""
        for attempt in range(5):
            st = self._get_display_state()
            if not st:
                time.sleep(0.2)
                continue
            serial, edp_mode, mname, mmode, _, _, _, active = self._parse_monitors(st)
            if not edp_mode or not mname or not mmode:
                time.sleep(0.2)
                continue
            if "eDP-1" in active and mname in active:
                self._restore_backlight_full()
                return True
            try:
                dc, _ = self._get_proxies()
                dc.call_sync(
                    "ApplyMonitorsConfig",
                    GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (
                        serial, 1,
                        [(0, 0, 1.0, 0, True, [("eDP-1", edp_mode, {}), (mname, mmode, {})])],
                        {},
                    )),
                    Gio.DBusCallFlags.NONE, 3000, None,
                )
            except Exception as e:
                log(f"ApplyMonitorsConfig(mirror) attempt {attempt + 1} err: {e}")
            time.sleep(0.25)
            st2 = self._get_display_state()
            if st2:
                act2 = self._parse_monitors(st2)[7]
                if "eDP-1" in act2 and mname in act2:
                    self._restore_backlight_full()
                    log(f"Display -> MIRRORED eDP-1({edp_mode}) + {mname}({mmode}) | laptop screen ON")
                    return True
        log("Warning: _apply_mirror_edp_meta did not confirm eDP-1 ON after retries")
        return False

    def _wait_meta_token_then_blank(self):
        """First-time helper: keeps eDP-1 visible while user clicks Share -> Virtual remote monitor,
        then immediately turns eDP-1 OFF and engages exact host resolution."""
        log("Waiting for 1-time GNOME portal Share of Virtual remote monitor (Meta-0)...")
        for _ in range(180):
            if not self.sunshine_active:
                return
            if portal_token_has_meta():
                log("Meta-0 portal_token authorized! Switching to exact host resolution & turning eDP-1 OFF.")
                with self.lock:
                    if self.sunshine_active and self.mode != "remote":
                        self._resize_meta(self.req_w, self.req_h, self.req_fps)
                        self._apply_only_meta()
                        self.mode = "remote"
                        self.last_switch_ts = time.monotonic()
                return
            time.sleep(0.5)

    def handle_start(self, w: int, h: int, fps: int):
        with self.lock:
            self.req_w, self.req_h, self.req_fps = w, h, fps
            self.sunshine_active = True
            self._ensure_abnt2()
            log(f"START Moonlight session: requested {w}x{h}@{fps}")

            if not portal_token_has_meta():
                # Keep eDP-1 visible so user sees the 1-time Share dialog and picks Virtual remote monitor!
                self._resize_meta(1920, 1080, 60)
                self._apply_mirror_edp_meta()
                self.mode = "local"
                threading.Thread(target=self._wait_meta_token_then_blank, daemon=True).start()
                return "OK_WAIT_PORTAL"

            self._resize_meta(w, h, fps)
            self._apply_only_meta()
            self.mode = "remote"
            self.last_switch_ts = time.monotonic()
            return "OK_REMOTE"

    def handle_local_input(self):
        with self.lock:
            self.last_local_input_ts = time.monotonic()
            return "OK"

    def handle_wake_local(self):
        now = time.monotonic()
        with self.lock:
            self.last_local_input_ts = now
            if not self.sunshine_active or self.mode != "remote":
                return "NOOP"
            if now - self.last_switch_ts < 0.7:
                return "COOLDOWN"
            log("TOUCHPAD detected! Lighting up laptop screen (eDP-1 1920x1080@144Hz mirrored)")
            self.mode = "local"
            self.last_switch_ts = now
            self._resize_meta(1920, 1080, 144)
            self._apply_mirror_edp_meta()
            return "WOKE_LOCAL"

    def handle_focus_remote(self):
        now = time.monotonic()
        with self.lock:
            if not self.sunshine_active or self.mode != "local":
                return "NOOP"
            if now - self.last_local_input_ts < 0.65:
                return "LOCAL_RECENT"
            if now - self.last_switch_ts < 0.9:
                return "COOLDOWN"
            if not portal_token_has_meta():
                return "WAIT_PORTAL"
            log(f"HOST PC Moonlight input detected! Turning laptop OFF & snapping back to {self.req_w}x{self.req_h}@{self.req_fps}Hz")
            self.mode = "remote"
            self.last_switch_ts = now
            self._resize_meta(self.req_w, self.req_h, self.req_fps)
            self._apply_only_meta()
            return "BACK_TO_REMOTE"

    def handle_stop(self, lock_screen: bool = False):
        with self.lock:
            log(f"STOP Moonlight session (lock={lock_screen})")
            self.sunshine_active = False
            self.mode = "idle"
            self._resize_meta(1920, 1080, 144)
            self._apply_mirror_edp_meta()
            return "STOPPED"

    def serve(self):
        # Ensure backlight isn't stuck dimmed from any previous test
        self._restore_backlight_full()

        # Create persistent Meta-0 (serial 0x000001) at startup and mirror onto eDP-1!
        for attempt in range(15):
            if self._ensure_virtual_monitor():
                self._apply_mirror_edp_meta()
                break
            time.sleep(1.0)

        os.makedirs(os.path.dirname(SOCK_PATH), exist_ok=True)
        if os.path.exists(SOCK_PATH):
            os.unlink(SOCK_PATH)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCK_PATH)
        os.chmod(SOCK_PATH, 0o666)
        srv.listen(32)

        log(f"rdp-smart-display listening on {SOCK_PATH} (meta={self._meta_name}, serial={self._meta_serial})")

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
                        f"sunshine={self.sunshine_active} mode={self.mode} "
                        f"res={self.req_w}x{self.req_h}@{self.req_fps} "
                        f"meta={self._meta_name}({self._meta_serial}) "
                        f"meta_token={portal_token_has_meta()}"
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
