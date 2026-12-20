"""A dedicated AC server folder is explicitly configured by the operator.

No shell commands are accepted from the panel. Two server programs are supported:

* the original Kunos ``acServer.exe`` - dry sessions only; the race start signal goes over its UDP plugin port;
* AssettoServer (``AssettoServer.exe``) - CSP WeatherFX weather, so a group session can start
  in the rain and the instructor can change rain, wetness and water while people drive.
  RaceCoach talks to it over its Source RCON port with the ``setrain`` admin command.

Runtime weather for Kunos servers still uses the separate bridge contract; an unconfigured
bridge fails explicitly instead of reporting success.
"""
from __future__ import annotations

import configparser
import json
import logging
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

KUNOS, ASSETTOSERVER = "kunos", "assettoserver"
DEFAULT_RCON_PORT = 9610

# AssettoServer.Shared.Weather.WeatherFxType (numeric ids used in GRAPHICS=..._type=<id>).
FX_TYPES = {"LightDrizzle": 3, "Drizzle": 4, "HeavyDrizzle": 5, "LightRain": 6, "Rain": 7, "HeavyRain": 8,
            "Clear": 15, "FewClouds": 16, "ScatteredClouds": 17, "BrokenClouds": 18, "OvercastClouds": 19,
            "Fog": 20, "Mist": 21}


def fx_weather_type(weather, rain):
    """Typ pogody WeatherFX dla pakietu nieba z gry i deszczu ze scenariusza.

    Typ ustala chmury i obraz nieba; dokładną intensywność deszczu ustawia potem ``setrain``.
    """
    if rain > 0:
        if rain < .15:
            return FX_TYPES["Drizzle"]
        if rain < .45:
            return FX_TYPES["LightRain"]
        if rain < .8:
            return FX_TYPES["Rain"]
        return FX_TYPES["HeavyRain"]
    name = weather.lower()
    for keys, fx in ((("heavy_fog",), "Fog"), (("fog",), "Mist"), (("heavy_clouds", "overcast"), "OvercastClouds"),
                     (("mid_clouds", "broken"), "BrokenClouds"), (("light_clouds", "scattered"), "ScatteredClouds"),
                     (("mid_clear", "few_clouds"), "FewClouds")):
        if any(k in name for k in keys):
            return FX_TYPES[fx]
    return FX_TYPES["Clear"]


def start_rain(conditions):
    """Warunki startowe deszczu - te same co na stanowisku (agent csp_weather.start_conditions)."""
    rain = max(0.0, min(1.0, float(conditions.get("rain", 0) or 0)))
    wetness = conditions.get("wetness")
    water = conditions.get("water")
    return {"rain": rain,
            "wetness": min(1.0, rain * 4) if wetness is None else float(wetness),
            "water": rain if water is None else float(water)}


# ABS_ALLOWED / TC_ALLOWED w server_cfg.ini: 0 = zabronione, 1 = fabrycznie (jak w aucie), 2 = wymuszone.
ASSIST_ALLOWED = {"off": "0", "factory": "1", "on": "2"}


def server_car_settings(settings):
    """Klucze [SERVER] dla ustawień auta ze scenariusza (zapis jak w presetach serwera Content Managera).

    Tempo zużycia opon, paliwa i uszkodzeń w procentach (100 = normalnie). Asysty na serwerze są tylko
    dozwolone albo zabronione; to, czy kursant je włączy, ustawia agent w ``assists.ini`` stanowiska.
    Brak ``LEGAL_TYRES`` = wszystkie mieszanki dozwolone.
    """
    values = {"TYRE_WEAR_RATE": str(settings["tyre_wear"]), "FUEL_RATE": str(settings["fuel_rate"]),
              "DAMAGE_MULTIPLIER": str(settings["damage"]),
              "ABS_ALLOWED": ASSIST_ALLOWED[settings["abs"]], "TC_ALLOWED": ASSIST_ALLOWED[settings["tc"]],
              "STABILITY_ALLOWED": "1" if settings["stability"] else "0",
              # Zawsze dozwolone: stanowisko bez pedału sprzęgła nie ruszy bez niego. Wyłącza je agent w assists.ini.
              "AUTOCLUTCH_ALLOWED": "1",
              "TYRE_BLANKETS_ALLOWED": "1" if settings["tyre_blankets"] else "0"}
    if settings.get("tyres"):
        values["LEGAL_TYRES"] = settings["tyres"]
    return values


