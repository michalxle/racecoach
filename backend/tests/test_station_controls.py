"""Ekran stanowiska: co działa bez logowania, konto kursanta, jazda z planu, baza DD za zgodą instruktora i powtórki."""
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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
        c.execute("UPDATE users SET password_hash=? WHERE id IN ('anna','piotr')", (password_hash("haslo-kursanta"),))
    place = type("Place", (), {})()
    place.c, place.db, place.id, place.other = logged, db, first["id"], second["id"]
    # Agent wysyła zapytania z tokenem stanowiska i bez ciasteczka przeglądarki instruktora.
    screen = TestClient(logged.app, headers=auth)
    place.screen, place.second = screen, TestClient(logged.app, headers=other)
    place.login = lambda who="anna", client=screen, password="haslo-kursanta": client.post(
        "/api/agent/station/login", json={"email": db.one("SELECT email FROM users WHERE id=?", (who,))["email"], "password": password})
    place.data = lambda client=screen: client.get("/api/agent/station/data").json()
    place.state = lambda **state: db.connection.execute("UPDATE stations SET state=?,last_seen=? WHERE id=?", (
        json.dumps({"version": "1", "game": "idle", "catalog": ["car:training_gt", "track:demo_circuit:training", "track:monza:", "car:ks_mazda_mx5_cup"], **state}),
        time.time(), first["id"])) and db.connection.commit()
    return place


def test_without_login_only_general_functions_work(place):
    s, own = place.screen, f"/api/agent/station/stations/{place.id}"
    assert place.data()["user"] is None and place.data()["attempts"] == []
    horn = {"sections": {"ACTION_HORN": {"KEY": "0x48"}}}
    assert s.put(own + "/controls", json=horn).status_code == 200
    assert s.get(own + "/controls").json()["profile"]["sections"] == horn["sections"]
    for path, body in (("import", {}), ("devices", {}), ("capture", {"kind": "pedal"})):
        sent = s.post(f"{own}/controls/{path}", json=body)
        assert sent.status_code == 202 and s.get(f"/api/agent/station/commands/{sent.json()['command_id']}").json()["status"] == "queued"
    for path in ("/plans", "/attempts", "/ride", "/trainees/anna/controls", "/trainees/anna/wheel-access", "/runs/seed-run-1/replay"):
        assert s.get("/api" + path).status_code == 401, path
    assert s.get("/api/agent/station/attempts/seed-attempt-1/laps").status_code == 401
    assert s.post(f"/api/stations/{place.id}/controls/wheel").status_code == 401
    assert s.put(own + "/controls", json={**horn, "wheel": WHEEL}).status_code == 403          # bazy stanowiska nie zmieni nikt poza instruktorem
    assert s.get(f"/api/agent/station/stations/{place.other}/controls").status_code == 403
    foreign = place.c.post(f"/api/stations/{place.other}/controls/devices").json()["command_id"]
    assert s.get(f"/api/agent/station/commands/{foreign}").status_code == 404


def test_login_gives_the_trainee_own_rights_and_shows_them_to_the_instructor(place):
    s = place.screen
    assert place.login(password="zle-haslo").status_code == 401
    teacher = s.post("/api/agent/station/login", json={"email": "teacher@local", "password": "test-password"})
    assert teacher.status_code == 403 and place.data()["user"] is None
    assert place.login().status_code == 200
    data = place.data()
    assert data["user"]["id"] == "anna" and {a["trainee_id"] for a in data["attempts"]} == {"anna", "reference"}
    assert {p["trainee_id"] for p in s.get("/api/plans").json()} == {"anna"}
    assert s.get("/api/agent/station/attempts/seed-attempt-1/laps").status_code == 200
    assert s.get("/api/agent/station/attempts/seed-attempt-3/laps").status_code == 403          # przejazd Leny
    assert s.get("/api/stations").status_code == 403 and s.get("/api/trainees/piotr/controls").status_code == 403
    listed = lambda: {x["id"]: (x["session"] or {}).get("trainee_id") for x in place.c.get("/api/stations").json()}
    assert listed()[place.id] == "anna" and listed()[place.other] is None
    # Jedna osoba jest na jednym stanowisku, a nowa na tym samym zastępuje poprzednią.
    assert place.login(client=place.second).status_code == 200
    assert listed()[place.id] is None and listed()[place.other] == "anna"
    place.login("piotr")
    assert place.data()["user"]["id"] == "piotr"
    assert place.c.post(f"/api/stations/{place.id}/logout").status_code == 200 and place.data()["user"] is None
    assert s.post(f"/api/stations/{place.other}/logout").status_code == 401


