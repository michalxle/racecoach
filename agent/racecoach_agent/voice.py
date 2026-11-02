"""Komunikaty głosowe trenera na stanowisku (syntezator mowy Windows, System.Speech).

Krótkie zdania, np. „Zakręt 3 – hamuj później”, czytane po okrążeniu i przy wiadomości instruktora.
Kolejka w osobnym wątku – gra i nagrywanie nie czekają na mowę. Polski głos wymaga pakietu mowy pl-PL
w Windows; bez niego Windows użyje domyślnego głosu.
"""
from __future__ import annotations

import logging
import os
import queue
import re
import subprocess
import threading

log = logging.getLogger("racecoach.voice")

# Z opisu wskazówki trenera robimy polecenie: „hamujesz … za wcześnie” → „hamuj później” itd.
HINTS = [
    (r"hamujesz[^,.;]*za wcześnie", "hamuj później"),
    (r"hamujesz[^,.;]*za późno", "hamuj wcześniej"),
    (r"(za mała|zbyt mała|niższa) prędkość w (szczycie|apeksie)", "więcej prędkości w zakręcie"),
    (r"(za duża|zbyt duża|wyższa) prędkość w (szczycie|apeksie)", "wolniej w szczycie zakrętu"),
    (r"gaz[^,.;]*za późno", "wcześniej gaz"),
    (r"gaz[^,.;]*za wcześnie", "później gaz"),
]


def short_tip(line):
    """Wskazówka trenera → krótka fraza do przeczytania."""
    corner = line.get("corner")
    text = str(line.get("text", ""))
    for pattern, phrase in HINTS:
        if re.search(pattern, text, re.I):
            return f"Zakręt {corner} – {phrase}" if corner else phrase
    text = re.sub(r"^Zakręt \d+,\s*", "", text)
    text = re.sub(r"strata [\d,.]+ s\s*[–-]?\s*", "", text).strip(" –-")
    return f"Zakręt {corner} – {text}" if corner and text else text


def lap_phrase(tips):
    if not tips:
        return None
    if tips.get("insufficient"):
        return None
    lines = tips.get("lines") or []
    if lines:
        return short_tip(lines[0])
    summary = str(tips.get("summary", ""))
    return summary.split(".")[0] if summary.startswith("Lepiej") else None


class Speaker:
    def __init__(self, runner=None):
        self.queue = queue.Queue(maxsize=5)
        self.enabled = False
        self.runner = runner or self._speak_windows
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

    @staticmethod
    def _speak_windows(text):
        if os.name != "nt":
            return
        safe = text.replace("'", "''")
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'pl-PL' } | Select-Object -First 1; "
                  "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; $s.Rate = 1; $s.Speak('" + safe + "')")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       creationflags=0x08000000, timeout=20, check=False)
