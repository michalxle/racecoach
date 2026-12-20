"""Usprawnienia prowadzenia zajęć: szablony sesji, kolejka kursantów na stanowisku, zapis szybkiego
przejazdu jako scenariusza, incydenty (kontakty i wyjazdy) z miejscem na mapie, powtórka sesji,
start wyścigu na sygnał instruktora i pozycje na żywo z różnicami czasu.
"""
from __future__ import annotations

import bisect
import json
import threading
import time
import unicodedata
import zlib
from collections import deque

from fastapi import Depends, HTTPException, Query

from .accounts import PUBLIC_NAME, require_trainee
from .app import instructor, require_row, station, user
from .db import dump, uid
from .lap_rules import get_rules, judge
from .models import IncidentBatch, KeepQuick, QueueEntry, RunCreate, SessionTemplate
from .race import propose_contact, stage_of, update_scenario

COUNTDOWN_S = 5
CONTACT_FRESH_S = 5
HISTORY_S = 900  # ile sekund historii dystansu trzymać do liczenia różnic


# ---------------------------------------------------------------- pozycje na żywo

class RaceTracker:
    """Dystans wyścigu każdego uczestnika w czasie (z sygnału życia, ok. 1 raz/s) → pozycje i różnice.

    Dystans liczy się od pierwszego przejazdu przez linię po sygnale startu, osobno dla każdego
    kierowcy: w wyścigu wirtualnym kierowca jest w chwili sygnału w środku okrążenia (rozgrzewki),
    a na serwerze stoi na polu startowym za linią. Okrążenia rozgrzewki się nie liczą.
    Różnica do lidera = ile sekund wcześniej lider był w miejscu, w którym kierowca jest teraz.
    Dostęp z wielu wątków (sygnały życia stanowisk i lista sesji w panelu) chroni blokada.
    """

    STALE_S = 3600

    def __init__(self):
        self.lock = threading.Lock()
        self.riders = {}

    def record(self, attempt_id, lap, progress, now=None):
        """Kolejny odczyt pozycji na torze (lap – licznik gry, progress 0..1).

        Dystans narasta o przyrost pozycji (przewinięcie przez linię = +1), więc nie zależy od licznika
        okrążeń gry ani od okrążeń rozgrzewki. Skok, którego auto nie mogło przejechać w sekundę
        (teleport na pola startowe, nowa sesja, powrót do boksu), zeruje kierowcę do następnej linii.
        """
        now = time.time() if now is None else now
        progress = min(1.0, max(0.0, float(progress)))
        with self.lock:
            rider = self.riders.get(attempt_id)
            if rider is None:
                rider = self.riders[attempt_id] = {"progress": progress, "distance": None, "seen": now,
                                                   "history": deque(maxlen=HISTORY_S * 2)}
            else:
                previous = rider["progress"]
                wrapped = previous > .9 and progress < .1
                delta = progress - previous + (1 if wrapped else 0)
                # Najszybsze auto przejeżdża kilka procent okrążenia na sekundę; przy przerwie w sygnale
                # (np. chwilowy brak sieci) limit rośnie z czasem.
                limit = .2 * max(1.0, now - rider["seen"])
                if not wrapped and (delta < -.05 or delta > limit):
                    rider["distance"] = None
                    rider["history"].clear()
                elif rider["distance"] is None:
                    if wrapped:
                        rider["distance"] = progress   # pierwszy przejazd przez linię po sygnale
                else:
                    rider["distance"] += delta
                rider["progress"], rider["seen"] = progress, now
            if rider["distance"] is not None:
                history = rider["history"]
                # Historia rośnie monotonicznie (cofnięcie o kilka metrów nie psuje wyszukiwania).
                history.append((now, max(rider["distance"], history[-1][1] if history else 0.0)))
            # Uczestnicy dawno zakończonych sesji nie zostają w pamięci.
            for key in [k for k, r in self.riders.items() if now - r["seen"] > self.STALE_S]:
                del self.riders[key]

    def _time_at(self, history, distance):
        if not history or history[-1][1] < distance:
            return None
        distances = [d for _, d in history]
        i = bisect.bisect_left(distances, distance)
        if i == 0:
            return history[0][0]
        (t0, d0), (t1, d1) = history[i - 1], history[i]
        return t0 if d1 == d0 else t0 + (t1 - t0) * (distance - d0) / (d1 - d0)

    def time_at(self, attempt_id, distance):
        """Chwila, w której uczestnik osiągnął dany dystans wyścigu (interpolacja), albo None."""
        with self.lock:
            rider = self.riders.get(attempt_id)
            return self._time_at(list(rider["history"]) if rider else [], distance)

    def standings(self, entries):
        """entries: [{attempt_id, name, ...}] → posortowane z position, distance, gap_s."""
        with self.lock:
            snapshot = {e["attempt_id"]: list(self.riders[e["attempt_id"]]["history"]) if e["attempt_id"] in self.riders else []
                        for e in entries}
        rows = []
        for entry in entries:
            history = snapshot[entry["attempt_id"]]
            rows.append({**entry, "distance": history[-1][1] if history else 0.0, "seen": history[-1][0] if history else None})
        rows.sort(key=lambda r: -r["distance"])
        leader = rows[0] if rows else None
        for position, row in enumerate(rows, 1):
            row["position"] = position
            row["gap_s"] = None
            if leader and row is not leader and row["seen"]:
                passed = self._time_at(snapshot[leader["attempt_id"]], row["distance"])
                if passed is not None:
                    row["gap_s"] = round(max(0.0, row["seen"] - passed), 1)
            row["distance"] = round(row["distance"], 3)
        return rows

    def interval(self, ahead_id, attempt_id):
        """Ile sekund wcześniej auto z przodu było w miejscu, w którym jest teraz ten kierowca; None = nie wiadomo."""
        with self.lock:
            own, ahead = ((self.riders.get(i) or {}).get("history") for i in (attempt_id, ahead_id))
            if not own or not ahead:
                return None
            passed = self._time_at(list(ahead), own[-1][1])
            return None if passed is None else round(max(0.0, own[-1][0] - passed), 1)