def test_idle_trainee_is_signed_out_but_not_during_a_ride(place):
    place.login()
    ago = lambda s: (place.db.connection.execute("UPDATE station_sessions SET seen=?", (time.time() - s,)), place.db.connection.commit())
    ago(1700)
    assert place.data()["user"]
    assert place.screen.post("/api/agent/station/activity").status_code == 200
    ago(1801)
    place.db.connection.execute("UPDATE attempts SET status='running',station_id=? WHERE id='seed-attempt-1'", (place.id,))
    assert place.data()["user"]
    place.db.connection.execute("UPDATE attempts SET status='completed' WHERE id='seed-attempt-1'")
    assert place.data()["user"]                                                                # pełny czas na obejrzenie przejazdu
    ago(1801)
    assert place.data()["user"] is None and place.screen.get("/api/plans").status_code == 401


def test_signed_in_trainee_starts_own_plan_and_asks_for_a_quick_ride(place):
    place.state()
    place.login()
    ride = place.screen.get("/api/ride").json()
    assert [x["id"] for x in ride["stations"]] == [place.id] and ride["stations"][0]["blocked"] == ""
    assert place.screen.post("/api/ride/plan", json={"plan_item_id": "piotr-1", "station_id": place.id}).status_code == 404
    quick = {"station_id": place.id, "track_id": "monza", "car": "ks_mazda_mx5_cup"}
    assert place.screen.post("/api/ride/requests", json=quick).status_code == 201
    (request,) = place.c.get("/api/ride/requests").json()
    assert request["trainee_name"] == "Anna Kowalska"
    assert place.screen.delete(f"/api/ride/requests/{request['id']}").status_code == 200
    monza = place.c.post("/api/exercises", json={"title": "Monza", "track_id": "monza", "car": "ks_mazda_mx5_cup"}).json()["id"]
    with place.db.transaction() as c:
        c.execute("UPDATE plan_items SET exercise_id=? WHERE id='anna-0'", (monza,))
    started = place.screen.post("/api/ride/plan", json={"plan_item_id": "anna-0", "station_id": place.id})
    assert started.status_code == 201, started.text
    row = place.db.one("SELECT trainee_id,station_id,plan_item_id FROM attempts WHERE id=?", (started.json()["attempts"][0],))
    assert dict(row) == {"trainee_id": "anna", "station_id": place.id, "plan_item_id": "anna-0"}


def test_wheel_base_opens_for_the_account_for_the_time_set_by_the_instructor(place):
    s, path, own = place.screen, f"/api/stations/{place.id}/controls/wheel", {"sections": {}, "wheel": WHEEL}
    place.state(); place.login()
    assert s.post(path).status_code == 403 and s.put("/api/trainees/anna/controls", json=own).status_code == 403
    assert s.post("/api/trainees/anna/wheel-access").json()["status"] == "pending"
    (row,) = place.c.get("/api/wheel-access").json()
    assert (row["trainee_id"], row["status"], row["place"]) == ("anna", "pending", "Stanowisko 1")
    assert s.post(path).status_code == 403                                                     # sama prośba nie odblokowuje
    assert s.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 60}).status_code == 403
    assert place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 2}).status_code == 422
    granted = place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 45}).json()
    assert granted["status"] == "open" and 44 * 60 < granted["until"] - time.time() <= 45 * 60
    assert s.post(path).status_code == 202 and s.post(path + "/apply", json={"values": {"axis.0.degrees": 540}}).status_code == 202
    roles = [json.loads(r["payload"])["role"] for r in place.db.all("SELECT payload FROM commands WHERE kind LIKE 'controls_wheel%'")]
    assert roles == ["trainee", "trainee"]
    assert s.put("/api/trainees/anna/controls", json=own).status_code == 200
    # Zgoda i ustawienia należą do osoby: działają na drugim stanowisku, a nie u kolejnej osoby na tym.
    from racecoach.controls import effective
    assert effective(place.db, place.other, "anna")["wheel_trainee"] == WHEEL
    place.login("anna", place.second)
    assert place.second.get("/api/trainees/anna/wheel-access").json()["status"] == "open"
    place.login("piotr")
    assert s.post(path).status_code == 403
    place.login("anna")
    with place.db.transaction() as c:
        c.execute("UPDATE wheel_access SET until=?", (time.time() - 1,))
    assert s.get("/api/trainees/anna/wheel-access").json()["status"] == "locked" and place.c.get("/api/wheel-access").json() == []
    # Po czasie: zapisana baza zostaje, sterowanie w grze można zmieniać, a innej wartości bazy już nie.
    assert s.put("/api/trainees/anna/controls", json={"sections": {"STEER": {"LOCK": "720"}}, "wheel": WHEEL}).status_code == 200
    assert s.put("/api/trainees/anna/controls", json={"sections": {}}).status_code == 403


