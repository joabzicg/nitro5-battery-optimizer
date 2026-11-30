# Vigia de Áudio

Watchdog para Windows que destrava o áudio quando o motor de áudio fica preso "pipocando" (estalos contínuos) depois de uma travadinha da CPU. Isso acontece sem a música parar e sem precisar reiniciar o PC.

## O problema

Às vezes uma travadinha da CPU faz o motor de áudio do Windows entrar num estado em que ele perde buffers sem parar: o som fica estalando e ele não se recupera sozinho. Pausar a música não resolve. O Windows registra isso como eventos `Glitch` no ETW (provider `Microsoft.Windows.Audio.KernelStreamingEndpoint`, `{553ca39b-c608-566d-18ae-7b9a03a39acd}`), dezenas por segundo, por minutos.

## Como o vigia resolve

1. `GlitchWatch.cs` abre uma sessão ETW em tempo real (`logman ... -rt`) e conta os eventos de glitch (nível 5) por segundo.
2. `vigia-audio.ps1` age quando há 8 ou mais glitches/s por 3 segundos seguidos. Ele chama um "destravão", com no mínimo 20 s entre dois destravões.
3. `SoftReset.cs` faz o destravão pela interface `IPolicyConfig` (`SetDeviceFormat`):
   - troca a taxa de amostragem da saída padrão e volta para a original;
   - em fones Bluetooth, só reaplica o mesmo formato.

   Isso reabre o canal com o driver sem fechar os apps: a música continua tocando.
4. Tudo fica registrado em `%LOCALAPPDATA%\Energia\vigia-audio.log`.

## Instalação

Num PowerShell como administrador:

```powershell
.\instalar-vigia.ps1
```

O script cria a tarefa agendada **Vigia de Audio**, que inicia no logon, com privilégio elevado e sem janela, e já a inicia.

## Testes

- `stress.ps1`: gera engasgos artificiais na CPU por 6 s para provocar glitches.
- `test-reset.ps1`: roda um destravão manual e registra as sessões de áudio antes e depois.

Ajuste `$Limite`, `$Segundos` e `$Intervalo` no topo de `vigia-audio.ps1` se precisar.
