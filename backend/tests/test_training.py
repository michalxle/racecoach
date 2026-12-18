import math

from racecoach.demo import seed
from racecoach.telemetry import split_laps


def setup(logged):
    seed(logged.app.state.db)
    return logged


def auth(number):
    return {"Authorization": "Bearer internal-demo-demo-0" + str(number)}


def test_group_readiness_and_verified_start(logged):
    c = setup(logged)
    payload = {"exercise_id": "group", "mode": "multiplayer", "participants": [
        {"trainee_id": "anna", "station_id": "demo-01", "plan_item_id": "anna-1"},
        {"trainee_id": "piotr", "station_id": "demo-02", "plan_item_id": "piotr-1"}]}
    created = c.post("/api/runs", json=payload)
    assert created.status_code == 201, created.text
    run = created.json()["id"]
    assert c.post(f"/api/runs/{run}/start").status_code == 409
    assert c.post("/api/runs", json=payload).status_code == 409
    for number in (1, 2):
        commands = c.get("/api/agent/commands", headers=auth(number)).json()
        command = commands[0]
        assert c.post(f"/api/agent/commands/{command['id']}/result", headers=auth(3 - number), json={"status": "succeeded", "result": {}}).status_code == 404
        response = c.post(f"/api/agent/commands/{command['id']}/result", headers=auth(number), json={"status": "succeeded", "result": {"verified": True}})
        assert response.status_code == 200
        if number == 1:
            assert c.post(f"/api/runs/{run}/start").status_code == 409
    assert c.post(f"/api/runs/{run}/start").status_code == 200
    assert c.post(f"/api/runs/{run}/start").status_code == 409
    command = c.get("/api/agent/commands", headers=auth(1)).json()[0]
    endpoint = f"/api/agent/commands/{command['id']}/result"
    assert c.post(endpoint, headers=auth(1), json={"status": "succeeded", "result": {}}).status_code == 422
    result = {"actual": {"track_id": "demo_circuit", "layout": "training", "car": "training_gt", "simulated": True}}
    assert c.post(endpoint, headers=auth(1), json={"status": "succeeded", "result": result}).status_code == 200
    assert c.post(endpoint, headers=auth(1), json={"status": "succeeded", "result": result}).status_code == 200
    assert c.post(endpoint, headers=auth(1), json={"status": "accepted", "result": {}}).status_code == 409


def test_plan_assignment_and_role_boundaries(logged):
    c = setup(logged)
    invalid = {"exercise_id": "braking", "mode": "individual", "participants": [
        {"trainee_id": "anna", "station_id": "demo-01", "plan_item_id": "piotr-0"}]}
    assert c.post("/api/runs", json=invalid).status_code == 422
    review = c.post("/api/attempts/seed-attempt-2/review", json={"note": "Zaliczone", "decision": "passed"})
    assert review.status_code == 200
    assert c.get("/api/plans").json()[0]["items"]
    c.post("/api/auth/logout")
    c.post("/api/auth/login", json={"email": "anna@demo.local", "password": "Trening2026!"})
    assert all(p["trainee_id"] == "anna" for p in c.get("/api/plans").json())
    assert c.get("/api/attempts/seed-attempt-3/export").status_code == 403
    # Wzorzec: tylko zatwierdzone okrążenie, bez eksportu całej próby (audyt A13).
    assert c.get("/api/attempts/seed-attempt-0/export").status_code == 403
    assert [lap["lap"] for lap in c.get("/api/attempts/seed-attempt-0/laps").json()] == [0]
    assert c.post("/api/attempts/seed-attempt-2/review", json={"note": "x"}).status_code == 403


def test_telemetry_retry_and_station_ownership(logged):
    c = setup(logged)
    original = c.get("/api/attempts/seed-attempt-0/export").json()["samples"][-5:]
    batch = {"chunk_id": "retry", "samples": [{**p, "seq": p["seq"] + 100000, "t": p["t"] + 2000} for p in original]}
    url = "/api/agent/attempts/seed-attempt-0/telemetry"
    assert c.post(url, headers=auth(2), json=batch).status_code == 403
    first = c.post(url, headers=auth(1), json=batch)
    assert first.status_code == 200, first.text
    assert first.json()["inserted"] is True
    assert c.post(url, headers=auth(1), json=batch).json()["inserted"] is False
    batch["samples"][0]["speed"] += 1
    assert c.post(url, headers=auth(1), json=batch).status_code == 409
    batch["chunk_id"] = "overlap"
    assert c.post(url, headers=auth(1), json=batch).status_code == 409


def test_timeout_preserves_station_reservation_until_confirmed_stop(logged):
    from racecoach.routes import expire_commands
    c = setup(logged)
    request = {"exercise_id": "braking", "mode": "individual", "participants": [{"trainee_id": "anna", "station_id": "demo-01", "plan_item_id": "anna-0"}]}
    run = c.post("/api/runs", json=request).json()["id"]
    db = c.app.state.db
    with db.transaction() as conn:
        conn.execute("UPDATE commands SET expires=0 WHERE json_extract(payload,'$.run_id')=?", (run,))
    expire_commands(db)
    assert db.one("SELECT status FROM runs WHERE id=?", (run,))["status"] == "attention"
    assert c.get("/api/stations").json()[0]["attempt"] is not None
    assert c.post("/api/runs", json=request).status_code == 409
    assert c.post(f"/api/runs/{run}/stop").status_code == 200
    attempt_id = db.one("SELECT id FROM attempts WHERE run_id=?", (run,))["id"]
    assert c.post(f"/api/agent/attempts/{attempt_id}/finish", headers=auth(1), json={"status": "interrupted"}).status_code == 200
    assert db.one("SELECT status FROM runs WHERE id=?", (run,))["status"] == "interrupted"


