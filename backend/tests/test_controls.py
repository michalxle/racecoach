"""Sterowanie z panelu: profil gry, ustawienia bazy DD, uprawnienia kursanta."""
import json
import queue
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from racecoach.controls import bindings_for, effective, merge, own_bindings_win, problems, store_import
from racecoach.demo import seed
from racecoach.readiness import controls_item
from racecoach.security import password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.controls_profile import export_ini, import_profile, missing_devices, parse_ini, without_clutch
from racecoach_agent.dinput import capture, numbered
from racecoach_agent.hardware import Hardware
from racecoach_agent.live_car import ControlsFile, PedalWatch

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


def test_ride_limits_dd_control_and_restores_everything():
    h = wheel()
    h.link.rides = []
    h.link.set_ride = h.link.rides.append
    h.link.set_setting("power", 80)                      # poza jazdą moc ustawiona w DD Control zostaje
    h.set_panel_limit(None)
    h.begin_ride()
    assert h.link.rides == [{"set": ["filter", "power", "range"], "max": {"power": 25}}] and h.link.state["power"] == 25
    h.begin_session({"firmware": "fake", "values": {"range": 720}}, None)
    h.link.set_setting("filter", 33)                     # strojenie w DD Control w trakcie jazdy
    h.end_session()
    assert h.link.state == {"power": 80, "range": 900, "filter": 5, "current": 1000} and h.link.rides[-1] is None
    h.link.set_setting("filter", 7)
    h.end_session()                                      # bez jazdy nie ma czego przywracać
    assert h.link.state["filter"] == 7


def test_ride_waits_for_a_base_handed_over_by_dd_control():
    h = wheel()
    h.drain()
    h.begin_ride()
    h.link.connected = False
    h.link.events.put(SimpleNamespace(kind="disconnected", data=None))
    h.link.state["range"] = 360

    def back():
        time.sleep(.2)
        h.link.connected = True
        h.link.events.put(SimpleNamespace(kind="settings", data=dict(h.link.state)))
    threading.Thread(target=back).start()
    h.end_session()
    assert h.link.state["range"] == 900
    h.link.connected = False                             # bazy nie ma od dawna – start jazdy nie czeka
    h.lost = 0.0
    started = time.monotonic()
    h.begin_ride()
    assert time.monotonic() - started < .5


def test_profile_round_trip_and_partial_profile_keeps_station_mapping(tmp_path):
    again = import_profile(export_ini(import_profile(INI)))
    assert again["sections"]["THROTTLE"] == {"JOY": "{BBB}", "AXLE": "2", "MIN": "-1", "MAX": "1", "GAMMA": "1"} and len(again["devices"]) == 2
    path = tmp_path / "docs/cfg/controls.ini"
    path.parent.mkdir(parents=True)
    path.write_text(INI, encoding="utf-8")
    controls = ControlsFile(tmp_path / "docs", tmp_path / "data")
    controls.write_profile({"partial": True, "devices": [], "sections": {"STEER": {"FF_GAIN": "0.5"}}}, ATTACHED)
    written = path.read_text(encoding="utf-8")
    assert "FF_GAIN=0.5" in written and "BUTTON=5" in written and "PGUID1={BBB}" in written
    controls.restore()
    assert path.read_text(encoding="utf-8") == INI


ATTACHED = [{"index": 0, "name": "Pad", "product_guid": "{CCC}", "instance_guid": "{I0}"},
            {"index": 1, "name": "Pedaly", "product_guid": "{BBB}", "instance_guid": "{I1}"},
            {"index": 2, "name": "Przyciski", "product_guid": "{DDD}", "instance_guid": "{I2}"},
            {"index": 3, "name": "Baza", "product_guid": "{AAA}", "instance_guid": "{I3}"}]


def test_joy_is_the_directinput_position_because_the_game_ignores_controllers():
    text = export_ini(import_profile(INI), ATTACHED)
    sections = parse_ini(text)
    assert (sections["STEER"]["JOY"], sections["THROTTLE"]["JOY"], sections["GEARUP"]["JOY"]) == ("3", "1", "3")
    assert sections["CONTROLLERS"]["PGUID3"] == "{AAA}" and sections["CONTROLLERS"]["CON1"] == "Pedaly"
    # Odłączone pedały zostają nieprzypisane zamiast trafić na inne urządzenie.
    without = [d for d in ATTACHED if d["name"] != "Pedaly"]
    assert parse_ini(export_ini(import_profile(INI), without))["THROTTLE"]["JOY"] == "-1"
    assert missing_devices(import_profile(INI), without) == ["Pedaly"] and missing_devices(import_profile(INI), ATTACHED) == []


