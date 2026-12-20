"""Edycja i usuwanie planów, pozycji planu, przejazdów i torów (instruktor)."""
from __future__ import annotations

from fastapi import Depends, HTTPException

from .accounts import ACTIVE_ATTEMPT
from .db import dump
from .models import PlanItemCreate, PlanUpdate


def register_manage(app, db):
    from .app import instructor, require_row, usable_exercise

    def release_items(c, condition, args):
        """Odpina przejazdy od usuwanych pozycji planu (przejazdy zostają w historii)."""
        items = f"(SELECT id FROM plan_items WHERE {condition})"
        if c.execute(f"SELECT id FROM attempts WHERE plan_item_id IN {items} AND {ACTIVE_ATTEMPT}", args).fetchone():
            raise HTTPException(409, "Trwa sesja z tego planu – zakończ ją przed usunięciem")
        c.execute(f"UPDATE attempts SET plan_item_id=NULL WHERE plan_item_id IN {items}", args)
        c.execute(f"DELETE FROM plan_items WHERE {condition}", args)

    @app.patch("/api/plans/{plan_id}")
    def update_plan(plan_id: str, body: PlanUpdate, actor=Depends(instructor)):
        require_row(db, "plans", plan_id)
        with db.transaction() as c:
            c.execute("UPDATE plans SET title=? WHERE id=?", (body.title, plan_id))
            db.audit(actor["id"], "plan.update", plan_id, body.model_dump(), c)
        return {"ok": True}

    @app.delete("/api/plans/{plan_id}")
    def delete_plan(plan_id: str, actor=Depends(instructor)):
        row = require_row(db, "plans", plan_id)
        with db.transaction() as c:
            release_items(c, "plan_id=?", (plan_id,))
            c.execute("DELETE FROM plans WHERE id=?", (plan_id,))
            db.audit(actor["id"], "plan.delete", plan_id, {"title": row["title"]}, c)
        return {"ok": True}

    @app.put("/api/plan-items/{item_id}")
    def edit_item(item_id: str, body: PlanItemCreate, actor=Depends(instructor)):
        item = require_row(db, "plan_items", item_id)
        changed = body.exercise_id != item["exercise_id"]
        if changed:
            usable_exercise(db, body.exercise_id)
        with db.transaction() as c:
            if c.execute(f"SELECT id FROM attempts WHERE plan_item_id=? AND {ACTIVE_ATTEMPT}", (item_id,)).fetchone():
                raise HTTPException(409, "Trwa sesja z tej pozycji planu – zmień ją po zakończeniu")
            c.execute("UPDATE plan_items SET exercise_id=?,title=?,goal=?,criteria=?,mode=?,scheduled=?,targets=? WHERE id=?",
                      (body.exercise_id, body.title, body.goal, dump(body.criteria), body.mode, body.scheduled,
                       dump([t.model_dump() for t in body.targets]), item_id))
            if changed:
                # Inne ćwiczenie = wcześniejsze próby nie zaliczają tej pozycji (audyt A01).
                c.execute("UPDATE plan_items SET status='planned',revision=revision+1 WHERE id=?", (item_id,))
            db.audit(actor["id"], "plan.item.update", item_id, body.model_dump(), c)
        return {"ok": True, "restarted": changed}

    @app.delete("/api/plan-items/{item_id}")
    def delete_item(item_id: str, actor=Depends(instructor)):
        item = require_row(db, "plan_items", item_id)
        with db.transaction() as c:
            release_items(c, "id=?", (item_id,))
            c.execute("UPDATE plan_items SET sequence=sequence-1 WHERE plan_id=? AND sequence>?", (item["plan_id"], item["sequence"]))
            db.audit(actor["id"], "plan.item.delete", item_id, {"title": item["title"]}, c)
        return {"ok": True}

    @app.delete("/api/attempts/{attempt_id}")
    def delete_attempt(attempt_id: str, actor=Depends(instructor)):
        """Trwałe usunięcie przejazdu z telemetrią, okrążeniami i incydentami (znika też z rankingów)."""
        attempt = require_row(db, "attempts", attempt_id)
        run = require_row(db, "runs", attempt["run_id"])
        if run["status"] not in ("completed", "interrupted"):
            raise HTTPException(409, "Sesja jeszcze trwa – zakończ ją przed usunięciem przejazdu")
        with db.transaction() as c:
            if c.execute("SELECT 1 FROM exercise_references WHERE attempt_id=?", (attempt_id,)).fetchone():
                raise HTTPException(409, "Ten przejazd jest wzorcem scenariusza – ustaw najpierw inny wzorzec")
            c.execute("DELETE FROM reference_choices WHERE attempt_id=?", (attempt_id,))
            c.execute("UPDATE penalties SET other_id=NULL WHERE other_id=?", (attempt_id,))
            for table in ("telemetry_chunks", "laps", "incidents", "car_events", "shared_laps", "penalties"):
                c.execute(f"DELETE FROM {table} WHERE attempt_id=?", (attempt_id,))
            c.execute("DELETE FROM attempts WHERE id=?", (attempt_id,))
            if not c.execute("SELECT id FROM attempts WHERE run_id=? LIMIT 1", (run["id"],)).fetchone():
                c.execute("DELETE FROM weather_changes WHERE run_id=?", (run["id"],))
                c.execute("DELETE FROM runs WHERE id=?", (run["id"],))
            db.audit(actor["id"], "attempt.delete", attempt_id, {"trainee_id": attempt["trainee_id"]}, c)
        return {"ok": True}

    @app.delete("/api/tracks/{track_id}")
    def delete_track(track_id: str, actor=Depends(instructor)):
        row = require_row(db, "tracks", track_id)
        with db.transaction() as c:
            if c.execute("SELECT id FROM exercises WHERE track_id=? LIMIT 1", (track_id,)).fetchone():
                raise HTTPException(409, "Toru używa scenariusz lub zapisany przejazd, więc musi zostać")
            c.execute("DELETE FROM tracks WHERE id=?", (track_id,))
            db.audit(actor["id"], "track.delete", track_id, {"name": row["name"]}, c)
        return {"ok": True}
