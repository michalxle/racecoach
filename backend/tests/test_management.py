"""Konta, edycja i usuwanie z panelu, jazda uruchamiana przez kursanta oraz błędy z testu użytkowego 19.12."""
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from racecoach.security import password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent import dinput
from racecoach_agent.hardware import Hardware
from racecoach_agent.shared_memory import Static, same_id
from test_controls import FakeLink

PASSWORD = "test-password"


@pytest.fixture
def world(logged):
    """Centrala z torem, scenariuszem, wolnym stanowiskiem, kursantką Alą i jej planem."""
    app, db = logged.app, logged.app.state.db
    w = type("World", (), {})()
    w.api, w.db, w.app = logged, db, app
    ok = lambda r, code=201: (r.status_code == code or pytest.fail(f"{r.status_code} {r.text}")) and r.json()
    w.ok = ok
    with db.transaction() as c:
        c.execute("INSERT INTO tracks(id,name,layout,length,geometry,sections,version,source,game_id) VALUES "
                  "('monza','Monza','',5793,'[]','[]','1','ai','monza')")
    w.station = ok(logged.post("/api/stations", json={"name": "Stanowisko A"}))["id"]
    w.online = lambda sid=None, game="idle": beat(db, sid or w.station, game)
    w.online()
    w.ala = ok(logged.post("/api/trainees", json={"name": "Ala Testowa", "email": "ala@local", "password": PASSWORD, "notes": "tajne"}))["id"]
    w.exercise = ok(logged.post("/api/exercises", json={"title": "Monza", "track_id": "monza", "car": "abarth500"}))["id"]
    w.plan = ok(logged.post("/api/plans", json={"trainee_id": w.ala, "title": "Plan"}))["id"]
    w.item = ok(logged.post(f"/api/plans/{w.plan}/items", json={"exercise_id": w.exercise, "title": "Start", "goal": "Tempo"}))["id"]
    w.login = lambda email, password=PASSWORD: login(app, email, password)
    w.run = lambda **extra: logged.post("/api/runs", json={"exercise_id": w.exercise, "mode": "individual", "participants": [
        {"trainee_id": w.ala, "station_id": w.station, **extra}]})
    return w


def beat(db, station_id, game="idle"):
    state = {"game": game, "capabilities": ["hardware.profile"], "catalog": ["track:monza:", "car:abarth500"]}
    with db.transaction() as c:
        c.execute("UPDATE stations SET last_seen=?,state=? WHERE id=?", (time.time(), json.dumps(state), station_id))


def login(app, email, password=PASSWORD):
    client = TestClient(app)
    client.status = client.post("/api/auth/login", json={"email": email, "password": password}).status_code
    return client


def finish(w, run):
    w.ok(w.api.post(f"/api/runs/{run['id']}/stop", json={}), 200)
    from racecoach.training import finish_attempt
    for attempt in run["attempts"]:
        finish_attempt(w.db, attempt, "completed", {}, "")


# ---------------------------------------------------------------- błędy z testu użytkowego
def test_deleted_station_does_not_block_the_trainee(world):
    w = world
    run = w.ok(w.run())
    with w.db.transaction() as c:   # nieudane uruchomienie gry: próba „failed”, sesja „attention”
        c.execute("UPDATE attempts SET status='failed'")
        c.execute("UPDATE runs SET status='attention'")
    assert w.ok(w.api.delete(f"/api/stations/{w.station}"), 200)["archived"]
    assert w.db.one("SELECT status FROM runs WHERE id=?", (run["id"],))["status"] == "interrupted"
    w.station = w.ok(w.api.post("/api/stations", json={"name": "Stanowisko B"}))["id"]
    w.online()
    w.ok(w.run())


def test_second_stop_closes_a_session_of_an_unresponsive_station(world):
    w = world
    run = w.ok(w.run())
    stop = lambda: w.ok(w.api.post(f"/api/runs/{run['id']}/stop", json={}), 200)
    status = lambda: w.db.one("SELECT status FROM runs WHERE id=?", (run["id"],))["status"]
    stop()
    assert status() == "stopping"
    with w.db.transaction() as c:
        c.execute("UPDATE commands SET expires=0")
        c.execute("UPDATE stations SET last_seen=0")
    from racecoach.routes import expire_commands
    expire_commands(w.db)
    assert status() == "attention"
    stop()
    assert status() == "interrupted"


