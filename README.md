# TinyTask Linux

Gravador e repetidor de macros de **teclado e mouse** para CachyOS / Arch + KDE Plasma
(Wayland ou X11), inspirado no TinyTask do Windows.

## Instalar

```bash
tar xzf tinytask-linux.tar.gz
cd tinytask-linux
./install.sh
```

O instalador:
- instala `python-evdev` e `pyside6` (pacman);
- cria a regra udev para `/dev/uinput`, carrega o módulo `uinput` no boot;
- adiciona seu usuário ao grupo `input`;
- instala o app em `~/.local/share/tinytask-linux`, o comando `tinytask-linux` e o atalho no menu.

Depois, se a janela avisar falta de permissão, faça **logout/login** uma vez.

## Usar

| Ação | Botão | Atalho global (padrão) |
|---|---|---|
| Gravar / parar gravação | ⏺ Gravar | **F8** |
| Reproduzir / parar | ▶ Reproduzir | **F9** |

- Ao gravar ou reproduzir, a janela some para a bandeja do sistema; os atalhos funcionam mesmo assim.
- Quando iniciada pelo botão, há uma pequena espera (≈1 s) para você trocar de janela.
- Opções: repetições (0 = infinito), pausa entre repetições, velocidade (0,1× a 20×).
- **Abrir/Salvar** usa arquivos `.ttk` (JSON). A última gravação é restaurada automaticamente.
- Os atalhos podem ser trocados (F1–F12, Pause, ScrollLock). Eles não entram na gravação.

### Âncora (recomendado para cliques precisos)

No Wayland não existe como ler ou definir a posição absoluta do mouse, então a gravação guarda
movimentos *relativos*. Com **Âncora** marcada, o programa leva o ponteiro ao canto superior esquerdo
antes de gravar e antes de cada repetição, de modo que o ponto de partida seja sempre o mesmo.
Para melhor fidelidade, em *Configurações do Sistema → Mouse e touchpad* use perfil de aceleração
**Plano** (flat).

### Linha de comando

```bash
tinytask-linux --record macro.ttk [--anchor]
tinytask-linux --play macro.ttk --loops 0 --speed 2 --delay 0.5   # 0 = infinito
```

## Limitações

- Grava mouse (movimento, botões, rolagem) e teclado. **Touchpad** e telas de toque não são
  gravados; use um mouse.
- Resolução, escala e posição das janelas devem ser as mesmas entre gravar e reproduzir.
- Jogos com anti-cheat podem bloquear entrada virtual.
- As teclas de atalho (F8/F9) também chegam ao app em foco, pois o programa só observa as teclas.

## Segurança

Estar no grupo `input` permite que programas do seu usuário leiam todas as teclas digitadas.
É o mesmo requisito de ferramentas como `ydotool`/`evsieve`. Para remover: `./uninstall.sh` e
`sudo gpasswd -d $USER input`.

## Problemas comuns

- **"Sem permissão para ler /dev/input"**: faça logout/login; confira com `id | grep input`.
- **Reprodução sem efeito**: `ls -l /dev/uinput` deve mostrar grupo `input` e modo `crw-rw----`.
  Se não, `sudo modprobe uinput && sudo udevadm trigger`.
- **Cliques fora do lugar**: ative a Âncora, regrave, e use aceleração plana.
