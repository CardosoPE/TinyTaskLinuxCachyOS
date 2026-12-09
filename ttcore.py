"""Núcleo do TinyTask Linux: captura (evdev) e reprodução (uinput).

Funciona em Wayland e X11, pois lê /dev/input/event* e injeta eventos
por um dispositivo virtual em /dev/uinput.
"""
import json
import os
import select
import threading
import time

import evdev
from evdev import InputDevice, UInput
from evdev import ecodes as e

VIRTUAL_NAME = "TinyTask-Linux virtual input"
FORMAT = "tinytask-linux"
VERSION = 1

HOTKEY_CODES = {f"F{n}": getattr(e, f"KEY_F{n}") for n in range(1, 13)}
HOTKEY_CODES["Pause"] = e.KEY_PAUSE
HOTKEY_CODES["ScrollLock"] = e.KEY_SCROLLLOCK

_REL_EXTRA = [
    getattr(e, n)
    for n in ("REL_WHEEL", "REL_HWHEEL", "REL_WHEEL_HI_RES", "REL_HWHEEL_HI_RES")
    if hasattr(e, n)
]
_ALLOWED_TYPES = (e.EV_KEY, e.EV_REL, e.EV_SYN)


def uinput_ok():
    return os.access("/dev/uinput", os.W_OK)


# --------------------------------------------------------------------------
# Macro (dados + arquivo)
# --------------------------------------------------------------------------
class Macro:
    """events: lista de [tempo_s, tipo, codigo, valor]."""

    def __init__(self, events=None, anchor=False):
        self.events = events or []
        self.anchor = bool(anchor)

    @property
    def duration(self):
        return self.events[-1][0] if self.events else 0.0

    def save(self, path):
        data = {
            "format": FORMAT,
            "version": VERSION,
            "anchor": self.anchor,
            "duration": round(self.duration, 3),
            "events": self.events,
        }
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, path)

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise ValueError("Arquivo não é uma gravação do TinyTask Linux.")
        events = []
        last = 0.0
        for ev in data.get("events", []):
            if not (isinstance(ev, list) and len(ev) == 4):
                raise ValueError("Evento inválido no arquivo.")
            t, typ, code, val = ev
            if typ not in _ALLOWED_TYPES:
                raise ValueError(f"Tipo de evento não permitido: {typ}")
            t = max(float(t), last)
            last = t
            events.append([t, int(typ), int(code), int(val)])
        return cls(events, data.get("anchor", False))


# --------------------------------------------------------------------------
# Ponteiro no canto (calibração)
# --------------------------------------------------------------------------
def move_to_corner(ui):
    """Empurra o ponteiro para o canto superior esquerdo (0,0)."""
    for _ in range(40):
        ui.write(e.EV_REL, e.REL_X, -400)
        ui.write(e.EV_REL, e.REL_Y, -400)
        ui.syn()
        time.sleep(0.003)


def anchor_pointer():
    """Cria um dispositivo temporário e leva o ponteiro ao canto."""
    ui = UInput(
        {e.EV_KEY: [e.BTN_LEFT], e.EV_REL: [e.REL_X, e.REL_Y]},
        name=VIRTUAL_NAME,
    )
    try:
        time.sleep(0.5)
        move_to_corner(ui)
        time.sleep(0.1)
    finally:
        ui.close()


