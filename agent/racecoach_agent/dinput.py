"""Odczyt kierownicy, pedałów i przycisków przez DirectInput 8 (to samo API, z którego korzysta Assetto Corsa).

Numeracja jak w ``controls.ini`` (Content Manager): urządzenia w kolejności wyliczania DirectInput, osie
0–7 = X, Y, Z, RX, RY, RZ, suwak 0, suwak 1, przyciski od 0, POV osobno. Identyfikator produktu (PGUID)
i instancji (IGUID) jak w sekcji ``[CONTROLLERS]``. Bez zewnętrznych pakietów – sam ctypes.
"""
from __future__ import annotations

import ctypes
import os
import uuid
from ctypes import wintypes

AXES = ("X", "Y", "Z", "RX", "RY", "RZ", "SUWAK 1", "SUWAK 2")
AXIS_MAX = 65535


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text):
        u = uuid.UUID(text)
        g = cls()
        g.Data1, g.Data2, g.Data3 = u.fields[0], u.fields[1], u.fields[2]
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g

    def __str__(self):
        tail = bytes(self.Data4)
        return "{%08X-%04X-%04X-%s-%s}" % (self.Data1, self.Data2, self.Data3, tail[:2].hex().upper(), tail[2:].hex().upper())


IID_IDirectInput8W = GUID.of("BF798031-483A-4DA2-AA99-5D64ED369700")
AXIS_GUIDS = [GUID.of(g) for g in ("A36D02E0-C9F3-11CF-BFC7-444553540000", "A36D02E1-C9F3-11CF-BFC7-444553540000",
                                    "A36D02E2-C9F3-11CF-BFC7-444553540000", "A36D02F4-C9F3-11CF-BFC7-444553540000",
                                    "A36D02F5-C9F3-11CF-BFC7-444553540000", "A36D02E3-C9F3-11CF-BFC7-444553540000",
                                    "A36D02E4-C9F3-11CF-BFC7-444553540000", "A36D02E4-C9F3-11CF-BFC7-444553540000")]
GUID_POV = GUID.of("A36D02F2-C9F3-11CF-BFC7-444553540000")

DIDFT_AXIS, DIDFT_BUTTON, DIDFT_POV = 0x3, 0xC, 0x10
DIDFT_ANYINSTANCE, DIDFT_OPTIONAL = 0x00FFFF00, 0x80000000
DIDOI_ASPECTPOSITION, DIDF_ABSAXIS = 0x100, 0x1
DI8DEVCLASS_GAMECTRL, DIEDFL_ATTACHEDONLY = 4, 1
BUTTONS, POVS = 128, 4


class DIOBJECTDATAFORMAT(ctypes.Structure):
    _fields_ = [("pguid", ctypes.POINTER(GUID)), ("dwOfs", wintypes.DWORD), ("dwType", wintypes.DWORD), ("dwFlags", wintypes.DWORD)]