def race_started(scenario):
    return bool(scenario.get("race_laps")) and (not scenario.get("grid_start") or bool(scenario.get("race_started_at")))


def record_race_progress(app, db, station_id, telemetry):
    """Wywoływane z sygnału życia stanowiska: zapis pozycji dla trwającego wyścigu."""
    if not telemetry or telemetry.get("progress") is None:
        return
    row = db.one("SELECT a.id,r.scenario FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.station_id=? AND a.status='running' "
                 "AND json_extract(r.scenario,'$.race_laps') IS NOT NULL ORDER BY a.created DESC LIMIT 1", (station_id,))
    if not row or not race_started(json.loads(row["scenario"])):
        return
    app.state.race_tracker.record(row["id"], telemetry.get("lap", 0) or 0, telemetry["progress"])


def live_standings(app, db, run_id):
    from .coaching import classification
    run = require_row(db, "runs", run_id)
    scenario = json.loads(run["scenario"])
    laps = {r["attempt_id"]: r for r in classification(db, run_id, scenario.get("race_laps"))}
    entries = [{"attempt_id": a["id"], "name": a["name"], "station": a["station"],
                "laps": laps.get(a["id"], {}).get("laps", 0), "best_ms": laps.get(a["id"], {}).get("best_ms"),
                "finished": laps.get(a["id"], {}).get("finished", False), "penalty_s": laps.get(a["id"], {}).get("penalty_s", 0)}
               for a in db.all(f"SELECT a.id,{PUBLIC_NAME} AS name,s.name AS station FROM attempts a JOIN users u ON u.id=a.trainee_id "
                               "JOIN stations s ON s.id=a.station_id WHERE a.run_id=?", (run_id,))]
    rows = app.state.race_tracker.standings(entries)
    # Ukończone okrążenia są pewniejsze niż odczyt dystansu – kolejność najpierw po okrążeniach. Na mecie liczy się
    # czas: po niej każdy jedzie jeszcze chwilę, więc dystans mógłby zamienić kolejność.
    rows.sort(key=lambda r: (not r["finished"], laps[r["attempt_id"]]["position"] if r["finished"] else 0, -r["laps"], -r["distance"]))
    for position, row in enumerate(rows, 1):
        row["position"] = position
        if row["finished"]:
            gap = laps[row["attempt_id"]]["gap_ms"]
            row["gap_s"] = round(gap / 1000, 1) if gap and position > 1 else None
        ahead = rows[position - 2] if position > 1 else None
        if not ahead:
            row["interval_s"] = None
        elif row["finished"] and ahead["finished"]:
            row["interval_s"] = round((laps[row["attempt_id"]]["total_ms"] - laps[ahead["attempt_id"]]["total_ms"]) / 1000, 1)
        else:
            row["interval_s"] = app.state.race_tracker.interval(ahead["attempt_id"], row["attempt_id"])
    return rows