# --------------------------------------------------------------------------
# Monitor: hotkeys globais + gravação
# --------------------------------------------------------------------------
class InputMonitor(threading.Thread):
    def __init__(self, on_hotkey=None):
        super().__init__(daemon=True)
        self.on_hotkey = on_hotkey
        self._halt = threading.Event()
        self._lock = threading.RLock()
        self._devs = {}
        self._rejected = set()
        self._status = "starting"
        self._hot = {}
        self.recording = False
        self._events = []
        self._pressed = set()
        self._t0 = None
        self._last = 0.0
        self._anchor = False
        self._rescan = True

    # ---- API pública
    def set_hotkeys(self, record_name, play_name):
        self._hot = {
            HOTKEY_CODES[record_name]: "record",
            HOTKEY_CODES[play_name]: "play",
        }

    def status(self):
        """'starting' | 'ok' | 'noperm' | 'nodev'"""
        return self._status

    def event_count(self):
        return len(self._events)

    def start_recording(self, anchor=False):
        self._anchor = anchor

        def go():
            if anchor:
                try:
                    anchor_pointer()
                except OSError:
                    self._anchor = False
            with self._lock:
                self._events = []
                self._pressed = set()
                self._t0 = None
                self._last = 0.0
                self.recording = True

        if anchor:
            threading.Thread(target=go, daemon=True).start()
        else:
            go()

    def stop_recording(self):
        with self._lock:
            self.recording = False
            events = list(self._events)
            end = self._last + 0.01
            for code in sorted(self._pressed):
                events.append([round(end, 6), e.EV_KEY, code, 0])
            if self._pressed:
                events.append([round(end, 6), e.EV_SYN, e.SYN_REPORT, 0])
            self._pressed = set()
            return Macro(events, self._anchor)

    def shutdown(self):
        self._halt.set()

    # ---- interno
    def _wanted(self, d):
        if d.name == VIRTUAL_NAME:
            return False
        caps = d.capabilities()
        keys = caps.get(e.EV_KEY, [])
        rel = caps.get(e.EV_REL, [])
        is_kbd = e.KEY_A in keys and e.KEY_ENTER in keys
        is_mouse = e.BTN_LEFT in keys and e.REL_X in rel
        return is_kbd or is_mouse

    def _scan(self):
        try:
            paths = set(evdev.list_devices())
        except OSError:
            paths = set()
        for p in list(self._devs):
            if p not in paths:
                try:
                    self._devs[p].close()
                except OSError:
                    pass
                del self._devs[p]
        self._rejected &= paths
        denied = 0
        for p in paths - set(self._devs) - self._rejected:
            try:
                d = InputDevice(p)
            except PermissionError:
                denied += 1
                continue
            except OSError:
                continue
            try:
                ok = self._wanted(d)
            except OSError:
                ok = False
            if ok:
                self._devs[p] = d
            else:
                d.close()
                self._rejected.add(p)
        if self._devs:
            self._status = "ok"
        elif denied:
            self._status = "noperm"
        else:
            self._status = "nodev"

    def _drop(self, p):
        d = self._devs.pop(p, None)
        if d:
            try:
                d.close()
            except OSError:
                pass

    def run(self):
        last_scan = float("-inf")
        while not self._halt.is_set():
            now = time.monotonic()
            if not self.recording and now - last_scan > 3:
                self._scan()
                last_scan = now
            fds = {d.fd: p for p, d in self._devs.items()}
            if not fds:
                self._halt.wait(0.5)
                continue
            try:
                ready, _, _ = select.select(list(fds), [], [], 0.2)
            except (OSError, ValueError):
                for p in list(self._devs):
                    self._drop(p)
                last_scan = float("-inf")
                continue
            for fd in ready:
                p = fds[fd]
                d = self._devs.get(p)
                if d is None:
                    continue
                try:
                    for ev in d.read():
                        self._on_event(ev)
                except BlockingIOError:
                    pass
                except OSError:
                    self._drop(p)

    def _on_event(self, ev):
        t = ev.type
        if t == e.EV_KEY:
            if ev.code in self._hot:
                if ev.value == 1 and self.on_hotkey:
                    self.on_hotkey(self._hot[ev.code])
                return
            if ev.value == 2:  # autorepeat: o compositor gera de novo
                return
        elif t == e.EV_SYN:
            if ev.code != e.SYN_REPORT:
                return
        elif t != e.EV_REL:
            return
        if not self.recording:
            return
        with self._lock:
            if not self.recording:
                return
            if self._t0 is None and t == e.EV_SYN:
                return
            if t == e.EV_KEY and ev.value == 0 and ev.code not in self._pressed:
                return  # soltar tecla que foi pressionada antes da gravação
            ts = ev.timestamp()
            if self._t0 is None:
                self._t0 = ts
            rel = max(ts - self._t0, self._last)
            if t == e.EV_KEY:
                if ev.value == 1:
                    self._pressed.add(ev.code)
                else:
                    self._pressed.discard(ev.code)
            self._last = rel
            self._events.append([round(rel, 6), t, ev.code, ev.value])


