"""Read-only AC 1.x SDK layout. UTF-16 types keep offsets portable in tests.

The named mappings are opened, never created. This module is not the ACC SDK.
"""
from __future__ import annotations

import ctypes as C
import os

I, F = C.c_int32, C.c_float
S15, S33 = C.c_uint16 * 15, C.c_uint16 * 33
V3, V4 = F * 3, F * 4


def text(array):
    return bytes(array).decode("utf-16-le").split("\0", 1)[0]


def same_id(actual, expected):
    """Identyfikator z gry zgodny ze scenariuszem; pola gry mieszczą 33 znaki, dłuższe nazwy są ucięte."""
    return actual == expected or (len(actual) >= 32 and expected.startswith(actual))


class Physics(C.LittleEndianStructure):
    _pack_ = 4
    _fields_ = [("packet_id", I), ("gas", F), ("brake", F), ("fuel", F), ("gear", I), ("rpm", I),
                ("steer", F), ("speed", F), ("velocity", V3), ("acceleration", V3),
                ("wheel_slip", V4), ("wheel_load", V4), ("wheel_pressure", V4), ("wheel_angular", V4),
                ("tyre_wear", V4), ("tyre_dirt", V4), ("tyre_temp", V4), ("camber", V4), ("suspension", V4),
                ("drs", F), ("tc", F), ("heading", F), ("pitch", F), ("roll", F), ("cg_height", F),
                ("damage", F * 5), ("tyres_out", I), ("pit_limiter", I), ("abs", F),
                ("kers_charge", F), ("kers_input", F), ("auto_shifter", I), ("ride_height", F * 2), ("turbo", F),
                ("ballast", F), ("air_density", F), ("air_temp", F), ("road_temp", F)]


class Graphics(C.LittleEndianStructure):
    _pack_ = 4
    _fields_ = [("packet_id", I), ("status", I), ("session", I), ("current_time", S15), ("last_time", S15),
                ("best_time", S15), ("split", S15), ("laps", I), ("position", I), ("current_ms", I), ("last_ms", I),
                ("best_ms", I), ("time_left", F), ("distance", F), ("in_pits", I), ("sector", I), ("last_sector_ms", I),
                ("number_of_laps", I), ("tyre_compound", S33), ("replay_multiplier", F), ("progress", F),
                ("coordinates", V3), ("penalty_time", F), ("flag", I), ("ideal_line", I), ("in_pitlane", I), ("grip", F)]


class Static(C.LittleEndianStructure):
    _pack_ = 4
    _fields_ = [("shared_version", S15), ("game_version", S15), ("sessions", I), ("cars", I), ("car", S33), ("track", S33),
                ("first_name", S33), ("surname", S33), ("nickname", S33), ("sectors", I),
                ("max_torque", F), ("max_power", F), ("max_rpm", I), ("max_fuel", F), ("suspension_max", V4),
                ("tyre_radius", V4), ("max_turbo", F), ("air_temp", F), ("road_temp", F), ("penalties", I),
                ("fuel_rate", F), ("tyre_rate", F), ("damage_rate", F), ("tyre_blankets", I), ("stability", F),
                ("auto_clutch", I), ("auto_blip", I), ("has_drs", I), ("has_ers", I), ("has_kers", I), ("kers_max", F),
                ("engine_brakes", I), ("ers_controllers", I), ("spline_length", F), ("layout", S33)]