# Kierowca bez ustawień auta nie może być ograniczany przez ustawienia innych (serwer tylko dopuszcza).
PERMISSIVE = {"tyres": "", "abs": "factory", "tc": "factory", "stability": 100, "auto_clutch": True, "tyre_blankets": True}


def merge_car_settings(per_driver):
    """Jedna konfiguracja serwera dla kierowców z własnymi ustawieniami auta.

    Serwer zabrania albo wymusza asystę tylko wtedy, gdy wszyscy mają ją tak samo; przy różnych
    ustawieniach dopuszcza ją (1 = fabrycznie), a każde stanowisko włącza/wyłącza ją w ``assists.ini``.
    ``LEGAL_TYRES`` to suma mieszanek kierowców (brak wymogu u kogokolwiek = wszystkie dozwolone).
    Tempo zużycia i uszkodzenia są wspólne – centrala odrzuca sesję z różnymi wartościami wcześniej.
    """
    chosen = [s for s in per_driver if s]
    if not chosen:
        return None
    entries = [s if s else {**chosen[0], **PERMISSIVE} for s in per_driver]

    def level(key):
        states = {e[key] for e in entries}
        return states.pop() if len(states) == 1 else "factory"
    tyres = {e["tyres"] for e in entries}
    return {"tyres": "" if "" in tyres else ";".join(sorted(tyres)),
            "tyre_wear": chosen[0]["tyre_wear"], "fuel_rate": chosen[0]["fuel_rate"], "damage": chosen[0]["damage"],
            "abs": level("abs"), "tc": level("tc"), "stability": max(e["stability"] for e in entries),
            "auto_clutch": any(e["auto_clutch"] for e in entries),
            "tyre_blankets": any(e["tyre_blankets"] for e in entries)}


def set_yaml_keys(text, values):
    """Ustawia klucze najwyższego poziomu w extra_cfg.yml, zachowując resztę pliku i komentarze."""
    lines = text.splitlines()
    for key, value in values.items():
        pattern = re.compile(rf"^{re.escape(key)}\s*:")
        for i, line in enumerate(lines):
            if pattern.match(line):
                lines[i] = f"{key}: {value}"
                break
        else:
            lines.append(f"{key}: {value}")
    return "\n".join(lines) + "\n"


def script_section(name, url, index):
    """Sekcja csp_extra_options.ini z online-skryptem CSP pobieranym przez stanowiska z centrali."""
    return f"\n[SCRIPT_{index}-racecoach_{name}]\nSCRIPT = '{url}'\n"


def collision_script_section(url):
    return script_section("no_collisions", url, 90)


class RconError(RuntimeError):
    pass


class Rcon:
    """Minimalny klient Source RCON (AssettoServer: RconPort w extra_cfg.yml, hasło = ADMIN_PASSWORD)."""
    AUTH, EXEC, AUTH_RESPONSE = 3, 2, 2

    def __init__(self, host, port, password, timeout=3.0):
        self.host, self.port, self.password, self.timeout = host, port, password, timeout

    @staticmethod
    def _packet(request_id, kind, body):
        payload = struct.pack("<ii", request_id, kind) + body.encode("ascii") + b"\x00\x00"
        return struct.pack("<i", len(payload)) + payload

    @staticmethod
    def _read_exact(sock, size):
        data = b""
        while len(data) < size:
            chunk = sock.recv(size - len(data))
            if not chunk:
                raise RconError("Serwer zamknął połączenie RCON")
            data += chunk
        return data

    def _read(self, sock):
        (size,) = struct.unpack("<i", self._read_exact(sock, 4))
        if not 8 <= size <= 65536:
            raise RconError("Niepoprawna odpowiedź RCON")
        data = self._read_exact(sock, size)
        request_id, kind = struct.unpack("<ii", data[:8])
        return request_id, kind, data[8:].split(b"\x00", 1)[0].decode("ascii", "replace")

    def command(self, command):
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.sendall(self._packet(1, self.AUTH, self.password))
            request_id, kind, _ = self._read(sock)
            if kind != self.AUTH_RESPONSE or request_id != 1:
                raise RconError("Serwer odrzucił hasło RCON (ADMIN_PASSWORD)")
            sock.sendall(self._packet(2, self.EXEC, command))
            while True:
                request_id, _, body = self._read(sock)
                if request_id == 2:
                    return body


