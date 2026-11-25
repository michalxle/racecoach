"""Komunikaty głosowe trenera na stanowisku.

Krótkie polecenia po okrążeniu („Zakręt 3 – hamuj później”) i wiadomości instruktora, czytane
w osobnym wątku, żeby gra i nagrywanie nie czekały na mowę.

Głos (od najlepszego):
1. neuronowy głos Microsoft (Zofia albo Marek) przez pakiet ``edge-tts`` – naturalny, wymaga
   internetu; nagrane frazy trafiają do pamięci podręcznej i przy powtórce nie potrzebują sieci,
2. syntezator Windows (SAPI) z najlepszym zainstalowanym polskim głosem – działa bez internetu.
Gdy głos neuronowy zawiedzie (brak sieci lub pakietu), agent przez kilka minut używa syntezatora
Windows i potem próbuje ponownie.
"""
from __future__ import annotations

import hashlib
import logging
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("racecoach.voice")

VOICES = {"zofia": "pl-PL-ZofiaNeural", "marek": "pl-PL-MarekNeural"}
RATE = "-4%"          # odrobinę wolniej niż domyślnie – wyraźniej przy hałasie i skupieniu na jeździe
NEURAL_RETRY_S = 300  # po awarii głosu neuronowego: ile sekund używać syntezatora Windows

# Wskazówki trenera (coach._explain) → krótkie polecenie do powiedzenia w trakcie jazdy.
HINTS = [
    (r"hamujesz\b.*za wcześnie", "hamuj później"),
    (r"za późne hamowanie", "hamuj wcześniej i wnieś więcej prędkości"),
    (r"w apeksie o \d+ km/h wolniej", "puść hamulec wcześniej, więcej prędkości w zakręcie"),
    (r"pełny gaz ok\. \d+ m później", "wcześniej na gaz"),
    (r"brak pełnego gazu", "na wyjściu pełny gaz"),
    (r"tracisz na całej długości", "płynniej przez cały zakręt"),
]


def short_tip(line):
    """Wskazówka trenera → krótka fraza do przeczytania."""
    corner = line.get("corner")
    text = str(line.get("text", ""))
    for pattern, phrase in HINTS:
        if re.search(pattern, text, re.I):
            return f"Zakręt {corner}: {phrase}." if corner else phrase.capitalize() + "."
    # Nieznany format: tylko pierwsze zdanie, bez numeru zakrętu i straty z nagłówka.
    text = re.sub(r"^Zakręt \d+,\s*", "", text)
    text = re.sub(r"strata [\d,.]+ s\s*[–-]?\s*", "", text).strip(" –-")
    text = text.split(". ")[0].rstrip(".")
    return f"Zakręt {corner}: {text}." if corner and text else (text + "." if text else "")


def seconds(value_ms):
    """0,31 s → „trzy dziesiąte sekundy” byłoby za długie; neuronowy głos dobrze czyta „0,3 sekundy”."""
    value = abs(value_ms) / 1000
    return f"{value:.1f}".replace(".", ",") + " sekundy" if value < 10 else f"{value:.0f} sekund"


def lap_phrase(tips):
    """Co powiedzieć po okrążeniu (albo None, gdy nie ma nic wartego przerwania jazdy)."""
    if not tips or tips.get("insufficient"):
        return None
    delta = tips.get("delta_ms")
    summary = str(tips.get("summary", ""))
    if summary.startswith("Lepiej") and delta is not None:
        return f"Świetne okrążenie, szybciej o {seconds(delta)}."
    lines = tips.get("lines") or []
    if lines:
        return short_tip(lines[0])
    return None


def cache_name(voice, text):
    return hashlib.sha1(f"{voice}|{RATE}|{text}".encode("utf-8")).hexdigest()[:20] + ".mp3"


class Speaker:
    def __init__(self, data_dir=None, voice="zofia", runner=None):
        self.queue = queue.Queue(maxsize=5)
        self.enabled = False
        self.voice = voice if voice in VOICES or voice == "system" else "zofia"
        self.cache = Path(data_dir) / "voice-cache" if data_dir else None
        self.neural_failed_at = None
        self.runner = runner or self._speak
        threading.Thread(target=self._loop, daemon=True, name="voice").start()

    def say(self, text):
        if not self.enabled or not text:
            return
        try:
            self.queue.put_nowait(str(text)[:200])
        except queue.Full:
            log.debug("Kolejka mowy pełna – pomijam: %s", text)

    def _loop(self):
        while True:
            text = self.queue.get()
            try:
                self.runner(text)
            except Exception as exc:  # brak syntezatora nie może przerwać sesji
                log.warning("Komunikat głosowy niedostępny: %s", exc)

    # ------------------------------------------------------------------ silniki
    def _speak(self, text):
        if os.name != "nt":
            return
        if self.voice in VOICES and self.cache is not None and not self._neural_paused():
            try:
                self._play_mp3(self._neural_file(text))
                return
            except Exception as exc:
                self.neural_failed_at = time.monotonic()
                log.warning("Głos neuronowy niedostępny (%s) – używam syntezatora Windows", exc)
        self._speak_sapi(text)

    def _neural_paused(self):
        return self.neural_failed_at is not None and time.monotonic() - self.neural_failed_at < NEURAL_RETRY_S

    def _neural_file(self, text):
        """Plik mp3 z frazą: z pamięci podręcznej albo nagrany teraz głosem neuronowym."""
        target = self.cache / cache_name(self.voice, text)
        if target.exists() and target.stat().st_size > 0:
            return target
        import edge_tts  # pakiet opcjonalny: pip install -e "./agent[voice]"
        self.cache.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".part")
        edge_tts.Communicate(text, VOICES[self.voice], rate=RATE, connect_timeout=4, receive_timeout=10).save_sync(str(temporary))
        temporary.replace(target)
        self._trim_cache()
        return target

    def _trim_cache(self, keep=400):
        files = sorted(self.cache.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
        for old in files[:-keep]:
            old.unlink(missing_ok=True)

    @staticmethod
    def _play_mp3(path):
        """Odtwarzanie mp3 przez Windows MCI (bez dodatkowych pakietów); czeka na koniec frazy."""
        import ctypes

        mci = ctypes.windll.winmm.mciSendStringW
        alias = "racecoach_voice"

        def send(command):
            error = mci(command, None, 0, None)
            if error:
                raise RuntimeError(f"MCI {error}: {command.split()[0]}")

        send(f'open "{path}" type mpegvideo alias {alias}')
        try:
            send(f"play {alias} wait")
        finally:
            mci(f"close {alias}", None, 0, None)

    @staticmethod
    def _speak_sapi(text):
        safe = text.replace("'", "''")
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'pl-PL' } | "
                  "Sort-Object { $_.VoiceInfo.Name -notmatch 'Paulina' } | Select-Object -First 1; "
                  "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; $s.Rate = 0; $s.Volume = 100; $s.Speak('" + safe + "')")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       creationflags=0x08000000, timeout=20, check=False)