# ---------------------------------------------------------------- powtórka sesji

def replay(db, run_id, hz=2.0, only=None):
    """Pozycje wszystkich uczestników na wspólnej osi czasu (sekundy od początku sesji).

    Czas ścienny próbki = czas przyjęcia pierwszej porcji telemetrii − czas ostatniej próbki tej porcji + t.
    Porcje są wysyłane co ok. sekundę, więc wyrównanie między stanowiskami ma dokładność ~1 s.
    """
    attempts = db.all(f"SELECT a.id,{PUBLIC_NAME} AS name,s.name AS station FROM attempts a JOIN users u ON u.id=a.trainee_id "
                      "JOIN stations s ON s.id=a.station_id WHERE a.run_id=? ORDER BY a.created", (run_id,))
    if only is not None:
        attempts = [a for a in attempts if a["id"] in only]
    tracks, starts, offsets = [], [], {}
    for attempt in attempts:
        chunks = db.all("SELECT data,created FROM telemetry_chunks WHERE attempt_id=? ORDER BY first_seq", (attempt["id"],))
        if not chunks:
            continue
        first = json.loads(zlib.decompress(chunks[0]["data"]))
        offset = chunks[0]["created"] - first[-1]["t"]
        offsets[attempt["id"]] = offset
        step, last, points = 1.0 / hz, None, []
        for chunk in chunks:
            for sample in json.loads(zlib.decompress(chunk["data"])):
                if last is None or sample["t"] - last >= step:
                    points.append([round(offset + sample["t"], 2), round(sample["x"], 1), round(sample["z"], 1),
                                   sample["lap"], round(sample["progress"], 4), round(sample["speed"])])
                    last = sample["t"]
        starts.append(points[0][0])
        tracks.append({"attempt_id": attempt["id"], "name": attempt["name"], "station": attempt["station"], "points": points})
    if not tracks:
        return {"duration": 0, "tracks": [], "incidents": []}
    origin = min(starts)
    for track in tracks:
        for point in track["points"]:
            point[0] = round(point[0] - origin, 2)
    incidents = []
    for track in tracks:
        # t incydentu jest na tym samym zegarze co próbki telemetrii tego stanowiska.
        for inc in db.all("SELECT kind,lap_no,progress,x,z,speed,other,t FROM incidents WHERE attempt_id=? ORDER BY t",
                          (track["attempt_id"],)):
            incidents.append({**inc, "name": track["name"], "at": round(offsets[track["attempt_id"]] + inc["t"] - origin, 1)})
    duration = max(t["points"][-1][0] for t in tracks)
    return {"duration": duration, "tracks": tracks, "incidents": incidents}


def current_version(db, exercise_id):
    """Aktualna wersja scenariusza z kolejki: po edycji z nową rewizją kolejka jedzie nową wersją."""
    exercise = require_row(db, "exercises", exercise_id)
    seen = set()
    while exercise["archived"] and exercise["successor_id"] and exercise["id"] not in seen:
        seen.add(exercise["id"])
        exercise = require_row(db, "exercises", exercise["successor_id"])
    if exercise["archived"]:
        raise HTTPException(409, f"Scenariusz „{exercise['title']}” z kolejki jest w archiwum; usuń wpis z kolejki "
                                 "albo przywróć scenariusz")
    return exercise