class NamedMapping:
    def __init__(self, name, structure):
        if os.name != "nt":
            raise OSError("Odczyt pamięci Assetto Corsa wymaga Windows")
        self.kernel = C.WinDLL("kernel32", use_last_error=True)
        self.kernel.OpenFileMappingW.argtypes = [C.c_uint32, C.c_int, C.c_wchar_p]
        self.kernel.OpenFileMappingW.restype = C.c_void_p
        self.kernel.MapViewOfFile.argtypes = [C.c_void_p, C.c_uint32, C.c_uint32, C.c_uint32, C.c_size_t]
        self.kernel.MapViewOfFile.restype = C.c_void_p
        self.kernel.UnmapViewOfFile.argtypes = [C.c_void_p]
        self.kernel.CloseHandle.argtypes = [C.c_void_p]
        self.structure = structure
        self.handle = self.kernel.OpenFileMappingW(4, False, "Local\\" + name)
        if not self.handle:
            raise OSError("Gra nie udostępnia jeszcze " + name)
        self.pointer = self.kernel.MapViewOfFile(self.handle, 4, 0, 0, C.sizeof(structure))
        if not self.pointer:
            self.kernel.CloseHandle(self.handle)
            raise OSError("Nie można odczytać " + name)

    def read(self):
        for _ in range(3):
            before = C.string_at(self.pointer, 4)
            data = C.string_at(self.pointer, C.sizeof(self.structure))
            if before == data[:4] == C.string_at(self.pointer, 4):
                return self.structure.from_buffer_copy(data)
        raise OSError("Niespójny pakiet pamięci gry")

    def close(self):
        if getattr(self, "pointer", None):
            self.kernel.UnmapViewOfFile(self.pointer)
            self.pointer = None
        if getattr(self, "handle", None):
            self.kernel.CloseHandle(self.handle)
            self.handle = None


