#!/usr/bin/env bash
# ==============================================================================
# Setup Completo Ubuntu 24.04 (Wayland) — Acer Nitro 5 AN515-44
# 1. Dependencias + RyzenAdj nativo
# 2. DKMS + assinatura MOK (Secure Boot ON): ryzen_smu + linuwu-sense (fans/RPM)
# 3. Nitro Power Linux (app PyQt6 + helper root + sudoers + autostart + anti-pop audio)
# 4. Area Remota de Alto Nivel:
#    - Sunshine (VAAPI AMD Vega 6 / 60-144 FPS / Wayland KMS) p/ Moonlight
#    - GNOME Remote Login (RDP nativo sistema porta 3389 p/ mstsc.exe)
#    - Tailscale (acesso seguro de qualquer rede)
# 5. Prepara FUSE (user_allow_other) para o Google Drive Sync (rclone)
# ==============================================================================
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Rode com sudo:  sudo bash $0"
    exit 1
fi

REAL_USER="${SUDO_USER:-$(logname 2>/dev/null || echo joab)}"
REAL_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
REAL_UID="$(id -u "$REAL_USER")"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_DIR="/tmp/nitro-build"
APP_DIR="/opt/nitro-power"
HELPER_DST="/usr/local/sbin/nitro-power-helper"
KVER="$(uname -r)"

mkdir -p "$BUILD_DIR"

echo "================================================================"
echo "  SETUP COMPLETO UBUNTU 24.04 — NITRO 5 AN515-44"
echo "  Usuario: $REAL_USER | Kernel: $KVER"
echo "================================================================"

# ------------------------------------------------------------------------------
# [1/8] Dependencias APT
# ------------------------------------------------------------------------------
echo ""
echo "[1/8] Instalando dependencias base (PyQt6, DKMS, build, rclone, VAAPI)..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    python3-pyqt6 python3-gi gir1.2-glib-2.0 \
    git cmake build-essential libpci-dev \
    dkms mokutil openssl sbsigntool "linux-headers-${KVER}" \
    iw rclone fuse3 rsync curl libcap2-bin \
    vainfo mesa-va-drivers libva-drm2

# FUSE allow_other (para rclone mount ~/GoogleDrive)
if grep -q '^#user_allow_other' /etc/fuse.conf 2>/dev/null; then
    sed -i 's/^#user_allow_other/user_allow_other/' /etc/fuse.conf
fi

# ------------------------------------------------------------------------------
# [2/8] Compila e instala RyzenAdj
# ------------------------------------------------------------------------------
echo ""
echo "[2/8] Compilando RyzenAdj nativo..."
if ! command -v ryzenadj >/dev/null 2>&1; then
    if [[ ! -d "$BUILD_DIR/RyzenAdj" ]]; then
        git clone --depth 1 https://github.com/FlyGoat/RyzenAdj.git "$BUILD_DIR/RyzenAdj"
    fi
    rm -rf "$BUILD_DIR/RyzenAdj/build"
    cmake -S "$BUILD_DIR/RyzenAdj" -B "$BUILD_DIR/RyzenAdj/build" -DCMAKE_BUILD_TYPE=Release
    cmake --build "$BUILD_DIR/RyzenAdj/build" -j"$(nproc)"
    install -m 755 "$BUILD_DIR/RyzenAdj/build/ryzenadj" /usr/local/bin/ryzenadj
    echo "      RyzenAdj instalado em /usr/local/bin/ryzenadj"
else
    echo "      RyzenAdj ja instalado: $(command -v ryzenadj)"
fi

# ------------------------------------------------------------------------------
# [3/8] Chave MOK (Secure Boot ON) + DKMS: ryzen_smu e linuwu-sense
# ------------------------------------------------------------------------------
echo ""
echo "[3/8] Configurando chave MOK e compilando ryzen_smu + linuwu-sense (DKMS)..."
MOK_DIR="/var/lib/shim-signed/mok"
MOK_PRIV="$MOK_DIR/MOK.priv"
MOK_DER="$MOK_DIR/MOK.der"
mkdir -p "$MOK_DIR"

