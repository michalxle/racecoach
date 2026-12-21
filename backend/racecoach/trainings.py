"""Treningi osób na zajęciach indywidualnych: co jedzie każdy kursant i w jakiej kolejności.

Dopóki instruktor niczego nie wybierze, listę tworzą treningi z planu kursanta na dzień zajęć – liczone na bieżąco, więc zmiana
planu od razu ją zmienia. Własna lista może łączyć pozycje planu z dowolnego dnia, scenariusze i szybkie przejazdy.

Po skończonym treningu następny rusza sam po przerwie z odliczaniem. Przerwę może wstrzymać i wznowić kursant albo instruktor.
Kolejkę zatrzymuje „Zakończ jazdę” instruktora, awaria i koniec zajęć; gdy kursant sam skończy wcześniej, kolejka idzie dalej.
"""
from __future__ import annotations

import json
import time
from datetime import date

from fastapi import HTTPException
from pydantic import Field, model_validator

from .db import dump, uid
from .models import CarSettings, Conditions, Literal, Model, QuickRunCreate, RunCreate

BREAK_S = 60            # przerwa między treningami
START_WAIT_S = 90       # tyle po przerwie czekamy, aż stanowisko się zwolni
MAX_TRAININGS = 20
OPEN = ("planned", "ready", "repeat", "cut")        # statusy pozycji planu, które są jeszcze do zrobienia
# Uwagi stanowiska przy jeździe skończonej przed czasem: przez kursanta, zamknięcie gry albo „Zakończ jazdę”.
EARLY = {"", "Zakończone przez kursanta", "Gra zakończona"}
# Notatki agenta po poleceniu „zakończ jazdę”, zanim kursant wyjechał na tor. Gdy kolejka jeszcze trwa,
# polecenie wydał kursant (po instruktorze kolejka jest już zatrzymana), więc to nie awaria.
STOPPED = {"Zakończono przed wyjazdem na tor", "Sesja zatrzymana"}


class QuickTraining(Model):
    track_id: str
    car: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    conditions: Conditions = Field(default_factory=Conditions)
    duration: int = Field(default=15, ge=1, le=180)
    title: str | None = Field(default=None, max_length=150)
    car_settings: CarSettings | None = None


class Training(Model):
    """Jedno z trzech: pozycja planu kursanta, scenariusz albo szybki przejazd."""
    plan_item_id: str | None = None
    exercise_id: str | None = None
    quick: QuickTraining | None = None

    @model_validator(mode="after")
    def one_of(self):
        if sum(v is not None for v in (self.plan_item_id, self.exercise_id, self.quick)) != 1:
            raise ValueError("Wybierz trening z planu, scenariusz albo szybki przejazd")
        return self


class TrainingList(Model):
    trainings: list[Training] = Field(default_factory=list, max_length=MAX_TRAININGS)
    # Powrót do treningów z planu na dzień zajęć.
    auto: bool = False


class QueueAction(Model):
    action: Literal["start", "pause", "resume", "skip", "stop"]


# ---------------------------------------------------------------- zakończona jazda a plan

def ended_early(status, note, mode):
    """Czy jazda skończyła się przed czasem. Sesję grupową zawsze kończy instruktor albo meta, więc jest pełna."""
    return status == "completed" and mode == "individual" and note in EARLY


def settle_plan_item(c, item_id, status, early):
    """Pozycja planu po jeździe: „do oceny”, „przerwany przed czasem” albo stan sprzed jazdy. Zaliczenia jazda nie zmienia."""
    row = c.execute("SELECT status,before FROM plan_items WHERE id=?", (item_id,)).fetchone()
    if not row or row["status"] != "running":
        return
    before = row["before"] or "ready"
    after = before if status != "completed" else "done" if not early or before == "done" else "cut"
    c.execute("UPDATE plan_items SET status=?,before=NULL WHERE id=?", (after, item_id))


