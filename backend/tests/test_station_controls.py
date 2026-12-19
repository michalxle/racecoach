"""Ekran stanowiska: sterowanie w grze bez zgody, baza DD za zgodą instruktora dla osoby, powtórki na mapie i w grze."""
import json
import sys
import time
from pathlib import Path

import pytest

from racecoach.security import password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.overlay.server import central_path

WHEEL = {"firmware": "openffboard", "values": {"axis.0.degrees": 540}}


@pytest.fixture
def place(logged):
    from tests.test_extras import stations
    (first, auth), (second, other) = stations(logged, 2)
    db = logged.app.state.db
    with db.transaction() as c:
        c.execute("UPDATE attempts SET station_id=? WHERE id='seed-attempt-1'", (first["id"],))
    place = type("Place", (), {})()
    place.c, place.db, place.id, place.other = logged, db, first["id"], second["id"]
    place.get = lambda path, **kw: logged.get("/api/agent/station" + path, headers=auth, **kw)
    place.post = lambda path, body=None: logged.post("/api/agent/station" + path, headers=auth, json=body or {})
    place.put = lambda path, body: logged.put("/api/agent/station" + path, headers=auth, json=body)
    place.commands = lambda: [(r["kind"], json.loads(r["payload"])) for r in db.all("SELECT kind,payload FROM commands ORDER BY created")]
    return place


def test_game_controls_need_no_permission_and_stay_with_the_person(place):
    horn = {"sections": {"ACTION_HORN": {"KEY": "0x48"}}}
    assert place.put(f"/stations/{place.id}/controls", horn).status_code == 200
    assert place.get(f"/stations/{place.id}/controls").json()["profile"]["sections"] == horn["sections"]
    assert place.put("/trainees/anna/controls", {"sections": {"STEER": {"FF_GAIN": "0.5"}}}).status_code == 200
    # Ustawienia osoby działają na każdym stanowisku.
    from racecoach.controls import effective
    assert effective(place.db, place.other, "anna")["sections"]["STEER"]["FF_GAIN"] == "0.5"
    for path, body in (("import", {}), ("devices", {}), ("capture", {"kind": "pedal"})):
        sent = place.post(f"/stations/{place.id}/controls/{path}", body)
        assert sent.status_code == 202 and place.get(f"/commands/{sent.json()['command_id']}").json()["status"] == "queued"
    assert [s["id"] for s in place.get("/controls/stations").json()] == [place.id]
    assert {"id": "anna", "name": "Anna Kowalska"} in place.get("/data").json()["people"]


def test_station_screen_controls_only_its_own_station(place):
    assert place.get(f"/stations/{place.other}/controls").status_code == 403
    assert place.put(f"/stations/{place.other}/controls", {"sections": {}}).status_code == 403
    assert place.post(f"/stations/{place.other}/controls/capture", {"kind": "axis"}).status_code == 403
    assert place.put("/trainees/nikt/controls", {"sections": {}}).status_code == 404
    assert place.c.get("/api/agent/station/controls/stations").status_code == 401
    foreign = place.c.post(f"/api/stations/{place.other}/controls/devices").json()["command_id"]
    assert place.get(f"/commands/{foreign}").status_code == 404


def test_wheel_base_opens_for_the_person_for_the_time_set_by_the_instructor(place):
    path = f"/stations/{place.id}/controls/wheel"
    own = {"sections": {}, "wheel": WHEEL}
    assert place.post(path, {"trainee_id": "anna"}).status_code == 403 and place.put("/trainees/anna/controls", own).status_code == 403
    assert place.post(path).status_code == 404                                      # bez wybranej osoby
    assert place.post("/trainees/anna/wheel-access").json()["status"] == "pending"
    (row,) = place.c.get("/api/wheel-access").json()
    assert (row["trainee_id"], row["status"], row["place"]) == ("anna", "pending", "Stanowisko 1")
    assert place.post(path, {"trainee_id": "anna"}).status_code == 403               # sama prośba nie odblokowuje
    assert place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 2}).status_code == 422
    granted = place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 45}).json()
    assert granted["status"] == "open" and 44 * 60 < granted["until"] - time.time() <= 45 * 60
    assert place.post(path, {"trainee_id": "anna"}).status_code == 202
    assert place.post(path + "/apply", {"trainee_id": "anna", "values": {"axis.0.degrees": 540}}).status_code == 202
    assert [p["role"] for k, p in place.commands() if k.startswith("controls_wheel")] == ["trainee", "trainee"]
    assert place.put("/trainees/anna/controls", own).status_code == 200
    assert place.post(path, {"trainee_id": "piotr"}).status_code == 403              # zgoda dotyczy osoby, nie stanowiska
    # Profil stanowiska: bazy nie zmieni nikt poza instruktorem, także w czasie czyjejś zgody.
    assert place.put(f"/stations/{place.id}/controls", own).status_code == 403
    with place.db.transaction() as c:
        c.execute("UPDATE wheel_access SET until=?", (time.time() - 1,))
    assert place.get("/trainees/anna/wheel-access").json()["status"] == "locked" and place.c.get("/api/wheel-access").json() == []
    assert place.post(path, {"trainee_id": "anna"}).status_code == 403
    # Po czasie: zapisana baza zostaje, sterowanie w grze można zmieniać, a innej wartości bazy już nie.
    assert place.put("/trainees/anna/controls", {"sections": {"STEER": {"LOCK": "720"}}, "wheel": WHEEL}).status_code == 200
    assert place.put("/trainees/anna/controls", {"sections": {}, "wheel": {**WHEEL, "values": {"axis.0.degrees": 900}}}).status_code == 403
    assert place.put("/trainees/anna/controls", {"sections": {}}).status_code == 403


