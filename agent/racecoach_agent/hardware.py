from __future__ import annotations

import dataclasses
import queue
import sys
import threading
import time
from pathlib import Path


class Hardware:
    def __init__(self, driver="off", ddcontrol=None, max_strength=25):
        self.link = None
        self.links = []           # "auto": oba sterowniki szukają swojej bazy, używany jest ten połączony
        self.session_previous = {}   # wartości bazy sprzed jazdy – do przywrócenia po niej
        self.settings = {}
        self.info = None
        self.error = None
        self.revision = 0
        self.max_strength = self.local_limit = max_strength
        self.panel_limit = None
        self.lock = threading.RLock()
        self.reader = None
        if driver != "off":
            if not ddcontrol or not (Path(ddcontrol) / "ddcontrol/core.py").is_file():
                raise RuntimeError("Podaj --ddcontrol ze ścieżką do istniejącego wheel-control")
            sys.path.insert(0, str(Path(ddcontrol).resolve()))
            if driver not in ("openffboard", "ffbeast", "auto"):
                raise ValueError("Nieznany sterownik sprzętu")
            if driver in ("openffboard", "auto"):
                from ddcontrol.openffboard.driver import OpenFFBoardLink
                self.links.append(OpenFFBoardLink())
            if driver in ("ffbeast", "auto"):
                from ddcontrol.ffbeast.driver import FFBeastLink
                self.links.append(FFBeastLink())
            self.link = self.links[0]
            from ddcontrol.gamepads import JoystickReader
            self.reader = JoystickReader()
            for link in self.links:
                link.start()

    def drain(self):
        if not self.link:
            return
        with self.lock:
            if not self.link.connected:
                other = next((link for link in self.links if link.connected), None)
                if other is not None:
                    self.link, self.settings, self.info = other, {}, None
            while True:
                try:
                    event = self.link.events.get_nowait()
                except queue.Empty:
                    break
                if event.kind == "settings":
                    self.settings = event.data
                    self.revision += 1
                    if not self.estopped() and (self.error or "").startswith("Zatrzymanie awaryjne"):
                        self.error = None
                elif event.kind == "connected":
                    self.info = event.data
                    self.error = None
                elif event.kind == "disconnected":
                    self.info = None
                    self.settings = {}
                elif event.kind == "error":
                    self.error = str(event.data)

    def estopped(self):
        """Zatrzymanie awaryjne w firmware bazy (main.estop); starszy firmware go nie zgłasza."""
        return self.settings.get("main.0.estop") == 1

    def check_estop(self):
        """Baza zatrzymana grzybkiem nie daje momentu także po jego zwolnieniu, więc jazda nie ma sensu.
        Kasowanie zostaje w DD Control: osoba przy kierownicy potwierdza, że nikt jej nie trzyma."""
        self.drain()
        if self.estopped():
            raise RuntimeError("Aktywne zatrzymanie awaryjne bazy. Zwolnij grzybek, zamknij agenta i skasuj zatrzymanie "
                               "w DD Control (Baza i silnik), a potem uruchom stanowisko ponownie")

    def set_panel_limit(self, value, idle=True):
        """Limit mocy z panelu (None = limit podany przy starcie agenta). Poza jazdą obniża też moc już ustawioną w bazie."""
        self.panel_limit = value
        self.max_strength = self.local_limit if value is None else value
        if value is None or not idle or not self.link or not self.link.connected:
            return
        self.drain()
        key = self.link.spec.strength_key
        with self.lock:
            current = self.settings.get(key)
        if current is not None and self._limit(self.link.spec, key, current) != current:
            self.link.set_setting(key, self._limit(self.link.spec, key, current))

    def snapshot(self):
        self.drain()
        with self.lock:
            data = {"connected": bool(self.link and self.link.connected), "error": self.error, "simulated": False,
                    "max_strength": self.max_strength}
            if self.link:
                spec = self.link.spec
                field = spec.fields()[spec.strength_key]
                raw = self.settings.get(spec.strength_key)
                data.update({"estop": self.estopped(), "firmware": spec.name, "degrees": self.settings.get(spec.range_key),
                             "strength": round((raw - field.minimum) * 100 / (field.maximum - field.minimum)) if raw is not None else None})
                live = self.link.latest_state
                if live:
                    data["live"] = dataclasses.asdict(live)
            if self.reader:
                devices = []
                for device in self.reader.enumerate():
                    sample = self.reader.read(device.id)
                    devices.append({"id": device.id, "name": device.name, "axes": sample.axes if sample else [], "buttons": sample.buttons if sample else 0})
                data["controllers"] = devices
            return data

    def apply(self, profile):
        if not self.link or not self.link.connected:
            raise RuntimeError("Baza DD nie jest podłączona")
        if not 0 <= profile["strength"] <= self.max_strength:
            raise RuntimeError(f"Profil przekracza lokalny zatwierdzony limit {self.max_strength}%")
        self.drain()
        spec = self.link.spec
        fields = spec.fields()
        field = fields[spec.strength_key]
        raw = round(field.minimum + profile["strength"] / 100 * (field.maximum - field.minimum))
        degrees_field = fields[spec.range_key]
        if degrees_field.clamp(profile["degrees"]) != profile["degrees"]:
            raise RuntimeError("Zakres obrotu nie jest obsługiwany przez tę bazę")
        before = self.revision
        self.link.set_setting(spec.range_key, profile["degrees"])
        self.link.set_setting(spec.strength_key, raw)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.drain()
            if self.revision > before:
                actual = self.snapshot()
                if actual.get("degrees") == profile["degrees"] and actual.get("strength") == profile["strength"]:
                    return {"actual": {"degrees": actual["degrees"], "strength": actual["strength"]}, "source": "device_readback"}
            time.sleep(.05)
        raise RuntimeError("Baza nie potwierdziła profilu odczytem zwrotnym; sprawdź rzeczywiste ustawienia")

    # ------------------------------------------------------------------ ustawienia bazy z panelu (jak DD Control)
    # Udostępniana jest tylko strona „ffb” z DD Control. Ustawienia silnika, enkodera, zasilania i kalibracja
    # (strona „base” i akcje) zostają w DD Control: zła wartość może uszkodzić sprzęt albo szarpnąć kierownicą.
    INSTRUCTOR_ONLY = {"dxConstantDirection"}   # odwrócenie sił z gry

    def _connected_spec(self):
        self.drain()
        if not self.link or not self.link.connected:
            raise RuntimeError("Baza DD nie jest podłączona")
        return self.link.spec

    def _allowed(self, spec, role):
        keys = {f.key for s in spec.sections if s.page == "ffb" for f in s.fields if f.kind != "readonly"}
        if role != "instructor":
            # Kursant: to, co DD Control zapisuje w profilu użytkownika, oraz moc (z lokalnym limitem).
            keys &= (set(spec.profile_keys) | {spec.strength_key, spec.range_key}) - self.INSTRUCTOR_ONLY
        return keys

    def _limit(self, spec, key, value):
        field = spec.fields()[key]
        value = field.clamp(value)
        if key == spec.strength_key:
            top = field.minimum + int(self.max_strength / 100 * (field.maximum - field.minimum))
            value = min(value, top)
        return value

    def wheel_schema(self, role="instructor"):
        """Opis i bieżące wartości ustawień bazy dla panelu."""
        spec = self._connected_spec()
        allowed = self._allowed(spec, role)
        sections = []
        for section in spec.sections:
            fields = []
            for f in section.fields:
                if section.page != "ffb" or f.key not in allowed:
                    continue
                item = f.to_qml()
                if f.key == spec.strength_key:
                    item["max"] = item["sliderMax"] = self._limit(spec, f.key, f.maximum)
                fields.append(item)
            if fields:
                sections.append({"title": section.title, "subtitle": section.subtitle, "fields": fields})
        with self.lock:
            values = {k: self.settings[k] for k in allowed if k in self.settings}
        return {"firmware": spec.id, "name": spec.name, "strength_key": spec.strength_key, "range_key": spec.range_key,
                "max_strength": self.max_strength, "sections": sections, "values": values}

    def apply_wheel(self, values, role="instructor", timeout=8):
        """Zapisuje ustawienia bazy i czeka na odczyt zwrotny; zwraca wartości potwierdzone przez bazę."""
        spec = self._connected_spec()
        allowed = self._allowed(spec, role)
        wanted = {k: self._limit(spec, k, v) for k, v in values.items() if k in allowed}
        if not wanted:
            raise RuntimeError("Brak ustawień bazy, które można zmienić")
        for key, value in wanted.items():
            self.link.set_setting(key, value)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.drain()
            with self.lock:
                if all(self.settings.get(k) == v for k, v in wanted.items()):
                    return {"values": wanted}
            time.sleep(.05)
        with self.lock:
            wrong = [spec.fields()[k].label for k, v in wanted.items() if self.settings.get(k) != v]
        raise RuntimeError("Baza nie potwierdziła ustawień: " + ", ".join(wrong))

    def begin_session(self, station, trainee, scenario_profile=None):
        """Ustawienia bazy na czas jazdy: stanowisko, na nie kursant; kąt i siła ze scenariusza mają pierwszeństwo."""
        spec = self._connected_spec()
        values = {}
        for source, role in ((station, "instructor"), (trainee, "trainee")):
            if source and source.get("firmware") == spec.id:
                allowed = self._allowed(spec, role)
                values.update({k: v for k, v in (source.get("values") or {}).items() if k in allowed})
        if scenario_profile:
            values.pop(spec.strength_key, None)
            values.pop(spec.range_key, None)
        if not values:
            return None
        with self.lock:
            self.session_previous = {k: self.settings[k] for k in values if k in self.settings}
        return self.apply_wheel(values)

    def end_session(self):
        """Wartości sprzed jazdy wracają, żeby ustawienia kursanta nie przeszły na następną osobę."""
        previous, self.session_previous = self.session_previous, {}
        if previous and self.link and self.link.connected:
            for key, value in previous.items():
                # Limit mógł się zmienić w trakcie jazdy – nie przywracamy mocy powyżej niego.
                self.link.set_setting(key, value if self.panel_limit is None else self._limit(self.link.spec, key, value))

    def close(self):
        self.end_session()
        for link in self.links:
            link.stop()
