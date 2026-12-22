"""Ekran stanowiska (http://127.0.0.1:31399/stanowisko) i wspólna analiza z instruktorem.

Agent przekazuje zapytania ekranu do centrali z tokenem stanowiska. Bez logowania działają: sterowanie w grze tego stanowiska,
nakładki, podgląd na żywo i przejazd, który instruktor właśnie pokazuje. Po zalogowaniu kursanta (``station_session``) ekran
korzysta ze zwykłych adresów panelu na jego prawach: przejazdy, plan, szybki przejazd, własne sterowanie i baza DD za zgodą.

Wspólna analiza to wspólny stan wyboru (przejazd, okrążenie, wzorzec, sekcja, pozycja kursora):
zmienia go instruktor w panelu albo osoba przy stanowisku, a druga strona podąża za zmianą.
"""
from __future__ import annotations

import json
import threading
import time

from fastapi import Depends, HTTPException

from .app import instructor, require_row, station
from .db import dump
from .controls import CaptureIn, ControlsProfile, station_profile
from .classes import seat
from .models import Login, OverlayLayout, ReplayCamera, ReviewUpdate, SeatLogin
from .station_session import account, enter, leave, touch
from .trainee_devices import hardware, new_wheel

PSEUDO = {"id": "station-screen", "role": "instructor"}
SCREEN = {"id": "station-screen", "role": "station"}
REVIEW_FIELDS = ("attempt_id", "reference_id", "lap", "reference_lap", "section", "progress")