# --------------------------------------------------------------------------
# Reprodução
# --------------------------------------------------------------------------
def make_uinput(macro):
    keys = {c for _, t, c, _ in macro.events if t == e.EV_KEY}
    keys |= {e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE}
    rel = {c for _, t, c, _ in macro.events if t == e.EV_REL}
    rel |= {e.REL_X, e.REL_Y, *_REL_EXTRA}
    return UInput({e.EV_KEY: sorted(keys), e.EV_REL: sorted(rel)}, name=VIRTUAL_NAME)


class Player(threading.Thread):
    def __init__(self, macro, loops=1, delay=0.0, speed=1.0, start_delay=0.0, on_done=None):
        super().__init__(daemon=True)
        self.macro = macro
        self.loops = int(loops)  # 0 = infinito
        self.delay = float(delay)
        self.speed = max(float(speed), 0.01)
        self.start_delay = float(start_delay)
        self.on_done = on_done
        self._halt = threading.Event()
        self.loop_index = 0
        self.elapsed = 0.0

    def stop(self):
        self._halt.set()

    def _sleep(self, secs):
        return self._halt.wait(max(secs, 0)) if secs > 0 else self._halt.is_set()

    def _wait_until(self, target):
        while True:
            rem = target - time.perf_counter()
            if rem <= 0:
                return not self._halt.is_set()
            if rem > 0.004:
                if self._halt.wait(rem - 0.003):
                    return False

    def run(self):
        err = None
        ui = None
        pressed = set()
        try:
            if not self.macro.events:
                raise ValueError("Não há gravação para reproduzir.")
            try:
                ui = make_uinput(self.macro)
            except PermissionError:
                raise RuntimeError(
                    "Sem permissão para /dev/uinput. Rode o install.sh e reinicie a sessão."
                )
            except (FileNotFoundError, evdev.UInputError):
                if not os.path.exists("/dev/uinput"):
                    raise RuntimeError(
                        "/dev/uinput não existe. Rode: sudo modprobe uinput "
                        "(o install.sh configura isso)."
                    )
                raise RuntimeError(
                    "Sem permissão para /dev/uinput. Rode o install.sh e reinicie a sessão."
                )
            time.sleep(0.5)  # deixa o compositor reconhecer o dispositivo
            if self._sleep(self.start_delay):
                return
            n = 0
            while not self._halt.is_set():
                n += 1
                self.loop_index = n
                if self.macro.anchor:
                    move_to_corner(ui)
                self._play_once(ui, pressed)
                if self.loops and n >= self.loops:
                    break
                if self._sleep(self.delay if self.delay > 0 else 0.005):
                    break
        except Exception as ex:  # noqa: BLE001
            err = str(ex)
        finally:
            if ui is not None:
                try:
                    for code in pressed:
                        ui.write(e.EV_KEY, code, 0)
                    if pressed:
                        ui.syn()
                except OSError:
                    pass
                ui.close()
            if self.on_done:
                self.on_done(err)

    def _play_once(self, ui, pressed):
        base = time.perf_counter()
        for t, typ, code, val in self.macro.events:
            if not self._wait_until(base + t / self.speed):
                return
            if typ == e.EV_KEY:
                if val:
                    pressed.add(code)
                else:
                    pressed.discard(code)
            ui.write(typ, code, val)
            self.elapsed = t
