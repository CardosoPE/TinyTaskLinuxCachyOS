#!/usr/bin/env bash
# Remove o TinyTask Linux (não remove pacotes nem o grupo input do seu usuário)
set -euo pipefail
rm -rf "$HOME/.local/share/tinytask-linux" "$HOME/.config/tinytask-linux"
rm -f "$HOME/.local/bin/tinytask-linux" \
      "$HOME/.local/share/applications/tinytask-linux.desktop" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/tinytask-linux.svg"
sudo rm -f /etc/udev/rules.d/99-tinytask-uinput.rules /etc/modules-load.d/tinytask-uinput.conf
sudo udevadm control --reload-rules || true
echo "Removido. (Para sair do grupo input: sudo gpasswd -d $USER input)"
