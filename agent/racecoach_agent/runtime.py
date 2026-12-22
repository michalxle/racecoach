from __future__ import annotations

import json
import logging
import math
import struct
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

from . import content as game_content
from .connection import check_connection, normalize_server
from .coach.race import RaceFeed
from .coach.session import LiveSession
from .coach.snapshot import from_memory
from .borderless import bring_to_front
from .contacts import ContactFilter
from .launcher import conditions_check, game_running
from .live_car import (AssistController, CompoundCache, GameCompounds, KeySender, LiveCar, PedalWatch, compounds_for,
                       locked_assists, match_compound, pit_message)
from .pitlane import entry_distance, pit_guide
from .overlay import files as overlay_files
from .overlay import window as overlay_window
from .overlay.ingame import InGameHud
from .overlay.server import OverlayServer
from .shared_memory import ACReader
from .shared_memory import text as memory_text
from . import intercom, packages, updater, voice
from .ride_clock import RideClock
from .voice import Speaker, lap_phrase

log = logging.getLogger("racecoach.agent")
# Odpowiedzi, po których ponowienie tej samej wiadomości nic nie zmieni (401 to zły token stanowiska –
# wtedy nic nie przejdzie, więc wiadomości czekają na poprawny token). 409 = konflikt z zapisanym stanem
# (np. porcja telemetrii z cofniętym okrążeniem); ponawianie dałoby ten sam wynik i zablokowało kolejkę.
try:
    from importlib.metadata import version as _version
    AGENT_VERSION = _version("racecoach-agent")
except Exception:   # uruchomienie z kodu źródłowego bez instalacji pakietu
    AGENT_VERSION = "0.1.0"
SAMPLE_HZ = 100   # docelowa częstotliwość odczytu telemetrii (WN-R1)
CURTAIN_LEAD_S = .4   # tyle zasłona potrzebuje, żeby pojawić się przed zamknięciem gry w boksie
RACE_MESSAGE = "START wyścigu – kliknij ikonę kierownicy w menu gry, żeby stanąć na polu startowym"
PERMANENT = {400, 403, 404, 409, 410, 413, 422}


def monotonic_samples(samples):
    """Usuwa próbki z cofniętym czasem lub numerem (np. zapisane przez starszą wersję na linii mety)."""
    result = []
    for sample in samples:
        if not isinstance(sample, dict) or "t" not in sample or "seq" not in sample:
            return samples
        if result and (sample["seq"] <= result[-1]["seq"] or sample["t"] < result[-1]["t"]):
            log.warning("Pomijam próbkę %s z cofniętym czasem %.3f s", sample["seq"], sample["t"])
            continue
        result.append(sample)
    return result


class InstallFailed(RuntimeError):
    """Część pakietów się nie zainstalowała; ``result`` mówi które i dlaczego."""

    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