def test_two_identical_devices_stay_separate():
    ini = INI.replace("{BBB}", "{AAA}")
    profile = import_profile(ini)
    assert profile["sections"]["THROTTLE"]["JOY"] == "{AAA}#2"
    twins = [{"index": i, "name": n, "product_guid": g, "instance_guid": f"{{I{i}}}"} for i, (n, g) in
             enumerate([("Pad", "{CCC}"), ("Baza", "{AAA}"), ("Pedaly", "{AAA}#2")])]
    sections = parse_ini(export_ini(profile, twins))
    assert (sections["STEER"]["JOY"], sections["THROTTLE"]["JOY"], sections["CONTROLLERS"]["PGUID2"]) == ("1", "2", "{AAA}")
    assert numbered(["{A}", "{B}", "{A}", "{A}"]) == ["{A}", "{B}", "{A}#2", "{A}#3"]


def test_profile_made_in_the_panel_gets_the_values_the_panel_shows(tmp_path):
    path = tmp_path / "docs/cfg/controls.ini"
    path.parent.mkdir(parents=True)
    path.write_text("[HEADER]\nINPUT_METHOD=KEYBOARD\n[STEER]\nLOCK=540\n[KEYBOARD]\nGAS=0x26 ; Up\n", encoding="utf-8")
    controls = ControlsFile(tmp_path / "docs", tmp_path / "data")
    mapped = {"devices": [{"name": "Baza", "product_guid": "{AAA}"}], "sections": {"STEER": {"JOY": "{AAA}", "AXLE": "0"}}}
    assert controls.write_profile(mapped, ATTACHED) == []
    sections = parse_ini(path.read_text(encoding="utf-8"))
    assert sections["HEADER"]["INPUT_METHOD"] == "WHEEL" and sections["KEYBOARD"]["GAS"] == "0x26"
    assert (sections["STEER"]["JOY"], sections["STEER"]["SCALE"], sections["STEER"]["LOCK"]) == ("3", "1", "900")
    assert sections["THROTTLE"]["MIN"] == "-1" and sections["GEARUP"]["BUTTON"] == "-1"
    controls.restore()
    # Kursant na stanowisku z klawiaturą zmienia tylko siłę FFB: gra zostaje przy klawiaturze i własnym kącie.
    controls.write_profile({"partial": True, "devices": [], "sections": {"STEER": {"FF_GAIN": "0.5"}}}, ATTACHED)
    sections = parse_ini(path.read_text(encoding="utf-8"))
    assert sections["HEADER"]["INPUT_METHOD"] == "KEYBOARD" and sections["STEER"]["LOCK"] == "540"


def test_first_report_of_a_device_is_not_a_movement():
    class Source:
        """Pedały w spoczynku wysyłają 100% dopiero po chwili; potem ktoś skręca kierownicą."""
        calls = 0

        def snapshot(self):
            self.calls += 1
            pedals = [0.0, 0.0] if self.calls < 4 else [1.0, 1.0]
            wheel = 0.5 if self.calls < 8 else min(0.5 + (self.calls - 7) * 0.04, 0.9)
            return [{"name": n, "product_guid": g, "instance_guid": g, "state": {"axes": a, "buttons": []}}
                    for n, g, a in (("Pedaly", "{BBB}", pedals), ("Baza", "{AAA}", [wheel, 0.5]))]

    found = capture("axis", source=Source(), sleep=lambda s: None)
    assert found["device"]["name"] == "Baza" and found["axis"] == 0 and found["to"] > found["from"]

    class Inverted:
        """Pierwszy raport przychodzi dopiero z ruchem pedału, który w spoczynku ma 100%."""
        calls = 0

        def snapshot(self):
            self.calls += 1
            return [{"name": "Pedaly", "product_guid": "{BBB}", "instance_guid": "{BBB}",
                     "state": {"axes": [0.0 if self.calls < 3 else max(0.0, 1 - (self.calls - 3) * 0.05)], "buttons": []}}]

    found = capture("axis", source=Inverted(), sleep=lambda s: None)
    assert found["to"] < found["from"]