def test_game_identifiers_longer_than_the_old_field():
    static = Static()
    for i, char in enumerate("touristenfahrten"):
        static.layout[i] = ord(char)
    from racecoach_agent.shared_memory import text
    assert text(static.layout) == "touristenfahrten" and Static.layout.offset == 524
    assert same_id("ks_lamborghini_huracan_performan", "ks_lamborghini_huracan_performante")
    assert not same_id("ks_mazda", "ks_mazda_mx5_cup")


def test_quarter_turn_of_the_wheel_is_captured():
    class Source:
        calls = 0

        def snapshot(self):
            self.calls += 1
            axes = [.51, .5] if self.calls < 3 else [.7, .53]
            return [{"name": "Baza", "product_guid": "{A}", "instance_guid": "{A}", "state": {"axes": axes, "buttons": []}}]

    result = dinput.capture("axis", source=Source(), sleep=lambda s: None)
    assert (result["axis"], result["to"]) == (0, .7)


# ---------------------------------------------------------------- konta
def test_trainee_edits_only_nickname_and_password(world):
    w = world
    ala = w.login("ala@local")
    assert ala.patch("/api/auth/me", json={"nickname": "Błyskawica", "name": "Inna Osoba"}).json()["name"] == "Ala Testowa"
    assert ala.patch("/api/auth/me", json={"nickname": "a\nb=1"}).status_code == 422
    assert ala.patch(f"/api/trainees/{w.ala}", json={"name": "X Y", "email": "x@local"}).status_code == 403
    assert ala.get("/api/trainees").json()[0]["notes"] == ""
    other = w.login("ala@local")
    assert ala.post("/api/auth/password", json={"current": "zle-haslo-123", "password": "nowe-haslo-123"}).status_code == 403
    w.ok(ala.post("/api/auth/password", json={"current": PASSWORD, "password": "nowe-haslo-123"}), 200)
    assert ala.get("/api/auth/me").status_code == 200 and other.get("/api/auth/me").status_code == 401
    assert w.login("ala@local").status == 401 and w.login("ala@local", "nowe-haslo-123").status == 200
    # Nick widzą rankingi i gra; w liście kursantów instruktor nadal widzi imię i nazwisko.
    from racecoach.coaching import coach_payload
    run = w.ok(w.run())
    attempt = w.db.one("SELECT * FROM attempts WHERE id=?", (run["attempts"][0],))
    payload = coach_payload(w.db, attempt, w.db.one("SELECT * FROM runs"), w.db.one("SELECT * FROM exercises"))
    assert payload["info"]["trainee"] == "Błyskawica"
    assert w.api.get("/api/trainees").json()[0]["name"] == "Ala Testowa"


def test_instructor_edits_resets_archives_and_restores_a_trainee(world):
    w = world
    ala = w.login("ala@local")
    body = {"name": "Alicja Testowa", "email": "alicja@local", "nickname": "Ala", "notes": "nowe"}
    w.ok(w.api.patch(f"/api/trainees/{w.ala}", json=body), 200)
    w.ok(w.api.post(f"/api/trainees/{w.ala}/password", json={"password": "nowe-haslo-123"}), 200)
    assert ala.get("/api/auth/me").status_code == 401 and w.login("alicja@local", "nowe-haslo-123").status == 200
    run = w.ok(w.run())
    assert w.api.delete(f"/api/trainees/{w.ala}").status_code == 409   # trwa sesja
    finish(w, run)
    assert w.ok(w.api.delete(f"/api/trainees/{w.ala}"), 200)["archived"]
    assert w.api.get("/api/trainees").json() == [] and w.api.get("/api/plans").json() == []
    assert len(w.api.get("/api/attempts").json()) == 1                 # historia zostaje
    assert w.login("alicja@local", "nowe-haslo-123").status == 403 and w.run().status_code == 409
    again = w.api.post("/api/trainees", json={"name": "Nowa Ala", "email": "alicja@local", "password": PASSWORD})
    assert again.status_code == 409 and "archiwum" in again.json()["detail"]
    w.ok(w.api.post(f"/api/trainees/{w.ala}/restore", json={}), 200)
    assert w.login("alicja@local", "nowe-haslo-123").status == 200 and len(w.api.get("/api/plans").json()) == 1


def test_trainee_without_rides_is_removed_completely(world):
    w = world
    w.login("ala@local").put(f"/api/trainees/{w.ala}/controls", json={"sections": {}})
    assert not w.ok(w.api.delete(f"/api/trainees/{w.ala}"), 200)["archived"]
    assert w.db.one("SELECT id FROM users WHERE id=?", (w.ala,)) is None and w.db.all("SELECT * FROM plan_items") == []


