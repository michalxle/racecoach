"""Pogoda na żywo przez Custom Shaders Patch (CSP WeatherFX).

Agent instaluje w grze kontroler pogody „racecoach” (csp/racecoach/controller.lua), na czas sesji
wskazuje go w ustawieniach użytkownika CSP (cfg/extension/weather_fx.ini, z kopią i przywróceniem)
i przekazuje mu deszcz, mokrość oraz stojącą wodę przez pamięć współdzieloną.

Stany zmiany (audyt A02): ``accepted`` – kontroler przekazał warunki do gry, ``transitioning`` – trwa
płynne przejście, ``applied`` – gra (ac.getSim) raportuje wartości docelowe, ``uncertain`` – gra przyjęła
wartości, ale nie da się potwierdzić efektu (np. brak RainFX = deszcz bez fizyki), ``failed`` – gra po
przejściu raportuje inne wartości. Samo potwierdzenie odbioru nie jest sukcesem.

W sesji grupowej deszczem steruje AssettoServer; skrypt online CSP z centrali (weather_probe.lua)
raportuje przez osobny kanał (PROBE_*) to, co gra stanowiska faktycznie pokazuje.
"""
from __future__ import annotations

import mmap
import os
import re
import shutil
import struct
import time
from pathlib import Path

CHANNEL = "AcTools.CSP.Limited.RaceCoachWeather"
CONTROLLER = "racecoach"
# Układ zgodny z LAYOUT w controller.lua: 17 pól po 4 bajty, little-endian.
FORMAT = "<iiffffifffiifffii"
SIZE = struct.calcsize(FORMAT)
FIELDS = ("version", "request_id", "rain", "wetness", "water", "transition",
          "ack_id", "applied_rain", "applied_wetness", "applied_water", "heartbeat", "controller_version",
          "sim_rain", "sim_wetness", "sim_water", "rain_fx", "settled_id")
CONTROLLER_VERSION = 2
SOURCE = Path(__file__).with_name("csp") / CONTROLLER
# Kanał skryptu online (sesja grupowa): wersja, licznik życia, deszcz/mokrość/woda z gry, RainFX.
PROBE_CHANNEL = "AcTools.CSP.Limited.RaceCoachProbe"
PROBE_FORMAT = "<iifffi"
PROBE_SIZE = struct.calcsize(PROBE_FORMAT)
PROBE_FIELDS = ("version", "heartbeat", "sim_rain", "sim_wetness", "sim_water", "rain_fx")
# Dopuszczalna różnica między celem a odczytem z gry.
TOLERANCE = 0.08
KEYS = ("rain", "wetness", "water")


def sim_values(state):
    return {k: round(state["sim_" + k], 3) for k in KEYS}


def matches(sim, target, tolerance=TOLERANCE):
    return all(sim[k] >= 0 and abs(sim[k] - target[k]) <= tolerance for k in KEYS)


NO_RAIN_FX = "To stanowisko ma WeatherFX bez RainFX: zmieniają się niebo i światło, ale nie ma kropel, a tor i przyczepność zostają suche"


def evaluate(state, target, request_id):
    """Stan zmiany pogody na podstawie odczytu z gry; zwraca (stan, powód)."""
    if state["controller_version"] < CONTROLLER_VERSION:
        return "uncertain", "Stary kontroler pogody w grze – uruchom ponownie agenta, żeby go zaktualizować"
    if state["ack_id"] != request_id:
        return "requested", ""
    sim = sim_values(state)
    if any(v < 0 for v in sim.values()):
        return "uncertain", "Gra nie udostępnia odczytu deszczu"
    if any(target[k] > 0 for k in KEYS) and state["rain_fx"] == 0:
        return "uncertain", NO_RAIN_FX
    if state["settled_id"] != request_id:
        return "transitioning", ""
    if matches(sim, target):
        return "applied", ""
    return "settling", "Gra raportuje " + ", ".join(f"{k} {sim[k]:.2f}" for k in KEYS)


