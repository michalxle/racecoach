"""Sterowanie z panelu: profil gry, ustawienia bazy DD, uprawnienia kursanta."""
import json
import queue
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from racecoach.controls import effective
from racecoach.demo import seed
from racecoach.security import password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.controls_profile import export_ini, import_profile
from racecoach_agent.hardware import Hardware
from racecoach_agent.live_car import ControlsFile

INI = ("[HEADER]\nINPUT_METHOD=WHEEL\n[CONTROLLERS]\nCON0=Baza\nPGUID0={AAA}\nCON1=Pedaly\nPGUID1={BBB}\n"
       "[STEER]\nJOY=0\nAXLE=0\nFF_GAIN=0.8\n[THROTTLE]\nJOY=1\nAXLE=2\n[GEARUP]\nJOY=0\nBUTTON=5\n")


class FakeField(SimpleNamespace):
    def clamp(self, value):
        return max(self.minimum, min(self.maximum, int(value)))

    def to_qml(self):
        return {"key": self.key, "label": self.label, "max": self.maximum, "sliderMax": self.maximum}


def field(key, top=100, kind="slider"):
    return FakeField(key=key, label=key, minimum=0, maximum=top, kind=kind)


class FakeLink:
    """Baza potwierdzająca zapis zdarzeniem „settings”, jak sterowniki wheel-control."""

    def __init__(self):
        ffb = SimpleNamespace(page="ffb", title="FFB", subtitle="", fields=(field("power"), field("range", 1440), field("filter")))
        motor = SimpleNamespace(page="base", title="Silnik", subtitle="", fields=(field("current", 30000),))
        self.spec = SimpleNamespace(id="fake", name="Fake", sections=(ffb, motor), strength_key="power", range_key="range",
                                    profile_keys=("range",), fields=lambda: {f.key: f for s in (ffb, motor) for f in s.fields})
        self.connected, self.latest_state = True, None
        self.state = {"power": 10, "range": 900, "filter": 5, "current": 1000}
        self.events = queue.Queue()
        self.events.put(SimpleNamespace(kind="settings", data=dict(self.state)))

    def set_setting(self, key, value):
        self.state[key] = value
        self.events.put(SimpleNamespace(kind="settings", data=dict(self.state)))

    def stop(self):
        pass


def wheel():
    hardware = Hardware(max_strength=25)
    hardware.link = FakeLink()
    hardware.links = [hardware.link]
    return hardware


def test_wheel_settings_are_limited_by_role_and_station_strength():
    h = wheel()
    keys = lambda role: {f["key"] for s in h.wheel_schema(role)["sections"] for f in s["fields"]}
    assert keys("instructor") == {"power", "range", "filter"} and keys("trainee") == {"power", "range"}
    assert h.apply_wheel({"power": 100}, "trainee") == {"values": {"power": 25}}
    for key in ("filter", "current"):
        with pytest.raises(RuntimeError):
            h.apply_wheel({key: 1}, "trainee")
    with pytest.raises(RuntimeError):
        h.apply_wheel({"current": 1}, "instructor")      # ustawienia silnika zostają w DD Control


def test_wheel_settings_return_after_the_session_and_scenario_has_priority():
    h = wheel()
    station, trainee = {"firmware": "fake", "values": {"filter": 9, "range": 720}}, {"firmware": "fake", "values": {"range": 360, "filter": 50}}
    assert h.begin_session(station, trainee)["values"] == {"filter": 9, "range": 360}   # filtr kursanta pominięty
    h.end_session()
    h.drain()
    assert (h.settings["range"], h.settings["filter"]) == (900, 5)
    assert h.begin_session(None, trainee, {"degrees": 540, "strength": 10}) is None
    assert h.begin_session({"firmware": "inny", "values": {"range": 1}}, None) is None


def test_profile_round_trip_and_partial_profile_keeps_station_mapping(tmp_path):
    again = import_profile(export_ini(import_profile(INI)))
    assert again["sections"]["THROTTLE"] == {"JOY": "{BBB}", "AXLE": "2"} and len(again["devices"]) == 2
    path = tmp_path / "docs/cfg/controls.ini"
    path.parent.mkdir(parents=True)
    path.write_text(INI, encoding="utf-8")
    controls = ControlsFile(tmp_path / "docs", tmp_path / "data")
    controls.write_profile({"partial": True, "devices": [], "sections": {"STEER": {"FF_GAIN": "0.5"}}})
    written = path.read_text(encoding="utf-8")
    assert "FF_GAIN=0.5" in written and "BUTTON=5" in written and "PGUID1={BBB}" in written
    controls.restore()
    assert path.read_text(encoding="utf-8") == INI


def test_trainee_saves_only_own_settings_and_they_join_the_station_profile(logged):
    seed(logged.app.state.db)
    db = logged.app.state.db
    station = logged.post("/api/stations", json={"name": "Laptop"}).json()["id"]
    wheel_settings = {"firmware": "openffboard", "values": {"axis.0.degrees": 900}}
    assert logged.put(f"/api/stations/{station}/controls", json={"sections": {"STEER": {"FF_GAIN": "0.8"}}, "wheel": wheel_settings}).status_code == 200
    with db.transaction() as c:
        c.execute("UPDATE users SET password=? WHERE id='anna'" if "password" in {r["name"] for r in db.all("PRAGMA table_info(users)")}
                  else "UPDATE users SET password_hash=? WHERE id='anna'", (password_hash("haslo-anny"),))
    email = db.one("SELECT email FROM users WHERE id='anna'")["email"]
    assert logged.post("/api/auth/login", json={"email": email, "password": "haslo-anny"}).status_code == 200
    own = {"sections": {"STEER": {"FF_GAIN": "0.5"}}, "wheel": {"firmware": "openffboard", "values": {"axis.0.degrees": 540}}}
    assert logged.put("/api/trainees/anna/controls", json=own).status_code == 200
    assert logged.put("/api/trainees/piotr/controls", json=own).status_code == 403
    assert logged.put(f"/api/stations/{station}/controls", json=own).status_code == 403
    result = effective(db, station, "anna")
    assert result["sections"]["STEER"]["FF_GAIN"] == "0.5" and result["partial"] is False
    assert result["wheel"] == wheel_settings and result["wheel_trainee"] == own["wheel"]
    assert effective(db, "brak", "anna")["partial"] is True and effective(db, "brak", "piotr") is None
    # Polecenie dla agenta niesie rolę, więc agent ogranicza kursanta także przy „Zastosuj teraz”.
    with db.transaction() as c:
        c.execute("UPDATE stations SET last_seen=? WHERE id=?", (time.time(), station))
    sent = logged.post(f"/api/stations/{station}/controls/wheel/apply", json={"values": {"axis.0.power": 1}})
    payload = json.loads(db.one("SELECT payload FROM commands WHERE id=?", (sent.json()["command_id"],))["payload"])
    assert payload == {"role": "trainee", "values": {"axis.0.power": 1}}
