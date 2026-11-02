"""Regresje z audytu 29.10.2026 (A01, A04, A06, A09): każdy test odtwarzał błąd przed poprawką."""
import json
import sys
from pathlib import Path

from racecoach.demo import seed

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from racecoach_agent.coach.laps import LapEvent as AgentLap
from racecoach_agent.coach.session import LiveSession
from racecoach_agent.overlay.files import AppFiles

TRACK = {"id": "monza", "game_id": "monza", "name": "Monza", "layout": "", "length": 5750,
         "geometry": [[0, 0], [100, 0], [100, 100], [0, 100]],
         "sections": [{"id": "1", "name": "Sekcja 1", "start": 0, "end": 1}], "version": "v1", "source": "ai"}
CATALOG = ["track:monza:", "car:ks_mazda_mx5_cup", "weather:3_clear"]
DRY = {"title": "Monza sucho", "track_id": "monza", "car": "ks_mazda_mx5_cup", "conditions": {"weather": "3_clear"}}


def prepare(logged):
    seed(logged.app.state.db)
    assert logged.post("/api/tracks", json=TRACK).status_code == 201
    station = logged.post("/api/stations", json={"name": "Stanowisko"}).json()
    auth = {"Authorization": "Bearer " + station["token"]}
    beat = {"version": "0.1.0", "game": "idle", "capabilities": ["ac.launch", "weather.csp"], "catalog": CATALOG}
    assert logged.post("/api/agent/heartbeat", headers=auth, json=beat).status_code == 200
    exercise = logged.post("/api/exercises", json=DRY).json()["id"]
    plan = logged.post("/api/plans", json={"trainee_id": "anna", "title": "Plan"}).json()["id"]
    item = logged.post(f"/api/plans/{plan}/items", json={"exercise_id": exercise, "title": "Monza", "goal": "Trzy okrążenia"}).json()["id"]
    return station, auth, exercise, item


def drive(logged, station, auth, exercise, item):
    """Przygotowanie, start i potwierdzenie gry; próba w trakcie jazdy."""
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual",
                                         "participants": [{"trainee_id": "anna", "station_id": station["id"], "plan_item_id": item}]})
    assert run.status_code == 201, run.text
    run_id, attempt = run.json()["id"], run.json()["attempts"][0]
    for kind, result in (("prepare_session", {"verified": True}),
                         ("start_session", {"actual": {"track_id": "monza", "layout": "", "car": "ks_mazda_mx5_cup", "simulated": False}})):
        if kind == "start_session":
            assert logged.post(f"/api/runs/{run_id}/start").status_code == 200
        command = next(c for c in logged.get("/api/agent/commands", headers=auth).json() if c["kind"] == kind)
        assert logged.post(f"/api/agent/commands/{command['id']}/result", headers=auth,
                           json={"status": "succeeded", "result": result}).status_code == 200
    return run_id, attempt


def finish(logged, auth, attempt):
    assert logged.post(f"/api/agent/attempts/{attempt}/finish", headers=auth, json={"status": "completed"}).status_code == 200


def item_row(logged, item):
    return next(i for p in logged.get("/api/plans").json() for i in p["items"] if i["id"] == item)


def test_a01_edit_is_blocked_while_driving_and_old_attempt_never_passes_new_version(logged):
    station, auth, exercise, item = prepare(logged)
    _, attempt = drive(logged, station, auth, exercise, item)
    wet = {**DRY, "conditions": {"weather": "3_clear", "rain": .5}}
    response = logged.put(f"/api/exercises/{exercise}", json=wet)
    assert response.status_code == 409 and "trwa" in response.json()["detail"]
    finish(logged, auth, attempt)

    response = logged.put(f"/api/exercises/{exercise}", json=wet).json()
    assert response["new_revision"] is True
    assert [i["id"] for i in response["open_items"]] == [item]
    assert item_row(logged, item)["exercise_id"] == exercise  # bez zgody instruktora nic nie przechodzi

    moved = logged.post(f"/api/exercises/{exercise}/migrate", json={"to": response["id"], "plan_item_ids": [item]})
    assert moved.status_code == 200 and moved.json()["moved"] == [item]
    review = logged.post(f"/api/attempts/{attempt}/review", json={"note": "Dobrze", "decision": "passed"})
    assert review.status_code == 200 and review.json()["plan_item_updated"] is False
    assert item_row(logged, item)["status"] != "passed"


