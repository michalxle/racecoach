"""Treningi osób na zajęciach indywidualnych: plan na dzień, kolejka z przerwą, statusy pozycji planu i koniec ćwiczenia odcinka."""
import json
import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from test_extras import ACTUAL, answer
from tests.test_classes import school  # noqa: F401
from tests.test_station_controls import place  # noqa: F401

from racecoach import trainings

TODAY = date.today().isoformat()
TIME_UP = "Czas sesji minął"


@pytest.fixture
def day(school):  # noqa: F811
    """Zajęcia dzisiaj: Anna na pierwszym stanowisku, Piotr na drugim; bez treningów z danych demonstracyjnych na dziś."""
    s = school
    s.db.connection.execute("UPDATE plan_items SET scheduled=NULL")
    s.db.connection.commit()
    s.plan = {p["trainee_id"]: p["id"] for p in s.c.get("/api/plans").json()}
    s.auth = {s.id: s.screen.headers, s.other: s.second.headers}

    def item(who, title, when=TODAY, **more):
        made = s.c.post(f"/api/plans/{s.plan[who]}/items", json={"exercise_id": s.exercise, "title": title, "goal": "Cel jazdy", "scheduled": when, **more})
        assert made.status_code == 201, made.text
        return made.json()["id"]
    s.item = item
    s.status = lambda i: s.db.one("SELECT status FROM plan_items WHERE id=?", (i,))["status"]

    def group(**trainings_of):
        # Godzina w środku dnia: zajęcia mają datę dzisiejszą także przy testach koło północy.
        noon = time.mktime(date.today().timetuple()) + 12 * 3600
        s.row = s.create(trainee_ids=["anna", "piotr"], starts=noon, duration=720, exercise_ids=[], trainings=trainings_of)
        for who, station in (("anna", s.id), ("piotr", s.other)):
            assert s.c.put(f"/api/classes/{s.row}/seats", json={"trainee_id": who, "station_id": station}).status_code == 200
        s.db.connection.execute("UPDATE classes SET room=1 WHERE id=?", (s.row,))
        s.db.connection.commit()
        return s.row
    s.group = group
    s.of = lambda who: next(m for m in s.one(s.row)["members"] if m["trainee_id"] == who)["training"]
    s.titles = lambda who: [(t["title"], t["status"]) for t in s.of(who)["items"]]
    s.queue = lambda who, action: s.c.post(f"/api/classes/{s.row}/members/{who}/queue", json={"action": action})

    def online():
        for station in (s.id, s.other):
            s.db.connection.execute("UPDATE stations SET state=?,last_seen=? WHERE id=?", (json.dumps(
                {"version": "1", "game": "idle", "catalog": ["track:monza:", "car:ks_mazda_mx5_cup"], "capabilities": ["ac.launch"]}), time.time(), station))
        s.db.connection.commit()
    s.online = online
    online()

    def drive(who, station=None, note=TIME_UP, status="completed"):
        """Przejeżdża rozpoczętą jazdę do końca."""
        auth = s.auth[station or s.id]
        answer(s.c, auth, "prepare_session", {"verified": True})
        answer(s.c, auth, "start_session", ACTUAL)
        attempt = s.db.one("SELECT id FROM attempts WHERE trainee_id=? ORDER BY created DESC,rowid DESC LIMIT 1", (who,))["id"]
        assert s.c.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": status, "note": note}).status_code == 200
        online()
        return attempt
    s.drive = drive

    def skip_break(who="anna"):
        s.db.connection.execute("UPDATE class_members SET next_at=? WHERE class_id=? AND trainee_id=?", (time.time() - 1, s.row, who))
        s.db.connection.commit()
        trainings.tick(s.c.app, s.db)
    s.skip_break = skip_break
    return s


# ---------------------------------------------------------------- lista z planu

def test_list_follows_the_plan_for_the_day_of_the_class(day):
    first, second = day.item("anna", "Hamowanie"), day.item("anna", "Szykana")
    day.item("anna", "Jutrzejszy", (date.today() + timedelta(days=1)).isoformat())
    day.item("anna", "Grupowy", mode="multiplayer")
    day.item("anna", "Bez terminu", None)
    day.group()
    assert day.of("anna")["auto"] and day.titles("anna") == [("Hamowanie", "waiting"), ("Szykana", "waiting")]
    assert day.titles("piotr") == []
    # Zmiana planu przed startem od razu zmienia listę.
    day.c.patch(f"/api/plan-items/{first}", json={"status": "passed"})
    assert day.titles("anna") == [("Szykana", "waiting")]
    day.c.patch(f"/api/plan-items/{second}", json={"status": "done"})
    assert day.titles("anna") == []


