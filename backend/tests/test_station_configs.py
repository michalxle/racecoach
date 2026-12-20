"""Konfiguracje stanowisk i ustawienia kursanta osobne dla każdego modelu sprzętu."""
import json
import time

import pytest

from racecoach.controls import effective
from tests.test_station_controls import WHEEL, place  # noqa: F401

W1, W2, PEDALS = "{11111111-0000-0000-0000-504944564944}", "{22222222-0000-0000-0000-504944564944}", "{33333333-0000-0000-0000-504944564944}"


def device(guid, buttons=12, axes=1, name="Kierownica"):
    return {"name": name, "product_guid": guid, "buttons": buttons, "axes": axes}


def hardware(*devices, firmware="openffboard"):
    return {"connected": True, "firmware_id": firmware, "game_controllers": list(devices)}


def wheel(guid, **more):
    return {"STEER": {"JOY": guid, "AXLE": "0"}, "GEARUP": {"JOY": guid, "BUTTON": "1"}, **more}


def test_settings_are_remembered_for_each_wheel_and_keys_work_everywhere(place):
    c, path = place.c, f"/api/trainees/anna/controls?station_id={place.id}"
    read = lambda: c.get(path).json()
    put = lambda sections, **more: c.put(path, json={"sections": sections, **more})
    place.state(hardware=hardware(device(W1), device(PEDALS, 0, 3, "Pedały")))
    c.put(f"/api/stations/{place.id}/controls", json={"sections": wheel(W1)})
    assert read() == {"overrides": None, "new_wheel": "Kierownica"}
    mine = {"GEARUP": {"JOY": W1, "BUTTON": "5", "KEY": "0x47"}, "STEER": {"LOCK": "540"}, "THROTTLE": {"JOY": PEDALS, "AXLE": "1", "GAMMA": "1.4"}}
    assert put(mine, wheel=WHEEL).status_code == 200
    assert read()["overrides"]["sections"] == mine and read()["overrides"]["wheel"] == WHEEL and read()["new_wheel"] is None
    # Inna kierownica na tej samej bazie (inna liczba przycisków) i te same pedały.
    place.state(hardware=hardware(device(W1, 24), device(PEDALS, 0, 3, "Pedały")))
    assert read()["new_wheel"] == "Kierownica"
    assert read()["overrides"]["sections"] == {"GEARUP": {"KEY": "0x47"}, "THROTTLE": mine["THROTTLE"]}
    assert put({"GEARUP": {"JOY": W1, "BUTTON": "20", "KEY": "0x47"}, "THROTTLE": mine["THROTTLE"]}, wheel=WHEEL).status_code == 200
    # Kierownica z inną bazą: zostają tylko klawisze.
    place.state(hardware=hardware(device(W2), firmware="ffbeast"))
    assert read()["overrides"] == {"devices": [], "sections": {"GEARUP": {"KEY": "0x47"}}} and read()["new_wheel"] is None   # skręt stanowiska to W1
    result = effective(place.db, place.id, "anna")
    assert result["wheel_trainee"] is None and result["sections"]["GEARUP"]["BUTTON"] == "1"
    # Powrót do pierwszej.
    place.state(hardware=hardware(device(W1), device(PEDALS, 0, 3, "Pedały")))
    assert read()["overrides"]["sections"] == mine
    result = effective(place.db, place.id, "anna")
    assert result["sections"]["STEER"] == {"JOY": W1, "AXLE": "0", "LOCK": "540"} and result["wheel_trainee"] == WHEEL
    assert put({}).status_code == 200 and read() == {"overrides": None, "new_wheel": None}
    place.state(hardware=hardware(device(W1, 24)))
    assert read()["overrides"]["sections"]["GEARUP"]["BUTTON"] == "20"