def test_a01_review_of_matching_version_still_updates_plan(logged):
    station, auth, exercise, item = prepare(logged)
    _, attempt = drive(logged, station, auth, exercise, item)
    finish(logged, auth, attempt)
    review = logged.post(f"/api/attempts/{attempt}/review", json={"note": "", "decision": "passed"}).json()
    assert review["plan_item_updated"] is True and item_row(logged, item)["status"] == "passed"


def test_a04_stale_editor_and_archived_version_are_rejected(logged):
    station, auth, exercise, item = prepare(logged)
    _, attempt = drive(logged, station, auth, exercise, item)
    finish(logged, auth, attempt)
    first = logged.put(f"/api/exercises/{exercise}", json={**DRY, "car": "ks_mazda_mx5_cup", "duration": 20, "expected_revision": 1})
    assert first.status_code == 200 and first.json()["new_revision"] is True
    second = logged.put(f"/api/exercises/{exercise}", json={**DRY, "duration": 25, "expected_revision": 1})
    assert second.status_code == 409 and "archiwum" in second.json()["detail"]
    new_id = first.json()["id"]
    stale = logged.put(f"/api/exercises/{new_id}", json={**DRY, "title": "Inna nazwa", "expected_revision": 1})
    assert stale.status_code == 409 and "zmienił" in stale.json()["detail"]
    active = [e for e in logged.get("/api/exercises").json() if not e["archived"] and e["title"].startswith("Monza")]
    assert len(active) == 1


def test_a06_archived_scenario_cannot_be_added_to_a_plan(logged):
    station, auth, exercise, item = prepare(logged)
    _, attempt = drive(logged, station, auth, exercise, item)
    finish(logged, auth, attempt)
    successor = logged.put(f"/api/exercises/{exercise}", json={**DRY, "duration": 30}).json()["id"]
    plan = logged.get("/api/plans").json()[0]["id"]
    response = logged.post(f"/api/plans/{plan}/items", json={"exercise_id": exercise, "title": "Stare", "goal": "Cel ćwiczenia"})
    assert response.status_code == 409 and successor in response.text


def lap(no, valid=True, reason="", outlap=False, ms=90000):
    return AgentLap(no, ms, valid, 0, reason, outlap=outlap)


def test_a09_outlap_does_not_finish_one_lap_race():
    session = LiveSession("attempt", race_laps=1)
    session._on_lap(lap(1, False, "boks", outlap=True), None)
    assert session.finished is False
    session._on_lap(lap(2), None)
    assert session.finished is True
    assert session.take_events()[0]["outlap"] is True


def test_a09_pit_stop_lap_still_counts_in_race():
    session = LiveSession("attempt", race_laps=2)
    session._on_lap(lap(1), None)
    session._on_lap(lap(2, False, "boks"), None)
    assert session.finished is True


def test_a09_classification_ignores_outlap(logged):
    station, auth, exercise, item = prepare(logged)
    run = logged.post("/api/runs", json={"exercise_id": exercise, "mode": "individual", "race_laps": 1,
                                         "participants": [{"trainee_id": "anna", "station_id": station["id"]}]}).json()
    attempt = run["attempts"][0]
    for body in ({"lap_no": 1, "lap": 0, "time_ms": 120000, "valid": False, "reason": "boks", "outlap": True},
                 {"lap_no": 2, "lap": 1, "time_ms": 90000, "valid": True}):
        assert logged.post(f"/api/agent/attempts/{attempt}/laps", headers=auth, json=body).status_code == 200
    row = logged.get(f"/api/runs/{run['id']}/classification").json()[0]
    assert row["laps"] == 1 and row["total_ms"] == 90000 and row["finished"] is True


