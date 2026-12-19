from __future__ import annotations

import configparser
import logging
import os
import re
import shutil
import subprocess
import time
from os import environ
from pathlib import Path

from . import car_settings as car
from .controls_profile import without_clutch
from .csp_weather import CspWeather
from .borderless import VideoFile, make_borderless
from .live_car import ControlsFile, SetupFile
from .shared_memory import ACReader, same_id

GAME_EXTRA_MIN = 30     # zapas zegara gry na menu, pauzy i ostatnie okrążenie


def game_running():
    if os.name != "nt":
        return False
    result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq acs.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10)
    return '"acs.exe"' in result.stdout.lower()


STEAM_APP = "244210"


# Gra sama obcina temperatury powietrza i asfaltu: 45 °C daje 36 °C, a −10 °C daje 0 °C.
TEMP_MAX_C = 36


def conditions_check(requested, physics, graphics):
    """Warunki odczytane z gry i różnice względem scenariusza (puste = zgodne)."""
    actual = {"air_temp": round(float(physics.air_temp), 1), "road_temp": round(float(physics.road_temp), 1),
              "grip": round(float(graphics.grip), 3)}
    issues = []
    for key, label, unit, scale, tolerance in (("air_temp", "temperatura powietrza", "°C", 1, 1.5),
                                               ("road_temp", "temperatura toru", "°C", 1, 1.5), ("grip", "przyczepność", "%", 100, .02)):
        wanted = requested.get(key)
        if wanted is not None and abs(actual[key] - wanted) > tolerance:
            issues.append(f"{label}: w grze {actual[key] * scale:.0f}{unit}, w scenariuszu {wanted * scale:.0f}{unit}")
    return {"actual": actual, "issues": issues}


def steam_env():
    """Środowisko procesu gry. Bez identyfikatora aplikacji acs.exe uruchomiony bezpośrednio zamyka się
    i prosi Steam o ponowny start, a ten otwiera zwykły launcher zamiast przygotowanej sesji."""
    return {**environ, "SteamAppId": STEAM_APP, "SteamGameId": STEAM_APP}


log = logging.getLogger("racecoach-agent")


