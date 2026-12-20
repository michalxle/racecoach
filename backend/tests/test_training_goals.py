"""Podsumowanie jazdy, cel na następną, kryteria z liczb, postęp i ćwiczenie zakrętu."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from racecoach import targets as central_targets
from racecoach.targets import check, describe
from tests.test_station_controls import place  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def lap(ms, valid=True, skip=False):
    return {"time_ms": ms, "valid": valid, "skip": skip}


def one(target, laps, **more):
    return check([target], laps, **more)[0]


def test_station_and_central_check_criteria_with_the_same_code():
    assert Path(central_targets.__file__).read_bytes() == (ROOT / "agent/racecoach_agent/coach/targets.py").read_bytes()


def test_each_criterion():
    laps = [lap(99000, skip=True), lap(91000), lap(90500), lap(89000, valid=False), lap(90900), lap(90000)]
    spread = {"kind": "consistent", "laps": 3, "ms": 500}
    assert one(spread, laps) == {"text": "3 okrążenia w granicach 0,5 s", "value": "3 z 3", "done": True}
    assert one({**spread, "ms": 400}, laps)["value"] == "2 z 3"
    assert one({"kind": "clean", "laps": 3}, laps) == {"text": "3 zaliczone okrążenia z rzędu", "value": "2 z 3", "done": False}
    assert one({"kind": "time", "ms": 90000}, laps) == {"text": "Okrążenie poniżej 1:30.000", "value": "1:30.000", "done": False}
    assert one({"kind": "time", "ms": 90001}, laps)["done"]
    assert one({"kind": "gap", "ms": 800}, laps, reference_ms=89300) == {"text": "Strata do wzorca najwyżej 0,8 s", "value": "+0,700 s", "done": True}
    assert one({"kind": "gap", "ms": 800}, laps) ["value"] == "brak wzorca"
    off = {"kind": "offtracks", "max": 1}
    assert one(off, laps, offtracks=1)["done"] and not one(off, laps, offtracks=2)["done"]
    assert not one({"kind": "contacts", "max": 0}, [], contacts=0)["done"]          # bez okrążenia nie ma czego zaliczać
    assert one({"kind": "contacts", "max": 0}, laps)["text"] == "Bez kontaktów"
    assert describe({"kind": "clean", "laps": 12}) == "12 zaliczonych okrążeń z rzędu"


# ------------------------------------------------------------------ stanowisko: podsumowanie i ćwiczenie zakrętu
def make_trace(slow_at=None, loss_ms=0, n=500, brake_shift=0):
    from racecoach_agent.coach.trace import Trace
    v, b, g = [], [], []
    for i in range(n):
        near = min(abs(i - c) for c in (125, 375))
        v.append(200 - max(0, 110 - near * 4))
        shift = brake_shift if slow_at and abs(i - slow_at) < 60 else 0
        before = min((c - i for c in (125, 375) if c - i >= 0), default=999)
        b.append(1.0 if 4 < before < 22 + shift else 0.0)
        g.append(0.0 if before < 22 + shift else 1.0)
    t, total = [], 0
    for i in range(n):
        t.append(total)
        total += 180 + (loss_ms / 40 if slow_at and abs(i - slow_at) < 20 else 0)
    angle = [2 * math.pi * i / n for i in range(n)]
    return Trace(time_ms=round(total), t=t, v=v, g=g, b=b, x=[477 * math.cos(a) for a in angle], z=[477 * math.sin(a) for a in angle], len_m=3000)


def test_summary_names_the_corner_with_the_largest_loss_and_sets_the_goal():
    from racecoach_agent.coach.session import LiveSession
    session = LiveSession("a", reference={"source": "shared", "trace": make_trace().to_dict()})
    assert session.ride_summary()["goal"] == "Przejedź trzy pełne okrążenia bez wyjazdu poza tor."
    session.traces = [(True, make_trace(375, 600, brake_shift=6)), (False, make_trace(375, 500, brake_shift=6)), (True, make_trace(125, 90))]
    result = session.ride_summary()
    assert result["vs"] == "okrążenie instruktora" and result["laps"] == 3
    assert [c["corner"] for c in result["corners"]] == [2] and 300 < result["corners"][0]["loss_ms"] < 400
    assert result["goal"].startswith("Zakręt 2: hamuj ok. 3") and result["goal"].endswith("m później.")
    # Bez wzorca punktem odniesienia jest najlepsze zaliczone okrążenie tej jazdy.
    session = LiveSession("b")
    session.traces = [(True, make_trace()), (True, make_trace(125, 800))]
    assert session.ride_summary()["corners"][0]["corner"] == 1
    session.traces = [(True, make_trace()), (True, make_trace())]
    assert session.ride_summary()["goal"].startswith("Powtórz to tempo")


def drive(tracker, start, stop, speed=lambda s: 150, t=0, brake=lambda s: 0, gas=lambda s: 1, out=lambda s: 0):
    """Przejazd od start do stop ze stałym krokiem pozycji; zwraca zakończone próby i czas."""
    reps, s = [], start
    while s < stop:
        rep = tracker.update(SimpleNamespace(spline=s, tyres_out=out(s), speed_kmh=speed(s), gas=gas(s), brake=brake(s)), t)
        if rep:
            reps.append(rep)
        s += .0005
        t += .0005 * 3000 / (speed(s) / 3.6) * 1000
    return reps, t


def test_corner_drill_scores_every_attempt():
    from racecoach_agent.coach.drill import DrillTracker, grade
    assert [grade("brake", m) for m in (3, 10, 20, 30, 60)] == [5, 4, 3, 2, 1]
    tracker = DrillTracker({"name": "Zakręt 2", "start": .3, "end": .4}, None, 3000)
    fast = lambda s: 200 - 100 * max(0, 1 - abs(s - .35) / .03)        # noqa: E731
    slow = lambda s: fast(s) * .93                                     # noqa: E731
    pedals = {"brake": lambda s: 1 if .325 < s < .345 else 0, "gas": lambda s: 1 if s > .355 or s < .325 else 0}
    first, t = drive(tracker, .22, .42, fast, **pedals)
    assert len(first) == 1 and first[0]["score"] is None and first[0]["text"].startswith("Pierwsza próba")
    second, t = drive(tracker, .22, .42, slow, t, **pedals)            # auto wróciło przed zakręt
    assert second[0]["score"] in (2, 3) and second[0]["delta_ms"] > 0 and "km/h szybciej" in second[0]["text"]
    early, t = drive(tracker, .22, .42, fast, t, brake=lambda s: 1 if .315 < s < .345 else 0, gas=pedals["gas"])
    assert early[0]["text"] == "Hamuj ok. 30 m później."
    out, t = drive(tracker, .22, .42, fast, t, out=lambda s: 4 if .36 < s < .37 else 0, **pedals)
    assert out[0]["score"] == 2 and out[0]["offtrack"]
    cut, t = drive(tracker, .22, .36, fast, t, **pedals)               # przerwana próba się nie liczy
    assert cut == [] and len(tracker.reps) == 4
    assert tracker.summary()["vs_reference"] is False


def test_drill_laps_never_count():
    from racecoach.lap_rules import verdict
    from racecoach.models import LapRules
    from racecoach_agent.coach.laps import lap_verdict
    facts = {"drill": 3}
    assert verdict(facts, LapRules().model_dump()) == lap_verdict(facts, {}) == (False, "ćwiczenie zakrętu")


# ------------------------------------------------------------------ centrala
@pytest.fixture
def ride(place):
    """Ostatnia próba Anny z sesji z planu, w której są kryteria."""
    attempt = place.db.one("SELECT * FROM attempts WHERE id='seed-attempt-1'")
    item = place.db.one("SELECT i.* FROM plan_items i JOIN plans p ON p.id=i.plan_id WHERE p.trainee_id='anna' ORDER BY i.sequence LIMIT 1")
    with place.db.transaction() as c:
        c.execute("UPDATE attempts SET plan_item_id=?,status='completed',result='{}' WHERE id='seed-attempt-1'", (item["id"],))
    place.item = item
    return place


def edit_item(place, targets):
    item = place.item
    return place.c.put(f"/api/plan-items/{item['id']}", json={"exercise_id": item["exercise_id"], "title": item["title"], "goal": item["goal"],
                                                             "criteria": "Ocena", "mode": item["mode"], "targets": targets})


def listed(place, attempt_id="seed-attempt-1"):
    return next(a for a in place.c.get("/api/attempts").json() if a["id"] == attempt_id)


def test_criteria_in_the_plan_hint_the_instructor(ride):
    assert listed(ride)["criteria_met"] is None
    assert edit_item(ride, [{"kind": "time", "ms": 3600000}, {"kind": "clean", "laps": 1}]).status_code == 200
    assert edit_item(ride, [{"kind": "time", "laps": 3}]).status_code == 422
    plan = next(i for p in ride.c.get("/api/plans").json() for i in p["items"] if i["id"] == ride.item["id"])
    assert plan["targets"][0] == {"kind": "time", "ms": 3600000, "text": "Okrążenie poniżej 60:00.000"}
    assert listed(ride)["criteria_met"] is True
    result = ride.c.get("/api/attempts/seed-attempt-1/summary").json()
    assert result["met"] and [t["done"] for t in result["targets"]] == [True, True]
    edit_item(ride, [{"kind": "time", "ms": 5000}])
    assert listed(ride)["criteria_met"] is False
    assert ride.c.post("/api/attempts/seed-attempt-1/review", json={"note": "", "decision": "passed"}).status_code == 200
    assert listed(ride)["criteria_met"] is None          # już ocenione


def test_goal_for_the_next_ride(ride):
    from racecoach.summary import next_goal
    c, db = ride.c, ride.db
    run = json.loads(db.one("SELECT r.scenario FROM runs r JOIN attempts a ON a.run_id=r.id WHERE a.id='seed-attempt-1'")["scenario"])
    assert next_goal(db, "anna", run) == ""
    summary = {"laps": 3, "vs": "rekord osobisty", "goal": "Zakręt 2: hamuj ok. 10 m później.",
               "corners": [{"corner": 2, "s": .4, "loss_ms": 320, "text": "Hamujesz za wcześnie.", "goal": "x"}]}
    latest = db.one("SELECT id FROM attempts WHERE trainee_id='anna' ORDER BY created DESC LIMIT 1")["id"]
    with db.transaction() as t:
        t.execute("UPDATE attempts SET summary=? WHERE id=?", (json.dumps(summary), latest))
    assert next_goal(db, "anna", run) == summary["goal"] == listed(ride, latest)["next_goal"]
    assert "summary" not in listed(ride, latest)
    body = {"note": "Dobra robota", "decision": "none", "goal": "Trzy równe okrążenia"}
    assert c.post(f"/api/attempts/{latest}/review", json=body).status_code == 200
    assert next_goal(db, "anna", run) == "Trzy równe okrążenia"
    result = c.get(f"/api/attempts/{latest}/summary").json()
    assert result["goal_edited"] and result["note"] == "Dobra robota" and result["corners"][0]["corner"] == 2
    assert c.post(f"/api/attempts/{latest}/review", json={**body, "goal": ""}).status_code == 200
    assert next_goal(db, "anna", run) == summary["goal"]
    ride.login()
    assert ride.screen.get(f"/api/agent/station/attempts/{latest}/summary").json()["goal"] == summary["goal"]
    ride.login("piotr")
    assert ride.screen.get(f"/api/agent/station/attempts/{latest}/summary").status_code == 403


def test_progress_has_one_point_per_ride(ride):
    run = json.loads(ride.db.one("SELECT r.scenario FROM runs r JOIN attempts a ON a.run_id=r.id WHERE a.id='seed-attempt-1'")["scenario"])
    at = {"track": run["track_id"], "layout": run["layout"], "car": run["car"]}
    points = ride.c.get("/api/trainees/anna/progress", params=at).json()
    assert len(points) == 2 and points[0]["date"] < points[1]["date"]
    assert points[0]["best_ms"] <= points[0]["median_ms"] and points[0]["spread_ms"] is not None and points[0]["incidents"] == 0
    with ride.db.transaction() as c:
        c.execute("INSERT INTO incidents VALUES ('i1',?,'contact_wall',1,.5,0,0,90,'',10,1)", (points[0]["attempt_id"],))
    again = ride.c.get("/api/trainees/anna/progress", params=at).json()[0]
    assert again["incidents"] == round(10 / again["laps"], 1)
    assert ride.c.get("/api/trainees/anna/progress", params={**at, "cond": "wet"}).json() == []


def test_drill_belongs_to_the_scenario(place):
    track = place.c.get("/api/tracks").json()[0]["id"]
    body = {"title": "Nawrót", "track_id": track, "car": "training_gt", "mode": "individual", "drill": {"name": "Nawrót", "start": .4, "end": .55}}
    made = place.c.post("/api/exercises", json=body)
    assert made.status_code == 201
    assert next(e for e in place.c.get("/api/exercises").json() if e["id"] == made.json()["id"])["drill"] == body["drill"]
    assert place.c.post("/api/exercises", json={**body, "mode": "either"}).status_code == 422
    assert place.c.post("/api/exercises", json={**body, "drill": {"name": "x", "start": .5, "end": .4}}).status_code == 422
    changed = place.c.put(f"/api/exercises/{made.json()['id']}", json={**body, "drill": None})
    assert changed.status_code == 200 and place.c.get("/api/exercises").json()[-1] is not None
    assert next(e for e in place.c.get("/api/exercises").json() if e["id"] == made.json()["id"])["drill"] is None


def test_station_tells_the_game_where_the_car_returns():
    from racecoach_agent.runtime import Agent
    station = SimpleNamespace(active={"attempt_id": "a1"})
    scenario = {"drill": {"name": "Zakręt 1", "start": .02, "end": .1}, "track": {"length": 5000}}
    assert Agent.drill_order(station, scenario) == {"id": "a1", "name": "Zakręt 1", "from": .97, "start": .02, "to": .1}
    assert Agent.drill_order(station, {}) is None