def test_a09_reference_file_is_cleared_after_agent_restart(tmp_path):
    folder = tmp_path / "apps/python/RaceCoach"
    folder.mkdir(parents=True)
    (folder / "reference.json").write_text(json.dumps({"id": 1, "time_ms": 90000, "t": [0]}))
    AppFiles(tmp_path, tmp_path / "docs").update({"live": {}, "session": {}}, None, False)
    assert json.loads((folder / "reference.json").read_text())["none"] is True


# ---------------------------------------------------------------- krok 4: trener i wyniki

from racecoach_agent.coach.trace import Sample, Trace, build_trace


def samples(lap_ms=90000, count=600, gap_at=None):
    """Próbki pełnego okrążenia co lap_ms/count; gap_at = indeks, po którym brakuje 2,3 s zapisu."""
    out, shift = [], 0
    for i in range(count + 1):
        if gap_at is not None and i == gap_at:
            shift = 2300
        t = min(lap_ms, i * lap_ms / count + shift)
        out.append(Sample(i / count * .999 + .0005, t, 150, 1, 0, i, 0))
    return out


def trace(ms):
    return Trace(time_ms=ms, t=[ms * i / 500 for i in range(500)], v=[150] * 500, g=[1] * 500, b=[0] * 500,
                 x=list(range(500)), z=[0] * 500, len_m=3000)


def test_a11_sparse_lap_gives_no_trace_like_central_analysis():
    assert build_trace(samples(), 90000) is not None
    sparse = [Sample(i / 40, i * 2250, 150, 1, 0, i, 0) for i in range(41)]  # 40 próbek co 2,25 s
    assert build_trace(sparse, 90000) is None
    assert build_trace(samples(gap_at=300), 90000) is None


def test_a10_faster_own_lap_does_not_replace_instructor_reference():
    session = LiveSession("a", reference={"source": "exercise", "trace": trace(90000).to_dict()})
    session.recorder.take_finished = lambda: samples(70000)
    session._on_lap(lap(1, ms=70000), None)
    assert session.coach.source == "exercise" and session.coach.ref.time_ms == 90000
    assert session.reference()["label"] == "wzorzec ćwiczenia"


def test_a10_adaptive_target_is_relabelled_and_change_is_reported():
    session = LiveSession("a", reference={"source": "pb", "trace": trace(90000).to_dict()})
    session.recorder.take_finished = lambda: samples(80000)
    session._on_lap(lap(1, ms=80000), None)
    assert session.coach.source == "session" and session.reference()["label"] == "najlepsze w sesji"
    assert "Nowy cel delty: najlepsze w sesji (wcześniej: rekord osobisty)" in session.take_events()[0]["tips"]["ref_change"]


def test_a11_insufficient_data_gives_honest_tip_and_keeps_reference():
    session = LiveSession("a", reference={"source": "pb", "trace": trace(90000).to_dict()})
    session.recorder.take_finished = lambda: [Sample(i / 40, i * 2250, 150, 1, 0, i, 0) for i in range(41)]
    session._on_lap(lap(1), None)
    event = session.take_events()[0]
    assert event["tips"]["insufficient"] is True and event["trace"] is None
    assert session.coach.ref.time_ms == 90000


def test_a05_rename_keeps_history_titles(logged):
    station, auth, exercise, item = prepare(logged)
    run_id, attempt = drive(logged, station, auth, exercise, item)
    finish(logged, auth, attempt)
    assert logged.put(f"/api/exercises/{exercise}", json={**DRY, "title": "Nowa nazwa"}).json()["new_revision"] is False
    assert next(r for r in logged.get("/api/runs").json() if r["id"] == run_id)["title"] == "Monza sucho"
    assert next(a for a in logged.get("/api/attempts").json() if a["id"] == attempt)["exercise_title"] == "Monza sucho"


