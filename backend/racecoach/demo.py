"""Explicitly synthetic data. The demo does not claim a connection to a simulator."""
from __future__ import annotations

import asyncio
import json
import math
import time

from .db import dump, uid
from .race import check_stop, propose, propose_contact, stage_of, update_scenario
from .routes import apply_command_result
from .security import digest, password_hash
from .telemetry import load_samples, split_laps, store_chunk
from .training import finish_attempt


def demo_session(factor, variant, laps=3):
    """Kilka okrążeń z rzędu (syntetycznie): każde kolejne trochę szybsze i z inną linią."""
    samples = []
    for lap in range(laps):
        start = samples[-1]["t"] + .01 if samples else 0
        samples += demo_lap(factor * (1 - lap * .006), variant + lap * .15, lap=lap, seq_start=len(samples), start_time=start)
    return samples


def record_demo_laps(db, attempt_id):
    """Zdarzenia okrążeń jak od trenera na stanowisku – demo pokazuje rankingi, rekordy i wskazówki (A14)."""
    laps = split_laps(load_samples(db, attempt_id))
    best = None
    with db.transaction() as c:
        for number, lap in enumerate(laps, 1):
            time_ms = int(round(lap["duration"] * 1000))
            if lap["usable"]:
                tip = ("Najlepsze okrążenie sesji." if best is None or time_ms < best else
                       f"+{(time_ms - best) / 1000:.3f} s do najlepszego w sesji. Zakręt 3: hamujesz ok. 15 m za wcześnie.")
                best = time_ms if best is None else min(best, time_ms)
            else:
                tip = "Okrążenie niepełne – bez porównania."
            c.execute("INSERT OR IGNORE INTO laps(attempt_id,lap_no,lap,time_ms,valid,offtracks,reason,tips,trace,created,outlap) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (attempt_id, number, lap["lap"], time_ms, int(lap["usable"]), 0, "" if lap["usable"] else "dane",
                       dump({"summary": tip + " (dane syntetyczne)", "lines": []}), None, time.time(), 0))


def demo_race_step(db, job):
    """Wyścig w demo: okrążenia jedno po drugim w bieżącym etapie sesji i przykładowe propozycje kar. True = meta."""
    with db.transaction() as c:
        record = c.execute("SELECT * FROM attempts WHERE id=?", (job["attempt_id"],)).fetchone()
        scenario = json.loads(c.execute("SELECT scenario FROM runs WHERE id=?", (record["run_id"],)).fetchone()[0])
        if stage_of(scenario) == "qualify" and time.time() > scenario["qualify_started_at"] + scenario["qualify_min"] * 60:
            scenario = update_scenario(c, record["run_id"], race_started_at=time.time())
        stage = stage_of(scenario)
        samples = job["samples"]
        if stage == job.get("stage") and job["index"] < len(samples):
            return False
        if stage == job.get("stage"):
            racing = stage == "race"
            c.execute("INSERT OR IGNORE INTO laps(attempt_id,lap_no,lap,time_ms,valid,offtracks,reason,tips,trace,created,outlap,race_lap,stage,facts) "
                      "VALUES (?,?,?,?,1,0,'',?,NULL,?,0,?,?,?)",
                      (record["id"], job["lap"], job["lap"] - 1, int(round((samples[-1]["t"] - samples[0]["t"]) * 1000)),
                       dump({"summary": "Dane syntetyczne", "lines": []}), time.time(), int(racing), stage, dump({"stop": True} if job.pop("stop", None) else {})))
            job["count"] += racing
            if racing and job["count"] == 1:
                if record["station_id"] == "demo-01":
                    propose(c, record["id"], "cut", time.time(), 1, .43, "zysk ok. 0,4 s, dane syntetyczne")
                else:
                    other = c.execute("SELECT id FROM attempts WHERE run_id=? AND id!=? LIMIT 1", (record["run_id"], record["id"])).fetchone()
                    if other:
                        propose_contact(c, record, time.time(), 1, .5, other["id"])
            check_stop(c, record["id"], scenario)
            if job["count"] >= scenario["race_laps"]:
                return True
        job["stage"] = stage
        last = samples[-1] if samples else {"seq": -1, "t": 0}
        job["samples"] = demo_lap(job["factor"] * (1 - .004 * (job["lap"] % 3)), .4, lap=job["lap"], seq_start=last["seq"] + 1, start_time=last["t"] + .01)
        job["index"], job["lap"] = 0, job["lap"] + 1
    return False