def test_large_controls_file_is_imported_and_saved_again(logged):
    station = logged.post("/api/stations", json={"name": "Laptop"}).json()["id"]
    text = INI + "".join(f"[__EXT_SECTION_WITH_A_LONG_NAME_FROM_CONTENT_MANAGER_{i}]\nJOY=0\nBUTTON={i}\n" for i in range(300))
    text += "[__CM_KEYS]\n" + "".join(f"K{i}=1\n" for i in range(150))
    with logged.app.state.db.transaction() as c:
        store_import(c, station, {"profile": import_profile(text)})
    profile = logged.get(f"/api/stations/{station}/controls").json()["profile"]
    assert len(profile["sections"]) == 305
    assert logged.put(f"/api/stations/{station}/controls", json=profile).status_code == 200
    assert logged.get(f"/api/stations/{station}/controls").json()["profile"] == profile
    too_big = {"sections": {f"S{i}": {"A": "1"} for i in range(1200)}}
    assert "1200 sekcji" in logged.put(f"/api/stations/{station}/controls", json=too_big).json()["detail"]


def test_panel_says_why_the_wheel_will_not_work():
    profile = import_profile(INI + "[BRAKES]\nJOY=1\nAXLE=1\n")
    assert problems(profile, ATTACHED) == []
    assert problems(profile, ATTACHED[:1]) == ["Nie podłączono „Baza” (Kierownica)", "Nie podłączono „Pedaly” (Gaz, Hamulec)"]
    profile["sections"]["STEER"].update(JOY="{BBB}", AXLE="2")
    assert problems(profile, ATTACHED) == ["Ta sama oś steruje: Kierownica, Gaz"]
    profile["sections"].pop("BRAKES")
    assert "Nieprzypisane: Hamulec" in problems(profile, ATTACHED)
    assert problems({"sections": {"HEADER": {"INPUT_METHOD": "KEYBOARD"}, "STEER": {"JOY": "-1"}}}, []) == []
    state = {"hardware": {"game_controllers": ATTACHED}}
    assert controls_item(state, profile)["state"] == "error" and controls_item({}, profile) is None
    assert controls_item(state, None)["state"] == "ok" and controls_item({"hardware": {"game_controllers": []}}, None)["optional"]


def test_trainee_mapping_for_absent_hardware_leaves_the_station_mapping():
    base = import_profile(INI)
    own = {"sections": {"STEER": {"JOY": "{DOM}", "AXLE": "4", "FF_GAIN": "0.5"}, "THROTTLE": {"GAMMA": "2"}}}
    merged = merge(base, bindings_for(own, base, ATTACHED))
    assert merged["sections"]["STEER"] == {"JOY": "{AAA}", "AXLE": "0", "FF_GAIN": "0.5"} and merged["sections"]["THROTTLE"]["GAMMA"] == "2"
    assert bindings_for(own, base, None) == own


def pedal(*values, rest=None):
    """Pedał, którego oś przyjmuje kolejne wartości; ostatnia zostaje."""
    class Source:
        calls = 0

        def snapshot(self):
            self.calls += 1
            return [{"name": "Pedaly", "product_guid": "{BBB}", "instance_guid": "{BBB}",
                     "state": {"axes": [0.5, values[min(self.calls, len(values)) - 1]], "buttons": []}}]

    ticks = iter(range(100_000))
    found = capture("pedal", source=Source(), sleep=lambda s: None, clock=lambda: next(ticks) / 50)
    return found["axis"], found["from"], found["to"]


def test_pedal_direction_comes_from_the_released_position():
    assert pedal(.02, .02, .4, .97, .97, .5, .02) == (1, .02, .97)
    assert pedal(.98, .98, .6, .05, .05, .5, .98) == (1, .98, .05)                   # oś odwrócona
    # Drugie wciśnięcie przytrzymane na dłużej nie odwraca osi.
    assert pedal(.98, .98, .5, .05, .5, .985, .5, *[.05] * 60, .5, .98) == (1, .98, .05)
    assert pedal(.5, .5, 1.0, .7, .1, .1, .6, 1.0) == (1, 1.0, .1)
    with pytest.raises(RuntimeError, match="za mało"):
        pedal(.02, .02, .22, .22)
    # Trzymany do końca czasu albo pierwszy raport dopiero przy wciśniętym: kierunek nieznany, więc lepiej poprosić o powtórzenie
    # niż zapisać gaz, który sam się wciska (tak działo się wcześniej).
    for held in ((.98, .98, .5, .05), (0.0, 0.0, .05, .05, .4, .8, .98)):
        with pytest.raises(RuntimeError, match="puszczony"):
            pedal(*held)


