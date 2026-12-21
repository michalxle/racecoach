"""Zajęcia w kalendarzu: lista kursantów, zapisy z listą rezerwową i poczekalnia na stanowiskach.

Miejsca liczą się z kolejności zapisania: pierwsze ``capacity`` osób ma miejsce, reszta jest na liście rezerwowej i awansuje sama,
gdy ktoś się wypisze albo instruktor zwiększy limit. W otwartej poczekalni stanowisko pokazuje nick przypisanej osoby i przyjmuje
tylko jej hasło (``seat``; ekran: station_screen.py).
"""
from __future__ import annotations

import json
import time

from fastapi import Depends, HTTPException
from pydantic import Field, ValidationError, model_validator

from .accounts import ACTIVE_ATTEMPT, SCREEN_NAME, require_trainee
from .app import instructor, require_row, usable_exercise, user
from .db import dump, uid
from .models import Literal, Model, RunCreate
from .station_session import current as signed_in, leave
from .trainings import MAX_TRAININGS, QueueAction, Training, TrainingList, check as check_training, control, overview, save as save_trainings, start_next

ROOM_AFTER_S = 2 * 3600     # tyle po końcu zajęć zapomniana poczekalnia przestaje blokować stanowiska
KEEP_S = 60 * 86400         # tak stare zajęcia znikają z listy w panelu


class ClassIn(Model):
    title: str = Field(min_length=2, max_length=150)
    mode: Literal["individual", "multiplayer"] = "individual"
    starts: float = Field(gt=0)
    duration: int = Field(default=60, ge=10, le=720)
    # Scenariusze wspólnej jazdy. Na zajęciach indywidualnych każdy ma własne treningi, więc lista może być pusta.
    exercise_ids: list[str] = Field(default_factory=list, max_length=20)
    capacity: int = Field(default=4, ge=1, le=100)
    open_signup: bool = False
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def group_needs_scenario(self):
        if self.mode == "multiplayer" and not self.exercise_ids:
            raise ValueError("Wybierz scenariusz wspólnej jazdy")
        return self


class ClassCreate(ClassIn):
    trainee_ids: list[str] = Field(default_factory=list, max_length=100)
    # Treningi osób wybrane przy tworzeniu; kto nie ma tu wpisu, jedzie według planu na dzień zajęć.
    trainings: dict[str, list[Training]] = Field(default_factory=dict)


