#!/usr/bin/env python3
"""
Sunshine RDP-Like Display & Privacy Controller for Ubuntu 24.04 GNOME Wayland.
- On Moonlight connect (`start`):
  1. Enables kernel VKMS virtual display (`Virtual-1`)
  2. Picks the best resolution & refresh rate matching SUNSHINE_CLIENT_WIDTH/HEIGHT/FPS
  3. Disables the physical laptop screen (`eDP-1`) -> 100% black/off for RDP privacy
  4. Ensures ABNT2 (br) keyboard layout is active
- On Moonlight disconnect (`stop`):
  1. Restores physical laptop screen (`eDP-1`) at its previous mode & brightness
  2. Disconnects `Virtual-1` so the desktop stays single-monitor
  3. Locks the GNOME session (`loginctl lock-session`), just like Windows RDP
"""
import glob
import json
import os
import subprocess
import sys
import time

STATE_FILE = "/tmp/sunshine-rdp-state.json"
LOG_FILE = "/tmp/sunshine-rdp-display.log"
VIRTUAL_CONN = "Virtual-1"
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


def find_virtual_status_path():
    for p in sorted(glob.glob(f"/sys/class/drm/card*-{VIRTUAL_CONN}/status")):
        return p
    return None


def set_virtual_status(val: str) -> bool:
    path = find_virtual_status_path()
    if not path and val == "on":
        subprocess.run(["sudo", "-n", "modprobe", "vkms"], capture_output=True, timeout=5)
        time.sleep(0.4)
        path = find_virtual_status_path()
    if not path:
        log(f"Virtual connector {VIRTUAL_CONN} not found in /sys/class/drm")
        return False
    r = subprocess.run(
        ["sudo", "-n", "tee", path],
        input=f"{val}\n",
        text=True,
        capture_output=True,
        timeout=5,
    )
    if r.returncode != 0:
        log(f"Failed setting {path}={val}: {r.stderr.strip()}")
        return False
    log(f"Set {path} -> {val}")
    return True


def get_backlight_paths():
    return sorted(glob.glob("/sys/class/backlight/*"))


def read_backlight() -> int:
    for bd in get_backlight_paths():
        try:
            with open(os.path.join(bd, "brightness"), "r", encoding="utf-8") as f:
                return int(f.read().strip())
        except OSError:
            pass
    return -1


def write_backlight(val: int):
    if val < 0:
        return
    for bd in get_backlight_paths():
        p = os.path.join(bd, "brightness")
        if os.path.exists(p):
            subprocess.run(["sudo", "-n", "tee", p], input=f"{val}\n", text=True, capture_output=True, timeout=3)
            return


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
    params = GLib.Variant(
        "(uua(iiduba(ssa{sv}))a{sv})",
        (serial, 1, [(0, 0, float(scale), 0, True, [(conn, mode_id, {})])], {}),
    )
    proxy.call_sync("ApplyMonitorsConfig", params, Gio.DBusCallFlags.NONE, 4000, None)


def pick_best_mode(modes, req_w: int, req_h: int, req_fps: int):
    # 1. Exact WxH match -> closest FPS (prefer >= req_fps if tie)
    exact = [m for m in modes if m[1] == req_w and m[2] == req_h]
    if exact:
        return min(exact, key=lambda m: (abs(float(m[3]) - float(req_fps)), -float(m[3])))

    # 2. Same aspect ratio (within 3%) -> closest resolution area, then FPS
    req_ratio = req_w / max(1, req_h)
    req_area = req_w * req_h
    same_ar = [m for m in modes if abs((m[1] / max(1, m[2])) - req_ratio) <= 0.04 and m[1] >= 1280]
    if same_ar:
        return min(same_ar, key=lambda m: (abs(m[1] * m[2] - req_area), abs(float(m[3]) - float(req_fps))))

    # 3. Closest total resolution area >= 1280w
    big = [m for m in modes if m[1] >= 1280] or modes
    return min(big, key=lambda m: (abs(m[1] * m[2] - req_area), abs(float(m[3]) - float(req_fps))))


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
    req_w = int(os.environ.get("SUNSHINE_CLIENT_WIDTH", "2560") or 2560)
    req_h = int(os.environ.get("SUNSHINE_CLIENT_HEIGHT", "1440") or 1440)
    req_fps = int(os.environ.get("SUNSHINE_CLIENT_FPS", "60") or 60)
    log(f"START requested: {req_w}x{req_h}@{req_fps}")

    proxy = get_mutter_proxy()
    serial, monitors, logical, _ = get_state(proxy)

    # Save current physical display mode & brightness for clean restore
    phys_conn = "eDP-1"
    phys_mode = "1920x1080@144.000"
    for minfo, modes, mprops in monitors:
        if mprops.get("is-builtin", False) or minfo[0].startswith(PHYSICAL_PREFIX):
            phys_conn = minfo[0]
            for m in modes:
                if m[6].get("is-current", False):
                    phys_mode = m[0]
                    break
            break

    prev_state = {
        "phys_conn": phys_conn,
        "phys_mode": phys_mode,
        "brightness": read_backlight(),
    }
    if not os.path.exists(STATE_FILE):
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(prev_state, f)

    # Enable VKMS Virtual-1
    if not set_virtual_status("on"):
        log("Aborting virtual switch (Virtual-1 unavailable)")
        return

    # Wait for Mutter to register Virtual-1
    virt_modes = None
    for _ in range(25):
        serial, monitors, logical, _ = get_state(proxy)
        for minfo, modes, _ in monitors:
            if minfo[0] == VIRTUAL_CONN and modes:
                virt_modes = modes
                break
        if virt_modes:
            break
        time.sleep(0.15)

    if not virt_modes:
        log("Timed out waiting for Mutter to detect Virtual-1")
        return

    best = pick_best_mode(virt_modes, req_w, req_h, req_fps)
    log(f"Switching Mutter to ONLY {VIRTUAL_CONN} mode={best[0]} ({best[1]}x{best[2]}@{best[3]:.2f}Hz) — blanking {phys_conn}")
    apply_single_monitor(proxy, serial, VIRTUAL_CONN, best[0], scale=1.0)
    ensure_abnt2()
    # Small pause so Sunshine KMS enumerates the new active Virtual-1 cleanly
    time.sleep(0.4)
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

    try:
        proxy = get_mutter_proxy()
        serial, monitors, _, _ = get_state(proxy)
        phys_conn = prev["phys_conn"]
        phys_mode = prev["phys_mode"]
        # Validate mode still exists on physical monitor
        for minfo, modes, mprops in monitors:
            if minfo[0] == phys_conn or mprops.get("is-builtin", False):
                phys_conn = minfo[0]
                ids = [m[0] for m in modes]
                if phys_mode not in ids and ids:
                    phys_mode = ids[0]
                break
        log(f"Restoring physical display {phys_conn} mode={phys_mode}")
        apply_single_monitor(proxy, serial, phys_conn, phys_mode, scale=1.0)
    except Exception as e:
        log(f"Error restoring physical display via Mutter: {e}")

    if prev.get("brightness", -1) > 0:
        write_backlight(prev["brightness"])

    set_virtual_status("off")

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
