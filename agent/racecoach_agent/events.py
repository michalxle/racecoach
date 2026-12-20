"""Kontakty z innymi autami i barierami oraz falstart zapisane przez aplikację Lua RaceCoach Ghost (pamięć współdzielona CSP)."""
from __future__ import annotations

import mmap
import os
import struct

CHANNEL = "AcTools.CSP.Limited.RaceCoachEvents"
SLOTS = 8
# int version; int counter; int kind[8]; float x[8]; float z[8]; float speed[8]; float progress[8]; int lap[8]; int other[8];
FORMAT = "<ii" + f"{SLOTS}i" + f"{SLOTS}f" * 4 + f"{SLOTS}i" * 2
# char name[8][48]: kierowca drugiego auta (od wersji 2 kanału).
NAME_BYTES = 48
NAMES_AT = struct.calcsize(FORMAT)
SIZE = NAMES_AT + SLOTS * NAME_BYTES
KINDS = {1: "contact_car", 2: "contact_wall", 3: "kerb", 4: "jump_start"}


class EventsChannel:
    def __init__(self, buffer=None):
        if buffer is None:
            if os.name != "nt":
                raise RuntimeError("Kanał CSP wymaga Windows")
            buffer = mmap.mmap(-1, SIZE, tagname="Local\\" + CHANNEL)
        self.buffer = buffer
        self.seen = None

    def read(self):
        """Nowe kontakty od poprzedniego odczytu (pierwszy odczyt tylko zapamiętuje licznik)."""
        values = struct.unpack_from(FORMAT, self.buffer, 0)
        version, counter = values[0], values[1]
        if version < 1:
            return []
        if self.seen is None or counter < self.seen:
            self.seen = counter
            return []
        columns = [values[2 + SLOTS * i: 2 + SLOTS * (i + 1)] for i in range(7)]
        kind, x, z, speed, progress, lap, other = columns
        out = []
        for index in range(max(self.seen, counter - SLOTS), counter):
            slot = index % SLOTS
            if kind[slot] not in KINDS:
                continue
            name = ""
            if version >= 2 and kind[slot] == 1 and len(self.buffer) >= SIZE:
                start = NAMES_AT + slot * NAME_BYTES
                name = bytes(self.buffer[start:start + NAME_BYTES]).split(b"\0", 1)[0].decode("utf-8", "ignore").strip()
            out.append({"kind": KINDS[kind[slot]], "lap_no": int(lap[slot]) + 1, "progress": round(min(1, max(0, progress[slot])), 4),
                        "x": round(x[slot], 2), "z": round(z[slot], 2), "speed": round(speed[slot], 1), "other": name})
        self.seen = counter
        return out

    def close(self):
        if hasattr(self.buffer, "close"):
            self.buffer.close()