def test_a05_same_conditions_with_different_number_format_are_not_a_new_revision(logged):
    station, auth, exercise, item = prepare(logged)
    _, attempt = drive(logged, station, auth, exercise, item)
    finish(logged, auth, attempt)
    with logged.app.state.db.transaction() as c:  # zapis z innej wersji programu: 22 zamiast 22.0, inna kolejność
        c.execute("UPDATE exercises SET conditions=? WHERE id=?",
                  ('{"time":"13:00","rain":0,"grip":1,"road_temp":29,"air_temp":22,"weather":"3_clear"}', exercise))
    response = logged.put(f"/api/exercises/{exercise}", json={**DRY, "title": "Tylko nazwa"})
    assert response.json()["new_revision"] is False


def test_rankings_separate_dry_and_wet_laps(logged):
    station, auth, exercise, item = prepare(logged)
    db = logged.app.state.db
    for rain, ms in ((0, 91000), (.5, 99000)):
        ex = logged.post("/api/exercises", json={**DRY, "title": f"Monza {rain}", "conditions": {"weather": "3_clear", "rain": rain}}).json()["id"]
        run = logged.post("/api/runs", json={"exercise_id": ex, "mode": "individual",
                                             "participants": [{"trainee_id": "anna", "station_id": station["id"]}]}).json()
        logged.post(f"/api/agent/attempts/{run['attempts'][0]}/laps", headers=auth,
                    json={"lap_no": 1, "lap": 0, "time_ms": ms, "valid": True})
        with db.transaction() as c:
            c.execute("UPDATE attempts SET status='completed'")
            c.execute("UPDATE runs SET status='completed'")
    combos = {c["cond"]: c["record_ms"] for c in logged.get("/api/combos").json()}
    assert combos == {"dry": 91000, "wet": 99000}
    wet = logged.get("/api/leaderboard", params={"track": "monza", "car": "ks_mazda_mx5_cup", "cond": "wet"}).json()
    assert [r["best_ms"] for r in wet] == [99000]


# ---------------------------------------------------------------- krok 5: A13

def test_a13_trainee_sees_only_the_shared_reference_lap(logged, client):
    from racecoach.security import password_hash
    from racecoach.telemetry import store_chunk
    import time as clock
    db = logged.app.state.db
    seed(db)
    attempt = db.one("SELECT a.id,a.run_id FROM attempts a WHERE a.trainee_id='piotr' AND a.status='completed' LIMIT 1")
    run = db.one("SELECT exercise_id FROM runs WHERE id=?", (attempt["run_id"],))
    laps = logged.get(f"/api/attempts/{attempt['id']}/laps").json()
    usable = [l["lap"] for l in laps if l["usable"]]
    assert len(usable) >= 2, "demo powinno mieć próbę z kilkoma okrążeniami"
    assert logged.post(f"/api/exercises/{run['exercise_id']}/reference", json={"attempt_id": attempt["id"], "lap": usable[0]}).status_code == 200
    with db.transaction() as c:
        c.execute("UPDATE users SET password_hash=? WHERE id='anna'", (password_hash("haslo-anny-1"),))
    email = db.one("SELECT email FROM users WHERE id='anna'")["email"]
    logged.post("/api/auth/logout")
    assert logged.post("/api/auth/login", json={"email": email, "password": "haslo-anny-1"}).status_code == 200
    shared = logged.get(f"/api/attempts/{attempt['id']}/laps").json()
    assert [l["lap"] for l in shared] == [usable[0]]
    assert logged.get(f"/api/attempts/{attempt['id']}/export").status_code == 403
    assert logged.get(f"/api/attempts/{attempt['id']}/coach").status_code == 403
    other = logged.get(f"/api/attempts/{attempt['id']}/analysis", params={"lap": usable[1]})
    assert other.status_code == 200 and other.json()["lap"] == usable[0]
    listed = next(a for a in logged.get("/api/attempts").json() if a["id"] == attempt["id"])
    assert listed["shared_lap"] == usable[0] and listed["config"] == {}