# ---------------------------------------------------------------- lista treningów

def class_day(row):
    return date.fromtimestamp(row["starts"]).isoformat()


def plan_day(db, trainee_id, day):
    """Treningi z planu na dany dzień, których jeszcze nie przejechano (bez sesji grupowych)."""
    marks = ",".join("?" * len(OPEN))
    return db.all("SELECT i.id FROM plan_items i JOIN plans p ON p.id=i.plan_id JOIN exercises e ON e.id=i.exercise_id WHERE p.trainee_id=? "
                  f"AND i.scheduled=? AND i.mode!='multiplayer' AND i.status IN ({marks}) AND e.archived=0 ORDER BY p.created,i.sequence", (trainee_id, day, *OPEN))


def describe(db, row):
    """Wiersz kolejki z nazwą, torem, autem i powodem, dla którego nie da się go uruchomić."""
    result = {k: row.get(k) for k in ("id", "status", "attempt_id", "plan_item_id")}
    item = db.one("SELECT title,exercise_id,scheduled,status FROM plan_items WHERE id=?", (row["plan_item_id"],)) if row.get("plan_item_id") else None
    quick = json.loads(row["quick"]) if row.get("quick") else None
    exercise_id = item["exercise_id"] if item else row.get("exercise_id")
    exercise = db.one("SELECT e.title,e.car,e.duration,e.archived,t.name AS track FROM exercises e JOIN tracks t ON t.id=e.track_id WHERE e.id=?", (exercise_id,)) if exercise_id else None
    if quick:
        track = db.one("SELECT name FROM tracks WHERE id=?", (quick["track_id"],))
        return {**result, "source": "quick", "title": quick.get("title") or "Szybki przejazd", "track": track["name"] if track else "", "car": quick["car"],
                "duration": quick["duration"], "quick": quick, "blocked": "" if track else "Tego toru nie ma już w centrali"}
    blocked = "Tego treningu nie ma już w planie" if row.get("source") == "plan" and not item else "Tego scenariusza już nie ma" if not exercise else \
        "Ten scenariusz jest w archiwum" if exercise["archived"] else "Ten trening jest pominięty w planie" if item and item["status"] == "skipped" else ""
    return {**result, "source": "plan" if row.get("source") == "plan" else "scenario", "exercise_id": exercise_id, "blocked": blocked,
            "title": item["title"] if item else exercise["title"] if exercise else "Usunięty trening", "track": exercise["track"] if exercise else "",
            "car": exercise["car"] if exercise else "", "duration": exercise["duration"] if exercise else 0,
            "scheduled": item["scheduled"] if item else None, "item_status": item["status"] if item else None}


def suggested(db, row, trainee_id):
    """Lista, gdy instruktor nic nie wybrał: plan na dzień zajęć, a bez niego scenariusz zajęć założonych w starszej wersji."""
    found = [{"id": None, "status": "waiting", "source": "plan", "plan_item_id": i["id"]} for i in plan_day(db, trainee_id, class_day(row))]
    return found or [{"id": None, "status": "waiting", "source": "scenario", "exercise_id": e} for e in json.loads(row["exercises"])[:1]]


def rows_of(db, class_id, trainee_id):
    return db.all("SELECT * FROM class_trainings WHERE class_id=? AND trainee_id=? ORDER BY position,rowid", (class_id, trainee_id))


def member(db, class_id, trainee_id):
    row = db.one("SELECT * FROM class_members WHERE class_id=? AND trainee_id=?", (class_id, trainee_id))
    if not row:
        raise HTTPException(404, "Tej osoby nie ma na liście")
    return row


def overview(db, row, person):
    """Treningi i stan kolejki jednej osoby na karcie zajęć i na ekranie stanowiska."""
    own = person["trainings_set"]
    rows = rows_of(db, row["id"], person["trainee_id"]) if own else suggested(db, row, person["trainee_id"])
    items = [describe(db, r) for r in rows]
    left = max(0, person["next_at"] - time.time()) if person["queue"] == "break" else person["left_s"] if person["queue"] == "paused" else None
    return {"auto": not own, "items": items, "state": person["queue"], "left_s": None if left is None else round(left), "note": person["queue_note"]}