def test_automatic_clutch_is_on_when_the_wheel_has_no_clutch(tmp_path):
    wheel = "[HEADER]\nINPUT_METHOD=WHEEL\n"
    assert without_clutch(wheel) and without_clutch(wheel + "[CLUTCH]\nJOY=-1\nAXLE=2\n") and without_clutch(wheel + "[CLUTCH]\nJOY=0\nAXLE=-1\n")
    assert not without_clutch(wheel + "[CLUTCH]\nJOY=0\nAXLE=2\n") and not without_clutch("[HEADER]\nINPUT_METHOD=KEYBOARD\n")


def test_held_brake_is_reported_only_when_the_car_cannot_move():
    now = [0.0]
    watch = PedalWatch(clock=lambda: now[0])

    def drive(seconds, **state):
        seen = []
        for _ in range(int(seconds * 10)):
            now[0] += .1
            seen.append(watch.update(**{"gas": .8, "brake": 1.0, "gear": 2, "speed": 0.1, **state}))
        return sum(map(bool, seen))

    assert drive(1, gas=0, brake=0) == 0
    assert drive(2) == 0 and drive(5, gear=1) == 0 and drive(5, gas=0) == 0      # krótko, na luzie, bez gazu
    assert drive(5) == 1 and "100%" in watch.problem and drive(5) == 0           # jeden komunikat
    assert drive(1, brake=0) == 0 and watch.problem == ""
    assert drive(10, speed=90) == 0


def test_throttle_pressed_since_the_start_is_reported():
    now = [0.0]

    def drive(watch, seconds, gas, speed=0.0):
        seen = []
        for _ in range(int(seconds * 10)):
            now[0] += .1
            seen.append(watch.update(gas, 0.0, 1, speed))
        return sum(map(bool, seen))

    watch = PedalWatch(clock=lambda: now[0])
    assert drive(watch, 4, 1.0) == 0 and drive(watch, 4, 1.0, speed=60) == 1 and "Gaz" in watch.problem and drive(watch, 5, 1.0) == 0
    assert drive(watch, 1, 0.0) == 0 and watch.problem == ""
    assert drive(watch, 30, 1.0, speed=200) == 0                      # później długi pełny gaz to zwykła jazda


def test_pedal_preview_leaves_no_trace_in_the_log(logged):
    db = logged.app.state.db
    station = logged.post("/api/stations", json={"name": "Laptop"}).json()
    headers = {"Authorization": "Bearer " + station["token"]}
    beat = {"version": "1", "game": "idle", "hardware": {}, "capabilities": [], "catalog": []}
    assert logged.post("/api/agent/heartbeat", headers=headers, json=beat).status_code == 200
    audits = len(db.all("SELECT id FROM audit"))
    for _ in range(2):
        sent = logged.post(f"/api/stations/{station['id']}/controls/devices").json()["command_id"]
        assert logged.post(f"/api/agent/commands/{sent}/result", headers=headers,
                           json={"status": "succeeded", "result": {"devices": []}}).status_code == 200
        assert logged.get(f"/api/commands/{sent}").json()["result"] == {"devices": []}
        with db.transaction() as c:
            c.execute("UPDATE commands SET created=created-100")
    assert logged.get("/api/commands").json() == [] and len(db.all("SELECT id FROM audit")) == audits
    assert len(db.all("SELECT id FROM commands")) == 1


def test_devices_stay_open_between_commands(monkeypatch, tmp_path):
    """Drugi odczyt zna prawdziwe położenie pedałów; podłączenie innego sprzętu i początek jazdy zamykają urządzenia."""
    import threading
    from racecoach_agent import dinput
    from racecoach_agent.runtime import Agent
    opened = []

    class Fake:
        def __init__(self):
            opened.append(self)
            self.closed = False

        def snapshot(self):
            return []

        def close(self):
            self.closed = True

    monkeypatch.setattr(dinput, "DirectInput", Fake)
    agent = SimpleNamespace(active=None, controllers=[{"name": "Pedaly"}], inputs=None, inputs_for=None, inputs_used=0, inputs_lock=threading.Lock())
    read = lambda: Agent.controls_command(agent, "controls_devices", {})
    assert read() == {"devices": []} and read() and len(opened) == 1
    agent.controllers = [{"name": "Pedaly"}, {"name": "Baza"}]
    assert read() and len(opened) == 2 and opened[0].closed and not opened[1].closed
    agent.active = {"attempt_id": "x"}
    with pytest.raises(RuntimeError, match="W trakcie jazdy"):
        Agent.controls_command(agent, "controls_capture", {"kind": "pedal"})


