# Contexto para Continuar no Antigravity (Ubuntu 24.04 Dual-Boot)

> **Para o Antigravity no Ubuntu:** Leia este arquivo inteiro antes de agir. O usuário acabou de fazer uma reinstalação limpa + otimização completa no Windows 11 deste mesmo notebook e agora está entrando no **Ubuntu 24.04 (dual-boot)** para instalar/polir o port nativo do **Nitro Power Linux** e configurar o **Google Drive Sync** estilo Windows. Mantenha o tom casual, direto e em português do Brasil (sem enrolação).

---

## 1. Hardware & Dual-Boot (Acer Nitro 5 AN515-44)
- **CPU / APU:** AMD Ryzen 5 4600H (Renoir, 6c/12t, Radeon Vega 6 iGPU)
- **dGPU:** NVIDIA GeForce GTX 1650 (Optimus — **REGRA DE OURO:** nunca desabilitar no PCIe/BIOS, senão sobe +5,5 a +7 W; manter em `runtime_status = suspended` / `D3Cold` na bateria!)
- **RAM:** 32 GB DDR4-3200 Dual-Channel
- **Armazenamento:**
  - SSD 1 (Crucial P310 NVMe): Windows 11 26H2 (`C:`)
  - SSD 0 (WD SN530 NVMe): partição compartilhada NTFS `D:` + partição EFI FAT32 (`EFI/ubuntu/`) + **Ubuntu 24.04** (`ext4`, UUID `56eb2255-e4ae-4335-8202-13b5eebad15a`)
- **Tela / Bateria:** 15.6" 1080p IPS 144 Hz (60 Hz na bateria poupa ~2,5 W) · Bateria 60,8 Wh
- **Secure Boot:** ATIVO (`UEFISecureBootEnabled = 1`) — menu GRUB 1080p personalizado já está instalado em `EFI/ubuntu/themes/tela/` com `Windows 11` como `default=0` (5s).
- **Relógio Dual-Boot (Décalage Horaire):** Windows já foi configurado com `RealTimeIsUniversal = 1` (RTC em **UTC**, igual ao Ubuntu) e `HiberbootEnabled = 0` (Fast Startup desligado, então partições NTFS `C:` e `D:` montam limpas no Ubuntu!).

---

## 2. Tudo que Já Foi Feito e Validado no Windows 11
- **Nitro Power (Windows — `NitroPower/`):**
  - App nativo C# WPF 64-bit (`NitroPower.exe`, ~109 KB, 49 MB RAM, <0,5% CPU aberto / ~0,01% CPU na bandeja) com `libryzenadj.dll` in-process, osciloscópio + composição de potência 5-way, 6 modos atômicos (`AUTO`, `ECO ULTRA 8W`, `ECO AGIL 9W`, `EQUILIBRADO 25W`, `DESEMPENHO 55W`, `MONSTRO 60W`), auto-`MONSTRO` ao plugar carregador, retorno ao modo bateria ao desplugar, botão **`DETECCAO: ON / PAUSADA`**, controle de subsistemas (ES/NVMe/Wi-Fi/USB — zero economia no `MONSTRO` e `DESEMPENHO`), e ventoinhas Acer WMI (`AUTO / MAX / MANUAL` + RPM real CPU/GPU).
  - Consumo real medido na bateria em `ECO ULTRA`: **`-11,2 W` a `-12,7 W`** (~5h de autonomia com 100%).
- **Áudio sem estalos:**
  - `Vigia de Audio v2` (`vigia/` — ETW instantâneo com micro-flusher 150ms + `SoftReset.RunFast` ~37ms) + `MSI Mode = 1` no AMD HDA + `Realtek D3 Idle Sleep OFF` + Intel Wi-Fi AX200 atualizado (`24.20.2.1`) → **zero estalos pós-reboot!**
  - Equalizer APO 1.4.2 + app local Python `Equalizador` restaurados e ativos.
- **Drivers limpos:** AMD Chipset `8.09.28.1124`, AMD Radeon `26.11.2`, NVIDIA `621.40` (`nvaci.inf` Acer), Intel AX200 `24.20.2.1`, MPO fix (`OverlayTestMode = 5`), VBS/Hypervisor desativado (`hypervisorlaunchtype off`, sem WSL2).
- **Dados & Programas restaurados:**
  - Documentos antigos (453 MB) recuperados para `C:\Users\xfalc\Documents`.
  - Pasta `Joab` (`2017`–`2026`, 22+ GB) baixada do Google Drive para `C:\Users\xfalc\Joab` (pode ser reaproveitada pelo script de sync do Ubuntu via NTFS para não baixar tudo de novo!).
  - WSL antigo (`ext4.vhdx`) inspecionado: tinha apenas ROS 2 Lyrical + testes de `turtlesim` (sem projetos pessoais). Histórico de instalação do ROS 2 salvo em `D:\Backup-WSL-Para-Ubuntu\home\xfalc\.bash_history`.