class AdoptedProcess:
    """Serwer AC uruchomiony przed awarią centrali; ma tylko te metody procesu, których używa ServerManager."""

    def __init__(self, kernel, handle):
        self.kernel, self.handle = kernel, handle

    @classmethod
    def find(cls, pid, binary):
        """Działający proces o tym numerze i z tym plikiem programu albo None (numer mógł dostać inny program)."""
        if os.name != "nt" or not pid:
            return None
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        handle = kernel.OpenProcess(0x100000 | 0x1000 | 0x1, False, pid)   # SYNCHRONIZE, QUERY_LIMITED_INFORMATION, TERMINATE
        if not handle:
            return None
        process, name, size = cls(kernel, handle), ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        known = kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
        if not known or process.poll() is not None or os.path.normcase(name.value) != os.path.normcase(str(binary)):
            kernel.CloseHandle(handle)
            return None
        return process

    def poll(self):
        return 0 if self.kernel.WaitForSingleObject(self.handle, 0) == 0 else None

    def terminate(self):
        self.kernel.TerminateProcess(self.handle, 1)

    kill = terminate

    def wait(self, timeout):
        if self.kernel.WaitForSingleObject(self.handle, int(timeout * 1000)) != 0:
            raise subprocess.TimeoutExpired("acServer", timeout)


class KunosPlugin:
    """Port wtyczek UDP acServer.exe: przejście z rozgrzewki do wyścigu na sygnał instruktora.

    AssettoServer nie ma polecenia zmiany sesji w RCON, ale udostępnia ten sam port po EnableLegacyPluginInterface.
    """
    NEW_SESSION, SESSION_INFO, GET_SESSION_INFO, NEXT_SESSION = 50, 59, 204, 207   # ACSP_*

    def __init__(self, port=0, server_port=None):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", port))
        self.port = self.socket.getsockname()[1]
        if server_port is None:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(("127.0.0.1", 0))
                server_port = probe.getsockname()[1]
        self.server_port = server_port

    def _drain(self):
        self.socket.setblocking(False)
        try:
            while True:   # zdarzenia z rozgrzewki (wejścia kierowców, okrążenia) czekają w buforze
                self.socket.recv(2048)
        except OSError:
            pass

    def _wait_index(self, reached, timeout):
        """Numer bieżącej sesji serwera (0 = rozgrzewka), gdy spełni warunek ``reached``; inaczej None."""
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            self.socket.settimeout(min(left, .3))
            try:
                data = self.socket.recv(2048)
            except OSError:
                # AssettoServer 0.0.54 po zmianie sesji nie wysyła zdarzenia (błąd numeracji), więc pytamy o bieżącą (-1).
                self.socket.sendto(struct.pack("<Bh", self.GET_SESSION_INFO, -1), ("127.0.0.1", self.server_port))
                continue
            if len(data) > 3 and data[0] in (self.NEW_SESSION, self.SESSION_INFO) and reached(data[3]):
                return data[3]
        return None

    def next_session(self, timeout=3.0, target=1):
        """Przechodzi do sesji o numerze ``target``. Po kwalifikacjach serwer zmienia sesję także sam, więc najpierw pytamy,
        gdzie jest: drugie polecenie zakończyłoby trwający wyścig."""
        self._drain()
        current = 0
        if target > 1:
            self.socket.sendto(struct.pack("<Bh", self.GET_SESSION_INFO, -1), ("127.0.0.1", self.server_port))
            current = self._wait_index(lambda n: True, timeout)
            if current is None:
                raise RuntimeError("Serwer AC nie odpowiada. Spróbuj ponownie za chwilę")
        while current < target:
            self.socket.sendto(bytes([self.NEXT_SESSION]), ("127.0.0.1", self.server_port))
            current = self._wait_index(lambda n, before=current: n > before, timeout)
            if current is None:
                raise RuntimeError("Serwer AC nie potwierdził zmiany sesji")
        return "OK"

    def close(self):
        self.socket.close()