def press(*frames, axes=(0.0,)):
    """Urządzenie, którego przyciski zmieniają się co odczyt; ostatni stan zostaje."""
    class Source:
        calls = 0

        def snapshot(self):
            self.calls += 1
            return [{"name": "Przyciski", "product_guid": "{DDD}", "instance_guid": "{DDD}",
                     "state": {"axes": list(axes), "buttons": list(frames[min(self.calls, len(frames)) - 1])}}]

    ticks = iter(range(10_000))
    return capture("button", source=Source(), sleep=lambda s: None, clock=lambda: next(ticks) / 10)


def test_button_held_all_the_time_is_not_taken_for_a_press():
    # Przycisk 7 (indeks 6) jest stale włączony i widać go dopiero w raporcie wywołanym naciśnięciem przycisku 3.
    assert press([], [], [6, 2], [6, 2], [6])["button"] == 2
    assert press([], [6], [6], [6, 2])["button"] == 2
    assert press([6], [6], [6, 2], axes=(0.3,))["button"] == 2       # urządzenie już raportowało: liczy się samo naciśnięcie
    assert press([], [4], [4], [])["button"] == 4                    # zwykłe naciśnięcie i puszczenie
    assert press([6], [], [6], axes=(0.3,))["button"] == 6           # puszczony i naciśnięty ponownie
    with pytest.raises(RuntimeError, match="Przycisk 7"):
        press([], [6])
    assert press([]) is None


def test_one_button_or_key_has_one_function(logged):
    station = logged.post("/api/stations", json={"name": "Laptop"}).json()["id"]
    put = lambda sections: logged.put(f"/api/stations/{station}/controls", json={"sections": sections})
    seven = {"JOY": "{AAA}", "BUTTON": "6"}
    reply = put({"ACTION_HORN": seven, "GLANCELEFT": {**seven, "JOY": "{aaa}"}})
    assert reply.status_code == 422 and reply.json()["detail"] == "Jeden przycisk 7 może mieć tylko jedną funkcję, a steruje: Klakson, Spojrzenie w lewo"
    assert put({"ACTION_HORN": {"KEY": "0x48"}, "DRS": {"KEY": "72"}}).status_code == 422
    assert put({"ACTION_HORN": seven, "SHIFTER": {"ACTIVE": "1", "JOY": "{AAA}", "GEAR_2": "6"}}).status_code == 422
    # Inne urządzenie, kombinacja z przyciskiem pomocniczym, wyłączona skrzynia i puste pola to nie powtórzenia.
    assert put({"ACTION_HORN": {**seven, "KEY": "-1"}, "GLANCELEFT": {"JOY": "{BBB}", "BUTTON": "6", "KEY": "-1"}, "DRS": {**seven, "BUTTON_MODIFICATOR": "2"},
                "KERS": {"JOY": "-1", "BUTTON": "6", "KEY": ""}, "SHIFTER": {"ACTIVE": "0", "JOY": "{AAA}", "GEAR_2": "6"}}).status_code == 200


def test_trainee_button_is_released_from_the_station_function():
    base = {"devices": [], "sections": {"ACTION_HORN": {"JOY": "{AAA}", "BUTTON": "6", "KEY": "0x48"}, "DRS": {"JOY": "{AAA}", "BUTTON": "1"}}}
    own = {"sections": {"GLANCELEFT": {"JOY": "{AAA}", "BUTTON": "6"}}}
    sections = own_bindings_win(merge(base, own), own)["sections"]
    assert sections["ACTION_HORN"] == {"JOY": "{AAA}", "BUTTON": "-1", "KEY": "0x48"}
    assert sections["GLANCELEFT"]["BUTTON"] == "6" and sections["DRS"]["BUTTON"] == "1"


def test_trainee_saves_only_own_settings_and_they_join_the_station_profile(logged):
    seed(logged.app.state.db)
    db = logged.app.state.db
    station = logged.post("/api/stations", json={"name": "Laptop"}).json()["id"]
    wheel_settings = {"firmware": "openffboard", "values": {"axis.0.degrees": 900}}
    assert logged.put(f"/api/stations/{station}/controls", json={"sections": {"STEER": {"FF_GAIN": "0.8"}}, "wheel": wheel_settings}).status_code == 200
    assert logged.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 60}).status_code == 200   # bez zgody: test_station_controls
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