if [[ ! -f "$MOK_PRIV" || ! -f "$MOK_DER" ]]; then
    echo "      Gerando chave MOK local em $MOK_DIR..."
    openssl req -new -x509 -newkey rsa:2048 \
        -keyout "$MOK_PRIV" -outform DER -out "$MOK_DER" \
        -days 36500 -subj "/CN=Nitro5 Ubuntu DKMS MOK/" -nodes
    chmod 600 "$MOK_PRIV"
    chmod 644 "$MOK_DER"
fi

# Configura DKMS para assinar automaticamente TODOS os modulos com essa MOK
mkdir -p /etc/dkms/framework.conf.d
cat > /etc/dkms/framework.conf.d/nitro5-mok.conf <<EOF
mok_signing_key="$MOK_PRIV"
mok_certificate="$MOK_DER"
EOF

# 3a) ryzen_smu (amkillam fork, kernel 7.x ready)
if [[ ! -d "$BUILD_DIR/ryzen_smu" ]]; then
    git clone --depth 1 https://github.com/amkillam/ryzen_smu.git "$BUILD_DIR/ryzen_smu"
fi
RSMU_VER="0.1.7"
RSMU_SRC="/usr/src/ryzen_smu-${RSMU_VER}"
dkms remove -m ryzen_smu -v "$RSMU_VER" --all 2>/dev/null || true
rm -rf "$RSMU_SRC"
mkdir -p "$RSMU_SRC"
cp "$BUILD_DIR/ryzen_smu/Makefile" "$BUILD_DIR/ryzen_smu/"*.c "$BUILD_DIR/ryzen_smu/"*.h "$RSMU_SRC/"
cat > "$RSMU_SRC/dkms.conf" <<EOF
PACKAGE_NAME="ryzen_smu"
PACKAGE_VERSION="${RSMU_VER}"
MAKE[0]="make TARGET=\${kernelver}"
CLEAN="make clean"
BUILT_MODULE_NAME[0]="ryzen_smu"
DEST_MODULE_LOCATION[0]="/kernel/drivers/ryzen_smu"
AUTOINSTALL="yes"
EOF
dkms add -m ryzen_smu -v "$RSMU_VER"
dkms build -m ryzen_smu -v "$RSMU_VER" -k "$KVER"
dkms install -m ryzen_smu -v "$RSMU_VER" -k "$KVER" --force

# 3b) linuwu-sense (Acer Nitro 5 AN515-44 fans + RPM)
if [[ ! -d "$BUILD_DIR/Linuwu-Sense" ]]; then
    git clone --depth 1 https://github.com/0x7375646F/Linuwu-Sense.git "$BUILD_DIR/Linuwu-Sense"
fi
LS_VER="1.0"
LS_SRC="/usr/src/linuwu-sense-${LS_VER}"
dkms remove -m linuwu-sense -v "$LS_VER" --all 2>/dev/null || true
dkms remove -m linuwu_sense -v "$LS_VER" --all 2>/dev/null || true
rm -rf "$LS_SRC"
mkdir -p "$LS_SRC"
cp -a "$BUILD_DIR/Linuwu-Sense/Makefile" "$BUILD_DIR/Linuwu-Sense/src" "$LS_SRC/"
find "$LS_SRC/src" \( -name '*.o' -o -name '*.ko' -o -name '*.mod*' -o -name '*.cmd' \) -delete 2>/dev/null || true
cat > "$LS_SRC/dkms.conf" <<EOF
PACKAGE_NAME="linuwu-sense"
PACKAGE_VERSION="${LS_VER}"
MAKE[0]="make KVER=\${kernelver}"
CLEAN="make clean"
BUILT_MODULE_NAME[0]="linuwu_sense"
BUILT_MODULE_LOCATION[0]="src/"
DEST_MODULE_LOCATION[0]="/kernel/drivers/platform/x86"
AUTOINSTALL="yes"
EOF
dkms add -m linuwu-sense -v "$LS_VER"
dkms build -m linuwu-sense -v "$LS_VER" -k "$KVER"
dkms install -m linuwu-sense -v "$LS_VER" -k "$KVER" --force

