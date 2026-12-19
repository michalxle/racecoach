"""AssettoServer na komputerze centrali: instalacja i włączenie z panelu oraz sprawdzenie, czy stanowiska go dosięgają.

Serwer działa bez plików gry na centrali: kontrola sum aut jest wyłączona (przy braku plików i tak nie ma z czym porównać),
a zgodność auta i toru sprawdza centrala na podstawie katalogu treści stanowisk.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

from .db import dump
from .packages import CATALOG, NO_WINDOW, PackageError
from .server_manager import ASSETTOSERVER, check_ports, set_yaml_keys

log = logging.getLogger(__name__)
KEY = "group_server"
PORT, HTTP_PORT = 9600, 8081
SERVER_CFG = """[SERVER]
NAME=RaceCoach Training
CARS=abarth500
TRACK=magione
CONFIG_TRACK=
SUN_ANGLE=0
PASSWORD=
ADMIN_PASSWORD={password}
UDP_PORT={port}
TCP_PORT={port}
HTTP_PORT={http}
PICKUP_MODE_ENABLED=1
LOOP_MODE=1
SLEEP_TIME=1
CLIENT_SEND_INTERVAL_HZ=18
SEND_BUFFER_SIZE=0
RECV_BUFFER_SIZE=0
RACE_OVER_TIME=180
KICK_QUORUM=85
VOTING_QUORUM=80
VOTE_DURATION=20
BLACKLIST_MODE=1
FUEL_RATE=100
DAMAGE_MULTIPLIER=100
TYRE_WEAR_RATE=100
ALLOWED_TYRES_OUT=-1
ABS_ALLOWED=1
TC_ALLOWED=1
STABILITY_ALLOWED=1
AUTOCLUTCH_ALLOWED=1
TYRE_BLANKETS_ALLOWED=1
FORCE_VIRTUAL_MIRROR=0
REGISTER_TO_LOBBY=0
MAX_CLIENTS=1
UDP_PLUGIN_LOCAL_PORT=0
UDP_PLUGIN_ADDRESS=
AUTH_PLUGIN_ADDRESS=

[PRACTICE]
NAME=Szkolenie
TIME=10
IS_OPEN=1