def test_settings_from_the_previous_version_move_to_their_hardware(place):
    old = {"devices": [{"name": "Kierownica", "product_guid": W1}], "wheel": WHEEL,
           "sections": {"GEARUP": {"JOY": W1, "BUTTON": "5", "KEY": "0x47"}, "FF_TWEAKS": {"MIN_FF": "0.1"}}}
    place.db.connection.execute("INSERT INTO trainee_controls VALUES ('anna',?,1)", (json.dumps(old),)); place.db.connection.commit()
    path = f"/api/trainees/anna/controls?station_id={place.id}"
    place.state(hardware=hardware(device(W2)))
    assert "BUTTON" not in place.c.get(path).json()["overrides"]["sections"]["GEARUP"]
    assert place.c.put(path, json={"sections": {"GEARDN": {"JOY": W2, "BUTTON": "2"}}, "wheel": WHEEL}).status_code == 200
    place.state(hardware=hardware(device(W1)))
    found = place.c.get(path).json()
    assert found["overrides"]["sections"]["GEARUP"] == {"JOY": W1, "BUTTON": "5"} and found["new_wheel"] is None
    # Starszy program stanowiska nie podaje listy sprzętu: działa wszystko, co zapisano.
    place.state()
    assert set(place.c.get(path).json()["overrides"]["sections"]) == {"GEARUP", "GEARDN"}


def test_one_configuration_drives_many_stations(place):
    c = place.c
    place.state(hardware=hardware(device(W1)))
    c.put(f"/api/stations/{place.id}/controls", json={"sections": wheel(W1)})
    made = c.post("/api/station-configs", json={"name": "Formuła", "station_id": place.id})
    assert made.status_code == 201 and c.post("/api/station-configs", json={"name": "formuła"}).status_code == 409
    config = f"/api/station-configs/{made.json()['id']}"
    for station in (place.id, place.other):
        assert c.put(f"/api/stations/{station}/config", json={"config_id": made.json()["id"]}).status_code == 200
    saved = c.put(config, json={"sections": wheel(W1, GEARDN={"JOY": W1, "BUTTON": "2"}), "wheel": WHEEL})
    assert saved.json() == {"ok": True, "stations": 2}
    # Baza wolnego, połączonego stanowiska zmienia się od razu; drugie dostanie ustawienia przy jeździe.
    sent = place.db.all("SELECT station_id,payload FROM commands WHERE kind='controls_wheel_apply'")
    assert [s["station_id"] for s in sent] == [place.id] and json.loads(sent[0]["payload"]) == {"role": "instructor", "values": WHEEL["values"]}
    shown = c.get(f"/api/stations/{place.other}/controls").json()
    assert shown["config"]["name"] == "Formuła" and shown["profile"]["sections"]["GEARDN"]["BUTTON"] == "2"
    assert effective(place.db, place.other, "anna")["wheel"] == WHEEL
    own = f"/api/agent/station/stations/{place.id}/controls"
    assert place.screen.put(own, json={"sections": {}}).status_code == 409 and place.screen.post(own + "/import").status_code == 409
    assert c.delete(config).status_code == 409
    assert [s["name"] for s in c.get("/api/station-configs").json()[0]["stations"]]
    for station in (place.id, place.other):
        c.put(f"/api/stations/{station}/config", json={"config_id": None})
    assert "GEARDN" not in c.get(f"/api/stations/{place.id}/controls").json()["profile"]["sections"]     # wraca własny profil
    assert c.delete(config).status_code == 200


def login_teacher(place):
    return place.screen.post("/api/agent/station/login", json={"email": "teacher@local", "password": "test-password"})


def test_instructor_drives_at_the_station_without_asking_and_outside_the_ranking(place):
    c, s = place.c, place.screen
    place.state()
    assert login_teacher(place).status_code == 200
    data = place.data()
    assert data["user"]["role"] == "instructor" and data["attempts"] == []
    assert "teacher" not in {t["id"] for t in c.get("/api/trainees").json()}
    # Tylko jazda i sprzęt; zarządzanie zostaje w panelu.
    for call in (s.get("/api/stations"), s.get("/api/backups"), s.post("/api/trainees", json={"name": "Xy", "email": "x@x", "password": "haslo-kursanta"}),
                 s.delete("/api/trainees/anna")):
        assert call.status_code == 403
    assert c.delete("/api/trainees/teacher").status_code == 404
    own = f"/api/agent/station/stations/{place.id}/controls"
    assert s.put(own, json={"sections": {}, "wheel": WHEEL}).status_code == 200                     # bez prośby o zgodę
    assert s.put("/api/trainees/teacher/controls", json={"sections": {}, "wheel": WHEEL}).status_code == 200
    quick = {"station_id": place.id, "track_id": "monza", "car": "ks_mazda_mx5_cup"}
    started = s.post("/api/ride/quick", json=quick)
    assert started.status_code == 201, started.text
    attempt = started.json()["attempts"][0]
    assert s.get("/api/ride").json()["active"]["id"] == attempt and place.data()["driving"] == "Instruktor"
    assert s.post("/api/ride/stop").status_code == 200
    with place.db.transaction() as t:
        t.execute("UPDATE attempts SET status='completed' WHERE id=?", (attempt,))
        t.execute("UPDATE runs SET status='completed'")
        t.execute("INSERT INTO laps(attempt_id,lap_no,lap,time_ms,valid,created) VALUES (?,0,0,90000,1,1)", (attempt,))
    assert "ks_mazda_mx5_cup" not in {r["car"] for r in c.get("/api/combos").json()}
    place.login()
    assert s.post("/api/ride/quick", json=quick).status_code == 403                                   # kursant nadal prosi


