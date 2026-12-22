"""Nakładki rysowane przez samą grę – aplikacja Lua RaceCoach Ghost (hud.lua, minimap.lua, panels.lua).

Przezroczyste okno nad grą (window.py) potrafi na słabszych komputerach zgubić klatkę i wtedy znika całe, razem z tłem
okienek. Okienko narysowane przez grę jest częścią jej obrazu, więc nie może zniknąć osobno. Agent podaje tylko gotowe
wartości (te same co na stronie nakładek) przez pamięć współdzieloną, 20 razy na sekundę. Gra odsyła licznik życia:
dopóki rośnie, okno nad grą i aplikacje Python są schowane; bez niego (np. brak CSP) pokazują wszystko jak dotąd.
Zasłonę na czas przeładowania gry w boksie zawsze pokazuje okno, bo gry wtedy nie ma.
"""
from __future__ import annotations

import json
import logging
import math
import mmap
import os
import re
import struct
import threading
import time

log = logging.getLogger("racecoach.overlay")
CHANNEL = "AcTools.CSP.Limited.RaceCoachHud2"
VERSION = 2
# Okienka i napisy na środku ekranu (nazwy jak w overlay.html).
WIDGETS = ("w-delta", "w-times", "w-race", "w-map", "w-tips", "w-msg", "countdown", "focus-hint")
FIELDS = ("version", "heartbeat", "drawn", "active", "show_time", "show_delta", "delta_ms", "last_ms", "last_valid",
          "best_ms", "pb_ms", "void_ms", "text_id", "board_id", "focus_lost")
FORMAT = "<iiiiiifiiiiiiii"
DRAWN_AT = 8
TEXTS = (("lap", 48), ("stage", 24), ("versus", 64), ("reason", 96), ("pit", 96))
TEXTS_AT = struct.calcsize(FORMAT)
BOARD_AT = TEXTS_AT + sum(size for _, size in TEXTS)
BOARD_SIZE = 16384         # wyścig, wskazówki, wiadomości i odliczanie jako JSON; zmieniają się rzadko
SIZE = BOARD_AT + BOARD_SIZE
START_S = 2.5              # jak długo świeci napis START!
PERIOD_S = .05
STAGE = {"practice": "ROZGRZEWKA", "qualify": "KWALIFIKACJE", "race": "WYŚCIG"}


def pit_text(pit):
    if not pit:
        return ""
    if pit.get("status") == "called":
        entry = pit.get("entry_m")
        return "ZJEDŹ DO BOKSU" if entry is None else "ZJAZD DO BOKSU" if entry == 0 else f"BOKS → {entry} m"
    if pit.get("status") == "pitlane":
        return "ALEJA – JEDŹ DO SWOJEGO STANOWISKA"
    if pit.get("status") == "service":
        return "ZMIANA W BOKSIE…"
    return "GOTOWE – WYJEDŹ Z BOKSU" if pit.get("ready") else "JESTEŚ W BOKSIE – WYBIERZ ZMIANY W MENU"


def _car(car):
    if not car:
        return None
    gap = car.get("gap_s")
    return {"name": str(car.get("name") or ""), "gap": "—" if gap is None else f"{gap:.1f} s".replace(".", ",")}


def _race(race):
    table, stage, left = race.get("table") or {}, race.get("stage"), ""
    if stage == "race":
        laps = max(0, (race.get("laps") or 0) - (race.get("count") or 0))
        left = "META" if race.get("done") else "OSTATNIE OKR." if laps == 1 else f"JESZCZE {laps} OKR."
    elif stage == "qualify" and race.get("left_s") is not None:
        left = f"{race['left_s'] // 60}:{race['left_s'] % 60:02d}"
    notes = [f"Kary +{table['penalty_s']} s"] if table.get("penalty_s") else []
    if race.get("stop") is not None and (race["stop"] or stage == "race"):
        notes.append("Postój zaliczony" if race["stop"] else "Wymagany postój w boksie")
    position = table.get("position")
    return {"title": STAGE.get(stage, "WYŚCIG"), "left": left, "place": str(position) if position else "—",
            "of": f"z {table.get('drivers')}" if position else "", "ahead": _car(table.get("ahead")), "behind": _car(table.get("behind")),
            "note": " · ".join(notes)}