def check_ports(tcp, udp):
    """Zajęty port = działa już inny serwer AC; nowy zakończyłby się błędem widocznym tylko w server.log."""
    for kind, port in [(socket.SOCK_STREAM, p) for p in tcp] + [(socket.SOCK_DGRAM, p) for p in udp]:
        with socket.socket(socket.AF_INET, kind) as probe:
            if os.name != "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("", port))
            except OSError:
                raise RuntimeError(f"Port {port} jest zajęty – na komputerze centrali działa już inny serwer AC albo program. "
                                   "Zamknij go i spróbuj ponownie") from None


class ServerManager:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.state_file = self.data_dir / "server-backups" / "active.json"
        self.plugin = None
        self.process = None
        self.log = None
        self.run_id = None
        self.lock = threading.Lock()
        self.backups = []
        self.rcon = None
        self.rain = None
        self.rain_thread = None
        self.rain_generation = 0
        self.rain_status = None
        # Wywoływane przy każdej zmianie stanu deszczu: listener(change_id, stan, szczegóły).
        self.listener = None
        # Serwer włączony w panelu (group_server.py) zamiast ustawień środowiska z START-Admin.bat.
        self.options = {}

    def option(self, name):
        return self.options.get(name) or os.getenv(name) or ""

    @property
    def configured(self):
        return all(self.option("RACECOACH_SERVER_" + key) for key in ("DIR", "EXECUTABLE", "HOST"))

    @property
    def kind(self):
        """Rodzaj serwera: RACECOACH_SERVER_KIND albo nazwa pliku wykonywalnego (AssettoServer.exe)."""
        explicit = self.option("RACECOACH_SERVER_KIND").strip().lower()
        if explicit in (KUNOS, ASSETTOSERVER):
            return explicit
        return ASSETTOSERVER if Path(self.option("RACECOACH_SERVER_EXECUTABLE")).name.lower().startswith("assettoserver") else KUNOS

    @property
    def rain_supported(self):
        return self.configured and self.kind == ASSETTOSERVER

    @property
    def live_weather(self):
        """Czy w sesji grupowej można zmieniać pogodę podczas jazdy."""
        return self.rain_supported or bool(os.getenv("RACECOACH_WEATHER_BRIDGE") and os.getenv("RACECOACH_WEATHER_TOKEN"))

    @property
    def rcon_port(self):
        return int(os.getenv("RACECOACH_SERVER_RCON_PORT", str(DEFAULT_RCON_PORT)))

    def start(self, run_id, scenario, participants):
        with self.lock:
            if not self.configured:
                raise RuntimeError("Serwer gry nie jest włączony. Włącz go w Stanowiska → Pakiety i serwer")
            if self.process and self.process.poll() is None:
                raise RuntimeError("Zarządzany serwer AC jest już zajęty")
            folder = Path(self.option("RACECOACH_SERVER_DIR")).resolve()
            binary = Path(self.option("RACECOACH_SERVER_EXECUTABLE")).resolve()
            if not binary.is_file() or not (folder / "cfg").is_dir():
                raise RuntimeError("Niepoprawna instalacja dedykowanego serwera AC")
            kind = self.kind
            cfg_path, entry_path, extra_path = folder / "cfg/server_cfg.ini", folder / "cfg/entry_list.ini", folder / "cfg/extra_cfg.yml"
            csp_path = folder / "cfg/csp_extra_options.ini"
            if not cfg_path.exists():
                raise RuntimeError("Brak bazowego cfg/server_cfg.ini; przygotuj oddzielną instalację serwera")
            config = configparser.ConfigParser(interpolation=None)
            config.optionxform = str
            config.read(cfg_path, encoding="utf-8-sig")
            if "SERVER" not in config:
                raise RuntimeError("Brak sekcji SERVER w konfiguracji")
            port = int(os.getenv("RACECOACH_SERVER_PORT", "9600"))
            server = config["SERVER"]
            http_port = int(server.get("HTTP_PORT", "8081"))
            check_ports((port, http_port), (port,))
            server.update({"NAME": "RaceCoach Training", "TRACK": scenario["track_id"], "CONFIG_TRACK": scenario["layout"],
                           "CARS": scenario["car"], "MAX_CLIENTS": str(len(participants)), "PICKUP_MODE_ENABLED": "1",
                           "REGISTER_TO_LOBBY": "0", "UDP_PORT": str(port), "TCP_PORT": str(port)})
            for name in list(config.sections()):
                if name in ("PRACTICE", "QUALIFY", "RACE", "BOOK", "DYNAMIC_TRACK") or name.startswith("WEATHER_"):
                    config.remove_section(name)
            if scenario.get("race_laps"):
                # Wyścig zawsze poprzedza rozgrzewka: acServer nie wpuszcza nikogo do serwera z samą sesją wyścigu
                # (IS_OPEN=2), a gry wczytują się różnie długo. Trwa, aż instruktor da sygnał (race_start) – wtedy AC
                # ustawia auta na polach i zapala światła. Długi limit, żeby serwer nie przeszedł sam do wyścigu (agent
                # i tak rozpozna start po zmianie sesji). IS_OPEN=1: powrót do wyścigu po przeładowaniu gry w boksie.
                config["PRACTICE"] = {"NAME": "Rozgrzewka", "TIME": "600", "IS_OPEN": "1"}
                if scenario.get("qualify_min"):
                    # Po tym czasie serwer sam przechodzi do wyścigu; kolejność na polach ustala gra z kwalifikacji.
                    config["QUALIFY"] = {"NAME": "Kwalifikacje", "TIME": str(scenario["qualify_min"]), "IS_OPEN": "1"}
                # 2 = auta nie są blokowane na polach, więc start przed sygnałem jest możliwy (gra sama karze go przejazdem przez
                # aleję, a system proponuje karę czasową instruktorowi).
                server["START_RULE"] = "2"
                # Od sygnału do świateł mija ok. 20 s na obu serwerach: acServer dolicza własne 10 s, AssettoServer nie.
                wait = "20" if self.kind == ASSETTOSERVER else "10"
                config["RACE"] = {"NAME": "Wyścig", "LAPS": str(scenario["race_laps"]), "WAIT_TIME": wait, "IS_OPEN": "1"}
            else:
                config["PRACTICE"] = {"NAME": "Szkolenie", "TIME": str(scenario["duration"]), "IS_OPEN": "1"}
            conditions = scenario["conditions"]
            hour, minute = map(int, conditions["time"].split(":"))
            if not 8 * 60 <= hour * 60 + minute <= 18 * 60:
                raise RuntimeError("Bazowy serwer obsługuje godziny dzienne; pozostałe wymagają integracji CSP")
            server["SUN_ANGLE"] = str(round((hour + minute / 60 - 13) * 16))
            rain = start_rain(conditions)
            collisions = scenario.get("collisions", True)
            if not collisions and kind != ASSETTOSERVER:
                raise RuntimeError("Jazda bez kolizji wymaga AssettoServer (skrypt CSP); acServer.exe od Kunos zawsze ma kolizje. "
                                   "Włącz kolizje albo zainstaluj AssettoServer w Stanowiska → Pakiety i serwer")
            graphics = conditions["weather"]
            if kind == ASSETTOSERVER:
                # AssettoServer czyta typ WeatherFX z GRAPHICS ("3_clear_type=7"); bez niego nie ma deszczu ani przejść.
                graphics = f"{conditions['weather']}_type={fx_weather_type(conditions['weather'], rain['rain'])}"
                server["ADMIN_PASSWORD"] = secrets.token_urlsafe(18)
            elif rain["rain"]:
                raise RuntimeError("Deszcz w sesji grupowej wymaga AssettoServer z CSP WeatherFX; acServer.exe od Kunos nie obsługuje deszczu. "
                                   "Zainstaluj AssettoServer w Stanowiska → Pakiety i serwer")
            config["WEATHER_0"] = {"GRAPHICS": graphics, "BASE_TEMPERATURE_AMBIENT": str(conditions["air_temp"]),
                                   "BASE_TEMPERATURE_ROAD": str(conditions["road_temp"] - conditions["air_temp"]), "VARIATION_AMBIENT": "0", "VARIATION_ROAD": "0",
                                   "WIND_BASE_SPEED_MIN": "0", "WIND_BASE_SPEED_MAX": "0", "WIND_BASE_DIRECTION": "0", "WIND_VARIATION_DIRECTION": "0"}
            config["DYNAMIC_TRACK"] = {"SESSION_START": str(conditions["grip"] * 100), "RANDOMNESS": "0", "LAP_GAIN": "0", "SESSION_TRANSFER": "100"}
            by_station = scenario.get("car_settings_by_station") or {}
            stations = [getattr(p, "station_id", None) for p in participants]
            settings = merge_car_settings([by_station.get(station, scenario.get("car_settings")) for station in stations]
                                          or [scenario.get("car_settings")])
            if settings:
                server.update(server_car_settings(settings))
                if not settings.get("tyres"):
                    server.pop("LEGAL_TYRES", None)
            entries = configparser.ConfigParser(interpolation=None)
            entries.optionxform = str
            for index, _ in enumerate(participants):
                entries[f"CAR_{index}"] = {"MODEL": scenario["car"], "SKIN": "", "SPECTATOR_MODE": "0", "DRIVERNAME": "", "TEAM": "", "GUID": "", "BALLAST": "0"}
            # Backups belong to this manager, not to a server managed by another program.
            self.backups = []
            backup_dir = self.data_dir / "server-backups" / run_id
            backup_dir.mkdir(parents=True, exist_ok=True)
            managed = (cfg_path, entry_path, extra_path, csp_path) if kind == ASSETTOSERVER else (cfg_path, entry_path)
            for path in managed:
                backup = backup_dir / path.name
                if path.exists():
                    shutil.copy2(path, backup)
                    self.backups.append((path, backup))
                else:
                    self.backups.append((path, None))
            self.run_id = run_id
            try:
                if scenario.get("race_laps"):
                    self.plugin = KunosPlugin()
                    server.update({"UDP_PLUGIN_LOCAL_PORT": str(self.plugin.server_port),
                                   "UDP_PLUGIN_ADDRESS": f"127.0.0.1:{self.plugin.port}"})
                self._save_state()
                with cfg_path.open("w", encoding="utf-8") as f:
                    config.write(f, space_around_delimiters=False)
                with entry_path.open("w", encoding="utf-8") as f:
                    entries.write(f, space_around_delimiters=False)
                if kind == ASSETTOSERVER:
                    extra = extra_path.read_text(encoding="utf-8-sig") if extra_path.exists() else ""
                    extra_path.write_text(set_yaml_keys(extra, {"EnableWeatherFx": "true", "RconPort": str(self.rcon_port),
                                                                **({"EnableLegacyPluginInterface": "true"} if self.plugin else {})}), encoding="utf-8")
                    # Skrypty pobiera każde stanowisko z centrali (port panelu musi być otwarty w sieci: -Lan).
                    base = f"http://{self.option('RACECOACH_SERVER_HOST')}:{os.getenv('RACECOACH_PORT', '8000')}/api/ac/"
                    sections = script_section("weather_probe", base + "weather-probe.lua", 91)
                    if scenario.get("race_laps"):
                        sections += script_section("race_control", base + "race-control.lua", 92)
                    if not collisions:
                        sections += collision_script_section(base + "no-collisions.lua")
                    current = csp_path.read_text(encoding="utf-8-sig") if csp_path.exists() else ""
                    csp_path.write_text(current.rstrip() + "\n" + sections, encoding="utf-8")
                self.log = (backup_dir / "server.log").open("ab")
                self.process = subprocess.Popen([str(binary)], cwd=folder, stdout=self.log, stderr=subprocess.STDOUT)
                self._save_state(getattr(self.process, "pid", None), binary)
            except Exception:
                self.run_id = None
                self._restore()
                raise
            connection = {"host": self.option("RACECOACH_SERVER_HOST"), "port": port,
                          "http_port": http_port, "password": server.get("PASSWORD", "")}
            self.rcon = self.rain = self.rain_status = None
            if kind == ASSETTOSERVER:
                connection["csp_weather"] = True
                self.rcon = Rcon("127.0.0.1", self.rcon_port, server["ADMIN_PASSWORD"])
                self.rain = {"rain": 0.0, "wetness": 0.0, "water": 0.0}
                # Serwer startuje kilka sekund; dokładne wartości ustawiamy w tle, gdy RCON zacznie odpowiadać.
                self._schedule_rain(rain, transition=0, wait_for_server=90)
            return connection

    def _save_state(self, pid=None, binary=""):
        """Zapis na wypadek awarii centrali: który proces jest nasz i skąd przywrócić pliki serwera."""
        plugin = [self.plugin.port, self.plugin.server_port] if self.plugin else None
        self.state_file.write_text(json.dumps({"run_id": self.run_id, "pid": pid, "binary": str(binary), "plugin": plugin,
                                               "backups": [[str(p), str(b) if b else None] for p, b in self.backups]}), encoding="utf-8")

    def recover(self, is_active):
        """Po awarii centrali: przejmuje serwer trwającej sesji, a niepotrzebny zamyka i przywraca jego pliki."""
        try:
            saved = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.run_id = saved["run_id"]
            self.backups = [(Path(p), Path(b) if b else None) for p, b in saved["backups"]]
            self.process = AdoptedProcess.find(saved["pid"], saved["binary"])
        except (OSError, ValueError, KeyError):
            return
        if not is_active(self.run_id):
            self.stop()
            return
        if saved.get("plugin"):
            try:
                self.plugin = KunosPlugin(*saved["plugin"])
            except OSError:
                log.warning("Nie odtworzono połączenia z portem wtyczek serwera AC; start wyścigu na sygnał nie zadziała")
        if self.kind == ASSETTOSERVER and self.process:
            config = configparser.ConfigParser(interpolation=None, strict=False)
            config.read(self.backups[0][0], encoding="utf-8-sig")
            self.rcon = Rcon("127.0.0.1", self.rcon_port, config.get("SERVER", "ADMIN_PASSWORD", fallback=""))

    def stop(self, run_id=None):
        with self.lock:
            if run_id and self.run_id != run_id:
                return
            self.rain_generation += 1
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
            self.process = None
            self.run_id = None
            self.rcon = None
            self._restore()

    def _restore(self):
        if self.log:
            self.log.close()
            self.log = None
        for path, backup in self.backups:
            if backup:
                shutil.copy2(backup, path)
            elif path.exists():
                path.unlink()
        self.backups = []
        if self.plugin:
            self.plugin.close()
            self.plugin = None
        self.state_file.unlink(missing_ok=True)

    # ---------- deszcz na AssettoServer ----------
    def _send_rain(self, rcon, values):
        """``setrain <intensywność> <mokrość> <woda>``. AssettoServer 0.0.54 po udanej zmianie nie odpowiada nic, starszy
        pisał „rain has been set”; każdy inny tekst to błąd (np. niepoprawna liczba)."""
        def refused(text):
            return bool(text.strip()) and "rain has been set" not in text.lower()
        numbers = [f"{max(0.0, min(1.0, values[k])):.3f}" for k in ("rain", "wetness", "water")]
        reply = rcon.command("setrain " + " ".join(numbers))
        if refused(reply):
            # Serwer z polskimi ustawieniami regionalnymi może oczekiwać przecinka dziesiętnego.
            reply = rcon.command("setrain " + " ".join(n.replace(".", ",") for n in numbers))
        if refused(reply):
            raise RconError("Serwer nie przyjął zmiany deszczu: " + reply.strip())

    def _notify(self, change_id, state, detail):
        if self.listener and change_id:
            try:
                self.listener(change_id, state, detail)
            except Exception:  # zapis stanu nie może zatrzymać przejścia
                log.exception("Nie zapisano stanu pogody %s", change_id)

    def _schedule_rain(self, target, transition, wait_for_server=0, change_id=None, first_sent=False):
        """Ustawia deszcz od razu albo płynnie przez ``transition`` sekund (krok co 1 s).

        Stan (pending/transitioning/applied/failed) trafia do ``rain_status`` i do ``listener`` – sukces
        oznacza, że serwer przyjął ostatni krok, a nie samo przyjęcie polecenia (audyt A03).
        """
        self.rain_generation += 1
        generation, rcon, start = self.rain_generation, self.rcon, dict(self.rain or target)
        self.rain_status = {"state": "pending" if wait_for_server else "transitioning", "target": target,
                            "change_id": change_id, "since": time.time()}

        def run():
            deadline = time.monotonic() + wait_for_server
            steps = max(1, int(round(transition)))
            try:
                for step in range(1, steps + 1):
                    share = step / steps
                    values = {k: start[k] + (target[k] - start[k]) * share for k in target}
                    if step == 1 and first_sent and steps > 1:
                        # Pierwszy krok wysłało już weather(), żeby od razu sprawdzić RCON.
                        self.rain = values
                        time.sleep(1)
                        continue
                    while True:
                        if generation != self.rain_generation:
                            return
                        if self.process is not None and self.process.poll() is not None:
                            raise RconError("Proces serwera AC zakończył się")
                        try:
                            self._send_rain(rcon, values)
                            break
                        except (OSError, RconError):
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(1)
                    self.rain = values
                    if step < steps:
                        time.sleep(1)
                if generation == self.rain_generation:
                    self.rain_status = {**self.rain_status, "state": "applied", "since": time.time()}
                    self._notify(change_id, "applied", {"server": dict(target)})
            except Exception as exc:
                log.error("Deszcz na serwerze AC nie został ustawiony: %s", exc)
                if generation == self.rain_generation:
                    self.rain_status = {**self.rain_status, "state": "failed", "error": str(exc), "since": time.time()}
                    self._notify(change_id, "failed", {"error": str(exc)})

        if transition <= 0 and not wait_for_server:
            run()
            if self.rain_status["state"] == "failed":
                raise RconError(self.rain_status["error"])
            return
        self.rain_thread = threading.Thread(target=run, name="racecoach-server-rain", daemon=True)
        self.rain_thread.start()

    def race_start(self, run_id, target=1):
        """Sygnał instruktora: przejście do sesji ``target`` serwera – wyścigu albo kwalifikacji (port wtyczek, w obu serwerach
        ten sam). Rozgrzewka ma numer 0, potem kwalifikacje, jeżeli są, i wyścig."""
        if self.run_id != run_id or not self.process or self.process.poll() is not None:
            raise RuntimeError("Serwer tej sesji nie działa")
        if self.plugin is None:
            raise RuntimeError("Brak połączenia z serwerem tej sesji; zakończ ją i powtórz")
        return self.plugin.next_session(target=target)

    def status(self, run_id):
        """Stan zarządzanego serweru dla panelu i bariery startu: czy działa i jak z deszczem."""
        if self.run_id != run_id:
            return None
        alive = self.process is not None and self.process.poll() is None
        return {"alive": alive, "kind": self.kind, "rain": dict(self.rain_status) if self.rain_status else None}

    def weather(self, run_id, payload, change_id=None):
        """Zmiana deszczu podczas jazdy. Zwraca stan po przyjęciu przez serwer, nie końcowy sukces."""
        if self.rcon is not None and self.run_id == run_id and self.process and self.process.poll() is None:
            target = {k: max(0.0, min(1.0, float(payload[k]))) for k in ("rain", "wetness", "water")}
            transition = float(payload.get("transition", 30) or 0)
            if transition <= 0:
                self._schedule_rain(target, 0, change_id=change_id)
                return {"state": "applied", "confirmed": True, "target": target, "transition_s": 0, "source": "assettoserver_rcon"}
            # Pierwszy krok od razu: odpowiedź serwera potwierdza, że RCON działa; reszta w tle.
            steps = max(1, int(round(transition)))
            start = dict(self.rain or target)
            self._send_rain(self.rcon, {k: start[k] + (target[k] - start[k]) / steps for k in target})
            self._schedule_rain(target, transition, change_id=change_id, first_sent=True)
            return {"state": "transitioning", "confirmed": False, "target": target, "transition_s": transition,
                    "source": "assettoserver_rcon"}
        bridge = os.getenv("RACECOACH_WEATHER_BRIDGE")
        secret = os.getenv("RACECOACH_WEATHER_TOKEN")
        if not bridge or not secret:
            raise RuntimeError("Brak mostu pogodowego CSP. Zmiana podczas jazdy jest niedostępna")
        response = httpx.post(bridge.rstrip("/") + "/weather", json={"run_id": run_id, **payload},
                              headers={"Authorization": "Bearer " + secret}, timeout=10)
        response.raise_for_status()
        result = response.json()
        if result.get("confirmed") is not True:
            raise RuntimeError("Most pogodowy nie potwierdził wykonania")
        return {**result, "state": "applied"}