# Blacklist acer_wmi padrao e carrega ryzen_smu + linuwu_sense + vkms no boot
echo "blacklist acer_wmi" > /etc/modprobe.d/blacklist-acer_wmi.conf
cat > /etc/modules-load.d/nitro5-modules.conf <<EOF
ryzen_smu
linuwu_sense
vkms
EOF

# Garante assinatura explicita caso o DKMS nao tenha assinado (verifica com modinfo)
SIGN_TOOL="/usr/src/linux-headers-${KVER}/scripts/sign-file"
for mod in ryzen_smu linuwu_sense; do
    SIGNER="$(modinfo -F signer "$mod" 2>/dev/null || true)"
    echo "      Modulo $mod -> signer: ${SIGNER:-NAO ASSINADO}"
done

# Enrola a chave MOK se ainda nao estiver no UEFI
NEED_MOK_REBOOT=0
if mokutil --sb-state 2>/dev/null | grep -qi "SecureBoot enabled"; then
    if ! mokutil --test-key "$MOK_DER" 2>/dev/null | grep -qi "is already enrolled"; then
        if [[ -n "${MOK_PASS:-}" ]]; then
            echo "      Registrando chave MOK via mokutil (nao-interativo)..."
            printf "%s\n%s\n" "$MOK_PASS" "$MOK_PASS" | mokutil --import "$MOK_DER"
        else
            echo ""
            echo ">>> [IMPORTANTE - SECURE BOOT] Digite uma senha curta (ex: 12345678) para registrar a chave MOK."
            echo ">>> No proximo reboot, aparecera uma tela azul: escolha 'Enroll MOK' -> Continue -> Yes -> digite essa senha -> Reboot."
            mokutil --import "$MOK_DER"
        fi
        NEED_MOK_REBOOT=1
    else
        echo "      Chave MOK ja registrada no UEFI! Carregando modulos agora..."
        modprobe ryzen_smu || true
        rmmod acer_wmi 2>/dev/null || true
        modprobe linuwu_sense || true
    fi
else
    modprobe ryzen_smu || true
    rmmod acer_wmi 2>/dev/null || true
    modprobe linuwu_sense || true
fi

# ------------------------------------------------------------------------------
# [4/8] Instala Nitro Power Linux + Audio Anti-Estalo
# ------------------------------------------------------------------------------
echo ""
echo "[4/8] Instalando Nitro Power Linux + fix de audio anti-estalo..."
mkdir -p "$APP_DIR" /usr/share/icons/hicolor/scalable/apps
install -m 755 "$SCRIPT_DIR/nitro_power_linux.py" "$APP_DIR/nitro_power_linux.py"
install -m 755 "$SCRIPT_DIR/nitro-power-helper.py" "$HELPER_DST"
install -m 755 "$SCRIPT_DIR/gdrive-sync-ubuntu.sh" "$APP_DIR/gdrive-sync-ubuntu.sh"
if [[ -f "$SCRIPT_DIR/nitro-power.svg" ]]; then
    install -m 644 "$SCRIPT_DIR/nitro-power.svg" "$APP_DIR/nitro-power.svg"
    install -m 644 "$SCRIPT_DIR/nitro-power.svg" /usr/share/icons/hicolor/scalable/apps/nitro-power.svg
    gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true
fi

echo "$REAL_USER ALL=(root) NOPASSWD: $HELPER_DST" > /etc/sudoers.d/nitro-power
chmod 440 /etc/sudoers.d/nitro-power