def board(state, big=None):
    """Teksty okienek Wyścig, Wskazówki i Instruktor oraz napis na środku ekranu (``big``: [rodzaj, tekst])."""
    session, tips, message = state.get("session") or {}, state.get("tips"), state.get("message")
    goal, pit = session.get("goal"), state.get("pit")
    cut = lambda value: str(value or "")[:400]  # noqa: E731
    data = {"message": {
        "goal": cut(f"Cel: {goal}" if goal else session.get("exercise")),
        "targets": [{"text": cut(t.get("text")), "value": cut(t.get("value")), "done": bool(t.get("done"))} for t in (state.get("targets") or [])[:10]],
        "text": cut(message["text"]) if message else "" if goal or pit else "Brak wiadomości.",
        "id": str(message["id"]) if message else "", "dim": not (goal or message or pit)}}
    if state.get("race"):
        data["race"] = {key: value for key, value in _race(state["race"]).items() if value is not None}
    if tips:
        # Znacznik ze streszczeniem: w nowej jeździe okrążenia liczą się od początku.
        data["tips"] = {"title": f"{'PRÓBA' if tips.get('drill') else 'PO OKRĄŻENIU'} {tips.get('lap_no')}", "summary": cut(tips.get("summary")),
                        "id": f"{tips.get('lap_no')} {cut(tips.get('summary'))}",
                        "lines": [{"corner": str(line.get("corner") or ""), "text": cut(re.sub(r"^Zakręt \d+, ", "", line.get("text") or ""))}
                                  for line in (tips.get("lines") or [])[:8]]}
    if big:
        data["big"] = {"kind": big[0], "text": big[1]}
    return data