[WEATHER_0]
GRAPHICS=3_clear
BASE_TEMPERATURE_AMBIENT=22
BASE_TEMPERATURE_ROAD=7
VARIATION_AMBIENT=0
VARIATION_ROAD=0
"""
ENTRY_LIST = "[CAR_0]\nMODEL=abarth500\nSKIN=\nSPECTATOR_MODE=0\nDRIVERNAME=\nTEAM=\nGUID=\nBALLAST=0\n"


def lan_address():
    """Adres tego komputera w sieci lokalnej (bez wysyłania czegokolwiek)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class GroupServer:
    def __init__(self, db, data_dir, manager, store):
        self.db, self.manager, self.store = db, manager, store
        self.folder = Path(data_dir) / "assettoserver"
        self.job = None            # {"state": "running"|"done"|"failed", "text", "percent", "error"}
        self.lock = threading.Lock()
        self.release = lambda: None      # zwalnia porty zajęte przez sprawdzanie połączenia (packages_api)
        self.apply()

    # ------------------------------------------------------------------ ustawienia
    @property
    def exe(self):
        return self.folder / CATALOG["assettoserver"]["version"] / "AssettoServer.exe"

    def settings(self):
        row = self.db.one("SELECT value FROM settings WHERE key=?", (KEY,))
        return json.loads(row["value"]) if row else {"enabled": False, "host": ""}

    def save(self, actor_id, **changes):
        value = {**self.settings(), **changes}
        with self.db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?,?)", (KEY, dump(value), time.time()))
            self.db.audit(actor_id, "group_server.save", KEY, value, c)
        self.apply()

    def host(self):
        return self.settings().get("host") or os.getenv("RACECOACH_SERVER_HOST") or lan_address()

    def apply(self):
        """Włączony w panelu serwer ma pierwszeństwo przed folderem z START-Admin.bat -AcServer."""
        on = self.settings()["enabled"] and self.exe.is_file()
        self.manager.options = {"RACECOACH_SERVER_DIR": str(self.exe.parent), "RACECOACH_SERVER_EXECUTABLE": str(self.exe),
                                "RACECOACH_SERVER_HOST": self.host(), "RACECOACH_SERVER_KIND": ASSETTOSERVER} if on else {}

    def status(self):
        settings = self.settings()
        return {"installed": self.exe.is_file(), "enabled": bool(settings["enabled"]), "configured": self.manager.configured,
                "kind": self.manager.kind if self.manager.configured else "", "external": self.manager.configured and not self.manager.options,
                "version": CATALOG["assettoserver"]["version"], "host": self.host(), "job": self.job,
                "ports": {"tcp": [PORT, HTTP_PORT], "udp": [PORT]}}

    # ------------------------------------------------------------------ instalacja
    def install(self, actor_id):
        with self.lock:
            if self.job and self.job["state"] == "running":
                raise PackageError("Instalacja serwera już trwa")
            if self.manager.process is not None and self.manager.process.poll() is None:
                raise PackageError("Trwa sesja grupowa – zakończ ją przed instalacją serwera")
            self.job = {"state": "running", "text": "Pobieranie AssettoServer", "percent": 0, "error": ""}

        def step(text, percent=None):
            self.job = {"state": "running", "text": text, "percent": percent, "error": ""}

        def work():
            try:
                entry = self.store.ensure(CATALOG["assettoserver"], "assettoserver", lambda p: step("Pobieranie AssettoServer", p))
                step("Instalacja AssettoServer")
                self.release()
                self.unpack(self.store.path(entry["sha256"]), step)
                self.save(actor_id, enabled=True)
                self.job = {"state": "done", "text": "AssettoServer działa i jest włączony", "percent": 100, "error": ""}
            except Exception as exc:
                log.exception("Instalacja AssettoServer nieudana")
                self.job = {"state": "failed", "text": "", "percent": None, "error": str(exc)}
        threading.Thread(target=work, daemon=True, name="assettoserver-install").start()

    def unpack(self, archive_path, step=lambda text, percent=None: None):
        """Obok działającej wersji: rozpakowanie, próbne uruchomienie i dopiero potem podmiana."""
        target, staged, old = self.exe.parent, self.folder / "nowy", self.folder / "poprzedni"
        shutil.rmtree(staged, ignore_errors=True)
        try:
            with zipfile.ZipFile(archive_path) as archive:
                for item in archive.infolist():
                    parts = PurePosixPath(item.filename).parts
                    if ".." in parts or "\\" in item.filename or ":" in item.filename or item.filename.startswith("/"):
                        raise PackageError("Paczka AssettoServer zawiera niedozwolony plik")
                archive.extractall(staged)
            step("Próbne uruchomienie AssettoServer")
            self.trial(staged)
            (staged / "cfg/server_cfg.ini").write_text(SERVER_CFG.format(password="", port=PORT, http=HTTP_PORT), encoding="utf-8")
            shutil.rmtree(old, ignore_errors=True)
            if target.exists():
                target.replace(old)
            try:
                staged.replace(target)
            except OSError:
                if old.exists():
                    old.replace(target)
                raise
            shutil.rmtree(old, ignore_errors=True)
        except (OSError, zipfile.BadZipFile) as exc:
            raise PackageError(f"Nie udało się zainstalować AssettoServer: {exc}") from exc
        finally:
            shutil.rmtree(staged, ignore_errors=True)

    @staticmethod
    def trial(folder, timeout=40):
        """Dwa krótkie uruchomienia: pierwsze tworzy extra_cfg.yml, drugie sprawdza, że serwer wstaje. Na docelowych portach, bo
        tylko te otwiera START-Admin.bat – na innych Windows pytałby o zgodę w oknie zapory."""
        try:
            check_ports((PORT, HTTP_PORT), (PORT,))
        except RuntimeError as exc:
            raise PackageError(str(exc)) from exc
        cfg = folder / "cfg"
        cfg.mkdir(exist_ok=True)
        (cfg / "entry_list.ini").write_text(ENTRY_LIST, encoding="utf-8")
        (cfg / "server_cfg.ini").write_text(SERVER_CFG.format(password="proba-racecoach", port=PORT, http=HTTP_PORT), encoding="utf-8")
        output = ""
        for attempt in (1, 2):
            extra = cfg / "extra_cfg.yml"
            if extra.exists():
                text = re.sub(r"^(\s+Missing(?:CarChecksums|TrackParams)):\s*\w+", r"\1: true", extra.read_text(encoding="utf-8-sig"), flags=re.M)
                extra.write_text(set_yaml_keys(text, {"EnableWeatherFx": "true"}), encoding="utf-8")
            with (folder / "proba.log").open("wb") as stream:
                process = subprocess.Popen([str(folder / "AssettoServer.exe")], cwd=folder, stdout=stream, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
                deadline = time.monotonic() + timeout
                try:
                    while time.monotonic() < deadline:
                        output = (folder / "proba.log").read_text(encoding="utf-8", errors="replace")
                        # Lista torów (strefy czasowe, położenie) pobiera się przy pierwszym starcie; bez internetu serwer działa bez niej.
                        if "Starting update loop" in output:
                            end = time.monotonic() + 8
                            while time.monotonic() < end and not (cfg / "data_track_params.ini").exists():
                                time.sleep(.2)
                            return
                        if process.poll() is not None:
                            break
                        time.sleep(.2)
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=10)
        reason = next((line.split("] ", 1)[-1] for line in output.splitlines() if "Exception" in line or "FTL" in line), "nie odpowiedział na czas")
        raise PackageError("AssettoServer nie uruchamia się na komputerze centrali: " + reason[:250])


class ReachTest:
    """Krótko nasłuchuje na portach serwera gry, żeby stanowisko mogło sprawdzić zaporę i sieć przed sesją."""

    def __init__(self, tcp, udp):
        self.sockets, self.stop = [], threading.Event()
        try:
            for port in tcp:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.sockets.append(s)
                s.bind(("", port))
                s.listen(8)
            for port in udp:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sockets.append(s)
                s.bind(("", port))
        except OSError as exc:
            self.close()
            raise PackageError(f"Port serwera gry na centrali jest zajęty przez inny program ({exc.strerror})") from exc
        for s in self.sockets:
            s.settimeout(.3)
            threading.Thread(target=self.serve, args=(s,), daemon=True, name="reach-test").start()

    def serve(self, s):
        while not self.stop.is_set():
            try:
                if s.type == socket.SOCK_STREAM:
                    s.accept()[0].close()
                else:
                    data, address = s.recvfrom(64)
                    if data.startswith(b"racecoach?"):
                        s.sendto(b"racecoach!", address)
            except TimeoutError:
                continue
            except OSError:
                if self.stop.is_set():
                    return

    def close(self):
        self.stop.set()
        for s in self.sockets:
            s.close()