def test_own_list_mixes_plan_scenario_and_quick_ride(day):
    later = day.item("anna", "Z przyszłości", (date.today() + timedelta(days=9)).isoformat())
    quick = {"track_id": "monza", "car": "ks_mazda_mx5_cup", "duration": 5, "title": "Rozgrzewka"}
    day.group(anna=[{"quick": quick}, {"plan_item_id": later}, {"exercise_id": day.exercise}])
    view = day.of("anna")
    assert not view["auto"] and [t["source"] for t in view["items"]] == ["quick", "plan", "scenario"]
    assert view["items"][0]["title"] == "Rozgrzewka" and view["items"][0]["duration"] == 5
    url = f"/api/classes/{day.row}/members/anna/trainings"
    foreign, group = day.item("piotr", "Cudzy"), day.item("anna", "Wspólny", mode="multiplayer")
    for wrong in ([{}], [{"plan_item_id": later, "exercise_id": day.exercise}], [{"plan_item_id": foreign}], [{"plan_item_id": group}], [{"quick": {"track_id": "monza"}}]):
        assert day.c.put(url, json={"trainings": wrong}).status_code == 422, wrong
    assert len(day.of("anna")["items"]) == 3
    day.c.put(url, json={"auto": True})
    assert day.of("anna")["auto"]
    assert day.person["anna"].put(url, json={"trainings": []}).status_code == 403


def test_trainings_need_a_person_on_the_list_and_an_individual_class(day):
    item = day.item("ola", "Obcy") if "ola" in day.plan else None
    assert day.c.post("/api/classes", json=day.body(trainee_ids=["anna"], trainings={"piotr": [{"exercise_id": day.exercise}]})).status_code == 422
    assert day.c.post("/api/classes", json=day.body(mode="multiplayer", exercise_ids=[])).status_code == 422
    assert day.c.post("/api/classes", json=day.body(mode="multiplayer", trainee_ids=["anna"], trainings={"anna": [{"exercise_id": day.exercise}]})).status_code == 422
    assert item is None or item


# ---------------------------------------------------------------- statusy planu

@pytest.mark.parametrize("before,note,status,after", [
    ("ready", TIME_UP, "completed", "done"), ("ready", "Zakończone przez kursanta", "completed", "cut"), ("repeat", "Awaria", "interrupted", "repeat"),
    ("planned", "Zakończono przed wyjazdem na tor", "interrupted", "planned"), ("passed", TIME_UP, "completed", "passed"),
    ("done", "Zakończone przez kursanta", "completed", "done"), ("cut", TIME_UP, "completed", "done")])
def test_plan_item_status_after_a_ride(day, before, note, status, after):
    item = day.item("anna", "Trening")
    day.db.connection.execute("UPDATE plan_items SET status=? WHERE id=?", (before, item))
    day.db.connection.commit()
    day.login("anna")
    assert day.screen.post("/api/ride/plan", json={"plan_item_id": item, "station_id": day.id}).status_code == 201
    day.drive("anna", note=note, status=status)
    assert day.status(item) == after
    row = next(i for p in day.c.get("/api/plans").json() for i in p["items"] if i["id"] == item)
    assert row["scheduled"] == TODAY and row["rides"] == (status == "completed") and "before" not in row


def test_group_ride_ended_by_the_instructor_counts_as_full():
    assert trainings.ended_early("completed", "", "individual") and not trainings.ended_early("completed", "", "multiplayer")
    assert not trainings.ended_early("completed", TIME_UP, "individual") and not trainings.ended_early("completed", "Wyścig ukończony", "individual")


# ---------------------------------------------------------------- kolejka

def test_queue_runs_one_training_after_another(day):
    items = [day.item("anna", t) for t in ("Pierwszy", "Drugi")]
    day.group()
    started = day.c.post(f"/api/classes/{day.row}/start", json={})
    assert started.status_code == 201 and started.json()["started"] == 1 and "Piotr" in started.json()["problems"][0]
    assert day.of("anna")["state"] == "running" and not day.of("anna")["auto"]
    assert day.queue("anna", "start").status_code == 409
    day.drive("anna")
    view = day.of("anna")
    assert (view["state"], day.titles("anna")) == ("break", [("Pierwszy", "done"), ("Drugi", "waiting")]) and 50 <= view["left_s"] <= 60
    trainings.tick(day.c.app, day.db)
    assert day.of("anna")["state"] == "break"                       # przerwa jeszcze trwa
    day.skip_break()
    assert day.of("anna")["state"] == "running"
    day.drive("anna")
    assert day.of("anna")["state"] == "idle" and [day.status(i) for i in items] == ["done", "done"]
    assert day.queue("anna", "start").status_code == 409             # nic już nie czeka


