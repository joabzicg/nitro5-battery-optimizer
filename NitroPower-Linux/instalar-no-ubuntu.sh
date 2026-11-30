#!/usr/bin/env bash
# ==============================================================================
# Instalador 1-Comando: Nitro Power Linux + Audio Anti-Estalo + Google Drive Sync
# Acer Nitro 5 AN515-44 (Ryzen 5 4600H + GTX 1650) — Ubuntu 24.04+
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="/opt/nitro-power"
HELPER_DST="/usr/local/sbin/nitro-power-helper"

echo "========================================================"
echo "  NITRO POWER LINUX — INSTALADOR ACER NITRO 5 AN515-44"
echo "========================================================"

# 1. Dependencias nativas (PyQt6, build ryzenadj, iw, rclone, fuse3)
echo "[1/6] Instalando dependencias..."
sudo apt-get update -qq
sudo apt-get install -y python3-pyqt6 git cmake build-essential libpci-dev iw rclone fuse3 rsync

# 2. Compila e instala ryzenadj nativo para Linux (se ainda nao estiver instalado)
if ! command -v ryzenadj >/dev/null 2>&1; then
    echo "[2/6] Compilando RyzenAdj nativo para Linux..."
    TMP_RA="$(mktemp -d)"
    git clone --depth 1 https://github.com/FlyGoat/RyzenAdj.git "$TMP_RA"
    mkdir -p "$TMP_RA/build"
    cmake -S "$TMP_RA" -B "$TMP_RA/build" -DCMAKE_BUILD_TYPE=Release
    cmake --build "$TMP_RA/build" -j"$(nproc)"
    sudo install -m 755 "$TMP_RA/build/ryzenadj" /usr/local/bin/ryzenadj
    rm -rf "$TMP_RA"
    echo "      RyzenAdj instalado em /usr/local/bin/ryzenadj"
else
    echo "[2/6] RyzenAdj ja instalado: $(command -v ryzenadj)"
fi

# 3. Instala app + helper privilegiado + regra sudoers (sem senha so pro helper)
echo "[3/6] Instalando Nitro Power em $APP_DIR..."
sudo mkdir -p "$APP_DIR"
sudo install -m 755 "$SCRIPT_DIR/nitro_power_linux.py" "$APP_DIR/nitro_power_linux.py"
sudo install -m 755 "$SCRIPT_DIR/nitro-power-helper.py" "$HELPER_DST"
sudo install -m 755 "$SCRIPT_DIR/gdrive-sync-ubuntu.sh" "$APP_DIR/gdrive-sync-ubuntu.sh"

USER_NAME="${SUDO_USER:-$USER}"
echo "$USER_NAME ALL=(root) NOPASSWD: $HELPER_DST" | sudo tee /etc/sudoers.d/nitro-power >/dev/null
sudo chmod 440 /etc/sudoers.d/nitro-power

# 4. Atalho no Menu de Aplicativos + Autostart na bandeja
echo "[4/6] Criando atalho no Menu + Autostart na bandeja..."
mkdir -p "$HOME/.local/share/applications" "$HOME/.config/autostart"
cat > "$HOME/.local/share/applications/nitro-power.desktop" <<EOF
[Desktop Entry]
Name=Nitro Power
Comment=Gerenciador de Energia, SMU Ryzen e Ventoinhas — Acer Nitro 5 AN515-44
Exec=python3 $APP_DIR/nitro_power_linux.py
Icon=utilities-system-monitor
Terminal=false
Type=Application
Categories=System;Utility;
EOF

cat > "$HOME/.config/autostart/nitro-power.desktop" <<EOF
[Desktop Entry]
Name=Nitro Power (Tray)
Exec=python3 $APP_DIR/nitro_power_linux.py --tray
Icon=utilities-system-monitor
Terminal=false
Type=Application
X-GNOME-Autostart-enabled=true
EOF

# 5. Fix de Audio anti-estalo no Ubuntu tambem (desativa D3 sleep agressivo do snd_hda_intel!)
echo "[5/6] Aplicando fix de audio anti-estalo (snd_hda_intel power_save=0)..."
echo "options snd_hda_intel power_save=0 power_save_controller=N" | sudo tee /etc/modprobe.d/nitro5-audio-no-pop.conf >/dev/null

# 6. Inicia o Nitro Power na hora e oferece ativar o Google Drive Sync
echo "[6/6] Iniciando Nitro Power..."
nohup python3 "$APP_DIR/nitro_power_linux.py" >/dev/null 2>&1 &

echo ""
echo "========================================================"
echo "  NITRO POWER INSTALADO E RODANDO NO UBUNTU!"
echo "========================================================"
echo "Para ativar o Google Drive (~/GoogleDrive + sync ~/Joab) agora, rode:"
echo "  bash $APP_DIR/gdrive-sync-ubuntu.sh"
echo ""
read -r -p "Deseja configurar o Google Drive Sync agora? [S/n] " resp
if [[ -z "$resp" || "$resp" =~ ^[SsYy]$ ]]; then
    bash "$APP_DIR/gdrive-sync-ubuntu.sh"
fi