def test_instructor_accounts(world):
    w = world
    second = {"name": "Drugi Instruktor", "email": "drugi@local", "password": PASSWORD}
    row = w.ok(w.api.post("/api/instructors", json=second))["id"]
    other = w.login("drugi@local")
    assert other.get("/api/stations").status_code == 200
    assert w.api.delete("/api/instructors/teacher").status_code == 409
    w.ok(w.api.delete(f"/api/instructors/{row}"), 200)
    assert other.get("/api/stations").status_code == 401 and w.login("drugi@local").status == 403
    assert w.ok(w.api.post("/api/instructors", json=second))["id"] == row and w.login("drugi@local").status == 200
    assert w.login("ala@local").get("/api/instructors").status_code == 403


# ---------------------------------------------------------------- plany, przejazdy, tory
def test_plans_items_attempts_and_tracks_can_be_edited_and_deleted(world):
    w = world
    run = w.ok(w.run(plan_item_id=w.item))
    edited = {"exercise_id": w.exercise, "title": "Start 2", "goal": "Nowy cel", "criteria": "", "mode": "individual", "scheduled": "2026-12-24"}
    assert w.api.put(f"/api/plan-items/{w.item}", json=edited).status_code == 409
    assert w.api.delete(f"/api/plans/{w.plan}").status_code == 409
    assert w.api.delete(f"/api/attempts/{run['attempts'][0]}").status_code == 409
    finish(w, run)
    w.ok(w.api.put(f"/api/plan-items/{w.item}", json=edited), 200)
    w.ok(w.api.patch(f"/api/plans/{w.plan}", json={"title": "Plan B"}), 200)
    plan = w.api.get("/api/plans").json()[0]
    assert (plan["title"], plan["items"][0]["title"], plan["items"][0]["scheduled"]) == ("Plan B", "Start 2", "2026-12-24")
    w.ok(w.api.delete(f"/api/plans/{w.plan}"), 200)
    assert w.api.get("/api/attempts").json()[0]["plan_item_id"] is None
    assert w.api.delete("/api/tracks/monza").status_code == 409
    w.ok(w.api.delete(f"/api/attempts/{run['attempts'][0]}"), 200)
    assert w.db.all("SELECT * FROM runs") == []
    assert not w.ok(w.api.delete(f"/api/exercises/{w.exercise}"), 200)["archived"]
    w.ok(w.api.delete("/api/tracks/monza"), 200)


def test_deleting_an_item_renumbers_the_plan(world):
    w = world
    w.ok(w.api.post(f"/api/plans/{w.plan}/items", json={"exercise_id": w.exercise, "title": "Drugi", "goal": "Cel"}))
    w.ok(w.api.delete(f"/api/plan-items/{w.item}"), 200)
    w.ok(w.api.post(f"/api/plans/{w.plan}/items", json={"exercise_id": w.exercise, "title": "Trzeci", "goal": "Cel"}))
    assert [(i["sequence"], i["title"]) for i in w.api.get("/api/plans").json()[0]["items"]] == [(1, "Drugi"), (2, "Trzeci")]


# ---------------------------------------------------------------- jazda uruchamiana przez kursanta
def test_trainee_starts_and_stops_only_own_plan(world):
    w = world
    ala = w.login("ala@local")
    start = {"plan_item_id": w.item, "station_id": w.station}
    w.ok(w.api.post("/api/trainees", json={"name": "Bartek Testowy", "email": "bartek@local", "password": PASSWORD}))
    assert w.login("bartek@local").post("/api/ride/plan", json=start).status_code == 404
    w.online(game="live")
    assert ala.get("/api/ride").json()["stations"][0]["blocked"] == "zajęte"
    assert ala.post("/api/ride/plan", json=start).status_code == 409
    w.online()
    run = w.ok(ala.post("/api/ride/plan", json=start))
    assert json.loads(w.db.one("SELECT scenario FROM runs")["scenario"])["auto_start"] is True
    assert ala.get("/api/ride").json()["active"]["run_id"] == run["id"]
    w.ok(ala.post("/api/ride/stop", json={}), 200)
    assert w.db.one("SELECT status FROM runs")["status"] == "stopping"
    assert w.api.post("/api/ride/plan", json=start).status_code == 403   # instruktor ma własny formularz