def check(db, trainee_id, training, app=None):
    """Czy ten trening pasuje do tej osoby; zwraca wartości do zapisu."""
    if training.plan_item_id:
        item = db.one("SELECT i.*,p.trainee_id,e.archived FROM plan_items i JOIN plans p ON p.id=i.plan_id JOIN exercises e ON e.id=i.exercise_id WHERE i.id=?",
                      (training.plan_item_id,))
        if not item or item["trainee_id"] != trainee_id:
            raise HTTPException(422, "Tego treningu nie ma w planie tej osoby")
        if item["mode"] == "multiplayer":
            raise HTTPException(422, f"„{item['title']}” to sesja grupowa. Na zajęciach indywidualnych wybierz inny trening")
        if item["archived"]:
            raise HTTPException(409, f"„{item['title']}” korzysta ze scenariusza z archiwum. Popraw tę pozycję w planie")
        if item["status"] == "skipped":
            raise HTTPException(409, f"„{item['title']}” jest pominięty w planie. Zmień jego status, żeby go wybrać")
        return ("plan", item["id"], None, None)
    if training.exercise_id:
        from .app import usable_exercise
        if usable_exercise(db, training.exercise_id)["mode"] not in ("individual", "either"):
            raise HTTPException(422, "Ten scenariusz jest tylko do jazdy grupowej")
        return ("scenario", None, training.exercise_id, None)
    from .app import require_row
    require_row(db, "tracks", training.quick.track_id)
    return ("quick", None, None, dump(training.quick.model_dump()))


def save(c, class_id, trainee_id, values):
    """Podmienia treningi, które jeszcze czekają; przejechane i trwający zostają."""
    c.execute("DELETE FROM class_trainings WHERE class_id=? AND trainee_id=? AND status='waiting'", (class_id, trainee_id))
    start = c.execute("SELECT COALESCE(MAX(position),0) FROM class_trainings WHERE class_id=? AND trainee_id=?", (class_id, trainee_id)).fetchone()[0]
    for n, value in enumerate(values, 1):
        c.execute("INSERT INTO class_trainings(id,class_id,trainee_id,position,source,plan_item_id,exercise_id,quick,status) VALUES (?,?,?,?,?,?,?,?,'waiting')",
                  (uid(), class_id, trainee_id, start + n, *value))
    c.execute("UPDATE class_members SET trainings_set=1 WHERE class_id=? AND trainee_id=?", (class_id, trainee_id))


def fix_list(db, row, trainee_id):
    """Zapisuje podpowiedzianą listę: od startu kolejka nie zmienia się już razem z planem."""
    if member(db, row["id"], trainee_id)["trainings_set"]:
        return
    values = [(r["source"], r.get("plan_item_id"), r.get("exercise_id"), None) for r in suggested(db, row, trainee_id)]
    with db.transaction() as c:
        save(c, row["id"], trainee_id, values)


# ---------------------------------------------------------------- kolejka

def set_state(c, class_id, trainee_id, state, next_at=None, left_s=None, note=""):
    c.execute("UPDATE class_members SET queue=?,next_at=?,left_s=?,queue_note=? WHERE class_id=? AND trainee_id=?", (state, next_at, left_s, note, class_id, trainee_id))


def waiting(db, class_id, trainee_id):
    return next((r for r in rows_of(db, class_id, trainee_id) if r["status"] == "waiting"), None)