def test_break_can_be_paused_for_as_long_as_needed(day):
    for title in ("Pierwszy", "Drugi"):
        day.item("anna", title)
    day.group()
    day.queue("anna", "start")
    day.drive("anna")
    day.login("anna")
    own = lambda action: day.screen.post("/api/ride/queue", json={"action": action})
    assert day.screen.get("/api/ride").json()["queue"]["state"] == "break"
    assert own("pause").status_code == 200 and own("pause").status_code == 409
    left = day.of("anna")["left_s"]
    day.skip_break()                                                  # minął dowolny czas, a kolejka czeka
    assert day.of("anna")["state"] == "paused" and day.of("anna")["left_s"] == left
    assert own("resume").status_code == 200 and day.of("anna")["state"] == "break"
    own("pause")
    assert own("start").status_code == 200 and day.of("anna")["state"] == "running"      # „Zacznij teraz” działa też w czasie pauzy
    assert own("stop").status_code == 403 and own("skip").status_code == 403


def test_early_end_by_the_trainee_keeps_the_queue_going(day):
    first = day.item("anna", "Pierwszy")
    day.item("anna", "Drugi")
    day.group()
    day.queue("anna", "start")
    day.drive("anna", note="Zakończone przez kursanta")
    assert day.titles("anna")[0] == ("Pierwszy", "cut") and day.of("anna")["state"] == "break" and day.status(first) == "cut"


def test_trainee_stop_before_driving_out_keeps_the_queue_going(day):
    first = day.item("anna", "Pierwszy")
    day.item("anna", "Drugi")
    day.group()
    day.queue("anna", "start")
    day.drive("anna", status="interrupted", note="Zakończono przed wyjazdem na tor")
    # Plan bez śladu jazdy (nie wyjechał), ale kolejka idzie dalej jak po wcześniejszym końcu.
    assert day.titles("anna")[0] == ("Pierwszy", "cut") and day.of("anna")["state"] == "break" and day.status(first) == "planned"


@pytest.mark.parametrize("how", ["instructor", "crash"])
def test_instructor_or_failure_stops_the_queue(day, how):
    for title in ("Pierwszy", "Drugi"):
        day.item("anna", title)
    day.group()
    day.queue("anna", "start")
    if how == "instructor":
        run = day.db.one("SELECT run_id FROM attempts ORDER BY created DESC,rowid DESC LIMIT 1")["run_id"]
        answer(day.c, day.auth[day.id], "prepare_session", {"verified": True})
        answer(day.c, day.auth[day.id], "start_session", ACTUAL)
        assert day.c.post(f"/api/runs/{run}/stop", json={}).status_code == 200
        attempt = day.db.one("SELECT id FROM attempts WHERE run_id=?", (run,))["id"]
        day.c.post(f"/api/agent/attempts/{attempt}/finish", headers=day.auth[day.id], json={"status": "completed", "note": ""})
        day.online()
    else:
        day.drive("anna", status="interrupted", note="Awaria")
    view = day.of("anna")
    assert view["state"] == "stopped" and view["note"]
    day.skip_break()
    assert day.of("anna")["state"] == "stopped"
    assert day.queue("anna", "start").status_code == 200 and day.of("anna")["state"] == "running"


def test_trainee_picks_another_training_from_the_queue(day):
    first, second = day.item("anna", "Pierwszy"), day.item("anna", "Drugi")
    day.group()
    day.c.put(f"/api/classes/{day.row}/members/anna/trainings", json={"trainings": [{"plan_item_id": first}, {"plan_item_id": second}]})
    day.login("anna")
    assert day.screen.post("/api/ride/plan", json={"plan_item_id": second, "station_id": day.id}).status_code == 201
    assert day.titles("anna") == [("Pierwszy", "waiting"), ("Drugi", "running")]
    day.drive("anna")
    assert day.of("anna")["state"] == "break"
    # Jazda spoza listy w czasie przerwy nie może wejść w drogę odliczaniu.
    other = day.item("anna", "Inny", None)
    assert day.screen.post("/api/ride/plan", json={"plan_item_id": other, "station_id": day.id}).status_code == 201
    assert day.of("anna")["state"] == "paused"


def test_busy_station_delays_and_then_stops_the_queue(day):
    for title in ("Pierwszy", "Drugi"):
        day.item("anna", title)
    day.group()
    day.queue("anna", "start")
    day.drive("anna")
    day.db.connection.execute("UPDATE stations SET last_seen=0 WHERE id=?", (day.id,))
    day.skip_break()
    assert day.of("anna")["state"] == "break"
    day.db.connection.execute("UPDATE class_members SET next_at=? WHERE trainee_id='anna'", (time.time() - trainings.START_WAIT_S - 5,))
    trainings.tick(day.c.app, day.db)
    assert day.of("anna")["state"] == "stopped" and day.of("anna")["note"]


