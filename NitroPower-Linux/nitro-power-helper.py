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
import subprocess
import sys

LOCK_FILE = "/run/nitro-power-smu.lock"
RYZENADJ = shutil.which("ryzenadj") or "/usr/local/bin/ryzenadj"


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


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"error": "comando obrigatorio"}))
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "read-smu":
        cmd_read_smu()
    elif cmd == "read-rapl":
        cmd_read_rapl()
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