def start_conditions(conditions):
    """Warunki startowe dla deszczowego scenariusza: tor już mokry, jak po dłuższych opadach."""
    rain = max(0.0, min(1.0, float(conditions.get("rain", 0) or 0)))
    wetness = conditions.get("wetness")
    water = conditions.get("water")
    return {"rain": rain,
            "wetness": min(1.0, rain * 4) if wetness is None else float(wetness),
            "water": rain if water is None else float(water)}


def set_ini_values(text, section, values):
    """Zmienia wartości w jednej sekcji INI, zachowując resztę pliku i komentarze."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip().lower() == f"[{section.lower()}]"), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.extend(f"{key}={value}" for key, value in values.items())
        return "\n".join(lines) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    missing = dict(values)
    for i in range(start + 1, end):
        match = re.match(r"\s*([A-Za-z0-9_]+)\s*=", lines[i])
        if match and match.group(1).upper() in {k.upper() for k in missing}:
            key = next(k for k in missing if k.upper() == match.group(1).upper())
            lines[i] = f"{key}={missing.pop(key)}"
    lines[start + 1:start + 1] = [f"{key}={value}" for key, value in missing.items()]
    return "\n".join(lines) + "\n"


class WeatherChannel:
    def __init__(self, buffer=None):
        if buffer is None:
            if os.name != "nt":
                raise RuntimeError("Kanał pogody CSP wymaga Windows")
            buffer = mmap.mmap(-1, SIZE, tagname="Local\\" + CHANNEL)
        self.buffer = buffer

    def read(self):
        return dict(zip(FIELDS, struct.unpack_from(FORMAT, self.buffer, 0)))

    def write(self, rain, wetness, water, transition):
        state = self.read()
        request_id = state["request_id"] % 2_000_000_000 + 1
        struct.pack_into("<i", self.buffer, 0, 1)
        struct.pack_into("<ffff", self.buffer, 8, rain, wetness, water, transition)
        # Numer polecenia na końcu: kontroler czyta wartości dopiero po jego zmianie.
        struct.pack_into("<i", self.buffer, 4, request_id)
        return request_id

    def wait(self, request_id, timeout, require_heartbeat=True):
        first = self.read()["heartbeat"]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.read()
            if state["ack_id"] == request_id and (not require_heartbeat or state["heartbeat"] != first):
                return state
            time.sleep(.1)
        return None

    def close(self):
        if hasattr(self.buffer, "close"):
            self.buffer.close()


class ProbeChannel:
    """Odczyt kanału skryptu online CSP (sesja grupowa na AssettoServer)."""

    def __init__(self, buffer=None):
        if buffer is None:
            if os.name != "nt":
                raise RuntimeError("Kanał CSP wymaga Windows")
            buffer = mmap.mmap(-1, PROBE_SIZE, tagname="Local\\" + PROBE_CHANNEL)
        self.buffer = buffer
        self.last_heartbeat = None
        self.last_change = 0.0

    def read(self):
        """Odczyt z gry albo None, gdy skrypt nie działa (licznik życia stoi od 3 s)."""
        state = dict(zip(PROBE_FIELDS, struct.unpack_from(PROBE_FORMAT, self.buffer, 0)))
        now = time.monotonic()
        if state["heartbeat"] != self.last_heartbeat:
            self.last_heartbeat, self.last_change = state["heartbeat"], now
        if state["version"] < 1 or now - self.last_change > 3:
            return None
        return {"sim": sim_values(state), "rain_fx": None if state["rain_fx"] < 0 else bool(state["rain_fx"])}


class CspWeather:
    def __init__(self, game_dir, documents, data_dir, channel_factory=WeatherChannel):
        self.game_dir, self.documents, self.data_dir = Path(game_dir), Path(documents), Path(data_dir)
        self.channel_factory = channel_factory
        self.channel = None
        self.settings = self.documents / "cfg/extension/weather_fx.ini"
        self.backup = self.data_dir / "weather_fx.ini.backup"
        self.existed = self.data_dir / "weather_fx.ini.missing"

    def available(self):
        return (self.game_dir / "extension/config/weather_fx.ini").is_file()

    def rain_available(self):
        """Czy gra umie pokazać deszcz. Publiczne wydania CSP nie mają modułu RainFX (ani jego pliku ustawień)."""
        return self.available() and (self.game_dir / "extension/config/rain_fx.ini").is_file()

    def pending_restore(self):
        return self.backup.exists() or self.existed.exists()

    def install(self):
        target = self.game_dir / "extension/weather-controllers" / CONTROLLER
        target.mkdir(parents=True, exist_ok=True)
        for source in SOURCE.iterdir():
            destination = target / source.name
            if not destination.exists() or destination.read_bytes() != source.read_bytes():
                shutil.copyfile(source, destination)

    def enable(self, conditions):
        """Przed uruchomieniem gry: kontroler, ustawienia CSP i warunki startowe."""
        self.install()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.pending_restore():
            if self.settings.exists():
                shutil.copy2(self.settings, self.backup)
            else:
                self.existed.write_text("new", encoding="utf-8")
        text = self.settings.read_text(encoding="utf-8-sig") if self.settings.exists() else ""
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(set_ini_values(text, "BASIC", {"ENABLED": "1", "CONTROLLER": CONTROLLER}), encoding="utf-8")
        if self.channel is None:
            self.channel = self.channel_factory()
        values = start_conditions(conditions)
        self.request = self.channel.write(values["rain"], values["wetness"], values["water"], 0)
        self.start_target = values
        self.tracking = None
        return values

    def confirm_start(self, timeout=15, settle=6):
        """Po załadowaniu sesji: czy kontroler działa i gra raportuje warunki startowe.

        Zwraca None (kontroler nie odpowiada) albo słownik ze stanem jak przy zmianie podczas jazdy.
        """
        if self.channel is None:
            return None
        state = self.channel.wait(self.request, timeout)
        if state is None:
            return None
        self.tracking = {"request_id": self.request, "target": self.start_target, "settled_at": None, "change_id": None}
        deadline = time.monotonic() + settle
        report = self.progress()
        while report["state"] in ("transitioning", "settling") and time.monotonic() < deadline:
            time.sleep(.2)
            report = self.progress()
        return report

    def change(self, rain, wetness, water, transition=30, change_id=None):
        """Zleca zmianę; zwraca stan po przyjęciu przez grę (zwykle 'transitioning'), nie sukces."""
        if self.channel is None:
            raise RuntimeError("Kontroler pogody RaceCoach nie jest aktywny w tej sesji")
        request = self.channel.write(rain, wetness, water, transition)
        state = self.channel.wait(request, 6)
        if state is None:
            raise RuntimeError("Gra nie przyjęła zmiany pogody w 6 s; sprawdź, czy CSP WeatherFX jest włączony")
        self.tracking = {"request_id": request, "target": {"rain": rain, "wetness": wetness, "water": water},
                         "settled_at": None, "change_id": change_id, "transition": transition}
        return {**self.progress(), "transition_s": transition, "source": "csp_controller"}

    def progress(self, grace=8):
        """Bieżący stan ostatniej zmiany (do sygnału życia agenta)."""
        tracking = getattr(self, "tracking", None)
        if not tracking or self.channel is None:
            return None
        state = self.channel.read()
        status, reason = evaluate(state, tracking["target"], tracking["request_id"])
        if status == "settling":
            # Po zakończeniu przejścia gra ma chwilę na dojście do celu; potem to błąd.
            tracking["settled_at"] = tracking["settled_at"] or time.monotonic()
            if time.monotonic() - tracking["settled_at"] > grace:
                status = "failed"
            else:
                status, reason = "transitioning", ""
        return {"state": status, "reason": reason, "change_id": tracking.get("change_id"), "target": tracking["target"],
                "sim": sim_values(state), "rain_fx": None if state["rain_fx"] < 0 else bool(state["rain_fx"]),
                "confirmed": status == "applied"}

    def restore(self):
        if self.backup.exists():
            self.settings.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.backup, self.settings)
            self.backup.unlink()
        elif self.existed.exists():
            self.settings.unlink(missing_ok=True)
        self.existed.unlink(missing_ok=True)
