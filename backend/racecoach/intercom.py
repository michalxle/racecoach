"""Rozmowa instruktora z kursantem: krótkie porcje dźwięku przechodzą przez centralę, nic nie jest nagrywane.

Dźwięk to PCM 16 bit, mono, 16 kHz. Panel wysyła porcje, gdy instruktor trzyma „Przytrzymaj i mów”, a stanowisko odbiera je
długim zapytaniem (bez dodatkowych portów w zaporze). W drugą stronę działa to tak samo, gdy kursant trzyma przycisk na kierownicy.
Porcje żyją kilka sekund tylko w pamięci.
"""
from __future__ import annotations

import asyncio
import base64
import threading
import time
from collections import deque

from fastapi import Depends, HTTPException, Query, Request, Response

from .accounts import PUBLIC_NAME
from .app import instructor, require_row, station

KEEP_S = 5.0            # starsza porcja jest już nieaktualna
WAIT_S = 20.0           # długie zapytanie: tyle czekamy na dźwięk
STEP_S = 0.03
MAX_CHUNK = 64_000      # 2 s dźwięku
HOLD_S = 1.5            # tyle po ostatniej porcji kanał należy jeszcze do tego, kto mówi
LISTENER_S = 30.0
PANEL = "panel"


class Hub:
    def __init__(self):
        self.lock = threading.Lock()
        self.channels = {}      # kanał → {"seq", "items": deque[(seq, czas, dane)], "owner": (kto, czas)}
        self.listened = {}      # kanał → czas ostatniego zapytania

    def _channel(self, name):
        return self.channels.setdefault(name, {"seq": 0, "items": deque(maxlen=200), "owner": None})

    def push(self, name, data, who=None):
        """Dodaje porcję; False, gdy na tym kanale mówi teraz ktoś inny."""
        now = time.monotonic()
        with self.lock:
            channel = self._channel(name)
            owner = channel["owner"]
            if who and owner and owner[0] != who and now - owner[1] < HOLD_S:
                return False
            channel["owner"] = (who, now)
            channel["seq"] += 1
            channel["items"].append((channel["seq"], now, data))
            return True

    def take(self, name, after):
        """(numer ostatniej porcji, nowe porcje). Nieznany numer (pierwsze pytanie, restart centrali) = zaczynamy od teraz."""
        now = time.monotonic()
        with self.lock:
            self.listened[name] = now
            channel = self._channel(name)
            if after is None or after > channel["seq"]:
                return channel["seq"], []
            return channel["seq"], [data for seq, at, data in channel["items"] if seq > after and now - at < KEEP_S]

    def has_listener(self, name):
        with self.lock:
            return time.monotonic() - self.listened.get(name, -LISTENER_S) < LISTENER_S


def register_intercom(app, db):
    hub = app.state.intercom = Hub()

    async def wait(request, name, after):
        start = time.monotonic()
        while True:
            seq, items = hub.take(name, after)
            if items or after is None or after > seq or time.monotonic() - start > WAIT_S or await request.is_disconnected():
                return seq, items
            await asyncio.sleep(STEP_S)

    async def sound(request):
        data = await request.body()
        if not data or len(data) > MAX_CHUNK or len(data) % 2:
            raise HTTPException(422, "Niepoprawna porcja dźwięku")
        return data

    @app.post("/api/voice/talk")
    async def talk(request: Request, to: str = Query(max_length=2000), actor=Depends(instructor)):
        """Porcja głosu instruktora do stanowisk (identyfikatory po przecinku)."""
        data = await sound(request)
        targets = list(dict.fromkeys(filter(None, to.split(","))))
        for station_id in targets:
            require_row(db, "stations", station_id)
        sent = [s for s in targets if hub.push("station:" + s, data, actor["id"])]
        if targets and not sent:
            raise HTTPException(409, "Na tym stanowisku mówi teraz inny instruktor")
        return {"sent": len(sent), "deaf": [s for s in sent if not hub.has_listener("station:" + s)]}

    @app.get("/api/voice/listen")
    async def listen(request: Request, after: int | None = None, actor=Depends(instructor)):
        seq, items = await wait(request, PANEL, after)
        return {"next": seq, "items": [{**who, "audio": base64.b64encode(data).decode()} for who, data in items]}

    @app.get("/api/agent/voice")
    async def station_listen(request: Request, after: int | None = None, source=Depends(station)):
        seq, items = await wait(request, "station:" + source["id"], after)
        return Response(b"".join(items), media_type="application/octet-stream", headers={"X-Voice-Next": str(seq)})

    @app.post("/api/agent/voice")
    async def station_talk(request: Request, source=Depends(station)):
        data = await sound(request)
        driver = db.one(f"SELECT {PUBLIC_NAME} AS name FROM attempts a JOIN users u ON u.id=a.trainee_id WHERE a.station_id=? "
                        "AND a.status IN ('ready','running') ORDER BY a.created DESC LIMIT 1", (source["id"],))
        hub.push(PANEL, ({"station_id": source["id"], "station": source["name"], "name": driver["name"] if driver else ""}, data))
        return {"heard": hub.has_listener(PANEL)}
