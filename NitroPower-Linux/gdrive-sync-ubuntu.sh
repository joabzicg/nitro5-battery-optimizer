#!/usr/bin/env bash
# ==============================================================================
# Google Drive no Ubuntu 24.04 igual ao Google Drive Desktop do Windows!
# - Monta todo o Google Drive em ~/GoogleDrive (igual G:\ no Windows, com cache VFS)
# - Sincroniza bidirecionalmente ~/Joab <-> Google Drive (rclone bisync a cada 5 min)
# - Aproveita os arquivos ja baixados em C:\Users\xfalc\Joab (NTFS) pra nao baixar 20 GB de novo!
# ==============================================================================
set -euo pipefail

echo "=== Configurando Google Drive Sync (rclone) no Ubuntu ==="

if ! command -v rclone >/dev/null 2>&1; then
    echo "Instalando rclone + fuse3..."
    sudo apt-get update -qq
    sudo apt-get install -y rclone fuse3
fi

# Permite allow_other no FUSE (melhor integracao com Nautilus/apps)
if grep -q '^#user_allow_other' /etc/fuse.conf 2>/dev/null; then
    sudo sed -i 's/^#user_allow_other/user_allow_other/' /etc/fuse.conf
fi

# 1. Configura remote 'gdrive' se ainda nao existir (abre o navegador 1 unica vez p/ OAuth)
if ! rclone listremotes | grep -q '^gdrive:$'; then
    echo ""
    echo ">>> Vai abrir o navegador pra autorizar sua conta Google no rclone (remote: gdrive)..."
    rclone config create gdrive drive scope=drive
fi

mkdir -p "$HOME/GoogleDrive" "$HOME/Joab" "$HOME/.config/systemd/user"

# 2. Opcional: se existir C:\Users\xfalc\Joab montado do SSD do Windows, copia pro ~/Joab local pra evitar baixar 20GB!
WIN_JOAB=$(find /media /mnt -maxdepth 4 -type d -path "*/Users/xfalc/Joab" 2>/dev/null | head -n 1 || true)
if [ -n "$WIN_JOAB" ] && [ -z "$(ls -A "$HOME/Joab" 2>/dev/null)" ]; then
    echo ">>> Achada copia local do Windows em $WIN_JOAB! Copiando pro $HOME/Joab (zero download)..."
    rsync -a --info=progress2 "$WIN_JOAB/" "$HOME/Joab/"
fi

# 3. Servico systemd --user: Monta ~/GoogleDrive igual ao G:\ do Windows
cat > "$HOME/.config/systemd/user/gdrive-mount.service" <<'EOF'
[Unit]
Description=Google Drive Virtual Mount (~/GoogleDrive - estilo G:\ do Windows)
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
ExecStart=/usr/bin/rclone mount gdrive: %h/GoogleDrive \
    --vfs-cache-mode full \
    --vfs-cache-max-age 72h \
    --vfs-cache-max-size 10G \
    --dir-cache-time 30m \
    --poll-interval 30s \
    --buffer-size 32M \
    --log-level INFO
ExecStop=/bin/fusermount3 -uz %h/GoogleDrive
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF

# 4. Servico + Timer systemd --user: Sincronizacao bidirecional da pasta ~/Joab a cada 5 min
# Detecta o caminho da pasta Joab no Google Drive (Outros computadores/Meu computador/Joab ou Joab na raiz)
REMOTE_JOAB="gdrive:Joab"
if rclone lsd "gdrive:Outros computadores/Meu computador/Joab" >/dev/null 2>&1; then
    REMOTE_JOAB="gdrive:Outros computadores/Meu computador/Joab"
fi
echo ">>> Remote escolhido para bisync: $REMOTE_JOAB"

cat > "$HOME/.config/systemd/user/gdrive-joab-bisync.service" <<EOF
[Unit]
Description=Sincronizacao Bidirecional ~/Joab <-> Google Drive
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/rclone bisync %h/Joab "${REMOTE_JOAB}" --create-empty-src-dirs --compare size,modtime --resilient --recover --max-lock 2m --fast-list
EOF

cat > "$HOME/.config/systemd/user/gdrive-joab-bisync.timer" <<'EOF'
[Unit]
Description=Executa sincronizacao bidirecional ~/Joab a cada 5 minutos

[Timer]
OnBootSec=45s
OnUnitActiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target
EOF

# 5. Adiciona ~/GoogleDrive e ~/Joab aos favoritos do Nautilus (barra lateral do Arquivos!)
BOOKMARKS="$HOME/.config/gtk-3.0/bookmarks"
mkdir -p "$(dirname "$BOOKMARKS")"
grep -qxF "file://$HOME/GoogleDrive Google Drive" "$BOOKMARKS" 2>/dev/null || echo "file://$HOME/GoogleDrive Google Drive" >> "$BOOKMARKS"
grep -qxF "file://$HOME/Joab Joab (Sync)" "$BOOKMARKS" 2>/dev/null || echo "file://$HOME/Joab Joab (Sync)" >> "$BOOKMARKS"

# 6. Primeira sincronizacao (--resync) + ativacao dos servicos
systemctl --user daemon-reload
systemctl --user enable --now gdrive-mount.service

echo ">>> Inicializando bisync de $HOME/Joab <-> $REMOTE_JOAB ..."
rclone bisync "$HOME/Joab" "$REMOTE_JOAB" --resync --create-empty-src-dirs --compare size,modtime || true
systemctl --user enable --now gdrive-joab-bisync.timer

echo ""
echo "=== GOOGLE DRIVE NO UBUNTU 100% PRONTO! ==="
echo "  - Drive completo montado em:  $HOME/GoogleDrive  (igual ao G:\ do Windows)"
echo "  - Pasta sincronizada 2-vias:  $HOME/Joab         (sincroniza a cada 5 min)"
