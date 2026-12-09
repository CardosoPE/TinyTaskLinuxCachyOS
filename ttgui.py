"""Interface Qt (PySide6) do TinyTask Linux."""
import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import ttcore as core

APP_NAME = "TinyTask Linux"
FILTER = "Gravações TinyTask (*.ttk);;Todos os arquivos (*)"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "tinytask-linux"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "tinytask-linux"
SETTINGS = CONFIG_DIR / "settings.json"
LAST = DATA_DIR / "ultima.ttk"

DEFAULTS = {
    "record_key": "F8",
    "play_key": "F9",
    "loops": 1,
    "delay": 0.0,
    "speed": 1.0,
    "anchor": False,
}


def load_settings():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(SETTINGS.read_text()))
    except (OSError, ValueError):
        pass
    for k in ("record_key", "play_key"):
        if cfg[k] not in core.HOTKEY_CODES:
            cfg[k] = DEFAULTS[k]
    return cfg


def save_settings(cfg):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(cfg, indent=2))
    except OSError:
        pass


class Bridge(QObject):
    hotkey = Signal(str)
    play_done = Signal(str)


class MainWindow(QMainWindow):
    def __init__(self, icon):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon)
        self.cfg = load_settings()
        self.macro = core.Macro()
        self.state = "idle"  # idle | recording | playing
        self.player = None
        self._rec_timer = None
        self._rec_started = 0.0

        self.bridge = Bridge()
        self.bridge.hotkey.connect(self.on_hotkey)
        self.bridge.play_done.connect(self.on_play_done)

        self._build_ui()
        self._build_tray(icon)

        self.monitor = core.InputMonitor(on_hotkey=self.bridge.hotkey.emit)
        self.apply_hotkeys()
        self.monitor.start()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(200)

        if LAST.exists():
            try:
                self.macro = core.Macro.load(str(LAST))
            except (OSError, ValueError):
                pass
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QWidget()
        lay = QVBoxLayout(root)

        self.lbl_status = QLabel()
        self.lbl_status.setStyleSheet("font-size: 20px; font-weight: bold;")
        self.lbl_info = QLabel()
        self.lbl_warn = QLabel()
        self.lbl_warn.setWordWrap(True)
        self.lbl_warn.setStyleSheet("color: #c0392b;")
        lay.addWidget(self.lbl_status)
        lay.addWidget(self.lbl_info)
        lay.addWidget(self.lbl_warn)

        row = QHBoxLayout()
        self.btn_rec = QPushButton()
        self.btn_play = QPushButton()
        self.btn_stop = QPushButton("⏹  Parar")
        for b in (self.btn_rec, self.btn_play, self.btn_stop):
            b.setMinimumHeight(44)
            row.addWidget(b)
        self.btn_rec.clicked.connect(lambda: self.start_recording(delayed=True))
        self.btn_play.clicked.connect(lambda: self.start_playback(delayed=True))
        self.btn_stop.clicked.connect(self.stop_all)
        lay.addLayout(row)

        g_play = QGroupBox("Reprodução")
        f = QFormLayout(g_play)
        self.spin_loops = QSpinBox()
        self.spin_loops.setRange(0, 999999)
        self.spin_loops.setSpecialValueText("∞ infinito")
        self.spin_loops.setValue(int(self.cfg["loops"]))
        self.spin_delay = QDoubleSpinBox()
        self.spin_delay.setRange(0, 3600)
        self.spin_delay.setDecimals(2)
        self.spin_delay.setSuffix(" s")
        self.spin_delay.setValue(float(self.cfg["delay"]))
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.1, 20)
        self.spin_speed.setDecimals(2)
        self.spin_speed.setSingleStep(0.25)
        self.spin_speed.setSuffix(" ×")
        self.spin_speed.setValue(float(self.cfg["speed"]))
        f.addRow("Repetições:", self.spin_loops)
        f.addRow("Pausa entre repetições:", self.spin_delay)
        f.addRow("Velocidade:", self.spin_speed)
        lay.addWidget(g_play)

        g_rec = QGroupBox("Gravação")
        v = QVBoxLayout(g_rec)
        self.chk_anchor = QCheckBox("Âncora: iniciar com o ponteiro no canto superior esquerdo")
        self.chk_anchor.setToolTip(
            "Leva o mouse ao canto (0,0) antes de gravar e antes de cada repetição.\n"
            "Torna os cliques muito mais precisos, pois o Wayland não permite\n"
            "ler/definir a posição absoluta do ponteiro."
        )
        self.chk_anchor.setChecked(bool(self.cfg["anchor"]))
        v.addWidget(self.chk_anchor)
        lay.addWidget(g_rec)

        g_keys = QGroupBox("Atalhos globais (funcionam com a janela escondida)")
        kf = QFormLayout(g_keys)
        self.cmb_rec = QComboBox()
        self.cmb_play = QComboBox()
        for c in (self.cmb_rec, self.cmb_play):
            c.addItems(list(core.HOTKEY_CODES))
        self.cmb_rec.setCurrentText(self.cfg["record_key"])
        self.cmb_play.setCurrentText(self.cfg["play_key"])
        self.cmb_rec.currentTextChanged.connect(lambda _: self._hotkey_changed(self.cmb_rec))
        self.cmb_play.currentTextChanged.connect(lambda _: self._hotkey_changed(self.cmb_play))
        kf.addRow("Gravar / parar gravação:", self.cmb_rec)
        kf.addRow("Reproduzir / parar:", self.cmb_play)
        lay.addWidget(g_keys)

        files = QHBoxLayout()
        b_open = QPushButton("📂  Abrir…")
        b_save = QPushButton("💾  Salvar…")
        b_open.clicked.connect(self.open_file)
        b_save.clicked.connect(self.save_file)
        files.addWidget(b_open)
        files.addWidget(b_save)
        lay.addLayout(files)

        self.setCentralWidget(root)

    def _build_tray(self, icon):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        for text, fn in (
            ("Mostrar janela", self.show_window),
            ("Gravar", lambda: self.start_recording(delayed=False)),
            ("Reproduzir", lambda: self.start_playback(delayed=False)),
            ("Parar", self.stop_all),
        ):
            a = QAction(text, self)
            a.triggered.connect(fn)
            menu.addAction(a)
        menu.addSeparator()
        quit_a = QAction("Sair", self)
        quit_a.triggered.connect(self.quit_app)
        menu.addAction(quit_a)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.show_window() if r == QSystemTrayIcon.Trigger else None
        )
        self.tray.show()

    # ----------------------------------------------------------- helpers
    def notify(self, msg):
        if self.tray:
            self.tray.showMessage(APP_NAME, msg, QSystemTrayIcon.Information, 2500)

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_window(self):
        if self.tray:
            self.hide()
        else:
            self.showMinimized()

    def apply_hotkeys(self):
        self.monitor.set_hotkeys(self.cmb_rec.currentText(), self.cmb_play.currentText())
        self.btn_rec.setText(f"⏺  Gravar ({self.cmb_rec.currentText()})")
        self.btn_play.setText(f"▶  Reproduzir ({self.cmb_play.currentText()})")

    def _hotkey_changed(self, changed):
        if self.cmb_rec.currentText() == self.cmb_play.currentText():
            other = self.cmb_play if changed is self.cmb_rec else self.cmb_rec
            fallback = next(
                k for k in core.HOTKEY_CODES if k != changed.currentText()
            )
            other.blockSignals(True)
            other.setCurrentText(fallback)
            other.blockSignals(False)
        self.apply_hotkeys()

    def set_state(self, state):
        self.state = state
        self.refresh()

    def refresh(self):
        idle = self.state == "idle"
        self.btn_rec.setEnabled(idle)
        self.btn_play.setEnabled(idle and bool(self.macro.events))
        self.btn_stop.setEnabled(not idle)
        for w in (self.spin_loops, self.spin_delay, self.spin_speed, self.chk_anchor,
                  self.cmb_rec, self.cmb_play):
            w.setEnabled(idle)
        self.tick()

    def tick(self):
        st = self.monitor.status() if hasattr(self, "monitor") else "starting"
        if st == "noperm":
            self.lbl_warn.setText(
                "⚠ Sem permissão para ler /dev/input. Rode ./install.sh, "
                "depois saia e entre na sessão novamente."
            )
        elif st == "nodev":
            self.lbl_warn.setText("⚠ Nenhum teclado/mouse encontrado.")
        else:
            self.lbl_warn.setText("")

        if self.state == "recording":
            el = time.monotonic() - self._rec_started
            self.lbl_status.setText("🔴 Gravando…")
            self.lbl_status.setStyleSheet("font-size: 20px; font-weight: bold; color: #c0392b;")
            self.lbl_info.setText(f"{self.monitor.event_count()} eventos · {max(el, 0):.1f} s")
        elif self.state == "playing":
            p = self.player
            total = self.spin_loops.value()
            rep = f"{p.loop_index}/{total}" if total else f"{p.loop_index}/∞"
            self.lbl_status.setText("🟢 Reproduzindo…")
            self.lbl_status.setStyleSheet("font-size: 20px; font-weight: bold; color: #27ae60;")
            self.lbl_info.setText(f"Repetição {rep} · {p.elapsed:.1f} / {self.macro.duration:.1f} s")
        else:
            self.lbl_status.setText("Pronto")
            self.lbl_status.setStyleSheet("font-size: 20px; font-weight: bold;")
            if self.macro.events:
                anchor = " · com âncora" if self.macro.anchor else ""
                self.lbl_info.setText(
                    f"{len(self.macro.events)} eventos · {self.macro.duration:.1f} s{anchor}"
                )
            else:
                self.lbl_info.setText("Nenhuma gravação. Pressione Gravar para começar.")

    # ----------------------------------------------------------- ações
    def on_hotkey(self, name):
        if name == "record":
            if self.state == "recording":
                self.stop_recording()
            elif self.state == "idle":
                self.start_recording(delayed=False)
        elif name == "play":
            if self.state == "playing":
                self.stop_all()
            elif self.state == "idle":
                self.start_playback(delayed=False)

    def start_recording(self, delayed):
        if self.state != "idle":
            return
        if self.monitor.status() == "noperm":
            QMessageBox.warning(self, APP_NAME, self.lbl_warn.text())
            return
        anchor = self.chk_anchor.isChecked()
        if anchor and not core.uinput_ok():
            QMessageBox.warning(
                self, APP_NAME,
                "Sem acesso a /dev/uinput; a âncora será desativada.\n"
                "Rode o install.sh e reinicie a sessão.",
            )
            anchor = False
        self._rec_started = time.monotonic() + (1.2 if delayed else 0)
        self.set_state("recording")
        self.hide_window()

        def go():
            self._rec_timer = None
            self.monitor.start_recording(anchor)
            self._rec_started = time.monotonic()

        if delayed:
            self._rec_timer = QTimer(self)
            self._rec_timer.setSingleShot(True)
            self._rec_timer.timeout.connect(go)
            self._rec_timer.start(1200)
        else:
            go()
        self.notify(f"Gravando — {self.cmb_rec.currentText()} para parar")

    def stop_recording(self):
        if self._rec_timer:
            self._rec_timer.stop()
            self._rec_timer = None
        self.macro = self.monitor.stop_recording()
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            self.macro.save(str(LAST))
        except OSError:
            pass
        self.set_state("idle")
        self.show_window()

    def start_playback(self, delayed):
        if self.state != "idle" or not self.macro.events:
            return
        if not core.uinput_ok():
            QMessageBox.warning(
                self, APP_NAME,
                "Sem acesso a /dev/uinput.\nRode o install.sh e reinicie a sessão.",
            )
            return
        self._save_cfg()
        self.player = core.Player(
            self.macro,
            loops=self.spin_loops.value(),
            delay=self.spin_delay.value(),
            speed=self.spin_speed.value(),
            start_delay=1.0 if delayed else 0.0,
            on_done=lambda err: self.bridge.play_done.emit(err or ""),
        )
        self.set_state("playing")
        self.hide_window()
        self.player.start()
        self.notify(f"Reproduzindo — {self.cmb_play.currentText()} para parar")

    def stop_all(self):
        if self.state == "recording":
            self.stop_recording()
        elif self.state == "playing" and self.player:
            self.player.stop()

    def on_play_done(self, err):
        self.player = None
        self.set_state("idle")
        if err:
            self.show_window()
            QMessageBox.warning(self, APP_NAME, err)
        else:
            self.notify("Reprodução concluída")

    # ----------------------------------------------------------- arquivos
    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir gravação", str(Path.home()), FILTER)
        if not path:
            return
        try:
            self.macro = core.Macro.load(path)
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, APP_NAME, f"Não foi possível abrir:\n{ex}")
            return
        self.chk_anchor.setChecked(self.macro.anchor)
        self.refresh()

    def save_file(self):
        if not self.macro.events:
            QMessageBox.information(self, APP_NAME, "Não há gravação para salvar.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Salvar gravação", str(Path.home() / "macro.ttk"), FILTER
        )
        if not path:
            return
        if not path.lower().endswith(".ttk"):
            path += ".ttk"
        try:
            self.macro.save(path)
        except OSError as ex:
            QMessageBox.warning(self, APP_NAME, f"Não foi possível salvar:\n{ex}")

    # ----------------------------------------------------------- saída
    def _save_cfg(self):
        self.cfg.update(
            record_key=self.cmb_rec.currentText(),
            play_key=self.cmb_play.currentText(),
            loops=self.spin_loops.value(),
            delay=self.spin_delay.value(),
            speed=self.spin_speed.value(),
            anchor=self.chk_anchor.isChecked(),
        )
        save_settings(self.cfg)

    def quit_app(self):
        if self.player:
            self.player.stop()
        self._save_cfg()
        self.monitor.shutdown()
        QApplication.quit()

    def closeEvent(self, ev):
        ev.ignore()
        if self.state == "idle" and self.tray:
            self.hide()
            self.notify("Continua na bandeja. Use o ícone para sair.")
        else:
            self.quit_app()


def run_gui():
    import sys

    app = QApplication(sys.argv)
    app.setApplicationName("tinytask-linux")
    app.setDesktopFileName("tinytask-linux")
    app.setQuitOnLastWindowClosed(False)
    here = Path(__file__).resolve().parent
    icon = QIcon.fromTheme("tinytask-linux", QIcon(str(here / "tinytask-linux.svg")))
    win = MainWindow(icon)
    win.show()
    return app.exec()