class GroupIn(Model):
    """Szybkie posadzenie czekającej grupy: kto gdzie siada, bez planowania zajęć. Scenariusz można wybrać dopiero przy starcie."""
    mode: Literal["individual", "multiplayer"] = "individual"
    seats: list["SeatIn"] = Field(min_length=1, max_length=100)
    trainings: dict[str, list[Training]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def everyone_once(self):
        if any(not s.station_id for s in self.seats):
            raise ValueError("Wybierz stanowisko dla każdej osoby")
        if len({s.trainee_id for s in self.seats}) != len(self.seats) or len({s.station_id for s in self.seats}) != len(self.seats):
            raise ValueError("Ta sama osoba albo to samo stanowisko jest wybrane dwa razy")
        return self


class MemberIn(Model):
    trainee_id: str


class SeatIn(Model):
    trainee_id: str
    station_id: str | None = None


class RoomIn(Model):
    open: bool


class ClassStart(Model):
    # Puste na zajęciach indywidualnych: każdy zaczyna swój pierwszy trening.
    exercise_id: str | None = None
    race_laps: int | None = Field(default=None, ge=1, le=200)
    qualify_min: int | None = Field(default=None, ge=2, le=60)
    required_stop: bool = False


def seat(db, station_id):
    """Na kogo czeka stanowisko w otwartej poczekalni albo None."""
    return db.one(f"SELECT m.trainee_id,u.email,{SCREEN_NAME} AS nickname,c.id AS class_id,c.title,c.starts FROM class_members m "
                  "JOIN classes c ON c.id=m.class_id JOIN users u ON u.id=m.trainee_id WHERE m.station_id=? AND c.room=1 "
                  "AND c.status='planned' AND c.starts+c.duration*60+?>? ORDER BY c.starts LIMIT 1", (station_id, ROOM_AFTER_S, time.time()))


def members(db, class_id, capacity):
    rows = db.all(f"SELECT m.trainee_id,u.name,{SCREEN_NAME} AS nickname,m.station_id,s.name AS station_name,m.self_signed FROM class_members m "
                  "JOIN users u ON u.id=m.trainee_id LEFT JOIN stations s ON s.id=m.station_id WHERE m.class_id=? ORDER BY m.created,m.rowid", (class_id,))
    for place, row in enumerate(rows):
        row["self_signed"] = bool(row["self_signed"])
        row["reserve"] = max(0, place - capacity + 1)
        session = signed_in(db, row["station_id"]) if row["station_id"] else None
        row["present"] = bool(session) and session["trainee_id"] == row["trainee_id"]
    return rows


def register_classes(app, db):
    def release(station_id, trainee_id):
        """Miejsce się zwalnia, więc ta osoba zostaje wylogowana. Trwającej jazdy nie przerywamy."""
        session = signed_in(db, station_id) if station_id else None
        if session and session["trainee_id"] == trainee_id and not riding(station_id):
            leave(db, station_id, "class")

    def riding(station_id):
        return db.one(f"SELECT 1 FROM attempts WHERE station_id=? AND {ACTIVE_ATTEMPT}", (station_id,))

    def settle(c, class_id):
        """Osoba z listy rezerwowej nie zajmuje stanowiska (np. po zmniejszeniu limitu)."""
        c.execute("UPDATE class_members SET station_id=NULL WHERE class_id=? AND rowid NOT IN (SELECT rowid FROM class_members "
                  "WHERE class_id=? ORDER BY created,rowid LIMIT (SELECT capacity FROM classes WHERE id=?))", (class_id, class_id, class_id))

    def describe(row):
        row["exercises"] = [e for i in json.loads(row.pop("exercises"))
                            if (e := db.one("SELECT id,title,archived FROM exercises WHERE id=?", (i,)))]
        row["open_signup"], row["room"] = bool(row["open_signup"]), bool(row["room"])
        return row

    def with_trainings(row):
        people = members(db, row["id"], row["capacity"])
        if row["mode"] == "individual" and row["status"] == "planned":
            own = {m["trainee_id"]: m for m in db.all("SELECT * FROM class_members WHERE class_id=?", (row["id"],))}
            for m in people:
                m["training"] = overview(db, row, own[m["trainee_id"]])
        return people

    def checked(body, people):
        """Treningi podane przy tworzeniu, sprawdzone przed zapisem: {kursant: wartości}."""
        if body.trainings and body.mode != "individual":
            raise HTTPException(422, "Osobne treningi są tylko na zajęciach indywidualnych")
        if not set(body.trainings) <= set(people):
            raise HTTPException(422, "Trening wybrano dla osoby, której nie ma na liście")
        if any(len(t) > MAX_TRAININGS for t in body.trainings.values()):
            raise HTTPException(422, f"W kolejce jednej osoby zmieści się {MAX_TRAININGS} treningów")
        return {who: [check_training(db, who, t) for t in chosen] for who, chosen in body.trainings.items()}

    def planned(class_id):
        row = require_row(db, "classes", class_id)
        if row["status"] != "planned":
            raise HTTPException(409, "Te zajęcia są zakończone albo odwołane")
        return row

    def check(body):
        for exercise_id in body.exercise_ids:
            if usable_exercise(db, exercise_id)["mode"] not in (body.mode, "either"):
                raise HTTPException(422, "Wybrany scenariusz nie obsługuje tego trybu zajęć")

    def add(c, class_id, trainee_id, self_signed=0):
        if c.execute("SELECT 1 FROM class_members WHERE class_id=? AND trainee_id=?", (class_id, trainee_id)).fetchone():
            raise HTTPException(409, "Ta osoba jest już na liście")
        c.execute("INSERT INTO class_members(class_id,trainee_id,self_signed,created) VALUES (?,?,?,?)", (class_id, trainee_id, self_signed, time.time()))

    # ------------------------------------------------------------ instruktor
    @app.get("/api/classes")
    def classes(actor=Depends(instructor)):
        rows = db.all("SELECT * FROM classes WHERE starts>? ORDER BY starts", (time.time() - KEEP_S,))
        return [{**describe(dict(r)), "members": with_trainings(r)} for r in rows]

    @app.post("/api/classes", status_code=201)
    def create(body: ClassCreate, actor=Depends(instructor)):
        check(body)
        people = list(dict.fromkeys(body.trainee_ids))
        if len(people) > body.capacity:
            raise HTTPException(422, f"Na liście jest {len(people)} osób, a limit miejsc to {body.capacity}")
        for trainee_id in people:
            require_trainee(db, trainee_id)
        chosen = checked(body, people)
        row_id = uid()
        with db.transaction() as c:
            c.execute("INSERT INTO classes(id,title,mode,starts,duration,exercises,capacity,open_signup,note,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (row_id, body.title, body.mode, body.starts, body.duration, dump(body.exercise_ids), body.capacity, int(body.open_signup),
                       body.note, time.time()))
            for trainee_id in people:
                add(c, row_id, trainee_id)
                if trainee_id in chosen:
                    save_trainings(c, row_id, trainee_id, chosen[trainee_id])
            db.audit(actor["id"], "class.create", row_id, body.model_dump(), c)
        return {"id": row_id}

    @app.put("/api/classes/{class_id}")
    def edit(class_id: str, body: ClassIn, actor=Depends(instructor)):
        planned(class_id)
        check(body)
        with db.transaction() as c:
            c.execute("UPDATE classes SET title=?,mode=?,starts=?,duration=?,exercises=?,capacity=?,open_signup=?,note=? WHERE id=?",
                      (body.title, body.mode, body.starts, body.duration, dump(body.exercise_ids), body.capacity, int(body.open_signup), body.note, class_id))
            settle(c, class_id)
            db.audit(actor["id"], "class.update", class_id, body.model_dump(), c)
        return {"ok": True}

    @app.delete("/api/classes/{class_id}")
    def remove(class_id: str, actor=Depends(instructor)):
        """Zajęcia z zapisanymi osobami najpierw się odwołuje (kursanci to zobaczą), a puste lub odwołane usuwa."""
        row = require_row(db, "classes", class_id)
        with db.transaction() as c:
            people = c.execute("SELECT 1 FROM class_members WHERE class_id=? LIMIT 1", (class_id,)).fetchone()
            cancel = bool(people) and row["status"] == "planned" and row["starts"] + row["duration"] * 60 > time.time()
            if cancel:
                c.execute("UPDATE classes SET status='cancelled',room=0 WHERE id=?", (class_id,))
            else:
                c.execute("DELETE FROM classes WHERE id=?", (class_id,))
            db.audit(actor["id"], "class.cancel" if cancel else "class.delete", class_id, conn=c)
        return {"ok": True, "cancelled": cancel}

    @app.post("/api/classes/{class_id}/members", status_code=201)
    def add_member(class_id: str, body: MemberIn, actor=Depends(instructor)):
        planned(class_id)
        require_trainee(db, body.trainee_id)
        with db.transaction() as c:
            add(c, class_id, body.trainee_id)
        return {"ok": True}

    @app.delete("/api/classes/{class_id}/members/{trainee_id}")
    def remove_member(class_id: str, trainee_id: str, actor=Depends(instructor)):
        row = require_row(db, "classes", class_id)
        left = db.one("SELECT station_id FROM class_members WHERE class_id=? AND trainee_id=?", (class_id, trainee_id))
        with db.transaction() as c:
            c.execute("DELETE FROM class_members WHERE class_id=? AND trainee_id=?", (class_id, trainee_id))
            db.audit(actor["id"], "class.member.remove", class_id, {"trainee_id": trainee_id}, c)
        if row["room"] and left:
            release(left["station_id"], trainee_id)
        return {"ok": True}

    @app.put("/api/classes/{class_id}/members/{trainee_id}/trainings")
    def set_trainings(class_id: str, trainee_id: str, body: TrainingList, actor=Depends(instructor)):
        """Treningi tej osoby w kolejności jazdy. Zmienia tylko te, które jeszcze czekają."""
        row = planned(class_id)
        if row["mode"] != "individual":
            raise HTTPException(409, "Na zajęciach grupowych wszyscy jadą jedną wspólną sesję")
        if not db.one("SELECT 1 FROM class_members WHERE class_id=? AND trainee_id=?", (class_id, trainee_id)):
            raise HTTPException(404, "Tej osoby nie ma na liście")
        values = [check_training(db, trainee_id, t) for t in body.trainings]
        with db.transaction() as c:
            if body.auto:
                if c.execute("SELECT 1 FROM class_trainings WHERE class_id=? AND trainee_id=? AND status!='waiting' LIMIT 1", (class_id, trainee_id)).fetchone():
                    raise HTTPException(409, "Ta osoba już zaczęła swoje treningi. Zmień listę ręcznie")
                c.execute("DELETE FROM class_trainings WHERE class_id=? AND trainee_id=?", (class_id, trainee_id))
                c.execute("UPDATE class_members SET trainings_set=0 WHERE class_id=? AND trainee_id=?", (class_id, trainee_id))
            else:
                save_trainings(c, class_id, trainee_id, values)
            db.audit(actor["id"], "class.trainings", class_id, {"trainee_id": trainee_id, "auto": body.auto, "count": len(values)}, c)
        return {"ok": True}

    @app.post("/api/classes/{class_id}/members/{trainee_id}/queue")
    def queue_action(class_id: str, trainee_id: str, body: QueueAction, actor=Depends(instructor)):
        planned(class_id)
        control(app, db, class_id, trainee_id, body.action, actor)
        return {"ok": True}

    def admit(seats, class_id=None):
        """Stanowiska mają czekać na te osoby: [(stanowisko, kursant)]. Najpierw sprawdzamy wszystkie, dopiero potem kogokolwiek
        wylogowujemy – nieudane otwarcie poczekalni niczego nie zmienia."""
        others = []
        for station_id, trainee_id in seats:
            station = require_row(db, "stations", station_id)
            if station["archived"]:
                raise HTTPException(409, f"{station['name']}: to stanowisko jest usunięte")
            other = seat(db, station_id)
            if other and other["class_id"] != class_id:
                raise HTTPException(409, f"{station['name']} zajmuje poczekalnia zajęć „{other['title']}”")
            session = signed_in(db, station_id)
            if session and session["trainee_id"] != trainee_id:
                if riding(station_id):
                    raise HTTPException(409, f"{station['name']}: jedzie teraz {session['trainee_name']}. Zakończ tę jazdę i spróbuj ponownie")
                others.append(station_id)
        for station_id in others:
            leave(db, station_id, "class")

    @app.put("/api/classes/{class_id}/seats")
    def set_seat(class_id: str, body: SeatIn, actor=Depends(instructor)):
        row = planned(class_id)
        person = next((m for m in members(db, class_id, row["capacity"]) if m["trainee_id"] == body.trainee_id), None)
        if not person:
            raise HTTPException(404, "Tej osoby nie ma na liście")
        if body.station_id:
            if person["reserve"]:
                raise HTTPException(409, "Ta osoba jest na liście rezerwowej")
            if row["room"]:
                admit([(body.station_id, body.trainee_id)], class_id)
            elif require_row(db, "stations", body.station_id)["archived"]:
                raise HTTPException(409, "To stanowisko jest usunięte")
        with db.transaction() as c:
            if body.station_id:
                c.execute("UPDATE class_members SET station_id=NULL WHERE class_id=? AND station_id=?", (class_id, body.station_id))
            c.execute("UPDATE class_members SET station_id=? WHERE class_id=? AND trainee_id=?", (body.station_id, class_id, body.trainee_id))
        if row["room"] and person["station_id"] != body.station_id:
            release(person["station_id"], body.trainee_id)
        return {"ok": True}

    @app.post("/api/classes/{class_id}/room")
    def room(class_id: str, body: RoomIn, actor=Depends(instructor)):
        row = planned(class_id)
        if body.open:
            seats = [m for m in members(db, class_id, row["capacity"]) if m["station_id"]]
            if not seats:
                raise HTTPException(409, "Najpierw przypisz osoby do stanowisk")
            if row["starts"] + row["duration"] * 60 + ROOM_AFTER_S < time.time():
                raise HTTPException(409, "Te zajęcia już się skończyły – zmień ich godzinę albo utwórz nowe")
            admit([(m["station_id"], m["trainee_id"]) for m in seats], class_id)
        with db.transaction() as c:
            c.execute("UPDATE classes SET room=? WHERE id=?", (int(body.open), class_id))
            db.audit(actor["id"], "class.room", class_id, {"open": body.open}, c)
        return {"ok": True}

    @app.post("/api/classes/group", status_code=201)
    def seat_group(body: GroupIn, actor=Depends(instructor)):
        """„Posadź grupę”: od razu otwarta poczekalnia dla wybranych osób."""
        for s in body.seats:
            require_trainee(db, s.trainee_id)
        chosen = checked(body, [s.trainee_id for s in body.seats])
        admit([(s.station_id, s.trainee_id) for s in body.seats])
        row_id, now = uid(), time.time()
        with db.transaction() as c:
            c.execute("INSERT INTO classes(id,title,mode,starts,duration,exercises,capacity,open_signup,note,room,created) VALUES (?,?,?,?,?,?,?,0,'',1,?)",
                      (row_id, "Grupa " + time.strftime("%H:%M"), body.mode, now, 120, "[]", len(body.seats), now))
            for s in body.seats:
                add(c, row_id, s.trainee_id)
                c.execute("UPDATE class_members SET station_id=? WHERE class_id=? AND trainee_id=?", (s.station_id, row_id, s.trainee_id))
                if s.trainee_id in chosen:
                    save_trainings(c, row_id, s.trainee_id, chosen[s.trainee_id])
            db.audit(actor["id"], "class.group", row_id, body.model_dump(), c)
        return {"id": row_id}

    @app.post("/api/classes/{class_id}/finish")
    def finish(class_id: str, actor=Depends(instructor)):
        row = planned(class_id)
        seated = [m for m in members(db, class_id, row["capacity"]) if m["station_id"]] if row["room"] else []
        with db.transaction() as c:
            c.execute("UPDATE classes SET status='done',room=0 WHERE id=?", (class_id,))
            db.audit(actor["id"], "class.finish", class_id, conn=c)
        for m in seated:
            release(m["station_id"], m["trainee_id"])
        return {"ok": True}

    def start_everyone(row, actor):
        """Każdy, kto stoi, zaczyna swój następny trening; kto już jedzie, jedzie dalej."""
        seated = [m for m in members(db, row["id"], row["capacity"]) if m["station_id"]]
        if not seated:
            raise HTTPException(409, "Najpierw przypisz osoby do stanowisk")
        started, problems = 0, []
        for m in seated:
            state = db.one("SELECT queue FROM class_members WHERE class_id=? AND trainee_id=?", (row["id"], m["trainee_id"]))["queue"]
            if state == "running":
                continue
            try:
                start_next(app, db, row["id"], m["trainee_id"], actor)
                started += 1
            except HTTPException as exc:
                problems.append(f"{m['name']}: {exc.detail}")
        if not started and problems:
            raise HTTPException(409, "; ".join(problems))
        return {"started": started, "problems": problems}

    @app.post("/api/classes/{class_id}/start", status_code=201)
    def start(class_id: str, body: ClassStart, actor=Depends(instructor)):
        """Uruchamia scenariusz zajęć na przypisanych stanowiskach: wspólną sesję grupową albo osobną jazdę każdej osoby."""
        from .extras import current_version
        row = planned(class_id)
        if row["mode"] == "individual" and not body.exercise_id:
            return start_everyone(row, actor)
        if not body.exercise_id:
            raise HTTPException(422, "Wybierz scenariusz wspólnej jazdy")
        planned_ids = json.loads(row["exercises"])
        if planned_ids and body.exercise_id not in planned_ids:
            raise HTTPException(422, "Tego scenariusza nie ma w planie zajęć")
        if not planned_ids and usable_exercise(db, body.exercise_id)["mode"] not in (row["mode"], "either"):
            raise HTTPException(422, "Ten scenariusz nie pasuje do rodzaju jazdy tej grupy")
        exercise = current_version(db, body.exercise_id)
        people = []
        for m in members(db, class_id, row["capacity"]):
            if not m["station_id"]:
                continue
            item = db.one("SELECT i.id FROM plan_items i JOIN plans p ON p.id=i.plan_id WHERE p.trainee_id=? AND i.exercise_id=? "
                          "AND i.status IN ('planned','ready','repeat') AND i.mode IN (?,'either') ORDER BY i.sequence LIMIT 1",
                          (m["trainee_id"], exercise["id"], row["mode"]))
            people.append((m, {"trainee_id": m["trainee_id"], "station_id": m["station_id"], "plan_item_id": item["id"] if item else None}))
        if not people:
            raise HTTPException(409, "Najpierw przypisz osoby do stanowisk")
        if row["mode"] == "multiplayer":
            options = RunCreate(exercise_id=exercise["id"], mode="multiplayer", race_laps=body.race_laps, voice=True,
                                qualify_min=body.qualify_min if body.race_laps else None, required_stop=body.required_stop,
                                participants=[p for _, p in people])
            app.state.prepare_run(options, exercise, actor, auto_start=True)
            return {"started": len(people), "problems": []}
        problems = []
        for member, participant in people:
            try:
                app.state.prepare_run(RunCreate(exercise_id=exercise["id"], mode="individual", voice=True, participants=[participant]),
                                      exercise, actor, auto_start=True)
            except HTTPException as exc:
                problems.append(f"{member['name']}: {exc.detail}")      # pozostali jadą mimo kłopotu jednego stanowiska
        if len(problems) == len(people):
            raise HTTPException(409, "; ".join(problems))
        return {"started": len(people) - len(problems), "problems": problems}

    # ------------------------------------------------------------ kursant: panel i ekran stanowiska
    @app.get("/api/classes/open")
    def open_classes(current=Depends(user)):
        """Zajęcia, na które można się zapisać, i własne (także odwołane) – bez nazwisk pozostałych osób."""
        result = []
        for row in db.all("SELECT * FROM classes WHERE status!='done' AND starts+duration*60>? ORDER BY starts", (time.time(),)):
            people = members(db, row["id"], row["capacity"])
            me = next((m for m in people if m["trainee_id"] == current["id"]), None)
            if not me and (not row["open_signup"] or row["status"] != "planned"):
                continue
            raw = dict(row)
            own = db.one("SELECT * FROM class_members WHERE class_id=? AND trainee_id=?", (row["id"], current["id"])) if me and row["mode"] == "individual" else None
            row = describe(row)
            result.append({**{k: row[k] for k in ("id", "title", "mode", "starts", "duration", "note", "capacity", "status", "open_signup")},
                           "exercises": [t["title"] for t in overview(db, raw, own)["items"]] if own else [e["title"] for e in row["exercises"]],
                           "taken": min(len(people), row["capacity"]),
                           "waiting": max(0, len(people) - row["capacity"]), "mine": bool(me), "reserve": me["reserve"] if me else 0,
                           "station": me["station_name"] if me else None})
        return result

    @app.post("/api/classes/{class_id}/signup", status_code=201)
    def sign_up(class_id: str, current=Depends(user)):
        if current["role"] != "trainee":
            raise HTTPException(403, "Na zajęcia zapisują się kursanci")
        row = planned(class_id)
        end = row["starts"] + row["duration"] * 60
        if not row["open_signup"] or end < time.time():
            raise HTTPException(409, "Zapisy na te zajęcia są zamknięte")
        with db.transaction() as c:
            clash = c.execute("SELECT c.title FROM classes c JOIN class_members m ON m.class_id=c.id WHERE m.trainee_id=? AND c.id!=? "
                              "AND c.status='planned' AND c.starts<? AND c.starts+c.duration*60>? LIMIT 1",
                              (current["id"], class_id, end, row["starts"])).fetchone()
            if clash:
                raise HTTPException(409, f"W tym czasie masz już zajęcia „{clash['title']}”")
            add(c, class_id, current["id"], 1)
        me = next(m for m in members(db, class_id, row["capacity"]) if m["trainee_id"] == current["id"])
        return {"reserve": me["reserve"]}

    @app.delete("/api/classes/{class_id}/signup")
    def withdraw(class_id: str, current=Depends(user)):
        row = planned(class_id)
        if row["room"]:
            raise HTTPException(409, "Zajęcia już się zaczynają – powiedz instruktorowi, że rezygnujesz")
        with db.transaction() as c:
            if not c.execute("DELETE FROM class_members WHERE class_id=? AND trainee_id=?", (class_id, current["id"])).rowcount:
                raise HTTPException(404, "Nie ma Cię na liście tych zajęć")
        return {"ok": True}
