"""Rozmowa z instruktorem na stanowisku: głos z panelu w głośnikach gry, odpowiedź z mikrofonu po przytrzymaniu przycisku.

Dźwięk idzie przez WinMM (bez dodatkowych pakietów) na domyślne urządzenia Windows: PCM 16 bit, mono, 16 kHz. Mikrofon jest włączony
tylko wtedy, gdy kursant trzyma przycisk „Rozmowa z instruktorem” (aplikacja Lua zapisuje talk.json). Niczego nie zapisujemy na dysku.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import threading
import time

import httpx

log = logging.getLogger("racecoach.intercom")

RATE = 16000
CHUNK_S = 0.1
SEND_CHUNKS = 2            # tyle porcji mikrofonu w jednej wysyłce (0,2 s)
MAX_TALK_S = 60            # zapomniany albo zacięty przycisk nie nadaje bez końca
QUIET_S = 0.6              # po takiej ciszy gra wraca do zwykłej głośności
LEAD = bytes(int(RATE * 0.12) * 2)      # chwila ciszy na początku wyrównuje odstępy między porcjami z sieci
WAVE_MAPPER = 0xFFFFFFFF
DONE = 1


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("tag", ctypes.c_ushort), ("channels", ctypes.c_ushort), ("rate", ctypes.c_uint), ("bytes", ctypes.c_uint),
                ("align", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("extra", ctypes.c_ushort)]


class WAVEHDR(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("length", ctypes.c_uint), ("recorded", ctypes.c_uint), ("user", ctypes.c_void_p),
                ("flags", ctypes.c_uint), ("loops", ctypes.c_uint), ("next", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


def _open(function):
    handle = ctypes.c_void_p()
    form = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
    error = function(ctypes.byref(handle), ctypes.c_uint(WAVE_MAPPER), ctypes.byref(form), None, None, 0)
    if error:
        raise OSError(f"urządzenie dźwiękowe niedostępne (WinMM {error})")
    return handle


def _header(buffer, size):
    return WAVEHDR(ctypes.cast(buffer, ctypes.c_void_p), size, 0, None, 0, 0, None, None)


def has_microphone():
    return os.name == "nt" and ctypes.windll.winmm.waveInGetNumDevs() > 0


class Player:
    """Głośniki: porcje są odtwarzane jedna po drugiej; pusty odtwarzacz zamyka urządzenie."""

    def __init__(self):
        self.mm = ctypes.windll.winmm
        self.handle = None
        self.playing = []

    def _size(self):
        return ctypes.sizeof(WAVEHDR)

    def write(self, pcm):
        if self.handle is None:
            self.handle = _open(self.mm.waveOutOpen)
            pcm = LEAD + pcm
        self.busy()
        buffer = ctypes.create_string_buffer(pcm, len(pcm))
        header = _header(buffer, len(pcm))
        self.mm.waveOutPrepareHeader(self.handle, ctypes.byref(header), self._size())
        self.mm.waveOutWrite(self.handle, ctypes.byref(header), self._size())
        self.playing.append((header, buffer))      # pamięć musi żyć do końca odtwarzania

    def busy(self):
        while self.playing and self.playing[0][0].flags & DONE:
            header, _ = self.playing.pop(0)
            self.mm.waveOutUnprepareHeader(self.handle, ctypes.byref(header), self._size())
        return bool(self.playing)

    def close(self):
        if self.handle is None:
            return
        self.mm.waveOutReset(self.handle)
        for header, _ in self.playing:
            self.mm.waveOutUnprepareHeader(self.handle, ctypes.byref(header), self._size())
        self.mm.waveOutClose(self.handle)
        self.handle, self.playing = None, []


def record(active):
    """Porcje z mikrofonu, dopóki active() jest prawdą."""
    mm, size = ctypes.windll.winmm, ctypes.sizeof(WAVEHDR)
    handle = _open(mm.waveInOpen)
    length = int(RATE * CHUNK_S) * 2
    buffers = []
    try:
        for _ in range(6):
            buffer = ctypes.create_string_buffer(length)
            header = _header(buffer, length)
            mm.waveInPrepareHeader(handle, ctypes.byref(header), size)
            mm.waveInAddBuffer(handle, ctypes.byref(header), size)
            buffers.append((header, buffer))
        mm.waveInStart(handle)
        turn = 0
        while active():
            header, buffer = buffers[turn % len(buffers)]
            if not header.flags & DONE:
                time.sleep(0.01)
                continue
            data = buffer.raw[:header.recorded]
            header.flags &= ~DONE
            header.recorded = 0
            mm.waveInAddBuffer(handle, ctypes.byref(header), size)
            turn += 1
            yield data
    finally:
        mm.waveInReset(handle)
        for header, _ in buffers:
            mm.waveInUnprepareHeader(handle, ctypes.byref(header), size)
        mm.waveInClose(handle)


class Intercom:
    """``speaker`` ścisza grę i milczy, gdy mówi instruktor; ``talk_file`` – stan przycisku z gry; ``driving`` – czy trwa jazda."""

    def __init__(self, speaker, driving, talk_file, player=None, recorder=record):
        self.speaker, self.driving, self.talk_file = speaker, driving, talk_file
        self.player, self.recorder = player, recorder
        self.stop = threading.Event()
        self.server = None
        self.epoch = 0
        self.unheard = False

    def disconnect(self):
        self.epoch += 1         # wątki poprzedniego połączenia kończą się same

    def connect(self, server, token):
        """Nowe połączenie kończy wątki poprzedniego (numer epoki)."""
        self.epoch += 1
        self.server = server
        for target, name in ((self.listen, "intercom-listen"), (self.answer, "intercom-talk")):
            threading.Thread(target=target, args=(self._client(server, token), self.epoch), daemon=True, name=name).start()

    @staticmethod
    def _client(server, token):
        return httpx.Client(base_url=server, headers={"Authorization": "Bearer " + token}, timeout=httpx.Timeout(5, read=30))

    def alive(self, epoch):
        return not self.stop.is_set() and epoch == self.epoch

    # ------------------------------------------------------------------ głos instruktora
    def listen(self, client, epoch):
        sounds = []
        ready = threading.Event()
        threading.Thread(target=self._play, args=(sounds, ready, epoch), daemon=True, name="intercom-play").start()
        after = None
        with client:
            while self.alive(epoch):
                try:
                    response = client.get("/api/agent/voice", params={} if after is None else {"after": after})
                    if response.status_code == 404:      # starsza centrala bez rozmowy
                        self.stop.wait(60)
                        continue
                    response.raise_for_status()
                    after = int(response.headers["X-Voice-Next"])
                    if response.content:
                        sounds.append(response.content)
                        ready.set()
                except (httpx.HTTPError, KeyError, ValueError) as exc:
                    log.debug("Rozmowa: brak połączenia (%s)", exc)
                    after = None
                    self.stop.wait(3)

    def _play(self, sounds, ready, epoch):
        player, quiet = self.player, None
        while self.alive(epoch):
            if not sounds:
                if quiet is None:
                    ready.wait(1)
                    ready.clear()
                    continue
                if player.busy():
                    quiet = time.monotonic()
                if time.monotonic() - quiet < QUIET_S:
                    time.sleep(0.03)
                    continue
                player.close()
                self.speaker.release("intercom")
                quiet = None
                continue
            try:
                if player is None:
                    player = Player()
                if quiet is None:
                    self.speaker.hold("intercom")
                player.write(sounds.pop(0))
                quiet = time.monotonic()
            except OSError as exc:
                log.warning("Nie słychać instruktora: %s", exc)
                sounds.clear()
                self.speaker.release("intercom")
                quiet = None
        if quiet is not None:
            player.close()
            self.speaker.release("intercom")

    # ------------------------------------------------------------------ odpowiedź kursanta
    def pressed(self):
        path = self.talk_file()
        if path is None or not self.driving():
            return False
        try:
            return bool(json.loads(path.read_text(encoding="utf-8")).get("on"))
        except (OSError, ValueError, AttributeError):
            return False

    def answer(self, client, epoch):
        with client:
            while self.alive(epoch):
                if not self.pressed():
                    self.stop.wait(0.06)
                    continue
                try:
                    self.say(client)
                except (OSError, httpx.HTTPError) as exc:
                    log.warning("Odpowiedź kursanta nie wyszła: %s", exc)
                if self.unheard:
                    self.unheard = False
                    self.speaker.say("Instruktor teraz nie słucha.", ttl=5, key="intercom", always=True)
                while self.alive(epoch) and self.pressed():      # po limicie czasu czekamy na puszczenie przycisku
                    self.stop.wait(0.1)

    def say(self, client):
        start, heard, pending = time.monotonic(), True, []
        self.speaker.hold("answer")
        try:
            for data in self.recorder(lambda: self.pressed() and time.monotonic() - start < MAX_TALK_S):
                pending.append(data)
                if len(pending) >= SEND_CHUNKS:
                    heard = self._send(client, pending)
                    pending = []
            if pending:
                heard = self._send(client, pending)
        finally:
            self.speaker.release("answer")
        self.unheard = not heard

    @staticmethod
    def _send(client, chunks):
        response = client.post("/api/agent/voice", content=b"".join(chunks), headers={"Content-Type": "application/octet-stream"})
        response.raise_for_status()
        return response.json().get("heard", True)

    def close(self):
        self.stop.set()