def test_instructor_can_refuse_and_revoke(place):
    place.post("/trainees/anna/wheel-access")
    assert place.c.post("/api/trainees/anna/wheel-access/reject", json={"reason": "Ustawimy to razem"}).status_code == 200
    assert place.get("/trainees/anna/wheel-access").json() == {"status": "rejected", "until": None, "reason": "Ustawimy to razem"}
    assert place.c.post("/api/trainees/anna/wheel-access/reject", json={}).status_code == 409
    assert place.post("/trainees/anna/wheel-access").json()["status"] == "pending"   # można poprosić ponownie
    place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 30})
    assert place.c.post("/api/trainees/anna/wheel-access/revoke").json()["status"] == "locked"
    place.post("/trainees/anna/wheel-access")
    with place.db.transaction() as c:
        c.execute("UPDATE wheel_access SET updated=updated-3600")
    assert place.c.get("/api/wheel-access").json() == []


def test_trainee_panel_needs_the_same_permission(place):
    with place.db.transaction() as c:
        c.execute("UPDATE users SET password_hash=? WHERE id='anna'", (password_hash("haslo-anny"),))
    email = place.db.one("SELECT email FROM users WHERE id='anna'")["email"]
    place.c.post("/api/auth/login", json={"email": email, "password": "haslo-anny"})
    assert place.c.post(f"/api/stations/{place.id}/controls/wheel", json={}).status_code == 403
    assert place.c.post("/api/trainees/piotr/wheel-access").status_code == 403
    assert place.c.post("/api/trainees/anna/wheel-access").json()["status"] == "pending"
    assert place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 60}).status_code == 403
    assert place.c.get("/api/wheel-access").status_code == 403
    with place.db.transaction() as c:
        c.execute("UPDATE wheel_access SET status='open',until=?", (time.time() + 600,))
    # Wskazanie innej osoby w zapytaniu nie obchodzi zgody: liczy się zalogowany.
    assert place.c.post(f"/api/stations/{place.id}/controls/wheel", json={"trainee_id": "piotr"}).status_code == 202


def test_station_replays_rides_on_the_map_and_in_the_game(place):
    run = place.db.one("SELECT run_id FROM attempts WHERE id='seed-attempt-1'")["run_id"]
    shown = place.get(f"/runs/{run}/replay")
    assert shown.status_code == 200 and [t["attempt_id"] for t in shown.json()["tracks"]] == ["seed-attempt-1"]
    with place.db.transaction() as c:
        c.execute("UPDATE attempts SET station_id=? WHERE id='seed-attempt-3'", (place.other,))
    foreign = place.db.one("SELECT run_id FROM attempts WHERE id='seed-attempt-3'")["run_id"]
    assert place.get(f"/runs/{foreign}/replay").status_code == 403
    (track,) = place.get("/tracks").json()
    assert track["id"] == "demo-loop" and len(track["geometry"]) > 100
    assert [s["id"] for s in place.get("/replay/stations").json()] == [place.id]
    assert place.post("/attempts/seed-attempt-1/replay", {"station_id": place.other}).status_code == 403
    assert place.post("/attempts/seed-attempt-3/replay", {"station_id": place.id}).status_code == 403
    state = {"version": "1", "game": "idle", "capabilities": ["replay.csp"], "catalog": ["car:training_gt", "track:demo_circuit:training"]}
    with place.db.transaction() as c:
        c.execute("UPDATE stations SET state=?,last_seen=? WHERE id=?", (json.dumps(state), time.time(), place.id))
    sent = place.post("/attempts/seed-attempt-1/replay", {"station_id": place.id})
    assert sent.status_code == 202, sent.text
    assert place.get(f"/replay/commands/{sent.json()['command_id']}").json()["status"] == "queued"
    assert place.commands()[-1][0] == "replay_start"


def test_agent_forwards_the_new_paths_and_nothing_more():
    screen = "/api/agent/station"
    for method, path in (("GET", "/stations/ab/controls"), ("PUT", "/stations/ab/controls"), ("PUT", "/trainees/anna/controls"), ("GET", "/tracks"),
                         ("POST", "/stations/ab/controls/wheel/apply"), ("POST", "/trainees/anna/wheel-access"), ("GET", "/runs/ab/replay"),
                         ("POST", "/attempts/ab/replay"), ("GET", "/replay/commands/ab"), ("GET", "/commands/ab")):
        assert central_path(method, "/api" + path) == screen + path
    for method, path in (("POST", "/trainees/anna/wheel-access/grant"), ("GET", "/wheel-access"), ("GET", "/trainees"), ("POST", "/runs/ab/stop"),
                         ("PUT", "/trainees/anna"), ("POST", "/stations/ab/controls"), ("GET", "/stations/../x/controls"), ("PUT", "/review")):
        assert central_path(method, "/api" + path) is None
