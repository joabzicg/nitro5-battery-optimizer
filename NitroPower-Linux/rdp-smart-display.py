#!/usr/bin/env python3
"""
rdp-smart-display — Zero-Hardware Software HDMI 2.0 Dummy Plug + Touchpad-Wake Daemon
for Sunshine + Moonlight on Linux (GNOME Wayland + NVIDIA/AMD Optimus).

How it works (100% kernel DRM/KMS, ZERO PipeWire loops, ZERO portal popups, ZERO idle lag):
- Idle (not streaming):
  - `card2-HDMI-A-1` is completely disconnected (`status = detect`).
  - 0% CPU, 0% GPU, 0% extra battery drain, laptop runs purely on `eDP-1` (1920x1080@144Hz).
- Moonlight connects (`START W H FPS`):
  - Dynamically generates a valid 256-byte HDMI 2.0 CEA-861 EDID (`/lib/firmware/edid/moonlight.bin`)
    containing the EXACT `W x H @ FPS` requested by the remote PC's Moonlight client PLUS `1920x1080@144`.
  - Loads it via `/sys/module/drm/parameters/edid_firmware`, forces `/sys/class/drm/card2-HDMI-A-1/status = on`,
    probes `card2` via `libdrm` (`drmModeGetConnector`, ~5ms), and triggers udev hotplug (~0.17s total!).
  - Calls Mutter `ApplyMonitorsConfig` -> ONLY `HDMI-1` at `W x H @ FPS` (`eDP-1` DPMS Off = 100% PITCH BLACK!).
  - Locks keyboard layout to ABNT2 (`br`).
- Laptop Physical Touchpad touched (`WAKE_LOCAL`):
  - Calls `ApplyMonitorsConfig` -> MIRRORED `['eDP-1', 'HDMI-1']` at `1920x1080@144Hz`.
  - Laptop screen lights up immediately at native `1920x1080@144Hz` while `HDMI-1` stays alive so
    Sunshine KMS never disconnects!
- Remote Host PC click / mouse move / keypress (`FOCUS_REMOTE`):
  - Calls `ApplyMonitorsConfig` -> ONLY `HDMI-1` at exact `W x H @ FPS` (`eDP-1` DPMS Off = PITCH BLACK!).
- Moonlight disconnects (`STOP`):
  - Restores ONLY `eDP-1` (`1920x1080@144Hz`) and unplugs `HDMI-A-1` (`status = detect` + DRM probe).
"""
import ctypes
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time

from gi.repository import Gio, GLib

SOCK_PATH = f"/run/user/{os.getuid()}/rdp-smart-display.sock"
LOG_FILE = "/tmp/rdp-smart-display.log"
PORTAL_TOKEN = os.path.expanduser("~/.config/sunshine/portal_token")
EDID_PATH = "/lib/firmware/edid/moonlight.bin"
EDID_PARAM = "/sys/module/drm/parameters/edid_firmware"
HDMI_CARD = "/dev/dri/card2"
HDMI_CONN_NAME = "HDMI-A-1"
HDMI_STATUS_PATH = "/sys/class/drm/card2-HDMI-A-1/status"
HDMI_MODES_PATH = "/sys/class/drm/card2-HDMI-A-1/modes"
EDP_DPMS_PATH = "/sys/class/drm/card1-eDP-1/dpms"


def portal_token_has_hdmi() -> bool:
    """Returns True if Sunshine's saved portal_token is authorized for our virtual HDMI-1 (NTR:0x5150)."""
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
                if "NTR:" in str(res.unpack()):
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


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


class _DrmModeRes(ctypes.Structure):
    _fields_ = [
        ("count_fbs", ctypes.c_int), ("fbs", ctypes.c_void_p),
        ("count_crtcs", ctypes.c_int), ("crtcs", ctypes.c_void_p),
        ("count_connectors", ctypes.c_int), ("connectors", ctypes.POINTER(ctypes.c_uint32)),
        ("count_encoders", ctypes.c_int), ("encoders", ctypes.c_void_p),
        ("min_width", ctypes.c_uint32), ("max_width", ctypes.c_uint32),
        ("min_height", ctypes.c_uint32), ("max_height", ctypes.c_uint32),
    ]