---

## 3. Próximas Missões Aqui no Ubuntu 24.04

Os scripts já foram criados no Windows, convertidos para `LF` (Unix), validados com `py_compile` e estão tanto neste repo (`NitroPower-Linux/`) quanto em `D:\NitroPower-Ubuntu\`:

### Missão A — Instalar, Testar e Polir o **Nitro Power Linux** (`NitroPower-Linux/`)
1. Rodar `bash NitroPower-Linux/instalar-no-ubuntu.sh` (instala `python3-pyqt6`, compila `ryzenadj` nativo para Linux em `/usr/local/bin/ryzenadj`, instala `/opt/nitro-power/nitro_power_linux.py` + `/usr/local/sbin/nitro-power-helper` com `/etc/sudoers.d/nitro-power`, cria atalho no menu + autostart na bandeja e aplica `/etc/modprobe.d/nitro5-audio-no-pop.conf` com `snd_hda_intel power_save=0`).
2. **Validar e refinar ao vivo no hardware real do Ubuntu:**
   - Testar `sudo -n /usr/local/sbin/nitro-power-helper read-smu` (confirmar que `ryzenadj -i` lê STAPM/Fast/Tctl com Secure Boot — se Secure Boot bloquear `/dev/mem` por `kernel_lockdown`, checar `ryzen_smu` DKMS assinado MOK ou ajustar política).
   - Confirmar troca de taxa de atualização **60 Hz ↔ 144 Hz no Wayland (GNOME Mutter)** — se `xrandr`/`gnome-randr` não estiver presente, implementar troca nativa via `gdbus` (`org.gnome.Mutter.DisplayConfig`) ou instalar `gnome-monitor-config` / `gdctl`!
   - Confirmar **ícone na bandeja do GNOME** (se GNOME não mostrar tray icon, instalar/ativar `gnome-shell-extension-appindicator`).
   - Confirmar **controle de ventoinhas + RPM real** no AN515-44 (verificar se `acer-wmi` nativo já expõe `hwmon` ou se vale instalar `linuwu-sense` para controle manual `%` + Turbo/Auto igual ao Windows!).
   - Confirmar **GTX 1650 em `D3` (`suspended`)** na bateria (`cat /sys/bus/pci/devices/0000:01:00.0/power/runtime_status`) e medir o consumo real em Watts na bateria em `ECO ULTRA` (`<= 12–13 W`!).

### Missão B — **Google Drive no Ubuntu igual ao Windows** (`NitroPower-Linux/gdrive-sync-ubuntu.sh`)
1. Configurar `rclone` com OAuth na conta Google do usuário (remote `gdrive:`).
2. Ativar os **2 serviços `systemd --user`**:
   - **`gdrive-mount.service`:** monta todo o Drive em `~/GoogleDrive` com `--vfs-cache-mode full` (igual ao `G:\` do Windows, fixado na barra lateral do Nautilus).
   - **`gdrive-joab-bisync.service` + `.timer` (5 min):** sincronização bidirecional real de `~/Joab` ↔ `gdrive:Outros computadores/Meu computador/Joab` (ou `gdrive:Joab`), **copiando primeiro de `C:\Users\xfalc\Joab` (NTFS montado) para `~/Joab`** (ou usando a pasta compartilhada diretamente se o usuário preferir não duplicar 22 GB!).
3. Testar criando/editando um arquivo teste e verificando se sincroniza nas duas direções!

### Missão C — Extras / Qualidade de Vida no Ubuntu (se o usuário pedir)
- Verificar se o **áudio** no Ubuntu está 100% sem estalos (PipeWire + `snd_hda_intel power_save=0`) e se quer **EasyEffects** com a mesma curva DTS Música do `dts-like.txt`.
- Se o usuário quiser **ROS 2 Lyrical** no Ubuntu nativo, os comandos exatos estão em `D:\Backup-WSL-Para-Ubuntu\home\xfalc\.bash_history`.
- Sempre fazer `git commit && git push` das melhorias do `NitroPower-Linux/` de volta para `https://github.com/joabzicg/nitro5-battery-optimizer`!