class Reviews:
    """Stan wspólnej analizy każdego stanowiska (w pamięci centrali; po restarcie zaczyna się od nowa)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def get(self, station_id):
        with self.lock:
            return dict(self.items.get(station_id) or {"active": False, "v": 0})

    def update(self, station_id, patch, by):
        with self.lock:
            current = self.items.get(station_id) or {"active": False, "v": 0}
            current = {**current, **{k: v for k, v in patch.items() if k in REVIEW_FIELDS or k == "active"}}
            current.update(v=current.get("v", 0) + 1, by=by, updated=time.time())
            self.items[station_id] = current
            return dict(current)


def register_station_screen(app, db):
    reviews = Reviews()
    app.state.reviews = reviews

    def shared(station_id):
        """Przejazdy pokazywane teraz we wspólnej analizie tego stanowiska."""
        review = reviews.get(station_id)
        if not review.get("active"):
            return set()
        return {review.get("attempt_id"), review.get("reference_id")} - {None}

    def reader(source, *attempt_ids):
        """Kto czyta przejazdy: pokazywane przez instruktora widzi każdy przy stanowisku, pozostałe tylko zalogowany kursant na swoich prawach."""
        shown = shared(source["id"])
        if not shown.isdisjoint(attempt_ids):
            rest = [a for a in attempt_ids if a not in shown
                    and not db.one("SELECT 1 FROM exercise_references WHERE attempt_id=?", (a,))]
            if not rest:
                return PSEUDO
        person = account(db, source["id"])
        if not person:
            raise HTTPException(401, "Zaloguj się na stanowisku, żeby zobaczyć swoje przejazdy")
        return person

    def handler(name):
        return app.state.attempt_handlers[name]

    # ------------------------------------------------------------ logowanie
    @app.post("/api/agent/station/login")
    def station_login(body: Login, source=Depends(station)):
        found = app.state.verify_login(body, "station:" + source["id"])
        place = seat(db, source["id"])
        if place and place["trainee_id"] != found["id"] and found["role"] != "instructor":
            raise HTTPException(403, f"To stanowisko czeka na osobę: {place['nickname']}. Zmieni to instruktor w panelu")
        if found["role"] == "service":
            raise HTTPException(403, "To konto służy do obsługi systemu i nie loguje się na stanowisku")
        enter(db, source["id"], found["id"])
        return {"ok": True}

    @app.post("/api/agent/station/seat")
    def seat_login(body: SeatLogin, source=Depends(station)):
        """Poczekalnia zajęć: wskazana osoba podaje tylko hasło."""
        place = seat(db, source["id"])
        if not place:
            raise HTTPException(409, "To stanowisko nie jest już zarezerwowane. Zaloguj się e-mailem i hasłem")
        found = app.state.verify_login(Login(email=place["email"], password=body.password), "station:" + source["id"])
        enter(db, source["id"], found["id"])
        return {"ok": True}

    @app.post("/api/agent/station/logout")
    def station_logout(source=Depends(station)):
        leave(db, source["id"])
        return {"ok": True}

    @app.post("/api/agent/station/activity")
    def station_activity(source=Depends(station)):
        """Ktoś używa ekranu – zalogowany kursant zostaje zalogowany."""
        touch(db, source["id"])
        return {"ok": True}

    @app.post("/api/stations/{station_id}/logout")
    def instructor_logout(station_id: str, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        leave(db, station_id, actor["id"])
        return {"ok": True}

    # ------------------------------------------------------------ dane ekranu
    @app.get("/api/agent/station/data")
    def station_data(source=Depends(station)):
        person, shown = account(db, source["id"]), shared(source["id"])
        attempts = handler("list")(actor=person) if person else []
        if person and person["role"] != "trainee":
            attempts = [a for a in attempts if a["trainee_id"] == person["id"]]     # przejazdy kursantów są w panelu
        missing = shown - {a["id"] for a in attempts}
        if missing:
            attempts += [a for a in handler("list")(actor=PSEUDO) if a["id"] in missing
                         or not person and db.one("SELECT 1 FROM exercise_references WHERE attempt_id=?", (a["id"],))]
        active = db.one("SELECT u.name FROM attempts a JOIN users u ON u.id=a.trainee_id WHERE a.station_id=? AND a.status IN "
                        "('preparing','ready','running','stopping') LIMIT 1", (source["id"],))
        from .content import merged_content
        place = seat(db, source["id"])
        return {"seat": {"nickname": place["nickname"], "title": place["title"], "starts": place["starts"]} if place else None,
                "station": {"id": source["id"], "name": source["name"]},
                "user": {k: person[k] for k in ("id", "name", "nickname", "email", "role")} if person else None,
                # Kierownica, której ta osoba jeszcze nie ustawiała – ekran proponuje przypisanie przycisków.
                "new_wheel": new_wheel(db, person["id"], station_profile(db, source["id"]), hardware(db, source["id"])[0]) if person else None,
                "driving": active["name"] if active else None, "attempts": attempts,
                "carNames": {c["id"]: c["name"] for c in merged_content(db)["cars"]},
                # Auta ze zdjęciem w grze na komputerze centrali: miniatury na ekranie stanowiska.
                "carPreviews": app.state.game_files.described()}

    @app.get("/api/agent/station/attempts/{attempt_id}/laps")
    def station_laps(attempt_id: str, source=Depends(station)):
        return handler("laps")(attempt_id, actor=reader(source, attempt_id))

    @app.get("/api/agent/station/attempts/{attempt_id}/analysis")
    def station_analysis(attempt_id: str, reference_id: str | None = None, lap: int | None = None,
                         reference_lap: int | None = None, source=Depends(station)):
        actor = reader(source, *filter(None, (attempt_id, reference_id)))
        return handler("analysis")(attempt_id, reference_id=reference_id, lap=lap, reference_lap=reference_lap, actor=actor)

    @app.get("/api/agent/station/attempts/{attempt_id}/incidents")
    def station_incidents(attempt_id: str, source=Depends(station)):
        return handler("incidents")(attempt_id, current=reader(source, attempt_id))

    @app.get("/api/agent/station/attempts/{attempt_id}/coach")
    def station_coach(attempt_id: str, source=Depends(station)):
        return handler("coach")(attempt_id, current=reader(source, attempt_id))

    @app.get("/api/agent/station/attempts/{attempt_id}/summary")
    def station_summary(attempt_id: str, source=Depends(station)):
        return handler("summary")(attempt_id, current=reader(source, attempt_id))

    @app.get("/api/agent/station/attempts/{attempt_id}/export")
    def station_export(attempt_id: str, source=Depends(station)):
        return handler("export")(attempt_id, actor=reader(source, attempt_id))

    # ------------------------------------------------------------ bez logowania: sterowanie w grze i koniec odtwarzania
    def same_station(source, station_id):
        if station_id != source["id"]:
            raise HTTPException(403, "Ekran stanowiska steruje tylko swoim stanowiskiem")

    def controls(name, *args):
        return app.state.control_handlers[name](*args, current=SCREEN)

    def editor(source):
        """Ustawienia całego stanowiska razem z bazą DD zapisuje tylko zalogowany na nim instruktor."""
        person = account(db, source["id"])
        return person if person and person["role"] == "instructor" else SCREEN

    @app.get("/api/agent/station/replay/stations")
    def station_replay_stations(source=Depends(station)):
        return [s for s in app.state.replay_handlers["stations"](actor=PSEUDO) if s["id"] == source["id"]]

    @app.post("/api/agent/station/stations/{station_id}/replay/stop", status_code=202)
    def station_replay_stop(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return app.state.replay_handlers["stop"](station_id, actor=PSEUDO)

    @app.post("/api/agent/station/stations/{station_id}/replay/camera", status_code=202)
    def station_replay_camera(station_id: str, body: ReplayCamera, source=Depends(station)):
        same_station(source, station_id)
        return app.state.replay_handlers["camera"](station_id, body, actor=PSEUDO)

    @app.get("/api/agent/station/controls/stations")
    def station_controls_list(source=Depends(station)):
        return [s for s in controls("stations") if s["id"] == source["id"]]

    @app.get("/api/agent/station/commands/{command_id}")
    def station_command(command_id: str, source=Depends(station)):
        if not db.one("SELECT 1 FROM commands WHERE id=? AND station_id=?", (command_id, source["id"])):
            raise HTTPException(404, "Nie znaleziono polecenia tego stanowiska")
        return controls("command", command_id)

    @app.get("/api/agent/station/stations/{station_id}/controls")
    def station_controls(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return controls("get_station", station_id)

    @app.put("/api/agent/station/stations/{station_id}/controls")
    def station_controls_save(station_id: str, body: ControlsProfile, source=Depends(station)):
        same_station(source, station_id)
        return app.state.control_handlers["put_station"](station_id, body, current=editor(source))

    @app.post("/api/agent/station/stations/{station_id}/controls/import", status_code=202)
    def station_controls_import(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return controls("import", station_id)

    @app.post("/api/agent/station/stations/{station_id}/controls/devices", status_code=202)
    def station_controls_devices(station_id: str, source=Depends(station)):
        same_station(source, station_id)
        return controls("devices", station_id)

    @app.post("/api/agent/station/stations/{station_id}/controls/capture", status_code=202)
    def station_controls_capture(station_id: str, body: CaptureIn, source=Depends(station)):
        same_station(source, station_id)
        return controls("capture", station_id, body)

    # ------------------------------------------------------------ wspólna analiza
    @app.get("/api/agent/station/review")
    def station_review(source=Depends(station)):
        return reviews.get(source["id"])

    @app.post("/api/agent/station/review")
    def station_review_update(body: ReviewUpdate, source=Depends(station)):
        patch = body.model_dump(exclude_unset=True)
        patch.pop("active", None)  # rozpoczęcie i zakończenie wspólnej analizy należy do instruktora
        for key in ("attempt_id", "reference_id"):
            if patch.get(key):
                require_row(db, "attempts", patch[key])
                reader(source, patch[key])
        return reviews.update(source["id"], patch, "station")

    @app.get("/api/stations/{station_id}/review")
    def instructor_review(station_id: str, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        return reviews.get(station_id)

    @app.post("/api/stations/{station_id}/review")
    def instructor_review_update(station_id: str, body: ReviewUpdate, actor=Depends(instructor)):
        require_row(db, "stations", station_id)
        patch = body.model_dump(exclude_unset=True)
        for key in ("attempt_id", "reference_id"):
            if patch.get(key):
                require_row(db, "attempts", patch[key])
        if patch.get("active") is True and not reviews.get(station_id).get("active"):
            db.audit(actor["id"], "review.start", station_id, {"attempt_id": patch.get("attempt_id")})
        return reviews.update(station_id, patch, "instructor")

    # ------------------------------------------------------------ układ nakładek ze stanowiska
    @app.get("/api/agent/station/overlay")
    def station_overlay(source=Depends(station)):
        return json.loads(require_row(db, "stations", source["id"])["overlay"] or "{}")

    @app.post("/api/agent/station/overlay")
    def station_overlay_update(body: OverlayLayout, source=Depends(station)):
        layout = {**body.model_dump(), "id": time.time()}
        with db.transaction() as c:
            c.execute("UPDATE stations SET overlay=? WHERE id=?", (dump(layout), source["id"]))
        return layout