def test_quick_ride_needs_the_instructors_decision(world):
    w = world
    ala = w.login("ala@local")
    wish = {"station_id": w.station, "track_id": "monza", "car": "abarth500", "duration": 10}
    first = w.ok(ala.post("/api/ride/requests", json=wish))["id"]
    assert w.db.all("SELECT * FROM runs") == []                          # bez zgody nic nie rusza
    assert ala.post("/api/ride/requests", json=wish).status_code == 409   # jedno zgłoszenie naraz
    assert ala.post(f"/api/ride/requests/{first}/approve", json={}).status_code == 403
    seen = w.api.get("/api/ride/requests").json()[0]
    assert (seen["trainee_name"], seen["station_name"], seen["track_name"], seen["car"]) == ("Ala Testowa", "Stanowisko A", "Monza", "abarth500")
    w.ok(w.api.post(f"/api/ride/requests/{first}/reject", json={"reason": "Najpierw plan"}), 200)
    assert ala.get("/api/ride").json()["requests"][0]["reason"] == "Najpierw plan"

    second = w.ok(ala.post("/api/ride/requests", json=wish))["id"]
    w.online(game="live")                                                # stanowisko zajęte: zgłoszenie wraca na listę
    assert w.api.post(f"/api/ride/requests/{second}/approve", json={}).status_code == 409
    assert len(w.api.get("/api/ride/requests").json()) == 1
    w.online()
    run = w.ok(w.api.post(f"/api/ride/requests/{second}/approve", json={}), 200)
    assert w.db.one("SELECT trainee_id FROM attempts WHERE run_id=?", (run["id"],))["trainee_id"] == w.ala
    assert w.api.post(f"/api/ride/requests/{second}/approve", json={}).status_code == 409
    assert ala.delete(f"/api/ride/requests/{second}").status_code == 409


def test_old_requests_expire_and_trainee_can_cancel(world):
    w = world
    ala = w.login("ala@local")
    wish = {"station_id": w.station, "track_id": "monza", "car": "abarth500"}
    w.ok(ala.post("/api/ride/requests", json=wish))
    with w.db.transaction() as c:
        c.execute("UPDATE ride_requests SET created=created-3600")
    assert w.api.get("/api/ride/requests").json() == []
    row = w.ok(ala.post("/api/ride/requests", json=wish))["id"]
    w.ok(ala.delete(f"/api/ride/requests/{row}"), 200)
    assert [r["status"] for r in ala.get("/api/ride").json()["requests"]] == ["cancelled", "expired"]


# ---------------------------------------------------------------- limit mocy z panelu
def test_power_limit_from_the_panel_reaches_the_agent(world):
    w = world
    token = w.api.get(f"/api/stations/{w.station}/token").json()["token"]
    send = lambda: w.api.post("/api/agent/heartbeat", headers={"Authorization": "Bearer " + token}, json={"version": "t", "game": "idle", "hardware": {}}).json()
    assert send()["max_strength"] is None
    w.ok(w.api.patch(f"/api/stations/{w.station}", json={"name": "A1", "max_strength": 40}), 200)
    w.ok(w.api.patch(f"/api/stations/{w.station}", json={"name": "A2"}), 200)   # bez pola limit zostaje
    assert send()["max_strength"] == 40
    assert w.api.patch(f"/api/stations/{w.station}", json={"name": "A2", "max_strength": 101}).status_code == 422


def test_panel_limit_lowers_power_already_set_in_the_base():
    h = Hardware(max_strength=25)
    h.link = FakeLink()
    h.links = [h.link]
    h.link.state["power"] = 90
    h.link.set_setting("range", 900)
    h.set_panel_limit(None)
    assert h.link.state["power"] == 90            # bez limitu z panelu nic się nie zmienia
    h.set_panel_limit(40, idle=False)
    assert h.link.state["power"] == 90            # nie w trakcie jazdy
    h.set_panel_limit(40)
    assert h.link.state["power"] == 40 and h.apply_wheel({"power": 100})["values"]["power"] == 40
    h.link.set_setting("power", 70)
    h.set_panel_limit(40)
    assert h.link.state["power"] == 70            # ten sam limit z kolejnego sygnału nie cofa zmian z DD Control
    h.set_panel_limit(None)
    assert h.max_strength == 25


def test_emergency_stop_is_reported_and_blocks_the_start():
    h = Hardware()
    h.link = FakeLink()
    h.links = [h.link]
    h.link.set_setting("main.0.estop", 1)
    with pytest.raises(RuntimeError, match="zatrzymanie awaryjne"):
        h.check_estop()
    assert h.snapshot()["estop"] is True
    h.link.set_setting("main.0.estop", 0)
    h.check_estop()
    assert h.snapshot()["estop"] is False
