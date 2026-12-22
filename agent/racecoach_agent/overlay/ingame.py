"""Nakładki rysowane przez samą grę (próba: Delta, Czasy i Minimapa) – aplikacja Lua RaceCoach Ghost, plik hud.lua.

Przezroczyste okno nad grą (window.py) potrafi na słabszych komputerach zgubić klatkę i wtedy znika całe, razem z tłem
okienek. Okienko narysowane przez grę jest częścią jej obrazu, więc nie może zniknąć osobno. Agent podaje tylko gotowe
wartości (te same co na stronie nakładek) przez pamięć współdzieloną, 20 razy na sekundę. Gra odsyła licznik życia:
dopóki rośnie, okno nad grą i aplikacje Python chowają te same okienka; bez niego (np. brak CSP) pokazują je jak dotąd.
"""
from __future__ import annotations

import logging
import mmap
import os
import struct
import threading
import time

log = logging.getLogger("racecoach.overlay")
CHANNEL = "AcTools.CSP.Limited.RaceCoachHud"
VERSION = 1
WIDGETS = ("w-delta", "w-times", "w-map")
FIELDS = ("version", "heartbeat", "drawn", "active", "show_time", "show_delta", "delta_ms", "last_ms", "last_valid",
          "best_ms", "pb_ms", "void_ms", "text_id")
FORMAT = "<iiiiiifiiiiii"
DRAWN_AT = 8
TEXTS = (("lap", 48), ("stage", 24), ("versus", 64), ("reason", 96))
TEXTS_AT = struct.calcsize(FORMAT)
SIZE = TEXTS_AT + sum(size for _, size in TEXTS)
PERIOD_S = .05
STAGE = {"practice": "ROZGRZEWKA", "qualify": "KWALIFIKACJE", "race": "WYŚCIG"}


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
            "versus": f"VS {state['ref']['label'].upper()}" if state.get("ref") else "", "reason": void.get("reason") or ""}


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
        self.texts = None
        self.heartbeat, self.text_id = self._int(4), self._int(TEXTS_AT - 4)
        self.seen, self.seen_at = self._int(DRAWN_AT), None

    def _int(self, at):
        return struct.unpack_from("<i", self.buffer, at)[0]

    def write(self, data):
        texts = b"".join(_text(data[name], size) for name, size in TEXTS)
        if texts != self.texts:
            self.buffer[TEXTS_AT:SIZE] = texts
            self.texts, self.text_id = texts, self.text_id % 2_000_000_000 + 1
        self.heartbeat = self.heartbeat % 2_000_000_000 + 1
        # Pole „drawn” należy do gry, dlatego omijamy je przy zapisie.
        struct.pack_into("<iii", self.buffer, 12, *(int(data[k]) for k in ("active", "show_time", "show_delta")))
        struct.pack_into("<fiiiiii", self.buffer, 24, data["delta_ms"],
                         *(int(data[k]) for k in ("last_ms", "last_valid", "best_ms", "pb_ms", "void_ms")), self.text_id)
        struct.pack_into("<ii", self.buffer, 0, VERSION, self.heartbeat)

    def drawn(self):
        """Czy gra rysuje okienka (jej licznik zmienił się w ostatnich 2 s)."""
        value = self._int(DRAWN_AT)
        if value != self.seen:
            self.seen, self.seen_at = value, self.clock()
        return self.seen_at is not None and self.clock() - self.seen_at < 2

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
        try:
            while not self.stopped.wait(PERIOD_S):
                try:
                    channel.write(view(self.state()))
                except Exception:
                    log.debug("Nakładki w grze: nie udało się podać wartości", exc_info=True)
                widgets = WIDGETS if channel.drawn() else ()
                if widgets != self.widgets:
                    self.widgets = widgets
                    log.info("Delta, czasy i minimapa: %s", "rysuje gra" if widgets else "okno nad grą")
        finally:
            self.widgets = ()
            channel.close()

    def stop(self):
        self.stopped.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=2)
