#!/usr/bin/env python3
"""
Nitro Power for Linux (Ubuntu 24.04) — Acer Nitro 5 AN515-44 (Ryzen 5 4600H + GTX 1650)
Port nativo em PyQt6 com a mesma estetica Matte Carbon + Nitro Orange do NitroPower Windows:
- Telemetria nativa sysfs (0% wakeup GTX 1650 via runtime_status) + SMU via ryzenadj
- Osciloscopio ao vivo (Bat W, APU W, CPU %) + Composicao da potencia (5 subsistemas)
- 6 modos atomicos (AUTO, ECO ULTRA 8W, ECO AGIL 9W, EQUILIBRADO 25W, DESEMPENHO 55W, MONSTRO 60W)
- Auto-MONSTRO ao conectar o carregador + retorno ao modo bateria ao desconectar
- Botao DETECCAO: ON / PAUSADA + System Tray dinamico com Watts ao vivo
- Controles finos: Hz (Wayland/X11), Brilho, Nucleos, Boost, EPP, ASPM, Plataforma, SMU e Ventoinhas Acer
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF, pyqtSignal, QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QAction
)
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QMenu,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QSystemTrayIcon, QVBoxLayout, QWidget
)

HELPER = "/usr/local/sbin/nitro-power-helper"
ICON_PATH = "/opt/nitro-power/nitro-power.svg"
STATE_DIR = os.path.expanduser("~/.local/share/nitro-power")
MODE_FILE = os.path.join(STATE_DIR, "manual-mode.txt")
PAUSED_FILE = os.path.join(STATE_DIR, "detect-paused.txt")
ASK_SOURCE_FILE = "/run/nitro-power-ask-source"
RESERVE_PCT = 5


def rescale_pct(raw_pct: int) -> int:
    return max(0, min(100, int(round((raw_pct - RESERVE_PCT) * 100.0 / (100 - RESERVE_PCT)))))

# Paleta identica ao Nitro Power Windows (Matte Carbon + Nitro Orange)
BG_CHASSIS = "#111113"
BG_PLATE = "#19191D"
BG_RECESS = "#0D0D10"
BORDER_LINE = "#2A2A32"
ACCENT_ORANGE = "#FF5722"
ACCENT_ORANGE_DIM = "#381B14"
SIG_GREEN = "#22C55E"
SIG_AMBER = "#F59E0B"
SIG_RED = "#EF4444"
SIG_BLUE = "#60A5FA"
SIG_GOLD = "#FBBF24"
SIG_CYAN = "#38BDF8"
SIG_VIOLET = "#A78BFA"
TXT_PRIMARY = "#F4F4F5"
TXT_MUTED = "#8E8E98"


@dataclass
class Preset:
    key: str
    title: str
    sub: str
    stapm_w: int
    fast_w: int
    tctl_c: int
    tdc_a: int
    edc_a: int
    power_saving: bool
    hz: int
    brightness: int
    cores: int
    boost: bool
    epp: str
    aspm: str
    nvme_eco: bool
    wifi_eco: bool
    usb_eco: bool
    pp_profile: str
    cpu_max_khz: int = 3000000
    igpu_dpm: str = "auto"
    abm: int = 0
    gtx_cap_mhz: int = 0


PRESETS: List[Preset] = [
    Preset("eco_ultra", "ECO ULTRA", "7W · 1.4GHz · GTX300", 7, 8, 68, 22, 30, True, 60, 15, 4, False, "power", "powersupersave", True, False, True, "power-saver", 1400000, "low", 4, 300),
    Preset("eco_agil", "ECO AGIL", "9W · 1.7GHz · GTX300", 9, 9, 72, 24, 32, True, 60, 20, 4, False, "balance_power", "powersupersave", True, False, True, "power-saver", 1700000, "cap700", 3, 300),
    Preset("equilibrado", "EQUILIBRADO", "25W · 3GHz · GTX1200", 25, 30, 82, 45, 65, False, 60, 50, 6, True, "balance_performance", "powersave", False, False, True, "balanced", 3000000, "auto", 1, 1200),
    Preset("desempenho", "DESEMPENHO", "55W · 6c · GTX FULL", 55, 62, 92, 75, 110, False, 144, 100, 6, True, "performance", "performance", False, False, False, "performance", 3000000, "auto", 0, 0),
    Preset("monstro", "MONSTRO", "60W · FREQ MAX · GTX FULL", 60, 68, 95, 80, 120, False, 144, 100, 6, True, "performance", "performance", False, False, False, "performance", 3000000, "auto", 0, 0),
]


def read_file(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


def run_helper(*args) -> dict:
    if not os.path.exists(HELPER):
        return {"ok": False, "error": "helper nao instalado"}
    try:
        r = subprocess.run(["sudo", "-n", HELPER, *[str(a) for a in args]], capture_output=True, text=True, timeout=6)
        txt = (r.stdout or "").strip()
        return json.loads(txt) if txt.startswith("{") else {"ok": r.returncode == 0}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def get_saved_mode() -> str:
    v = read_file(MODE_FILE, "auto").strip()
    return v or "auto"


def save_mode(key: str):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(MODE_FILE, "w", encoding="utf-8") as f:
        f.write(key or "auto")


def is_detect_paused() -> bool:
    return read_file(PAUSED_FILE, "0") == "1"


def set_detect_paused(paused: bool):
    os.makedirs(STATE_DIR, exist_ok=True)
    if paused:
        with open(PAUSED_FILE, "w", encoding="utf-8") as f:
            f.write("1")
    elif os.path.exists(PAUSED_FILE):
        try:
            os.remove(PAUSED_FILE)
        except OSError:
            pass


class LinuxHw:
    def __init__(self):
        self._prev_cpu: Optional[Tuple[int, int]] = None
        self._bat_dir = self._find_battery()
        self._ac_dir = self._find_ac()
        self._gtx_pci = self._find_gtx_pci()
        self._last_smu = {"available": False, "stapm_limit": -1, "stapm_value": -1, "fast_limit": -1, "fast_value": -1, "tctl_limit": -1, "tctl_value": -1}
        self._last_smu_ts = 0.0
        self._prev_rapl: Optional[Tuple[float, int, int]] = None
        self._last_rapl = {"ok": False, "pkg_w": -1.0, "core_w": -1.0}
        self._last_rapl_ts = 0.0
        self._last_gtx_smi_ts = 0.0
        self._last_gtx = {
            "label": "N/A", "busy": False, "sleeping": False,
            "watts": 0.0, "pstate": "", "temp_c": -1, "util": 0, "rtd3_supported": True,
        }
        self._last_chg = {
            "ok": False, "mode": "off", "label": "NORMAL (135W)", "keeper_alive": False,
            "inhibit": False, "ichg_ma": 2624, "ac_limit_w": 133.1, "bat_live_w": 0.0, "battery_limiter": -1,
        }
        self._last_chg_ts = 0.0
        self.fan_mode = "AUTO"
        self.active_preset: Optional[Preset] = None

    @staticmethod
    def _find_battery() -> Optional[str]:
        for p in sorted(glob.glob("/sys/class/power_supply/BAT*")):
            return p
        return None

    @staticmethod
    def _find_ac() -> Optional[str]:
        for p in sorted(glob.glob("/sys/class/power_supply/A*")):
            if read_file(os.path.join(p, "type")) == "Mains":
                return p
        return None

    @staticmethod
    def _find_gtx_pci() -> Optional[str]:
        for dev in glob.glob("/sys/bus/pci/devices/*"):
            if read_file(os.path.join(dev, "vendor")).lower() == "0x10de":
                cls = read_file(os.path.join(dev, "class")).lower()
                if cls.startswith("0x03"):  # VGA / 3D controller
                    return dev
        return None

    def read_battery(self) -> dict:
        ac = False
        if self._ac_dir:
            ac = read_file(os.path.join(self._ac_dir, "online")) == "1"
        if not self._bat_dir:
            return {"ac": ac, "charging": False, "watts": 0.0, "pct": 100, "raw_pct": 100, "volt": 0.0, "rem_wh": 0.0, "usable_wh": 0.0, "full_wh": 60.8, "hours": 0.0}
        status = read_file(os.path.join(self._bat_dir, "status"))
        charging = status == "Charging"
        if status in ("Charging", "Full", "Not charging") and not self._ac_dir:
            ac = True
        raw_pct = int(read_file(os.path.join(self._bat_dir, "capacity"), "0") or 0)
        pct = rescale_pct(raw_pct)
        volt_uv = int(read_file(os.path.join(self._bat_dir, "voltage_now"), "0") or 0)
        volt = volt_uv / 1e6
        p_uw = read_file(os.path.join(self._bat_dir, "power_now"))
        if p_uw.isdigit():
            watts = int(p_uw) / 1e6
        else:
            c_ua = int(read_file(os.path.join(self._bat_dir, "current_now"), "0") or 0)
            watts = abs(c_ua * volt_uv) / 1e12
        e_now = int(read_file(os.path.join(self._bat_dir, "energy_now"), "0") or 0)
        e_full = int(read_file(os.path.join(self._bat_dir, "energy_full"), "0") or 0)
        if e_now == 0:
            q_now = int(read_file(os.path.join(self._bat_dir, "charge_now"), "0") or 0)
            q_full = int(read_file(os.path.join(self._bat_dir, "charge_full"), "0") or 0)
            v_nom_uv = int(read_file(os.path.join(self._bat_dir, "voltage_min_design"), "0") or 0)
            v_nom = (v_nom_uv / 1e6) if v_nom_uv > 0 else (volt if volt > 0 else 15.4)
            rem_wh = (q_now * v_nom) / 1e6
            full_wh = (q_full * v_nom) / 1e6
        else:
            rem_wh = e_now / 1e6
            full_wh = e_full / 1e6
        usable_wh = max(0.0, rem_wh - (full_wh * RESERVE_PCT / 100.0))
        hours = (usable_wh / watts) if (not ac and watts > 0.5) else 0.0
        return {"ac": ac, "charging": charging, "watts": watts, "pct": pct, "raw_pct": raw_pct, "volt": volt, "rem_wh": rem_wh, "usable_wh": usable_wh, "full_wh": full_wh, "hours": hours}

    def read_gtx(self) -> dict:
        if not self._gtx_pci:
            return {"label": "N/A", "busy": False, "sleeping": False, "watts": 0.0, "pstate": "", "temp_c": -1, "util": 0, "rtd3_supported": False}
        st = read_file(os.path.join(self._gtx_pci, "power", "runtime_status"), "unknown")
        ps = read_file(os.path.join(self._gtx_pci, "power_state"), "D0")
        if st == "suspended" or ps in ("D3cold", "D3hot"):
            lbl = "D3cold · 0.0W" if ps == "D3cold" else "D3 SLEEP · 0.0W"
            self._last_gtx = {
                "label": lbl, "busy": False, "sleeping": True,
                "watts": 0.0, "pstate": ps if ps != "D0" else "D3", "temp_c": -1, "util": 0, "rtd3_supported": True,
            }
            return self._last_gtx

        pci_addr = os.path.basename(self._gtx_pci)
        pwr_txt = read_file(f"/proc/driver/nvidia/gpus/{pci_addr}/power", "")
        rtd3_ok = ("Runtime D3 status:" in pwr_txt and "Enabled" in pwr_txt)

        # CRITICO p/ D3cold: quando RTD3 esta ativo e runtime_usage == 0 (ou suspending),
        # NUNCA chamar nvidia-smi! Chamar nvidia-smi a cada 2s reinicia o timer do RTD3
        # e impede a GTX de dormir em D3cold (0.0W)!
        if rtd3_ok:
            rt_use = read_file(os.path.join(self._gtx_pci, "power", "runtime_usage"), "0")
            if st == "suspending" or rt_use == "0":
                self._last_gtx = {
                    "label": "D3 READY", "busy": False, "sleeping": False,
                    "watts": 0.0, "pstate": "P8", "temp_c": -1, "util": 0, "rtd3_supported": True,
                }
                return self._last_gtx

        # GPU acordada em uso real (ou RTD3 indisponivel): le dados reais do nvidia-smi
        now = time.monotonic()
        poll_interval = 12.0 if rtd3_ok else 2.0
        if now - self._last_gtx_smi_ts >= poll_interval or not self._last_gtx.get("pstate"):
            self._last_gtx_smi_ts = now
            pstate, watts, temp_c, util = "D0", 0.0, -1, 0
            if shutil.which("nvidia-smi"):
                try:
                    r = subprocess.run(
                        ["nvidia-smi", "--query-gpu=pstate,power.draw,temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits"],
                        capture_output=True, text=True, timeout=2,
                    )
                    parts = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
                    if len(parts) >= 4:
                        pstate = parts[0]
                        watts = float(parts[1]) if parts[1].replace(".", "", 1).isdigit() else 0.0
                        temp_c = int(float(parts[2])) if parts[2].replace(".", "", 1).isdigit() else -1
                        util = int(float(parts[3])) if parts[3].replace(".", "", 1).isdigit() else 0
                except Exception:
                    pass
            busy = (watts > 3.5) or (util > 5) or (pstate not in ("P8", "D3", ""))
            label = f"{pstate} · {watts:.1f}W" if watts > 0 else f"{pstate} ATIVA"
            self._last_gtx = {
                "label": label, "busy": busy, "sleeping": False,
                "watts": watts, "pstate": pstate, "temp_c": temp_c, "util": util, "rtd3_supported": rtd3_ok,
            }
        return self._last_gtx

    def read_real_apu_power(self) -> dict:
        # 1) RAPL real (0.01W precisao p/ package-0 e cores — funciona mesmo com Secure Boot ON!)
        now = time.monotonic()
        if now - self._last_rapl_ts >= 0.8:
            self._last_rapl_ts = now
            res = run_helper("read-rapl")
            if res.get("ok"):
                pkg_uj = res["pkg_uj"]
                core_uj = res["core_uj"]
                pkg_max = res.get("pkg_max", 0)
                core_max = res.get("core_max", 0)
                if self._prev_rapl:
                    t0, p0, c0 = self._prev_rapl
                    dt = now - t0
                    if dt > 0.2:
                        dp = pkg_uj - p0
                        if dp < 0 and pkg_max > 0:
                            dp += pkg_max
                        pkg_w = max(0.0, (dp / 1e6) / dt)
                        core_w = -1.0
                        if core_uj >= 0 and c0 >= 0:
                            dc = core_uj - c0
                            if dc < 0 and core_max > 0:
                                dc += core_max
                            core_w = max(0.0, min(pkg_w, (dc / 1e6) / dt))
                        if pkg_w <= 120.0:
                            self._last_rapl = {"ok": True, "pkg_w": pkg_w, "core_w": core_w}
                self._prev_rapl = (now, pkg_uj, core_uj)
        if self._last_rapl.get("ok"):
            return self._last_rapl
        # 2) Fallback: amdgpu hwmon power1_input (PPT real do kernel em uW)
        for hw in glob.glob("/sys/class/hwmon/hwmon*"):
            if read_file(os.path.join(hw, "name")).lower() == "amdgpu":
                pw = read_file(os.path.join(hw, "power1_input"))
                if pw.isdigit():
                    return {"ok": True, "pkg_w": int(pw) / 1e6, "core_w": -1.0}
        return {"ok": False, "pkg_w": -1.0, "core_w": -1.0}

    def read_cpu(self) -> Tuple[float, int, int]:
        pct = 0.0
        try:
            line = read_file("/proc/stat").splitlines()[0].split()
            vals = [int(x) for x in line[1:9]]
            idle = vals[3] + vals[4]
            total = sum(vals)
            if self._prev_cpu:
                dt = total - self._prev_cpu[0]
                di = idle - self._prev_cpu[1]
                if dt > 0:
                    pct = max(0.0, min(100.0, 100.0 * (dt - di) / dt))
            self._prev_cpu = (total, idle)
        except Exception:
            pass
        freqs = []
        online = 0
        for cpud in glob.glob("/sys/devices/system/cpu/cpu[0-9]*"):
            on_p = os.path.join(cpud, "online")
            if not os.path.exists(on_p) or read_file(on_p) == "1":
                online += 1
                f = read_file(os.path.join(cpud, "cpufreq", "scaling_cur_freq"))
                if f.isdigit():
                    freqs.append(int(f) // 1000)
        mhz = int(sum(freqs) / len(freqs)) if freqs else 0
        cores = max(1, min(6, (online + 1) // 2))
        return (pct, mhz, cores)

    def read_temp_and_fans(self) -> Tuple[float, int, int]:
        temp_c = 0.0
        cpu_rpm, gpu_rpm = -1, -1
        for hw in glob.glob("/sys/class/hwmon/hwmon*"):
            name = read_file(os.path.join(hw, "name")).lower()
            if name in ("k10temp", "amdgpu"):
                t = read_file(os.path.join(hw, "temp1_input"))
                if t.isdigit() and (name == "k10temp" or temp_c == 0.0):
                    temp_c = int(t) / 1000.0
            if "acer" in name:
                f1 = read_file(os.path.join(hw, "fan1_input"))
                f2 = read_file(os.path.join(hw, "fan2_input"))
                if f1.isdigit():
                    cpu_rpm = int(f1)
                if f2.isdigit():
                    gpu_rpm = int(f2)
        return (temp_c, cpu_rpm, gpu_rpm)

    def read_brightness(self) -> int:
        for bd in glob.glob("/sys/class/backlight/*"):
            cur = read_file(os.path.join(bd, "brightness"))
            mx = read_file(os.path.join(bd, "max_brightness"))
            if cur.isdigit() and mx.isdigit() and int(mx) > 0:
                return int(round(100.0 * int(cur) / int(mx)))
        return 50

    def _mutter_get_state(self):
        try:
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            proxy = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None,
                "org.gnome.Mutter.DisplayConfig",
                "/org/gnome/Mutter/DisplayConfig",
                "org.gnome.Mutter.DisplayConfig",
                None,
            )
            return proxy, proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 2000, None).unpack()
        except Exception:
            return None, None

    def read_hz(self) -> int:
        # 1) Nativo GNOME Wayland via org.gnome.Mutter.DisplayConfig
        _, state = self._mutter_get_state()
        if state:
            try:
                _, monitors, _, _ = state
                for mon_info, modes, props in monitors:
                    if props.get("is-builtin", False) or mon_info[0].startswith("eDP"):
                        for mode in modes:
                            if mode[6].get("is-current", False):
                                return int(round(float(mode[3])))
            except Exception:
                pass
        # 2) Fallback xrandr (X11 / XWayland)
        if shutil.which("xrandr"):
            try:
                r = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=2)
                m = re.search(r"(\d+\.\d+)\*", r.stdout)
                if m:
                    return int(round(float(m.group(1))))
            except Exception:
                pass
        return 60

    @staticmethod
    def _is_screen_locked() -> bool:
        try:
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            res = bus.call_sync(
                "org.gnome.ScreenSaver",
                "/org/gnome/ScreenSaver",
                "org.gnome.ScreenSaver",
                "GetActive",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            return bool(res.unpack()[0])
        except Exception:
            return False

    def set_hz(self, hz: int) -> bool:
        # NUNCA mexer no ApplyMonitorsConfig com a tela bloqueada (evita drmModeAtomicCommit / travar desbloqueio apos suspend!)
        if self._is_screen_locked():
            return False
        # 1) Nativo GNOME Wayland via org.gnome.Mutter.DisplayConfig.ApplyMonitorsConfig
        proxy, state = self._mutter_get_state()
        if proxy and state:
            try:
                from gi.repository import Gio, GLib
                serial, monitors, logical_monitors, _ = state
                builtin_conn = None
                target_mode_id = None
                cur_w, cur_h = 1920, 1080
                current_modes = {}
                for mon_info, modes, props in monitors:
                    conn = mon_info[0]
                    for m in modes:
                        if m[6].get("is-current", False):
                            current_modes[conn] = m[0]
                            if props.get("is-builtin", False) or conn.startswith("eDP"):
                                builtin_conn = conn
                                cur_w, cur_h = m[1], m[2]
                    if props.get("is-builtin", False) or conn.startswith("eDP"):
                        builtin_conn = conn
                        candidates = [m for m in modes if m[1] == cur_w and m[2] == cur_h]
                        if candidates:
                            best = min(candidates, key=lambda m: abs(float(m[3]) - float(hz)))
                            target_mode_id = best[0]
                if builtin_conn and target_mode_id:
                    # NUNCA mexer no ApplyMonitorsConfig se eDP-1 estiver desligado (Moonlight/HDMI-1)
                    # ou espelhado com outro monitor (trocar só o Hz do eDP-1 no espelho derruba o eDP-1!)
                    edp_active = False
                    edp_mirrored = False
                    for _lx, _ly, _sc, _tr, _pr, mon_list, _lp in logical_monitors:
                        conns = [mi[0] for mi in mon_list]
                        if builtin_conn in conns:
                            edp_active = True
                            if len(conns) > 1:
                                edp_mirrored = True
                    if not edp_active or edp_mirrored:
                        return False
                    if current_modes.get(builtin_conn) == target_mode_id:
                        return True
                    new_logical = []
                    for lx, ly, scale, transform, primary, mon_list, _lprops in logical_monitors:
                        cfg_mons = []
                        for minfo in mon_list:
                            conn = minfo[0]
                            mid = target_mode_id if conn == builtin_conn else current_modes.get(conn)
                            if mid:
                                cfg_mons.append((conn, mid, {}))
                        if cfg_mons:
                            new_logical.append((lx, ly, scale, transform, primary, cfg_mons))
                    params = GLib.Variant(
                        "(uua(iiduba(ssa{sv}))a{sv})",
                        (serial, 1, new_logical, {}),
                    )
                    proxy.call_sync("ApplyMonitorsConfig", params, Gio.DBusCallFlags.NONE, 3000, None)
                    return True
            except Exception:
                pass
        # 2) Fallback X11 / gnome-randr
        if shutil.which("xrandr") and os.environ.get("XDG_SESSION_TYPE") != "wayland":
            try:
                r = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=2)
                out_m = re.search(r"^(\S+)\s+connected", r.stdout, re.MULTILINE)
                if out_m:
                    subprocess.run(["xrandr", "--output", out_m.group(1), "--mode", "1920x1080", "--rate", str(hz)], capture_output=True, timeout=3)
                    return True
            except Exception:
                pass
        if shutil.which("gnome-randr"):
            try:
                subprocess.run(["gnome-randr", "modify", "eDP-1", "--mode", f"1920x1080@{hz}"], capture_output=True, timeout=3)
                return True
            except Exception:
                pass
        return False

    def read_smu(self, force: bool = False) -> dict:
        now = time.monotonic()
        # Se Secure Boot lockdown bloqueou /dev/mem, evita spam de sudo a cada 1.5s (recheca a cada 60s)
        interval = 60.0 if (self._last_smu.get("lockdown") and not self._last_smu.get("available")) else 2.0
        if force or (now - self._last_smu_ts >= interval):
            self._last_smu_ts = now
            res = run_helper("read-smu")
            if res.get("available") or res.get("lockdown"):
                self._last_smu = res
        return self._last_smu

    def read_charger_fast(self) -> dict:
        """Le estado do charger-keeper via /run sem chamar sudo nem tocar no EC SMBus."""
        st_path = "/run/nitro-power-charger.json"
        pid_path = "/run/nitro-power-charger.pid"
        alive = False
        try:
            pid_s = read_file(pid_path, "")
            if pid_s.isdigit():
                cmd = read_file(f"/proc/{pid_s}/cmdline", "")
                alive = "charger-keeper" in cmd
        except Exception:
            alive = False
        if alive and os.path.exists(st_path):
            try:
                data = json.loads(read_file(st_path, "{}"))
                if isinstance(data, dict) and data.get("mode"):
                    out = dict(self._last_chg)
                    out.update(data)
                    out["keeper_alive"] = True
                    return out
            except Exception:
                pass
        return {
            "ok": self._last_chg.get("ok", False),
            "mode": "off",
            "label": "NORMAL (135W)",
            "keeper_alive": False,
            "inhibit": False,
            "ichg_ma": 2624,
            "ac_limit_w": 133.1,
            "bat_live_w": 0.0,
            "battery_limiter": self._last_chg.get("battery_limiter", -1),
        }

    def read_charger(self, force: bool = False) -> dict:
        now = time.monotonic()
        if force or (now - self._last_chg_ts >= 3.0):
            self._last_chg_ts = now
            res = run_helper("read-charger")
            if isinstance(res, dict) and ("mode" in res or "ok" in res):
                self._last_chg.update(res)
        return self._last_chg

    def read_sys_flags(self) -> dict:
        boost = read_file("/sys/devices/system/cpu/cpufreq/boost", "1") == "1"
        epp = read_file("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference", "")
        gov = read_file("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "schedutil")
        if not epp:
            epp = gov
        max_khz_s = read_file("/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq", "3000000")
        cpu_max_khz = int(max_khz_s) if max_khz_s.isdigit() else 3000000
        aspm_raw = read_file("/sys/module/pcie_aspm/parameters/policy", "[default]")
        m = re.search(r"\[([^\]]+)\]", aspm_raw)
        aspm = m.group(1) if m else "default"
        nvmes = glob.glob("/sys/block/nvme*/device/power/control")
        nvme_eco = all(read_file(p) == "auto" for p in nvmes) if nvmes else False
        usbs = glob.glob("/sys/bus/usb/devices/*/power/control")
        usb_eco = sum(1 for p in usbs if read_file(p) == "auto") > len(usbs) // 2 if usbs else False
        igpu_dpm = read_file("/sys/class/drm/card1/device/power_dpm_force_performance_level", "auto")
        abm_s = read_file("/sys/class/drm/card1-eDP-1/amdgpu/panel_power_savings", "-1")
        abm = int(abm_s) if abm_s.isdigit() else -1
        gtx_cap_s = read_file("/run/nitro-power-gtx-cap", "0")
        gtx_cap_mhz = int(gtx_cap_s) if gtx_cap_s.isdigit() else 0
        return {
            "boost": boost, "epp": epp, "gov": gov, "cpu_max_khz": cpu_max_khz,
            "aspm": aspm, "nvme_eco": nvme_eco, "usb_eco": usb_eco,
            "igpu_dpm": igpu_dpm, "abm": abm, "gtx_cap_mhz": gtx_cap_mhz,
        }

    def preset_hw_spec(self, p: Preset) -> dict:
        return {
            "cores": p.cores,
            "boost": p.boost,
            "epp": p.epp,
            "cpu_min_khz": 3000000 if p.key == "monstro" else 1400000,
            "cpu_max_khz": p.cpu_max_khz,
            "aspm": p.aspm,
            "nvme_eco": p.nvme_eco,
            "usb_eco": p.usb_eco,
            "igpu_dpm": p.igpu_dpm,
            "abm": p.abm,
            "gtx_cap_mhz": p.gtx_cap_mhz,
            "stapm_w": p.stapm_w,
            "fast_w": p.fast_w,
            "tctl_c": p.tctl_c,
            "tdc_a": p.tdc_a,
            "edc_a": p.edc_a,
            "power_saving": p.power_saving,
        }

    def apply_preset(self, p: Preset, lock_manual: bool = True, apply_brightness: bool = True):
        if lock_manual:
            save_mode(p.key)
        self.active_preset = p
        # powerprofilesctl ANTES do enforce-hw para nunca sobrescrever governor/ABM que aplicarmos!
        # No AN515-44 'performance' nao existe no power-profiles-daemon: cai p/ 'balanced' p/ nunca ficar preso em power-saver!
        if shutil.which("powerprofilesctl"):
            r = subprocess.run(["powerprofilesctl", "set", p.pp_profile], capture_output=True, timeout=3)
            if r.returncode != 0 and p.pp_profile == "performance":
                subprocess.run(["powerprofilesctl", "set", "balanced"], capture_output=True, timeout=3)
        # Aplicacao atomica + readback verificado em hardware (CPU cores/boost/gov/max_freq + SMU + Vega6 DPM + GTX lock + ASPM)
        run_helper("enforce-hw", json.dumps(self.preset_hw_spec(p)))
        if apply_brightness:
            run_helper("set-brightness", p.brightness)
        self.set_hz(p.hz)
        if p.key in ("desempenho", "monstro") and self.fan_mode.startswith("CUSTOM"):
            run_helper("set-fans", "AUTO", 0)
            self.fan_mode = "AUTO"
        self.read_smu(force=True)

    def apply_auto(self):
        save_mode("auto")
        bat = self.read_battery()
        target = PRESETS[4] if bat["ac"] else PRESETS[1]
        self.apply_preset(target, lock_manual=False, apply_brightness=False)


class OscilloscopeWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.hist_w: List[float] = []
        self.hist_apu: List[float] = []
        self.hist_cpu: List[float] = []
        self.hist_t: List[str] = []

    def push(self, bat_w: float, apu_w: float, cpu_pct: float, ts: str):
        self.hist_w.append(bat_w)
        self.hist_apu.append(apu_w)
        self.hist_cpu.append(cpu_pct)
        self.hist_t.append(ts)
        if len(self.hist_w) > 160:
            self.hist_w.pop(0); self.hist_apu.pop(0); self.hist_cpu.pop(0); self.hist_t.pop(0)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(0, 0, W, H, QColor(BG_RECESS))

        pad_l, pad_r, pad_t, pad_b = 46, 46, 12, 24
        pw, ph = W - pad_l - pad_r, H - pad_t - pad_b
        if pw < 40 or ph < 30:
            return
        if len(self.hist_w) < 2:
            p.setPen(QColor(TXT_MUTED))
            p.setFont(QFont("Monospace", 10))
            p.drawText(pad_l + 10, pad_t + ph // 2, "Coletando telemetria ao vivo...")
            return

        peak = max([20.0] + self.hist_w + self.hist_apu)
        max_w = 25.0 if peak <= 22 else 30.0 if peak <= 27 else 40.0 if peak <= 36 else 50.0 if peak <= 46 else 70.0

        # Grid + labels
        font_axis = QFont("Monospace", 8)
        p.setFont(font_axis)
        for i in range(5):
            frac = i / 4.0
            y = pad_t + (1.0 - frac) * ph
            p.setPen(QPen(QColor("#202028"), 1))
            p.drawLine(int(pad_l), int(y), int(pad_l + pw), int(y))
            p.setPen(QColor(TXT_MUTED))
            p.drawText(4, int(y + 4), f"{int(round(max_w * frac))}W")
            p.setPen(QColor(SIG_BLUE))
            p.drawText(int(pad_l + pw + 6), int(y + 4), f"{int(frac * 100)}%")

        # Meta 15W
        if max_w >= 16:
            y15 = pad_t + (1.0 - 15.0 / max_w) * ph
            pen15 = QPen(QColor(SIG_GREEN), 1.2, Qt.PenStyle.DashLine)
            p.setPen(pen15)
            p.drawLine(int(pad_l), int(y15), int(pad_l + pw), int(y15))

        n = len(self.hist_w)
        dx = pw / max(1, n - 1)

        def draw_series(vals: List[float], scale: float, color: str, width: float, fill: bool = False):
            path = QPainterPath()
            for i, v in enumerate(vals):
                x = pad_l + i * dx
                y = pad_t + (1.0 - max(0.0, min(scale, v)) / scale) * ph
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            if fill:
                fp = QPainterPath(path)
                fp.lineTo(pad_l + (n - 1) * dx, pad_t + ph)
                fp.lineTo(pad_l, pad_t + ph)
                fp.closeSubpath()
                grad = QLinearGradient(0, pad_t, 0, pad_t + ph)
                c1 = QColor(color); c1.setAlpha(65)
                c2 = QColor(color); c2.setAlpha(4)
                grad.setColorAt(0.0, c1); grad.setColorAt(1.0, c2)
                p.fillPath(fp, grad)
            p.setPen(QPen(QColor(color), width))
            p.drawPath(path)

        draw_series(self.hist_cpu, 100.0, SIG_BLUE, 1.4)
        draw_series(self.hist_apu, max_w, SIG_GOLD, 1.7)
        draw_series(self.hist_w, max_w, ACCENT_ORANGE, 2.2, fill=True)

        p.setPen(QColor(TXT_MUTED))
        p.setFont(font_axis)
        fm = QFontMetrics(font_axis)
        p.drawText(pad_l, H - 6, self.hist_t[0])
        right_lbl = f"{self.hist_t[-1]} (agora)"
        rw = fm.horizontalAdvance(right_lbl)
        p.drawText(max(pad_l + 60, pad_l + pw - rw), H - 6, right_lbl)


class BreakdownWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.items: List[Tuple[str, float, str]] = []
        self.total = 0.0
        self.tip = "Coletando telemetria..."
        self.tip_color = SIG_GREEN

    def update_data(self, items, total: float, tip: str, tip_color: str):
        self.items = items
        self.total = total
        self.tip = tip
        self.tip_color = tip_color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(0, 0, W, H, QColor(BG_RECESS))
        if not self.items:
            return

        # Barra empilhada topo
        bx, by, bw, bh = 8, 6, W - 16, 12
        p.fillRect(bx, by, bw, bh, QColor("#1F1F26"))
        tot = max(0.1, sum(x[1] for x in self.items))
        cx = float(bx)
        for _, val, col in self.items:
            sw = (val / tot) * bw
            if sw >= 1:
                p.fillRect(QRectF(cx, by, sw, bh), QColor(col))
                cx += sw

        top_y = 28
        bot_reserve = 26
        avail_h = max(120, H - top_y - bot_reserve)
        row_h = min(44, max(24, avail_h // max(1, len(self.items))))
        y = top_y

        row_font = QFont("Monospace", 9)
        p.setFont(row_font)
        fm = QFontMetrics(row_font)
        for label, val, col in self.items:
            pct = int(round(100.0 * val / tot))
            val_txt = f"{val:.1f}W ({pct}%)"
            vw = fm.horizontalAdvance(val_txt)
            p.setPen(QColor(col))
            p.drawText(10, y + 12, f"● {label}")
            p.setPen(QColor(TXT_PRIMARY))
            p.drawText(max(120, W - 10 - vw), y + 12, val_txt)
            # mini bar com espaco limpo abaixo do texto
            bar_y = y + 18
            p.fillRect(10, bar_y, W - 20, 5, QColor("#23232C"))
            fw = max(2, int((val / tot) * (W - 20))) if val > 0.05 else 0
            if fw:
                p.fillRect(10, bar_y, fw, 5, QColor(col))
            y += row_h

        p.setPen(QColor(self.tip_color))
        p.setFont(QFont("Monospace", 8))
        p.drawText(10, H - 8, self.tip)


class Signals(QObject):
    status = pyqtSignal(str)
    refresh = pyqtSignal()
    set_hz = pyqtSignal(int)
    ac_event = pyqtSignal(bool)
    resumed = pyqtSignal()


class SourceChoiceDialog(QDialog):
    def __init__(self, raw_pct: int, usable_pct: int, parent=None):
        super().__init__(parent)
        self.choice = None
        self.setWindowTitle("Nitro Power — Escolher Fonte de Energia")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setFixedWidth(480)
        self.setStyleSheet(f"""
            QDialog {{ background: {BG_CHASSIS}; color: {TXT_PRIMARY}; font-family: 'Ubuntu', 'Segoe UI', sans-serif; border: 1px solid {ACCENT_ORANGE}; }}
            QLabel {{ background: transparent; color: {TXT_PRIMARY}; }}
            QPushButton {{ background: {BG_PLATE}; color: {TXT_PRIMARY}; border: 1px solid {BORDER_LINE}; border-radius: 6px; padding: 12px 14px; font-weight: bold; text-align: left; font-size: 13px; }}
            QPushButton:hover {{ background: #22222A; }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("QUAL FONTE VOCE VAI USAR AGORA?")
        hdr.setStyleSheet(f"color: {ACCENT_ORANGE}; font-family: Monospace; font-size: 15px; font-weight: bold;")
        lay.addWidget(hdr)

        info = QLabel(
            f"Bateria atual: {usable_pct}% util ({raw_pct}% real · reserva de {RESERVE_PCT}%).\n"
            "O CI BQ24780S ja esta pre-armado em BYPASS 0W (AC <= 20.5W) por seguranca — "
            "pode plugar a Power Bank tranquilo ou liberar a fonte 135W abaixo:"
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color: {TXT_MUTED}; font-size: 12px;")
        lay.addWidget(info)

        b_bp = QPushButton("POWER BANK 30W · BYPASS 0W BAT\nMantem 0W na bateria · AC <= 20.5W · Modo ECO ULTRA")
        b_bp.setStyleSheet(f"QPushButton {{ background: #12241A; border: 1px solid {SIG_GREEN}; color: {TXT_PRIMARY}; padding: 12px; border-radius: 6px; text-align: left; font-weight: bold; }} QPushButton:hover {{ background: #183324; }}")
        b_bp.clicked.connect(lambda: self._pick("bypass_25w"))
        lay.addWidget(b_bp)

        b_slow = QPushButton("POWER BANK 30W · CARGA LENTA\nTeto AC <= 20.5W · carrega a bateria devagar (~6W) + ECO ULTRA")
        b_slow.setStyleSheet(f"QPushButton {{ background: #10202B; border: 1px solid {SIG_CYAN}; color: {TXT_PRIMARY}; padding: 12px; border-radius: 6px; text-align: left; font-weight: bold; }} QPushButton:hover {{ background: #162E3D; }}")
        b_slow.clicked.connect(lambda: self._pick("limit_25w"))
        lay.addWidget(b_slow)

        b_ac = QPushButton("FONTE ORIGINAL 135W · TACAR FOGO (NORMAL)\nLibera carga rapida 135W no CI e volta pro modo normal / MONSTRO")
        b_ac.setStyleSheet(f"QPushButton {{ background: {ACCENT_ORANGE_DIM}; border: 1px solid {ACCENT_ORANGE}; color: {TXT_PRIMARY}; padding: 12px; border-radius: 6px; text-align: left; font-weight: bold; }} QPushButton:hover {{ background: #4D241A; }}")
        b_ac.clicked.connect(lambda: self._pick("off"))
        lay.addWidget(b_ac)

    def _pick(self, mode: str):
        self.choice = mode
        self.accept()


class NitroPowerWindow(QMainWindow):
    def __init__(self, start_hidden: bool = False):
        super().__init__()
        self.hw = LinuxHw()
        self.sig = Signals()
        self.sig.status.connect(lambda m: self.lbl_status.setText(m))
        self.sig.refresh.connect(self.refresh_tick)
        self.sig.set_hz.connect(lambda hz: self.hw.set_hz(hz))
        self.sig.ac_event.connect(self._on_dbus_ac_event)
        self.sig.resumed.connect(self._on_system_resumed)

        self.detect_paused = is_detect_paused()
        self.last_ac: Optional[bool] = None
        self.pre_ac_mode = "eco_agil"
        self.ac_auto_monstro = False
        self.real_exit = False
        self.mode_btns = {}
        self.hz_btns = {}
        self.core_btns = {}
        self.boost_btns = {}
        self.epp_btns = {}
        self.aspm_btns = {}
        self.gtx_btns = {}
        self.fan_btns = {}
        self.chg_btns = {}
        self.btn_bat80 = None
        self._ask_dialog_open = False
        self._win_bat: List[float] = []
        self._win_apu: List[float] = []
        self._win_gtx: List[float] = []

        self.setWindowTitle("Nitro Power Linux  —  Acer Nitro 5 AN515-44 (Ryzen 5 4600H + GTX 1650)")
        if os.path.exists(ICON_PATH):
            self.setWindowIcon(QIcon(ICON_PATH))
        self.resize(1180, 780)
        self.setMinimumSize(960, 680)
        self.setStyleSheet(f"""
            QMainWindow {{ background: {BG_CHASSIS}; color: {TXT_PRIMARY}; font-family: 'Ubuntu', 'Segoe UI', sans-serif; }}
            QWidget#centralRoot, QWidget#scrollBody, QScrollArea {{ background: {BG_CHASSIS}; color: {TXT_PRIMARY}; font-family: 'Ubuntu', 'Segoe UI', sans-serif; }}
            QLabel {{ background: transparent; color: {TXT_PRIMARY}; }}
            QSlider {{ background: transparent; }}
            QFrame#card {{ background: {BG_PLATE}; border: 1px solid {BORDER_LINE}; border-radius: 6px; }}
            QFrame#recess {{ background: {BG_RECESS}; border: 1px solid {BORDER_LINE}; border-radius: 6px; }}
            QPushButton {{ background: {BG_PLATE}; color: {TXT_PRIMARY}; border: 1px solid {BORDER_LINE}; border-radius: 5px; padding: 6px 10px; font-weight: 600; }}
            QPushButton:hover {{ border-color: {ACCENT_ORANGE}; background: #222229; }}
            QPushButton[active="true"] {{ background: {ACCENT_ORANGE_DIM}; border: 1px solid {ACCENT_ORANGE}; border-top: 3px solid {ACCENT_ORANGE}; color: {TXT_PRIMARY}; }}
            QPushButton[subactive="true"] {{ background: {ACCENT_ORANGE_DIM}; border: 1px solid {ACCENT_ORANGE}; color: {ACCENT_ORANGE}; }}
            QSlider::groove:horizontal {{ height: 4px; background: #2A2A32; border-radius: 2px; }}
            QSlider::sub-page:horizontal {{ height: 4px; background: {ACCENT_ORANGE}; border-radius: 2px; }}
            QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {ACCENT_ORANGE}; }}
            QMenu {{ background: {BG_PLATE}; color: {TXT_PRIMARY}; border: 1px solid {BORDER_LINE}; }}
            QMenu::item:selected {{ background: {ACCENT_ORANGE_DIM}; color: {ACCENT_ORANGE}; }}
        """)

        self._build_ui()
        self._setup_tray()
        self._start_dbus_monitors()
        self._start_hw_watchdog()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_tick)
        self.timer.start(1000)

        if start_hidden:
            self.hide()
        self._apply_boot_preset(early_boot=start_hidden)
        self.refresh_tick()
        QTimer.singleShot(2200, self._check_ask_source)

    def _card(self) -> QFrame:
        f = QFrame()
        f.setObjectName("card")
        return f

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("centralRoot")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body_w = QWidget()
        body_w.setObjectName("scrollBody")
        body = QVBoxLayout(body_w)
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(10)
        scroll.setWidget(body_w)
        outer.addWidget(scroll, 1)

        # 1. Banner de modo + botao DETECCAO (altura fixa, nunca estica em tela cheia!)
        banner = self._card()
        banner.setFixedHeight(52)
        banner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bh = QHBoxLayout(banner)
        bh.setContentsMargins(14, 6, 14, 6)
        lbl_t = QLabel("MODO ATUAL:")
        lbl_t.setStyleSheet(f"color: {TXT_MUTED}; font-family: Monospace; font-size: 13px;")
        self.lbl_mode = QLabel("DETECTANDO...")
        self.lbl_mode.setStyleSheet(f"color: {ACCENT_ORANGE}; font-family: Monospace; font-size: 16px; font-weight: bold;")
        bh.addWidget(lbl_t); bh.addSpacing(6); bh.addWidget(self.lbl_mode); bh.addStretch()

        self.btn_detect = QPushButton()
        self.btn_detect.setFixedHeight(32)
        self.btn_detect.clicked.connect(self.toggle_detect)
        self._update_detect_visual()
        self.lbl_ctrl = QLabel("[ AUTO ]")
        self.lbl_ctrl.setStyleSheet(f"color: {SIG_GREEN}; font-family: Monospace; font-weight: bold;")
        bh.addWidget(self.btn_detect); bh.addSpacing(12); bh.addWidget(self.lbl_ctrl)
        body.addWidget(banner, 0)

        # 2. 5 Medidores Hardware (altura fixa compacta!)
        meters_row = QHBoxLayout()
        meters_row.setSpacing(10)
        self.m_watts, self.m_watts_sub = self._add_meter(meters_row, "CONSUMO BATERIA")
        self.m_apu, self.m_apu_sub = self._add_meter(meters_row, "APU RYZEN (SMU)")
        self.m_bat, self.m_bat_sub = self._add_meter(meters_row, "AUTONOMIA")
        self.m_gtx, self.m_gtx_sub = self._add_meter(meters_row, "NVIDIA GTX 1650")
        self.m_cpu, self.m_cpu_sub = self._add_meter(meters_row, "CPU / DISPLAY")
        body.addLayout(meters_row, 0)

        # 3. Graficos (60% Osciloscopio | 40% Composicao) — UNICA secao que expande em tela cheia!
        charts = QHBoxLayout()
        charts.setSpacing(10)

        g_card = QFrame(); g_card.setObjectName("recess")
        g_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        gv = QVBoxLayout(g_card); gv.setContentsMargins(12, 10, 12, 10); gv.setSpacing(6)
        self.lbl_gstats = QLabel("● Bat (W)   ● APU (W)   ● CPU (%)   -- 15W")
        self.lbl_gstats.setStyleSheet(f"font-family: Monospace; font-size: 11px; color: {TXT_MUTED};")
        self.scope = OscilloscopeWidget()
        gv.addWidget(self.lbl_gstats, 0); gv.addWidget(self.scope, 1)
        charts.addWidget(g_card, 60)

        b_card = QFrame(); b_card.setObjectName("recess")
        b_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        bv = QVBoxLayout(b_card); bv.setContentsMargins(12, 10, 12, 10); bv.setSpacing(6)
        self.lbl_btotal = QLabel("COMPOSICAO DO CONSUMO")
        self.lbl_btotal.setStyleSheet(f"font-family: Monospace; font-size: 11px; font-weight: bold; color: {ACCENT_ORANGE};")
        self.breakdown = BreakdownWidget()
        bv.addWidget(self.lbl_btotal, 0); bv.addWidget(self.breakdown, 1)
        charts.addWidget(b_card, 40)
        body.addLayout(charts, 1)

        # 4. 6 Modos Instantaneos (altura fixa!)
        modes_row = QHBoxLayout(); modes_row.setSpacing(8)
        b_auto = QPushButton("AUTO\nTomada / Bat")
        b_auto.setFixedHeight(54)
        b_auto.clicked.connect(lambda: self.trigger_mode("auto", "AUTO"))
        self.mode_btns["auto"] = b_auto
        modes_row.addWidget(b_auto)
        for p in PRESETS:
            btn = QPushButton(f"{p.title}\n{p.sub}")
            btn.setFixedHeight(54)
            btn.clicked.connect(lambda _, pr=p: self.trigger_mode(pr.key, pr.title))
            self.mode_btns[p.key] = btn
            modes_row.addWidget(btn)
        body.addLayout(modes_row, 0)

        # 5. Controles Finos (Tela/CPU + SMU/Plataforma/Fans — altura fixa limpa!)
        ctrl_grid = QHBoxLayout(); ctrl_grid.setSpacing(10)

        left = self._card()
        left.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lv = QVBoxLayout(left); lv.setContentsMargins(14, 10, 14, 10); lv.setSpacing(7)
        l_hdr = QLabel("TELA · NUCLEOS · BOOST · EPP · ASPM")
        l_hdr.setStyleSheet(f"color: {ACCENT_ORANGE}; font-family: Monospace; font-weight: bold; font-size: 12px;")
        lv.addWidget(l_hdr)

        hz_row = QHBoxLayout(); hz_row.setSpacing(6)
        for hz in (60, 144):
            b = QPushButton(f"{hz} Hz")
            b.clicked.connect(lambda _, h=hz: self.run_bg(f"Tela -> {h} Hz", lambda: self.hw.set_hz(h)))
            self.hz_btns[hz] = b
            hz_row.addWidget(b)
        lv.addLayout(hz_row)

        self.lbl_br = QLabel("Brilho: 50%")
        self.sl_br = QSlider(Qt.Orientation.Horizontal); self.sl_br.setRange(5, 100); self.sl_br.setValue(50)
        self.sl_br.valueChanged.connect(lambda v: self.lbl_br.setText(f"Brilho: {v}%"))
        self.sl_br.sliderReleased.connect(lambda: self.run_bg(f"Brilho -> {self.sl_br.value()}%", lambda: run_helper("set-brightness", self.sl_br.value())))
        lv.addWidget(self.lbl_br); lv.addWidget(self.sl_br)

        c_row = QHBoxLayout(); c_row.setSpacing(6)
        for c in (2, 3, 4, 5, 6):
            b = QPushButton(f"{c}c")
            b.clicked.connect(lambda _, nc=c: self.run_bg(f"{nc} nucleos", lambda: (save_mode("custom"), run_helper("set-cores", nc))))
            self.core_btns[c] = b
            c_row.addWidget(b)
        lv.addLayout(c_row)

        b_row = QHBoxLayout(); b_row.setSpacing(6)
        for lbl, val in (("BOOST OFF", 0), ("BOOST ON", 1)):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _, bv=val, bl=lbl: self.run_bg(bl, lambda: (save_mode("custom"), run_helper("set-boost", bv))))
            self.boost_btns[val] = b
            b_row.addWidget(b)
        lv.addLayout(b_row)

        epp_row = QHBoxLayout(); epp_row.setSpacing(6)
        for lbl, ev in (("EPP ECO", "power"), ("BAL", "balance_power"), ("PERF", "performance")):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _, e=ev, l=lbl: self.run_bg(l, lambda: (save_mode("custom"), run_helper("set-epp", e))))
            self.epp_btns[ev] = b
            epp_row.addWidget(b)
        lv.addLayout(epp_row)

        aspm_row = QHBoxLayout(); aspm_row.setSpacing(6)
        for lbl, av in (("ASPM OFF", "performance"), ("MED", "powersave"), ("MAX ECO", "powersupersave")):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _, a=av, l=lbl: self.run_bg(l, lambda: run_helper("set-aspm", a)))
            self.aspm_btns[av] = b
            aspm_row.addWidget(b)
        lv.addLayout(aspm_row)

        gtx_row = QHBoxLayout(); gtx_row.setSpacing(6)
        for lbl, cap in (("GTX 300MHz", 300), ("GTX 1200MHz", 1200), ("GTX FULL", 0)):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _, c=cap, l=lbl: self.run_bg(l, lambda: (save_mode("custom"), run_helper("set-gtx-cap", c))))
            self.gtx_btns[cap] = b
            gtx_row.addWidget(b)
        lv.addLayout(gtx_row)
        ctrl_grid.addWidget(left, 50)

        right = self._card()
        right.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        rv = QVBoxLayout(right); rv.setContentsMargins(14, 10, 14, 10); rv.setSpacing(7)
        r_hdr = QLabel("SMU RYZENADJ · PLATAFORMA · VENTOINHAS ACER")
        r_hdr.setStyleSheet(f"color: {ACCENT_ORANGE}; font-family: Monospace; font-weight: bold; font-size: 12px;")
        rv.addWidget(r_hdr)

        self.lbl_stapm = QLabel("STAPM Limit: 9 W")
        self.sl_stapm = QSlider(Qt.Orientation.Horizontal); self.sl_stapm.setRange(6, 62); self.sl_stapm.setValue(9)
        self.sl_stapm.valueChanged.connect(lambda v: self.lbl_stapm.setText(f"STAPM Limit: {v} W"))
        self.lbl_tctl = QLabel("Tctl Max: 72 C")
        self.sl_tctl = QSlider(Qt.Orientation.Horizontal); self.sl_tctl.setRange(60, 95); self.sl_tctl.setValue(72)
        self.sl_tctl.valueChanged.connect(lambda v: self.lbl_tctl.setText(f"Tctl Max: {v} C"))
        btn_smu = QPushButton("APLICAR SMU EM TEMPO REAL")
        btn_smu.setStyleSheet(f"background: {ACCENT_ORANGE}; color: #111113; font-weight: bold; padding: 8px; border: none;")
        btn_smu.clicked.connect(lambda: self.run_bg(
            f"SMU {self.sl_stapm.value()}W @ {self.sl_tctl.value()}C",
            lambda: (save_mode("custom"), run_helper("apply-smu", self.sl_stapm.value(), min(68, self.sl_stapm.value() + 6), self.sl_tctl.value(), 0, 0, 1 if self.sl_stapm.value() <= 10 else 0))
        ))
        rv.addWidget(self.lbl_stapm); rv.addWidget(self.sl_stapm)
        rv.addWidget(self.lbl_tctl); rv.addWidget(self.sl_tctl)
        rv.addWidget(btn_smu)

        plat_row = QHBoxLayout(); plat_row.setSpacing(6)
        b_peco = QPushButton("PLATAFORMA ECO (NVMe+WiFi+USB)")
        b_peco.clicked.connect(lambda: self.run_bg("Plataforma ECO", lambda: run_helper("set-platform", 1, 1, 1)))
        b_pfull = QPushButton("PLATAFORMA FULL (ZERO ECO)")
        b_pfull.clicked.connect(lambda: self.run_bg("Plataforma FULL", lambda: run_helper("set-platform", 0, 0, 0)))
        plat_row.addWidget(b_peco); plat_row.addWidget(b_pfull)
        rv.addLayout(plat_row)

        self.lbl_rpm = QLabel("VENTOINHAS NITRO 5: CPU -- RPM · GPU -- RPM")
        self.lbl_rpm.setStyleSheet(f"color: {SIG_CYAN}; font-family: Monospace; font-size: 11px;")
        rv.addWidget(self.lbl_rpm)
        fan_row = QHBoxLayout(); fan_row.setSpacing(6)
        for fm, lbl in (("AUTO", "FAN AUTO"), ("MAX", "FAN MAX"), ("CUSTOM", "FAN 60%")):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _, m=fm, l=lbl: self.run_bg(l, lambda: (setattr(self.hw, "fan_mode", m), run_helper("set-fans", m, 60))))
            self.fan_btns[fm] = b
            fan_row.addWidget(b)
        rv.addLayout(fan_row)
        ctrl_grid.addWidget(right, 50)
        body.addLayout(ctrl_grid, 0)

        # 6. CI Carregador TI BQ24780S — Power Bank 30W / Bypass Bateria 0W / Limite AC
        chg_card = self._card()
        chg_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        cv = QVBoxLayout(chg_card); cv.setContentsMargins(14, 10, 14, 10); cv.setSpacing(7)
        chg_top = QHBoxLayout(); chg_top.setSpacing(8)
        c_hdr = QLabel("CI CARREGADOR TI BQ24780S · POWER BANK 30W / AC LIMIT")
        c_hdr.setStyleSheet(f"color: {ACCENT_ORANGE}; font-family: Monospace; font-weight: bold; font-size: 12px;")
        self.lbl_chg = QLabel("CI BQ24780S: lendo...")
        self.lbl_chg.setStyleSheet(f"color: {SIG_CYAN}; font-family: Monospace; font-size: 11px;")
        chg_top.addWidget(c_hdr); chg_top.addStretch(); chg_top.addWidget(self.lbl_chg)
        cv.addLayout(chg_top)

        chg_row = QHBoxLayout(); chg_row.setSpacing(8)
        for ck, clbl in (
            ("off", "NORMAL (135W)"),
            ("bypass_25w", "BYPASS 0W BAT (AC 20.5W + ECO)"),
            ("limit_25w", "CARGA LENTA (AC 20.5W + ECO)"),
        ):
            b = QPushButton(clbl)
            b.clicked.connect(lambda _, m=ck, l=clbl: self.set_charger_mode(m, l))
            self.chg_btns[ck] = b
            chg_row.addWidget(b)
        self.btn_bat80 = QPushButton("TRAVA 80%: --")
        self.btn_bat80.clicked.connect(self.toggle_bat_limiter)
        chg_row.addWidget(self.btn_bat80)
        cv.addLayout(chg_row)
        body.addWidget(chg_card, 0)

        # Rodape fixo, nunca cortado!
        self.lbl_status = QLabel("Pronto · Telemetria nativa Linux sysfs (0% wakeup GTX 1650)")
        self.lbl_status.setFixedHeight(28)
        self.lbl_status.setStyleSheet(f"background: {BG_RECESS}; border-top: 1px solid {BORDER_LINE}; padding: 4px 14px; font-family: Monospace; font-size: 11px; color: {TXT_MUTED};")
        outer.addWidget(self.lbl_status, 0)

    def _add_meter(self, row: QHBoxLayout, title: str) -> Tuple[QLabel, QLabel]:
        c = self._card()
        c.setFixedHeight(92)
        c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        v = QVBoxLayout(c); v.setContentsMargins(14, 10, 14, 10); v.setSpacing(3)
        t = QLabel(title); t.setStyleSheet(f"color: {TXT_MUTED}; font-size: 10px; font-weight: bold;")
        val = QLabel("--"); val.setStyleSheet("font-family: Monospace; font-size: 21px; font-weight: bold;")
        sub = QLabel("--"); sub.setStyleSheet(f"color: {TXT_MUTED}; font-size: 11px;")
        v.addWidget(t); v.addWidget(val); v.addWidget(sub)
        row.addWidget(c)
        return val, sub

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(self._make_tray_icon("NP", SIG_GREEN, False))
        menu = QMenu()
        a_open = QAction("Abrir Nitro Power", self); a_open.triggered.connect(self.show_window); menu.addAction(a_open)
        menu.addSeparator()
        a_auto = QAction("AUTO (Tomada / Bateria)", self); a_auto.triggered.connect(lambda: self.trigger_mode("auto", "AUTO")); menu.addAction(a_auto)
        for p in PRESETS:
            act = QAction(f"{p.title} ({p.sub})", self)
            act.triggered.connect(lambda _, pr=p: self.trigger_mode(pr.key, pr.title))
            menu.addAction(act)
        menu.addSeparator()
        a_bp = QAction("Power Bank 30W: BYPASS 0W BAT (+ ECO)", self)
        a_bp.triggered.connect(lambda: self.set_charger_mode("bypass_25w", "BYPASS 0W BAT (AC 25W + ECO)"))
        menu.addAction(a_bp)
        a_lim = QAction("Power Bank 30W: CARGA LENTA 25W (+ ECO)", self)
        a_lim.triggered.connect(lambda: self.set_charger_mode("limit_25w", "CARGA LENTA (AC 25W + ECO)"))
        menu.addAction(a_lim)
        a_norm = QAction("Carregador: NORMAL (135W)", self)
        a_norm.triggered.connect(lambda: self.set_charger_mode("off", "NORMAL (135W)"))
        menu.addAction(a_norm)
        a_ask = QAction("Escolher Fonte (Power Bank / 135W)...", self)
        a_ask.triggered.connect(lambda: self.show_source_choice_dialog(from_flag=False))
        menu.addAction(a_ask)
        menu.addSeparator()
        self.tray_detect_act = QAction("", self)
        self.tray_detect_act.triggered.connect(self.toggle_detect)
        menu.addAction(self.tray_detect_act)
        self._update_detect_visual()
        a_quit = QAction("Sair", self); a_quit.triggered.connect(self._quit_app); menu.addAction(a_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.toggle_window() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def _make_tray_icon(self, text: str, border_hex: str, gtx_awake: bool) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#14151A"))
        p.setPen(QPen(QColor(border_hex), 5.0))
        p.drawRoundedRect(4, 4, 56, 56, 12, 12)
        if gtx_awake:
            p.setBrush(QColor(ACCENT_ORANGE)); p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(44, 8, 12, 12)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(QFont("Monospace", 22 if len(text) <= 2 else 17, QFont.Weight.Bold))
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, text)
        p.end()
        return QIcon(pm)

    def show_window(self):
        self.showNormal(); self.activateWindow(); self.refresh_tick()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_window()

    def closeEvent(self, event):
        if not self.real_exit:
            event.ignore(); self.hide()

    def _quit_app(self):
        self.real_exit = True; self.tray.hide(); QApplication.quit()

    def toggle_detect(self):
        self.detect_paused = not self.detect_paused
        set_detect_paused(self.detect_paused)
        self._update_detect_visual()
        self.lbl_status.setText("ROTINA DE DETECCAO PAUSADA para testes" if self.detect_paused else "Rotina de deteccao REATIVADA (tomada -> MONSTRO)")

    def set_charger_mode(self, mode: str, label: str):
        self.lbl_status.setText(f"Aplicando CI Carregador: {label}...")
        def _w():
            t0 = time.monotonic()
            res = run_helper("charger-mode", mode)
            if mode != "off":
                # Ao ativar Power Bank 30W / Bypass, trava ECO ULTRA para nunca passar de 25W no AC!
                self.ac_auto_monstro = False
                self.hw.apply_preset(PRESETS[0], lock_manual=True, apply_brightness=False)
                self.sig.set_hz.emit(PRESETS[0].hz)
            self.hw.read_charger(force=True)
            ms = int((time.monotonic() - t0) * 1000)
            if res.get("ok"):
                self.sig.status.emit(f"CI BQ24780S -> {label} ativo ({ms} ms)!")
            else:
                self.sig.status.emit(f"Erro CI BQ24780S: {res.get('error', 'falha')}")
            self.sig.refresh.emit()
        threading.Thread(target=_w, daemon=True).start()

    def toggle_bat_limiter(self):
        cur = self.hw.read_charger().get("battery_limiter", 0)
        want = 0 if cur == 1 else 1
        self.run_bg(
            f"Trava 80% EC -> {'ON' if want else 'OFF'}",
            lambda: (run_helper("set-battery-limiter", want), self.hw.read_charger(force=True)),
        )

    def _check_ask_source(self):
        if self._ask_dialog_open:
            return
        if os.path.exists(ASK_SOURCE_FILE):
            self.show_source_choice_dialog(from_flag=True)

    def show_source_choice_dialog(self, from_flag: bool = False):
        if self._ask_dialog_open:
            return
        self._ask_dialog_open = True
        try:
            bat = self.hw.read_battery()
            dlg = SourceChoiceDialog(bat["raw_pct"], bat["pct"], parent=self if self.isVisible() else None)
            dlg.exec()
            choice = dlg.choice
            if from_flag:
                run_helper("clear-ask-source")
            if choice == "bypass_25w":
                self.set_charger_mode("bypass_25w", "BYPASS 0W BAT (AC 20.5W + ECO)")
            elif choice == "limit_25w":
                self.set_charger_mode("limit_25w", "CARGA LENTA (AC 20.5W + ECO)")
            elif choice == "off":
                self.set_charger_mode("off", "NORMAL (135W)")
                bat_now = self.hw.read_battery()
                if bat_now["ac"]:
                    self.trigger_mode("monstro", "MONSTRO (FONTE 135W)")
                else:
                    self.trigger_mode("auto", "AUTO")
        finally:
            self._ask_dialog_open = False

    def _update_detect_visual(self):
        if hasattr(self, "btn_detect"):
            if self.detect_paused:
                self.btn_detect.setText("DETECCAO: PAUSADA")
                self.btn_detect.setStyleSheet(f"background: #3B1418; color: {SIG_RED}; border: 1px solid {SIG_RED}; font-family: Monospace;")
            else:
                self.btn_detect.setText("DETECCAO: ON")
                self.btn_detect.setStyleSheet(f"background: {BG_RECESS}; color: {SIG_GREEN}; border: 1px solid {SIG_GREEN}; font-family: Monospace;")
        if hasattr(self, "tray_detect_act"):
            self.tray_detect_act.setText("Deteccao: PAUSADA (ativar)" if self.detect_paused else "Deteccao: ON (pausar)")

    def _start_dbus_monitors(self):
        """Escuta eventos instantaneos do UPower (plug/desplug tomada) e logind (resume do sleep)."""
        def _loop():
            try:
                from gi.repository import Gio, GLib
                bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

                def _on_upower(_conn, _sender, _path, _iface, _sig, params):
                    try:
                        iface_name, changed, _inv = params.unpack()
                        if iface_name == "org.freedesktop.UPower" and "OnBattery" in changed:
                            self.sig.ac_event.emit(not bool(changed["OnBattery"]))
                        elif iface_name == "org.freedesktop.UPower.Device" and "Online" in changed:
                            self.sig.ac_event.emit(bool(changed["Online"]))
                    except Exception:
                        pass

                def _on_sleep(_conn, _sender, _path, _iface, _sig, params):
                    try:
                        (going_to_sleep,) = params.unpack()
                        if not going_to_sleep:
                            self.sig.resumed.emit()
                    except Exception:
                        pass

                bus.signal_subscribe(
                    "org.freedesktop.UPower",
                    "org.freedesktop.DBus.Properties",
                    "PropertiesChanged",
                    None,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    _on_upower,
                )
                bus.signal_subscribe(
                    "org.freedesktop.login1",
                    "org.freedesktop.login1.Manager",
                    "PrepareForSleep",
                    "/org/freedesktop/login1",
                    None,
                    Gio.DBusSignalFlags.NONE,
                    _on_sleep,
                )
                try:
                    sbus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                    def _on_screensaver(_conn, _sender, _path, _iface, _sig, params):
                        try:
                            (locked,) = params.unpack()
                            if not locked:
                                # Ao desbloquear, garante que Hz/modo (ex: MONSTRO 144Hz se plugou AC travado) entrem na hora!
                                self.sig.resumed.emit()
                        except Exception:
                            pass
                    sbus.signal_subscribe(
                        "org.gnome.ScreenSaver",
                        "org.gnome.ScreenSaver",
                        "ActiveChanged",
                        "/org/gnome/ScreenSaver",
                        None,
                        Gio.DBusSignalFlags.NONE,
                        _on_screensaver,
                    )
                except Exception:
                    pass
                GLib.MainLoop().run()
            except Exception:
                pass

        threading.Thread(target=_loop, daemon=True).start()

    def _start_hw_watchdog(self):
        """Watchdog real de hardware (a cada 6s): se EC/GNOME/NVIDIA/ppd sobrescreverem qualquer
        registrador do modo ativo (cores, boost, max_freq, governor, Vega6 DPM, ABM, ASPM, SMU STAPM
        ou Persistence/clock lock da GTX), reaplica em hardware na hora."""
        def _loop():
            tick = 0
            gov_map = {
                "power": "powersave",
                "powersave": "powersave",
                "balance_power": "schedutil",
                "balance_performance": "schedutil",
                "performance": "performance",
            }
            dpm_expect = {"low": "low", "cap700": "manual", "high": "high", "auto": "auto"}
            while True:
                time.sleep(6.0)
                tick += 1
                try:
                    cur_mode = get_saved_mode()
                    if cur_mode == "custom":
                        continue
                    p = self.hw.active_preset
                    if p is None:
                        continue
                    flags = self.hw.read_sys_flags()
                    _, _, cores = self.hw.read_cpu()
                    drift = []
                    if cores != p.cores:
                        drift.append(f"cores:{cores}!={p.cores}")
                    if flags["boost"] != p.boost:
                        drift.append(f"boost:{flags['boost']}!={p.boost}")
                    if flags["cpu_max_khz"] != p.cpu_max_khz:
                        drift.append(f"max_khz:{flags['cpu_max_khz']}!={p.cpu_max_khz}")
                    want_gov = gov_map.get(p.epp, "schedutil")
                    if flags["gov"] != want_gov:
                        drift.append(f"gov:{flags['gov']}!={want_gov}")
                    want_dpm = dpm_expect.get(p.igpu_dpm, "auto")
                    if flags["igpu_dpm"] and flags["igpu_dpm"] != want_dpm:
                        drift.append(f"igpu:{flags['igpu_dpm']}!={want_dpm}")
                    if p.abm >= 0 and flags["abm"] >= 0 and flags["abm"] != p.abm:
                        drift.append(f"abm:{flags['abm']}!={p.abm}")
                    if flags["aspm"] != p.aspm:
                        drift.append(f"aspm:{flags['aspm']}!={p.aspm}")
                    if flags["gtx_cap_mhz"] != p.gtx_cap_mhz:
                        drift.append(f"gtx_cap:{flags['gtx_cap_mhz']}!={p.gtx_cap_mhz}")

                    # A cada 24s verifica se o EC da Acer sobrescreveu o STAPM do SMU ou se NVIDIA perdeu Persistence Mode
                    if not drift and (tick % 4 == 0):
                        smu = self.hw.read_smu(force=True)
                        if smu.get("available") and smu.get("stapm_limit", 0) > 0:
                            if abs(float(smu["stapm_limit"]) - float(p.stapm_w)) >= 2.0:
                                drift.append(f"smu_stapm:{smu['stapm_limit']:.0f}!={p.stapm_w}")
                        if not drift and p.gtx_cap_mhz > 0 and shutil.which("nvidia-smi"):
                            # NUNCA acorda a GTX se ela ja estiver dormindo em D3cold (suspended) ou com RTD3 ativo!
                            rt_st = read_file("/sys/bus/pci/devices/0000:01:00.0/power/runtime_status", "active")
                            rtd3_on = "Enabled" in read_file("/proc/driver/nvidia/gpus/0000:01:00.0/power", "")
                            if rt_st != "suspended" and not rtd3_on:
                                r = subprocess.run(
                                    ["nvidia-smi", "--query-gpu=persistence_mode,clocks.gr", "--format=csv,noheader,nounits"],
                                    capture_output=True, text=True, timeout=3,
                                )
                                if r.returncode == 0 and r.stdout.strip():
                                    parts = [x.strip() for x in r.stdout.strip().split(",")]
                                    if len(parts) >= 2:
                                        if "Enabled" not in parts[0]:
                                            drift.append("gtx_pm:off")
                                        elif parts[1].isdigit() and int(parts[1]) > p.gtx_cap_mhz + 30:
                                            drift.append(f"gtx_clk:{parts[1]}>{p.gtx_cap_mhz}")

                    if drift:
                        run_helper("enforce-hw", json.dumps(self.hw.preset_hw_spec(p)))
                        self.sig.status.emit(f"Watchdog HW re-travou {p.title} ({', '.join(drift[:3])})")
                except Exception:
                    pass

        threading.Thread(target=_loop, daemon=True).start()

    def _on_dbus_ac_event(self, ac_online: bool):
        self._check_ac_transition(ac_online)

    def _on_system_resumed(self):
        if self.detect_paused:
            return
        # Espera 4.0s apos acordar do sleep p/ kernel, NVIDIA, DRM e GDM estabilizarem sem interferencia no desbloqueio
        QTimer.singleShot(4000, lambda: self._apply_boot_preset(early_boot=False))

    def _reassert_display(self, hz: int, brightness: int, apply_brightness: bool):
        # Garante que gsd-power / Mutter nao sobrescrevam Hz e brilho apos plugar/desplugar AC
        self.sig.set_hz.emit(hz)
        if apply_brightness:
            threading.Thread(target=lambda: run_helper("set-brightness", brightness), daemon=True).start()

    def _apply_boot_preset(self, early_boot: bool = False):
        if self.detect_paused:
            return
        def _w():
            if early_boot:
                time.sleep(2.0)  # aguarda GNOME Shell / gsd-power terminarem login
            bat = self.hw.read_battery()
            chg = self.hw.read_charger(force=True)
            self.last_ac = bat["ac"]
            cur = get_saved_mode()
            target = None
            if bat["ac"] and chg.get("mode", "off") == "off":
                target = PRESETS[4]
                self.ac_auto_monstro = True
                self.hw.apply_preset(target, lock_manual=True)
            elif bat["ac"] and chg.get("mode", "off") != "off":
                target = PRESETS[0]
                self.ac_auto_monstro = False
                self.hw.apply_preset(target, lock_manual=True, apply_brightness=False)
            elif cur != "auto" and cur != "custom":
                if cur in ("monstro", "desempenho"):
                    cur = "eco_agil"
                target = next((x for x in PRESETS if x.key == cur), PRESETS[1])
                self.hw.apply_preset(target, lock_manual=True)
            else:
                target = PRESETS[1]
                self.hw.apply_preset(target, lock_manual=False, apply_brightness=False)
            if target:
                self.sig.set_hz.emit(target.hz)
                time.sleep(1.5)
                self._reassert_display(target.hz, target.brightness, apply_brightness=(cur != "auto" or bat["ac"]))
            self.sig.refresh.emit()
        threading.Thread(target=_w, daemon=True).start()

    def _check_ac_transition(self, ac_online: bool):
        if self.last_ac is None:
            self.last_ac = ac_online
            return
        if self.last_ac == ac_online:
            return
        self.last_ac = ac_online
        if self.detect_paused:
            return
        if ac_online:
            # Se modo Power Bank 30W / Bypass estiver ativo, NUNCA subir para MONSTRO ao plugar AC!
            if self.hw.read_charger_fast().get("mode", "off") != "off":
                self.ac_auto_monstro = False
                self.lbl_status.setText("AC detectado com CI BQ24780S limitado — mantendo ECO!")
                return
            cur = get_saved_mode()
            if cur in ("", "monstro", "desempenho"):
                cur = "eco_agil"
            self.pre_ac_mode = cur
            self.ac_auto_monstro = True
            self.trigger_mode("monstro", "MONSTRO (AC AUTO)", from_ac=True)
        else:
            cur = get_saved_mode()
            if self.ac_auto_monstro or cur in ("monstro", "desempenho", "auto"):
                self.ac_auto_monstro = False
                back = self.pre_ac_mode or "eco_agil"
                if back == "auto":
                    self.trigger_mode("auto", "AUTO (BATERIA)", from_ac=True)
                else:
                    found = next((x for x in PRESETS if x.key == back), PRESETS[1])
                    self.trigger_mode(found.key, f"{found.title} (BATERIA)", from_ac=True)

    def run_bg(self, label: str, fn):
        self.lbl_status.setText(f"Aplicando: {label}...")
        def _w():
            t0 = time.monotonic()
            fn()
            ms = int((time.monotonic() - t0) * 1000)
            self.sig.status.emit(f"{label} aplicado ({ms} ms)")
            self.sig.refresh.emit()
        threading.Thread(target=_w, daemon=True).start()

    def trigger_mode(self, key: str, label: str, from_ac: bool = False):
        if not from_ac:
            self.ac_auto_monstro = False
        self.lbl_status.setText(f"Aplicando modo {label}...")
        def _w():
            t0 = time.monotonic()
            target = None
            apply_br = True
            if key == "auto":
                bat = self.hw.read_battery()
                target = PRESETS[4] if bat["ac"] else PRESETS[1]
                apply_br = False
                self.hw.apply_auto()
            else:
                target = next((x for x in PRESETS if x.key == key), None)
                if target:
                    self.hw.apply_preset(target, lock_manual=True)
            if target:
                self.sig.set_hz.emit(target.hz)
                if from_ac:
                    # Re-aplica Hz e brilho 1.2s depois para vencer corrida com gsd-power!
                    time.sleep(1.2)
                    self._reassert_display(target.hz, target.brightness, apply_brightness=apply_br)
            ms = int((time.monotonic() - t0) * 1000)
            self.sig.status.emit(f"Modo {label} aplicado em {ms} ms!")
            self.sig.refresh.emit()
        threading.Thread(target=_w, daemon=True).start()

    def refresh_tick(self):
        bat = self.hw.read_battery()
        self._check_ac_transition(bat["ac"])
        gtx = self.hw.read_gtx()
        gtx_str = gtx["label"]
        gtx_busy = gtx["busy"]
        gtx_w = gtx["watts"]

        # Tray icon update (minimizado: leitura leve sem sudo/EC SMBus!)
        if os.path.exists(ASK_SOURCE_FILE) and not self._ask_dialog_open:
            QTimer.singleShot(50, self._check_ask_source)
        win_visible = self.isVisible() and not self.isMinimized()
        chg = self.hw.read_charger() if win_visible else self.hw.read_charger_fast()
        chg_mode = chg.get("mode", "off")
        if bat["ac"] and chg_mode != "off":
            t_txt = "BP" if chg_mode.startswith("bypass") else "25"
            t_col = SIG_GREEN
        else:
            t_txt = "AC" if bat["ac"] else str(int(round(bat["watts"])))
            t_col = SIG_BLUE if bat["ac"] else (SIG_GREEN if bat["watts"] <= 15.5 else SIG_AMBER if bat["watts"] <= 20.0 else SIG_RED)
        self.tray.setIcon(self._make_tray_icon(t_txt, t_col, gtx_busy and not bat["ac"]))
        w_lbl = (f"AC {chg.get('label', '')}" if (bat["ac"] and chg_mode != "off") else ("AC" if bat["ac"] else f"-{bat['watts']:.1f}W (~{bat['hours']:.1f}h)"))
        self.tray.setToolTip(f"Nitro Power | {w_lbl} | Bat {bat['pct']}% | GTX {gtx_str}")

        if not win_visible:
            self.timer.setInterval(1000)
            return
        self.timer.setInterval(1000)

        cpu_pct, mhz, cores = self.hw.read_cpu()
        temp_c, cpu_rpm, gpu_rpm = self.hw.read_temp_and_fans()
        smu = self.hw.read_smu()
        rapl = self.hw.read_real_apu_power()
        br = self.hw.read_brightness()
        hz = self.hw.read_hz()
        flags = self.hw.read_sys_flags()
        cur_mode = get_saved_mode()

        for k, b in self.mode_btns.items():
            b.setProperty("active", "true" if k == cur_mode else "false")
            b.style().unpolish(b); b.style().polish(b)

        def _set_sub(btns: dict, active_key):
            for bk, btn in btns.items():
                want = "true" if bk == active_key else "false"
                if btn.property("subactive") != want:
                    btn.setProperty("subactive", want)
                    btn.style().unpolish(btn); btn.style().polish(btn)

        _set_sub(self.hz_btns, 144 if hz > 90 else 60)
        _set_sub(self.core_btns, cores)
        _set_sub(self.boost_btns, 1 if flags["boost"] else 0)
        epp_key = (
            "power" if flags["epp"] in ("power", "powersave")
            else ("performance" if flags["epp"] == "performance" else "balance_power")
        )
        _set_sub(self.epp_btns, epp_key)
        _set_sub(self.aspm_btns, flags["aspm"])
        _set_sub(self.gtx_btns, flags["gtx_cap_mhz"])
        _set_sub(self.fan_btns, self.hw.fan_mode)
        _set_sub(self.chg_btns, chg_mode)
        bat_lim = chg.get("battery_limiter", -1)
        if self.btn_bat80 is not None:
            self.btn_bat80.setText(f"TRAVA 80%: {'ON' if bat_lim == 1 else ('OFF' if bat_lim == 0 else 'N/A')}")
            want80 = "true" if bat_lim == 1 else "false"
            if self.btn_bat80.property("subactive") != want80:
                self.btn_bat80.setProperty("subactive", want80)
                self.btn_bat80.style().unpolish(self.btn_bat80); self.btn_bat80.style().polish(self.btn_bat80)
        if chg.get("ok"):
            bw = chg.get("bat_live_w", 0.0)
            lim_w = chg.get("ac_limit_w", 133.1)
            inh_s = "INHIBIT ON" if chg.get("inhibit") else f"Ichg {chg.get('ichg_ma', 0)}mA"
            self.lbl_chg.setText(f"CI BQ24780S: {chg.get('label', '')} | {inh_s} · AC<={lim_w:.1f}W · Bat {bw:+.1f}W")
            self.lbl_chg.setStyleSheet(f"color: {SIG_GREEN if chg_mode != 'off' else SIG_CYAN}; font-family: Monospace; font-size: 11px;")
        else:
            self.lbl_chg.setText("CI BQ24780S: ec_sys indisponivel")

        if not self.sl_br.isSliderDown():
            self.sl_br.blockSignals(True)
            self.sl_br.setValue(br)
            self.sl_br.blockSignals(False)
            self.lbl_br.setText(f"Brilho: {br}%")

        found = next((x for x in PRESETS if x.key == cur_mode), None)
        if found and not self.sl_stapm.isSliderDown() and not self.sl_tctl.isSliderDown():
            if smu.get("available") and smu["stapm_limit"] > 0:
                st_v = int(round(smu["stapm_limit"]))
                tc_v = int(round(smu["tctl_limit"])) if smu["tctl_limit"] > 0 else found.tctl_c
            else:
                st_v, tc_v = found.stapm_w, found.tctl_c
            self.sl_stapm.blockSignals(True); self.sl_stapm.setValue(max(6, min(62, st_v))); self.sl_stapm.blockSignals(False)
            self.lbl_stapm.setText(f"STAPM Limit: {self.sl_stapm.value()} W")
            self.sl_tctl.blockSignals(True); self.sl_tctl.setValue(max(60, min(95, tc_v))); self.sl_tctl.blockSignals(False)
            self.lbl_tctl.setText(f"Tctl Max: {self.sl_tctl.value()} C")
        self.lbl_mode.setText("AUTO" if cur_mode == "auto" else (found.title if found else "PERSONALIZADO"))
        self.lbl_ctrl.setText("[ AUTO · TOMADA/BAT ]" if cur_mode == "auto" else "[ MANUAL · TRAVADO ]")
        self.lbl_ctrl.setStyleSheet(f"color: {SIG_GREEN if cur_mode == 'auto' else ACCENT_ORANGE}; font-family: Monospace; font-weight: bold;")

        # Meters (100% dados reais de sensores — ZERO estimativas!)
        if bat["ac"]:
            if chg.get("ok") and chg_mode != "off" and chg.get("inhibit"):
                bw = chg.get("bat_live_w", 0.0)
                self.m_watts.setText("BYPASS 0W")
                self.m_watts.setStyleSheet(f"color: {SIG_GREEN}; font-family: Monospace; font-size: 21px; font-weight: bold;")
                self.m_watts_sub.setText(f"AC<={chg.get('ac_limit_w', 25.6):.0f}W · Bat {bw:+.1f}W")
            elif chg.get("ok") and chg_mode != "off":
                bw = chg.get("bat_live_w", 0.0)
                self.m_watts.setText(f"{bw:+.1f} W")
                self.m_watts.setStyleSheet(f"color: {SIG_GREEN}; font-family: Monospace; font-size: 21px; font-weight: bold;")
                self.m_watts_sub.setText(f"AC<={chg.get('ac_limit_w', 25.6):.0f}W · Carga Lenta")
            else:
                self.m_watts.setText(f"+{bat['watts']:.1f} W" if bat["charging"] else "TOMADA")
                self.m_watts.setStyleSheet(f"color: {SIG_BLUE}; font-family: Monospace; font-size: 21px; font-weight: bold;")
                self.m_watts_sub.setText(f"{bat['volt']:.2f}V · {'Carregando' if bat['charging'] else 'AC'}")
        else:
            self.m_watts.setText(f"-{bat['watts']:.2f} W")
            self.m_watts.setStyleSheet(f"color: {t_col}; font-family: Monospace; font-size: 21px; font-weight: bold;")
            self.m_watts_sub.setText(f"{bat['volt']:.2f}V · {'Sweet spot OK' if bat['watts'] <= 15.5 else 'Acima 15W'}")

        if rapl.get("ok") and rapl["pkg_w"] >= 0:
            apu_w = rapl["pkg_w"]
            apu_src = f"Teto {int(smu['stapm_limit'])}W (RAPL+SMU)" if (smu.get("available") and smu["stapm_limit"] > 0) else "RAPL real"
        elif smu.get("available") and smu["fast_value"] >= 0:
            apu_w = smu["fast_value"]
            apu_src = f"Teto {int(smu['stapm_limit'])}W (SMU)" if smu["stapm_limit"] > 0 else "SMU"
        elif smu.get("available") and smu["stapm_value"] >= 0:
            apu_w = smu["stapm_value"]
            apu_src = f"Teto {int(smu['stapm_limit'])}W (SMU)"
        else:
            apu_w = -1.0
            apu_src = "Sem sensor"

        self.m_apu.setText(f"{apu_w:.2f} W" if apu_w >= 0 else "-- W")
        t_show = smu["tctl_value"] if smu.get("available") and smu["tctl_value"] > 0 else temp_c
        self.m_apu_sub.setText(f"{t_show:.1f} C · {apu_src}")

        self.m_bat.setText(f"{bat['pct']}%" if bat["ac"] else f"~{bat['hours']:.1f} h")
        self.m_bat_sub.setText(f"{bat['pct']}% util ({bat['raw_pct']}% real) · {bat['usable_wh']:.1f}/{bat['full_wh']*0.95:.1f}Wh")

        self.m_gtx.setText(gtx_str)
        gtx_col = ACCENT_ORANGE if gtx_busy else SIG_GREEN
        self.m_gtx.setStyleSheet(f"color: {gtx_col}; font-family: Monospace; font-size: 21px; font-weight: bold;")
        if gtx["sleeping"]:
            self.m_gtx_sub.setText(f"0.0W · ASPM: {flags['aspm']}")
        else:
            t_gtx = f"{gtx['temp_c']}C" if gtx["temp_c"] >= 0 else "--C"
            cap_v = flags.get("gtx_cap_mhz", 0)
            cap_tag = f"LOCK {cap_v}MHz" if cap_v > 0 else "FULL"
            rtd3_tag = "Em carga" if gtx_busy else "Idle"
            self.m_gtx_sub.setText(f"{t_gtx} · {gtx['util']}% · {cap_tag} · {rtd3_tag}")

        self.m_cpu.setText(f"{int(round(cpu_pct))}% · {hz}Hz")
        max_ghz = flags.get("cpu_max_khz", 3000000) / 1e6
        dpm_tag = "200M" if flags["igpu_dpm"] == "low" else ("<=700M" if flags["igpu_dpm"] == "manual" else "AUTO")
        self.m_cpu_sub.setText(f"{mhz}MHz (teto {max_ghz:.1f}G) · {cores}c · iGPU {dpm_tag}")

        if cpu_rpm >= 0:
            self.lbl_rpm.setText(f"VENTOINHAS NITRO 5: CPU {cpu_rpm} RPM · GPU {max(0, gpu_rpm)} RPM")

        # Oscilloscope + Breakdown (100% REAL — ZERO valores chutados!)
        apu_plot = max(0.0, apu_w) if apu_w >= 0 else 0.0
        self.scope.push(0.0 if bat["ac"] else bat["watts"], apu_plot, cpu_pct, time.strftime("%H:%M:%S"))

        items = []
        if rapl.get("ok") and rapl["core_w"] >= 0 and apu_w >= 0:
            core_w = min(apu_w, rapl["core_w"])
            soc_w = max(0.0, apu_w - core_w)
            items.append((f"CPU Cores ({cores}/6c · RAPL)", core_w, SIG_GOLD))
            items.append(("APU SoC + Vega 6 (RAPL)", soc_w, SIG_AMBER))
        elif apu_w >= 0:
            items.append((f"APU Ryzen ({cores}/6c · real)", apu_w, SIG_GOLD))

        gtx_lbl = f"GTX 1650 ({gtx['pstate'] or 'D0'} · real)" if not gtx["sleeping"] else "GTX 1650 (D3 Sleep)"
        items.append((gtx_lbl, gtx_w, SIG_RED if gtx_busy else SIG_GREEN))

        if not bat["ac"] and bat["watts"] > 0.5:
            # BAT1 atualiza em janela de ~5s no EC; media movel de 5s sincroniza APU+GTX com BAT1
            # (100% sensores reais, elimina picos fantasmas no Resto causados por defasagem de 5s!)
            self._win_bat.append(bat["watts"])
            self._win_apu.append(apu_plot if apu_w >= 0 else 0.0)
            self._win_gtx.append(gtx_w)
            if len(self._win_bat) > 5:
                self._win_bat.pop(0); self._win_apu.pop(0); self._win_gtx.pop(0)
            avg_bat = sum(self._win_bat) / len(self._win_bat)
            avg_apu = sum(self._win_apu) / len(self._win_apu)
            avg_gtx = sum(self._win_gtx) / len(self._win_gtx)
            rest_w = max(0.0, avg_bat - avg_apu - avg_gtx)
            items.append((f"Resto (Tela {br}% {hz}Hz + Placa/2xSSD/WiFi)", rest_w, SIG_CYAN))
            total_w = bat["watts"]
            tot_lbl = f"CONSUMO REAL (BAT1)  ·  TOTAL {total_w:.2f}W"
        else:
            self._win_bat.clear(); self._win_apu.clear(); self._win_gtx.clear()
            total_w = sum(x[1] for x in items)
            tot_lbl = f"SENSORES REAIS (APU+GTX)  ·  {total_w:.2f}W"

        tip = "Na tomada (AC) · sensores 100% reais" if bat["ac"] else (
            f"! GTX 1650 em carga ({gtx_w:.1f}W)" if gtx_busy else (
                "! Tela 144Hz -> baixe p/ 60Hz" if hz > 90 else (
                    f"Sweet spot OK · GTX {gtx['pstate']} ({gtx_w:.1f}W)" if bat["watts"] <= 15.5 else "Acima de 15W · reduza brilho/carga"
                )
            )
        )
        self.lbl_btotal.setText(tot_lbl)
        self.breakdown.update_data(items, total_w, tip, SIG_BLUE if bat["ac"] else (ACCENT_ORANGE if gtx_busy else SIG_GREEN))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Nitro Power")
    app.setDesktopFileName("nitro-power")
    if os.path.exists(ICON_PATH):
        app.setWindowIcon(QIcon(ICON_PATH))
    app.setQuitOnLastWindowClosed(False)
    hidden = "--tray" in sys.argv

    # Instancia unica: abrir o atalho no menu apenas traz a janela existente pra frente!
    sock_name = "nitro-power-linux-single-instance"
    probe = QLocalSocket()
    probe.connectToServer(sock_name)
    if probe.waitForConnected(250):
        probe.write(b"tray" if hidden else b"show")
        probe.flush()
        probe.waitForBytesWritten(250)
        probe.disconnectFromServer()
        sys.exit(0)

    QLocalServer.removeServer(sock_name)
    server = QLocalServer()
    server.listen(sock_name)

    win = NitroPowerWindow(start_hidden=hidden)

    def _on_new_conn():
        client = server.nextPendingConnection()
        if not client:
            return
        client.waitForReadyRead(200)
        cmd = bytes(client.readAll()).decode("utf-8", errors="ignore").strip()
        client.disconnectFromServer()
        if cmd != "tray":
            win.show_window()

    server.newConnection.connect(_on_new_conn)

    if not hidden:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
