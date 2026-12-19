"""Sterowanie autem w trakcie jazdy: ABS i kontrola trakcji z panelu instruktora oraz wezwanie do boksu.

ABS/TC: AC nie ma interfejsu do ustawiania poziomu z zewnątrz, więc agent naciska za kursanta te same
akcje, których używa kierowca (ABS+/ABS−, TC+/TC− z ``cfg/controls.ini``, sekcje ABSUP/ABSDN/TCUP/TCDN
jak w Content Managerze; ``KEY`` = kod klawisza Windows zapisany szesnastkowo, -1 = brak). Przed sesją
agent zostawia istniejące przypisania klawiatury, a brakującym nadaje F13–F16 (nie ma ich na zwykłych
klawiaturach, więc nie kolidują z ustawieniami kursanta). Plik jest kopiowany i przywracany po sesji.

Każde naciśnięcie jest sprawdzane odczytem z gry (``physics.abs``/``physics.tc``, 0 = wyłączone).
Agent naciska tylko na spokojnym odcinku (małe przeciążenie boczne, bez hamowania) albo na postoju i tylko
wtedy, gdy okno gry jest aktywne – zmiana w zakręcie albo w hamowaniu mogłaby zaskoczyć kursanta.
Liczba poziomów zależy od auta (``electronics.ini`` w zaszyfrowanym ``data.acd``), dlatego „+”/„−” to
jeden krok, a „wyłącz” schodzi w dół do zera; brak zmiany po naciśnięciu = koniec skali albo auto bez
regulacji.

Wezwanie do boksu: komunikat dla kursanta i śledzenie etapów z pamięci gry (wezwany → w alei → postój
→ wyjazd). Opony, paliwo i naprawy kursant wybiera w menu pit stopu gry; po wyjeździe agent porównuje
mieszankę z poleceniem instruktora.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path

from .car_settings import compound_matches
from .csp_weather import set_ini_values

log = logging.getLogger("racecoach-agent")

ASSISTS = ("abs", "tc")
SECTIONS = {"abs": ("ABSUP", "ABSDN"), "tc": ("TCUP", "TCDN")}
# F13–F16 (VK_F13 = 0x7C … VK_F16 = 0x7F).
DEFAULT_KEYS = {"ABSUP": 0x7C, "ABSDN": 0x7D, "TCUP": 0x7E, "TCDN": 0x7F}
NAMES = {"abs": "ABS", "tc": "Kontrola trakcji"}
ACTIONS = ("off", "down", "up")

CALM_G = 0.35        # maks. przeciążenie boczne [g] na „prostej”
CALM_BRAKE = 0.05    # bez hamowania
CALM_HOLD_S = 0.4    # spokojny odcinek musi trwać chwilę
STOPPED_KMH = 1.0
HOLD_S = 0.06        # czas wciśnięcia klawisza (gra odczytuje klawiaturę co klatkę)
SETTLE_S = 0.8       # czas na odczyt zmiany z gry po puszczeniu klawisza
EPS = 1e-3
MAX_PRESSES = 20
MISSES = 2           # tyle naciśnięć bez zmiany = koniec skali / brak regulacji
TIMEOUT_S = 120


# ------------------------------------------------------------------ controls.ini
def ini_value(text, section, key):
    """Wartość klucza w sekcji INI (bez rozróżniania wielkości liter) albo None."""
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            inside = stripped.lower() == f"[{section.lower()}]"
            continue
        if inside:
            match = re.match(r"\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$", line)
            if match and match.group(1).upper() == key.upper():
                return match.group(2)
    return None


def has_section(text, section):
    return any(line.strip().lower() == f"[{section.lower()}]" for line in text.splitlines())


def parse_key(value):
    """Kod klawisza z ``KEY`` (0x7C albo 124); -1, pusty albo nieczytelny = brak przypisania."""
    if value is None:
        return None
    value = value.split(";", 1)[0].strip()
    try:
        code = int(value, 16) if value.lower().startswith("0x") else int(value)
    except ValueError:
        return None
    return code if 0 < code < 256 else None


class PedalWatch:
    """Wykrywa pedał działający na odwrót: hamulec stale wciśnięty, gdy kursant dodaje gazu na biegu, a auto stoi, albo gaz wciśnięty
    od początku jazdy. ``problem`` widzi instruktor, a wynik ``update`` – kursant w nakładce."""
    BRAKE_S, GAS_S = 3.0, 5.0
    FIX = "Zakończ jazdę i w „Sterowanie i sprzęt” kliknij przy nim „Odwróć” albo ustaw go ponownie"

    def __init__(self, clock=time.monotonic):
        self.clock, self.since, self.problem = clock, None, ""
        self.gas_since, self.gas_released = None, False

    def update(self, gas, brake, gear, speed):
        """Tekst dla kursanta w chwili wykrycia, poza tym "". ``gear`` jak w pamięci gry: 0 = wsteczny, 1 = luz."""
        if gas < 0.1 and not self.gas_released:
            self.gas_released, self.problem = True, ""
        if not self.gas_released and gas >= 0.5:
            self.gas_since = self.gas_since if self.gas_since is not None else self.clock()
            if not self.problem and self.clock() - self.gas_since >= self.GAS_S:
                self.problem = f"Gaz jest wciśnięty od początku jazdy ({gas:.0%}). {self.FIX}"
                return "Gaz jest cały czas wciśnięty. Wciśnij go raz do końca i puść; jeśli to nie pomaga, powiedz instruktorowi"
            return ""
        self.gas_since = None
        if brake < 0.1 or speed > 5:
            self.since = None
            if self.gas_released:
                self.problem = ""
            return ""
        if gas < 0.3 or brake < 0.2 or gear == 1:
            self.since = None
            return ""
        self.since = self.since if self.since is not None else self.clock()
        if self.problem or self.clock() - self.since < self.BRAKE_S:
            return ""
        self.problem = f"Hamulec jest cały czas wciśnięty ({brake:.0%}), więc auto nie rusza. {self.FIX}"
        return "Hamulec jest cały czas wciśnięty. Puść go; jeśli to nie pomaga, powiedz instruktorowi"


def game_controllers():
    """Kierownice, pedały i pady, które widzi gra (DirectInput); None = nie da się sprawdzić."""
    if os.name != "nt":
        return None
    from .dinput import attached
    try:
        return attached()
    except OSError as exc:
        log.warning("Nie udało się odczytać listy kontrolerów: %s", exc)
        return None


class ControlsFile:
    """``Documents/Assetto Corsa/cfg/controls.ini``: klawisze ABS/TC dla agenta, z kopią i przywróceniem."""

    def __init__(self, documents, data_dir):
        self.path = Path(documents) / "cfg/controls.ini"
        self.data_dir = Path(data_dir)
        self.backup = self.data_dir / "controls.ini.backup"

    def pending_restore(self):
        return self.backup.exists()

    def prepare(self):
        """Zwraca {sekcja: kod klawisza}. Bez controls.ini (sterowanie gry nieskonfigurowane) – RuntimeError."""
        if not self.path.exists():
            raise RuntimeError("Brak cfg/controls.ini – skonfiguruj sterowanie w grze, żeby instruktor mógł zmieniać ABS/TC")
        text = self.path.read_text(encoding="utf-8-sig", errors="replace")
        keys, missing = {}, {}
        for section, default in DEFAULT_KEYS.items():
            code = parse_key(ini_value(text, section, "KEY"))
            if code is None:
                missing[section] = default
                code = default
            keys[section] = code
        if missing:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            if not self.backup.exists():
                shutil.copy2(self.path, self.backup)
            for section, code in missing.items():
                values = {"KEY": f"0x{code:X}"}
                if not has_section(text, section):
                    values = {"JOY": "-1", "BUTTON": "-1", **values}
                text = set_ini_values(text, section, values)
            temporary = self.path.with_suffix(".racecoach.tmp")
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(self.path)
        return keys

    def write_profile(self, profile, attached=None):
        """Sterowanie z panelu (profil RaceCoach) zamiast controls.ini stanowiska; kopia i przywrócenie jak wyżej.

        Zwraca nazwy urządzeń z profilu, których nie ma w komputerze. ``attached`` – urządzenia DirectInput (domyślnie odczyt)."""
        from .controls_profile import export_ini, import_profile, merge, missing_devices
        if attached is None:
            attached = game_controllers() or []
        if self.path.exists():
            current = import_profile(self.path.read_text(encoding="utf-8-sig", errors="replace"), attached)
            if not profile.get("partial"):
                # Profil stanowiska: sekcje z panelu w całości, z pliku gry tylko te, których profil nie ma.
                current["sections"] = {n: v for n, v in current["sections"].items() if n not in (profile.get("sections") or {})}
            profile = merge(current, profile)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and not self.backup.exists():
            shutil.copy2(self.path, self.backup)
        elif not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.backup.write_text("", encoding="utf-8")   # pusta kopia = pliku nie było
        temporary = self.path.with_suffix(".racecoach.tmp")
        temporary.write_text(export_ini(profile, attached), encoding="utf-8")
        temporary.replace(self.path)
        return missing_devices(profile, attached)

    def restore(self):
        if self.backup.exists():
            if self.backup.stat().st_size == 0:
                self.path.unlink(missing_ok=True)
            else:
                shutil.copy2(self.backup, self.path)
            self.backup.unlink()


# ------------------------------------------------------------------ klawiatura (Windows)
class KeySender:
    """Wciśnięcia klawiszy przez SendInput, tylko do aktywnego okna gry (proces ``pid``)."""

    def __init__(self, pid):
        if os.name != "nt":
            raise RuntimeError("Sterowanie klawiaturą gry wymaga Windows")
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.pid = ctypes, pid
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class UNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", UNION)]

        self.INPUT, self.KEYBDINPUT = INPUT, KEYBDINPUT
        self.user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user32.SendInput.restype = wintypes.UINT
        self.user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
        self.user32.MapVirtualKeyW.restype = wintypes.UINT
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    def focused(self):
        from ctypes import wintypes
        window = self.user32.GetForegroundWindow()
        if not window:
            return False
        pid = wintypes.DWORD()
        self.user32.GetWindowThreadProcessId(window, self.ctypes.byref(pid))
        return pid.value == self.pid

    def key(self, code, down):
        # Kod klawisza i skankod: gra czytająca klawiaturę przez DirectInput widzi skankod.
        event = self.INPUT(type=1)
        event.u.ki = self.KEYBDINPUT(wVk=code, wScan=self.user32.MapVirtualKeyW(code, 0),
                                     dwFlags=0 if down else 2, time=0, dwExtraInfo=0)
        if self.user32.SendInput(1, self.ctypes.byref(event), self.ctypes.sizeof(self.INPUT)) != 1:
            raise OSError("SendInput odrzucił naciśnięcie klawisza")


# ------------------------------------------------------------------ ABS i kontrola trakcji
class AssistController:
    """Zlecenia instruktora (wyłącz / − / +) wykonywane naciśnięciami klawiszy ze sprawdzeniem odczytem z gry.

    ``tick`` wołany z pętli odczytu (100 Hz) – bez czekania i bez usypiania wątku.
    """

    def __init__(self, keys=None, press=None, focused=None, locked=None, unavailable="", clock=time.monotonic):
        self.keys = keys or {}
        self.press = press
        self.focused = focused or (lambda: True)
        self.locked = {k: v for k, v in (locked or {}).items() if v in ("off", "on")}
        self.unavailable = unavailable if unavailable or (keys and press) else "Brak sterowania klawiaturą gry"
        self.clock = clock
        self.lock = threading.Lock()
        self.values = {a: None for a in ASSISTS}
        self.expected = {a: None for a in ASSISTS}   # poziom ustawiony przez instruktora (po potwierdzeniu)
        self.manual = {}                              # kursant zmienił poziom ustawiony przez instruktora
        self.results = {}                             # ostatni wynik zlecenia dla każdej asysty
        self.queue = []
        self.op = None
        self.calm_since = None
        self.waiting = ""
        self.events = []

    # ---------------------------------------------------------- zlecenia
    def request(self, assist, action, request_id=None):
        if assist not in ASSISTS or action not in ACTIONS:
            raise RuntimeError("Nieznana asysta albo zmiana")
        locked = self.locked.get(assist)
        if locked:
            state = "wyłączony" if locked == "off" else "wymuszony"
            raise RuntimeError(f"{NAMES[assist]}: {state} w ustawieniach auta tej sesji. Zmiana na żywo wymaga "
                               "ustawienia „fabryczne” (regulowane) w scenariuszu albo u kierowcy")
        if self.unavailable:
            raise RuntimeError(self.unavailable)
        with self.lock:
            # Nowsze zlecenie dla tej samej asysty zastępuje czekające.
            self.queue = [q for q in self.queue if q["assist"] != assist]
            item = {"assist": assist, "action": action, "id": request_id, "queued": self.clock()}
            self.queue.append(item)
            self.results[assist] = {"state": "queued", "action": action, "id": request_id}
        return {"accepted": True, "assist": assist, "action": action}

    def reapply(self):
        """Po przeładowaniu gry auto wraca do swoich poziomów – przywracamy te ustawione przez instruktora."""
        with self.lock:
            for assist in ASSISTS:
                target = self.expected[assist]
                if target is None or any(q["assist"] == assist for q in self.queue):
                    continue
                self.queue.append({"assist": assist, "action": "to", "target": target, "id": "reapply", "queued": self.clock()})
                self.results[assist] = {"state": "queued", "action": "to", "id": "reapply"}

    def release(self):
        """Puszcza wciśnięty klawisz (koniec sesji, wyłączenie agenta)."""
        with self.lock:
            op = self.op
            if op and op["phase"] == "held":
                try:
                    self.press(op["key"], False)
                except OSError:
                    pass
            self.op, self.queue = None, []

    # ---------------------------------------------------------- pętla odczytu
    def tick(self, abs_value, tc_value, lateral_g=0.0, brake=0.0, speed_kmh=0.0):
        with self.lock:
            now = self.clock()
            self.values = {"abs": _number(abs_value), "tc": _number(tc_value)}
            calm = speed_kmh < STOPPED_KMH or (abs(lateral_g) < CALM_G and brake < CALM_BRAKE)
            self.calm_since = (self.calm_since or now) if calm else None
            self._check_manual()
            if self.op is None and self.queue:
                item = self.queue.pop(0)
                self.op = {**item, "phase": "wait", "start": now, "presses": 0, "misses": 0,
                           "before": self.values[item["assist"]], "t": now}
                self.results[item["assist"]] = {"state": "running", "action": item["action"], "id": item["id"]}
            if self.op is not None:
                self._step(now)

    def _check_manual(self):
        busy = {q["assist"] for q in self.queue} | ({self.op["assist"]} if self.op else set())
        for assist in ASSISTS:
            expected, value = self.expected[assist], self.values[assist]
            if expected is None or value is None or assist in busy:
                continue
            if abs(value - expected) > EPS:
                if assist not in self.manual or abs(self.manual[assist]["value"] - value) > EPS:
                    self.manual[assist] = {"value": value, "expected": expected}
                    self.events.append({"kind": "assist_manual", "assist": assist, "value": value, "expected": expected})
            elif assist in self.manual:
                self.manual.pop(assist)
                self.events.append({"kind": "assist_manual_cleared", "assist": assist, "value": value})

    def _step(self, now):
        op = self.op
        assist = op["assist"]
        value = self.values[assist]
        if op["phase"] == "wait":
            if now - op["start"] > TIMEOUT_S:
                return self._finish("timeout", "Przez 2 minuty nie było spokojnego odcinka albo okno gry było nieaktywne")
            if value is None:
                self.waiting = "brak odczytu z gry"
                return
            if op["action"] == "off" and value <= EPS:
                return self._finish("applied")
            if op["action"] == "to" and abs(value - op["target"]) <= EPS:
                return self._finish("applied")
            if not self.focused():
                self.waiting = "okno gry nieaktywne"
                return
            if self.calm_since is None or now - self.calm_since < CALM_HOLD_S:
                self.waiting = "czekam na prostą albo postój"
                return
            self.waiting = ""
            up, down = SECTIONS[assist]
            rising = op["action"] == "up" or (op["action"] == "to" and value < op["target"])
            op["key"] = self.keys[up if rising else down]
            op["ref"] = value
            try:
                self.press(op["key"], True)
            except OSError as exc:
                return self._finish("failed", str(exc))
            op["phase"], op["t"] = "held", now
        elif op["phase"] == "held":
            if now - op["t"] >= HOLD_S:
                try:
                    self.press(op["key"], False)
                except OSError as exc:
                    return self._finish("failed", str(exc))
                op["phase"], op["t"] = "settle", now
        elif op["phase"] == "settle":
            if value is not None and abs(value - op["ref"]) > EPS:
                op["presses"] += 1
                if op["action"] == "off" and value > EPS and op["presses"] < MAX_PRESSES:
                    op["phase"] = "wait"
                    return
                if op["action"] == "to" and abs(value - op["target"]) > EPS and op["presses"] < MAX_PRESSES:
                    op["phase"] = "wait"
                    return
                return self._finish("applied")
            if now - op["t"] >= SETTLE_S:
                op["misses"] += 1
                if op["action"] == "to" and op["presses"]:
                    return self._finish("limit", "Nie udało się wrócić do poziomu instruktora")
                if op["action"] == "off" and op["presses"]:
                    # Zeszło, ile się dało, ale nie do zera: najniższy poziom auta nie jest „wyłączony”.
                    return self._finish("limit", "Najniższy poziom w tym aucie nie wyłącza asysty")
                if op["misses"] >= MISSES:
                    return self._finish("limit", "Bez zmiany: koniec skali, auto bez regulacji albo gra nie przyjęła klawisza")
                op["phase"] = "wait"

    def _finish(self, state, reason=""):
        op, self.op = self.op, None
        assist = op["assist"]
        value = self.values[assist]
        self.waiting = ""
        if state in ("applied", "limit") and value is not None:
            self.expected[assist] = value
            self.manual.pop(assist, None)
        result = {"state": state, "action": op["action"], "id": op["id"], "before": op["before"], "after": value,
                  "presses": op["presses"], "reason": reason}
        self.results[assist] = result
        self.events.append({"kind": "assist", "assist": assist, **result})

    # ---------------------------------------------------------- dla agenta
    def take_events(self):
        with self.lock:
            events, self.events = self.events, []
        return events

    def state(self):
        with self.lock:
            busy = self.op["assist"] if self.op else None
            return {"available": not self.unavailable, "reason": self.unavailable, "locked": dict(self.locked),
                    "values": dict(self.values), "expected": dict(self.expected), "manual": dict(self.manual),
                    "results": {k: dict(v) for k, v in self.results.items()}, "busy": busy,
                    "queued": [q["assist"] for q in self.queue], "waiting": self.waiting if busy else ""}


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return round(value, 4) if value == value and value >= 0 else None


# ------------------------------------------------------------------ wezwanie do boksu
class PitCall:
    """Etapy wezwania do boksu z pamięci gry: called → pitlane → stopped → done.

    ``drive_through`` (przejazd aleją bez postoju) i ``remind`` (minięte okrążenie) wracają do ``called``.
    """

    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.request = None
        self.status = "none"
        self.laps_at_call = None
        self.reminders = 0
        self.result = None
        self.ready, self.problem = False, ""   # obsługa skończona – można wyjeżdżać
        self.events = []
        self.updated = None

    def call(self, request):
        with self.lock:
            self.request = {"id": request.get("id"), "tyres": (request.get("tyres") or "").strip(),
                            "refuel": bool(request.get("refuel")), "repair": bool(request.get("repair")),
                            "fuel": request.get("fuel"), "setup": dict(request.get("setup") or {}),
                            "note": " ".join(str(request.get("note") or "").split())[:120],
                            # auto: obsługę w boksie robi agent (przeładowanie gry), kursant nic nie wybiera.
                            "auto": bool(request.get("auto")), "tyre_index": request.get("tyre_index"),
                            "manual_reason": request.get("manual_reason") or ""}
            self.status, self.laps_at_call, self.reminders, self.result = "called", None, 0, None
            self.ready, self.problem = False, ""
            self._event("called")

    def cancel(self):
        with self.lock:
            if self.status in ("none", "done", "cancelled", "failed", "service"):
                return False
            self.status = "cancelled"
            self._event("cancelled")
            return True

    def update(self, in_pit_lane, in_pit, speed_kmh, laps, compound=""):
        """Zwraca listę zdarzeń dla kursanta: remind, drive_through, stopped, done."""
        notices = []
        with self.lock:
            if self.status == "called":
                if self.laps_at_call is None:
                    self.laps_at_call = laps
                if in_pit_lane or in_pit:
                    self.status = "pitlane"
                    self._event("pitlane")
                elif laps > self.laps_at_call:
                    self.laps_at_call = laps
                    self.reminders += 1
                    self._event("remind")
                    notices.append("remind")
            # Wjazd i postój mogą przyjść w tym samym odczycie (np. po przerwie w odczytach).
            if self.status == "pitlane":
                if speed_kmh < STOPPED_KMH:
                    if self.request.get("auto"):
                        # Agent przeładuje grę z nową mieszanką; etap kończy serviced() albo failed().
                        self.status = "service"
                        self._event("service")
                        notices.append("service")
                    else:
                        self.status = "stopped"
                        self._event("stopped")
                        notices.append("stopped")
                elif not in_pit_lane and not in_pit:
                    self.status, self.laps_at_call = "called", laps
                    self._event("drive_through")
                    notices.append("drive_through")
            elif self.status == "stopped":
                if not in_pit_lane and not in_pit:
                    tyres = self.request["tyres"]
                    match = compound_matches(compound, tyres) if tyres else None
                    check = "none" if not tyres else {True: "verified", False: "mismatch", None: "unverified"}[match]
                    self.result = {"tyres": check, "compound": compound}
                    if self.problem:
                        self.result["reason"] = self.problem
                    self.status = "done"
                    self._event("done", **self.result)
                    notices.append("done")
        return notices

    def serviced(self, compound="", problem=""):
        """Gra wczytana z nowymi ustawieniami; auto stoi w boksie – wyjazd zamknie pit stop.

        ``problem``: gra wczytała się, ale nie przyjęła części ustawień – kursant i tak może jechać."""
        with self.lock:
            if self.status != "service":
                return
            self.status, self.ready, self.problem = "stopped", True, problem
            self._event("serviced", compound=compound, reason=problem)

    def failed(self, reason):
        with self.lock:
            self.status = "failed"
            self.result = {"tyres": "failed", "compound": "", "reason": reason}
            self._event("failed", reason=reason)

    def _event(self, stage, **extra):
        self.updated = self.clock()
        self.events.append({"kind": "pit", "stage": stage, "request": dict(self.request or {}),
                            "reminders": self.reminders, **extra})

    def take_events(self):
        with self.lock:
            events, self.events = self.events, []
        return events

    def state(self):
        with self.lock:
            return {"status": self.status, "request": dict(self.request) if self.request else None,
                    "reminders": self.reminders, "result": self.result, "updated": self.updated,
                    "ready": self.ready, "problem": self.problem}


def pit_message(request):
    """Tekst w nakładce i w aplikacji RaceCoach w grze."""
    parts = []
    if request.get("tyres"):
        parts.append(f"opony {request['tyres']}")
    if request.get("refuel"):
        parts.append("tankowanie do pełna")
    if request.get("fuel"):
        parts.append(f"paliwo {request['fuel']} l")
    if request.get("setup"):
        from .voice import setup_words
        parts.append(", ".join(setup_words(request["setup"])))
    if request.get("repair"):
        parts.append("naprawa")
    if request.get("auto"):
        text = "ZJEDŹ DO BOKSU I STAŃ" + (": " + ", ".join(parts) + " – zrobi to agent" if parts else "")
    else:
        text = "ZJEDŹ DO BOKSU" + (": " + ", ".join(parts) if parts else "")
    note = " ".join(str(request.get("note") or "").split())
    return f"{text} · {note}" if note else text


class LiveCar:
    """Stan auta w trakcie jazdy dla jednej próby: asysty, wezwanie do boksu i ostatni odczyt."""

    def __init__(self, assists, pit=None, compounds=None, sender=None):
        self.assists, self.pit = assists, pit or PitCall()
        self.compound = ""
        self.compounds = list(compounds or [])   # [{"index", "name", "short"}] – do automatycznej zmiany opon
        self.sender = sender                     # KeySender: po przeładowaniu gry nowy proces
        self.fuel = None
        self.max_fuel = None
        self.guide = None            # droga do boksu (pitlane.pit_guide) albo None
        self.pit_entry_m = None      # metry do wjazdu do alei po wezwaniu
        self.box = None              # położenie własnego stanowiska w alei [x, z]
        self.setup = []              # ustawienia z menu setupu, które udostępnia auto (z gry przez CSP)

    def set_pid(self, pid):
        if self.sender is not None:
            self.sender.pid = pid

    def take_events(self):
        return self.assists.take_events() + self.pit.take_events()

    def pit_overlay(self):
        """Wskazówka drogi do boksu dla nakładek (tylko w trakcie wezwania)."""
        pit = self.pit.state()
        if pit["status"] not in ("called", "pitlane", "service", "stopped"):
            return None
        out = {"active": True, "status": pit["status"], "ready": pit["ready"], "tyres": (pit["request"] or {}).get("tyres", ""),
               "entry_m": self.pit_entry_m if pit["status"] == "called" else None}
        if self.guide:
            out["path"] = self.guide["map"]
        out["box"] = self.box
        return out

    def state(self):
        return {"assists": self.assists.state(), "pit": self.pit.state(), "compound": self.compound,
                "compounds": [{"short": c["short"], "name": c["name"]} for c in self.compounds], "setup": self.setup,
                "fuel": self.fuel, "max_fuel": self.max_fuel}


# ------------------------------------------------------------------ automatyczna zmiana opon w boksie
def _clean(value):
    return (value or "").split(";", 1)[0].strip()


def read_compounds(game_dir, car):
    """Mieszanki z rozpakowanych danych auta (``data/tyres.ini``): indeks 0 = [FRONT], n = [FRONT_n].

    Zaszyfrowanego ``data.acd`` agent nie odczytuje – dane auta można rozpakować w Content Managerze.
    """
    path = Path(game_dir) / "content/cars" / car / "data/tyres.ini"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    result = []
    for match in re.finditer(r"^\s*\[FRONT(?:_(\d+))?\]\s*$", text, re.M):
        index = int(match.group(1) or 0)
        section = "FRONT" + (f"_{index}" if match.group(1) else "")
        name, short = _clean(ini_value(text, section, "NAME")), _clean(ini_value(text, section, "SHORT_NAME"))
        if name or short:
            result.append({"index": index, "name": name or short, "short": short or name})
    return sorted(result, key=lambda c: c["index"])


class CompoundCache:
    """Mieszanki poznane z gry (indeks z setupu → nazwa odczytana po wczytaniu) – dla aut bez tyres.ini."""

    def __init__(self, data_dir):
        self.path = Path(data_dir) / "compounds.json"

    def load(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def known(self, car):
        entries = self.load().get(car) or {}
        result = []
        for index, name in entries.items():
            short = (re.findall(r"\(([^)]+)\)", name) or [name])[-1]
            result.append({"index": int(index), "name": name, "short": short})
        return sorted(result, key=lambda c: c["index"])

    def learn(self, car, index, reported):
        if index is None or not reported:
            return
        data = self.load()
        data.setdefault(car, {})[str(int(index))] = reported
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


class GameCompounds:
    """Mieszanki opon odczytane z gry przez aplikację Lua RaceCoach Ghost (CSP: ac.getTyresName/LongName).

    Układ: int version; int count; int current; char shortName[16][16]; char longName[16][48].
    Indeks na liście = numer mieszanki w setupie ([TYRES] VALUE), od 0.
    """

    CHANNEL = "AcTools.CSP.Limited.RaceCoachCar"
    FORMAT = "<iii256s768s"

    def __init__(self, buffer=None):
        import mmap
        import struct
        self.struct = struct
        if buffer is None:
            if os.name != "nt":
                raise RuntimeError("Kanał CSP wymaga Windows")
            buffer = mmap.mmap(-1, struct.calcsize(self.FORMAT), tagname="Local\\" + self.CHANNEL)
        self.buffer = buffer

    def read(self):
        """[{"index", "name", "short"}] albo [] (aplikacja w grze jeszcze nie odczytała auta)."""
        version, count, _, shorts, longs = self.struct.unpack_from(self.FORMAT, self.buffer, 0)
        if version < 1 or not 0 < count <= 16:
            return []

        def text(raw, i, size):
            return raw[i * size:(i + 1) * size].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        result = []
        for i in range(count):
            short, name = text(shorts, i, 16), text(longs, i, 48)
            if short:
                result.append({"index": i, "name": name or short, "short": short})
        return result

    def close(self):
        if hasattr(self.buffer, "close"):
            self.buffer.close()


def compounds_for(game_dir, data_dir, car):
    found = read_compounds(game_dir, car)
    if found:
        return found
    return CompoundCache(data_dir).known(car)


def match_compound(compounds, requested):
    """Indeks mieszanki po skrócie albo nazwie (np. „H”, „Hard”, „Hard (H)”) albo None."""
    wanted = (requested or "").strip().lower()
    if not wanted:
        return None
    for c in compounds:
        if wanted in (c["short"].lower(), c["name"].lower()) or compound_matches(c["name"], wanted):
            return c["index"]
    return None


class SetupFile:
    """Setup RaceCoach dla zmiany w boksie: ``Documents/Assetto Corsa/setups/<auto>/generic/racecoach_pit.ini``.

    Tylko wpisy, które zmieniamy (``[TYRES] VALUE`` = indeks mieszanki, ``[FUEL] VALUE`` = litry); plik
    usuwany po sesji (albo przywracany, jeśli ktoś miał plik o tej nazwie).
    """

    NAME = "racecoach_pit.ini"

    def __init__(self, documents, data_dir):
        self.documents, self.data_dir = Path(documents), Path(data_dir)
        self.marker = self.data_dir / "setup.written"
        self.backup = self.data_dir / "setup.ini.backup"

    def path(self, car):
        return self.documents / "setups" / car / "generic" / self.NAME

    def pending_restore(self):
        return self.marker.exists()

    def write(self, car, values):
        path = self.path(car)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.marker.exists():
            if path.exists():
                shutil.copy2(path, self.backup)
            self.marker.write_text(str(path), encoding="utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(f"[{section}]\nVALUE={int(round(value))}\n\n" for section, value in values.items())
        path.write_text(text, encoding="utf-8")
        return path

    def race_keys(self, car):
        """Wpisy [CAR_0] w race.ini jak w Content Managerze (SETUP + pełna ścieżka dla CSP)."""
        return {"SETUP": f"generic/{self.NAME}", "_EXT_SETUP_FILENAME": str(self.path(car))}

    def restore(self):
        if not self.marker.exists():
            return
        path = Path(self.marker.read_text(encoding="utf-8").strip())
        if self.backup.exists():
            shutil.copy2(self.backup, path)
            self.backup.unlink()
        elif path.exists():
            path.unlink()
        self.marker.unlink()


def locked_assists(settings):
    """Asysty zablokowane ustawieniami auta sesji: „wył.” albo „wymuszone” nie da się zmieniać na żywo."""
    settings = settings or {}
    return {a: settings.get(a) for a in ASSISTS if settings.get(a) in ("off", "on")}
