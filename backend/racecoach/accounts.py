"""Konta: edycja i archiwum kursantów, instruktorzy, hasła oraz nick widoczny w grze i rankingach.

Kursant zmienia u siebie nick i hasło; imię, e-mail i notatki zmienia instruktor. Konto z przejazdami
trafia do archiwum (traci dostęp, historia i rankingi zostają), konto bez przejazdów jest usuwane.
"""
from __future__ import annotations

import sqlite3
import time

from fastapi import Depends, HTTPException, Request

from .db import uid
from .models import AccountUpdate, InstructorCreate, OwnAccount, PasswordChange, PasswordReset, TraineeUpdate
from .security import digest, password_hash, password_matches

# Nick (gdy ustawiony) zamiast imienia i nazwiska: rankingi, klasyfikacja, nakładki i nazwa kierowcy w grze.
PUBLIC_NAME = "COALESCE(NULLIF((SELECT nickname FROM user_settings WHERE user_id=u.id),''),u.name)"
# Ekrany, które widzi każdy w sali: bez nicku imię i pierwsza litera nazwiska.
SCREEN_NAME = ("COALESCE(NULLIF((SELECT nickname FROM user_settings WHERE user_id=u.id),''),CASE WHEN instr(u.name,' ')=0 THEN u.name "
               "ELSE substr(u.name,1,instr(u.name,' ')+1)||'.' END)")
ARCHIVED = "EXISTS(SELECT 1 FROM user_settings x WHERE x.user_id=u.id AND x.archived=1)"
ACTIVE_ATTEMPT = "status IN ('preparing','ready','running','stopping','attention')"


def is_archived(db, user_id):
    return bool(db.one("SELECT 1 AS x FROM user_settings WHERE user_id=? AND archived=1", (user_id,)))


def nickname(db, user_id):
    row = db.one("SELECT nickname FROM user_settings WHERE user_id=?", (user_id,))
    return row["nickname"] if row else ""


def require_trainee(db, trainee_id):
    """Kursant z aktywnym kontem (404, gdy go nie ma; 409, gdy konto jest w archiwum)."""
    row = require_rider(db, trainee_id)
    if row["role"] != "trainee":
        raise HTTPException(404, "Nie znaleziono kursanta")
    return row


def require_rider(db, user_id):
    """Osoba, która może jechać: kursant albo instruktor, który zalogował się kiedyś na stanowisku (404 i 409 jak wyżej)."""
    row = db.one("SELECT u.id,u.name,u.email,u.role FROM trainees t JOIN users u ON u.id=t.user_id WHERE u.id=?", (user_id,))
    if not row:
        raise HTTPException(404, "Nie znaleziono kursanta")
    if is_archived(db, user_id):
        raise HTTPException(409, f"Konto „{row['name']}” jest w archiwum; przywróć je w zakładce Kursanci")
    return row


def set_settings(c, user_id, **values):
    c.execute("INSERT OR IGNORE INTO user_settings(user_id) VALUES (?)", (user_id,))
    for key in ("nickname", "archived"):
        if key in values:
            c.execute(f"UPDATE user_settings SET {key}=? WHERE user_id=?", (values[key], user_id))


def email_taken(db, email):
    row = db.one("SELECT id,name FROM users WHERE email=?", (email,))
    if row and is_archived(db, row["id"]):
        return f"Konto o tym adresie jest w archiwum („{row['name']}”) – możesz je przywrócić"
    return "Konto o tym adresie już istnieje"


