# Acer Nitro 5 (AN515-44) — Otimização de Bateria (≤ 15 W) & Painel Nativo NitroPower

Suíte completa de otimização de energia em nível de hardware + aplicativo nativo Windows (**NitroPower.exe**, C# WPF + System Tray, ~100 KB, zero navegador) para o **Acer Nitro 5 AN515-44** (**AMD Ryzen 5 4600H Renoir + NVIDIA GeForce GTX 1650 Optimus + 2× NVMe + tela 144 Hz**).

## Resultado real medido

| Cenário | Consumo antes | Consumo depois | Autonomia (bateria 60 Wh) |
| :--- | :---: | :---: | :---: |
| **Uso leve / navegação** | 22 – 24 W | **10,3 – 12,5 W** | **~4h50 – 5h45** |
| **Uso moderado + vídeo 4K** | 24 – 30 W | **12 – 14,5 W** | **~4h10 – 5h00** |
| **Stress 100% CPU (12 threads)** | 40 – 50+ W | **≤ 15 W** *(37,9 °C)* | **~4h00+** |
| **Na tomada (AC)** | 45 W / 144 Hz | **55 W STAPM / 62 W Fast / 92 °C + 144 Hz** | Desempenho máximo automático *(Modo Monstro até 60 W / 68 W / 95 °C)* |

---

## Novo: Aplicativo Nativo `NitroPower` (`NitroPower/`)

Aplicativo nativo Windows 64-bit em **C# WPF + System Tray** (compilado direto com o `.NET Framework 4.8` nativo do Windows, **~100 KB**, zero browser/Electron, **~1% CPU a 450 ms aberto e ~0,01% CPU minimizado na bandeja**):

- **Bandeja dinâmica (System Tray):** mostra os Watts reais ao vivo direto no ícone (verde ≤ 15 W, âmbar 15–20 W, vermelho > 20 W, azul `AC` na tomada + ponto laranja se a GTX 1650 acordar na bateria).
- **`libryzenadj.dll` in-process (P/Invoke):** leitura e gravação do SMU direto em memória (~0,3 ms, sem spawn de `ryzenadj.exe` nem crashes no `WinRing0`).
- **Handle persistente da bateria (`DeviceIoControl`) + `cfgmgr32`:** lê mW/mWh/V exatos e estado `D0/D3` da GTX 1650 sem nunca acordar a dGPU.
- **Osciloscópio ao vivo + Composição do Consumo (5 fatias):** mostra em tempo real `APU Ryzen`, `Tela (Brilho/Hz)`, `2× NVMe + Wi-Fi`, `Placa/RAM/Fans/VRM` e `GTX 1650`, com crosshair interativo e diagnóstico automático do maior vilão.
- **Controles instantâneos em tempo real:**
  - 6 perfis de 1 clique: **`AUTO`**, **`ECO ULTRA (8W)`**, **`ECO ÁGIL (9W)`**, **`EQUILIBRADO (25W)`**, **`DESEMPENHO (55W)`**, **`MONSTRO (60W)`** *(sincronizados com `auto-energia.ps1` via `manual-mode.txt`)*.
  - Tela (`60/144 Hz`), Brilho, Núcleos Ativos (`2–6c`), Turbo Boost, EPP, PCIe ASPM, GPU Global NVIDIA (`nvapi64.dll`), sliders de SMU (`STAPM`, `Fast PPT`, `Tctl °C`).
  - Subsistemas de plataforma: **Economia Windows (`ES`)**, **2× NVMe PS4 Sono Profundo**, **Wi-Fi Power Saving**, **USB Suspensão Seletiva** e **Ventoinhas Acer (`AUTO / MAX / MANUAL 20–100%`)** via WMI nativo `AcerGamingFunction` (sem precisar do NitroSense!).

---

## O que o `auto-energia.ps1` faz automaticamente

Roda invisível em segundo plano como tarefa agendada (`\Energia Automatica`, no logon como Admin) e reage em < 1 s ao plugar/desplugar da tomada, alternar a **Economia de energia** ou acordar da suspensão (respeitando qualquer modo manual escolhido no `NitroPower`):

### Modo Economia (fora da tomada)
1. **SMU do Ryzen 5 4600H (`RyzenAdj`):** `9W STAPM / 10W Fast / 72 °C` + `4 núcleos ativos (CPMAXCORES=67)` — mantém resposta ágil (2,2–3,0 GHz) com teto total ≤ 15 W.
2. **GTX 1650 dormindo em `D3` (0 W):** mantém a GTX 1650 habilitada no PnP para `D3cold`, desabilita a Função 1 (HDMI Audio `PCI\VEN_10DE&DEV_10FA`), para `NvContainerLocalSystem` e alterna o perfil global NVIDIA para iGPU via `nvapi64.dll` DRS.
3. **2× SSDs NVMe em sono profundo (PS4):** `NOPPME = 1`, `Idle Timeout = 100 ms`, `Latency Tolerance = 50 ms`, `AHCI = HIPM+DIPM`.
4. **Tela & Plataforma:** `60 Hz` (com enumeração completa de modos para drivers AMD recentes e proteção contra piscar no resume da tampa), brilho ≤ 20%, pausa o Wallpaper Engine e fecha apps pesados em segundo plano.

### Modo Desempenho (na tomada)
- Aplica **`55 W STAPM / 62 W Fast / 75 A TDC / 110 A EDC / 92 °C`** (`--max-performance`), **144 Hz**, brilho 100%, 6 núcleos / 12 threads, Boost agressivo, `ASPM = 0` e libera a GTX 1650 automaticamente.

---

## Descobertas de hardware importantes (testadas no AN515-44)

- **Nunca use `Disable-PnpDevice` na GTX 1650 neste modelo:** desabilitar a GTX 1650 no Gerenciador de Dispositivos faz o consumo **subir +5,5 a +7 W**, pois sem o `nvlddmkm` carregado o BIOS não desliga o barramento (`D3cold`).
- **Não use `HWMonitor` na bateria para medir Watts:** o `HWMonitor` consulta sensores da GTX 1650 e a acorda para `D0` (+4 a 6 W). Use o **`NitroPower.exe`** ou [`watts.ps1`](./watts.ps1).
- **VBS / HVCI (`desativar-vbs.bat`):** desligar VBS no Ryzen 5 4600H (se não usa WSL2) entrega **+10–13% em Single/Multi-core** (CPU-Z até `484 Single / 3.802 Multi` no perfil 60W/68W/95°C).
- **Áudio sem estalos (`vigia/`):** [`vigia/vigia-audio.ps1`](./vigia/vigia-audio.ps1) escuta eventos ETW de áudio em tempo real e aplica soft-reset de canal (`SoftReset.cs`) sem fechar apps.

---

## Arquivos do repositório

| Arquivo | Função |
| :--- | :--- |
| [`NitroPower/`](./NitroPower/) | App nativo C# WPF + System Tray (`NitroPower.cs`, `NitroPower.manifest`, `compilar-nitropower.ps1`, `instalar-nitropower.ps1`) |
| [`auto-energia.ps1`](./auto-energia.ps1) | Daemon principal (bateria ↔ tomada + SMU, GTX 1650, NVMe, 60/144 Hz, sync com `NitroPower`) |
| [`instalar.ps1`](./instalar.ps1) | Instalador 1-clique (baixa `RyzenAdj`, registra tarefas e fixa apps na iGPU) |
| [`watts.ps1`](./watts.ps1) | Monitor leve via terminal (sem acordar a GTX 1650) |
| [`vigia/`](./vigia/) | Watchdog ETW/WASAPI (`vigia-audio.ps1`, `GlitchWatch.cs`, `SoftReset.cs`) |
| [`desativar-vbs.bat`](./desativar-vbs.bat) / [`reativar-vbs.bat`](./reativar-vbs.bat) | Desliga/reativa VBS + VirtualMachinePlatform (boost Zen 2) |
| [`modo-monstro-bench.bat`](./modo-monstro-bench.bat) / [`teste-gpu-bateria.bat`](./teste-gpu-bateria.bat) / [`teste-teto-15w.bat`](./teste-teto-15w.bat) | Benchmarks de hardware e validação do teto ≤ 15 W |

## Instalação rápida (Windows 11, PowerShell como Administrador)

```powershell
git clone https://github.com/joabzicg/nitro5-battery-optimizer.git C:\Users\$env:USERNAME\Scripts\Energia
cd C:\Users\$env:USERNAME\Scripts\Energia
powershell -ExecutionPolicy Bypass -File .\instalar.ps1

# Compilar e instalar o painel nativo NitroPower.exe na bandeja (elevado no logon):
cd .\NitroPower
powershell -ExecutionPolicy Bypass -File .\compilar-nitropower.ps1
powershell -ExecutionPolicy Bypass -File .\instalar-nitropower.ps1
```