def start_next(app, db, class_id, trainee_id, actor):
    """Uruchamia pierwszy czekający trening na stanowisku tej osoby."""
    row = db.one("SELECT * FROM classes WHERE id=?", (class_id,))
    person = member(db, class_id, trainee_id)
    if row["mode"] != "individual":
        raise HTTPException(409, "Na zajęciach grupowych wszyscy jadą jedną wspólną sesję")
    if not person["station_id"]:
        raise HTTPException(409, "Najpierw przypisz tę osobę do stanowiska")
    fix_list(db, row, trainee_id)
    training = waiting(db, class_id, trainee_id)
    if not training:
        raise HTTPException(409, "Nie ma wybranego treningu. Wybierz go z planu, ze scenariuszy albo skonstruuj szybki przejazd")
    details = describe(db, training)
    if details["blocked"]:
        raise HTTPException(409, f"„{details['title']}”: {details['blocked'][0].lower() + details['blocked'][1:]}")
    who = {"trainee_id": trainee_id, "station_id": person["station_id"]}
    options = {"mode": "individual", "voice": True}
    if training["source"] == "quick":
        quick = QuickRunCreate(**json.loads(training["quick"]), **options, auto_start=True, participants=[who])
        result = app.state.quick_run(quick, actor)
    else:
        exercise = db.one("SELECT * FROM exercises WHERE id=?", (details["exercise_id"],))
        body = RunCreate(exercise_id=exercise["id"], **options, participants=[{**who, "plan_item_id": training["plan_item_id"]}])
        result = app.state.prepare_run(body, exercise, actor, auto_start=True)
    with db.transaction() as c:
        c.execute("UPDATE class_trainings SET status='running',attempt_id=? WHERE id=?", (result["attempts"][0], training["id"]))
        set_state(c, class_id, trainee_id, "running")
    return result


def attach(c, attempt_id, trainee_id, plan_item_id):
    """Każda jazda uruchomiona poza kolejką: trening z listy liczy się jako przejechany, a inna jazda wstrzymuje odliczanie."""
    for m in c.execute("SELECT m.class_id,m.queue FROM class_members m JOIN classes k ON k.id=m.class_id WHERE m.trainee_id=? AND k.status='planned' "
                       "AND k.mode='individual' AND m.trainings_set=1 AND m.queue IN ('idle','break','paused','stopped') AND ABS(k.starts-?)<86400",
                       (trainee_id, time.time())).fetchall():
        row = c.execute("SELECT id FROM class_trainings WHERE class_id=? AND trainee_id=? AND status='waiting' AND plan_item_id=? ORDER BY position LIMIT 1",
                        (m["class_id"], trainee_id, plan_item_id)).fetchone() if plan_item_id else None
        if row:
            c.execute("UPDATE class_trainings SET status='running',attempt_id=? WHERE id=?", (attempt_id, row["id"]))
            set_state(c, m["class_id"], trainee_id, "running")
        elif m["queue"] == "break":
            set_state(c, m["class_id"], trainee_id, "paused", left_s=BREAK_S)


def finished(c, attempt_id, status, early, note=""):
    """Koniec jazdy z kolejki: przerwa przed następnym treningiem albo zatrzymanie po awarii."""
    if status != "completed" and note in STOPPED:
        status, early = "completed", True
    row = c.execute("SELECT * FROM class_trainings WHERE attempt_id=? AND status='running'", (attempt_id,)).fetchone()
    if not row:
        return
    c.execute("UPDATE class_trainings SET status=? WHERE id=?", ("failed" if status != "completed" else "cut" if early else "done", row["id"]))
    where = (row["class_id"], row["trainee_id"])
    state = c.execute("SELECT queue FROM class_members WHERE class_id=? AND trainee_id=?", where).fetchone()
    if not state or state["queue"] != "running":
        return                      # kolejkę zatrzymał już instruktor
    more = c.execute("SELECT 1 FROM class_trainings WHERE class_id=? AND trainee_id=? AND status='waiting' LIMIT 1", where).fetchone()
    if status != "completed":
        set_state(c, *where, "stopped", note="Jazda została przerwana. Sprawdź stanowisko i uruchom kolejkę ponownie")
    elif more:
        set_state(c, *where, "break", next_at=time.time() + BREAK_S)
    else:
        set_state(c, *where, "idle")