class Launcher:
    def __init__(self, game_dir, documents, data_dir):
        self.game_dir = Path(game_dir).resolve()
        self.documents = Path(documents).resolve()
        self.data_dir = Path(data_dir)
        self.process = None
        self.backup = self.data_dir / "race.ini.backup"
        self.existed = self.data_dir / "race.ini.existed"
        self.cancel = None
        self.weather = CspWeather(self.game_dir, self.documents, self.data_dir)
        self.weather_active = False
        self.assists = car.AssistsFile(self.documents, self.data_dir)
        # Klawisze ABS/TC dla sterowania z panelu instruktora (None = niedostępne, powód w controls_error).
        self.controls = ControlsFile(self.documents, self.data_dir)
        self.assist_keys, self.controls_error = None, ""
        # Setup z nową mieszanką/paliwem przy automatycznej zmianie opon w boksie.
        self.setup = SetupFile(self.documents, self.data_dir)
        # Gra w oknie bez ramki na cały ekran (nakładki nad grą; pełny ekran wyłączny je przykrywa).
        self.video = VideoFile(self.documents, self.data_dir)
        self.borderless = True
        # Profil sterowania z panelu (stanowisko + kursant) – zapisywany do controls.ini przed grą.
        self.controls_profile = None

    def weather_presets(self):
        folder = self.game_dir / "content/weather"
        return sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []

    def catalog(self):
        result = []
        cars = self.game_dir / "content/cars"
        tracks = self.game_dir / "content/tracks"
        if cars.exists():
            result.extend("car:" + p.name for p in cars.iterdir() if p.is_dir())
        if tracks.exists():
            for track in tracks.iterdir():
                if not track.is_dir():
                    continue
                if (track / "data").exists() or (track / "data.acd").exists():
                    result.append(f"track:{track.name}:")
                for layout in track.iterdir():
                    if layout.is_dir() and ((layout / "data").exists() or (layout / "data.acd").exists()):
                        result.append(f"track:{track.name}:{layout.name}")
        result.extend("weather:" + name for name in self.weather_presets())
        return result

    def prepare(self, scenario):
        if os.name != "nt":
            raise RuntimeError("Uruchamianie Assetto Corsa wymaga Windows")
        if game_running():
            raise RuntimeError("Zamknij bieżące Assetto Corsa przed przygotowaniem sesji")
        for key in ("track_id", "layout", "car"):
            value = scenario[key]
            if (not value and key != "layout") or not re.fullmatch(r"[A-Za-z0-9_.-]*", value) or value in (".", ".."):
                raise RuntimeError("Niepoprawny identyfikator zawartości")
        required = {f"track:{scenario['track_id']}:{scenario['layout']}", "car:" + scenario["car"]}
        if not required.issubset(self.catalog()):
            raise RuntimeError("Na stanowisku brakuje wskazanego auta lub toru")
        if not (self.game_dir / "acs.exe").is_file():
            raise RuntimeError("Brak acs.exe w folderze gry")
        weather = scenario["conditions"]["weather"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", weather) or weather in (".", "..") or not (self.game_dir / "content/weather" / weather).is_dir():
            raise RuntimeError("Brak wskazanego pakietu pogody w lokalnej instalacji gry")
        hour, minute = map(int, scenario["conditions"]["time"].split(":"))
        if not 8 * 60 <= hour * 60 + minute <= 18 * 60:
            raise RuntimeError("Podstawowy adapter obsługuje godziny 08:00–18:00; pozostałe wymagają adaptera CSP")
        live_weather = scenario["mode"] != "multiplayer" and self.weather.available()
        # W sesji grupowej deszcz przychodzi z AssettoServer przez CSP; lokalnego kontrolera nie instalujemy.
        server_weather = scenario["mode"] == "multiplayer" and bool((scenario.get("connection") or {}).get("csp_weather"))
        if scenario["conditions"].get("rain", 0) and self.weather.available() and not self.weather.rain_available():
            raise RuntimeError("Gra na tym stanowisku nie pokazuje deszczu: zainstalowany Custom Shaders Patch nie ma modułu RainFX. "
                               "Wybierz scenariusz bez deszczu albo inne stanowisko")
        if scenario["conditions"].get("rain", 0) and not live_weather:
            if scenario["mode"] == "multiplayer" and not server_weather:
                raise RuntimeError("Deszcz w sesji grupowej wymaga AssettoServer z CSP WeatherFX na komputerze centrali; nie zostanie uruchomiony jako suchy")
            if not self.weather.available():
                raise RuntimeError("Deszcz wymaga Custom Shaders Patch z włączonym WeatherFX (folder extension w grze); nie zostanie uruchomiony jako suchy")
        if self.backup.exists() or self.existed.exists() or self.weather.pending_restore() or self.assists.pending_restore() or self.controls.pending_restore() or self.setup.pending_restore() or self.video.pending_restore():
            # Agent został przerwany w trakcie jazdy (awaria, zanik zasilania). Gra jest zamknięta, więc oryginały wracają teraz.
            self.restore()
        if scenario["mode"] == "multiplayer" and not scenario.get("connection"):
            raise RuntimeError("Brak konfiguracji serwera sesji grupowej")
        return {"verified": True, "contents": sorted(required), "simulated": False, "weather_control": live_weather}

    def choose_skin(self, car, preferred=""):
        """Stałe malowanie: pusty SKIN w race.ini sprawia, że AC losuje malowanie przy każdym starcie."""
        folder = self.game_dir / "content/cars" / car / "skins"
        names = sorted((p.name for p in folder.iterdir() if p.is_dir()), key=str.lower) if folder.is_dir() else []
        if preferred and preferred in names:
            return preferred
        return names[0] if names else ""

    def make_config(self, scenario, driver_name):
        config = configparser.ConfigParser(interpolation=None)
        config.optionxform = str
        race_file = self.documents / "cfg/race.ini"
        if race_file.exists():
            config.read(race_file, encoding="utf-8-sig")
        previous_skin = config.get("RACE", "SKIN", fallback="") if config.get("RACE", "MODEL", fallback="") == scenario["car"] else ""
        skin = self.choose_skin(scenario["car"], scenario.get("skin") or previous_skin)
        for name in list(config):
            if name.startswith(("SESSION_", "CAR_", "CONDITION_")) or name in ("REPLAY", "BENCHMARK", "REMOTE", "RESTART", "GHOST_CAR"):
                config.remove_section(name)
        config["HEADER"] = {"VERSION": "2"}
        config["RACE"] = {"TRACK": scenario["track_id"], "CONFIG_TRACK": scenario["layout"], "MODEL": scenario["car"],
                          "MODEL_CONFIG": "", "SKIN": skin, "CARS": "1", "AI_LEVEL": "100", "PENALTIES": "1", "DRIFT_MODE": "0"}
        config["CAR_0"] = {"MODEL": "-", "SKIN": skin, "DRIVER_NAME": driver_name, "NATIONALITY": "Poland"}
        # Sesję kończy agent (RideClock: sama jazda i dokończone okrążenie); zegar gry z zapasem nie może jej uciąć wcześniej.
        config["SESSION_0"] = {"NAME": "RaceCoach Practice", "TYPE": "1", "DURATION_MINUTES": str(scenario["duration"] + GAME_EXTRA_MIN),
                               "SPAWN_SET": "PIT"}
        conditions = scenario["conditions"]
        hour, minute = map(int, conditions["time"].split(":"))
        config["LIGHTING"] = {"SUN_ANGLE": str((hour + minute / 60 - 13) * 16), "TIME_MULT": "1", "CLOUD_SPEED": "0.2"}
        config["TEMPERATURE"] = {"AMBIENT": str(min(conditions["air_temp"], TEMP_MAX_C)), "ROAD": str(min(conditions["road_temp"], TEMP_MAX_C))}
        config["WEATHER"] = {"NAME": conditions["weather"]}
        config["WIND"] = {"SPEED_KMH_MIN": "0", "SPEED_KMH_MAX": "0", "DIRECTION_DEG": "0"}
        config["DYNAMIC_TRACK"] = {"SESSION_START": str(conditions["grip"] * 100), "RANDOMNESS": "0", "LAP_GAIN": "0", "SESSION_TRANSFER": "100"}
        config["REMOTE"] = {"ACTIVE": "0"}
        if scenario["mode"] == "multiplayer":
            connection = scenario["connection"]
            config["REMOTE"] = {"ACTIVE": "1", "SERVER_IP": connection["host"], "SERVER_PORT": str(connection["port"]),
                                "SERVER_HTTP_PORT": str(connection["http_port"]), "PASSWORD": connection.get("password", ""),
                                "REQUESTED_CAR": scenario["car"], "NAME": driver_name}
            if connection.get("csp_weather"):
                # Jak Content Manager: CSP zgłasza te funkcje serwerowi, a AssettoServer z pogodą WeatherFX
                # odrzuca grę, która ich nie zgłosi. Na końcu listy jest numer wersji CSP.
                config["REMOTE"]["__FEATURES"] = ",".join(filter(None, ("WEATHERFX_V1", self.csp_build())))
        return config

    def csp_build(self):
        """Numer wersji zainstalowanego CSP albo pusty tekst."""
        manifest = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            manifest.read(self.game_dir / "extension/config/data_manifest.ini", encoding="utf-8-sig")
        except (configparser.Error, OSError, UnicodeDecodeError):
            return ""
        return manifest.get("VERSION", "SHADERS_PATCH_BUILD", fallback="").strip()

    def start(self, scenario, driver_name="Kursant RaceCoach"):
        self.prepare(scenario)
        config = self.make_config(scenario, driver_name)
        race_file = self.documents / "cfg/race.ini"
        race_file.parent.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if race_file.exists():
            shutil.copy2(race_file, self.backup)
        else:
            self.existed.write_text("new", encoding="utf-8")
        self.weather_active = False
        try:
            if scenario["mode"] != "multiplayer" and self.weather.available():
                self.weather.enable(scenario["conditions"])
                self.weather_active = True
            # Asysty i tempo zużycia także w sesji grupowej: serwer tylko pozwala/zabrania, włącza je klient.
            if self.controls_profile and self.controls_profile.get("sections"):
                absent = self.controls.write_profile(self.controls_profile)
                if absent:
                    log.warning("Sterowanie: nie podłączono urządzeń z profilu: %s", ", ".join(absent))
            extra = {"IDEAL_LINE": "0"} if scenario.get("replay") else {}
            if self.controls.path.exists() and without_clutch(self.controls.path.read_text(encoding="utf-8-sig", errors="replace")):
                # Bez sprzęgła silnik jest po wbiciu biegu na sztywno połączony ze stojącymi kołami i nie reaguje na gaz.
                extra["AUTO_CLUTCH"] = "1"
            self.assists.apply(scenario.get("car_settings"), extra)
            # Brak klawiszy ABS/TC nie blokuje jazdy – tylko sterowania asystami z panelu.
            try:
                self.assist_keys, self.controls_error = self.controls.prepare(), ""
            except (OSError, RuntimeError) as exc:
                self.assist_keys, self.controls_error = None, str(exc)
            if self.borderless:
                self.video.apply()
            temporary = race_file.with_suffix(".racecoach.tmp")
            with temporary.open("w", encoding="utf-8") as f:
                # AC czyta "KLUCZ=wartość"; spacje wokół "=" trafiają do wartości (TRACK NOT FOUND).
                config.write(f, space_around_delimiters=False)
            temporary.replace(race_file)
            self.process = subprocess.Popen([str(self.game_dir / "acs.exe")], cwd=self.game_dir, env=steam_env())
        except Exception:
            self.restore()
            raise
        reader = ACReader()
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if self.cancel is not None and self.cancel.is_set():
                    raise RuntimeError("Uruchamianie anulowane przy wyłączeniu agenta")
                if self.process.poll() is not None:
                    raise RuntimeError("Gra zakończyła się przed potwierdzeniem sesji. Sprawdź Steam i logi AC")
                self.keep_borderless()
                try:
                    actual = reader.identity()
                    if all(same_id(actual[k], scenario[k]) for k in ("track_id", "layout", "car")):
                        assists = self.documents / "cfg/assists.ini"
                        import hashlib
                        actual["assists_file_sha256"] = hashlib.sha256(assists.read_bytes()).hexdigest() if assists.exists() else None
                        actual["conditions_requested"] = scenario["conditions"]
                        actual["conditions_confirmation"] = "configuration_only"
                        actual["weather_control"] = False
                        if scenario["mode"] == "multiplayer" and (scenario.get("connection") or {}).get("csp_weather"):
                            actual["conditions_confirmation"] = "server_csp"
                        if self.weather_active:
                            report = self.weather.confirm_start()
                            rain = scenario["conditions"].get("rain", 0)
                            if report is None:
                                if rain:
                                    raise RuntimeError("Kontroler pogody RaceCoach nie uruchomił się w grze; sprawdź, czy CSP WeatherFX jest włączony")
                            else:
                                # "verified" tylko wtedy, gdy gra (ac.getSim) raportuje warunki startowe (audyt A02).
                                actual["conditions_confirmation"] = {"applied": "verified", "uncertain": "uncertain"}.get(report["state"], "unverified")
                                actual["weather_control"] = True
                                actual["weather_applied"] = report["sim"]
                                actual["weather_rain_fx"] = report["rain_fx"]
                                if report["reason"]:
                                    actual["weather_note"] = report["reason"]
                                if rain and report["state"] == "failed":
                                    raise RuntimeError("Gra nie przyjęła deszczu startowego: " + report["reason"])
                        if scenario.get("car_settings"):
                            actual.update(self.confirm_car(reader, scenario["car_settings"]))
                        return actual
                except OSError:
                    pass
                time.sleep(.5)
            raise RuntimeError("Gra nie potwierdziła żądanej sesji w ciągu 90 sekund")
        finally:
            reader.close()

    def relaunch(self, scenario, driver_name, setup_values, timeout=120, pause=.5):
        """Przeładowanie gry w trakcie próby (zmiana opon w boksie): ten sam scenariusz i konfiguracja,
        do tego setup z nową mieszanką/paliwem. Auto startuje w boksie (SPAWN_SET=PIT, w sieci – boks serwera).
        Kopie race.ini, assists.ini, controls.ini i pogody zostają z pierwszego startu; restore() je przywraca."""
        old = self.process
        frozen = self._packet()
        if old is not None and old.poll() is None:
            old.terminate()
            try:
                old.wait(timeout=8)
            except subprocess.TimeoutExpired:
                old.kill()
                old.wait(timeout=5)
        path = self.setup.write(scenario["car"], setup_values)
        config = self.make_config(scenario, driver_name)
        config["CAR_0"].update(self.setup.race_keys(scenario["car"]))
        race_file = self.documents / "cfg/race.ini"
        temporary = race_file.with_suffix(".racecoach.tmp")
        with temporary.open("w", encoding="utf-8") as f:
            config.write(f, space_around_delimiters=False)
        temporary.replace(race_file)
        self.process = subprocess.Popen([str(self.game_dir / "acs.exe")], cwd=self.game_dir, env=steam_env())
        reader = ACReader()
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if self.cancel is not None and self.cancel.is_set():
                    raise RuntimeError("Przeładowanie anulowane przy wyłączeniu agenta")
                if self.process.poll() is not None:
                    raise RuntimeError("Gra zakończyła się podczas przeładowania w boksie")
                self.keep_borderless()
                try:
                    # Pamięć gry trwa po zamknięciu procesu (agent ma ją otwartą) – czekamy na nowe pakiety
                    # i stan „jazda”, żeby nie odczytać starej mieszanki.
                    actual = reader.identity()
                    physics, graphics = reader.maps[0].read(), reader.maps[1].read()
                    fresh = frozen is None or physics.packet_id != frozen
                    if fresh and graphics.status == 2 and all(same_id(actual[k], scenario[k]) for k in ("track_id", "layout", "car")):
                        state = reader.car_state()
                        if state.get("tyre_compound"):
                            return {**state, "setup": str(path)}
                except OSError:
                    pass
                time.sleep(pause)
            raise RuntimeError("Gra nie wczytała się ponownie w ciągu 2 minut")
        finally:
            reader.close()

    def keep_borderless(self):
        """Okno gry bez ramki na cały monitor (wołane w trakcie uruchamiania i co kilka sekund w jeździe)."""
        process = self.process
        pid = getattr(process, "pid", None)
        if self.borderless and pid and process.poll() is None:
            try:
                return make_borderless(pid)
            except Exception:   # tryb okna nie może przerwać uruchamiania ani jazdy
                return False
        return False

    def _packet(self):
        """Numer pakietu fizyki w chwili przed przeładowaniem (None, gdy pamięci gry nie ma)."""
        reader = ACReader()
        try:
            reader.connect()
            return reader.maps[0].read().packet_id
        except OSError:
            return None
        finally:
            reader.close()

    def confirm_car(self, reader, settings, attempts=10, pause=.5):
        """Odczyt ustawień auta z gry; mieszanka opon pojawia się w pamięci chwilę po wczytaniu auta."""
        applied, result = {}, {"state": "unverified", "issues": [], "unchecked": []}
        for attempt in range(attempts):
            try:
                applied = reader.car_state()
            except OSError:
                applied = {}
            result = car.check(settings, applied)
            if result["state"] != "unverified":
                break
            if attempt < attempts - 1:
                time.sleep(pause)
        return {"car_settings_requested": settings, "car_applied": applied, "car_confirmation": result}

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None
        self.restore()

    def restore(self):
        if game_running():
            raise RuntimeError("Zamknij grę przed przywróceniem konfiguracji")
        self.weather.restore()
        self.weather_active = False
        self.assists.restore()
        self.controls.restore()
        self.setup.restore()
        self.video.restore()
        self.assist_keys = None
        race_file = self.documents / "cfg/race.ini"
        if self.backup.exists():
            shutil.copy2(self.backup, race_file)
            self.backup.unlink()
        elif self.existed.exists() and race_file.exists():
            race_file.unlink()
        self.existed.unlink(missing_ok=True)