def coordinate(p):
    angle = p * 2 * math.pi
    return [math.cos(angle) * (390 + 100 * math.sin(3 * angle)),
            math.sin(angle) * (250 + 65 * math.cos(2 * angle))]


def demo_lap(factor=1.0, variant=0, lap=0, seq_start=0, start_time=0, n=1600):
    points = []
    elapsed = start_time
    previous_speed = 140
    for i in range(n + 1):
        p = i / n
        corners = [(0.14, .035), (.34, .025), (.52, .04), (.72, .03), (.88, .022)]
        slow = sum(math.exp(-((p - center) / width) ** 2) for center, width in corners)
        speed = max(50, (168 - 100 * slow) / factor + variant * 2 * math.sin(p * 18))
        if i:
            elapsed += (3200 / n) / ((speed + previous_speed) / 2 / 3.6)
        previous_speed = speed
        braking = max(math.exp(-((p - (center - .025 + variant * .001)) / (width * .48)) ** 2) for center, width in corners)
        throttle = max(.05, min(1, 1 - braking * .95 - slow * .3))
        x, z = coordinate(p)
        points.append({"seq": seq_start + i, "t": elapsed, "lap": lap, "progress": p,
                       "x": x + variant * 1.5 * math.sin(p * 24), "y": 0., "z": z + variant * math.cos(p * 30),
                       "speed": speed, "throttle": throttle, "brake": braking,
                       "steer": math.sin(p * 2 * math.pi) * .2 + slow * .25,
                       "gear": max(2, min(6, int(speed / 32))), "rpm": 4000 + speed * 18, "valid": True})
    return points


# Demo bez gry: ABS/TC i pit stop symulowane (jawnie oznaczone), żeby pokazać panel instruktora.
# (sekundy od wezwania, etap w dzienniku, stan wezwania); obsługa w boksie robiona przez agenta.
DEMO_PIT_STAGES = [(2, "pitlane", "pitlane"), (4, "service", "service"), (7, "serviced", "stopped"), (9, "done", "done")]
DEMO_PIT_MANUAL = [(2, "pitlane", "pitlane"), (4, "stopped", "stopped"), (7, "done", "done")]


def demo_car_state():
    return {"simulated": True, "compound": "SM",
            "compounds": [{"short": "SM", "name": "Semislicks (SM)"}, {"short": "H", "name": "Hard (H)"},
                          {"short": "M", "name": "Medium (M)"}],
            "assists": {"available": True, "reason": "", "locked": {}, "values": {"abs": 2.0, "tc": 3.0},
                        "expected": {"abs": None, "tc": None}, "manual": {}, "results": {}, "busy": None,
                        "queued": [], "waiting": ""},
            "pit": {"status": "none", "request": None, "reminders": 0, "result": None, "updated": None}}


