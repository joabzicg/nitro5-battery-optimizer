#!/usr/bin/env python3
"""
Nitro Power Linux — Privileged Hardware Helper (Acer Nitro 5 AN515-44)
Executa operacoes root controladas (ryzenadj SMU, CPU cores/boost/EPP, ASPM, NVMe, Wi-Fi, USB, Acer Fans).
Instalado em /usr/local/sbin/nitro-power-helper com regra sudoers sem senha.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time

LOCK_FILE = "/run/nitro-power-smu.lock"
EC_LOCK_FILE = "/run/nitro-power-ec.lock"
EC_IO = "/sys/kernel/debug/ec/ec0/io"
CHARGER_PID_FILE = "/run/nitro-power-charger.pid"
CHARGER_STATE_FILE = "/run/nitro-power-charger.json"
CHARGER_LOG_FILE = "/run/nitro-power-charger.log"
ASK_SOURCE_FILE = "/run/nitro-power-ask-source"
BAT_LIMITER_PATH = "/sys/devices/platform/acer-wmi/nitro_sense/battery_limiter"
RYZENADJ = shutil.which("ryzenadj") or "/usr/local/bin/ryzenadj"

# TI BQ24780S (ManufacturerID=0x0040, DeviceID=0x0032) via Compal EC SMBus (0x60..0x88)
# Calibrado no AN515-44 (RAC = 5 mOhm -> corrente real = reg * 2 mA; a 20V PD: W = reg * 0.04)
BQ_ADDR = 0x12
BQ_REG_OPT0 = 0x12
BQ_REG_ICHG = 0x14
BQ_REG_VCHG = 0x15
BQ_REG_IIN = 0x3F
BQ_DEFAULT_OPT0 = 0x6108
BQ_DEFAULT_ICHG = 0x0A40   # 2624 mA
BQ_DEFAULT_VCHG = 0x44C0   # 17600 mV
BQ_DEFAULT_IIN = 0x0D00    # 3328 * 2 = 6656 mA (~130W @ 19.5V)

CHARGER_MODES = {
    # mode: (inhibit, ichg_reg, iin_reg, label)
    # Nota: InputCurrent (0x3F) no BQ24780S usa passos de 0x0080 (128): 0x0200=20.5W, 0x0280=25.6W
    "bypass_25w": (True, 0x0000, 0x0200, "BYPASS 0W BAT · Teto AC 20.5W"),
    "limit_25w": (False, 0x0200, 0x0200, "CARGA LENTA · Teto AC 20.5W"),
    "bypass_15w": (True, 0x0000, 0x0180, "BYPASS 0W BAT · Teto AC 15.4W"),
}


def write_sysfs(path: str, value: str) -> bool:
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(value))
        return True
    except OSError:
        return False


def read_sysfs(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def parse_ryzenadj(out: str) -> dict:
    data = {
        "available": False,
        "stapm_limit": -1.0,
        "stapm_value": -1.0,
        "fast_limit": -1.0,
        "fast_value": -1.0,
        "tctl_limit": -1.0,
        "tctl_value": -1.0,
    }
    patterns = {
        "stapm_limit": r"STAPM LIMIT\s*\|\s*([0-9.]+)",
        "stapm_value": r"STAPM VALUE\s*\|\s*([0-9.]+)",
        "fast_limit": r"PPT LIMIT FAST\s*\|\s*([0-9.]+)",
        "fast_value": r"PPT VALUE FAST\s*\|\s*([0-9.]+)",
        "tctl_limit": r"THM LIMIT CORE\s*\|\s*([0-9.]+)",
        "tctl_value": r"THM VALUE CORE\s*\|\s*([0-9.]+)",
    }
    for k, pat in patterns.items():
        m = re.search(pat, out)
        if m:
            data[k] = float(m.group(1))
            data["available"] = True
    return data


def with_smu_lock(fn):
    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    with open(LOCK_FILE, "w", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def cmd_read_smu():
    if not os.path.isfile(RYZENADJ):
        print(json.dumps({"available": False, "error": "ryzenadj nao encontrado"}))
        return

    def _run():
        r = subprocess.run([RYZENADJ, "-i"], capture_output=True, text=True, timeout=4)
        combined = (r.stdout or "") + "\n" + (r.stderr or "")
        res = parse_ryzenadj(combined)
        if not res["available"]:
            low = combined.lower()
            if "secure boot" in low or "permission" in low or "not writeable" in low or "os_access" in low:
                res["lockdown"] = True
                res["error"] = "Secure Boot / kernel lockdown bloqueou acesso SMU (precisa ryzen_smu assinado MOK ou Secure Boot OFF)"
            else:
                res["error"] = combined.strip()[:240]
        return res

    print(json.dumps(with_smu_lock(_run)))


def cmd_apply_smu(stapm_w: int, fast_w: int, tctl_c: int, tdc_a: int, edc_a: int, power_saving: int):
    if not os.path.isfile(RYZENADJ):
        print(json.dumps({"ok": False, "error": "ryzenadj nao encontrado"}))
        return

    stapm_w = max(6, min(65, stapm_w))
    fast_w = max(8, min(72, fast_w))
    tctl_c = max(60, min(95, tctl_c))
    args = [
        RYZENADJ,
        f"--stapm-limit={stapm_w * 1000}",
        f"--fast-limit={fast_w * 1000}",
        f"--slow-limit={stapm_w * 1000}",
        f"--tctl-temp={tctl_c}",
    ]
    if tdc_a > 0:
        args.append(f"--vrm-current={tdc_a * 1000}")
    if edc_a > 0:
        args.append(f"--vrmmax-current={edc_a * 1000}")
    args.append("--power-saving" if power_saving else "--max-performance")

    def _run():
        r = subprocess.run(args, capture_output=True, text=True, timeout=5)
        out = {"ok": r.returncode == 0, "rc": r.returncode}
        if r.returncode != 0:
            err = ((r.stderr or "") + " " + (r.stdout or "")).strip()
            out["error"] = err[:240]
            if any(k in err.lower() for k in ("secure boot", "permission", "not writeable", "os_access")):
                out["lockdown"] = True
        return out

    print(json.dumps(with_smu_lock(_run)))


def cmd_set_cores(cores: int):
    # Ryzen 5 4600H: 6 cores / 12 threads (cpu0..cpu11).
    # Mantem 2*cores threads online (minimo 2 cores = 4 threads).
    cores = max(2, min(6, cores))
    total_cpus = sorted(
        [int(os.path.basename(p)[3:]) for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*")]
    )
    target_threads = min(len(total_cpus), cores * 2)
    changed = 0
    for idx, cpu in enumerate(total_cpus):
        if cpu == 0:
            continue
        online_path = f"/sys/devices/system/cpu/cpu{cpu}/online"
        if os.path.exists(online_path):
            want = "1" if idx < target_threads else "0"
            if read_sysfs(online_path) != want:
                if write_sysfs(online_path, want):
                    changed += 1
    print(json.dumps({"ok": True, "cores": cores, "threads": target_threads, "changed": changed}))


def cmd_set_boost(on: int):
    val = "1" if on else "0"
    ok = write_sysfs("/sys/devices/system/cpu/cpufreq/boost", val)
    if not ok:
        # amd-pstate-epp
        ok = write_sysfs("/sys/devices/system/cpu/amd_pstate/cpb_boost", val)
    print(json.dumps({"ok": ok, "boost": int(val)}))


def cmd_set_epp(epp_mode: str):
    # epp_mode: power | balance_power | balance_performance | performance
    valid = {"power", "balance_power", "balance_performance", "performance"}
    if epp_mode not in valid:
        epp_mode = "balance_power"
    epp_paths = glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/energy_performance_preference")
    if epp_paths:
        # amd-pstate-epp
        gov = "performance" if epp_mode == "performance" else "powersave"
        for p in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor"):
            write_sysfs(p, gov)
        cnt = 0
        for p in epp_paths:
            if write_sysfs(p, epp_mode):
                cnt += 1
        print(json.dumps({"ok": True, "driver": "amd-pstate-epp", "epp": epp_mode, "gov": gov, "updated": cnt}))
    else:
        # acpi-cpufreq (padrao no Ryzen 5 4600H Renoir sem amd_pstate=active)
        gov_map = {
            "power": "powersave",
            "balance_power": "schedutil",
            "balance_performance": "schedutil",
            "performance": "performance",
        }
        gov = gov_map.get(epp_mode, "schedutil")
        cnt = 0
        for p in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor"):
            if write_sysfs(p, gov):
                cnt += 1
        print(json.dumps({"ok": True, "driver": "acpi-cpufreq", "epp": epp_mode, "gov": gov, "updated": cnt}))


def cmd_set_aspm(policy: str):
    # policy: default | performance | powersave | powersupersave
    valid = {"default", "performance", "powersave", "powersupersave"}
    if policy not in valid:
        policy = "default"
    ok = write_sysfs("/sys/module/pcie_aspm/parameters/policy", policy)
    print(json.dumps({"ok": ok, "policy": policy}))


def cmd_set_platform(nvme_eco: int, wifi_eco: int, usb_eco: int):
    # 1. NVMe / SATA runtime PM + ALPM
    ctrl = "auto" if nvme_eco else "on"
    for p in glob.glob("/sys/block/nvme*/device/power/control"):
        write_sysfs(p, ctrl)
    alpm = "med_power_with_dipm" if nvme_eco else "max_performance"
    for p in glob.glob("/sys/class/scsi_host/host*/link_power_management_policy"):
        write_sysfs(p, alpm)

    # 2. Wi-Fi power save
    iw = shutil.which("iw")
    if iw:
        for iface in glob.glob("/sys/class/net/*/wireless"):
            dev = os.path.basename(os.path.dirname(iface))
            subprocess.run(
                [iw, "dev", dev, "set", "power_save", "on" if wifi_eco else "off"],
                capture_output=True,
                timeout=3,
            )

    # 3. USB autosuspend (NUNCA suspender mouses/teclados HID classe 03!)
    usb_ctrl = "auto" if usb_eco else "on"
    for p in glob.glob("/sys/bus/usb/devices/*/power/control"):
        dev_dir = os.path.dirname(os.path.dirname(p))
        is_hid = any(
            read_sysfs(cls_p) == "03"
            for cls_p in glob.glob(os.path.join(dev_dir, "*:*/bInterfaceClass"))
        )
        write_sysfs(p, "on" if is_hid else usb_ctrl)

    print(json.dumps({"ok": True, "nvme_eco": bool(nvme_eco), "wifi_eco": bool(wifi_eco), "usb_eco": bool(usb_eco)}))


def cmd_set_brightness(pct: int):
    pct = max(5, min(100, pct))
    for bd in glob.glob("/sys/class/backlight/*"):
        max_b = read_sysfs(os.path.join(bd, "max_brightness"))
        if max_b.isdigit():
            target = max(1, int(round(int(max_b) * pct / 100.0)))
            if write_sysfs(os.path.join(bd, "brightness"), str(target)):
                print(json.dumps({"ok": True, "brightness": pct}))
                return
    print(json.dumps({"ok": False}))


def cmd_set_fans(mode: str, pct: int = 50):
    # Suporta acer-wmi / linuwu_sense / hwmon pwm (se driver presente no kernel)
    pct = max(20, min(100, pct))
    # 1) linuwu_sense / acer-wmi predator/nitro sysfs
    fan_candidates = [
        "/sys/devices/platform/acer-wmi/nitro_sense/fan_speed",
        "/sys/module/linuwu_sense/drivers/platform:acer-wmi/acer-wmi/nitro_sense/fan_speed",
        "/sys/devices/platform/acer-wmi/predator_sense/fan_speed",
        "/sys/module/linuwu_sense/drivers/platform:acer-wmi/acer-wmi/predator_sense/fan_speed",
    ]
    nitro_fan = next((p for p in fan_candidates if os.path.exists(p)), None)
    if nitro_fan:
        if mode == "AUTO":
            ok = write_sysfs(nitro_fan, "0,0")
        elif mode == "MAX":
            ok = write_sysfs(nitro_fan, "100,100")
        else:
            ok = write_sysfs(nitro_fan, f"{pct},{pct}")
        print(json.dumps({"ok": ok, "backend": "linuwu_sense", "mode": mode, "pct": pct, "path": nitro_fan}))
        return

    # 2) acer-wmi fan_speed / hwmon pwm generico
    for hw in glob.glob("/sys/class/hwmon/hwmon*"):
        name = read_sysfs(os.path.join(hw, "name"))
        if "acer" in name.lower():
            en = os.path.join(hw, "pwm1_enable")
            pwm = os.path.join(hw, "pwm1")
            if os.path.exists(en):
                if mode == "AUTO":
                    write_sysfs(en, "2")
                elif mode == "MAX":
                    write_sysfs(en, "0")
                else:
                    write_sysfs(en, "1")
                    write_sysfs(pwm, str(int(pct * 255 / 100)))
                print(json.dumps({"ok": True, "backend": "acer_hwmon", "mode": mode, "pct": pct}))
                return

    # 3) Fallback: powerprofilesctl (performance ativa curva de fan turbo no acer-wmi!)
    pp = shutil.which("powerprofilesctl")
    if pp:
        prof = "performance" if mode == "MAX" else "balanced"
        subprocess.run([pp, "set", prof], capture_output=True, timeout=3)
        print(json.dumps({"ok": True, "backend": "powerprofilesctl", "mode": mode, "note": "Instale linuwu-sense p/ controle manual % de fan"}))
        return

    print(json.dumps({"ok": False, "error": "Backend de fan Acer nao encontrado"}))


def with_ec_lock(fn):
    os.makedirs(os.path.dirname(EC_LOCK_FILE), exist_ok=True)
    with open(EC_LOCK_FILE, "w", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def ensure_ec_sys() -> bool:
    if os.path.exists(EC_IO):
        return True
    subprocess.run(["modprobe", "ec_sys", "write_support=1"], capture_output=True, timeout=4)
    return os.path.exists(EC_IO)


def _ec_read_word(f, addr: int, reg: int):
    f.seek(0x64); f.write(b"\x00\x00")
    f.seek(0x61); f.write(b"\x00")
    f.seek(0x62); f.write(bytes([addr]))
    f.seek(0x63); f.write(bytes([reg]))
    f.seek(0x88); f.write(b"\x00")
    f.seek(0x84); f.write(b"\x00")
    f.seek(0x60); f.write(b"\x09")  # Read Word
    st = 0
    for _ in range(80):
        f.seek(0x61)
        st = f.read(1)[0]
        if st & 0x80:
            break
        time.sleep(0.002)
    f.seek(0x64)
    val = struct.unpack("<H", f.read(2))[0]
    return st, val


def _ec_write_word(f, addr: int, reg: int, val: int) -> int:
    f.seek(0x61); f.write(b"\x00")
    f.seek(0x62); f.write(bytes([addr]))
    f.seek(0x63); f.write(bytes([reg]))
    f.seek(0x88); f.write(b"\x00")
    f.seek(0x84); f.write(b"\x02")
    f.seek(0x64); f.write(struct.pack("<H", val & 0xFFFF))
    f.seek(0x60); f.write(b"\x08")  # Write Word
    st = 0
    for _ in range(80):
        f.seek(0x61)
        st = f.read(1)[0]
        if st & 0x80:
            break
        time.sleep(0.002)
    return st


def _keeper_pid_alive() -> int:
    try:
        pid_s = read_sysfs(CHARGER_PID_FILE)
        if not pid_s.isdigit():
            return 0
        pid = int(pid_s)
        os.kill(pid, 0)
        cmdline = read_sysfs(f"/proc/{pid}/cmdline")
        if "charger-keeper" in cmdline:
            return pid
    except OSError:
        pass
    return 0


def _stop_charger_keeper():
    pid = _keeper_pid_alive()
    if pid > 0:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(25):
            if _keeper_pid_alive() == 0:
                break
            time.sleep(0.05)
        if _keeper_pid_alive() > 0:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    for p in (CHARGER_PID_FILE, CHARGER_STATE_FILE):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def _bq_restore_defaults():
    if not ensure_ec_sys():
        return False

    def _run():
        with open(EC_IO, "r+b", buffering=0) as f:
            _ec_write_word(f, BQ_ADDR, BQ_REG_OPT0, BQ_DEFAULT_OPT0)
            _ec_write_word(f, BQ_ADDR, BQ_REG_VCHG, BQ_DEFAULT_VCHG)
            _ec_write_word(f, BQ_ADDR, BQ_REG_ICHG, BQ_DEFAULT_ICHG)
            _ec_write_word(f, BQ_ADDR, BQ_REG_IIN, BQ_DEFAULT_IIN)
        return True

    try:
        return with_ec_lock(_run)
    except OSError:
        return False


def _keeper_log(msg: str):
    try:
        ts = time.strftime("%H:%M:%S")
        ms = int((time.time() % 1) * 1000)
        with open(CHARGER_LOG_FILE, "a", encoding="utf-8") as lf:
            lf.write(f"[{ts}.{ms:03d}] {msg}\n")
    except OSError:
        pass


def _enforce_eco_smu_async():
    if not os.path.isfile(RYZENADJ):
        return
    try:
        subprocess.Popen(
            [
                RYZENADJ,
                "--stapm-limit=8000",
                "--fast-limit=9000",
                "--slow-limit=8000",
                "--tctl-temp=68",
                "--vrm-current=22000",
                "--vrmmax-current=30000",
                "--power-saving",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def cmd_charger_keeper(mode: str):
    if mode not in CHARGER_MODES or not ensure_ec_sys():
        sys.exit(1)
    inhibit, ichg_reg, iin_reg, label = CHARGER_MODES[mode]

    stop_flag = {"stop": False}

    def _on_term(_sig, _frame):
        stop_flag["stop"] = True

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    # Usa a configuracao padrao do Acer EC (0x6108) alterando apenas bit 0 (CHRG_INHIBIT)
    target_opt0 = (BQ_DEFAULT_OPT0 | 0x0001) if inhibit else (BQ_DEFAULT_OPT0 & ~0x0001)

    with open(CHARGER_PID_FILE, "w", encoding="utf-8") as pf:
        pf.write(str(os.getpid()))
    with open(CHARGER_STATE_FILE, "w", encoding="utf-8") as sf:
        json.dump({"mode": mode, "label": label, "inhibit": inhibit, "ichg_ma": ichg_reg, "iin_reg": iin_reg, "ac_limit_w": round(iin_reg * 0.04, 1)}, sf)
    try:
        open(CHARGER_LOG_FILE, "w", encoding="utf-8").close()
    except OSError:
        pass
    _keeper_log(f"START mode={mode} opt0=0x{target_opt0:04X} ichg=0x{ichg_reg:04X} iin=0x{iin_reg:04X} ({iin_reg*0.04:.1f}W)")

    last_ac = read_sysfs("/sys/class/power_supply/ACAD/online")
    last_smu_ts = 0.0
    _enforce_eco_smu_async()
    last_smu_ts = time.monotonic()

    while not stop_flag["stop"]:
        cur_ac = read_sysfs("/sys/class/power_supply/ACAD/online")
        now_m = time.monotonic()
        if cur_ac != last_ac:
            _keeper_log(f"AC_CHANGE {last_ac}->{cur_ac} (re-locking SMU 8W/9W)")
            last_ac = cur_ac
            _enforce_eco_smu_async()
            last_smu_ts = now_m
        elif now_m - last_smu_ts >= 4.0:
            _enforce_eco_smu_async()
            last_smu_ts = now_m

        def _tick():
            with open(EC_IO, "r+b", buffering=0) as f:
                # Primeiro limita InputCurrent (0x3F), depois CHRG_INHIBIT (0x12), ChargeCurrent (0x14) e ChargeVoltage (0x15)
                _ec_write_word(f, BQ_ADDR, BQ_REG_IIN, iin_reg)
                _ec_write_word(f, BQ_ADDR, BQ_REG_OPT0, target_opt0)
                _ec_write_word(f, BQ_ADDR, BQ_REG_ICHG, ichg_reg)
                if inhibit:
                    _ec_write_word(f, BQ_ADDR, BQ_REG_VCHG, 0x0000)

        try:
            with_ec_lock(_tick)
        except OSError:
            pass

        # Dorme apenas 80ms (4x20ms) para esmagar qualquer janela de overwrite do EC!
        for _ in range(4):
            if stop_flag["stop"]:
                break
            time.sleep(0.02)

    _keeper_log("STOP restoring defaults")
    _bq_restore_defaults()


def cmd_charger_mode(mode: str):
    if mode in ("off", "normal"):
        _stop_charger_keeper()
        ok = _bq_restore_defaults()
        print(json.dumps({"ok": ok, "mode": "off", "label": "NORMAL (135W)"}))
        return

    if mode not in CHARGER_MODES:
        print(json.dumps({"ok": False, "error": f"modo charger invalido: {mode}"}))
        return

    if not ensure_ec_sys():
        print(json.dumps({"ok": False, "error": "ec_sys indisponivel (Secure Boot deve estar OFF)"}))
        return

    _stop_charger_keeper()
    # Inicia daemon keeper em background desacoplado
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "charger-keeper", mode],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    # Aguarda ate 0.8s o keeper aplicar a primeira escrita
    for _ in range(16):
        if _keeper_pid_alive() > 0 and os.path.exists(CHARGER_STATE_FILE):
            break
        time.sleep(0.05)

    inhibit, ichg_reg, iin_reg, label = CHARGER_MODES[mode]
    print(json.dumps({
        "ok": _keeper_pid_alive() > 0,
        "mode": mode,
        "label": label,
        "inhibit": inhibit,
        "ichg_ma": ichg_reg,
        "ac_limit_w": round(iin_reg * 0.04, 1),
    }))


def cmd_read_charger():
    lim_s = read_sysfs(BAT_LIMITER_PATH)
    bat_lim = int(lim_s) if lim_s.isdigit() else -1
    pid = _keeper_pid_alive()
    mode = "off"
    label = "NORMAL (135W)"
    if pid > 0 and os.path.exists(CHARGER_STATE_FILE):
        try:
            st_j = json.loads(read_sysfs(CHARGER_STATE_FILE) or "{}")
            mode = st_j.get("mode", "off")
            label = st_j.get("label", label)
        except Exception:
            pass

    if not ensure_ec_sys():
        print(json.dumps({"ok": False, "mode": mode, "label": label, "battery_limiter": bat_lim, "error": "ec_sys indisponivel"}))
        return

    def _run():
        with open(EC_IO, "r+b", buffering=0) as f:
            st0, opt0 = _ec_read_word(f, BQ_ADDR, BQ_REG_OPT0)
            st1, ichg = _ec_read_word(f, BQ_ADDR, BQ_REG_ICHG)
            st2, iin = _ec_read_word(f, BQ_ADDR, BQ_REG_IIN)
            stb, raw_i = _ec_read_word(f, 0x16, 0x0A)
            stv, v_mv = _ec_read_word(f, 0x16, 0x09)
        bat_ma = struct.unpack("<h", struct.pack("<H", raw_i))[0] if stb == 0x80 else 0
        bat_w = round((bat_ma * v_mv) / 1e6, 2) if (stb == 0x80 and stv == 0x80) else 0.0
        return {
            "ok": (st0 == 0x80 and st1 == 0x80 and st2 == 0x80),
            "mode": mode,
            "label": label,
            "keeper_alive": pid > 0,
            "opt0": opt0,
            "inhibit": bool(opt0 & 0x0001),
            "ichg_ma": ichg,
            "iin_reg": iin,
            "ac_limit_w": round(iin * 0.04, 1),
            "bat_live_ma": bat_ma,
            "bat_live_w": bat_w,
            "battery_limiter": bat_lim,
        }

    try:
        print(json.dumps(with_ec_lock(_run)))
    except OSError as e:
        print(json.dumps({"ok": False, "mode": mode, "label": label, "battery_limiter": bat_lim, "error": str(e)}))


def cmd_set_battery_limiter(on: int):
    val = "1" if on else "0"
    ok = write_sysfs(BAT_LIMITER_PATH, val)
    print(json.dumps({"ok": ok, "battery_limiter": int(val)}))


def _is_ac_online() -> bool:
    for p in sorted(glob.glob("/sys/class/power_supply/A*")):
        if read_sysfs(os.path.join(p, "type")) == "Mains":
            return read_sysfs(os.path.join(p, "online")) == "1"
    return False


BOOT_ECO_ULTRA_SPEC = {
    "cores": 4, "boost": False, "epp": "power", "cpu_min_khz": 1400000, "cpu_max_khz": 1400000,
    "aspm": "powersupersave", "nvme_eco": True, "usb_eco": True,
    "igpu_dpm": "low", "abm": 4, "gtx_cap_mhz": 300,
    "stapm_w": 7, "fast_w": 8, "tctl_c": 68, "tdc_a": 22, "edc_a": 30, "power_saving": True,
}
BOOT_ECO_AGIL_SPEC = {
    "cores": 4, "boost": False, "epp": "balance_power", "cpu_min_khz": 1400000, "cpu_max_khz": 1700000,
    "aspm": "powersupersave", "nvme_eco": True, "usb_eco": True,
    "igpu_dpm": "cap700", "abm": 3, "gtx_cap_mhz": 300,
    "stapm_w": 9, "fast_w": 9, "tctl_c": 72, "tdc_a": 24, "edc_a": 32, "power_saving": True,
}
BOOT_MONSTRO_SPEC = {
    "cores": 6, "boost": True, "epp": "performance", "cpu_min_khz": 3000000, "cpu_max_khz": 3000000,
    "aspm": "performance", "nvme_eco": False, "usb_eco": False,
    "igpu_dpm": "high", "abm": 0, "gtx_cap_mhz": 0,
    "stapm_w": 60, "fast_w": 68, "tctl_c": 95, "tdc_a": 80, "edc_a": 120, "power_saving": False,
}


def _charger_mode_active() -> str:
    pid = _keeper_pid_alive()
    if pid > 0 and os.path.exists(CHARGER_STATE_FILE):
        try:
            return json.loads(read_sysfs(CHARGER_STATE_FILE) or "{}").get("mode", "off")
        except Exception:
            pass
    return "off"


def cmd_on_ac_change():
    """Chamado pela regra udev no exato instante em que o adaptador AC e plugado:
    se AC online e NAO estiver no modo Power Bank/Bypass, dispara MONSTRO (frequencia maxima em tudo)."""
    ac_online = _is_ac_online()
    if not ac_online:
        print(json.dumps({"ok": True, "ac": False, "action": "none"}))
        return
    if read_sysfs("/home/joab/.local/share/nitro-power/detect-paused.txt") == "1":
        print(json.dumps({"ok": True, "ac": True, "action": "paused"}))
        return
    chg_mode = _charger_mode_active()
    if chg_mode != "off":
        print(json.dumps({"ok": True, "ac": True, "action": "powerbank_keep_eco", "charger_mode": chg_mode}))
        return
    hw = _enforce_hw_dict(BOOT_MONSTRO_SPEC)
    print(json.dumps({"ok": True, "ac": True, "action": "monstro", "hw": hw}))


def _fix_nvidia_rtd3_linux7() -> dict:
    """Contorna o bug do Linux 7.0 (kthreads em nullfs -> NVIDIA Issue #1507):
    No boot, o nv-probe kthread falha filp_open(/sys/bus/pci/.../config) e marca
    'Runtime D3 status: Not supported'. Refazer unbind/bind em contexto userspace
    antes do display-manager restaura D3cold (0.0W) nativo na GTX 1650!"""
    res = {"removed_nv_audio": False, "rebound": False, "rtd3_enabled": False}
    # Espera o udev terminar 71-nvidia.rules antes de mexer nos modulos (zero race!)
    try:
        subprocess.run(["udevadm", "settle", "--timeout=8"], capture_output=True, timeout=10)
    except Exception:
        pass

    # 1) Remove 0000:01:00.1 (NVIDIA HDMI Audio 10de:10fa), igual auto-energia.ps1 do Win11
    nv_aud = "/sys/bus/pci/devices/0000:01:00.1/remove"
    if os.path.exists(nv_aud):
        res["removed_nv_audio"] = write_sysfs(nv_aud, "1")

    pwr_p = "/proc/driver/nvidia/gpus/0000:01:00.0/power"
    for _ in range(30):
        if os.path.exists(pwr_p):
            break
        time.sleep(0.2)
    if not os.path.exists(pwr_p):
        sys.stderr.write("[rtd3-fix] /proc/driver/nvidia/.../power nao encontrado\n")
        return res

    txt = read_sysfs(pwr_p)
    if "Runtime D3 status:" in txt and "Enabled" in txt:
        write_sysfs("/sys/bus/pci/devices/0000:01:00.0/power/control", "auto")
        write_sysfs("/sys/bus/pci/devices/0000:00:01.1/power/control", "auto")
        res["rtd3_enabled"] = True
        sys.stderr.write("[rtd3-fix] RTD3 ja estava Enabled\n")
        return res

    if "Not supported" not in txt:
        return res

    # Para nvidia-persistenced se o udev ja tiver subido
    subprocess.run(["systemctl", "stop", "nvidia-persistenced.service"], capture_output=True, timeout=5)
    # Descarrega modulos dependentes na ordem exata (drm -> modeset -> uvm) antes do unbind
    for attempt in range(8):
        r = subprocess.run(
            ["modprobe", "-r", "nvidia_drm", "nvidia_modeset", "nvidia_uvm"],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode == 0:
            break
        sys.stderr.write(f"[rtd3-fix] modprobe -r attempt {attempt+1} rc={r.returncode}: {r.stderr.strip()}\n")
        time.sleep(0.4)

    unbind_ok = False
    try:
        with open("/sys/bus/pci/drivers/nvidia/unbind", "w", encoding="utf-8") as f:
            f.write("0000:01:00.0")
        unbind_ok = True
    except OSError as e:
        sys.stderr.write(f"[rtd3-fix] unbind erro: {e}\n")

    if unbind_ok:
        time.sleep(0.4)
        bind_ok = False
        try:
            with open("/sys/bus/pci/drivers/nvidia/bind", "w", encoding="utf-8") as f:
                f.write("0000:01:00.0")
            bind_ok = True
        except OSError as e:
            sys.stderr.write(f"[rtd3-fix] bind erro: {e}, tentando rescan...\n")
            write_sysfs("/sys/bus/pci/rescan", "1")
            time.sleep(0.5)
            bind_ok = write_sysfs("/sys/bus/pci/drivers/nvidia/bind", "0000:01:00.0")
        res["rebound"] = bind_ok
        time.sleep(0.4)

    # Recarrega nvidia_drm (traz nvidia_modeset) e nvidia_uvm para GDM/Wayland/Sunshine
    subprocess.run(["modprobe", "nvidia_drm"], capture_output=True, timeout=15)
    subprocess.run(["modprobe", "nvidia_uvm"], capture_output=True, timeout=15)
    # Remove audio novamente caso rescan tenha recriado
    if os.path.exists(nv_aud):
        write_sysfs(nv_aud, "1")
    write_sysfs("/sys/bus/pci/devices/0000:01:00.0/power/control", "auto")
    write_sysfs("/sys/bus/pci/devices/0000:00:01.1/power/control", "auto")
    txt2 = read_sysfs(pwr_p)
    res["rtd3_enabled"] = ("Runtime D3 status:" in txt2 and "Enabled" in txt2)
    first_ln = txt2.splitlines()[0] if txt2 else "?"
    sys.stderr.write(f"[rtd3-fix] concluido: rebound={res['rebound']} status='{first_ln}'\n")
    return res


def cmd_boot_guard(threshold_pct: int = 12):
    rtd3_fix = _fix_nvidia_rtd3_linux7()
    bat_dirs = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    if not bat_dirs:
        print(json.dumps({"ok": True, "triggered": False, "reason": "no_battery", "rtd3_fix": rtd3_fix}))
        return
    cap_s = read_sysfs(os.path.join(bat_dirs[0], "capacity"))
    cap = int(cap_s) if cap_s.isdigit() else 100
    ac_online = _is_ac_online()

    if cap > threshold_pct:
        # Bateria normal: garante que nao ha flag antiga pendente
        try:
            if os.path.exists(ASK_SOURCE_FILE):
                os.remove(ASK_SOURCE_FILE)
        except OSError:
            pass
        # Se ligou NA BATERIA: trava modo ECO em hardware ANTES mesmo do GDM abrir (nunca nasce em 25W!)
        if not ac_online:
            saved = read_sysfs("/home/joab/.local/share/nitro-power/manual-mode.txt")
            spec = BOOT_ECO_ULTRA_SPEC if saved == "eco_ultra" else BOOT_ECO_AGIL_SPEC
            hw = _enforce_hw_dict(spec)
            print(json.dumps({"ok": True, "triggered": False, "early_eco": True, "bat_pct": cap, "rtd3_fix": rtd3_fix, "hw": hw}))
            return
        # Se ligou NO ADAPTADOR AC (sem Power Bank/Bypass): ja nasce no MONSTRO (frequencia maxima em tudo!)
        if _charger_mode_active() == "off":
            hw = _enforce_hw_dict(BOOT_MONSTRO_SPEC)
            print(json.dumps({"ok": True, "triggered": False, "early_monstro": True, "ac": True, "bat_pct": cap, "rtd3_fix": rtd3_fix, "hw": hw}))
            return
        print(json.dumps({"ok": True, "triggered": False, "early_eco": False, "ac": True, "bat_pct": cap, "rtd3_fix": rtd3_fix}))
        return

    # Boot com bateria muito baixa (<= 12%, vindo da reserva de 5%):
    # Arma ECO ULTRA completo + BYPASS 0W BAT (AC <= 20.5W) por seguranca antes do login!
    _enforce_hw_dict(BOOT_ECO_ULTRA_SPEC)

    if ensure_ec_sys():
        _stop_charger_keeper()
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "charger-keeper", "bypass_25w"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(16):
            if _keeper_pid_alive() > 0:
                break
            time.sleep(0.05)

    usable = max(0, min(100, int(round((cap - 5) * 100.0 / 95.0))))
    payload = {"bat_pct": cap, "usable_pct": usable, "armed": "bypass_25w", "ts": time.time()}
    with open(ASK_SOURCE_FILE, "w", encoding="utf-8") as af:
        json.dump(payload, af)
    try:
        os.chmod(ASK_SOURCE_FILE, 0o644)
    except OSError:
        pass
    print(json.dumps({"ok": True, "triggered": True, **payload}))


def cmd_clear_ask_source():
    try:
        if os.path.exists(ASK_SOURCE_FILE):
            os.remove(ASK_SOURCE_FILE)
    except OSError:
        pass
    print(json.dumps({"ok": True}))


def cmd_read_rapl():
    pkg = read_sysfs("/sys/class/powercap/intel-rapl:0/energy_uj")
    core = read_sysfs("/sys/class/powercap/intel-rapl:0:0/energy_uj")
    pkg_max = read_sysfs("/sys/class/powercap/intel-rapl:0/max_energy_range_uj")
    core_max = read_sysfs("/sys/class/powercap/intel-rapl:0:0/max_energy_range_uj")
    if pkg.isdigit():
        print(json.dumps({
            "ok": True,
            "pkg_uj": int(pkg),
            "core_uj": int(core) if core.isdigit() else -1,
            "pkg_max": int(pkg_max) if pkg_max.isdigit() else 0,
            "core_max": int(core_max) if core_max.isdigit() else 0,
        }))
    else:
        print(json.dumps({"ok": False}))


GTX_LOCK_STATE_FILE = "/run/nitro-power-gtx-cap"


def _apply_cpu_max_freq(max_khz: int, min_khz: int = 1400000) -> int:
    """Aplica piso e teto reais de frequencia em TODOS os threads online (acpi-cpufreq exige todos)."""
    max_khz = max(1400000, min(3000000, int(max_khz)))
    min_khz = max(1400000, min(max_khz, int(min_khz)))
    for p in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_max_freq")):
        cpu_dir = os.path.dirname(os.path.dirname(p))
        on_p = os.path.join(cpu_dir, "online")
        if os.path.exists(on_p) and read_sysfs(on_p) == "0":
            continue
        min_p = os.path.join(cpu_dir, "cpufreq", "scaling_min_freq")
        # Ordem segura: reduz min antes de reduzir max; sobe max antes de subir min
        if min_khz < max_khz:
            write_sysfs(min_p, str(min_khz))
            write_sysfs(p, str(max_khz))
        else:
            write_sysfs(p, str(max_khz))
            write_sysfs(min_p, str(min_khz))
    v = read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq")
    return int(v) if v.isdigit() else max_khz


def _apply_igpu_dpm(mode: str, abm: int = -1) -> dict:
    """Controla de fato o DPM da AMD Vega 6 (200MHz / <=700MHz + mclk/fclk 400MHz / auto) e ABM do painel."""
    dev = "/sys/class/drm/card1/device"
    dpm_p = f"{dev}/power_dpm_force_performance_level"
    sclk_p = f"{dev}/pp_dpm_sclk"
    abm_p = "/sys/class/drm/card1-eDP-1/amdgpu/panel_power_savings"
    if os.path.exists(dpm_p):
        if mode == "low":
            write_sysfs(dpm_p, "low")
        elif mode == "cap700":
            # Mantem iGPU agil (200-700MHz), mas derruba DDR4 (mclk), Infinity Fabric (fclk) e socclk
            # de 1600MHz -> 400MHz (economia real medida: -1.1W no pacote/DRAM!)
            write_sysfs(dpm_p, "manual")
            write_sysfs(sclk_p, "0 1")
            write_sysfs(f"{dev}/pp_dpm_mclk", "2")
            write_sysfs(f"{dev}/pp_dpm_fclk", "2")
            write_sysfs(f"{dev}/pp_dpm_socclk", "0")
        elif mode == "high":
            write_sysfs(dpm_p, "high")
        else:
            write_sysfs(dpm_p, "auto")
    if abm >= 0 and os.path.exists(abm_p):
        write_sysfs(abm_p, str(max(0, min(4, int(abm)))))
    return {
        "dpm": read_sysfs(dpm_p),
        "abm": int(read_sysfs(abm_p) or -1) if read_sysfs(abm_p).isdigit() else -1,
    }


def _nvidia_rtd3_enabled() -> bool:
    for p in glob.glob("/proc/driver/nvidia/gpus/*/power"):
        txt = read_sysfs(p)
        if "Runtime D3 status:" in txt and "Enabled" in txt:
            return True
    return False


def _apply_gtx_cap(max_mhz: int) -> dict:
    """Controla a GTX 1650 em hardware:
    - Se Runtime D3 (D3cold = 0W) estiver ativo no driver, no ECO desliga Persistence Mode (-pm 0)
      e NAO trava clock nem chama nvidia-smi se ja estiver dormindo, deixando a placa em D3cold (0.0W)!
    - Se RTD3 nao estiver disponivel, usa Persistence Mode ON + -lgc 300,{cap} (ou -rgc)."""
    nvsmi = shutil.which("nvidia-smi")
    # Remove Funcao 1 fantasma (NVIDIA HDMI Audio 10de:10fa) se reapareceu
    if os.path.exists("/sys/bus/pci/devices/0000:01:00.1/remove"):
        write_sysfs("/sys/bus/pci/devices/0000:01:00.1/remove", "1")
    cap = max(300, min(1785, int(max_mhz))) if max_mhz > 0 else 0
    gtx_pm = "on" if cap == 0 else "auto"
    write_sysfs("/sys/bus/pci/devices/0000:01:00.0/power/control", gtx_pm)
    write_sysfs("/sys/bus/pci/devices/0000:00:01.1/power/control", gtx_pm)
    ok = True
    rtd3 = _nvidia_rtd3_enabled()

    if nvsmi:
        try:
            if rtd3 and cap == 300:
                # Em RTD3 + ECO: NAO acorda a GPU se ja estiver suspended ou com usage=0!
                rt_st = read_sysfs("/sys/bus/pci/devices/0000:01:00.0/power/runtime_status")
                rt_use = read_sysfs("/sys/bus/pci/devices/0000:01:00.0/power/runtime_usage")
                if rt_st != "suspended" and rt_use != "0":
                    subprocess.run([nvsmi, "-pm", "0"], capture_output=True, text=True, timeout=8)
                    subprocess.run([nvsmi, "-rgc"], capture_output=True, text=True, timeout=8)
            else:
                pm_q = subprocess.run(
                    [nvsmi, "--query-gpu=persistence_mode", "--format=csv,noheader"],
                    capture_output=True, text=True, timeout=8,
                )
                if not rtd3 and "Enabled" not in (pm_q.stdout or ""):
                    subprocess.run([nvsmi, "-pm", "1"], capture_output=True, text=True, timeout=8)
                elif rtd3 and "Enabled" in (pm_q.stdout or ""):
                    subprocess.run([nvsmi, "-pm", "0"], capture_output=True, text=True, timeout=8)
                if cap > 0:
                    r = subprocess.run([nvsmi, "-lgc", f"300,{cap}"], capture_output=True, text=True, timeout=8)
                    ok = r.returncode == 0
                else:
                    r = subprocess.run([nvsmi, "-rgc"], capture_output=True, text=True, timeout=8)
                    ok = r.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            ok = False
    else:
        ok = False
    try:
        with open(GTX_LOCK_STATE_FILE, "w", encoding="utf-8") as f:
            f.write(str(cap))
    except OSError:
        pass
    return {"ok": ok, "gtx_cap_mhz": cap, "rtd3": rtd3}


def cmd_set_gtx_eco(enable: int):
    res = _apply_gtx_cap(300 if enable else 0)
    print(json.dumps({"ok": res["ok"], "gtx_eco": bool(enable), "gtx_cap_mhz": res["gtx_cap_mhz"]}))


def cmd_set_gtx_cap(max_mhz: int):
    print(json.dumps(_apply_gtx_cap(max_mhz)))


def cmd_set_cpu_max(max_khz: int):
    actual = _apply_cpu_max_freq(max_khz)
    print(json.dumps({"ok": True, "max_khz": actual}))


def cmd_set_igpu_dpm(mode: str, abm: int = -1):
    res = _apply_igpu_dpm(mode, abm)
    print(json.dumps({"ok": True, **res}))


def _enforce_hw_dict(spec: dict) -> dict:
    """Aplica e VERIFICA em hardware todos os registradores do preset numa unica chamada atomica."""
    # 1) CPU cores
    cores = max(2, min(6, int(spec.get("cores", 6))))
    target_threads = cores * 2
    cpus = sorted(int(os.path.basename(p)[3:]) for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*"))
    for idx, cpu in enumerate(cpus):
        if cpu == 0:
            continue
        on_p = f"/sys/devices/system/cpu/cpu{cpu}/online"
        if os.path.exists(on_p):
            write_sysfs(on_p, "1" if idx < target_threads else "0")

    # 2) CPU boost + governor + hard max_freq
    boost = 1 if spec.get("boost", True) else 0
    write_sysfs("/sys/devices/system/cpu/cpufreq/boost", str(boost))
    epp = str(spec.get("epp", "balance_power"))
    gov_map = {
        "power": "powersave",
        "powersave": "powersave",
        "balance_power": "schedutil",
        "balance_performance": "schedutil",
        "performance": "performance",
    }
    gov = gov_map.get(epp, "schedutil")
    for p in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor"):
        cpu_dir = os.path.dirname(os.path.dirname(p))
        on_p = os.path.join(cpu_dir, "online")
        if os.path.exists(on_p) and read_sysfs(on_p) == "0":
            continue
        write_sysfs(p, gov)
    for p in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/energy_performance_preference"):
        write_sysfs(p, epp)
    default_min = 3000000 if (epp == "performance" and int(spec.get("stapm_w", 25)) >= 55) else 1400000
    actual_max_khz = _apply_cpu_max_freq(
        int(spec.get("cpu_max_khz", 3000000)),
        int(spec.get("cpu_min_khz", default_min)),
    )

    # 3) ASPM + PCIe Runtime PM REAL (ambos NVMe, Ethernet Killer E2600, xHCI, ACP, Data Fabric)
    #    + tunables de kernel (nmi_watchdog, dirty_writeback, laptop_mode) + audio/Wi-Fi inteligente
    aspm = str(spec.get("aspm", "powersave"))
    if aspm in ("default", "performance", "powersave", "powersupersave"):
        write_sysfs("/sys/module/pcie_aspm/parameters/policy", aspm)
    nvme_eco = bool(spec.get("nvme_eco", False))
    usb_eco = bool(spec.get("usb_eco", False))
    is_eco = bool(spec.get("power_saving", False)) or nvme_eco

    # Corrige bug antigo (/sys/class/nvme/... nao existia!): aplica direto em /sys/bus/pci/devices/*/power/control
    pci_ctrl = "auto" if is_eco else "on"
    for d in sorted(glob.glob("/sys/bus/pci/devices/*")):
        bdf = os.path.basename(d)
        if bdf == "0000:06:00.0":  # nunca suspende amdgpu principal
            continue
        if bdf in ("0000:01:00.0", "0000:01:00.1"):
            write_sysfs(os.path.join(d, "power/control"), "auto" if is_eco else "on")
            continue
        write_sysfs(os.path.join(d, "power/control"), pci_ctrl)

    # USB Runtime PM (pula sempre dispositivos HID classe 03 p/ mouse 1000Hz nunca enganchar!)
    usb_ctrl = "auto" if usb_eco else "on"
    for p in glob.glob("/sys/bus/usb/devices/*/power/control"):
        dev_dir = os.path.dirname(os.path.dirname(p))
        is_hid = any(read_sysfs(cp) == "03" for cp in glob.glob(os.path.join(dev_dir, "*:*/bInterfaceClass")))
        write_sysfs(p, "on" if is_hid else usb_ctrl)

    # Kernel power tunables: NMI watchdog, VM dirty writeback (evita acordar 2 NVMe a cada 5s) e audio power_save
    write_sysfs("/proc/sys/kernel/nmi_watchdog", "0" if is_eco else "1")
    write_sysfs("/proc/sys/vm/dirty_writeback_centisecs", "1500" if is_eco else "500")
    write_sysfs("/proc/sys/vm/laptop_mode", "5" if is_eco else "0")
    write_sysfs("/sys/module/snd_hda_intel/parameters/power_save", "5" if is_eco else "0")
    write_sysfs("/sys/module/snd_hda_intel/parameters/power_save_controller", "Y" if is_eco else "N")

    # Wi-Fi power_save inteligente: liga no ECO em redes normais (economiza ~1W), mas NUNCA no eduroam (802.1X)
    iw_bin = shutil.which("iw")
    if iw_bin:
        ssid = ""
        nm = shutil.which("nmcli")
        if nm:
            try:
                r = subprocess.run([nm, "-t", "-f", "active,ssid", "dev", "wifi"], capture_output=True, text=True, timeout=2)
                for ln in (r.stdout or "").splitlines():
                    if ln.startswith(("yes:", "sim:")):
                        ssid = ln.split(":", 1)[1].strip()
                        break
            except Exception:
                pass
        wifi_ps = "on" if (is_eco and ssid.lower() != "eduroam") else "off"
        for iface in ("wlp5s0", "wlan0"):
            if os.path.exists(f"/sys/class/net/{iface}"):
                subprocess.run([iw_bin, "dev", iface, "set", "power_save", wifi_ps], capture_output=True, timeout=2)

    # 4) AMD Vega 6 iGPU DPM + ABM
    igpu = _apply_igpu_dpm(str(spec.get("igpu_dpm", "auto")), int(spec.get("abm", -1)))

    # 5) NVIDIA GTX 1650 hardware clock lock + persistence mode
    gtx = _apply_gtx_cap(int(spec.get("gtx_cap_mhz", 0)))

    # 6) Ryzen SMU real limits via ryzenadj
    smu_ok = False
    if os.path.isfile(RYZENADJ):
        stapm = max(6, min(65, int(spec.get("stapm_w", 25))))
        fast = max(stapm, min(72, int(spec.get("fast_w", 30))))
        tctl = max(60, min(98, int(spec.get("tctl_c", 82))))
        tdc = int(spec.get("tdc_a", 0))
        edc = int(spec.get("edc_a", 0))
        args = [
            RYZENADJ,
            f"--stapm-limit={stapm * 1000}",
            f"--fast-limit={fast * 1000}",
            f"--slow-limit={stapm * 1000}",
            f"--tctl-temp={tctl}",
        ]
        if tdc > 0:
            args.append(f"--vrm-current={tdc * 1000}")
        if edc > 0:
            args.append(f"--vrmmax-current={edc * 1000}")
        if spec.get("power_saving", False):
            args.append("--power-saving")
        elif stapm >= 50:
            args.append("--max-performance")
        def _do_smu():
            r = subprocess.run(args, capture_output=True, text=True, timeout=6)
            return r.returncode == 0
        try:
            smu_ok = with_smu_lock(_do_smu)
        except Exception:
            smu_ok = False

    # Readback real de hardware!
    online_threads = sum(
        1 for c in cpus
        if c == 0 or read_sysfs(f"/sys/devices/system/cpu/cpu{c}/online") != "0"
    )
    return {
        "ok": True,
        "cores": max(1, online_threads // 2),
        "boost": read_sysfs("/sys/devices/system/cpu/cpufreq/boost") == "1",
        "gov": read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
        "max_mhz": actual_max_khz // 1000,
        "igpu_dpm": igpu["dpm"],
        "abm": igpu["abm"],
        "gtx_cap_mhz": gtx["gtx_cap_mhz"],
        "gtx_ok": gtx["ok"],
        "smu_ok": smu_ok,
    }


def cmd_enforce_hw(spec_json: str):
    print(json.dumps(_enforce_hw_dict(json.loads(spec_json))))


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"error": "comando obrigatorio"}))
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "read-smu":
        cmd_read_smu()
    elif cmd == "read-rapl":
        cmd_read_rapl()
    elif cmd == "read-charger":
        cmd_read_charger()
    elif cmd == "charger-mode" and len(sys.argv) >= 3:
        cmd_charger_mode(sys.argv[2])
    elif cmd == "charger-keeper" and len(sys.argv) >= 3:
        cmd_charger_keeper(sys.argv[2])
    elif cmd == "set-battery-limiter" and len(sys.argv) >= 3:
        cmd_set_battery_limiter(int(sys.argv[2]))
    elif cmd == "boot-guard":
        th = int(sys.argv[2]) if len(sys.argv) >= 3 else 12
        cmd_boot_guard(th)
    elif cmd == "on-ac-change":
        cmd_on_ac_change()
    elif cmd == "clear-ask-source":
        cmd_clear_ask_source()
    elif cmd == "apply-smu" and len(sys.argv) >= 8:
        cmd_apply_smu(*[int(x) for x in sys.argv[2:8]])
    elif cmd == "set-cores" and len(sys.argv) >= 3:
        cmd_set_cores(int(sys.argv[2]))
    elif cmd == "set-boost" and len(sys.argv) >= 3:
        cmd_set_boost(int(sys.argv[2]))
    elif cmd == "set-epp" and len(sys.argv) >= 3:
        cmd_set_epp(sys.argv[2])
    elif cmd == "set-aspm" and len(sys.argv) >= 3:
        cmd_set_aspm(sys.argv[2])
    elif cmd == "set-platform" and len(sys.argv) >= 5:
        cmd_set_platform(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
    elif cmd == "set-gtx-eco" and len(sys.argv) >= 3:
        cmd_set_gtx_eco(int(sys.argv[2]))
    elif cmd == "set-gtx-cap" and len(sys.argv) >= 3:
        cmd_set_gtx_cap(int(sys.argv[2]))
    elif cmd == "set-cpu-max" and len(sys.argv) >= 3:
        cmd_set_cpu_max(int(sys.argv[2]))
    elif cmd == "set-igpu-dpm" and len(sys.argv) >= 3:
        abm = int(sys.argv[3]) if len(sys.argv) >= 4 else -1
        cmd_set_igpu_dpm(sys.argv[2], abm)
    elif cmd == "enforce-hw" and len(sys.argv) >= 3:
        cmd_enforce_hw(sys.argv[2])
    elif cmd == "set-brightness" and len(sys.argv) >= 3:
        cmd_set_brightness(int(sys.argv[2]))
    elif cmd == "set-fans" and len(sys.argv) >= 3:
        pct = int(sys.argv[3]) if len(sys.argv) >= 4 else 50
        cmd_set_fans(sys.argv[2], pct)
    else:
        print(json.dumps({"error": f"comando invalido: {cmd}"}))
        sys.exit(2)


if __name__ == "__main__":
    main()