_libdrm = ctypes.CDLL("libdrm.so.2")
_libdrm.drmModeGetResources.argtypes = [ctypes.c_int]
_libdrm.drmModeGetResources.restype = ctypes.POINTER(_DrmModeRes)
_libdrm.drmModeFreeResources.argtypes = [ctypes.c_void_p]
_libdrm.drmModeFreeResources.restype = None
_libdrm.drmModeGetConnector.argtypes = [ctypes.c_int, ctypes.c_uint32]
_libdrm.drmModeGetConnector.restype = ctypes.c_void_p
_libdrm.drmModeFreeConnector.argtypes = [ctypes.c_void_p]
_libdrm.drmModeFreeConnector.restype = None


def probe_drm_card(card: str = HDMI_CARD):
    """Triggers immediate kernel DRM connector re-probe (~5ms) instead of waiting 10s for output_poll."""
    try:
        fd = os.open(card, os.O_RDWR)
    except OSError as e:
        log(f"probe_drm_card open({card}) err: {e}")
        return
    try:
        res = _libdrm.drmModeGetResources(fd)
        if res:
            for i in range(res.contents.count_connectors):
                cid = res.contents.connectors[i]
                conn = _libdrm.drmModeGetConnector(fd, cid)
                if conn:
                    _libdrm.drmModeFreeConnector(conn)
            _libdrm.drmModeFreeResources(res)
    finally:
        os.close(fd)


