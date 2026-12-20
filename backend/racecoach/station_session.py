"""Kto jest zalogowany na stanowisku (ekran z START-Stanowisko.bat).

Kursant albo instruktor loguje się tym samym kontem co w panelu. Zapytania ekranu z tokenem stanowiska mają wtedy jego uprawnienia
(``app.user``; instruktor bez zarządzania, zob. ``app.instructor``), a w panelu widać, kto siedzi przy stanowisku. Wylogowuje przycisk, instruktor, zalogowanie się tej osoby na innym
stanowisku albo 30 minut bezczynności. Trwająca jazda nie jest bezczynnością.
"""
from __future__ import annotations

import time

from .accounts import ACTIVE_ATTEMPT, ARCHIVED, PUBLIC_NAME

IDLE_S = 1800


def current(db, station_id):
    """{"trainee_id", "trainee_name", "role", "since"} albo None."""
    row = db.one(f"SELECT s.trainee_id,s.started AS since,s.seen,u.name AS trainee_name,u.role FROM station_sessions s JOIN users u ON u.id=s.trainee_id "
                 f"WHERE s.station_id=? AND NOT {ARCHIVED}", (station_id,))
    if not row:
        return None
    seen = row.pop("seen")
    if time.time() - seen > IDLE_S:
        if not db.one(f"SELECT 1 FROM attempts WHERE station_id=? AND trainee_id=? AND {ACTIVE_ATTEMPT}", (station_id, row["trainee_id"])):
            leave(db, station_id)
            return None
        touch(db, station_id)      # po długiej jeździe kursant ma jeszcze pełny czas na obejrzenie przejazdu
    return row


def enter(db, station_id, trainee_id):
    now = time.time()
    with db.transaction() as c:
        # Jazdy należą do wiersza „trainees”; instruktor dostaje go przy pierwszym logowaniu, ale nie trafia na listy kursantów.
        c.execute("INSERT OR IGNORE INTO trainees(user_id) VALUES (?)", (trainee_id,))
        c.execute("DELETE FROM station_sessions WHERE trainee_id=?", (trainee_id,))
        c.execute("INSERT OR REPLACE INTO station_sessions VALUES (?,?,?,?)", (station_id, trainee_id, now, now))
        db.audit(trainee_id, "station.login", station_id, conn=c)


def touch(db, station_id):
    with db.transaction() as c:
        c.execute("UPDATE station_sessions SET seen=? WHERE station_id=?", (time.time(), station_id))


def leave(db, station_id, actor="station"):
    with db.transaction() as c:
        if c.execute("DELETE FROM station_sessions WHERE station_id=?", (station_id,)).rowcount:
            db.audit(actor, "station.logout", station_id, conn=c)


def account(db, station_id):
    """Zalogowany kursant w postaci, jakiej oczekują adresy panelu."""
    session = current(db, station_id)
    if not session:
        return None
    row = db.one("SELECT id,email,name,role FROM users WHERE id=?", (session["trainee_id"],))
    return {**row, "nickname": db.one(f"SELECT {PUBLIC_NAME} AS n FROM users u WHERE u.id=?", (row["id"],))["n"]}
