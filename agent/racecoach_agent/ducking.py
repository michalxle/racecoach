"""Ściszanie dźwięku gry na czas komunikatu głosowego (ducking).

Głośność samej gry (proces ``acs.exe``) w mikserze Windows jest na chwilę obniżana do ``level`` dotychczasowej
wartości (Core Audio, ISimpleAudioVolume przez pakiet ``pycaw``) i płynnie przywracana po komunikacie.
Inne programy i głośność systemu się nie zmieniają.

Windows zapamiętuje głośność aplikacji w mikserze także po jej zamknięciu, więc przed ściszeniem
zapisujemy oryginalną wartość w pliku; gdyby agent zakończył się w trakcie komunikatu, przy następnym
uruchomieniu (albo następnym komunikacie) głośność wraca do zapisanej.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from pathlib import Path

log = logging.getLogger("racecoach.voice")

GAME_PROCESS = "acs.exe"
FADE_DOWN_S = 0.15
FADE_UP_S = 0.5
STEPS = 6


class Ducker:
    def __init__(self, data_dir=None, level=0.25, process=GAME_PROCESS):
        self.level = max(0.0, min(1.0, float(level)))
        self.process = process.lower()
        self.file = Path(data_dir) / "duck.json" if data_dir else None
        self.saved = []           # [(ISimpleAudioVolume, oryginalna głośność)]
        self.available = None     # None = jeszcze nie sprawdzono
        self.com_ready = False

    @property
    def enabled(self):
        return self.level < 1.0

    def run(self, calls):
        """Wątek ściszania: obiekty miksera Windows działają tylko w wątku, który je utworzył."""
        while True:
            action, done = calls.get()
            getattr(self, action)()
            done.set()

    def _sessions(self):
        if self.available is False:
            return []
        try:
            if not self.com_ready:
                import comtypes
                comtypes.CoInitialize()       # wątek mowy: COM inicjowany raz
                self.com_ready = True
            from pycaw.pycaw import AudioUtilities
            self.available = True
        except Exception as exc:              # brak pycaw albo Core Audio
            if self.available is None:
                log.info("Ściszanie gry na czas komunikatów niedostępne (%s) – pakiet: pip install -e \"./agent[voice]\"", exc)
            self.available = False
            return []
        result = []
        for session in AudioUtilities.GetAllSessions():
            try:
                if session.Process and session.Process.name().lower() == self.process:
                    result.append(session.SimpleAudioVolume)
            except Exception:
                continue
        return result

    @staticmethod
    def _fade(volume, start, end, seconds):
        for step in range(1, STEPS + 1):
            volume.SetMasterVolume(start + (end - start) * step / STEPS, None)
            time.sleep(seconds / STEPS)

    def recover(self):
        """Przywraca głośność zapisaną przed ściszeniem, jeśli poprzednio nie wróciła (np. awaria agenta)."""
        if not self.file or not self.file.exists():
            return
        try:
            original = float(json.loads(self.file.read_text(encoding="utf-8"))["volume"])
            for volume in self._sessions():
                volume.SetMasterVolume(original, None)
            self.file.unlink(missing_ok=True)
        except Exception:
            log.debug("Nie udało się przywrócić głośności gry", exc_info=True)

    def duck(self):
        if not self.enabled or self.saved:
            return
        self.recover()
        try:
            for volume in self._sessions():
                original = volume.GetMasterVolume()
                self.saved.append((volume, original))
                if self.file:
                    self.file.parent.mkdir(parents=True, exist_ok=True)
                    self.file.write_text(json.dumps({"volume": original}), encoding="utf-8")
                self._fade(volume, original, original * self.level, FADE_DOWN_S)
        except Exception:
            log.debug("Ściszanie gry nie powiodło się", exc_info=True)

    def restore(self):
        saved, self.saved = self.saved, []
        for volume, original in saved:
            try:
                self._fade(volume, original * self.level, original, FADE_UP_S)
                volume.SetMasterVolume(original, None)
            except Exception:
                log.debug("Przywrócenie głośności gry nie powiodło się", exc_info=True)
        if saved and self.file:
            self.file.unlink(missing_ok=True)


class SharedDucker:
    """Jedno ściszanie dla komunikatów trenera i rozmowy z instruktorem: gra wraca do głośności, gdy nikt już nie mówi."""

    def __init__(self, ducker):
        self.ducker, self.calls, self.holders = ducker, queue.Queue(), set()
        self.lock = threading.Lock()
        threading.Thread(target=ducker.run, args=(self.calls,), daemon=True, name="ducking").start()

    def _call(self, action, wait):
        done = threading.Event()
        self.calls.put((action, done))
        if wait:
            done.wait(1)

    def duck(self, who="voice"):
        with self.lock:
            first = not self.holders
            self.holders.add(who)
            if first:
                self._call("duck", True)

    def restore(self, who="voice"):
        with self.lock:
            if who in self.holders:
                self.holders.discard(who)
                if not self.holders:
                    self._call("restore", False)