class ACReader:
    """Odczyt próbek telemetrii z pamięci AC.

    Czas próbek (``t``) i numer okrążenia (``lap``) rosną przez całą próbę. Gdy gra zaczyna nową
    sesję (serwer przechodzi z rozgrzewki do wyścigu, zapętla trening po upływie czasu, kończy wyścig),
    licznik okrążeń i czas okrążenia w AC wracają do zera – wtedy zaczyna się nowy odcinek nagrania:
    czas liczy się dalej od ostatniej próbki, a okrążenia mają kolejne numery. ``segment`` rośnie
    przy każdym takim przejściu (trener na stanowisku zaczyna wtedy liczyć okrążenia od nowa).
    """

    # Ile kolejnych pakietów z cofniętym czasem okrążenia czekać na zwiększenie licznika okrążeń,
    # zanim uznamy, że to nowa sesja w grze (na linii mety AC zeruje czas klatkę wcześniej niż licznik).
    BOUNDARY_PACKETS = 150

    def __init__(self):
        self.maps = []
        self.last_packet = None
        self.lap = None
        self.completed_time = 0
        self.seq = 0
        self.physics = self.graphics = None
        self.last_current_ms = None
        self.boundary_skips = 0
        self.segment = 0          # numer odcinka (sesji w grze) w tej próbie
        self.lap_offset = 0       # dodawany do licznika okrążeń AC w kolejnych odcinkach
        self.session_type = None
        self.time_left = None
        self.last_t = None

    def connect(self):
        if self.maps:
            return
        try:
            for name, structure in (("acpmf_physics", Physics), ("acpmf_graphics", Graphics), ("acpmf_static", Static)):
                self.maps.append(NamedMapping(name, structure))
        except OSError:
            self.close()
            raise

    def identity(self):
        self.connect()
        static = self.maps[2].read()
        return {"track_id": text(static.track), "layout": text(static.layout), "car": text(static.car),
                "game_version": text(static.game_version), "shared_version": text(static.shared_version),
                "simulated": False, "assists": {"stability": static.stability, "auto_clutch": static.auto_clutch},
                "spline_length": static.spline_length}

    def car_state(self):
        """Ustawienia auta, które gra faktycznie stosuje (do porównania ze scenariuszem).

        Strona static: tempo zużycia paliwa/opon, uszkodzenia, koce, stabilność, sprzęgło (dla sesji
        sieciowej to wartości serwera). Graphics: mieszanka opon. Physics: poziom ABS/TC (0 = wyłączone).
        """
        self.connect()
        physics, graphics, static = (m.read() for m in self.maps)
        return {"fuel_rate": round(static.fuel_rate, 3), "tyre_rate": round(static.tyre_rate, 3),
                "damage_rate": round(static.damage_rate, 3), "tyre_blankets": static.tyre_blankets,
                "stability": round(static.stability, 3), "auto_clutch": static.auto_clutch,
                "tyre_compound": text(graphics.tyre_compound), "abs": round(physics.abs, 3), "tc": round(physics.tc, 3)}

    def _new_session(self, graphics):
        """Czy gra zaczęła nową sesję (inny typ sesji, licznik okrążeń w dół, zegar sesji w górę)."""
        if self.lap is None:
            return False
        if self.session_type is not None and graphics.session != self.session_type:
            return True
        if graphics.laps < self.lap:
            return True
        # Zegar treningu/kwalifikacji odlicza w dół; skok o ponad 5 s w górę = nowa sesja tego samego typu
        # (zapętlony trening na serwerze). W wyścigu zegar nie jest miarodajny (czas oczekiwania na starcie).
        return graphics.session in (0, 1) and self.time_left is not None and graphics.time_left - self.time_left > 5000

    def _start_segment(self, graphics):
        # Kolejny odcinek zaczyna się chwilę po ostatniej próbce i od następnego numeru okrążenia.
        start = (self.last_t if self.last_t is not None else self.completed_time) + 0.05
        self.completed_time = start
        self.lap_offset = (self.lap if self.lap is not None else 0) + self.lap_offset + 1 - graphics.laps
        self.segment += 1
        self.boundary_skips = 0
        self.last_current_ms = None

    def read(self):
        self.connect()
        physics, graphics = self.maps[0].read(), self.maps[1].read()
        self.physics, self.graphics = physics, graphics  # pełny odczyt dla trenera (okrążenia, delta)
        if graphics.status != 2:  # OFF=0, REPLAY=1, LIVE=2, PAUSE=3
            return None, "paused" if graphics.status == 3 else "idle"
        if physics.packet_id == self.last_packet:
            return None, "live"
        if self._new_session(graphics):
            self._start_segment(graphics)
        elif self.lap is not None and graphics.laps == self.lap and self.last_current_ms is not None \
                and graphics.current_ms < self.last_current_ms:
            # Na linii mety AC zeruje czas okrążenia klatkę wcześniej, niż zwiększa licznik okrążeń.
            # Taka klatka dałaby próbkę z cofniętym czasem, więc czekamy na zmianę numeru okrążenia.
            # Gdy licznik się nie zmienia, to nowa sesja w grze bez ukończonego okrążenia.
            self.boundary_skips += 1
            if self.boundary_skips <= self.BOUNDARY_PACKETS:
                self.last_packet = physics.packet_id
                return None, "live"
            self._start_segment(graphics)
        else:
            self.boundary_skips = 0
            if self.lap is not None and graphics.laps > self.lap:
                if graphics.laps != self.lap + 1 or graphics.last_ms <= 0:
                    raise RuntimeError("Utracono granicę okrążenia; próba wymaga nowego nagrania")
                self.completed_time += graphics.last_ms / 1000
        self.lap = graphics.laps
        self.session_type = graphics.session
        self.time_left = graphics.time_left
        self.last_current_ms = graphics.current_ms
        self.last_packet = physics.packet_id
        t = self.completed_time + graphics.current_ms / 1000
        if self.last_t is not None and t < self.last_t:
            t = self.last_t  # ostatnia linia obrony: czas próbek nigdy się nie cofa
        self.last_t = t
        sample = {"seq": self.seq, "t": t,
                  "lap": graphics.laps + self.lap_offset, "progress": min(1, max(0, graphics.progress)),
                  "x": graphics.coordinates[0], "y": graphics.coordinates[1], "z": graphics.coordinates[2],
                  "speed": max(0, physics.speed), "throttle": min(1, max(0, physics.gas)), "brake": min(1, max(0, physics.brake)),
                  "steer": physics.steer, "gear": physics.gear - 1, "rpm": max(0, physics.rpm),
                  # Ułożenie auta (rad) – do odtwarzania przejazdu w grze: poślizgi i przechyły.
                  "h": round(physics.heading, 4), "p": round(physics.pitch, 4), "r": round(physics.roll, 4),
                  "valid": not (graphics.in_pitlane or graphics.in_pits or physics.tyres_out > 2)}
        self.seq += 1
        return sample, "live"

    def close(self):
        for mapping in self.maps:
            mapping.close()
        self.maps = []