def test_quick_training_and_skip(day):
    quick = {"track_id": "monza", "car": "ks_mazda_mx5_cup", "duration": 5, "title": "Rozgrzewka"}
    day.group(anna=[{"exercise_id": day.exercise}, {"quick": quick}])
    assert day.queue("anna", "skip").status_code == 200
    assert day.queue("anna", "start").status_code == 200
    run = day.db.one("SELECT scenario FROM runs ORDER BY created DESC,rowid DESC LIMIT 1")
    assert json.loads(run["scenario"])["duration"] == 5 and [t["status"] for t in day.of("anna")["items"]] == ["skipped", "running"]
    # Zmiana listy w trakcie jazdy zostawia trwający trening i wymienia resztę.
    day.c.put(f"/api/classes/{day.row}/members/anna/trainings", json={"trainings": [{"exercise_id": day.exercise}]})
    assert [t["status"] for t in day.of("anna")["items"]] == ["skipped", "running", "waiting"]
    assert day.c.put(f"/api/classes/{day.row}/members/anna/trainings", json={"auto": True}).status_code == 409


def test_finished_class_starts_nothing_more(day):
    for title in ("Pierwszy", "Drugi"):
        day.item("anna", title)
    day.group()
    day.queue("anna", "start")
    day.drive("anna")
    assert day.c.post(f"/api/classes/{day.row}/finish").status_code == 200
    day.skip_break()
    assert day.db.one("SELECT COUNT(*) AS n FROM attempts WHERE status='preparing'")["n"] == 0
    assert day.screen.get("/api/ride").status_code == 401


def test_archived_scenario_is_shown_as_blocked(day):
    item = day.item("anna", "Stary")
    day.group(anna=[{"plan_item_id": item}])
    day.db.connection.execute("UPDATE exercises SET archived=1 WHERE id=?", (day.exercise,))
    day.db.connection.commit()
    assert "archiwum" in day.of("anna")["items"][0]["blocked"]
    assert "archiwum" in day.queue("anna", "start").json()["detail"]
    day.c.delete(f"/api/plan-items/{item}")
    assert "planie" in day.of("anna")["items"][0]["blocked"]


# ---------------------------------------------------------------- lista scenariuszy i migracja

def test_scenarios_have_dates_for_sorting(day):
    row = next(e for e in day.c.get("/api/exercises").json() if e["id"] == day.exercise)
    assert abs(row["created"] - time.time()) < 60 and row["last_used"] is None


def test_old_database_gets_queue_columns_and_creation_dates(tmp_path):
    from racecoach.db import Database
    db = Database(tmp_path / "old.sqlite3")
    with db.transaction() as c:
        c.execute("INSERT INTO tracks(id,name,layout,length,geometry,sections,version,source) VALUES ('t','T','',1,'[]','[]','1','ai')")
        c.execute("INSERT INTO exercises(id,title,track_id,car,conditions,duration,mode) VALUES ('e','E','t','a','{}',15,'either')")
        db.audit("x", "exercise.create", "e", conn=c)
    db.connection.executescript("DROP TABLE class_trainings; ALTER TABLE exercises DROP COLUMN created; ALTER TABLE plan_items DROP COLUMN before; "
                                "ALTER TABLE class_members DROP COLUMN queue; PRAGMA user_version=14;")
    db.close()
    db = Database(tmp_path / "old.sqlite3")
    assert abs(db.one("SELECT created FROM exercises")["created"] - time.time()) < 60
    assert db.all("SELECT queue,trainings_set FROM class_members") == [] and db.all("SELECT * FROM class_trainings") == []
    db.close()


# ---------------------------------------------------------------- stanowisko

def test_drill_ends_after_the_current_attempt():
    from racecoach_agent import voice
    from racecoach_agent.ride_clock import RideClock
    from racecoach_agent.runtime import Agent
    now = SimpleNamespace(t=0.0)
    clock = RideClock(1, clock=lambda: now.t)
    said, coach = [], SimpleNamespace(drill=SimpleNamespace(reps=[1, 2]), session_best=None, pb_ms=None, set_message=lambda text: said.append(text))
    agent = SimpleNamespace(game="live", speaker=SimpleNamespace(say=lambda text, **k: said.append(text)))
    reader = SimpleNamespace(physics=SimpleNamespace(speed=80), graphics=SimpleNamespace(laps=0, in_pits=0), lap_offset=0)

    def step(seconds):
        ended = False
        for _ in range(seconds):
            now.t += 1
            ended = ended or Agent.ride_time(agent, clock, reader, coach)
        return ended
    assert not step(100) and any("próbę" in t for t in said) and voice.DRILL_OVER_PHRASE in said
    coach.drill.reps.append(3)
    assert step(1)