def demo_car_event(db, attempt_id, kind, detail, assist=None, stage=""):
    with db.transaction() as c:
        c.execute("INSERT INTO car_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (uid(), attempt_id, kind, assist, stage, 1, 1, 0, dump({**detail, "simulated": True}), time.time()))


def demo_command(db, state, job, cmd, payload):
    """set_assist / pit_call / pit_cancel na stanowisku demonstracyjnym."""
    live = state.get("car_live") or demo_car_state()
    state["car_live"] = live
    attempt_id = payload.get("attempt_id")
    if cmd["kind"] == "set_assist":
        assists, assist = live["assists"], payload["assist"]
        before = assists["values"][assist]
        after = 0.0 if payload["action"] == "off" else max(0.0, min(5.0, before + (1 if payload["action"] == "up" else -1)))
        state_name = "applied" if after != before or payload["action"] == "off" else "limit"
        result = {"state": state_name, "action": payload["action"], "id": payload.get("request_id"), "before": before,
                  "after": after, "presses": int(abs(after - before)), "reason": "" if state_name == "applied" else "Koniec skali (demo)"}
        assists["values"][assist] = after
        assists["expected"][assist] = after
        assists["results"][assist] = result
        demo_car_event(db, attempt_id, "assist", result, assist=assist)
        return {"accepted": True, "simulated": True}
    if cmd["kind"] == "pit_call":
        request = {k: payload.get(k) for k in ("id", "tyres", "refuel", "repair", "note")}
        request.update(auto=bool(request["tyres"] or request["refuel"] or request["repair"]), manual_reason="")
        live["pit"] = {"status": "called", "request": request, "reminders": 0, "result": None, "updated": time.time()}
        if job is not None:
            job["pit_at"] = time.time()
        demo_car_event(db, attempt_id, "pit", {"request": request}, stage="called")
        return {"called": True, "simulated": True}
    cancelled = live["pit"]["status"] not in ("none", "done", "cancelled")
    if cancelled:
        live["pit"].update(status="cancelled", updated=time.time())
        demo_car_event(db, attempt_id, "pit", {"request": live["pit"]["request"]}, stage="cancelled")
    if job is not None:
        job.pop("pit_at", None)
    return {"cancelled": cancelled, "simulated": True}


def demo_pit_progress(db, state, job):
    """Symulowane etapy pit stopu: kilka sekund na każdy (demo nie ma alei serwisowej)."""
    live, started = state.get("car_live"), job.get("pit_at")
    if not live or started is None:
        return
    pit = live["pit"]
    stages = DEMO_PIT_STAGES if (pit["request"] or {}).get("auto") else DEMO_PIT_MANUAL
    done = pit.setdefault("stages_done", [])
    for delay, stage, status in stages:
        if time.time() - started < delay or stage in done:
            continue
        done.append(stage)
        pit.update(status=status, updated=time.time())
        detail = {"request": pit["request"]}
        if stage == "done":
            tyres = (pit["request"] or {}).get("tyres") or ""
            if tyres:
                live["compound"] = tyres
            pit["result"] = {"tyres": "verified" if tyres else "none", "compound": live["compound"]}
            detail.update(pit["result"])
            job.pop("pit_at", None)
        demo_car_event(db, job["attempt_id"], "pit", detail, stage=stage)


def station_state():
    return {"version": "demo-1", "game": "idle", "hardware": {"connected": True, "firmware": "OpenFFBoard · demo", "degrees": 900, "strength": 15, "simulated": True},
            "capabilities": ["hardware.profile", "ac.launch", "ac.multiplayer", "weather.demo"], "catalog": [],
            "active_attempt": None, "telemetry": None, "error": None}


def seed(db):
    if db.one("SELECT id FROM tracks WHERE id='demo-loop'"):
        teacher = db.one("SELECT id FROM users WHERE role='instructor' LIMIT 1")
        if teacher and db.one("SELECT id FROM attempts WHERE id='seed-attempt-0'"):
            with db.transaction() as c:
                c.execute("INSERT OR IGNORE INTO exercise_references VALUES (?,?,?,?,?)", ("braking", "seed-attempt-0", 0, teacher["id"], time.time()))
        return
    now = time.time()
    sections = [{"id": str(i + 1), "name": name, "start": start, "end": end} for i, (name, start, end) in enumerate([
        ("Prosta startowa", 0, .1), ("Zakręt 1 · hamowanie", .1, .23), ("Szykana", .23, .43),
        ("Łuk techniczny", .43, .63), ("Nawrót", .63, .8), ("Ostatni zakręt", .8, 1)])]
    geometry = [coordinate(i / 359) for i in range(360)]
    with db.transaction() as c:
        c.execute("INSERT INTO tracks(id,name,layout,length,geometry,sections,version,source,game_id) VALUES (?,?,?,?,?,?,?,?,?)",
                  ("demo-loop", "Circuit École", "training", 3200, dump(geometry), dump(sections), "demo-v1", "demo", "demo_circuit"))
        for key, name, email in [("anna", "Anna Kowalska", "anna@demo.local"), ("piotr", "Piotr Nowak", "piotr@demo.local"), ("lena", "Lena Wiśniewska", "lena@demo.local")]:
            c.execute("INSERT INTO users VALUES (?,?,?,?,?,?)", (key, email, name, "trainee", password_hash("Trening2026!"), now))
            c.execute("INSERT INTO trainees VALUES (?,?)", (key, "Konto demonstracyjne. Wszystkie przejazdy są syntetyczne."))
        for key, title, mode, rain in [("braking", "Hamowanie i płynne wyjście", "either", 0), ("group", "Jazda za instruktorem", "multiplayer", 0), ("wet", "Adaptacja do mokrej nawierzchni", "either", .5)]:
            conditions = {"weather": "3_clear", "air_temp": 22, "road_temp": 29, "grip": 1, "rain": rain, "time": "13:00"}
            c.execute("INSERT INTO exercises(id,title,track_id,car,conditions,duration,mode,revision) VALUES (?,?,?,?,?,?,?,?)", (key, title, "demo-loop", "training_gt", dump(conditions), 15, mode, 1))
        for key, name in [("demo-01", "Stanowisko 01"), ("demo-02", "Stanowisko 02")]:
            c.execute("INSERT INTO stations(id,name,token_hash,simulated,created,last_seen,state) VALUES (?,?,?,?,?,?,?)", (key, name, digest("internal-demo-" + key), 1, now, now, dump(station_state())))
        for student in ("anna", "piotr", "lena"):
            c.execute("INSERT INTO plans VALUES (?,?,?,?)", ("plan-" + student, student, "Fundamenty techniki jazdy", now))
            for i, (exercise, title, goal) in enumerate([("braking", "Kontrola hamowania", "Powtarzalny punkt hamowania i płynne zwalnianie pedału."),
                                                       ("group", "Linia i praca w grupie", "Utrzymanie linii za instruktorem i świadome wyjście z zakrętu."),
                                                       ("wet", "Zmienne warunki", "Dostosowanie prędkości wejścia do przyczepności.")]):
                c.execute("INSERT INTO plan_items(id,plan_id,exercise_id,title,goal,criteria,mode,sequence,status) VALUES (?,?,?,?,?,?,?,?,?)",
                          (f"{student}-{i}", "plan-" + student, exercise, title, goal, dump("Trzy powtarzalne okrążenia oraz ocena instruktora."), "multiplayer" if exercise == "group" else "either", i + 1, "passed" if i == 0 and student == "piotr" else "ready"))
        track = {"id": "demo-loop", "game_id": "demo_circuit", "name": "Circuit École", "layout": "training", "length": 3200, "geometry": geometry,
                 "sections": sections, "version": "demo-v1", "source": "demo"}
        scenario = {"exercise_id": "braking", "revision": 1, "track_key": "demo-loop", "track_id": "demo_circuit", "layout": "training", "track": track,
                    "car": "training_gt", "conditions": {"weather": "3_clear", "air_temp": 22, "road_temp": 29, "grip": 1, "rain": 0, "time": "13:00"}, "duration": 15, "mode": "individual"}
        for i, (student, factor, note) in enumerate([("piotr", 1, "Przejazd referencyjny · syntetyczny"), ("anna", 1.04, "Późne zwolnienie hamulca w nawrocie; popracuj nad wyjściem."), ("anna", 1.025, "Lepsza powtarzalność punktów hamowania."), ("lena", 1.06, "Pierwsza sesja diagnostyczna.")]):
            run_id, attempt_id = f"seed-run-{i}", f"seed-attempt-{i}"
            created = now - (4 - i) * 3600
            c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (run_id, "individual", "braking", dump(scenario), "completed", created, created + 240))
            c.execute("INSERT INTO attempts(id,run_id,trainee_id,station_id,plan_item_id,status,config,note,created) VALUES (?,?,?,?,?,?,?,?,?)",
                      (attempt_id, run_id, student, "demo-01", student + "-0", "completed", dump({"track_id": "demo_circuit", "layout": "training", "car": "training_gt", "simulated": True}), note, created))
    for i, factor in enumerate([1, 1.04, 1.025, 1.06]):
        samples = demo_session(factor, i * .4)
        for index in range(0, len(samples), 500):
            store_chunk(db, f"seed-attempt-{i}", f"seed-{index}", samples[index:index + 500])
        record_demo_laps(db, f"seed-attempt-{i}")
    instructor = db.one("SELECT id FROM users WHERE role='instructor' LIMIT 1")
    if instructor:
        with db.transaction() as c:
            c.execute("INSERT INTO exercise_references VALUES (?,?,?,?,?)", ("braking", "seed-attempt-0", 0, instructor["id"], time.time()))