def test_instructor_starts_a_scenario(place):
    place.state(); login_teacher(place)
    made = place.c.post("/api/exercises", json={"title": "Monza", "track_id": "monza", "car": "ks_mazda_mx5_cup"}).json()["id"]
    assert place.screen.post("/api/ride/now", json={"exercise_id": made, "station_id": place.id}).status_code == 201
    place.login()
    assert place.screen.post("/api/ride/now", json={"exercise_id": made, "station_id": place.id}).status_code == 403


def test_trainee_chooses_the_shared_lap_of_the_instructor(place):
    from racecoach.coaching import coach_payload
    c, s, db = place.c, place.screen, place.db
    login_teacher(place)
    with db.transaction() as t:      # przejazd Leny należy teraz do instruktora
        t.execute("DELETE FROM exercise_references")
        t.execute("UPDATE attempts SET trainee_id='teacher' WHERE id='seed-attempt-3'")
    laps = c.get("/api/attempts/seed-attempt-3/laps").json()
    lap = next(l["lap"] for l in laps if l["complete"])
    share = lambda attempt="seed-attempt-3", who=("anna",): c.put(f"/api/attempts/{attempt}/shares", json={"lap": lap, "trainee_ids": list(who)})
    assert share("seed-attempt-1").status_code == 422 and share().status_code == 200
    assert c.get("/api/attempts/seed-attempt-3/shares").json() == {"lap": lap, "trainee_ids": ["anna"]}
    place.login()
    shared = next(a for a in s.get("/api/agent/station/data").json()["attempts"] if a["id"] == "seed-attempt-3")
    assert shared["trainee_id"] == "reference" and shared["trainee_name"] == "Instruktor: Instruktor" and shared["shared_lap"] == lap
    assert [l["lap"] for l in s.get("/api/agent/station/attempts/seed-attempt-3/laps").json()] == [lap]
    run = db.one("SELECT r.* FROM runs r JOIN attempts a ON a.run_id=r.id WHERE a.id='seed-attempt-3'")
    scenario = json.loads(run["scenario"])
    at = {"track": scenario["track_id"], "layout": scenario["layout"], "car": scenario["car"]}
    assert [x["attempt_id"] for x in s.get("/api/references", params=at).json()["shared"]] == ["seed-attempt-3"]
    source = lambda: ((coach_payload(db, {**db.one("SELECT * FROM attempts WHERE id='seed-attempt-1'"), "plan_item_id": None}, run,
                                     db.one("SELECT * FROM exercises WHERE id=?", (run["exercise_id"],)))["reference"]) or {}).get("source")
    before = source()
    assert s.put("/api/references", json={**at, "source": "shared", "attempt_id": "seed-attempt-3"}).status_code == 200
    assert source() == "shared"
    place.login("piotr")
    assert s.get("/api/agent/station/attempts/seed-attempt-3/laps").status_code == 403
    assert s.put("/api/references", json={**at, "source": "shared", "attempt_id": "seed-attempt-3"}).status_code == 404
    assert share(who=()).status_code == 200 and source() == before                                    # cofnięte udostępnienie
    assert c.delete("/api/attempts/seed-attempt-3").status_code in (200, 409)