def rival_by_name(db, attempt, name):
    """Uczestnik o nazwie podanej przez grę. Gra gubi czasem polskie znaki, więc porównujemy same litery łacińskie i cyfry."""
    plain = lambda text: "".join(c for c in unicodedata.normalize("NFKD", text.casefold().replace("ł", "l")) if c.isascii() and c.isalnum())  # noqa: E731
    found = [r for r in db.all(f"SELECT a.id,{PUBLIC_NAME} AS name FROM attempts a JOIN users u ON u.id=a.trainee_id WHERE a.run_id=? AND a.id!=?",
                               (attempt["run_id"], attempt["id"])) if plain(r["name"]) == plain(name)]
    return (found[0]["id"], found[0]["name"]) if len(found) == 1 else None


def nearest_rival(db, attempt, x, z, radius=25.0):
    """(próba, nazwa) najbliższego kierowcy w chwili kontaktu: ostatnia pozycja z sygnału życia innych stanowisk tej sesji."""
    best, found = radius, (None, "")
    for row in db.all(f"SELECT a.id,{PUBLIC_NAME} AS name,s.state,s.last_seen FROM attempts a JOIN users u ON u.id=a.trainee_id "
                      "JOIN stations s ON s.id=a.station_id WHERE a.run_id=? AND a.id!=? AND a.status='running'",
                      (attempt["run_id"], attempt["id"])):
        live = json.loads(row["state"] or "{}").get("telemetry") or {}
        if live.get("x") is None or live.get("z") is None or not row["last_seen"] or time.time() - row["last_seen"] > 5:
            continue
        distance = ((live["x"] - x) ** 2 + (live["z"] - z) ** 2) ** .5
        if distance < best:
            best, found = distance, (row["id"], row["name"])
    return found