def register_accounts(app, db):
    from .app import COOKIE, instructor, user

    def save_account(row_id, body, actor, action):
        try:
            with db.transaction() as c:
                c.execute("UPDATE users SET name=?,email=? WHERE id=?", (body.name, body.email, row_id))
                set_settings(c, row_id, nickname=body.nickname)
                if getattr(body, "notes", None) is not None:
                    c.execute("UPDATE trainees SET notes=? WHERE user_id=?", (body.notes, row_id))
                db.audit(actor["id"], action, row_id, conn=c)
        except sqlite3.IntegrityError:
            raise HTTPException(409, email_taken(db, body.email))
        return {"ok": True}

    def save_password(row_id, password, actor, action, keep=""):
        with db.transaction() as c:
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash(password), row_id))
            # Zmiana hasła wylogowuje pozostałe urządzenia tego konta.
            c.execute("DELETE FROM auth_sessions WHERE user_id=? AND token_hash!=?", (row_id, keep))
            db.audit(actor["id"], action, row_id, conn=c)
        return {"ok": True}

    # ------------------------------------------------------------ własne konto
    @app.patch("/api/auth/me")
    def update_me(body: OwnAccount, current=Depends(user)):
        with db.transaction() as c:
            set_settings(c, current["id"], nickname=body.nickname)
            if body.name and current["role"] != "trainee":
                c.execute("UPDATE users SET name=? WHERE id=?", (body.name, current["id"]))
            db.audit(current["id"], "account.self", current["id"], conn=c)
        return {**db.one("SELECT id,email,name,role FROM users WHERE id=?", (current["id"],)), "nickname": body.nickname}

    @app.post("/api/auth/password")
    def change_password(body: PasswordChange, request: Request, current=Depends(user)):
        if not app.state.login_limiter.allow("password:" + current["id"]):
            raise HTTPException(429, "Zbyt wiele prób zmiany hasła. Spróbuj ponownie za 5 minut")
        stored = db.one("SELECT password_hash FROM users WHERE id=?", (current["id"],))["password_hash"]
        if not password_matches(body.current, stored):
            raise HTTPException(403, "Obecne hasło jest niepoprawne")
        return save_password(current["id"], body.password, current, "account.password", digest(request.cookies.get(COOKIE, "")))

    # ------------------------------------------------------------ kursanci
    @app.get("/api/trainees/archived")
    def archived_trainees(actor=Depends(instructor)):
        return db.all(f"SELECT u.id,u.name,u.email FROM trainees t JOIN users u ON u.id=t.user_id WHERE u.role='trainee' AND {ARCHIVED} ORDER BY u.name")

    @app.patch("/api/trainees/{trainee_id}")
    def update_trainee(trainee_id: str, body: TraineeUpdate, actor=Depends(instructor)):
        require_trainee(db, trainee_id)
        return save_account(trainee_id, body, actor, "trainee.update")

    @app.post("/api/trainees/{trainee_id}/password")
    def reset_trainee_password(trainee_id: str, body: PasswordReset, actor=Depends(instructor)):
        require_trainee(db, trainee_id)
        return save_password(trainee_id, body.password, actor, "trainee.password")

    @app.delete("/api/trainees/{trainee_id}")
    def delete_trainee(trainee_id: str, actor=Depends(instructor)):
        row = require_trainee(db, trainee_id)
        with db.transaction() as c:
            if c.execute(f"SELECT id FROM attempts WHERE trainee_id=? AND {ACTIVE_ATTEMPT}", (trainee_id,)).fetchone():
                raise HTTPException(409, "Kursant ma trwającą sesję – zakończ ją przed usunięciem konta")
            history = c.execute("SELECT id FROM attempts WHERE trainee_id=? LIMIT 1", (trainee_id,)).fetchone()
            c.execute("DELETE FROM auth_sessions WHERE user_id=?", (trainee_id,))
            c.execute("DELETE FROM station_queue WHERE trainee_id=?", (trainee_id,))
            c.execute("DELETE FROM class_members WHERE trainee_id=?", (trainee_id,))
            c.execute("DELETE FROM station_sessions WHERE trainee_id=?", (trainee_id,))
            if history:
                c.execute("DELETE FROM wheel_access WHERE trainee_id=?", (trainee_id,))
                c.execute("UPDATE ride_requests SET status='cancelled',decided=? WHERE trainee_id=? AND status='pending'",
                          (time.time(), trainee_id))
                set_settings(c, trainee_id, archived=1)
            else:
                c.execute("DELETE FROM ride_requests WHERE trainee_id=?", (trainee_id,))
                c.execute("DELETE FROM plan_items WHERE plan_id IN (SELECT id FROM plans WHERE trainee_id=?)", (trainee_id,))
                for table, column in (("plans", "trainee_id"), ("trainee_controls", "trainee_id"), ("trainee_devices", "trainee_id"),
                                      ("shared_laps", "trainee_id"), ("reference_choices", "trainee_id"), ("wheel_access", "trainee_id"),
                                      ("user_settings", "user_id"),
                                      ("trainees", "user_id"), ("users", "id")):
                    c.execute(f"DELETE FROM {table} WHERE {column}=?", (trainee_id,))
            db.audit(actor["id"], "trainee.archive" if history else "trainee.delete", trainee_id, {"name": row["name"]}, c)
        return {"ok": True, "archived": bool(history)}

    @app.post("/api/trainees/{trainee_id}/restore")
    def restore_trainee(trainee_id: str, actor=Depends(instructor)):
        if not db.one("SELECT user_id FROM trainees WHERE user_id=?", (trainee_id,)):
            raise HTTPException(404, "Nie znaleziono kursanta")
        with db.transaction() as c:
            set_settings(c, trainee_id, archived=0)
            db.audit(actor["id"], "trainee.restore", trainee_id, conn=c)
        return {"ok": True}

    # ------------------------------------------------------------ instruktorzy
    def require_instructor(row_id):
        row = db.one("SELECT id,name FROM users WHERE id=? AND role='instructor'", (row_id,))
        if not row or is_archived(db, row_id):
            raise HTTPException(404, "Nie znaleziono instruktora")
        return row

    @app.get("/api/instructors")
    def instructors(actor=Depends(instructor)):
        return [{**r, "nickname": nickname(db, r["id"]), "self": r["id"] == actor["id"]} for r in
                db.all(f"SELECT u.id,u.name,u.email,u.created FROM users u WHERE u.role='instructor' AND NOT {ARCHIVED} ORDER BY u.name")]

    @app.post("/api/instructors", status_code=201)
    def add_instructor(body: InstructorCreate, actor=Depends(instructor)):
        old = db.one("SELECT id,role FROM users WHERE email=?", (body.email,))
        if old and old["role"] == "instructor" and is_archived(db, old["id"]):
            # Ponowne dodanie usuniętego instruktora: to samo konto z nowym hasłem.
            with db.transaction() as c:
                c.execute("UPDATE users SET name=?,password_hash=? WHERE id=?", (body.name, password_hash(body.password), old["id"]))
                set_settings(c, old["id"], archived=0, nickname=body.nickname)
                db.audit(actor["id"], "instructor.restore", old["id"], conn=c)
            return {"id": old["id"]}
        row_id = uid()
        try:
            with db.transaction() as c:
                c.execute("INSERT INTO users VALUES (?,?,?,?,?,?)",
                          (row_id, body.email, body.name, "instructor", password_hash(body.password), time.time()))
                set_settings(c, row_id, nickname=body.nickname)
                db.audit(actor["id"], "instructor.create", row_id, conn=c)
        except sqlite3.IntegrityError:
            raise HTTPException(409, email_taken(db, body.email))
        return {"id": row_id}

    @app.patch("/api/instructors/{row_id}")
    def update_instructor(row_id: str, body: AccountUpdate, actor=Depends(instructor)):
        require_instructor(row_id)
        return save_account(row_id, body, actor, "instructor.update")

    @app.post("/api/instructors/{row_id}/password")
    def reset_instructor_password(row_id: str, body: PasswordReset, actor=Depends(instructor)):
        require_instructor(row_id)
        if row_id == actor["id"]:
            raise HTTPException(409, "Własne hasło zmień w „Moje konto” (z podaniem obecnego)")
        return save_password(row_id, body.password, actor, "instructor.password")

    @app.delete("/api/instructors/{row_id}")
    def delete_instructor(row_id: str, actor=Depends(instructor)):
        row = require_instructor(row_id)
        if row_id == actor["id"]:
            raise HTTPException(409, "Nie możesz usunąć własnego konta")
        with db.transaction() as c:
            c.execute("DELETE FROM auth_sessions WHERE user_id=?", (row_id,))
            # Zatwierdzone wzorce i dziennik wskazują autora, więc konto tylko traci dostęp.
            set_settings(c, row_id, archived=1)
            db.audit(actor["id"], "instructor.archive", row_id, {"name": row["name"]}, c)
        return {"ok": True}