def stop_for_run(c, run_id):
    """Instruktor zakończył jazdę: następny trening nie rusza sam."""
    for row in c.execute("SELECT t.class_id,t.trainee_id FROM class_trainings t JOIN attempts a ON a.id=t.attempt_id WHERE a.run_id=? AND t.status='running'",
                         (run_id,)).fetchall():
        set_state(c, row["class_id"], row["trainee_id"], "stopped", note="Jazdę zakończył instruktor")


def control(app, db, class_id, trainee_id, action, actor):
    person = member(db, class_id, trainee_id)
    state = person["queue"]
    if action == "start":
        if state == "running":
            raise HTTPException(409, "Trening tej osoby już trwa")
        return start_next(app, db, class_id, trainee_id, actor)
    if action == "skip":
        training = waiting(db, class_id, trainee_id)
        if not training:
            raise HTTPException(409, "W kolejce nie ma czekającego treningu")
        with db.transaction() as c:
            c.execute("UPDATE class_trainings SET status='skipped' WHERE id=?", (training["id"],))
            if state in ("break", "paused") and not c.execute("SELECT 1 FROM class_trainings WHERE class_id=? AND trainee_id=? AND status='waiting' LIMIT 1",
                                                              (class_id, trainee_id)).fetchone():
                set_state(c, class_id, trainee_id, "idle")
        return {"ok": True}
    allowed = {"pause": ("break",), "resume": ("paused",), "stop": ("break", "paused", "running")}[action]
    if state not in allowed:
        raise HTTPException(409, {"pause": "Odliczanie już nie trwa", "resume": "Kolejka nie jest wstrzymana", "stop": "Kolejka nie jest uruchomiona"}[action])
    with db.transaction() as c:
        if action == "pause":
            set_state(c, class_id, trainee_id, "paused", left_s=max(5, person["next_at"] - time.time()))
        elif action == "resume":
            set_state(c, class_id, trainee_id, "break", next_at=time.time() + (person["left_s"] or BREAK_S))
        else:
            set_state(c, class_id, trainee_id, "stopped", note="Kolejkę zatrzymał instruktor")
    return {"ok": True}


def tick(app, db):
    """Co sekundę: koniec przerwy uruchamia następny trening. Zajęte jeszcze stanowisko dostaje chwilę na zamknięcie gry."""
    for m in db.all("SELECT m.class_id,m.trainee_id,m.next_at FROM class_members m JOIN classes k ON k.id=m.class_id WHERE m.queue='break' "
                    "AND m.next_at<=? AND k.status='planned'", (time.time(),)):
        try:
            start_next(app, db, m["class_id"], m["trainee_id"], {"id": "queue", "role": "instructor"})
        except HTTPException as exc:
            if time.time() - m["next_at"] > START_WAIT_S:
                with db.transaction() as c:
                    set_state(c, m["class_id"], m["trainee_id"], "stopped", note=str(exc.detail)[:300])


def current_class(db, trainee_id):
    """Dzisiejsze zajęcia indywidualne, na których kursant ma stanowisko i trwa poczekalnia albo kolejka."""
    return db.one("SELECT k.* FROM class_members m JOIN classes k ON k.id=m.class_id WHERE m.trainee_id=? AND k.status='planned' AND k.mode='individual' "
                  "AND m.station_id IS NOT NULL AND (k.room=1 OR m.queue!='idle') AND ABS(k.starts-?)<86400 ORDER BY m.queue='idle',k.starts LIMIT 1",
                  (trainee_id, time.time()))


def mine(db, trainee_id):
    row = current_class(db, trainee_id)
    if not row:
        return None
    return {"class_id": row["id"], "title": row["title"], **overview(db, row, member(db, row["id"], trainee_id))}
