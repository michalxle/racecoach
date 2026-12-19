"""Poprawki z analizy 18.12: B4 (bariera auto-startu), B5 (notatka planu), B6 (pora dnia), B10 (podwójny stop)."""
import json

import pytest

from racecoach.demo import seed


def auth(number):
    return {"Authorization": "Bearer internal-demo-demo-0" + str(number)}


def setup(logged):
    seed(logged.app.state.db)
    return logged


def new_run(c, **extra):
    return c.post("/api/runs", json={"exercise_id": "braking", "mode": "individual",
                                     "participants": [{"trainee_id": "anna", "station_id": "demo-01"}], **extra})


def ack_prepare(c):
    command = next(x for x in c.get("/api/agent/commands", headers=auth(1)).json() if x["kind"] == "prepare_session")
    return c.post(f"/api/agent/commands/{command['id']}/result", headers=auth(1),
                  json={"status": "succeeded", "result": {"verified": True}})


class DeadServer:
    configured = True
    def status(self, run_id): return {"alive": False}
    def stop(self, run_id=None): pass


def test_queue_auto_start_respects_the_game_server_barrier(logged):
    c = setup(logged)
    run = new_run(c, auto_start=True).json()
    db = c.app.state.db
    scenario = json.loads(db.one("SELECT scenario FROM runs WHERE id=?", (run["id"],))["scenario"])
    scenario["connection"] = {"host": "127.0.0.1", "port": 9600}
    with db.transaction() as conn:
        conn.execute("UPDATE runs SET scenario=? WHERE id=?", (json.dumps(scenario), run["id"]))
    c.app.state.server_manager = DeadServer()
    assert ack_prepare(c).status_code == 200
    assert db.one("SELECT status FROM runs WHERE id=?", (run["id"],))["status"] == "ready"
    assert not db.all("SELECT id FROM commands WHERE kind='start_session'")
    assert db.one("SELECT id FROM audit WHERE action='run.autostart_failed' AND target=?", (run["id"],))


def test_auto_start_waits_for_the_server_weather_instead_of_giving_up(logged):
    """Stanowisko gotowe szybciej niż serwer: sesja nie może zawisnąć w stanie „gotowe”."""
    from racecoach.training import retry_autostarts
    c = setup(logged)
    run = new_run(c, auto_start=True).json()
    db = c.app.state.db
    scenario = json.loads(db.one("SELECT scenario FROM runs WHERE id=?", (run["id"],))["scenario"])
    with db.transaction() as conn:
        conn.execute("UPDATE runs SET scenario=? WHERE id=?",
                     (json.dumps({**scenario, "connection": {"host": "127.0.0.1", "port": 9600}}), run["id"]))

    class Warming(DeadServer):
        state = "pending"
        def status(self, run_id): return {"alive": True, "rain": {"state": self.state}}

    server = c.app.state.server_manager = Warming()
    status = lambda: db.one("SELECT status FROM runs WHERE id=?", (run["id"],))["status"]
    assert ack_prepare(c).status_code == 200
    retry_autostarts(db, server)
    assert status() == "ready" and not db.one("SELECT id FROM audit WHERE action='run.autostart_failed'")
    Warming.state = "applied"
    retry_autostarts(db, server)
    assert status() == "starting" and len(db.all("SELECT id FROM commands WHERE kind='start_session'")) == 1
    retry_autostarts(db, server)
    assert len(db.all("SELECT id FROM commands WHERE kind='start_session'")) == 1


def test_queue_auto_start_without_game_server_still_starts(logged):
    c = setup(logged)
    run = new_run(c, auto_start=True).json()
    assert ack_prepare(c).status_code == 200
    assert c.app.state.db.one("SELECT status FROM runs WHERE id=?", (run["id"],))["status"] == "starting"


def test_plan_item_note_is_saved_and_visible_to_the_trainee(logged):
    c = setup(logged)
    assert c.patch("/api/plan-items/anna-1", json={"status": "repeat", "note": "Hamuj 10 m później w T1"}).status_code == 200
    item = next(i for p in c.get("/api/plans").json() for i in p["items"] if i["id"] == "anna-1")
    assert item["status"] == "repeat" and item["note"] == "Hamuj 10 m później w T1"
    c.post("/api/auth/logout")
    assert c.post("/api/auth/login", json={"email": "anna@demo.local", "password": "Trening2026!"}).status_code == 200
    item = next(i for p in c.get("/api/plans").json() for i in p["items"] if i["id"] == "anna-1")
    assert item["note"] == "Hamuj 10 m później w T1"


def scenario(time_of_day):
    return {"title": "Pora dnia", "track_id": "demo-loop", "car": "training_gt",
            "conditions": {"time": time_of_day}, "duration": 10, "mode": "individual"}


@pytest.mark.parametrize("time_of_day,status", [("07:59", 422), ("08:00", 201), ("18:00", 201), ("18:01", 422), ("23:00", 422)])
def test_time_of_day_outside_daylight_is_rejected_in_the_panel(logged, time_of_day, status):
    c = setup(logged)
    response = c.post("/api/exercises", json=scenario(time_of_day))
    assert response.status_code == status, response.text
    if status == 422:
        assert "08:00–18:00" in response.text


def test_second_stop_click_does_not_queue_another_command(logged):
    c = setup(logged)
    run = new_run(c).json()
    assert c.post(f"/api/runs/{run['id']}/stop").status_code == 200
    assert c.post(f"/api/runs/{run['id']}/stop").status_code == 200
    stops = c.app.state.db.all("SELECT id FROM commands WHERE kind='stop_session'")
    assert len(stops) == 1
