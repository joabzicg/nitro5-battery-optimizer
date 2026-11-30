#!/usr/bin/env python3
"""
Sunshine RDP-Like Privacy & Display Controller for Ubuntu 24.04 GNOME Wayland (AMD Vega 6).
- On Moonlight connect (`start`):
  1. Saves current eDP-1 mode and backlight brightness
  2. Matches eDP-1 refresh rate (60Hz / 144Hz) and supported resolution to Moonlight client
  3. Turns OFF physical laptop backlight (brightness=0 + bl_power=4) so the laptop screen
     is pitch black for privacy while amdgpu KMS stays active for zero-copy VAAPI streaming
  4. Ensures ABNT2 (br) keyboard layout is active
- On Moonlight disconnect (`stop`):
  1. Restores physical backlight and previous eDP-1 mode
  2. Locks the GNOME session (`loginctl lock-session`), just like Windows RDP
"""
import glob
import json
import os
import subprocess
import sys
import time

STATE_FILE = "/tmp/sunshine-rdp-state.json"
LOG_FILE = "/tmp/sunshine-rdp-display.log"
PHYSICAL_PREFIX = "eDP"


def log(msg: str):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    sys.stderr.write(line)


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
    r = subprocess.run(
        ["sudo", "-n", "tee", path],
        input=f"{val}\n",
        text=True,
        capture_output=True,
        timeout=3,
    )
    if r.returncode != 0:
        log(f"Failed writing {val} to {path}: {r.stderr.strip()}")


def get_mutter_proxy():
    from gi.repository import Gio
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return Gio.DBusProxy.new_sync(
        bus,
        Gio.DBusProxyFlags.NONE,
        None,
        "org.gnome.Mutter.DisplayConfig",
        "/org/gnome/Mutter/DisplayConfig",
        "org.gnome.Mutter.DisplayConfig",
        None,
    )


def get_state(proxy):
    from gi.repository import Gio
    return proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 3000, None).unpack()


def apply_single_monitor(proxy, serial: int, conn: str, mode_id: str, scale: float = 1.0):
    from gi.repository import Gio, GLib
    # method=1 (temporary) -> immediate apply without overwriting user monitors.xml
    params = GLib.Variant(
        "(uua(iiduba(ssa{sv}))a{sv})",
        (serial, 1, [(0, 0, float(scale), 0, True, [(conn, mode_id, {})])], {}),
    )
    proxy.call_sync("ApplyMonitorsConfig", params, Gio.DBusCallFlags.NONE, 4000, None)


def pick_edp_mode(modes, req_w: int, req_h: int, req_fps: int):
    # Match exact WxH if panel supports it; otherwise stay at native 1920x1080
    exact = [m for m in modes if m[1] == req_w and m[2] == req_h]
    pool = exact if exact else [m for m in modes if m[1] == 1920 and m[2] == 1080]
    if not pool:
        pool = modes
    want_fps = 144.0 if req_fps > 65 else 60.0
    return min(pool, key=lambda m: abs(float(m[3]) - want_fps))


def ensure_abnt2():
    try:
        subprocess.run(
            ["gsettings", "set", "org.gnome.desktop.input-sources", "sources", "[('xkb', 'br')]"],
            capture_output=True,
            timeout=2,
        )
    except Exception:
        pass


def cmd_start():
    req_w = int(os.environ.get("SUNSHINE_CLIENT_WIDTH", "1920") or 1920)
    req_h = int(os.environ.get("SUNSHINE_CLIENT_HEIGHT", "1080") or 1080)
    req_fps = int(os.environ.get("SUNSHINE_CLIENT_FPS", "60") or 60)
    log(f"START requested: {req_w}x{req_h}@{req_fps}")

    bd = get_backlight_dir()
    cur_br = read_int(os.path.join(bd, "brightness"), 40000) if bd else -1
    max_br = read_int(os.path.join(bd, "max_brightness"), 65535) if bd else 65535
    if cur_br <= 0:
        cur_br = max_br

    phys_conn = "eDP-1"
    phys_mode = "1920x1080@144.000"
    try:
        proxy = get_mutter_proxy()
        serial, monitors, _, _ = get_state(proxy)
        edp_modes = None
        for minfo, modes, mprops in monitors:
            if mprops.get("is-builtin", False) or minfo[0].startswith(PHYSICAL_PREFIX):
                phys_conn = minfo[0]
                edp_modes = modes
                for m in modes:
                    if m[6].get("is-current", False):
                        phys_mode = m[0]
                        break
                break

        if not os.path.exists(STATE_FILE):
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"phys_conn": phys_conn, "phys_mode": phys_mode, "brightness": cur_br}, f)

        if edp_modes:
            best = pick_edp_mode(edp_modes, req_w, req_h, req_fps)
            if best[0] != phys_mode:
                log(f"Setting {phys_conn} mode -> {best[0]}")
                apply_single_monitor(proxy, serial, phys_conn, best[0], scale=1.0)
    except Exception as e:
        log(f"Mutter mode check warning: {e}")

    # Turn OFF physical laptop backlight (pitch black privacy, zero-copy KMS stays alive!)
    if bd:
        log(f"Blanking laptop backlight ({bd}: brightness=0, bl_power=4, saved={cur_br})")
        sudo_write(os.path.join(bd, "brightness"), "0")
        sudo_write(os.path.join(bd, "bl_power"), "4")

    ensure_abnt2()
    log("START completed cleanly")


def cmd_stop(lock_screen: bool = True):
    log(f"STOP requested (lock={lock_screen})")
    prev = {"phys_conn": "eDP-1", "phys_mode": "1920x1080@144.000", "brightness": -1}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                prev.update(json.load(f))
        except Exception:
            pass

    bd = get_backlight_dir()
    if bd:
        max_br = read_int(os.path.join(bd, "max_brightness"), 65535)
        restore_br = prev.get("brightness", -1)
        if restore_br <= 0:
            restore_br = max_br
        log(f"Restoring laptop backlight ({bd}: bl_power=0, brightness={restore_br})")
        sudo_write(os.path.join(bd, "bl_power"), "0")
        sudo_write(os.path.join(bd, "brightness"), str(restore_br))

    try:
        proxy = get_mutter_proxy()
        serial, monitors, _, _ = get_state(proxy)
        phys_conn = prev["phys_conn"]
        phys_mode = prev["phys_mode"]
        cur_mode = None
        for minfo, modes, mprops in monitors:
            if minfo[0] == phys_conn or mprops.get("is-builtin", False):
                phys_conn = minfo[0]
                for m in modes:
                    if m[6].get("is-current", False):
                        cur_mode = m[0]
                ids = [m[0] for m in modes]
                if phys_mode not in ids and ids:
                    phys_mode = ids[0]
                break
        if phys_mode and phys_mode != cur_mode:
            log(f"Restoring {phys_conn} mode -> {phys_mode}")
            apply_single_monitor(proxy, serial, phys_conn, phys_mode, scale=1.0)
    except Exception as e:
        log(f"Error restoring physical mode: {e}")

    try:
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
    except OSError:
        pass

    if lock_screen:
        log("Locking laptop session (RDP privacy)")
        subprocess.run(["loginctl", "lock-session"], capture_output=True, timeout=3)
    log("STOP completed cleanly")


def main():
    if len(sys.argv) < 2:
        print("Usage: sunshine-rdp-display start | stop [--no-lock]")
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "start":
        cmd_start()
    elif cmd == "stop":
        lock = "--no-lock" not in sys.argv
        cmd_stop(lock_screen=lock)
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(2)


if __name__ == "__main__":
    main()