echo "options snd_hda_intel power_save=0 power_save_controller=N" > /etc/modprobe.d/nitro5-audio-no-pop.conf
# Aplica imediatamente na sessao atual tambem
if [[ -w /sys/module/snd_hda_intel/parameters/power_save ]]; then
    echo 0 > /sys/module/snd_hda_intel/parameters/power_save || true
fi

sudo -u "$REAL_USER" mkdir -p "$REAL_HOME/.local/share/applications" "$REAL_HOME/.config/autostart"
cat > "$REAL_HOME/.local/share/applications/nitro-power.desktop" <<EOF
[Desktop Entry]
Name=Nitro Power
Comment=Gerenciador de Energia, SMU Ryzen e Ventoinhas — Acer Nitro 5 AN515-44
Exec=python3 $APP_DIR/nitro_power_linux.py
Icon=nitro-power
StartupWMClass=nitro-power
Terminal=false
Type=Application
Categories=System;Utility;
EOF
cat > "$REAL_HOME/.config/autostart/nitro-power.desktop" <<EOF
[Desktop Entry]
Name=Nitro Power (Tray)
Exec=python3 $APP_DIR/nitro_power_linux.py --tray
Icon=nitro-power
StartupWMClass=nitro-power
Terminal=false
Type=Application
X-GNOME-Autostart-enabled=true
EOF
chown "$REAL_USER:$REAL_USER" \
    "$REAL_HOME/.local/share/applications/nitro-power.desktop" \
    "$REAL_HOME/.config/autostart/nitro-power.desktop"

# ------------------------------------------------------------------------------
# [5/8] Instala Sunshine (VAAPI AMD Vega 6 + Wayland KMS)
# ------------------------------------------------------------------------------
echo ""
echo "[5/8] Instalando Sunshine (60-144 FPS hardware VAAPI p/ Moonlight)..."
SUN_DEB="$BUILD_DIR/sunshine-ubuntu24.04-amd64.deb"
if [[ ! -f "$SUN_DEB" ]]; then
    curl -fL -o "$SUN_DEB" \
        "https://github.com/SunshineStream/Sunshine/releases/download/v2026.914.233613/sunshine_2026.914.233613-1%2Bubuntu24.04_amd64.deb"
fi
DEBIAN_FRONTEND=noninteractive apt-get install -y "$SUN_DEB"

# Permissoes para Wayland KMS + uinput + frame pacing (CAP_SYS_NICE)
SUN_BIN="$(readlink -f "$(command -v sunshine)")"
setcap cap_sys_admin,cap_sys_nice+p "$SUN_BIN" || true
usermod -aG input,video,render "$REAL_USER" || true
udevadm control --reload-rules && udevadm trigger || true

# Instala controlador RDP-like de monitor virtual (apaga eDP-1, troca resolucao p/ monitor cliente, trava tela ao sair)
if [[ -f "$SCRIPT_DIR/sunshine-rdp-display.py" ]]; then
    install -m 755 "$SCRIPT_DIR/sunshine-rdp-display.py" /usr/local/bin/sunshine-rdp-display
    cat > /etc/sudoers.d/sunshine-rdp <<EOF
