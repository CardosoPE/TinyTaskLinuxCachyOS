#!/usr/bin/env bash
# Instalador do TinyTask Linux para CachyOS / Arch + KDE Plasma
set -euo pipefail
cd "$(dirname "$0")"

if [[ $EUID -eq 0 ]]; then
  echo "Rode como usuário normal (sem sudo); a senha é pedida quando necessário." >&2
  exit 1
fi

APP_DIR="$HOME/.local/share/tinytask-linux"
BIN_DIR="$HOME/.local/bin"

echo "[1/5] Instalando dependências (python, python-evdev, pyside6)…"
sudo pacman -S --needed --noconfirm python python-evdev pyside6

echo "[2/5] Configurando permissões (uinput + grupo input)…"
sudo install -Dm644 99-tinytask-uinput.rules /etc/udev/rules.d/99-tinytask-uinput.rules
echo uinput | sudo tee /etc/modules-load.d/tinytask-uinput.conf >/dev/null
sudo modprobe uinput || true
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --subsystem-match=input || true
sudo usermod -aG input "$USER"

echo "[3/5] Copiando o programa…"
install -d "$APP_DIR" "$BIN_DIR"
install -m644 ttcore.py ttgui.py tinytask-linux.svg "$APP_DIR/"
install -m755 tinytask_linux.py "$APP_DIR/"

cat > "$BIN_DIR/tinytask-linux" <<'EOF'
#!/usr/bin/env bash
# Launcher: usa o grupo "input" mesmo antes de reiniciar a sessão.
APP="$HOME/.local/share/tinytask-linux/tinytask_linux.py"
if id -nG | tr ' ' '\n' | grep -qx input; then
  exec python3 "$APP" "$@"
elif id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
  exec sg input -c "$(printf '%q ' python3 "$APP" "$@")"
else
  exec python3 "$APP" "$@"
fi
EOF
chmod 755 "$BIN_DIR/tinytask-linux"

echo "[4/5] Atalho no menu e ícone…"
install -Dm644 tinytask-linux.svg "$HOME/.local/share/icons/hicolor/scalable/apps/tinytask-linux.svg"
install -Dm644 tinytask-linux.desktop "$HOME/.local/share/applications/tinytask-linux.desktop"
sed -i "s|^Exec=.*|Exec=$BIN_DIR/tinytask-linux|" "$HOME/.local/share/applications/tinytask-linux.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
kbuildsycoca6 >/dev/null 2>&1 || true

echo "[5/5] Pronto!"
echo
echo "Abra pelo menu (\"TinyTask Linux\") ou rode: tinytask-linux"
echo "Se a janela avisar falta de permissão, saia e entre na sessão de novo (logout/login)."