def test_late_start_ack_cannot_revive_a_cancelled_run(logged):
    c = setup(logged)
    run = c.post("/api/runs", json={"exercise_id": "braking", "mode": "individual", "participants": [{"trainee_id": "anna", "station_id": "demo-01"}]}).json()["id"]
    command = c.get("/api/agent/commands", headers=auth(1)).json()[0]
    c.post(f"/api/agent/commands/{command['id']}/result", headers=auth(1), json={"status": "succeeded", "result": {"verified": True}})
    c.post(f"/api/runs/{run}/start")
    command = c.get("/api/agent/commands", headers=auth(1)).json()[0]
    c.post(f"/api/agent/commands/{command['id']}/result", headers=auth(1), json={"status": "running", "result": {}})
    c.post(f"/api/runs/{run}/stop")
    ack = {"status": "succeeded", "result": {"actual": {"track_id": "demo_circuit", "layout": "training", "car": "training_gt", "simulated": True}}}
    assert c.post(f"/api/agent/commands/{command['id']}/result", headers=auth(1), json=ack).status_code == 409
    assert c.app.state.db.one("SELECT status FROM runs WHERE id=?", (run,))["status"] == "stopping"


def test_cross_chunk_time_reversal_is_rejected(logged):
    c = setup(logged)
    sample = c.get("/api/attempts/seed-attempt-0/export").json()["samples"][-1]
    sample.update(seq=3000, t=0)
    assert c.post("/api/agent/attempts/seed-attempt-0/telemetry", headers=auth(1), json={"chunk_id": "reversed-time", "samples": [sample]}).status_code == 409


def test_analysis_local_deltas_sum_and_reference(logged):
    c = setup(logged)
    result = c.get("/api/attempts/seed-attempt-1/analysis?reference_id=seed-attempt-0")
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["delta"] > 0
    assert math.isclose(sum(s["delta"] for s in data["sections"]), data["telemetry_delta"], abs_tol=1e-6)
    assert math.isclose(data["delta"], data["duration"] - data["reference_duration"], abs_tol=1e-9)
    own = c.get("/api/attempts/seed-attempt-0/analysis").json()
    assert own["delta"] == 0
    assert all(s["delta"] == 0 for s in own["sections"])


def test_gaps_and_reversed_driving_are_not_silently_compared():
    from racecoach.demo import demo_lap
    points = demo_lap(n=100)
    assert split_laps(points)[0]["usable"] is False  # >0.5s between samples
    points = demo_lap(n=1600)
    assert split_laps(points)[0]["usable"] is True
    points[100]["progress"] = .01
    assert split_laps(points)[0]["usable"] is False


def test_split_laps_handles_position_wrapping_before_lap_counter():
    # Rzeczywiste AC: pozycja przewija się do 0 kilka klatek przed zwiększeniem licznika okrążeń.
    from racecoach.telemetry import split_laps
    def sample(seq, t, lap, progress):
        return {"seq": seq, "t": t, "lap": lap, "progress": progress, "x": 0, "y": 0, "z": 0, "speed": 100,
                "throttle": 1, "brake": 0, "steer": 0, "gear": 3, "rpm": 5000, "valid": True}
    samples, seq, t = [], 0, 0.0
    for lap in (0, 1, 2):
        start = .9 if lap == 0 else .0004
        for i in range(61):
            samples.append(sample(seq, t, lap, min(start + i * (.9995 - start) / 60, .9995))); seq += 1; t += .3
        if lap < 2:
            for progress in (.0000, .0001, .0002):
                samples.append(sample(seq, t, lap, progress)); seq += 1; t += .01
    laps = {lap["lap"]: lap for lap in split_laps(samples)}
    assert laps[1]["complete"] and laps[1]["usable"]
    assert not laps[0]["complete"]



def test_lap_time_comes_from_the_game_when_reported(logged):
    """WN-R3: czas okrążenia w Analizie = czas z gry (iLastTime), nie z przejścia pozycji przez zero."""
    c = setup(logged)
    laps = c.get("/api/attempts/seed-attempt-1/laps").json()
    usable = next(lap for lap in laps if lap["usable"])
    game_ms = int(round(usable["telemetry_duration"] * 1000)) + 37        # gra mierzy od linii pomiaru
    far_ms = int(round(usable["telemetry_duration"] * 1000)) + 5000      # inne okrążenie – niedopasowane
    db = c.app.state.db
    with db.transaction() as conn:
        conn.execute("UPDATE laps SET time_ms=? WHERE attempt_id='seed-attempt-1' AND lap=?", (game_ms, usable["lap"]))
    lap = next(l for l in c.get("/api/attempts/seed-attempt-1/laps").json() if l["lap"] == usable["lap"])
    assert lap["time_source"] == "game" and lap["duration"] == game_ms / 1000
    analysis = c.get(f"/api/attempts/seed-attempt-1/analysis?lap={usable['lap']}").json()
    assert analysis["duration"] == game_ms / 1000 and analysis["time_source"] == "game"
    with db.transaction() as conn:
        conn.execute("UPDATE laps SET time_ms=? WHERE attempt_id='seed-attempt-1' AND lap=?", (far_ms, usable["lap"]))
    lap = next(l for l in c.get("/api/attempts/seed-attempt-1/laps").json() if l["lap"] == usable["lap"])
    assert lap["time_source"] == "telemetry" and lap["duration"] == usable["telemetry_duration"]