async def demo_loop(db, app=None):
    jobs = {}
    # A restart never resumes a process or an unconfirmed demo start silently.
    with db.transaction() as c:
        c.execute("UPDATE attempts SET status='interrupted',note='Demo uruchomione ponownie' WHERE station_id IN (SELECT id FROM stations WHERE simulated=1) AND status IN ('running','preparing','ready','stopping','attention')")
        c.execute("UPDATE commands SET status='unknown',result=? WHERE station_id IN (SELECT id FROM stations WHERE simulated=1) AND status IN ('queued','accepted','running')", (dump({"error": "Restart demonstracji"}),))
        c.execute("UPDATE runs SET status='interrupted',ended=? WHERE status NOT IN ('completed','interrupted') AND NOT EXISTS (SELECT 1 FROM attempts a JOIN stations s ON s.id=a.station_id WHERE a.run_id=runs.id AND s.simulated=0)", (time.time(),))
        c.execute("UPDATE stations SET state=? WHERE simulated=1", (dump(station_state()),))
    while True:
        for source in db.all("SELECT * FROM stations WHERE simulated=1"):
            state = json.loads(source["state"])
            commands = db.all("SELECT * FROM commands WHERE station_id=? AND status='queued' ORDER BY created", (source["id"],))
            for cmd in commands:
                payload = json.loads(cmd["payload"])
                if cmd["expires"] < time.time():
                    continue
                if cmd["kind"] == "prepare_session":
                    profile = payload["scenario"].get("hardware_profile")
                    if profile:
                        state["hardware"].update(profile)
                    result = {"verified": True, "simulated": True}
                    if profile:
                        result["hardware"] = {"actual": profile, "simulated": True}
                    apply_command_result(db, source["id"], cmd["id"], "succeeded", result)
                    state["game"] = "idle"
                elif cmd["kind"] == "start_session":
                    scenario = payload["scenario"]
                    actual = {k: scenario[k] for k in ("track_id", "layout", "car")}
                    actual["simulated"] = True
                    actual["hardware"] = dict(state["hardware"])
                    if scenario.get("car_settings"):
                        # Demo nie ma gry: ustawienia auta są jawnie oznaczone jako symulowane.
                        actual["car_settings_requested"] = scenario["car_settings"]
                        actual["car_confirmation"] = {"state": "simulated", "issues": [], "unchecked": []}
                    apply_command_result(db, source["id"], cmd["id"], "succeeded", {"actual": actual})
                    first = demo_lap(1.02 if source["id"] == "demo-01" else 1.045, .5)
                    second = demo_lap(1.015, .3, lap=1, seq_start=len(first), start_time=first[-1]["t"] + .01)
                    jobs[source["id"]] = {"samples": first + second, "index": 0, "attempt_id": payload["attempt_id"], "config": actual}
                    if scenario.get("race_laps"):
                        jobs[source["id"]].update(samples=[], race=True, lap=0, count=0, factor=1.02 if source["id"] == "demo-01" else 1.025)
                    state.update({"game": "live", "active_attempt": payload["attempt_id"], "car_live": demo_car_state()})
                elif cmd["kind"] == "stop_session":
                    jobs.pop(source["id"], None)
                    record = db.one("SELECT config FROM attempts WHERE id=?", (payload["attempt_id"],))
                    # Jak prawdziwy agent: zatrzymanie po wyjeździe na tor to zwykły koniec jazdy.
                    finish_attempt(db, payload["attempt_id"], "completed", json.loads(record["config"]), "")
                    apply_command_result(db, source["id"], cmd["id"], "succeeded", {"stopped": True, "simulated": True})
                    state.update({"game": "idle", "active_attempt": None, "car_live": None})
                elif cmd["kind"] in ("set_assist", "pit_call", "pit_cancel"):
                    job = jobs.get(source["id"])
                    if not job or job["attempt_id"] != payload.get("attempt_id"):
                        apply_command_result(db, source["id"], cmd["id"], "failed", {"error": "Polecenie dotyczy nieaktywnej próby"})
                    else:
                        apply_command_result(db, source["id"], cmd["id"], "succeeded", demo_command(db, state, job, cmd, payload))
                elif cmd["kind"] in ("race_start", "message"):
                    # Demo nie ma gry: sygnał startu i wiadomość są tylko potwierdzane.
                    apply_command_result(db, source["id"], cmd["id"], "succeeded", {"simulated": True})
                elif cmd["kind"] == "hardware_profile":
                    state["hardware"].update(payload)
                    apply_command_result(db, source["id"], cmd["id"], "succeeded", {"actual": payload, "simulated": True})
            job = jobs.get(source["id"])
            if job:
                called = "pit_at" in job
                demo_pit_progress(db, state, job)
                job["stop"] = job.get("stop") or (called and "pit_at" not in job)
                finished = demo_race_step(db, job) if job.get("race") else job["index"] >= len(job["samples"])
                chunk = job["samples"][job["index"]:job["index"] + 35]
                if not finished:
                    store_chunk(db, job["attempt_id"], "demo-" + str(chunk[0]["seq"]), chunk)
                    job["index"] += len(chunk)
                    state["telemetry"] = chunk[-1]
                    if app is not None:
                        from .extras import record_race_progress
                        record_race_progress(app, db, source["id"], chunk[-1])
                else:
                    if not job.get("race"):
                        record_demo_laps(db, job["attempt_id"])
                    finish_attempt(db, job["attempt_id"], "completed", job["config"], "Przyspieszona sesja demonstracyjna · dane syntetyczne")
                    jobs.pop(source["id"], None)
                    state.update({"game": "idle", "active_attempt": None, "car_live": None})
            with db.transaction() as c:
                c.execute("UPDATE stations SET last_seen=?,state=? WHERE id=?", (time.time(), dump(state), source["id"]))
        await asyncio.sleep(.25)