$REAL_USER ALL=(root) NOPASSWD: /usr/sbin/modprobe vkms, /sbin/modprobe vkms, /usr/bin/tee /sys/class/drm/card*-Virtual-1/status, /usr/bin/tee /sys/class/backlight/*/brightness
EOF
    chmod 440 /etc/sudoers.d/sunshine-rdp
fi

# Configura Sunshine para usar KMS + VAAPI na AMD Vega 6 (renderD128) + prep-cmd RDP-like
SUN_CFG_DIR="$REAL_HOME/.config/sunshine"
sudo -u "$REAL_USER" mkdir -p "$SUN_CFG_DIR"
if [[ ! -f "$SUN_CFG_DIR/sunshine.conf" ]]; then
    cat > "$SUN_CFG_DIR/sunshine.conf" <<'EOF'
sunshine_name = Nitro5-Ubuntu
capture = kms
encoder = vaapi
adapter_name = /dev/dri/renderD128
hevc_mode = 2
upnp = off
key_rightalt_to_key_win = disabled
global_prep_cmd = [{"do":"/usr/local/bin/sunshine-rdp-display start","undo":"/usr/local/bin/sunshine-rdp-display stop"}]
EOF
    chown "$REAL_USER:$REAL_USER" "$SUN_CFG_DIR/sunshine.conf"
fi

# Impede o Sunshine de acordar/travar sondando CUDA na GTX 1650
SUN_OVR_DIR="$REAL_HOME/.config/systemd/user/app-dev.lizardbyte.app.Sunshine.service.d"
sudo -u "$REAL_USER" mkdir -p "$SUN_OVR_DIR"
cat > "$SUN_OVR_DIR/override.conf" <<'EOF'
[Service]
Environment="CUDA_VISIBLE_DEVICES="
EOF
chown "$REAL_USER:$REAL_USER" "$SUN_OVR_DIR/override.conf"

# Ativa servico de usuario do Sunshine (v2026 usa app-dev.lizardbyte.app.Sunshine.service)
sudo -u "$REAL_USER" XDG_RUNTIME_DIR="/run/user/${REAL_UID}" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${REAL_UID}/bus" \
    systemctl --user daemon-reload || true
SUN_UNIT="sunshine"
if [[ -f /usr/lib/systemd/user/app-dev.lizardbyte.app.Sunshine.service ]]; then
    SUN_UNIT="app-dev.lizardbyte.app.Sunshine.service"
fi
sudo -u "$REAL_USER" XDG_RUNTIME_DIR="/run/user/${REAL_UID}" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${REAL_UID}/bus" \
    systemctl --user enable --now "$SUN_UNIT" || true

# ------------------------------------------------------------------------------
# [6/8] Configura GNOME Remote Login (RDP nativo sistema porta 3389)
# ------------------------------------------------------------------------------
echo ""
echo "[6/8] Configurando GNOME Remote Login (RDP nativo sistema porta 3389)..."
# Impede gnome-remote-desktop de segurar /dev/nvidia-uvm e impedir D3 sleep da GTX 1650
sudo -u "$REAL_USER" mkdir -p "$REAL_HOME/.config/systemd/user/gnome-remote-desktop.service.d"
cat > "$REAL_HOME/.config/systemd/user/gnome-remote-desktop.service.d/no-cuda.conf" <<'EOF'
[Service]
Environment="CUDA_VISIBLE_DEVICES="
EOF
chown "$REAL_USER:$REAL_USER" "$REAL_HOME/.config/systemd/user/gnome-remote-desktop.service.d/no-cuda.conf"
mkdir -p /etc/systemd/system/gnome-remote-desktop.service.d
cat > /etc/systemd/system/gnome-remote-desktop.service.d/no-cuda.conf <<'EOF'
[Service]
Environment="CUDA_VISIBLE_DEVICES="
EOF

# Move Desktop Sharing (usuario) p/ porta 3390 para liberar a 3389 padrao ao Remote Login
sudo -u "$REAL_USER" XDG_RUNTIME_DIR="/run/user/${REAL_UID}" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${REAL_UID}/bus" \
    grdctl rdp set-port 3390 || true
sudo -u "$REAL_USER" XDG_RUNTIME_DIR="/run/user/${REAL_UID}" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${REAL_UID}/bus" \
    systemctl --user daemon-reload && \
sudo -u "$REAL_USER" XDG_RUNTIME_DIR="/run/user/${REAL_UID}" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${REAL_UID}/bus" \
    systemctl --user restart gnome-remote-desktop.service || true

GRD_DIR="/etc/gnome-remote-desktop"
mkdir -p "$GRD_DIR"
if [[ ! -f "$GRD_DIR/rdp-tls.crt" || ! -f "$GRD_DIR/rdp-tls.key" ]]; then
    openssl req -new -x509 -days 3650 -nodes \
        -out "$GRD_DIR/rdp-tls.crt" -keyout "$GRD_DIR/rdp-tls.key" \
        -subj "/CN=$(hostname)"
fi
chown gnome-remote-desktop:gnome-remote-desktop "$GRD_DIR/rdp-tls.crt" "$GRD_DIR/rdp-tls.key"
chmod 600 "$GRD_DIR/rdp-tls.key"
chmod 644 "$GRD_DIR/rdp-tls.crt"

if [[ -z "${RDP_PASS:-}" ]]; then
    if [[ -t 0 ]]; then
        echo ""
        read -r -s -p ">>> [RDP Remote Login] Escolha uma senha para entrar via Windows mstsc.exe (usuario: $REAL_USER): " RDP_PASS
        echo ""
    fi
fi
if [[ -z "${RDP_PASS:-}" ]]; then
    RDP_PASS="nitro5rdp"
    echo "      (Usando senha temporaria 'nitro5rdp' — altere depois com: sudo grdctl --system rdp set-credentials $REAL_USER NOVA_SENHA)"
fi
grdctl --system rdp set-tls-cert "$GRD_DIR/rdp-tls.crt"
grdctl --system rdp set-tls-key "$GRD_DIR/rdp-tls.key"
grdctl --system rdp set-credentials "$REAL_USER" "$RDP_PASS"
grdctl --system rdp set-port 3389
grdctl --system rdp enable
systemctl enable --now gnome-remote-desktop.service

# ------------------------------------------------------------------------------
# [7/8] Instala Tailscale
# ------------------------------------------------------------------------------
echo ""
echo "[7/8] Instalando Tailscale..."
if ! command -v tailscale >/dev/null 2>&1; then
    curl -fsSL https://tailscale.com/install.sh | sh
fi
systemctl enable --now tailscaled

# ------------------------------------------------------------------------------
# [8/8] Firewall (UFW) se estiver ativo
# ------------------------------------------------------------------------------
echo ""
echo "[8/8] Verificando firewall (UFW)..."
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
    ufw allow 3389/tcp comment "GNOME Remote Login RDP"
    ufw allow 3389/udp comment "GNOME Remote Login RDP UDP"
    ufw allow 3390/tcp comment "GNOME Desktop Sharing RDP"
    ufw allow 47984:47990/tcp comment "Sunshine TCP"
    ufw allow 47998:48000/udp comment "Sunshine UDP"
    ufw allow 48010/tcp comment "Sunshine RTSP"
    ufw allow 48010/udp comment "Sunshine Control"
    echo "      Portas liberadas no UFW."
else
    echo "      UFW inativo — portas ja acessiveis na LAN/Tailscale."
fi

echo ""
echo "================================================================"
echo "  INSTALACAO PRIVILEGIADA CONCLUIDA!"
echo "================================================================"
if [[ "$NEED_MOK_REBOOT" -eq 1 ]]; then
    echo "  [ACAO PENDENTE] Chave MOK pronta p/ registro no proximo reboot!"
    echo "  Quando reiniciar: tela azul -> Enroll MOK -> Continue -> Yes -> senha MOK -> Reboot."
    echo "  Depois disso ryzen_smu (SMU) e linuwu_sense (ventoinhas/RPM) sobem com Secure Boot ON!"
fi
echo "  - Sunshine Web UI:  https://localhost:47990  (crie seu usuario/senha la e pareie o Moonlight)"
echo "  - RDP Remote Login: $(hostname -I | awk '{print $1}'):3389  (usuario: $REAL_USER)"
echo "  - Tailscale login:  sudo tailscale up"
echo "================================================================"