class Countdown:
    """Oczekiwanie na sygnał instruktora, odliczanie i START! (jak renderCountdown w overlay.js)."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.start_until = clock, 0.0

    def text(self, race):
        if not race or "waiting" not in race or race.get("stage") == "qualify":
            return None
        if race["waiting"]:
            return "wait", "Czekaj na sygnał startu"
        if (race.get("go_in") or 0) > 0:
            self.start_until = self.clock() + START_S
            return "count", str(math.ceil(race["go_in"]))
        return ("go", "START!") if self.clock() < self.start_until else None


def view(state):
    """Wartości okienek z tego samego stanu i według tych samych zasad co strona nakładek (overlay.js, renderStatic)."""
    live, race = state.get("live") or {}, state.get("race") or {}
    best, void, delta = live.get("best_ms"), live.get("void") or {}, live.get("delta_ms")
    if void and best and void["time_ms"] >= best:
        void = {}
    if not state.get("active"):
        lap = "BRAK SESJI"
    elif race.get("waiting"):
        lap = STAGE.get(race.get("stage"), "ROZGRZEWKA")
    elif race.get("laps"):
        lap = f"OKRĄŻENIE {min((race.get('count') or 0) + 1, race['laps'])}/{race['laps']}"
    else:
        lap = f"OKRĄŻENIE {(live.get('lap_no') or 0) + 1}"
    return {"active": bool(state.get("active")), "show_time": state.get("state") in ("on_track", "in_pit"),
            "show_delta": delta is not None and state.get("state") == "on_track", "delta_ms": delta or 0.0,
            "last_ms": live.get("last_ms") or 0, "last_valid": live.get("last_valid") is not False,
            "best_ms": best or 0, "pb_ms": state.get("pb_ms") or 0, "void_ms": void.get("time_ms") or 0,
            "lap": lap, "stage": "META" if race.get("done") else "WYŚCIG" if race and not race.get("waiting") else "",
            "versus": f"VS {state['ref']['label'].upper()}" if state.get("ref") else "", "reason": void.get("reason") or "",
            "pit": pit_text(state.get("pit")), "focus_lost": bool(state.get("focus_lost") and not state.get("curtain"))}


def _text(value, size):
    """UTF-8 z zerem na końcu; przycięcie nie może przeciąć polskiej litery."""
    return value.encode("utf-8")[:size - 1].decode("utf-8", "ignore").encode("utf-8").ljust(size, b"\0")


class HudChannel:
    def __init__(self, buffer=None, clock=time.monotonic):
        if buffer is None:
            if os.name != "nt":
                raise RuntimeError("Kanał CSP wymaga Windows")
            buffer = mmap.mmap(-1, SIZE, tagname="Local\\" + CHANNEL)
        self.buffer, self.clock = buffer, clock
        self.texts = self.board = None
        self.heartbeat, self.text_id, self.board_id = self._int(4), self._int(48), self._int(52)
        self.seen, self.seen_at = self._int(DRAWN_AT), None

    def _int(self, at):
        return struct.unpack_from("<i", self.buffer, at)[0]

    def write(self, data, texts_board=None):
        texts = b"".join(_text(data[name], size) for name, size in TEXTS)
        if texts != self.texts:
            self.buffer[TEXTS_AT:BOARD_AT] = texts
            self.texts, self.text_id = texts, self.text_id % 2_000_000_000 + 1
        if texts_board is not None and texts_board != self.board:
            encoded = json.dumps(texts_board, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(encoded) < BOARD_SIZE:
                self.buffer[BOARD_AT:BOARD_AT + len(encoded) + 1] = encoded + b"\0"
                self.board_id = self.board_id % 2_000_000_000 + 1
            self.board = texts_board
        self.heartbeat = self.heartbeat % 2_000_000_000 + 1
        # Pole „drawn” należy do gry, dlatego omijamy je przy zapisie.
        struct.pack_into("<iii", self.buffer, 12, *(int(data[k]) for k in ("active", "show_time", "show_delta")))
        struct.pack_into("<fiiiiiiii", self.buffer, 24, data["delta_ms"],
                         *(int(data[k]) for k in ("last_ms", "last_valid", "best_ms", "pb_ms", "void_ms")), self.text_id, self.board_id,
                         int(data["focus_lost"]))
        struct.pack_into("<ii", self.buffer, 0, VERSION, self.heartbeat)

    def drawn(self):
        """Czy gra rysuje okienka (jej licznik zmienił się w ostatnich 3 s; słabszy komputer potrafi stanąć na chwilę)."""
        value = self._int(DRAWN_AT)
        if value != self.seen:
            self.seen, self.seen_at = value, self.clock()
        return self.seen_at is not None and self.clock() - self.seen_at < 3

    def close(self):
        if hasattr(self.buffer, "close"):
            self.buffer.close()


class InGameHud:
    """Wątek podający grze wartości okienek w trakcie jazdy."""

    def __init__(self, state, channel_factory=HudChannel):
        self.state, self.channel_factory = state, channel_factory
        self.widgets = ()        # okienka, które rysuje teraz gra
        self.stopped, self.thread = threading.Event(), None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stopped.clear()
        self.thread = threading.Thread(target=self.run, daemon=True, name="overlay-in-game")
        self.thread.start()

    def run(self):
        try:
            channel = self.channel_factory()
        except (OSError, RuntimeError) as exc:
            log.warning("Nakładki w grze niedostępne (%s) – działa okno nad grą", exc)
            return
        countdown = Countdown()
        try:
            while not self.stopped.wait(PERIOD_S):
                try:
                    state = self.state()
                    channel.write(view(state), board(state, countdown.text(state.get("race"))))
                except Exception:
                    log.debug("Nakładki w grze: nie udało się podać wartości", exc_info=True)
                widgets = WIDGETS if channel.drawn() else ()
                if widgets != self.widgets:
                    self.widgets = widgets
                    log.info("Nakładki: %s", "rysuje gra" if widgets else "okno nad grą")
        finally:
            self.widgets = ()
            channel.close()

    def stop(self):
        self.stopped.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=2)