class Agent:
    def __init__(self, server, token, store, launcher, hardware, overlay_port=31399, overlay_window=True, kiosk=False,
                 voice=voice.DEFAULT_VOICE, data_dir=None, open_screen=False, connection_store=None, duck=0.25):
        # Bez adresu i tokenu agent czeka na dane z formularza http://127.0.0.1:31399/stanowisko.
        self.connection_store = connection_store
        self.client = self.screen_client = None
        self.intercom_on = False      # rozmowa rusza razem z pętlą agenta (run)
        self.server_url = None
        self.online = False
        self.connection_error = ""
        self.store, self.launcher, self.hardware = store, launcher, hardware
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.future = None
        self.recorder = None
        self.record_stop = threading.Event()
        self.lock = threading.RLock()
        self.active = None
        self.latest = None
        self.game = "idle"
        self.error = None
        self.shutdown = threading.Event()
        self.build = updater.build_id()
        self.restart = False      # po aktualizacji agent kończy pracę i uruchamia się w nowej wersji
        self.data_dir = data_dir
        self.pedals = PedalWatch()
        self.inputs = self.inputs_for = None      # otwarte urządzenia do mapowania i podglądu (controls_command)
        self.inputs_used, self.inputs_lock = 0.0, threading.Lock()
        self.controllers = None   # kierownice i pedały, które widzi gra (watch_controllers)
        self.packages = None      # stan pakietów (check_packages) do sygnału życia
        self.install = None       # trwająca instalacja: {"name", "step", "percent"}
        self.live_since = None    # od kiedy gra jedzie – do sprawdzenia, czy wczytała Custom Shaders Patch
        self.launcher.cancel = self.shutdown
        # Trener i nakładki
        self.coach = None
        self.replay = None     # odtwarzany w grze przejazd (polecenie replay_start)
        self.live_car = None   # ABS/TC i wezwanie do boksu z panelu instruktora (tylko w trakcie próby)
        self.drove = False        # czy w tej próbie gra podała choć jedną próbkę jazdy
        self.time_up = False      # czas sesji minął, kursant tylko dokańcza okrążenie albo próbę
        self.curtain = None       # zasłona na czas przeładowania gry: {"started", "eta_s", "work"}
        self.replay_view = None  # kamera powtórki wybrana w panelu {"view", "id"}
        self.clear_penalty = None  # znacznik dla aplikacji w grze: zdejmij karę nałożoną przez grę
        self.leaving = None      # rozłączanie z centralą: "queue" (po dosłaniu danych) albo "now"
        self.enter_car = None     # znacznik dla aplikacji w grze: po przeładowaniu kursant od razu siada do auta
        self.focus_lost = False   # gra nie jest na wierzchu – kursant musi ją kliknąć
        self.restarting = False   # przeładowanie gry w boksie (zmiana opon) – koniec procesu to nie koniec próby
        self.driver_name = "Kursant RaceCoach"
        self.idle_message = None
        self.overlay_layout = {}
        self.rivals = []
        self.feed = RaceFeed()      # miejsce w wyścigu i kary z centrali
        self.probe = None
        self.track_map = None
        self.backdrop = None     # zdjęcie toru z gry – tło zasłony przy przeładowaniu
        self.content = None
        self.catalog = []
        self.overlay_port, self.overlay_window, self.kiosk = overlay_port, overlay_window, kiosk
        self.overlay_safe = False   # okno nakładek bez GPU (--overlay-safe)
        self.overlay_in_game = False   # próba: Delta, Czasy i Minimapę rysuje gra (--overlay-in-game)
        self.hud = InGameHud(self.hud_state)
        self.overlay_proc = None
        self.clock_offset = 0.0  # czas centrali − czas stanowiska (z sygnału życia)
        self.speaker = Speaker(data_dir, voice, duck=duck)
        self.intercom = intercom.Intercom(self.speaker, lambda: self.active is not None,
                                          lambda: self.app_files.folder / "talk.json" if self.app_files else None)
        self.open_screen = open_screen
        self.spoken_lap = None
        self.targets_spoken = None
        if server and token:
            self.use_connection(server.rstrip("/"), token)
        self.overlay = OverlayServer(self.overlay_state, self.reference, lambda: (self.track_map or {}).get("png"), overlay_port, backdrop=lambda: self.backdrop,
                                     proxy=self.screen_request, connection=(self.connection_state, self.connect, self.disconnect))
        self.app_files = overlay_files.AppFiles(launcher.game_dir, launcher.documents) if hasattr(launcher, "game_dir") else None

    # ------------------------------------------------------------------ połączenie z centralą
    def use_connection(self, server, token):
        old = (self.client, self.screen_client)
        self.client = httpx.Client(base_url=server, headers={"Authorization": "Bearer " + token}, timeout=4)
        # Ekran stanowiska: osobny klient (wątki serwera lokalnego nie dzielą połączeń z pętlą agenta).
        self.screen_client = httpx.Client(base_url=server, headers={"Authorization": "Bearer " + token}, timeout=8)
        self.server_url, self.token, self.online, self.connection_error = server, token, False, ""
        self.leaving = None
        if self.intercom_on:
            self.intercom.connect(server, token)
        for client in old:
            if client is not None:
                client.close()

    def connect(self, server_text, token):
        """Formularz stanowiska: sprawdza adres i token w centrali, zapisuje je lokalnie i łączy agenta."""
        token = (token or "").strip()
        if not token:
            raise ValueError("Wklej token stanowiska z panelu instruktora")
        server = normalize_server(server_text)
        check_connection(server, token)
        if self.active:
            raise ValueError("Trwa jazda – zmień połączenie po jej zakończeniu")
        with self.lock:
            self.use_connection(server, token)
        if self.connection_store is not None:
            self.connection_store.save(server, token)
        log.info("Stanowisko połączone z centralą %s", server)
        return self.connection_state()

    def disconnect(self):
        """Przycisk „Odłącz” na stanowisku: działa także wtedy, gdy centrala nie odpowiada."""
        if self.client is None:
            return self.connection_state()
        if self.active or self.replay or self.game == "starting":
            raise ValueError("Trwa jazda albo odtwarzanie. Odłącz stanowisko po zamknięciu gry")
        # Klienta zamyka pętla agenta, bo tylko ona wie, że nikt go właśnie nie używa.
        self.leaving = "now"
        deadline = time.monotonic() + 12
        while self.client is not None and time.monotonic() < deadline and not self.shutdown.is_set():
            time.sleep(.05)
        if self.client is not None:
            raise ValueError("Stanowisko kończy wysyłanie danych. Spróbuj ponownie za chwilę")
        return self.connection_state()

    def drop_connection(self):
        """Zapomina adres i token. Niedosłane dane zostają w kolejce na wypadek powrotu do tej samej centrali."""
        old, server = (self.client, self.screen_client), self.server_url
        self.client = self.screen_client = None
        self.server_url, self.token, self.online, self.connection_error, self.leaving = None, None, False, "", None
        self.rivals, self.overlay_layout = [], {}
        self.intercom.disconnect()
        if self.connection_store is not None:
            self.connection_store.clear()
        for client in old:
            client.close()
        log.info("Stanowisko odłączone od centrali %s", server)

    def connection_state(self):
        return {"configured": self.client is not None, "server": self.server_url or "", "online": self.online,
                "error": self.connection_error}

    # ------------------------------------------------------------------ nakładki
    def overlay_state(self):
        coach = self.coach
        if coach:
            state = coach.overlay_state()
            if state.get("message") is None:
                state["message"] = self.idle_message
        else:
            state = {"active": False, "state": self.game, "session": {}, "live": {}, "message": self.idle_message}
        state["layout"] = self.overlay_layout
        state["in_game"] = list(self.hud.widgets)
        state["curtain"] = {**self.curtain, "elapsed_s": round(time.monotonic() - self.curtain["started"], 1)} if self.curtain else None
        state["enter_car"] = self.enter_car
        state["replay"], state["clear_penalty"] = self.replay_view if self.replay else None, self.clear_penalty
        state["focus_lost"] = self.focus_lost
        state["pit"] = self.live_car.pit_overlay() if self.live_car and self.active else None
        scenario = (self.active or {}).get("scenario") or {}
        race = state.get("race") or {}
        if race:
            # Miejsce i różnice; None po kilku sekundach bez połączenia z centralą.
            race["table"] = self.feed.state()
        state["ride"] = {"group": scenario.get("mode") == "multiplayer", "race": bool(scenario.get("race_laps")),
                         "waiting": bool(race.get("waiting")) and race.get("stage") != "qualify"} if coach and scenario else None
        state["drill"] = self.drill_order(scenario) if coach else None
        # Inni kierowcy na minimapie rysowanej przez grę (pozycje zna sama gra).
        state["show_rivals"] = bool(coach) and scenario.get("mode") == "multiplayer" and scenario.get("show_rivals", True) is not False
        state["ghost"] = bool(coach) and scenario.get("ghost", True) is not False
        # Pozostali kierowcy sesji (z centrali, ok. 1 raz/s) - kropki na minimapie.
        state["rivals"] = self.rivals if coach else []
        state["map"] = {"url": "/map.png", "ini": self.track_map["ini"]} if coach and self.track_map else None
        return state

    def hud_state(self):
        coach = self.coach
        return coach.overlay_state() if coach else {}

    def drill_order(self, scenario):
        """Ćwiczony odcinek dla gry: auto wraca ok. 250 m przed jego początek, żeby kursant zdążył się przygotować."""
        drill = scenario.get("drill")
        if not drill:
            return None
        length = float((scenario.get("track") or {}).get("length") or 0)
        lead = min(.2, 250 / length) if length > 0 else .05
        return {"id": self.active["attempt_id"], "name": drill["name"], "from": round((drill["start"] - lead) % 1, 5), "start": drill["start"], "to": drill["end"]}

    def weather_report(self):
        """Stan pogody odczytany z gry dla aktywnej próby (sygnał życia, ok. 1 raz/s)."""
        if not self.active:
            return None
        try:
            if getattr(self.launcher, "weather_active", False):
                report = self.launcher.weather.progress()
                return {**report, "source": "controller"} if report else None
            scenario = self.active.get("scenario") or {}
            if scenario.get("mode") == "multiplayer" and (scenario.get("connection") or {}).get("csp_weather"):
                if self.probe is None:
                    from .csp_weather import ProbeChannel
                    self.probe = ProbeChannel()
                reading = self.probe.read()
                return {"source": "probe", **reading} if reading else {"source": "probe", "missing": True}
        except (OSError, RuntimeError, ValueError) as exc:
            log.debug("Brak odczytu pogody: %s", exc)
        return None

    def reference(self):
        return self.coach.reference() if self.coach else None

    def screen_request(self, method, path, query="", body=None):
        """Zapytanie ekranu stanowiska do centrali (z tokenem stanowiska): (status, treść, typ)."""
        url = path + ("?" + query if query else "")
        if self.screen_client is None:
            detail = json.dumps({"detail": "Stanowisko nie jest połączone z centralą"}, ensure_ascii=False)
            return 503, detail.encode(), "application/json"
        try:
            if method != "GET":
                response = self.screen_client.request(method, url, content=body, headers={"Content-Type": "application/json"})
            else:
                response = self.screen_client.get(url)
        except httpx.HTTPError as exc:
            log.warning("Ekran stanowiska: centrala niedostępna (%s)", exc)
            detail = json.dumps({"detail": "Centrala niedostępna – sprawdź połączenie stanowiska"}, ensure_ascii=False)
            return 502, detail.encode(), "application/json"
        if method == "POST" and path == "/api/agent/station/overlay" and response.status_code == 200:
            self.overlay_layout = response.json()  # nakładki w grze od razu, bez czekania na sygnał życia
            self.sync_app_files()
        return response.status_code, response.content, response.headers.get("content-type", "application/octet-stream")

    def install_apps(self):
        """Aplikacje RaceCoach w grze podmieniamy tylko, gdy gra nie działa: podmiana w trakcie jazdy potrafi ją zamknąć."""
        if not hasattr(self.launcher, "game_dir"):
            return
        if game_running():
            log.info("Gra działa – aplikacje RaceCoach w grze zaktualizują się przed następną jazdą")
            return
        overlay_files.install_apps(self.launcher.game_dir)

    def start_overlay(self, scenario):
        game_dir = self.launcher.game_dir
        self.track_map = overlay_files.track_map(game_dir, scenario["track_id"], scenario.get("layout", ""))
        self.backdrop = overlay_files.track_preview(game_dir, scenario["track_id"], scenario.get("layout", ""))
        if self.overlay_in_game and os.name == "nt":
            self.hud.start()
        if self.kiosk and os.name == "nt":
            try:
                subprocess.Popen(["cmd", "/c", "start", "msedge", "--kiosk", f"http://127.0.0.1:{self.overlay_port}/kiosk",
                                  "--edge-kiosk-type=fullscreen"], creationflags=0x08000000)
            except OSError:
                log.warning("Nie udało się otworzyć ekranu stanowiska w Edge")
        if not self.overlay_window or os.name != "nt" or self.overlay.httpd is None:
            return
        if overlay_files.exclusive_fullscreen(self.launcher.documents):
            log.warning("Gra działa w pełnym ekranie wyłącznym (video.ini FULLSCREEN=1) – nakładki pokażą aplikacje RaceCoach w grze")
            return
        if not overlay_window.available():
            log.warning("Brak PySide6 – nakładki nad grą niedostępne; działają aplikacje RaceCoach w grze")
            return
        self.stop_overlay()
        url = f"http://127.0.0.1:{self.overlay_port}/?gra=1"
        env = {**os.environ, "RACECOACH_OVERLAY_SAFE": "1"} if self.overlay_safe else None
        self.overlay_proc = subprocess.Popen([sys.executable, "-m", "racecoach_agent.overlay.window", url], env=env,
                                             creationflags=0x08000000 if os.name == "nt" else 0)
        log.info("Nakładki nad grą: %s", url)

    def stop_overlay(self):
        proc, self.overlay_proc = self.overlay_proc, None
        if proc and proc.poll() is None:
            proc.terminate()

    def sync_app_files(self):
        if self.app_files is None:
            return
        try:
            desktop = self.overlay_proc is not None and self.overlay_proc.poll() is None
            self.app_files.update(self.overlay_state(), self.reference(), desktop)
        except Exception:
            log.debug("Aplikacje w grze: nie udało się zapisać stanu", exc_info=True)

    def queue_laps(self):
        coach = self.coach
        if not coach:
            return
        for event in coach.take_events():
            self.store.queue(f"/api/agent/attempts/{coach.attempt_id}/laps", event)

    def queue_incidents(self, coach, incidents):
        if not incidents:
            return
        t = round(float((self.latest or {}).get("t") or 0), 2)
        for incident in incidents:
            incident.setdefault("t", t)
        self.store.queue(f"/api/agent/attempts/{coach.attempt_id}/incidents", {"incidents": incidents})

    def follow_race(self, coach):
        """Przewinienia do centrali i krótki komentarz: etapy, ostatnie okrążenie."""
        events = coach.take_race_events()
        if events:
            at = round(time.time() + self.clock_offset, 2)
            self.store.queue(f"/api/agent/attempts/{coach.attempt_id}/race-events", {"events": [{"at": at, **e} for e in events]})
        for notice in coach.take_notices():
            message, phrase = {"qualify": ("KWALIFIKACJE – kliknij ikonę kierownicy w menu gry i jedź na czas", voice.QUALIFY_PHRASE),
                               "qualify_minute": ("Została ostatnia minuta kwalifikacji", voice.QUALIFY_MINUTE_PHRASE),
                               "race": (RACE_MESSAGE, voice.RACE_PHRASE), "last_lap": ("Ostatnie okrążenie", voice.LAST_LAP_PHRASE)}[notice]
            coach.set_message(message)
            self.speaker.say(phrase, ttl=15, key="race", always=True)

    def receive_race(self, data):
        """Kolejność i kary z centrali (odpowiedź na sygnał życia)."""
        coach = self.coach
        if not coach or not coach.race_laps:
            return
        for kind, *event in self.feed.receive(data, coach.attempt_id):
            if kind == "penalty":
                penalty = event[0]
                coach.set_message(f"Kara {penalty['seconds']} s: {penalty.get('reason') if penalty['title'] == 'Kara instruktora' else penalty['title']}")
                self.speaker.say(voice.penalty_phrase(penalty), ttl=20, always=True)
            elif not coach.finished:
                self.speaker.say(voice.position_phrase(*event), ttl=6, key="position")

    def speak_tips(self, coach):
        tips = coach.tips
        if not self.speaker.enabled or not tips or tips.get("lap_no") == self.spoken_lap:
            return
        self.spoken_lap = tips.get("lap_no")
        # Nowsza wskazówka zastępuje starszą; spóźniona (np. czekała na sieć) nie jest już czytana.
        self.speaker.say(lap_phrase(tips), ttl=voice.TIP_TTL_S, key="tip")

    def speak_targets(self, coach):
        """Raz na jazdę: wszystkie kryteria sesji spełnione."""
        if not coach.targets or self.targets_spoken == coach.attempt_id or not all(t["done"] for t in coach.target_state()):
            return
        self.targets_spoken = coach.attempt_id
        self.speaker.say(voice.TARGETS_PHRASE, ttl=voice.TIP_TTL_S, key="targets")

    def flush(self):
        for _ in range(12):
            row = self.store.pending()
            if not row:
                return
            body = json.loads(row["body"])
            telemetry = row["route"].endswith("/telemetry")
            if telemetry:
                body["samples"] = monotonic_samples(body.get("samples", []))
                if not body["samples"]:
                    self.store.delivered(row["id"])
                    continue
            response = self.client.post(row["route"], json=body)
            if response.status_code in (404, 409) and "/commands/" in row["route"]:
                log.warning("Wynik polecenia wymaga uzgodnienia: %s", response.text)
                self.store.delivered(row["id"])
                continue
            if response.status_code in PERMANENT:
                # Centrala trwale odrzuca tę wiadomość (np. próba z innej bazy po zmianie centrali albo
                # niepoprawne dane). Ponawianie zablokowałoby całą kolejkę, także nowe sesje – odkładamy ją.
                log.error("Centrala odrzuciła %s (HTTP %s); odkładam wiadomość: %s", row["route"], response.status_code,
                          response.text[:300])
                self.store.park(row["id"], response.status_code, response.text)
                continue
            response.raise_for_status()
            self.store.delivered(row["id"])

    def execute(self, command):
        command_id, payload, kind = command["id"], command["payload"], command["kind"]
        if command["expires"] <= time.time():
            return
        self.store.result(command_id, "running", {})  # durable before any side effect
        try:
            if kind == "prepare_session":
                if self.active:
                    raise RuntimeError("Stanowisko prowadzi już inną próbę")
                self.hardware.check_estop()
                result = self.launcher.prepare(payload["scenario"])
                if payload["scenario"].get("hardware_profile"):
                    result["hardware"] = self.hardware.apply(payload["scenario"]["hardware_profile"])
            elif kind == "start_session":
                if self.active:
                    raise RuntimeError("Stanowisko prowadzi już inną próbę")
                self.game = "starting"
                profile = payload["scenario"].get("hardware_profile")
                if profile:
                    hardware = self.hardware.snapshot()
                    if any(hardware.get(k) != profile[k] for k in ("degrees", "strength")):
                        raise RuntimeError("Profil sprzętu zmienił się po przygotowaniu sesji")
                coach = payload.get("coach") or {}
                info = coach.get("info") or {}
                self.coach = LiveSession(payload["attempt_id"], reference=coach.get("reference"), info=info,
                                         race_laps=coach.get("race_laps") or payload["scenario"].get("race_laps"),
                                         pb_ms=coach.get("pb_ms"), grid_start=bool(payload["scenario"].get("grid_start")),
                                         lap_rules=coach.get("lap_rules"), pit_time_s=payload["scenario"].get("pit_time_s") or 0,
                                         targets=coach.get("targets"), drill=payload["scenario"].get("drill"),
                                         required_stop=bool(payload["scenario"].get("required_stop")),
                                         server=bool(payload["scenario"].get("connection")),
                                         track_length=(payload["scenario"].get("track") or {}).get("length") or 0)
                self.speaker.enabled = bool(payload["scenario"].get("voice"))
                self.spoken_lap = None
                self.feed = RaceFeed()
                if self.speaker.enabled:
                    # Gra ładuje się do 90 s – w tym czasie nagrywamy typowe frazy dla zakrętów tego toru.
                    corners = [c.n for c in self.coach.coach.corners] or range(1, 9)
                    self.speaker.prepare(voice.session_phrases(corners, race=bool(self.coach.race_laps)))
                self.driver_name = info.get("trainee") or "Kursant RaceCoach"
                controls = payload.get("controls") or {}
                self.launcher.controls_profile = controls
                if self.app_files is not None:
                    self.app_files.write_replay(None)
                    self.app_files.clear_setup()
                    self.app_files.clear_request()
                self.drove = False
                self.time_up = False
                wheel_note = self.begin_wheel(controls, profile)
                self.install_apps()
                actual = self.launcher.start(payload["scenario"], self.driver_name)
                actual["hardware"] = self.hardware.snapshot()
                self.live_car = self.make_live_car(payload["scenario"])
                self.pedals = PedalWatch()
                actual["live_assists"] = self.live_car.assists.state()["available"]
                if wheel_note:
                    actual["wheel_settings"] = wheel_note
                with self.lock:
                    self.active = {"attempt_id": payload["attempt_id"], "config": actual, "scenario": payload["scenario"]}
                    self.store.set("active", self.active)
                self.record_stop.clear()
                self.recorder = threading.Thread(target=self.record, daemon=True)
                self.recorder.start()
                self.game = "live"
                self.speaker.say(voice.START_PHRASE, ttl=20)
                try:
                    self.start_overlay(payload["scenario"])
                except Exception:
                    log.exception("Nakładki nie wystartowały; jazda trwa bez nich")
                threading.Thread(target=self.focus_game, daemon=True, name="game-focus").start()
                result = {"actual": actual}
            elif kind == "stop_session":
                if self.active and self.active["attempt_id"] != payload["attempt_id"]:
                    raise RuntimeError("Polecenie dotyczy nieaktualnej próby")
                had_active = bool(self.active)
                self.stop_recording()
                self.launcher.stop()
                # Zakończenie jazdy z panelu to jej normalny koniec; „przerwana” zostaje dla awarii i jazd, które nie ruszyły.
                self.finish(*(("completed", self.full_time("")) if self.drove else ("interrupted", "Zakończono przed wyjazdem na tor")))
                # A prepared session may be cancelled before the game was started.
                if not had_active:
                    self.store.queue(f"/api/agent/attempts/{payload['attempt_id']}/finish", {"status": "interrupted", "config": {}, "note": "Sesja zatrzymana"})
                self.game = "idle"
                result = {"stopped": True}
            elif kind == "replay_start":
                result = self.start_replay(command_id, payload)
            elif kind == "install_packages":
                result = self.install_packages(payload)
            elif kind == "restart_agent":
                self.require_idle("Program stanowiska można uruchomić ponownie tylko bez jazdy i włączonej gry")
                self.restart, result = True, {"restarting": True}
            elif kind == "check_packages":
                self.check_packages()
                result = {"checked": True}
            elif kind == "check_server":
                result = self.check_server(payload)
            elif kind == "update_agent":
                result = self.update_agent(payload)
            elif kind == "replay_stop":
                if self.replay:
                    self.stop_replay()
                result = {"stopped": True}
            elif kind == "message":
                text = str(payload.get("text", ""))[:300]
                if self.coach:
                    self.coach.set_message(text)
                self.idle_message = {"id": time.time(), "text": text}
                self.sync_app_files()
                self.speaker.say(voice.message_phrase(text), ttl=voice.MESSAGE_TTL_S, always=True)
                result = {"shown": True}
            elif kind == "replay_camera":
                if not self.replay:
                    raise RuntimeError("Na tym stanowisku nie trwa odtwarzanie")
                self.replay_view = {"view": payload["view"], "id": time.time()}
                self.sync_app_files()
                result = {"view": payload["view"]}
            elif kind == "clear_game_penalty":
                result = self.remove_game_penalty(payload)
            elif kind == "disconnect":
                self.require_idle("Odłączenie jest możliwe po jeździe i zamknięciu gry")
                self.leaving = "queue"      # najpierw wynik tego polecenia i resztę danych dostaje centrala
                result = {"disconnecting": True}
            elif kind == "race_start":
                if not self.coach or not self.active or self.active["attempt_id"] != payload.get("attempt_id"):
                    raise RuntimeError("Sygnał startu dotyczy nieaktywnej próby")
                # Czas centrali → czas stanowiska; odliczanie widać w nakładce i aplikacji w grze.
                go_local = float(payload["go_at"]) - self.clock_offset
                self.coach.arm_race(go_local)
                countdown = int(payload.get("countdown") or 0)
                # Komunikat widać też w aplikacji RaceCoach w grze (pełny ekran bez nakładek).
                self.coach.set_message(f"START za {countdown} s – okrążenia wyścigu liczą się od sygnału" if countdown else RACE_MESSAGE)
                self.sync_app_files()
                if payload.get("countdown"):
                    self.speaker.say(voice.countdown_phrase(payload["countdown"]), ttl=2, always=True)
                    self.speaker.say_at(go_local, voice.GO_PHRASE)
                result = {"armed": True, "go_local": go_local}
            elif kind == "export_track":
                from .track_export import export_track
                result = {"track": export_track(self.launcher.game_dir, payload["track"], payload.get("layout", ""),
                                                payload.get("name"), int(payload.get("sections", 6)))}
            elif kind == "set_weather":
                if not self.active or self.active["attempt_id"] != payload.get("attempt_id"):
                    raise RuntimeError("Zmiana pogody dotyczy nieaktywnej próby")
                if not self.launcher.weather_active:
                    raise RuntimeError("Ta sesja nie ma aktywnego kontrolera pogody CSP")
                values = [max(0.0, min(1.0, float(payload[k]))) for k in ("rain", "wetness", "water")]
                result = self.launcher.weather.change(*values, transition=float(payload.get("transition", 30)),
                                                      change_id=payload.get("change_id"))
            elif kind == "set_assist":
                live = self.require_live(payload)
                result = live.assists.request(payload["assist"], payload["action"], payload.get("request_id"))
            elif kind == "pit_call":
                live = self.require_live(payload)
                request = self.plan_pit(live, payload)
                live.pit.call(request)
                if self.coach:
                    self.coach.set_message(pit_message(request))
                self.sync_app_files()
                self.speaker.say(voice.pit_phrase(request), ttl=20, key="pit", always=True,
                                 fallback=voice.PIT_SHORT_PHRASE if request["auto"] else voice.MANUAL_PIT_PHRASE)
                result = {"called": True, "auto": request["auto"], "manual_reason": request["manual_reason"]}
            elif kind == "pit_cancel":
                live = self.require_live(payload)
                cancelled = live.pit.cancel()
                if cancelled and self.coach:
                    self.coach.set_message("Wezwanie do boksu odwołane – jedź dalej")
                    self.speaker.say("Wezwanie do boksu odwołane. Jedź dalej.", ttl=10, key="pit", always=True)
                result = {"cancelled": cancelled}
            elif kind in ("controls_import", "controls_devices", "controls_capture", "controls_wheel", "controls_wheel_apply"):
                result = self.controls_command(kind, payload)
            elif kind == "hardware_profile":
                if self.active or self.game != "idle" or game_running():
                    raise RuntimeError("Zmiana profilu jest dozwolona tylko przed jazdą")
                result = self.hardware.apply(payload)
            else:
                raise RuntimeError("Agent nie obsługuje tego rodzaju polecenia")
            self.store.result(command_id, "succeeded", result)
            self.error = None
        except InstallFailed as exc:
            self.store.result(command_id, "failed", {"error": str(exc), **exc.result})
        except Exception as exc:
            log.exception("Nie wykonano %s", kind)
            self.error = str(exc)
            if kind == "start_session":
                self.end_wheel()
                self.coach = None
                self.live_car = None
                try:
                    self.launcher.stop()
                except Exception:
                    log.exception("Konfiguracja wymaga lokalnego przywrócenia")
                self.game = "idle"
            self.store.result(command_id, "failed", {"error": str(exc)})

    def remove_game_penalty(self, payload, timeout=5):
        """Zdejmuje karę, którą nałożyła gra (np. przejazd przez aleję za falstart), i sprawdza to w grze."""
        self.require_live(payload)
        coach = self.coach
        if not coach.game_penalty:
            return {"cleared": True}
        self.clear_penalty = time.time()
        self.sync_app_files()
        deadline = time.monotonic() + timeout
        while coach.game_penalty and time.monotonic() < deadline:
            time.sleep(.1)
        if coach.game_penalty:
            raise RuntimeError("Gra nie zdjęła kary. Kursant musi ją odbyć albo zdecyduj o karze czasowej w panelu")
        coach.set_message("Instruktor zdjął karę nałożoną przez grę – jedź dalej")
        self.speaker.say(voice.PENALTY_CLEARED_PHRASE, ttl=15, always=True)
        self.sync_app_files()
        return {"cleared": True}

    def require_idle(self, message):
        if self.active or self.replay or self.game == "starting" or game_running():
            raise RuntimeError(message)

    # ------------------------------------------------------------------ pakiety stanowiska
    def check_packages(self):
        """Co jest zainstalowane, czy się wczytuje i w jakiej wersji. Wynik trafia do centrali w sygnale życia."""
        game_dir = getattr(self.launcher, "game_dir", None)
        if game_dir is None:
            return
        report = {"python": packages.python_tag(), "steam": packages.steam_running(), "game": (game_dir / "acs.exe").is_file(),
                  "csp": packages.csp_report(game_dir, self.store.get("csp_seen"))}
        for group in packages.GROUPS:
            report[group] = packages.library_report(group)
        pack = packages.voice_pack_state(self.data_dir) if self.data_dir else {}
        report["voice"].update(pack=pack.get("sha256", ""), engine=self.speaker.engine)
        path, version = packages.ddcontrol_path()
        report["base"].update(driver=version, local=bool(getattr(self.hardware, "link", None)) and not version,
                              problem=getattr(self.hardware, "error", None) or "")
        report["apps"] = {"state": overlay_files.apps_state(game_dir)}
        report["mods"] = packages.mods_state(self.data_dir) if self.data_dir else {}
        report["checked"] = time.time()
        self.packages = report
        return report

    def note_csp(self, reader_ready):
        """Czy gra naprawdę wczytała Custom Shaders Patch: aplikacja Lua RaceCoach zapisuje wtedy ustawienia auta."""
        now = time.monotonic()
        if not reader_ready or self.restarting or self.app_files is None:
            self.live_since = None
            return
        self.live_since = self.live_since or now
        build = packages.csp_info(self.launcher.game_dir)["build"]
        car = ((self.active or {}).get("scenario") or {}).get("car")
        loaded = bool(self.app_files.read_setup(car)) or bool((self.weather_report() or {}).get("sim"))
        if not build or (not loaded and now - self.live_since < 45):
            return
        seen = {"build": build, "loaded": loaded}
        if self.store.get("csp_seen") != seen:
            self.store.set("csp_seen", seen)
            if self.packages:
                self.packages = {**self.packages, "csp": packages.csp_report(self.launcher.game_dir, seen)}

    def fetch(self, entry, name):
        """Pobiera paczkę z centrali (jej kopia oficjalnego pliku) i sprawdza sumę."""
        import hashlib
        folder = Path(self.data_dir) / "pobrane"
        folder.mkdir(parents=True, exist_ok=True)
        target, digest, size = folder / entry["file"], hashlib.sha256(), 0
        if Path(entry["file"]).name != entry["file"]:
            raise packages.InstallError("Centrala podała niepoprawną nazwę pliku")
        try:
            with self.client.stream("GET", "/api/agent/packages/" + entry["sha256"], timeout=60) as response:
                if response.status_code != 200:
                    raise packages.InstallError(f"Centrala nie wydała pliku {entry['file']}")
                with target.open("wb") as f:
                    for block in response.iter_bytes(1 << 18):
                        f.write(block)
                        digest.update(block)
                        size += len(block)
                        self.install = {"name": name, "step": "Pobieranie z centrali", "percent": min(99, round(size * 100 / max(1, entry["size"])))}
        except httpx.HTTPError as exc:
            raise packages.InstallError(f"Przerwane pobieranie {entry['file']} z centrali – sprawdź sieć i spróbuj ponownie") from exc
        if digest.hexdigest() != entry["sha256"]:
            target.unlink(missing_ok=True)
            raise packages.InstallError(f"Plik {entry['file']} dotarł uszkodzony – spróbuj ponownie")
        return target

    def install_packages(self, payload):
        """Instaluje po kolei wskazane pakiety. Błąd jednego nie zatrzymuje pozostałych; każdy cofa się sam."""
        self.require_idle("Pakiety można instalować tylko bez jazdy i włączonej gry")
        if not self.data_dir:
            raise RuntimeError("Stanowisko nie ma folderu danych")
        results, restart, content_changed = [], False, False
        folder = Path(self.data_dir) / "pobrane"
        try:
            for item in payload["items"]:
                name = str(item.get("name") or item["id"])
                self.install = {"name": name, "step": "Przygotowanie", "percent": 0}
                try:
                    files = [self.fetch(entry, name) for entry in item.get("files") or []]
                    self.install = {"name": name, "step": "Instalacja", "percent": None}
                    self.require_idle("W trakcie instalacji ktoś uruchomił grę – zamknij ją i spróbuj ponownie")
                    if item["id"] == "libraries":
                        packages.install_libraries(item["files"], folder)
                        packages.activate()        # sterownik bazy z tego samego zlecenia potrzebuje już nowych bibliotek
                        restart = True
                    elif item["id"] == "csp":
                        packages.install_csp(files[0], self.launcher.game_dir, game_running,
                                             lambda p: setattr(self, "install", {"name": name, "step": "Instalacja", "percent": p}))
                        self.store.set("csp_seen", None)
                    elif item["id"] == "mod":
                        packages.install_mod(files[0], self.launcher.game_dir, self.data_dir, item["items"], item["files"][0]["sha256"], game_running,
                                             lambda p: setattr(self, "install", {"name": name, "step": "Instalacja", "percent": p}))
                        content_changed = True
                    elif item["id"] == "ddcontrol":
                        packages.install_ddcontrol(files[0], item["commit"], item["version"])
                        restart = True
                    elif item["id"] == "voice-pack":
                        packages.install_voice_pack(files[0], self.data_dir, item["files"][0]["sha256"])
                    elif item["id"] == "apps":
                        self.install_apps()
                        if overlay_files.apps_state(self.launcher.game_dir) != "ok":
                            raise packages.InstallError("Windows nie pozwala zapisać aplikacji RaceCoach w folderze gry")
                    else:
                        raise packages.InstallError("Ta wersja stanowiska nie zna tego pakietu – najpierw zaktualizuj program stanowiska")
                    results.append({"id": item["id"], "name": name, "ok": True, "error": ""})
                except Exception as exc:
                    log.exception("Instalacja %s nieudana", name)
                    results.append({"id": item["id"], "name": name, "ok": False, "error": str(exc)})
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            self.install = None
        if content_changed:
            # Nowy tor albo auto od razu w panelu, bez restartu programu.
            self.catalog = self.launcher.catalog()
            self.content = game_content.scan(self.launcher.game_dir)
        self.check_packages()
        self.restart = restart
        failed = [r for r in results if not r["ok"]]
        self.install_result = {"results": results, "restarting": restart}
        if failed:
            raise InstallFailed("; ".join(f"{r['name']}: {r['error']}" for r in failed), self.install_result)
        return self.install_result

    def check_server(self, payload):
        """Czy to stanowisko dosięga portów serwera gry na komputerze centrali."""
        import socket as sockets
        host, blocked = payload["host"], []
        for port in payload.get("tcp") or []:
            try:
                sockets.create_connection((host, int(port)), timeout=3).close()
            except OSError:
                blocked.append(f"TCP {port}")
        for port in payload.get("udp") or []:
            with sockets.socket(sockets.AF_INET, sockets.SOCK_DGRAM) as probe:
                probe.settimeout(1)
                for _ in range(3):
                    try:
                        probe.sendto(b"racecoach?", (host, int(port)))
                        if probe.recv(64).startswith(b"racecoach!"):
                            break
                    except OSError:
                        continue
                else:
                    blocked.append(f"UDP {port}")
        return {"host": host, "blocked": blocked}

    def update_agent(self, payload):
        """Nowa wersja agenta z centrali. Po udanej podmianie agent uruchamia się ponownie (pętla w run())."""
        self.require_idle("Aktualizacja jest możliwa tylko bez uruchomionej gry")
        try:
            response = self.client.get("/api/agent/package", timeout=60)
        except httpx.HTTPError:
            raise RuntimeError("Nie udało się pobrać aktualizacji z centrali – sprawdź sieć i spróbuj ponownie") from None
        if response.status_code != 200:
            raise RuntimeError("Centrala nie wydała paczki aktualizacji")
        updater.apply(response.content, payload["sha256"], payload["build"], self.data_dir)
        log.info("Agent zaktualizowany – uruchamiam nową wersję")
        self.restart = True
        return {"build": payload["build"], "restarting": True}

    # ------------------------------------------------------------------ odtwarzanie przejazdu w grze
    def can_replay(self):
        game_dir = getattr(self.launcher, "game_dir", None)
        return game_dir is not None and self.app_files is not None and (game_dir / "dwrite.dll").is_file() \
            and (game_dir / "extension/config").is_dir()

    def start_replay(self, command_id, payload):
        """Gra z tym samym torem i autem; aplikacja RaceCoach w CSP prowadzi auto po zapisanej trasie."""
        if self.active or self.replay:
            raise RuntimeError("Stanowisko jest zajęte")
        if not self.can_replay():
            raise RuntimeError("Odtwarzanie w grze wymaga Custom Shaders Patch na tym stanowisku")
        scenario = {**payload["scenario"], "replay": True}
        if not self.launcher.weather.available():
            # Trasę da się odtworzyć także tam, gdzie gra nie zmienia pogody – wtedy przy suchym niebie.
            scenario["conditions"] = {**scenario["conditions"], "rain": 0}
        self.launcher.prepare(scenario)
        try:
            response = self.client.get(f"/api/agent/replays/{command_id}", timeout=60)
        except httpx.HTTPError:
            raise RuntimeError("Stanowisko nie pobrało nagrania z centrali – sprawdź sieć i spróbuj ponownie") from None
        if response.status_code != 200:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise RuntimeError(f"Centrala nie wydała nagrania: {detail}" if isinstance(detail, str) else
                               "Centrala nie wydała nagrania tego przejazdu – zleć odtwarzanie jeszcze raz")
        self.game = "starting"
        self.install_apps()
        try:
            if not self.app_files.write_replay({**response.json(), "driver": payload.get("driver", "")}):
                raise RuntimeError("Nie udało się zapisać nagrania w folderze gry")
            self.launcher.controls_profile = None
            self.launcher.start(scenario, payload.get("driver") or "RaceCoach")
        except Exception:
            self.stop_replay()
            raise
        self.replay = {"attempt_id": payload["attempt_id"], "title": payload["scenario"].get("title", ""), "driver": payload.get("driver", ""),
                       "cameras": True}
        self.game = "live"
        self.focus_game()
        return {"started": True}

    def focus_game(self, attempts=10, pause=.5):
        """Gra na wierzch po starcie i przeładowaniu. Gdy Windows odmówi, kursant i instruktor widzą prośbę o kliknięcie."""
        pid = getattr(self.launcher.process, "pid", None) if getattr(self.launcher, "process", None) else None
        if os.name != "nt" or not pid:
            return True
        for _ in range(attempts):
            try:
                if bring_to_front(pid):
                    self.focus_lost = False
                    return True
            except OSError:
                break
            time.sleep(pause)
        self.focus_lost = True
        log.warning("Windows nie pozwolił wysunąć okna gry na wierzch")
        return False

    def check_focus(self):
        """Prośba o kliknięcie gry znika, gdy ktoś ją kliknie (wołane raz na sekundę)."""
        sender = self.live_car.sender if self.live_car else None
        if self.focus_lost and sender is not None and sender.focused():
            self.focus_lost = False

    def stop_replay(self):
        try:
            self.launcher.stop()
        finally:
            self.app_files.write_replay(None)
            self.replay, self.replay_view, self.game = None, None, "idle"

    # ------------------------------------------------------------------ auto w trakcie jazdy
    def make_live_car(self, scenario):
        """Sterowanie ABS/TC: klawisze przygotowane przez launcher i wysyłanie do okna gry."""
        keys = getattr(self.launcher, "assist_keys", None)
        reason = getattr(self.launcher, "controls_error", "") or ("" if keys else "Brak klawiszy ABS/TC w grze")
        press = focused = None
        if keys and not reason:
            try:
                sender = KeySender(self.launcher.process.pid)
                press, focused = sender.key, sender.focused
            except (OSError, RuntimeError, AttributeError) as exc:
                reason = f"Brak sterowania klawiaturą gry: {exc}"
        controller = AssistController(keys, press, focused, locked=locked_assists(scenario.get("car_settings")),
                                      unavailable=reason)
        compounds = []
        if hasattr(self.launcher, "game_dir") and scenario.get("car"):
            compounds = compounds_for(self.launcher.game_dir, self.launcher.data_dir, scenario["car"])
        live = LiveCar(controller, compounds=compounds, sender=press.__self__ if press else None)
        if hasattr(self.launcher, "game_dir") and scenario.get("track_id"):
            try:
                live.guide = pit_guide(self.launcher.game_dir, scenario["track_id"], scenario.get("layout", ""))
            except Exception:
                log.exception("Nie udało się odczytać alei serwisowej toru")
            if self.app_files is not None:
                self.app_files.write_pitlane(live.guide)
            if live.guide is None:
                log.info("Tor bez ai/pit_lane.ai – wezwanie do boksu bez strzałek na torze")
        return live

    def plan_pit(self, live, payload):
        """Czy obsługę w boksie zrobi agent (przeładowanie gry z nowym setupem), czy kursant w menu gry."""
        request = dict(payload)
        services = any(payload.get(k) for k in ("tyres", "refuel", "repair", "fuel", "setup"))
        index, reason = None, ""
        if payload.get("tyres"):
            index = match_compound(live.compounds, payload["tyres"])
            if index is None:
                known = ", ".join(c["short"] for c in live.compounds)
                reason = (f"Agent nie zna mieszanki {payload['tyres']} tego auta" +
                          (f" (z gry: {known})" if known else " – gra jeszcze nie podała listy (aplikacja RaceCoach w CSP)") +
                          "; opony wybierze kursant w menu pit stopu")
        if not hasattr(self.launcher, "relaunch"):
            reason = reason or "Stanowisko nie obsługuje przeładowania gry"
        request.update(auto=services and not reason, tyre_index=index, manual_reason=reason)
        return request

    def service_pit(self, live, coach, request):
        """Obsługa w boksie bez udziału kursanta: przeładowanie gry z nową mieszanką i paliwem.

        Wątek poboczny – pętla odczytu działa dalej; koniec procesu gry nie kończy próby (``restarting``).
        Po wczytaniu auto stoi w boksie, a poziomy ABS/TC ustawione przez instruktora są przywracane.
        """
        self.restarting = True
        started = time.monotonic()
        self.curtain = {"started": started, "eta_s": self.store.get("pit_reload_s") or 13, "work": voice.pit_work(request)}
        coach.pit_service_begin()
        time.sleep(CURTAIN_LEAD_S)   # zasłona musi się narysować, zanim zniknie okno gry
        try:
            # Gra wczytuje setup od nowa, więc zapisujemy też ustawienia, których instruktor nie zmienia.
            # Mieszanka nazywa się w menu gry COMPOUND, a w pliku setupu TYRES.
            values = {"TYRES" if i["name"] == "COMPOUND" else i["name"]: i["value"] for i in live.setup if not i.get("readonly")}
            # Lista z menu gry bywa nieaktualna po poprzedniej zmianie opon – liczy się mieszanka założona teraz.
            fitted = next((c["index"] for c in live.compounds if c["short"] and f"({c['short']})" in live.compound), None)
            if fitted is not None:
                values["TYRES"] = fitted
            values.update(request.get("setup") or {})
            if request.get("tyre_index") is not None:
                values["TYRES"] = request["tyre_index"]
            fuel = request.get("fuel") or (live.max_fuel if request.get("refuel") and live.max_fuel else live.fuel)
            if fuel:
                values["FUEL"] = min(fuel, live.max_fuel) if live.max_fuel else fuel
            live.assists.release()
            if self.app_files is not None:
                self.app_files.clear_setup()
            state = self.launcher.relaunch(self.active["scenario"], self.driver_name, values)
            live.set_pid(self.launcher.process.pid)
            # ABS/TC wracają niezależnie od wyniku sprawdzenia ustawień – auto i tak jest już wczytane.
            live.assists.reapply()
            try:
                wrong = self.check_setup(live, request.get("setup") or {})
                problem = "gra nie przyjęła ustawień: " + ", ".join(wrong) if wrong else ""
            except RuntimeError as exc:
                problem = str(exc)
            CompoundCache(self.launcher.data_dir).learn(self.active["scenario"]["car"], request.get("tyre_index"),
                                                        state.get("tyre_compound"))
            live.pit.serviced(state.get("tyre_compound", ""), problem)
            coach.set_message("Gotowe – możesz wyjeżdżać z boksu")
            took = time.monotonic() - started
            # Następne odliczanie pokaże czas z tego komputera (średnia, bo pierwsze wczytanie bywa dłuższe).
            self.store.set("pit_reload_s", round((self.store.get("pit_reload_s") or took) * .5 + took * .5, 1))
            self.enter_car = time.time()
            self.sync_app_files()
            self.focus_game(attempts=6, pause=.3)
            self.speaker.say(voice.PIT_SERVICED_PHRASE, ttl=20, key="pit", always=True)
        except Exception as exc:
            log.exception("Zmiana w boksie nieudana")
            live.pit.failed(str(exc))
            coach.set_message("Zmiana w boksie nieudana – instruktor sprawdzi stanowisko")
        finally:
            coach.pit_service_end()
            self.restarting = False
            self.curtain = None

    def check_setup(self, live, wanted, timeout=15):
        """Nazwy ustawień, które po wczytaniu gry mają inną wartość niż zlecona (odczyt z gry, nie z pliku)."""
        if not wanted or self.app_files is None:
            return []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            items = self.app_files.read_setup(self.active["scenario"]["car"])
            if items:
                live.setup = items
                values = {i["name"]: i["value"] for i in items}
                return [next((i["label"] for i in items if i["name"] == k), k) for k, v in wanted.items() if values.get(k) != v]
            time.sleep(.3)
        raise RuntimeError("gra nie potwierdziła ustawień auta")

    def begin_wheel(self, controls, scenario_profile):
        """Ustawienia bazy DD na czas jazdy; brak bazy nie blokuje sesji."""
        if hasattr(self.hardware, "begin_ride"):
            try:
                self.hardware.begin_ride()
            except Exception as exc:
                log.warning("Baza kierownicy nie przyjęła limitu na czas jazdy: %s", exc)
                return {"error": str(exc)}
        if not (controls.get("wheel") or controls.get("wheel_trainee")):
            return None
        try:
            return self.hardware.begin_session(controls.get("wheel"), controls.get("wheel_trainee"), scenario_profile)
        except Exception as exc:
            log.warning("Ustawienia bazy kierownicy nie zostały zastosowane: %s", exc)
            return {"error": str(exc)}

    def end_wheel(self):
        if hasattr(self.hardware, "end_session"):
            try:
                self.hardware.end_session()
            except Exception:
                log.exception("Nie udało się przywrócić ustawień bazy kierownicy")

    def watch_controllers(self, every=5):
        """Lista kierownic i pedałów do sygnału życia. Osobny wątek, bo Windows potrafi ją zbierać ponad pół sekundy."""
        from .live_car import game_controllers
        while not self.shutdown.is_set():
            if not self.active and not self.replay and self.game != "starting":
                found = game_controllers()
                self.controllers = None if found is None else [{k: d[k] for k in ("name", "product_guid", "buttons", "axes") if k in d} for d in found]
            with self.inputs_lock:
                if self.inputs is not None and (self.active or self.game == "starting" or time.monotonic() - self.inputs_used > 120):
                    self.inputs.close()
                    self.inputs = None
            self.shutdown.wait(every)

    def controls_command(self, kind, payload):
        """Sterowanie z panelu: import controls.ini, lista urządzeń, przechwycenie przycisku albo osi."""
        if kind == "controls_import":
            from .controls_profile import import_profile
            path = self.launcher.documents / "cfg/controls.ini"
            backup = self.launcher.controls.backup
            # W trakcie sesji plik może być tymczasowo zmieniony – importujemy oryginał.
            source = backup if backup.exists() and backup.stat().st_size else path
            if not source.exists():
                raise RuntimeError("Na stanowisku nie ma cfg/controls.ini – uruchom raz grę i ustaw sterowanie")
            from .live_car import game_controllers
            return {"profile": import_profile(source.read_text(encoding="utf-8-sig", errors="replace"), game_controllers())}
        if kind == "controls_wheel":
            return self.hardware.wheel_schema(payload.get("role", "trainee"))
        if kind == "controls_wheel_apply":
            if self.active or self.game != "idle" or game_running():
                raise RuntimeError("Ustawienia bazy można zmieniać tylko poza jazdą")
            return self.hardware.apply_wheel(payload.get("values") or {}, payload.get("role", "trainee"))
        from .dinput import DirectInput, capture
        if kind != "controls_devices" and self.active:
            raise RuntimeError("W trakcie jazdy nie można mapować sterowania")
        with self.inputs_lock:
            # Urządzenia zostają otwarte między poleceniami: kolejny odczyt zna już prawdziwe położenie pedałów, a świeżo otwarte
            # urządzenie podaje wartości domyślne do pierwszego ruchu.
            if self.inputs is not None and self.inputs_for != self.controllers:
                self.inputs.close()
                self.inputs = None
            if self.inputs is None:
                self.inputs, self.inputs_for = DirectInput(), self.controllers
            self.inputs_used = time.monotonic()
            if kind == "controls_devices":
                return {"devices": self.inputs.snapshot()}
            found = capture(payload.get("kind", "button"), timeout=float(payload.get("timeout", 10)), source=self.inputs)
            self.inputs_used = time.monotonic()
        if found is None:
            raise RuntimeError("Nie wykryto naciśnięcia ani ruchu w ciągu 10 sekund")
        return found

    def require_live(self, payload):
        if not self.active or self.active["attempt_id"] != payload.get("attempt_id"):
            raise RuntimeError("Polecenie dotyczy nieaktywnej próby")
        if self.live_car is None:
            raise RuntimeError("Sterowanie autem w trakcie jazdy jest niedostępne w tej próbie")
        return self.live_car

    def tick_car(self, reader, coach):
        """Z pętli odczytu (100 Hz): asysty, etapy zjazdu do boksu i odcinki jazdy trenera."""
        live = self.live_car
        # Pauza: gra nie zmienia asyst ani nie jedzie – zlecenia czekają na powrót do jazdy.
        if live is None or self.game != "live" or reader.physics is None or reader.graphics is None:
            return
        physics, graphics = reader.physics, reader.graphics
        compound = memory_text(graphics.tyre_compound)
        live.compound = compound
        self.read_game_compounds(live)
        place = getattr(graphics, "coordinates", None)
        if live.box is None and place is not None and graphics.in_pits and physics.speed < 1:
            live.box = [round(place[0], 1), round(place[2], 1)]
        live.pit_entry_m = entry_distance(live.guide, getattr(graphics, "progress", 0.0))
        live.fuel = round(float(physics.fuel), 1) if getattr(physics, "fuel", None) is not None else None
        if live.max_fuel is None and getattr(reader, "maps", None):
            try:
                live.max_fuel = float(reader.maps[2].read().max_fuel) or None
            except (OSError, IndexError, AttributeError):
                pass
        hint = self.pedals.update(getattr(physics, "gas", 0), physics.brake, getattr(physics, "gear", 1), physics.speed)
        if hint:
            coach.set_message(hint)
        live.assists.tick(physics.abs, physics.tc, physics.acceleration[0], physics.brake, physics.speed)
        values = live.assists.values
        coach.update_car({"compound": compound, "abs": values["abs"], "tc": values["tc"]})
        for notice in live.pit.update(bool(graphics.in_pitlane), bool(graphics.in_pits), physics.speed, graphics.laps, compound):
            if notice == "remind":
                coach.set_message(pit_message(live.pit.request or {}))
                self.speaker.say(voice.PIT_REMIND_PHRASE, ttl=15, key="pit", always=True)
            elif notice == "drive_through":
                self.speaker.say(voice.PIT_DRIVE_THROUGH_PHRASE, ttl=15, key="pit", always=True)
            elif notice == "stopped":
                coach.mark_change()
                self.speaker.say(voice.PIT_STOPPED_PHRASE, ttl=10, key="pit", always=True)
            elif notice == "service":
                coach.mark_change()
                coach.set_message("Zostań w boksie – zmieniamy opony, gra przeładuje się na chwilę")
                self.speaker.say(voice.PIT_SERVICE_PHRASE, ttl=10, key="pit", always=True)
                threading.Thread(target=self.service_pit, args=(live, coach, dict(live.pit.request or {})),
                                 daemon=True, name="pit-service").start()
            elif notice == "done":
                result = live.pit.state()["result"]
                coach.set_message("Pit stop: inna mieszanka niż polecenie instruktora" if (result or {}).get("tyres") == "mismatch"
                                  else "Pit stop zrobiony")
                self.speaker.say(voice.pit_done_phrase(result), ttl=15, key="pit", always=True)
        self.queue_car_events(coach, live)

    def read_game_compounds(self, live):
        """Lista mieszanek z gry (aplikacja Lua w CSP) co 2 s; zapamiętana też na następne sesje."""
        now = time.monotonic()
        if now - getattr(live, "compounds_checked", 0) < 2:
            return
        live.compounds_checked = now
        if self.app_files is not None and not self.restarting:
            scenario = (self.active or {}).get("scenario") or {}
            live.setup = self.app_files.read_setup(scenario.get("car")) or live.setup
        try:
            if getattr(self, "game_compounds", None) is None:
                self.game_compounds = GameCompounds()
            found = self.game_compounds.read()
        except (OSError, RuntimeError, ValueError):
            return
        if found and found != live.compounds:
            live.compounds = found
            car = ((self.active or {}).get("scenario") or {}).get("car")
            if car:
                cache = CompoundCache(self.launcher.data_dir)
                for c in found:
                    cache.learn(car, c["index"], c["name"] if c["name"] == c["short"] else f"{c['name']} ({c['short']})")
            log.info("Mieszanki opon z gry: %s", ", ".join(c["short"] for c in found))

    def queue_car_events(self, coach, live):
        events = live.take_events()
        if not events:
            return
        t = round(float((self.latest or {}).get("t") or 0), 2)
        for event in events:
            if event["kind"] == "assist":
                self.speaker.say(voice.assist_phrase(event["assist"], event["action"], event["state"]), ttl=10,
                                 key="assist-" + event["assist"], always=True)
            event.update(t=t, lap_no=coach.tracker.lap_no + 1, stint=coach.stint)
        self.store.queue(f"/api/agent/attempts/{coach.attempt_id}/car-events", {"events": events})

    def record(self):
        reader = ACReader()
        batch = []
        race_done_at = None
        ended = ""          # dlaczego jazda kończy się sama: meta wyścigu, koniec czasu albo decyzja kursanta
        scenario = (self.active or {}).get("scenario") or {}
        # Wyścig kończą okrążenia, a sesję grupową instruktor; w pozostałych obowiązuje czas ze scenariusza.
        alone = scenario.get("mode") != "multiplayer"
        ride_clock = RideClock(scenario["duration"]) if alone and scenario.get("duration") and not scenario.get("race_laps") else None
        asked_at = 0.0
        car_error_logged = conditions_noted = False
        contacts = ContactFilter()
        events = None
        if os.name == "nt":
            try:
                from .events import EventsChannel
                events = EventsChannel()
            except (OSError, RuntimeError) as exc:
                log.debug("Kanał kontaktów niedostępny: %s", exc)
        period = 1 / SAMPLE_HZ
        deadline = time.perf_counter()
        try:
            while not self.record_stop.is_set():
                sample, self.game = reader.read()
                coach = self.coach
                if coach and reader.graphics is not None and (sample or self.game == "paused"):
                    coach.process(from_memory(reader.physics, reader.graphics, reader.segment, reader.lap_offset))
                    try:
                        self.tick_car(reader, coach)
                    except Exception:
                        # Sterowanie autem nie może przerwać nagrania jazdy (log raz, nie 100 razy na sekundę).
                        if not car_error_logged:
                            log.exception("Sterowanie autem w trakcie jazdy: błąd")
                            car_error_logged = True
                    self.queue_laps()
                    incidents = coach.take_incidents()
                    physics = reader.physics
                    if physics is not None:
                        contacts.feed(physics.speed, physics.acceleration[0], physics.acceleration[2], physics.brake, physics.damage)
                    if events is not None:
                        try:
                            # Kontakty z Lua czekają chwilę na ocenę uderzenia (tarki, trawa i żwir odpadają).
                            found = events.read()
                            hit = [e for e in found if e["kind"] in ("contact_car", "contact_wall")]
                            for event in hit:
                                # Gra liczy okrążenia od nowa w każdej sesji i po postoju, a centrala zna kolejne numery ze stanowiska.
                                event.update(lap_no=coach.tracker.lap_no + 1, race_lap=coach.race_count + 1 if coach.racing else None,
                                             at=round(time.time() + self.clock_offset, 2))
                            contacts.add(hit)
                            if coach.race_laps and any(e["kind"] == "jump_start" for e in found):
                                coach.add_race_event("jump_start")
                            coach.note_contacts([e for e in found if e["kind"] == "kerb"])
                            coach.game_penalty = events.penalty() if coach.race_laps else None
                        except (OSError, ValueError, struct.error):
                            events = None
                    hits = contacts.take()
                    coach.note_contacts(hits)
                    incidents += hits
                    self.queue_incidents(coach, incidents)
                    self.follow_race(coach)
                    self.speak_tips(coach)
                    self.speak_targets(coach)
                    if coach.finished:
                        # Wyścig: po przejechaniu zadanej liczby okrążeń chwila na metę, potem koniec sesji.
                        race_done_at = race_done_at or time.monotonic()
                        if time.monotonic() - race_done_at > 5:
                            ended = "Wyścig ukończony"
                            self.speaker.say(voice.FINISH_PHRASE, ttl=10)
                            break
                if not self.restarting:
                    if ride_clock and coach and self.ride_time(ride_clock, reader, coach):
                        ended = "Czas sesji minął"
                        break
                    if self.app_files is not None and time.monotonic() - asked_at > .25:
                        asked_at = time.monotonic()
                        if self.app_files.take_request() == "finish" and alone:
                            ended = "Zakończone przez kursanta"
                            break
                if sample:
                    if not all(math.isfinite(v) for v in sample.values() if isinstance(v, float)):
                        raise RuntimeError("Nieskończone lub niepoprawne wartości telemetrii")
                    self.drove = True
                    if not conditions_noted:
                        conditions_noted = self.note_conditions(reader)
                    self.latest = sample
                    batch.append(sample)
                if len(batch) >= 50:
                    self.upload_later(batch)
                    batch = []
                if self.launcher.process and self.launcher.process.poll() is not None and not self.restarting:
                    break
                if self.store.size() > 256 * 1024 * 1024:
                    raise RuntimeError("Bufor offline osiągnął 256 MiB. Nagranie przerwane; jazda pozostaje lokalna")
                # Stały krok 10 ms liczony od terminu, nie od końca pracy – czas odczytu i trenera
                # nie wydłuża odstępu (wcześniej sleep(.01) po pracy dawał ok. 93 Hz zamiast 100 Hz).
                deadline += period
                delay = deadline - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                elif delay < -5 * period:
                    deadline = time.perf_counter()   # długa przerwa (np. zapis na dysk) – bez nadrabiania serią
        except Exception as exc:
            self.error = str(exc)
            log.exception("Nagranie przerwane")
        finally:
            reader.close()
            if events is not None:
                events.close()
            if batch:
                self.upload_later(batch)
            if not self.record_stop.is_set():
                if self.error:
                    self.finish("interrupted", self.error)
                elif self.drove:
                    self.finish("completed", self.full_time(ended or "Gra zakończona"))
                else:
                    self.finish("interrupted", "Zakończono przed wyjazdem na tor")
                if ended:
                    try:
                        self.launcher.stop()
                    except Exception:
                        log.exception("Konfiguracja wymaga lokalnego przywrócenia po jeździe")
                    self.game = "idle"
                elif self.launcher.process and self.launcher.process.poll() is not None:
                    self.launcher.restore()
                    self.game = "idle"

    def ride_time(self, ride_clock, reader, coach):
        """Czas sesji: zapowiedzi dla kursanta; True, gdy pora zamknąć grę."""
        physics, graphics = reader.physics, reader.graphics
        if physics is None or graphics is None:
            return False
        # W ćwiczeniu odcinka auto wraca przed zakręt i nie mija mety, więc jazdę kończy skończona próba, a nie okrążenie.
        unit = len(coach.drill.reps) if coach.drill else graphics.laps + reader.lap_offset
        stage = ride_clock.update(self.game == "live", physics.speed, unit,
                                  bool(graphics.in_pits) and physics.speed < 1, coach.session_best or coach.pb_ms)
        if stage == "minute":
            coach.set_message("Została ostatnia minuta jazdy")
            self.speaker.say(voice.LAST_MINUTE_PHRASE, ttl=15, always=True)
        elif stage == "over":
            self.time_up = True
            coach.set_message(f"Czas minął. Dokończ {'próbę' if coach.drill else 'okrążenie'}, a sesja zakończy się sama")
            self.speaker.say(voice.DRILL_OVER_PHRASE if coach.drill else voice.TIME_OVER_PHRASE, ttl=15, always=True)
        elif stage == "end":
            self.speaker.say(voice.END_PHRASE, ttl=10, always=True)
            return True
        return False

    def full_time(self, note):
        """Koniec jazdy po upływie czasu (kursant zamknął grę na dokańczanym okrążeniu) to pełna sesja, nie wcześniejszy koniec."""
        return "Czas sesji minął" if self.time_up and note in ("", "Zakończone przez kursanta", "Gra zakończona") else note

    def note_conditions(self, reader):
        """Warunki odczytane z gry: trafiają do próby i na kartę stanowiska. Zwraca False, dopóki gra podaje same zera
        (pierwsza chwila po wczytaniu); gęstość powietrza nigdy nie jest zerem, a temperatura może być."""
        if not getattr(reader.physics, "air_density", 0):
            return False
        try:
            wanted = ((self.active or {}).get("scenario") or {}).get("conditions") or {}
            check = conditions_check(wanted, reader.physics, reader.graphics)
        except (AttributeError, TypeError, ValueError):
            return True
        with self.lock:
            if self.active:
                self.active["config"]["conditions_read"] = check
        if check["issues"]:
            log.warning("Warunki w grze inne niż w scenariuszu: %s", "; ".join(check["issues"]))
        return True

    def upload_later(self, samples):
        with self.lock:
            if self.active:
                self.store.queue(f"/api/agent/attempts/{self.active['attempt_id']}/telemetry", {"chunk_id": uuid.uuid4().hex, "samples": samples})

    def finish(self, status, note):
        with self.lock:
            self.queue_laps()  # okrążenia przed zakończeniem próby, w tej samej kolejce
            self.end_wheel()
            live, self.live_car = self.live_car, None
            if live is not None:
                live.assists.release()
                if self.coach:
                    self.queue_car_events(self.coach, live)
            summary = None
            if self.coach and self.active:
                try:
                    summary = self.coach.ride_summary()
                except Exception:
                    log.exception("Podsumowanie jazdy: błąd")       # przejazd i tak trzeba zakończyć
            self.coach = None
            self.track_map = None
            self.hud.stop()
            self.stop_overlay()
            if self.active:
                self.store.queue(f"/api/agent/attempts/{self.active['attempt_id']}/finish", {"status": status, "config": self.active["config"], "note": note, "summary": summary})
                self.active = None
                self.store.set("active", None)

    def stop_recording(self):
        self.record_stop.set()
        if self.recorder:
            self.recorder.join(timeout=5)
            if self.recorder.is_alive():
                raise RuntimeError("Wątek zapisu nadal pracuje; stan wymaga sprawdzenia")
            self.recorder = None

    def run(self):
        self.store.recover_commands()
        previous = self.store.get("active")
        if previous:
            self.store.queue(f"/api/agent/attempts/{previous['attempt_id']}/finish", {"status": "interrupted", "config": previous["config"], "note": "Agent uruchomiony ponownie; wymagane sprawdzenie gry i konfiguracji"})
            self.store.set("active", None)
        self.catalog = self.launcher.catalog()
        def scan_content():
            try:
                self.content = game_content.scan(self.launcher.game_dir)
            except OSError:
                log.exception("Nie udało się odczytać katalogu treści gry")
            if not game_running():
                packages.recover_game(self.launcher.game_dir)
            self.install_apps()
            try:
                packages.clean_libraries()
                self.check_packages()
            except Exception:
                log.exception("Nie udało się sprawdzić pakietów stanowiska")
        # Skan wszystkich aut i torów trwa chwilę; stanowisko zgłasza się od razu, katalog dochodzi później.
        threading.Thread(target=scan_content, daemon=True, name="content-scan").start()
        if self.overlay.start() and self.open_screen:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{self.overlay_port}/stanowisko")
        threading.Thread(target=self.watch_controllers, daemon=True, name="controllers").start()
        if os.name == "nt":
            self.intercom_on = True
            if self.client is not None:
                self.intercom.connect(self.server_url, self.token)
        while not self.shutdown.is_set():
            cycle_start = time.monotonic()
            if (self.active or self.replay) and hasattr(self.launcher, "keep_borderless"):
                # AC potrafi przywrócić ramkę po wczytaniu sesji albo po Alt+Tab – pilnujemy co sekundę (tanie).
                self.launcher.keep_borderless()
                self.check_focus()
                self.note_csp(self.active is not None and self.game == "live")
            if self.client is None:
                # Czekamy na adres i token z formularza na http://127.0.0.1:31399/stanowisko.
                self.shutdown.wait(1)
                continue
            if self.leaving and (self.future is None or self.future.done()) and (self.leaving == "now" or not self.store.pending()):
                self.drop_connection()
                continue
            try:
                if self.replay:
                    # Grę z odtwarzaniem można też zamknąć na stanowisku.
                    if (self.future is None or self.future.done()) and self.launcher.process.poll() is not None:
                        self.stop_replay()
                elif not self.active and (self.future is None or self.future.done()):
                    self.game = "error" if game_running() else "idle"
                    if self.game == "error":
                        self.error = "Gra działa poza bieżącą próbą agenta; zamknij ją i sprawdź konfigurację"
                hardware = self.hardware.snapshot()
                if self.controllers is not None:
                    hardware["game_controllers"] = self.controllers
                capabilities = ["ac.launch", "ac.multiplayer"]
                if self.launcher.weather.available():
                    capabilities.append("weather.csp")
                if getattr(self.launcher.weather, "rain_available", lambda: False)():
                    capabilities.append("weather.rain")
                if hardware.get("connected"):
                    capabilities.append("hardware.profile")
                if self.can_replay():
                    capabilities.append("replay.csp")
                if self.data_dir and updater.can_update():
                    capabilities.append("agent.update")
                if self.data_dir and hasattr(self.launcher, "game_dir"):
                    capabilities += ["packages", "packages.mods"]
                if self.connection_store is not None:
                    capabilities.append("station.disconnect")
                capabilities.append("car.live")   # ABS/TC i wezwanie do boksu w trakcie jazdy
                coach = self.overlay_state() if self.coach else None
                if coach:
                    coach.pop("layout", None)
                    coach.pop("map", None)
                    coach.pop("rivals", None)
                    coach.pop("pit", None)
                    coach.pop("in_game", None)
                    coach.pop("show_rivals", None)
                beat = {"version": AGENT_VERSION, "build": self.build, "game": self.game,
                    "hardware": hardware, "capabilities": capabilities, "catalog": self.catalog,
                    "active_attempt": self.active["attempt_id"] if self.active else None,
                    "telemetry": self.latest, "coach": coach, "error": self.error, "weather": self.weather_report(),
                    "voice": {**self.speaker.status(), "microphone": intercom.has_microphone()}, "packages": self.packages, "install": self.install}
                if self.replay:
                    beat["replay"] = self.replay
                if self.live_car and self.active:
                    # Tylko w trakcie jazdy: poza nią sygnał życia jest zgodny ze starszą centralą.
                    beat["car_live"] = {**self.live_car.state(), "focus_lost": self.focus_lost,
                                        "pedal_problem": self.pedals.problem,
                                        "conditions": self.active["config"].get("conditions_read")}
                response = self.client.post("/api/agent/heartbeat", json=beat)
                received = time.time()
                if response.status_code == 401:
                    # Token unieważniony (nowy token albo stanowisko usunięte w panelu).
                    if self.connection_error != "token":
                        log.error("Centrala odrzuciła token stanowiska – wpisz aktualny na http://127.0.0.1:%s/stanowisko",
                                  self.overlay_port)
                    self.online, self.connection_error = False, "token"
                    self.shutdown.wait(2)
                    continue
                response.raise_for_status()
                self.online, self.connection_error = True, ""
                reply = response.json()
                if reply.get("server_time"):
                    # Połowa czasu odpowiedzi ≈ opóźnienie w jedną stronę; wygładzanie tłumi skoki sieci.
                    try:
                        rtt = response.elapsed.total_seconds()
                    except (AttributeError, RuntimeError):
                        rtt = 0.0
                    sample = float(reply["server_time"]) - (received - rtt / 2)
                    self.clock_offset = sample if not self.clock_offset else self.clock_offset * .8 + sample * .2
                self.overlay_layout = reply.get("overlay") or {}
                self.rivals = reply.get("rivals") or []
                self.receive_race(reply.get("race"))
                if "max_strength" in reply:
                    self.hardware.set_panel_limit(reply["max_strength"], idle=not self.active and self.game == "idle")
                if self.content and reply.get("content_hash") != self.content["hash"]:
                    self.client.post("/api/agent/content", json=self.content).raise_for_status()
                    log.info("Wysłano katalog treści gry (%d aut, %d torów)", len(self.content["cars"]), len(self.content["tracks"]))
                self.sync_app_files()
                try:
                    self.flush()
                except httpx.HTTPError as exc:
                    # Błąd wysyłki kolejki (np. 500 przy jednej wiadomości) nie może zatrzymać odbioru poleceń –
                    # inaczej stanowisko jest „online”, ale nie wykona np. zatrzymania sesji.
                    log.warning("Kolejka offline: wysyłka nieudana, ponowienie w następnym cyklu (%s)", exc)
                # Przed ponownym uruchomieniem (nowa wersja, biblioteki) nie zaczynamy następnego polecenia.
                if (self.future is None or self.future.done()) and not self.restart:
                    response = self.client.get("/api/agent/commands")
                    response.raise_for_status()
                    for command in response.json():
                        previous = self.store.command(command["id"])
                        if previous:
                            if previous["state"] != "running":
                                self.store.result(command["id"], previous["state"], json.loads(previous["result"]))
                            continue
                        self.future = self.pool.submit(self.execute, command)
                        break
            except (httpx.HTTPError, OSError) as exc:
                self.online, self.connection_error = False, "offline"
                self.sync_app_files()       # nieaktualne miejsce w wyścigu znika także z aplikacji w grze
                log.warning("Centrala niedostępna: %s", exc)
            if self.restart and (self.future is None or self.future.done()) and not self.store.pending():
                return      # wynik aktualizacji jest już w centrali
            # Heartbeat co ok. 1 s (WN-R2): czas pracy cyklu (kolejka, polecenia) wliczony w okres.
            self.shutdown.wait(max(.1, 1 - (time.monotonic() - cycle_start)))

    def close(self):
        self.shutdown.set()
        self.intercom.close()
        if self.screen_client is not None:
            self.screen_client.close()
        self.pool.shutdown(wait=True)
        if self.replay:
            self.stop_replay()
        self.stop_recording()
        try:
            self.launcher.stop()
        except Exception:
            log.exception("Konfiguracja wymaga lokalnego sprawdzenia po zamknięciu agenta")
        self.finish("interrupted", "Agent wyłączony")
        if self.client is not None:
            try:
                self.flush()
            except httpx.HTTPError:
                pass
        self.hardware.close()
        if self.client is not None:
            self.client.close()
        self.hud.stop()
        self.stop_overlay()
        self.overlay.stop()
