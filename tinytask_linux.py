#!/usr/bin/env python3
"""TinyTask Linux - gravador/repetidor de macros de teclado e mouse.

Sem argumentos abre a interface gráfica. Modo terminal:
  tinytask-linux --play macro.ttk [--loops N] [--speed X] [--delay S]
  tinytask-linux --record macro.ttk [--anchor]
"""
import argparse
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ttcore as core  # noqa: E402


def cli_play(a):
    macro = core.Macro.load(a.play)
    done = threading.Event()
    result = {}

    def fin(err):
        result["err"] = err
        done.set()

    player = core.Player(macro, a.loops, a.delay, a.speed, a.start_delay, fin)
    mon = core.InputMonitor(lambda n: player.stop() if n == "play" else None)
    mon.set_hotkeys(a.record_key, a.play_key)
    mon.start()
    print(f"Reproduzindo (Ctrl+C ou {a.play_key} para parar)…")
    player.start()
    try:
        while not done.wait(0.2):
            pass
    except KeyboardInterrupt:
        player.stop()
        done.wait(3)
    mon.shutdown()
    if result.get("err"):
        print("Erro:", result["err"], file=sys.stderr)
        return 1
    return 0


def cli_record(a):
    stop = threading.Event()
    mon = core.InputMonitor(lambda n: stop.set() if n == "record" else None)
    mon.set_hotkeys(a.record_key, a.play_key)
    mon.start()
    for _ in range(25):
        if mon.status() != "starting":
            break
        stop.wait(0.1)
    if mon.status() != "ok":
        print("Erro: sem acesso aos dispositivos de entrada (rode o install.sh).", file=sys.stderr)
        mon.shutdown()
        return 1
    mon.start_recording(a.anchor)
    print(f"Gravando… ({a.record_key} ou Ctrl+C para parar)")
    try:
        while not stop.wait(0.2):
            pass
    except KeyboardInterrupt:
        pass
    macro = mon.stop_recording()
    mon.shutdown()
    macro.save(a.record)
    print(f"{len(macro.events)} eventos, {macro.duration:.1f}s -> {a.record}")
    return 0


def main():
    p = argparse.ArgumentParser(description="TinyTask Linux")
    p.add_argument("--play", metavar="ARQUIVO")
    p.add_argument("--record", metavar="ARQUIVO")
    p.add_argument("--loops", type=int, default=1, help="0 = infinito")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--delay", type=float, default=0.0, help="pausa entre repetições (s)")
    p.add_argument("--start-delay", type=float, default=1.0)
    p.add_argument("--anchor", action="store_true", help="grava com ponteiro ancorado no canto")
    p.add_argument("--record-key", default="F8", choices=list(core.HOTKEY_CODES))
    p.add_argument("--play-key", default="F9", choices=list(core.HOTKEY_CODES))
    a = p.parse_args()
    if a.play:
        return cli_play(a)
    if a.record:
        return cli_record(a)
    from ttgui import run_gui

    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