class DIDATAFORMAT(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("dwObjSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("dwDataSize", wintypes.DWORD), ("dwNumObjs", wintypes.DWORD), ("rgodf", ctypes.POINTER(DIOBJECTDATAFORMAT))]


class STATE(ctypes.Structure):
    _fields_ = [("axes", wintypes.LONG * 8), ("pov", wintypes.DWORD * POVS), ("buttons", ctypes.c_ubyte * BUTTONS)]


class DIDEVICEINSTANCEW(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("guidInstance", GUID), ("guidProduct", GUID), ("dwDevType", wintypes.DWORD),
                ("tszInstanceName", wintypes.WCHAR * 260), ("tszProductName", wintypes.WCHAR * 260),
                ("guidFFDriver", GUID), ("wUsagePage", wintypes.WORD), ("wUsage", wintypes.WORD)]


class DIDEVCAPS(ctypes.Structure):
    _fields_ = [(name, wintypes.DWORD) for name in ("dwSize", "dwFlags", "dwDevType", "dwAxes", "dwButtons", "dwPOVs", "dwFFSamplePeriod",
                                                    "dwFFMinTimeResolution", "dwFirmwareRevision", "dwHardwareRevision", "dwFFDriverVersion")]


def _format():
    """Własny format danych (zamiast c_dfDIJoystick2 z dinput8.lib): 8 osi, 4 POV, 128 przycisków."""
    objects = []
    for i, guid in enumerate(AXIS_GUIDS):
        objects.append(DIOBJECTDATAFORMAT(ctypes.pointer(guid), STATE.axes.offset + i * 4,
                                          DIDFT_AXIS | DIDFT_ANYINSTANCE | DIDFT_OPTIONAL, DIDOI_ASPECTPOSITION))
    for i in range(POVS):
        objects.append(DIOBJECTDATAFORMAT(ctypes.pointer(GUID_POV), STATE.pov.offset + i * 4,
                                          DIDFT_POV | DIDFT_ANYINSTANCE | DIDFT_OPTIONAL, 0))
    for i in range(BUTTONS):
        objects.append(DIOBJECTDATAFORMAT(None, STATE.buttons.offset + i,
                                          DIDFT_BUTTON | DIDFT_ANYINSTANCE | DIDFT_OPTIONAL, 0))
    array = (DIOBJECTDATAFORMAT * len(objects))(*objects)
    fmt = DIDATAFORMAT(ctypes.sizeof(DIDATAFORMAT), ctypes.sizeof(DIOBJECTDATAFORMAT), DIDF_ABSAXIS,
                       ctypes.sizeof(STATE), len(objects), array)
    fmt._keep = array
    return fmt


def _method(obj, index, restype, *argtypes):
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def numbered(guids):
    """Identyfikatory produktów; drugie takie samo urządzenie dostaje „#2”, trzecie „#3” (np. dwa takie same Arduino)."""
    seen, result = {}, []
    for guid in guids:
        seen[guid] = seen.get(guid, 0) + 1
        result.append(guid if seen[guid] == 1 else f"{guid}#{seen[guid]}")
    return result


COUNTS = {}   # instancja urządzenia -> {"buttons", "axes"}: stałe, więc pytamy urządzenie tylko raz


def attached():
    """Podłączone kontrolery w kolejności DirectInput, bez odczytu ich stanu. Pozycja na liście = JOY w controls.ini.

    Liczba przycisków i osi odróżnia dwie kierownice na takiej samej bazie (ten sam identyfikator produktu)."""
    di = DirectInput(open_devices=False)
    try:
        found = di.refresh(open_devices=False)
        for device in found:
            key = device["instance_guid"]
            if key not in COUNTS:
                COUNTS[key] = di.counts(key)
            device.update(COUNTS[key] or {})
        for key in set(COUNTS) - {d["instance_guid"] for d in found}:
            del COUNTS[key]          # po odłączeniu: kierownica mogła dostać inny wieniec
        return found
    finally:
        di.close()


class Device:
    def __init__(self, index, ptr, info, product_guid):
        self.index, self.ptr = index, ptr
        self.name = info.tszProductName or info.tszInstanceName
        self.product_guid = product_guid
        self.instance_guid = str(info.guidInstance)
        self.fmt = _format()
        _method(ptr, 11, ctypes.HRESULT, ctypes.POINTER(DIDATAFORMAT))(ptr, ctypes.byref(self.fmt))   # SetDataFormat
        self.acquired = False

    def read(self):
        """Stan urządzenia: osie 0..1 (bez zmiany kierunku), przyciski, POV (stopnie albo None)."""
        state = STATE()
        if not self.acquired:
            self.acquired = _method(self.ptr, 7, ctypes.c_long)(self.ptr) >= 0   # Acquire
        _method(self.ptr, 25, ctypes.c_long)(self.ptr)                             # Poll
        result = _method(self.ptr, 9, ctypes.c_long, wintypes.DWORD, ctypes.c_void_p)(
            self.ptr, ctypes.sizeof(STATE), ctypes.byref(state))                   # GetDeviceState
        if result < 0:
            self.acquired = False
            return None
        return {"axes": [round(max(0, min(AXIS_MAX, v)) / AXIS_MAX, 4) for v in state.axes],
                "buttons": [i for i, b in enumerate(state.buttons) if b & 0x80],
                "pov": [None if p & 0xFFFF == 0xFFFF else p // 100 for p in state.pov]}

    def describe(self):
        return {"index": self.index, "name": self.name, "product_guid": self.product_guid,
                "instance_guid": self.instance_guid}

    def close(self):
        if self.ptr:
            _method(self.ptr, 8, ctypes.c_long)(self.ptr)   # Unacquire
            _method(self.ptr, 2, wintypes.ULONG)(self.ptr)  # Release
            self.ptr = None


class DirectInput:
    """Lista kontrolerów gier w kolejności DirectInput (jak JOY w controls.ini) i ich odczyt."""

    def __init__(self, open_devices=True):
        if os.name != "nt":
            raise RuntimeError("DirectInput wymaga Windows")
        self.dll = ctypes.WinDLL("dinput8")
        self.di = ctypes.c_void_p()
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE   # 64-bit uchwyt (domyślny int obcina)
        hinst = kernel32.GetModuleHandleW(None)
        create = self.dll.DirectInput8Create
        create.argtypes = [wintypes.HINSTANCE, wintypes.DWORD, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        if create(hinst, 0x0800, ctypes.byref(IID_IDirectInput8W), ctypes.byref(self.di), None) < 0:
            raise OSError("DirectInput8Create nie powiódł się")
        self.devices = []
        if open_devices:
            self.refresh()

    def refresh(self, open_devices=True):
        for device in self.devices:
            device.close()
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.POINTER(DIDEVICEINSTANCEW), ctypes.c_void_p)
        def collect(instance, _):
            copy = DIDEVICEINSTANCEW()
            ctypes.memmove(ctypes.byref(copy), instance, ctypes.sizeof(DIDEVICEINSTANCEW))
            found.append(copy)
            return True   # DIENUM_CONTINUE

        _method(self.di, 4, ctypes.c_long, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD)(
            self.di, DI8DEVCLASS_GAMECTRL, ctypes.cast(collect, ctypes.c_void_p), None, DIEDFL_ATTACHEDONLY)  # EnumDevices
        self.devices = []
        ids = numbered(str(info.guidProduct) for info in found)
        for index, info in enumerate(found):
            if not open_devices:
                continue
            ptr = ctypes.c_void_p()
            create = _method(self.di, 3, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)
            if create(self.di, ctypes.byref(info.guidInstance), ctypes.byref(ptr), None) >= 0:   # CreateDevice
                self.devices.append(Device(index, ptr, info, ids[index]))
        return [{"index": i, "name": info.tszProductName or info.tszInstanceName, "product_guid": ids[i],
                 "instance_guid": str(info.guidInstance)} for i, info in enumerate(found)]

    def counts(self, instance_guid):
        """{"buttons", "axes"} urządzenia albo None, gdy sterownik tego nie podaje."""
        ptr = ctypes.c_void_p()
        create = _method(self.di, 3, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)
        if create(self.di, ctypes.byref(GUID.of(instance_guid.strip("{}"))), ctypes.byref(ptr), None) < 0:
            return None
        caps = DIDEVCAPS(dwSize=ctypes.sizeof(DIDEVCAPS))
        result = _method(ptr, 3, ctypes.c_long, ctypes.POINTER(DIDEVCAPS))(ptr, ctypes.byref(caps))   # GetCapabilities
        _method(ptr, 2, wintypes.ULONG)(ptr)                                                         # Release
        return None if result < 0 else {"buttons": caps.dwButtons, "axes": caps.dwAxes}

    def snapshot(self):
        return [{**d.describe(), "state": d.read()} for d in self.devices]

    def close(self):
        for device in self.devices:
            device.close()
        self.devices = []
        if self.di:
            _method(self.di, 2, wintypes.ULONG)(self.di)
            self.di = None


AXIS_MOVE = 0.15
UNREPORTED = (0.0, 0.5, 1.0)   # wartości, które DirectInput podaje, dopóki urządzenie nie wyśle pierwszego raportu


def measure_pedal(di, found, deadline, poll, clock, sleep):
    """Śledzi znaleziony pedał do puszczenia: "from" = spoczynek, "to" = wciśnięty do końca.

    Wynik jest tylko wtedy, gdy pedał wrócił tam, skąd ruszył. Inaczej nie wiadomo, czy stoi puszczony, czy ktoś go trzyma (albo
    pierwszy raport przyszedł dopiero przy wciśniętym), a zgadywanie dawało oś działającą na odwrót."""
    guid, axis, start = found["device"]["product_guid"], found["axis"], found["from"]
    value = peak = found["to"]
    steady, since = value, clock()
    while clock() < deadline:
        for d in di.snapshot():
            if d["product_guid"] == guid and d["state"]:
                value = d["state"]["axes"][axis]
        peak = max(peak, value, key=lambda v: abs(v - start))
        if abs(value - steady) > 0.02:
            steady, since = value, clock()
        if clock() - since >= 0.4 and abs(value - start) < AXIS_MOVE and abs(peak - value) >= 0.3:
            return {**found, "from": value, "to": peak, "calibrated": True}
        sleep(poll)
    if abs(peak - start) < 0.3:
        raise RuntimeError("Pedał ruszył się za mało. Kliknij „Ustaw” jeszcze raz, wciśnij go do końca i puść")
    raise RuntimeError("Nie widać, kiedy pedał jest puszczony. Kliknij „Ustaw” jeszcze raz, wciśnij go do końca i od razu puść")


def capture(kind, timeout=10.0, poll=0.02, source=None, clock=None, sleep=None):
    """Czeka na naciśnięcie przycisku (kind="button"), wyraźny ruch osi (kind="axis") albo wciśnięcie i puszczenie pedału ("pedal").

    Zwraca {"device": {name, product_guid}, "button": n} albo {"device", "axis": n, "from": v0, "to": v1}
    (wartości 0..1; "to" > "from" = oś rośnie przy wciśnięciu), None po upływie czasu.

    Urządzenie USB wysyła raport dopiero przy zmianie. Do tego czasu DirectInput pokazuje wartości domyślne, więc pierwszy raport
    pedałów (np. 0% → 100% w spoczynku) wygląda jak ruch. Taki skok tylko ustala punkt wyjścia.
    Tak samo przycisk stale wciśnięty (np. przełącznik): pojawia się w pierwszym raporcie, więc liczy się dopiero po puszczeniu.
    """
    import time
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    di = source or DirectInput()
    try:
        baseline, reported, held = {}, set(), {}
        deadline = clock() + timeout
        while clock() < deadline:
            moves = []
            for d in di.snapshot():
                state, key = d["state"], d["instance_guid"]
                if not state:
                    continue
                before = baseline.setdefault(key, {"axes": list(state["axes"]), "buttons": state["buttons"]})
                if key not in reported and any(v not in UNREPORTED for v in before["axes"]):
                    reported.add(key)
                device = {"name": d["name"], "product_guid": d["product_guid"]}
                if kind == "button":
                    now = set(state["buttons"])
                    waiting = held.setdefault(key, (device, set()))[1]
                    released = waiting - now
                    if released:
                        return {"device": device, "button": min(released)}
                    before["buttons"] = [b for b in before["buttons"] if b in now]   # puszczony można nacisnąć ponownie
                    pressed = now - waiting - set(before["buttons"])
                    if pressed and key in reported:
                        return {"device": device, "button": min(pressed)}
                    waiting |= pressed
                    if pressed or state["axes"] != before["axes"]:
                        reported.add(key)
                else:
                    if key not in reported and state["axes"] != before["axes"]:
                        reported.add(key)
                        before["axes"] = [v1 if abs(v1 - v0) > AXIS_MOVE else v0 for v0, v1 in zip(before["axes"], state["axes"])]
                    moves += [(abs(v1 - v0), {"device": device, "axis": i, "from": v0, "to": v1})
                              for i, (v0, v1) in enumerate(zip(before["axes"], state["axes"]))]
            # Oś, która ruszyła się najbardziej ze wszystkich urządzeń; 15% zakresu to przy kierownicy 900° ok. 135° obrotu.
            move, found = max(moves, key=lambda m: m[0], default=(0, None))
            if move > AXIS_MOVE:
                return found if kind == "axis" else measure_pedal(di, found, deadline, poll, clock, sleep)
            sleep(poll)
        for device, stuck in held.values():
            if stuck:
                raise RuntimeError(f"Przycisk {min(stuck) + 1} urządzenia „{device['name']}” jest cały czas wciśnięty. Naciśnij i puść wybrany przycisk")
        return None
    finally:
        if source is None:
            di.close()
