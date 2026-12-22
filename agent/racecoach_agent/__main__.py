import argparse
import logging
import os
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .connection import ConnectionStore
from . import packages
from .hardware import Hardware
from .launcher import Launcher
from .runtime import Agent
from .storage import AgentStore
from .updater import RESTART
from .voice import DEFAULT_VOICE, VOICES


def main():
    parser = argparse.ArgumentParser(description="Agent stanowiska RaceCoach — oryginalne Assetto Corsa")
    parser.add_argument("--server", help="adres centrali; bez niego agent bierze zapisany albo pyta na /stanowisko")
    parser.add_argument("--game-dir", required=True)
    parser.add_argument("--documents", default=str(Path.home() / "Documents/Assetto Corsa"))
    parser.add_argument("--data", default=str(Path(os.getenv("LOCALAPPDATA", Path.home())) / "RaceCoachAgent"))
    parser.add_argument("--hardware", choices=["off", "auto", "openffboard", "ffbeast"],
                        help="baza DD; bez tej opcji działa sterownik zainstalowany z panelu")
    parser.add_argument("--ddcontrol")
    parser.add_argument("--max-strength", type=int, default=25)
    parser.add_argument("--restore-config", action="store_true")
    parser.add_argument("--overlay-port", type=int, default=31399, help="port lokalnej strony nakładek (127.0.0.1)")
    parser.add_argument("--no-overlay-window", action="store_true", help="bez okna nakładek nad grą (zostają aplikacje w AC)")
    parser.add_argument("--kiosk", action="store_true", help="przy starcie sesji otwórz ekran kierowcy w Edge (tryb kiosk)")
    parser.add_argument("--voice", choices=[*VOICES, "system"], default=DEFAULT_VOICE,
                        help="głos komunikatów: neuronowy Zofia/Marek (internet, pakiet edge-tts) albo syntezator Windows")
    parser.add_argument("--screen", action="store_true", help="po starcie otwórz ekran stanowiska w przeglądarce")
    parser.add_argument("--duck", type=int, default=25,
                        help="głośność gry w %% na czas komunikatu głosowego (100 = bez ściszania)")
    parser.add_argument("--overlay-safe", action="store_true",
                        help="okno nakładek rysowane bez GPU (gdy nakładki migają na danej karcie graficznej)")
    parser.add_argument("--overlay-window", action="store_true",
                        help="nakładki zawsze w oknie nad grą (domyślnie rysuje je gra, a okno jest zapasem bez Custom Shaders Patch)")
    parser.add_argument("--overlay-in-game", action="store_true", help=argparse.SUPPRESS)     # z okresu prób; teraz domyślne
    parser.add_argument("--keep-video", action="store_true",
                        help="nie zmieniaj trybu wyświetlania gry (domyślnie: okno bez ramki na cały ekran)")
    args = parser.parse_args()
    if not 0 <= args.max_strength <= 100:
        parser.error("--max-strength musi należeć do zakresu 0–100")
    if args.server:
        parsed = urlsplit(args.server)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            parser.error("Podaj adres http(s) centrali bez danych logowania")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Każde zapytanie do centrali (kilka na sekundę) zasłaniałoby ważne komunikaty agenta.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # Domyślne 5 ms na wątek to pół okresu próbkowania: zajęty wątek sterownika bazy albo sieci spowalniał
    # odczyt telemetrii (100 Hz) do kilkudziesięciu Hz.
    sys.setswitchinterval(.0005)
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 31398))
    except OSError:
        parser.error("Inny agent RaceCoach już działa na tym komputerze")
    launcher = Launcher(args.game_dir, args.documents, args.data)
    launcher.borderless = not args.keep_video
    if args.restore_config:
        launcher.restore()
        return
    connection = ConnectionStore(args.data)
    server, token = args.server, os.getenv("RACECOACH_AGENT_TOKEN")
    if bool(server) != bool(token):
        parser.error("Podaj razem --server i RACECOACH_AGENT_TOKEN albo żadne z nich (wtedy dane z /stanowisko)")
    if not server:
        saved = connection.load()
        if saved:
            server, token = saved
        else:
            logging.info("Stanowisko nie jest połączone – wpisz adres centrali i token na http://127.0.0.1:%s/stanowisko",
                         args.overlay_port)
    installed, _ = packages.ddcontrol_path()
    if installed and args.hardware != "off":
        # Wersję sterownika wybraną przez instruktora w panelu stawiamy przed folderem z START-Stanowisko.bat.
        args.hardware, args.ddcontrol = args.hardware or "auto", str(installed)
    try:
        hardware = Hardware(args.hardware or "off", args.ddcontrol, args.max_strength)
    except Exception as exc:
        # Błąd sterownika bazy nie może wyłączyć stanowiska – instruktor musi mieć jak go naprawić z panelu.
        logging.exception("Sterownik bazy DD nie wystartował; stanowisko działa bez niego")
        hardware = Hardware("off", None, args.max_strength)
        hardware.error = f"Sterownik bazy DD nie wystartował: {exc}"
    store = AgentStore(Path(args.data) / "agent.sqlite3")
    agent = Agent(server, token, store, launcher, hardware, overlay_port=args.overlay_port,
                  overlay_window=not args.no_overlay_window, kiosk=args.kiosk, voice=args.voice, data_dir=args.data,
                  open_screen=args.screen, connection_store=None if args.server else connection,
                  duck=max(0, min(100, args.duck)) / 100)
    agent.overlay_safe = args.overlay_safe
    agent.overlay_in_game = not args.overlay_window
    try:
        agent.run()
    except KeyboardInterrupt:
        pass
    finally:
        agent.close()
        store.close()
        lock.close()
    if agent.restart:
        if os.getenv("RACECOACH_SUPERVISED") == "1":
            sys.exit(RESTART)       # START-Stanowisko.bat uruchomi nową wersję (i doinstaluje nowe biblioteki)
        # Nie os.execv: na Windows gubi cudzysłowy w ścieżkach ze spacjami („Assetto Corsa”).
        subprocess.Popen([sys.executable, "-m", "racecoach_agent", *sys.argv[1:]])


if __name__ == "__main__":
    main()