def make_dtd(w: int, h: int, fps: int) -> bytes:
    """Computes a clean CVT-RB v2 18-byte EDID Detailed Timing Descriptor (clamped <= 590 MHz HDMI 2.0)."""
    w = max(800, min(4096, int(w)))
    h = max(600, min(2160, int(h)))
    fps = max(30, min(240, int(fps)))
    hb, hso, hsw = 80, 8, 32
    while True:
        v_period_est = (1_000_000.0 / fps - 460.0) / h
        vb = max(int(math.ceil(460.0 / v_period_est)) + 1, 20)
        vb = min(vb, 127)
        pclk_khz = int(round((w + hb) * (h + vb) * fps / 1000.0))
        if pclk_khz <= 590000 or fps <= 60:
            break
        if fps > 144:
            fps = 144
        elif fps > 120:
            fps = 120
        elif fps > 100:
            fps = 100
        elif fps > 75:
            fps = 75
        else:
            fps = 60

    vso, vsw = 3, 5
    pclk_10khz = min(65535, pclk_khz // 10)
    b = bytearray(18)
    struct.pack_into("<H", b, 0, pclk_10khz)
    b[2] = w & 0xFF
    b[3] = hb & 0xFF
    b[4] = ((w >> 8) & 0x0F) << 4 | ((hb >> 8) & 0x0F)
    b[5] = h & 0xFF
    b[6] = vb & 0xFF
    b[7] = ((h >> 8) & 0x0F) << 4 | ((vb >> 8) & 0x0F)
    b[8] = hso & 0xFF
    b[9] = hsw & 0xFF
    b[10] = ((vso & 0x0F) << 4) | (vsw & 0x0F)
    b[11] = (((hso >> 8) & 3) << 6) | (((hsw >> 8) & 3) << 4) | (((vso >> 4) & 3) << 2) | ((vsw >> 4) & 3)
    b[12] = 600 & 0xFF
    b[13] = 340 & 0xFF
    b[14] = ((600 >> 8) & 0x0F) << 4 | ((340 >> 8) & 0x0F)
    b[17] = 0x1E
    return bytes(b)


def build_hdmi20_edid(req_w: int, req_h: int, req_fps: int) -> bytes:
    """Builds a valid 256-byte HDMI 2.0 EDID with exact requested mode + fallback + 1920x1080@144."""
    modes = [(req_w, req_h, req_fps)]
    if req_fps != 60:
        modes.append((req_w, req_h, 60))
    if (req_w, req_h) != (1920, 1080) or req_fps != 144:
        modes.append((1920, 1080, 144))
    if (req_w, req_h) != (1920, 1080) or req_fps != 60:
        modes.append((1920, 1080, 60))

    edid = bytearray(128)
    edid[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    edid[8:10] = struct.pack(">H", ((14 << 10) | (20 << 5) | 18))  # "NTR"
    edid[10:12] = struct.pack("<H", 0x5150)
    edid[12:16] = struct.pack("<I", 1)
    edid[16] = 1
    edid[17] = 36
    edid[18] = 1
    edid[19] = 3
    edid[20] = 0x80
    edid[21] = 60
    edid[22] = 34
    edid[23] = 120
    edid[24] = 0x0A
    edid[25:35] = bytes([0xEE, 0x91, 0xA3, 0x54, 0x4C, 0x99, 0x26, 0x0F, 0x50, 0x54])
    for i in range(8):
        edid[38 + i * 2 : 40 + i * 2] = b"\x01\x01"
    edid[54:72] = make_dtd(*modes[0])
    edid[72:90] = make_dtd(*modes[1]) if len(modes) > 1 else (b"\x00\x00\x00\x10" + b"\x00" * 14)
    edid[90:108] = bytes([0x00, 0x00, 0x00, 0xFD, 0x00, 24, 240, 15, 255, 60, 0x00, 0x0A, 0x20, 0x20, 0x20, 0x20, 0x20, 0x20])
    edid[108:126] = b"\x00\x00\x00\xFC\x00" + b"Nitro5Virtual".ljust(13, b" ")
    edid[126] = 1
    edid[127] = (256 - (sum(edid[:127]) % 256)) % 256

    cea = bytearray(128)
    cea[0] = 0x02
    cea[1] = 0x03
    db = bytes([
        0x41, 16,                                        # Video DB: 1080p60
        0x67, 0x03, 0x0C, 0x00, 0x10, 0x00, 0x38, 0x44,  # HDMI 1.4 VSDB (340MHz)
        0x67, 0xD8, 0x5D, 0xC4, 0x01, 0x78, 0x80, 0x00,  # HDMI 2.0 HF-VSDB (600MHz)
    ])
    cea[4 : 4 + len(db)] = db
    off = 4 + len(db)
    cea[2] = off
    extra = modes[2:5]
    cea[3] = 0xC0 | len(extra)
    for idx, m in enumerate(extra):
        cea[off + idx * 18 : off + (idx + 1) * 18] = make_dtd(*m)
    cea[127] = (256 - (sum(cea[:127]) % 256)) % 256
    return bytes(edid + cea)


def sudo_write_bytes(path: str, data: bytes):
    subprocess.run(["sudo", "-n", "tee", path], input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)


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
        self._bus = None
        self._dc = None

    def _get_dc(self):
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
        return self._dc

    def _get_state(self):
        try:
            return self._get_dc().call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 2500, None).unpack()
        except Exception as e:
            self._dc = None
            log(f"GetCurrentState err: {e}")
            return None

    def _find_mode(self, modes, target_w: int, target_h: int, target_fps: int):
        exact = [m for m in modes if int(m[1]) == target_w and int(m[2]) == target_h]
        if exact:
            return min(exact, key=lambda m: abs(float(m[3]) - float(target_fps)))[0]
        return modes[0][0] if modes else None

    def _ensure_abnt2(self):
        try:
            subprocess.run(
                ["gsettings", "set", "org.gnome.desktop.input-sources", "sources", "[('xkb', 'br')]"],
                capture_output=True, timeout=2,
            )
        except Exception:
            pass

    def _plug_virtual_hdmi(self, w: int, h: int, fps: int) -> str | None:
        """Generates exact EDID, hotplugs card2-HDMI-A-1, waits for Mutter to expose HDMI-1 (~0.2s)."""
        edid_bytes = build_hdmi20_edid(w, h, fps)
        subprocess.run(["sudo", "-n", "mkdir", "-p", "/lib/firmware/edid"], capture_output=True, timeout=3)
        sudo_write_bytes(EDID_PATH, edid_bytes)

        # Reset to detect first so EDID reloads cleanly if resolution changed
        sudo_write_bytes(HDMI_STATUS_PATH, b"detect\n")
        sudo_write_bytes(EDID_PARAM, f"{HDMI_CONN_NAME}:edid/moonlight.bin".encode())
        sudo_write_bytes(HDMI_STATUS_PATH, b"on\n")
        probe_drm_card(HDMI_CARD)
        subprocess.run(
            ["sudo", "-n", "udevadm", "trigger", "--action=change", "--subsystem-match=drm", "--sysname-match=card2"],
            capture_output=True, timeout=3,
        )

        t0 = time.monotonic()
        while (time.monotonic() - t0) < 3.5:
            st = self._get_state()
            if st:
                _, mons, _, _ = st
                for m in mons:
                    if m[0][0].startswith("HDMI") and m[1]:
                        log(f"Software HDMI plugged ({m[0][0]}) in {time.monotonic() - t0:.2f}s -> {[md[0] for md in m[1][:4]]}")
                        return m[0][0]
            time.sleep(0.08)
        log("Timed out waiting for software HDMI hotplug in Mutter")
        return None

    def _unplug_virtual_hdmi(self):
        sudo_write_bytes(HDMI_STATUS_PATH, b"detect\n")
        probe_drm_card(HDMI_CARD)
        subprocess.run(
            ["sudo", "-n", "udevadm", "trigger", "--action=change", "--subsystem-match=drm", "--sysname-match=card2"],
            capture_output=True, timeout=3,
        )
        log("Software HDMI unplugged (detect) -> laptop purely on eDP-1")

    def _apply_only_hdmi(self, w: int, h: int, fps: int) -> bool:
        """Switches desktop to ONLY HDMI-1 at exact W x H @ FPS -> eDP-1 DPMS Off (100% PITCH BLACK!)."""
        for attempt in range(4):
            st = self._get_state()
            if not st:
                time.sleep(0.15)
                continue
            serial, mons, _, _ = st
            hdmi_mon = next((m for m in mons if m[0][0].startswith("HDMI") and m[1]), None)
            if not hdmi_mon:
                time.sleep(0.15)
                continue
            hdmi_name = hdmi_mon[0][0]
            mode_id = self._find_mode(hdmi_mon[1], w, h, fps)
            try:
                self._get_dc().call_sync(
                    "ApplyMonitorsConfig",
                    GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (
                        serial, 1, [(0, 0, 1.0, 0, True, [(hdmi_name, mode_id, {})])], {},
                    )),
                    Gio.DBusCallFlags.NONE, 3000, None,
                )
                time.sleep(0.25)
                dpms = open(EDP_DPMS_PATH).read().strip() if os.path.exists(EDP_DPMS_PATH) else "?"
                log(f"REMOTE MODE -> ONLY {hdmi_name} ({mode_id}) | eDP-1 dpms={dpms}")
                return True
            except Exception as e:
                log(f"ApplyMonitorsConfig(only_hdmi) attempt {attempt + 1} err: {e}")
                time.sleep(0.2)
        return False

    def _apply_mirror_1080p(self) -> bool:
        """Turns laptop screen eDP-1 ON (1920x1080@144Hz) mirrored with HDMI-1 so Moonlight stays live!"""
        for attempt in range(4):
            st = self._get_state()
            if not st:
                time.sleep(0.15)
                continue
            serial, mons, _, _ = st
            edp_mon = next((m for m in mons if m[0][0] == "eDP-1" and m[1]), None)
            hdmi_mon = next((m for m in mons if m[0][0].startswith("HDMI") and m[1]), None)
            if not edp_mon:
                return False
            edp_mode = self._find_mode(edp_mon[1], 1920, 1080, 144)
            if hdmi_mon:
                hdmi_name = hdmi_mon[0][0]
                hdmi_mode = self._find_mode(hdmi_mon[1], 1920, 1080, 144)
                cfg = [(0, 0, 1.0, 0, True, [("eDP-1", edp_mode, {}), (hdmi_name, hdmi_mode, {})])]
            else:
                cfg = [(0, 0, 1.0, 0, True, [("eDP-1", edp_mode, {})])]
            try:
                self._get_dc().call_sync(
                    "ApplyMonitorsConfig",
                    GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, cfg, {})),
                    Gio.DBusCallFlags.NONE, 3000, None,
                )
                time.sleep(0.2)
                log(f"LOCAL WAKE -> MIRROR eDP-1({edp_mode}) + HDMI-1 | laptop screen ON")
                return True
            except Exception as e:
                log(f"ApplyMonitorsConfig(mirror) attempt {attempt + 1} err: {e}")
                time.sleep(0.2)
        return False

    def _apply_only_edp(self) -> bool:
        st = self._get_state()
        if not st:
            return False
        serial, mons, _, _ = st
        edp_mon = next((m for m in mons if m[0][0] == "eDP-1" and m[1]), None)
        if not edp_mon:
            return False
        edp_mode = self._find_mode(edp_mon[1], 1920, 1080, 144)
        try:
            self._get_dc().call_sync(
                "ApplyMonitorsConfig",
                GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (
                    serial, 1, [(0, 0, 1.0, 0, True, [("eDP-1", edp_mode, {})])], {},
                )),
                Gio.DBusCallFlags.NONE, 3000, None,
            )
            return True
        except Exception as e:
            log(f"ApplyMonitorsConfig(only_edp) err: {e}")
            return False

    def _wait_hdmi_token_then_blank(self):
        log("Waiting for 1-time GNOME portal authorization of virtual HDMI-1 (NTR)...")
        for _ in range(180):
            if not self.sunshine_active:
                return
            if portal_token_has_hdmi():
                log("HDMI-1 portal_token saved! Turning eDP-1 OFF and engaging exact host resolution.")
                with self.lock:
                    if self.sunshine_active and self.mode != "remote":
                        if self._apply_only_hdmi(self.req_w, self.req_h, self.req_fps):
                            self.mode = "remote"
                            self.last_switch_ts = time.monotonic()
                return
            time.sleep(0.5)

    def handle_start(self, w: int, h: int, fps: int):
        with self.lock:
            self.req_w, self.req_h, self.req_fps = w, h, fps
            self.sunshine_active = True
            self._ensure_abnt2()
            log(f"START Moonlight session: exact host resolution {w}x{h}@{fps}")
            hdmi = self._plug_virtual_hdmi(w, h, fps)
            if not hdmi:
                self.mode = "local"
                return "ERR_HDMI"
            if not portal_token_has_hdmi():
                # Keep eDP-1 visible so user sees the 1-time Share dialog and picks the 27" virtual monitor!
                self._apply_mirror_1080p()
                self.mode = "local"
                threading.Thread(target=self._wait_hdmi_token_then_blank, daemon=True).start()
                return "OK_WAIT_PORTAL"
            if self._apply_only_hdmi(w, h, fps):
                self.mode = "remote"
                self.last_switch_ts = time.monotonic()
                return "OK_HDMI"
            self.mode = "local"
            return "ERR_HDMI"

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
            log("TOUCHPAD touched! Waking laptop screen (1920x1080@144Hz mirrored)")
            self.mode = "local"
            self.last_switch_ts = now
            self._apply_mirror_1080p()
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
            log(f"HOST PC input detected! Turning laptop OFF & snapping back to {self.req_w}x{self.req_h}@{self.req_fps}Hz")
            self.mode = "remote"
            self.last_switch_ts = now
            self._apply_only_hdmi(self.req_w, self.req_h, self.req_fps)
            return "BACK_TO_REMOTE"

    def handle_stop(self):
        with self.lock:
            log("STOP Moonlight session -> restoring eDP-1 & unplugging software HDMI")
            self.sunshine_active = False
            self.mode = "idle"
            self._apply_only_edp()
            self._unplug_virtual_hdmi()
            return "STOPPED"

    def serve(self):
        # Ensure clean disconnected state on startup
        self._unplug_virtual_hdmi()
        os.makedirs(os.path.dirname(SOCK_PATH), exist_ok=True)
        if os.path.exists(SOCK_PATH):
            os.unlink(SOCK_PATH)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCK_PATH)
        os.chmod(SOCK_PATH, 0o666)
        srv.listen(32)

        log(f"rdp-smart-display (Software HDMI 2.0 KMS mode) listening on {SOCK_PATH}")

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
                    resp = self.handle_stop()
                elif parts[0] == "PAIR_HDMI":
                    def _pair_bg():
                        with self.lock:
                            self._plug_virtual_hdmi(2560, 1440, 144)
                            self._apply_mirror_1080p()
                        for _ in range(120):
                            if self.sunshine_active:
                                return
                            if portal_token_has_hdmi():
                                log("1-time HDMI-1 pairing complete! Unplugging software HDMI until Moonlight connects.")
                                with self.lock:
                                    if not self.sunshine_active:
                                        self._apply_only_edp()
                                        self._unplug_virtual_hdmi()
                                return
                            time.sleep(0.5)
                        with self.lock:
                            if not self.sunshine_active:
                                self._apply_only_edp()
                                self._unplug_virtual_hdmi()
                    threading.Thread(target=_pair_bg, daemon=True).start()
                    resp = "PAIRING_STARTED"
                elif parts[0] == "STATUS":
                    dpms = open(EDP_DPMS_PATH).read().strip() if os.path.exists(EDP_DPMS_PATH) else "?"
                    resp = f"sunshine={self.sunshine_active} mode={self.mode} res={self.req_w}x{self.req_h}@{self.req_fps} eDP_dpms={dpms} hdmi_token={portal_token_has_hdmi()}"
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