def register_extras(app, db):
    app.state.race_tracker = RaceTracker()

    # ------------------------------------------------------------ szablony sesji
    @app.get("/api/session-templates")
    def templates(actor=Depends(instructor)):
        rows = db.all("SELECT * FROM session_templates ORDER BY name")
        return [{"id": r["id"], "name": r["name"], **json.loads(r["body"])} for r in rows]

    @app.post("/api/session-templates", status_code=201)
    def save_template(body: SessionTemplate, actor=Depends(instructor)):
        for p in body.participants:
            require_row(db, "stations", p.station_id)
            if not db.one("SELECT user_id FROM trainees WHERE user_id=?", (p.trainee_id,)):
                raise HTTPException(404, "Nie znaleziono kursanta")
        existing = db.one("SELECT id FROM session_templates WHERE name=?", (body.name,))
        row_id = existing["id"] if existing else uid()
        data = body.model_dump(exclude={"name"})
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO session_templates VALUES (?,?,?,?)", (row_id, body.name, dump(data), time.time()))
            db.audit(actor["id"], "template.save", row_id, {"name": body.name}, c)
        return {"id": row_id, "replaced": bool(existing)}

    @app.delete("/api/session-templates/{template_id}")
    def delete_template(template_id: str, actor=Depends(instructor)):
        require_row(db, "session_templates", template_id)
        with db.transaction() as c:
            c.execute("DELETE FROM session_templates WHERE id=?", (template_id,))
        return {"ok": True}

    # ------------------------------------------------------------ kolejka stanowiska
    def queue_of(station_id):
        return db.all("SELECT q.id,q.trainee_id,u.name AS trainee_name,q.exercise_id,COALESCE(e.title,'') AS exercise_title,q.created "
                      "FROM station_queue q JOIN users u ON u.id=q.trainee_id JOIN exercises e ON e.id=q.exercise_id "
                      "WHERE q.station_id=? ORDER BY q.created", (station_id,))

    app.state.queue_of = queue_of

    @app.post("/api/stations/{station_id}/queue", status_code=201)
    def enqueue_trainee(station_id: str, body: QueueEntry, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        exercise = require_row(db, "exercises", body.exercise_id)
        if exercise["archived"] or exercise["kind"] != "scenario":
            raise HTTPException(409, "Do kolejki można dodać tylko aktualny scenariusz")
        require_trainee(db, body.trainee_id)
        row_id = uid()
        with db.transaction() as c:
            c.execute("INSERT INTO station_queue VALUES (?,?,?,?,?)", (row_id, station_id, body.trainee_id, body.exercise_id, time.time()))
        return {"id": row_id, "queue": queue_of(station_id)}

    @app.delete("/api/queue/{entry_id}")
    def dequeue(entry_id: str, actor=Depends(instructor)):
        require_row(db, "station_queue", entry_id)
        with db.transaction() as c:
            c.execute("DELETE FROM station_queue WHERE id=?", (entry_id,))
        return {"ok": True}

    @app.post("/api/stations/{station_id}/queue/next", status_code=201)
    def next_in_queue(station_id: str, actor=Depends(instructor)):
        """Jedno kliknięcie: przygotowanie sesji pierwszej osoby z kolejki i automatyczny start po gotowości."""
        queue = queue_of(station_id)
        if not queue:
            raise HTTPException(409, "Kolejka stanowiska jest pusta")
        entry = queue[0]
        exercise = current_version(db, entry["exercise_id"])
        body = RunCreate(exercise_id=exercise["id"], mode="individual",
                         participants=[{"trainee_id": entry["trainee_id"], "station_id": station_id}])
        result = app.state.prepare_run(body, exercise, actor, auto_start=True)
        with db.transaction() as c:
            c.execute("DELETE FROM station_queue WHERE id=?", (entry["id"],))
            db.audit(actor["id"], "queue.next", station_id, {"run_id": result["id"], "trainee_id": entry["trainee_id"]}, c)
        return {**result, "trainee_name": entry["trainee_name"]}

    # ------------------------------------------------------------ szybki przejazd → scenariusz
    @app.post("/api/exercises/{exercise_id}/keep")
    def keep_quick(exercise_id: str, body: KeepQuick, actor=Depends(instructor)):
        row = require_row(db, "exercises", exercise_id)
        if row["kind"] != "quick":
            raise HTTPException(409, "To już jest zapisany scenariusz")
        with db.transaction() as c:
            c.execute("UPDATE exercises SET kind='scenario',title=?,archived=0 WHERE id=?", (body.title, exercise_id))
            db.audit(actor["id"], "exercise.keep", exercise_id, body.model_dump(), c)
        return {"id": exercise_id}

    # ------------------------------------------------------------ incydenty
    @app.post("/api/agent/attempts/{attempt_id}/incidents")
    def add_incidents(attempt_id: str, body: IncidentBatch, source=Depends(station)):
        record = require_row(db, "attempts", attempt_id)
        if record["station_id"] != source["id"]:
            raise HTTPException(403, "Próba należy do innego stanowiska")
        rules = get_rules(db)
        scenario = json.loads(require_row(db, "runs", record["run_id"])["scenario"])
        with db.transaction() as c:
            for inc in body.incidents:
                rival = None
                if inc.kind == "contact_car":
                    rival = rival_by_name(db, record, inc.other) if inc.other else None
                    # Pozycje są aktualne tylko teraz: kontakt z kolejki offline wskazałby przypadkową osobę.
                    if not rival and not inc.other and (inc.at is None or abs(time.time() - inc.at) < CONTACT_FRESH_S):
                        rival = nearest_rival(db, record, inc.x, inc.z)
                    if rival:
                        inc.other = rival[1]
                # Ponowna wysyłka tej samej porcji z kolejki offline nie duplikuje incydentu.
                if c.execute("SELECT 1 FROM incidents WHERE attempt_id=? AND kind=? AND t=?", (attempt_id, inc.kind, inc.t)).fetchone():
                    continue
                c.execute("INSERT INTO incidents VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (uid(), attempt_id, inc.kind, inc.lap_no, inc.progress, inc.x, inc.z, inc.speed, inc.other, inc.t, time.time()))
                if inc.kind == "contact_car" and inc.race_lap and scenario.get("race_laps") and not scenario.get("virtual_race"):
                    propose_contact(c, record, inc.at or time.time(), inc.race_lap, inc.progress, rival[0] if rival else None)
            # Kontakt potwierdzony tuż po mecie dotyczy okrążenia, które centrala mogła już ocenić.
            for lap_no in {inc.lap_no for inc in body.incidents if inc.kind != "offtrack"}:
                judge(c, rules, "attempt_id=? AND lap_no=?", (attempt_id, lap_no))
        return {"ok": True}

    @app.get("/api/attempts/{attempt_id}/incidents")
    def attempt_incidents(attempt_id: str, current=Depends(user)):
        from .training import can_read_attempt
        can_read_attempt(db, attempt_id, current, whole=True)
        rows = db.all("SELECT kind,lap_no,progress,x,z,speed,other,t FROM incidents WHERE attempt_id=? ORDER BY t", (attempt_id,))
        # Numer okrążenia w telemetrii: po pit stopie gra liczy od nowa, więc różni się od kolejnego numeru na stanowisku.
        known = {r["lap_no"]: r["lap"] for r in db.all("SELECT lap_no,lap FROM laps WHERE attempt_id=?", (attempt_id,))}
        for row in rows:
            row["lap"] = known.get(row["lap_no"], max(known.values(), default=row["lap_no"] - 2) + 1)
        return rows

    app.state.attempt_handlers = {**getattr(app.state, "attempt_handlers", {}), "incidents": attempt_incidents}

    # ------------------------------------------------------------ powtórka
    @app.get("/api/runs/{run_id}/replay")
    def run_replay(run_id: str, hz: float = Query(2.0, ge=0.2, le=10), actor=Depends(user)):
        """Instruktor widzi każdą sesję, kursant tylko swoją. Pozostałych kierowców pokazujemy mu wtedy, gdy widział ich też
        na minimapie w trakcie jazdy."""
        run = require_row(db, "runs", run_id)
        if actor["role"] == "instructor":
            return replay(db, run_id, hz)
        own = {a["id"] for a in db.all("SELECT id FROM attempts WHERE run_id=? AND trainee_id=?", (run_id, actor["id"]))}
        if not own:
            raise HTTPException(403, "Powtórkę sesji zobaczą jej uczestnicy")
        from .routes import shared_session
        scenario = json.loads(run["scenario"])
        together = shared_session(scenario) and scenario.get("show_rivals", True)
        return replay(db, run_id, hz, None if together else own)

    # ------------------------------------------------------------ wyścig na sygnał
    @app.post("/api/runs/{run_id}/race/start")
    def race_start(run_id: str, actor=Depends(instructor)):
        run = require_row(db, "runs", run_id)
        scenario = json.loads(run["scenario"])
        if run["status"] != "running":
            raise HTTPException(409, "Start wyścigu wymaga trwającej sesji (wszyscy w grze)")
        if not scenario.get("race_laps") or not scenario.get("grid_start"):
            raise HTTPException(409, "Ta sesja nie jest wyścigiem ze startem na sygnał")
        if scenario.get("race_started_at"):
            raise HTTPException(409, "Wyścig już wystartował")
        if scenario.get("qualify_min") and stage_of(scenario) == "practice":
            raise HTTPException(409, "Najpierw rozpocznij kwalifikacje")
        countdown = COUNTDOWN_S
        if scenario.get("connection"):
            # Wspólny serwer: przejście z rozgrzewki do sesji wyścigu – AC ustawia auta na polach i zapala światła.
            try:
                app.state.server_manager.race_start(run_id, 2 if scenario.get("qualify_min") else 1)
            except Exception as exc:
                raise HTTPException(409, "Serwer AC nie rozpoczął wyścigu: " + str(exc))
            countdown = 0
        go_at = time.time() + countdown
        from .training import enqueue
        with db.transaction() as c:
            go_at = update_scenario(c, run_id, race_started_at=go_at)["race_started_at"]
            for p in db.all("SELECT id,station_id FROM attempts WHERE run_id=? AND status='running'", (run_id,)):
                enqueue(c, p["station_id"], "race_start", {"run_id": run_id, "attempt_id": p["id"], "go_at": go_at,
                                                           "server_time": time.time(), "countdown": countdown}, ttl=30)
            db.audit(actor["id"], "race.start", run_id, {"go_at": go_at}, c)
        return {"go_at": go_at, "countdown": countdown}