def test_instructor_can_refuse_and_revoke(place):
    ask = lambda: place.c.post("/api/trainees/anna/wheel-access").json()["status"]
    ask()
    assert place.c.post("/api/trainees/anna/wheel-access/reject", json={"reason": "Ustawimy to razem"}).status_code == 200
    assert place.c.get("/api/trainees/anna/wheel-access").json() == {"status": "rejected", "until": None, "reason": "Ustawimy to razem"}
    assert place.c.post("/api/trainees/anna/wheel-access/reject", json={}).status_code == 409
    assert ask() == "pending"                                                                  # można poprosić ponownie
    place.c.post("/api/trainees/anna/wheel-access/grant", json={"minutes": 30})
    assert place.c.post("/api/trainees/anna/wheel-access/revoke").json()["status"] == "locked"
    ask()
    with place.db.transaction() as c:
        c.execute("UPDATE wheel_access SET updated=updated-3600")
    assert place.c.get("/api/wheel-access").json() == []


def test_trainee_replays_own_rides_on_the_map_and_in_the_game(place):
    s = place.screen
    place.login()
    shown = s.get("/api/runs/seed-run-1/replay")
    assert shown.status_code == 200 and [t["attempt_id"] for t in shown.json()["tracks"]] == ["seed-attempt-1"]
    assert s.get("/api/runs/seed-run-3/replay").status_code == 403
    place.state(capabilities=["replay.csp"])
    assert s.post("/api/attempts/seed-attempt-3/replay", json={"station_id": place.id}).status_code == 403
    sent = s.post("/api/attempts/seed-attempt-1/replay", json={"station_id": place.id})
    assert sent.status_code == 202, sent.text
    assert s.get(f"/api/replay/commands/{sent.json()['command_id']}").json()["status"] == "queued"
    place.state(replay={"attempt_id": "seed-attempt-1"})
    s.post("/api/agent/station/logout")
    assert [x["id"] for x in s.get("/api/agent/station/replay/stations").json()] == [place.id]
    assert s.post(f"/api/agent/station/stations/{place.id}/replay/stop").status_code == 202      # odtwarzanie kończy każdy, kto siedzi przy grze


def test_agent_forwards_the_listed_paths_and_nothing_more():
    screen = "/api/agent/station"
    for method, path in (("GET", "/stations/ab/controls"), ("PUT", "/stations/ab/controls"), ("POST", "/stations/ab/controls/capture"),
                         ("POST", "/stations/ab/replay/stop"), ("GET", "/commands/ab")):
        assert central_path(method, "/api" + path) == screen + path
    for method, path in (("GET", "/plans"), ("GET", "/ride"), ("POST", "/ride/plan"), ("DELETE", "/ride/requests/ab"), ("PUT", "/trainees/anna/controls"),
                         ("POST", "/stations/ab/controls/wheel/apply"), ("POST", "/trainees/anna/wheel-access"), ("POST", "/attempts/ab/replay")):
        assert central_path(method, "/api" + path) == "/api" + path
    assert central_path("POST", "/api/station/login") == screen + "/login"
    for method, path in (("POST", "/trainees/anna/wheel-access/grant"), ("GET", "/wheel-access"), ("GET", "/trainees"), ("POST", "/runs/ab/stop"),
                         ("PUT", "/trainees/anna"), ("POST", "/stations/ab/controls"), ("GET", "/stations/../x/controls"), ("POST", "/auth/password"),
                         ("DELETE", "/attempts/ab"), ("POST", "/ride/requests/ab/approve")):
        assert central_path(method, "/api" + path) is None
