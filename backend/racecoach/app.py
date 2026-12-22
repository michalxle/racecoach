from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles

from .db import Database, dump, uid
from .models import Login, PlanCreate, PlanItemCreate, PlanItemUpdate, StationCreate, StationUpdate, TraineeCreate
from .accounts import ARCHIVED, email_taken, is_archived, nickname, register_accounts, require_trainee, set_settings
from .targets import described
from .security import LoginLimiter, digest, new_token, password_hash, password_matches
from .instance_lock import InstanceLock

COOKIE = "racecoach_session"
ROOT = Path(__file__).resolve().parents[2]


def require_row(db, table, row_id):
    # table names are application constants, never client input.
    row = db.one(f"SELECT * FROM {table} WHERE id=?", (row_id,))
    if not row:
        raise HTTPException(404, "Nie znaleziono rekordu")
    return row


def usable_exercise(db, exercise_id):
    """Scenariusz, który może trafić do planu: nie archiwum i nie szybki przejazd (A06)."""
    exercise = require_row(db, "exercises", exercise_id)
    if exercise["kind"] != "scenario":
        raise HTTPException(422, "Szybkiego przejazdu nie można dodać do planu; zapisz go jako scenariusz")
    if exercise["archived"]:
        hint = f" Aktualna wersja: {exercise['successor_id']}." if exercise["successor_id"] else ""
        raise HTTPException(409, "Ten scenariusz jest w archiwum i nie może trafić do planu." + hint)
    return exercise


def user(request: Request):
    token = request.cookies.get(COOKIE, "")
    row = request.app.state.db.one(
        "SELECT u.id,u.email,u.name,u.role FROM auth_sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token_hash=? AND s.expires>?", (digest(token), time.time())) if token else None
    if not row and request.headers.get("authorization", "").startswith("Bearer "):
        # Ekran stanowiska: osoba zalogowana na tym stanowisku (kursant albo instruktor).
        from .station_session import account
        source = station(request)
        row = account(request.app.state.db, source["id"])
        if row:
            return {**row, "station_id": source["id"], "station_name": source["name"]}
    if not row:
        raise HTTPException(401, "Zaloguj się, aby kontynuować")
    return row


def instructor(current=Depends(user)):
    if current["role"] not in ("instructor", "service"):
        raise HTTPException(403, "Ta operacja wymaga uprawnień instruktora")
    if current.get("station_id"):
        # Instruktor zalogowany na stanowisku jeździ i ustawia sprzęt; kontami, planami i innymi stanowiskami zarządza w panelu.
        raise HTTPException(403, "Tę operację wykonasz w panelu instruktora, nie na ekranie stanowiska")
    return current


def station(request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "Brak tokenu stanowiska")
    row = request.app.state.db.one("SELECT * FROM stations WHERE token_hash=?", (digest(auth[7:]),))
    if not row:
        raise HTTPException(401, "Niepoprawny token stanowiska")
    return row


def create_app(data_dir: str | Path | None = None, demo=False, bootstrap_admin=True):
    default_dir = ROOT / ".local" if demo else ROOT / ".local/live"
    data_dir = Path(data_dir or os.environ.get("RACECOACH_DATA") or default_dir)
    from .backups import Backups
    backups = Backups(data_dir)
    if backups.database.is_file():
        # Kopia sprzed zmian nowej wersji. Zajęty folder (druga centrala) rozpozna później blokada instancji.
        backups.before_update()
    db = Database(data_dir / "racecoach.sqlite3")
    existing_mode = db.one("SELECT value FROM metadata WHERE key='installation_mode'")
    requested_mode = "demo" if demo else "live"
    inherited_demo = db.one("SELECT id FROM stations WHERE simulated=1 LIMIT 1")
    if (existing_mode and existing_mode["value"] != requested_mode) or (not demo and inherited_demo):
        db.close()
        raise RuntimeError("Ten folder danych należy do innego trybu. Oddziel dane demonstracyjne od rzeczywistych przez --data")
    with db.transaction() as c:
        c.execute("INSERT OR IGNORE INTO metadata VALUES ('installation_mode',?)", (requested_mode,))
    limiter = LoginLimiter()

    @asynccontextmanager
    async def lifespan(app):
        import asyncio
        instance = InstanceLock(data_dir / "server.lock")
        try:
            instance.acquire()
        except RuntimeError:
            db.close()
            raise
        tasks = []
        try:
            app.state.server_manager.recover(lambda run_id: bool(db.one(
                "SELECT id FROM runs WHERE id=? AND status NOT IN ('completed','interrupted')", (run_id,))))
            if bootstrap_admin and not db.one("SELECT id FROM users LIMIT 1"):
                token = "Trening2026!" if demo else new_token()[:20]
                email = "instruktor@demo.local" if demo else "instruktor@local"
                credentials = data_dir / "bootstrap.json"
                fd = os.open(credentials, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                if hasattr(os, "fchmod"):
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(dump({"email": email, "password": token, "demo": demo}))
                with db.transaction() as c:
                    c.execute("INSERT INTO users VALUES (?,?,?,?,?,?)",
                              (uid(), email, "Instruktor", "instructor", password_hash(token), time.time()))
            if demo:
                from .demo import seed, demo_loop
                seed(db)
                tasks.append(asyncio.create_task(demo_loop(db, app)))
            async def monitor_expirations():
                from .routes import expire_commands
                from .training import retry_autostarts
                from .trainings import tick
                while True:
                    expire_commands(db)
                    retry_autostarts(db, app.state.server_manager)
                    try:
                        tick(app, db)
                    except Exception:
                        logging.getLogger(__name__).exception("Kolejka treningów na zajęciach")
                    try:
                        await asyncio.to_thread(app.state.check_connections)
                    except Exception:
                        logging.getLogger(__name__).exception("Sprawdzanie połączenia stanowisk z serwerem gry")
                    await asyncio.sleep(1)
            tasks.append(asyncio.create_task(monitor_expirations()))
            async def daily_backup():
                while True:
                    await asyncio.sleep(60)
                    try:
                        await asyncio.to_thread(backups.daily)
                    except Exception:
                        logging.getLogger(__name__).exception("Codzienna kopia bazy")
            tasks.append(asyncio.create_task(daily_backup()))
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                app.state.server_manager.stop()
            finally:
                try:
                    db.close()
                finally:
                    instance.release()

    app = FastAPI(title="RaceCoach", version="0.1.0", lifespan=lifespan)
    app.state.db = db
    app.state.demo = demo
    app.state.data_dir = data_dir
    app.state.login_limiter = limiter
    app.state.backups = backups
    app.state.started = time.time()
    from .server_manager import ServerManager
    from .weather import record_server_status
    app.state.server_manager = ServerManager(data_dir)
    app.state.server_manager.listener = lambda change_id, state, detail: record_server_status(db, change_id, state, detail)

    @app.middleware("http")
    async def security_headers(request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return Response("Niedozwolone źródło żądania", status_code=403)
            length = request.headers.get("content-length")
            if length:
                try:
                    size = int(length)
                    if size < 0:
                        raise ValueError
                except ValueError:
                    return Response("Niepoprawna długość żądania", status_code=400)
                # Własny plik Custom Shaders Patch ma ponad 100 MB; limit i uprawnienia sprawdza sam adres.
                if size > 2_000_000 and request.url.path != "/api/packages/csp":
                    return Response("Zbyt duże żądanie", status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        # Dane zawsze świeże; w pamięci przeglądarki zostają tylko zdjęcia aut (nagłówek ustawia game_files).
        if request.url.path.startswith("/api") and response.headers.get("content-type") != "image/jpeg":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": "0.1.0"}

    @app.get("/api/ac/no-collisions.lua", include_in_schema=False)
    def no_collisions_script():
        # Pobierany przez CSP na stanowiskach w sesji grupowej bez kolizji; zawiera tylko stały skrypt.
        return Response((Path(__file__).with_name("ac") / "no_collisions.lua").read_text(encoding="utf-8"), media_type="text/x-lua")

    @app.get("/api/ac/weather-probe.lua", include_in_schema=False)
    def weather_probe_script():
        # Odczyt deszczu z gry na stanowisku w sesji grupowej (tylko odczyt, bez zmian w grze).
        return Response((Path(__file__).with_name("ac") / "weather_probe.lua").read_text(encoding="utf-8"), media_type="text/x-lua")

    @app.get("/api/ac/race-control.lua", include_in_schema=False)
    def race_control_script():
        # W wyścigu na AssettoServer: instruktor może zdjąć karę, którą nałożyła gra.
        return Response((Path(__file__).with_name("ac") / "race_control.lua").read_text(encoding="utf-8"), media_type="text/x-lua")

    @app.get("/api/meta")
    def meta():
        return {"demo": demo, "weather_bridge": demo or bool(os.getenv("RACECOACH_WEATHER_BRIDGE") and os.getenv("RACECOACH_WEATHER_TOKEN")),
                "demo_login": {"email": "instruktor@demo.local", "password": "Trening2026!"} if demo else None}

    def verify_login(body, key):
        """Konto dla poprawnego e-maila i hasła; wspólne dla panelu i ekranu stanowiska."""
        if not limiter.allow(key):
            raise HTTPException(429, "Zbyt wiele prób logowania. Spróbuj ponownie za 5 minut")
        account = db.one("SELECT * FROM users WHERE email=?", (body.email.strip().lower(),))
        if not account or not password_matches(body.password, account["password_hash"]):
            raise HTTPException(401, "Niepoprawny e-mail lub hasło")
        if is_archived(db, account["id"]):
            raise HTTPException(403, "To konto zostało wyłączone; skontaktuj się z instruktorem")
        return account

    app.state.verify_login = verify_login

    @app.post("/api/auth/login")
    def login(body: Login, request: Request, response: Response):
        account = verify_login(body, request.client.host if request.client else "local")
        token = new_token()
        with db.transaction() as c:
            c.execute("DELETE FROM auth_sessions WHERE expires<?", (time.time(),))
            c.execute("INSERT INTO auth_sessions VALUES (?,?,?)", (digest(token), account["id"], time.time() + 43200))
        response.set_cookie(COOKIE, token, max_age=43200, httponly=True, samesite="strict",
                            secure=os.getenv("RACECOACH_SECURE_COOKIES") == "1")
        return {**{k: account[k] for k in ("id", "email", "name", "role")}, "nickname": nickname(db, account["id"])}

    @app.get("/api/auth/me")
    def me(current=Depends(user)):
        return {**current, "nickname": nickname(db, current["id"])}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        with db.transaction() as c:
            c.execute("DELETE FROM auth_sessions WHERE token_hash=?", (digest(request.cookies.get(COOKIE, "")),))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/trainees")
    def trainees(current=Depends(user)):
        own = current["role"] == "trainee"
        rows = db.all(f"SELECT u.id,u.name,u.email,t.notes,u.created FROM trainees t JOIN users u ON t.user_id=u.id WHERE u.role='trainee' AND NOT {ARCHIVED}"
                      + (" AND u.id=?" if own else "") + " ORDER BY u.name", (current["id"],) if own else ())
        for row in rows:
            row["nickname"] = nickname(db, row["id"])
            if own:
                row["notes"] = ""   # notatki o kursancie są dla instruktora
        return rows

    @app.post("/api/trainees", status_code=201)
    def create_trainee(body: TraineeCreate, actor=Depends(instructor)):
        row_id = uid()
        try:
            with db.transaction() as c:
                c.execute("INSERT INTO users VALUES (?,?,?,?,?,?)", (row_id, body.email, body.name, "trainee", password_hash(body.password), time.time()))
                c.execute("INSERT INTO trainees VALUES (?,?)", (row_id, body.notes))
                set_settings(c, row_id, nickname=body.nickname)
                db.audit(actor["id"], "trainee.create", row_id, conn=c)
        except sqlite3.IntegrityError:
            raise HTTPException(409, email_taken(db, body.email))
        return {"id": row_id, "name": body.name, "email": body.email, "notes": body.notes}

    @app.get("/api/plans")
    def plans(current=Depends(user)):
        query = "SELECT p.*,u.name AS trainee_name FROM plans p JOIN users u ON u.id=p.trainee_id"
        args = ()
        if current["role"] == "trainee":
            query += " WHERE p.trainee_id=?"
            args = (current["id"],)
        else:
            query += f" WHERE NOT {ARCHIVED}"
        records = db.all(query + " ORDER BY p.created DESC", args)
        for p in records:
            p["items"] = db.all("SELECT * FROM plan_items WHERE plan_id=? ORDER BY sequence", (p["id"],))
            for item in p["items"]:
                item["criteria"] = json.loads(item["criteria"])
                item["targets"] = described(json.loads(item["targets"]))
                item.pop("before")
                # Kiedy trening naprawdę przejechano; termin w planie zostaje bez zmian.
                ridden = db.one("SELECT COUNT(*) AS n,MAX(created) AS last FROM attempts WHERE plan_item_id=? AND status='completed'", (item["id"],))
                item["rides"], item["last_ride"] = ridden["n"], ridden["last"]
        return records

    @app.post("/api/plans", status_code=201)
    def create_plan(body: PlanCreate, actor=Depends(instructor)):
        require_trainee(db, body.trainee_id)
        row_id = uid()
        with db.transaction() as c:
            c.execute("INSERT INTO plans VALUES (?,?,?,?)", (row_id, body.trainee_id, body.title, time.time()))
            db.audit(actor["id"], "plan.create", row_id, body.model_dump(), c)
        return {"id": row_id}

    @app.post("/api/plans/{plan_id}/items", status_code=201)
    def add_item(plan_id: str, body: PlanItemCreate, actor=Depends(instructor)):
        require_row(db, "plans", plan_id)
        usable_exercise(db, body.exercise_id)
        row_id = uid()
        with db.transaction() as c:
            sequence = c.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM plan_items WHERE plan_id=?", (plan_id,)).fetchone()[0]
            c.execute("INSERT INTO plan_items(id,plan_id,exercise_id,title,goal,criteria,mode,sequence,scheduled,targets) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (row_id, plan_id, body.exercise_id, body.title, body.goal, dump(body.criteria), body.mode, sequence, body.scheduled,
                       dump([t.model_dump() for t in body.targets])))
            db.audit(actor["id"], "plan.item.create", row_id, body.model_dump(), c)
        return {"id": row_id}

    @app.patch("/api/plan-items/{item_id}")
    def update_item(item_id: str, body: PlanItemUpdate, actor=Depends(instructor)):
        require_row(db, "plan_items", item_id)
        with db.transaction() as c:
            c.execute("UPDATE plan_items SET status=?,note=? WHERE id=?", (body.status, body.note.strip(), item_id))
            db.audit(actor["id"], "plan.item.status", item_id, body.model_dump(), c)
        return {"ok": True}

    from .station_tokens import TokenVault
    vault = TokenVault(data_dir)

    @app.post("/api/stations", status_code=201)
    def pair_station(body: StationCreate, actor=Depends(instructor)):
        row_id, token = uid(), new_token()
        with db.transaction() as c:
            c.execute("INSERT INTO stations(id,name,token_hash,simulated,created,description,token_secret) VALUES (?,?,?,?,?,?,?)",
                      (row_id, body.name.strip(), digest(token), 0, time.time(), body.description.strip(), vault.encrypt(row_id, token)))
            db.audit(actor["id"], "station.pair", row_id, conn=c)
        return {"id": row_id, "name": body.name.strip(), "token": token}

    def managed_station(station_id):
        row = db.one("SELECT * FROM stations WHERE id=? AND archived=0", (station_id,))
        if not row:
            raise HTTPException(404, "Nie znaleziono stanowiska")
        return row

    def busy(station_id):
        return db.one("SELECT id FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping','attention')",
                      (station_id,))

    @app.patch("/api/stations/{station_id}")
    def update_station(station_id: str, body: StationUpdate, actor=Depends(instructor)):
        managed_station(station_id)
        with db.transaction() as c:
            c.execute("UPDATE stations SET name=?,description=? WHERE id=?", (body.name.strip(), body.description.strip(), station_id))
            if "max_strength" in body.model_fields_set:
                c.execute("UPDATE stations SET max_strength=? WHERE id=?", (body.max_strength, station_id))
            db.audit(actor["id"], "station.update", station_id, body.model_dump(), c)
        return {"ok": True}

    @app.delete("/api/stations/{station_id}")
    def delete_station(station_id: str, actor=Depends(instructor)):
        """Usunięcie unieważnia token od razu. Stanowisko z historią przejazdów trafia do archiwum
        (przejazdy i analizy zostają), bez historii jest usuwane całkowicie."""
        row = managed_station(station_id)
        if row["simulated"]:
            raise HTTPException(409, "Stanowisk demonstracyjnych nie można usuwać")
        if busy(station_id):
            raise HTTPException(409, "Na stanowisku trwa albo czeka sesja – zakończ ją przed usunięciem")
        # Nieudane próby w nierozliczonej sesji: bez stanowiska nikt by ich nie zakończył, a kursant zostałby zablokowany.
        release_station(db, station_id)
        with db.transaction() as c:
            c.execute("UPDATE ride_requests SET status='cancelled',reason='Stanowisko usunięte',decided=? WHERE station_id=? AND status='pending'",
                      (time.time(), station_id))
            history = c.execute("SELECT id FROM attempts WHERE station_id=? LIMIT 1", (station_id,)).fetchone()
            c.execute("DELETE FROM station_queue WHERE station_id=?", (station_id,))
            c.execute("UPDATE class_members SET station_id=NULL WHERE station_id=?", (station_id,))
            c.execute("DELETE FROM station_sessions WHERE station_id=?", (station_id,))
            if history:
                c.execute("UPDATE commands SET status='rejected',result=? WHERE station_id=? AND status IN ('queued','accepted','running')",
                          (dump({"error": "Stanowisko usunięte"}), station_id))
                # Nowy losowy skrót bez zapisanego tokenu: dotychczasowy token przestaje działać.
                c.execute("UPDATE stations SET archived=1,token_hash=?,token_secret=NULL,last_seen=NULL WHERE id=?",
                          (digest(new_token()), station_id))
            else:
                for table in ("commands", "station_controls", "ride_requests"):
                    c.execute(f"DELETE FROM {table} WHERE station_id=?", (station_id,))
                c.execute("DELETE FROM stations WHERE id=?", (station_id,))
            db.audit(actor["id"], "station.archive" if history else "station.delete", station_id, {"name": row["name"]}, c)
        return {"ok": True, "archived": bool(history)}

    @app.get("/api/stations/{station_id}/token")
    def station_token(station_id: str, response: Response, actor=Depends(instructor)):
        row = managed_station(station_id)
        response.headers["Cache-Control"] = "no-store"
        if row["simulated"]:
            raise HTTPException(409, "Stanowisko demonstracyjne nie ma tokenu")
        if not row["token_secret"]:
            raise HTTPException(404, "Token tego stanowiska powstał przed zapisem do podglądu – wygeneruj nowy")
        try:
            token = vault.decrypt(station_id, row["token_secret"])
        except Exception:
            raise HTTPException(409, "Nie da się odczytać tokenu (inny klucz centrali) – wygeneruj nowy")
        db.audit(actor["id"], "station.token.view", station_id)
        return {"token": token}

    @app.post("/api/stations/{station_id}/disconnect")
    def disconnect_station(station_id: str, response: Response, actor=Depends(instructor)):
        """Włączone stanowisko samo kasuje adres i token. Wyłączonemu unieważniamy token, więc po starcie poprosi o nowy."""
        from .station_session import leave
        from .training import enqueue
        row = managed_station(station_id)
        if row["simulated"]:
            raise HTTPException(409, "Stanowiska demonstracyjnego nie da się odłączyć")
        if db.one("SELECT 1 FROM attempts WHERE station_id=? AND status IN ('preparing','ready','running','stopping')", (station_id,)):
            raise HTTPException(409, "Na stanowisku trwa jazda. Zakończ ją i spróbuj ponownie")
        online = bool(row["last_seen"]) and time.time() - row["last_seen"] < 12
        if online:
            state = json.loads(row["state"] or "{}")
            if "station.disconnect" not in state.get("capabilities", []):
                raise HTTPException(409, "Ta wersja programu stanowiska nie umie się odłączyć. Zaktualizuj ją albo wygeneruj nowy token")
            if state.get("game") != "idle" or state.get("replay"):
                raise HTTPException(409, "Na stanowisku działa gra. Zamknij ją i spróbuj ponownie")
            with db.transaction() as c:
                enqueue(c, station_id, "disconnect", {}, ttl=30)
                db.audit(actor["id"], "station.disconnect", station_id, conn=c)
        else:
            rotate_token(station_id, response, actor)
        leave(db, station_id, actor["id"])
        return {"online": online}

    @app.post("/api/stations/{station_id}/token")
    def rotate_token(station_id: str, response: Response, actor=Depends(instructor)):
        row = managed_station(station_id)
        response.headers["Cache-Control"] = "no-store"
        if row["simulated"]:
            raise HTTPException(409, "Stanowisko demonstracyjne nie ma tokenu")
        token = new_token()
        with db.transaction() as c:
            c.execute("UPDATE stations SET token_hash=?,token_secret=? WHERE id=?",
                      (digest(token), vault.encrypt(station_id, token), station_id))
            db.audit(actor["id"], "station.token.rotate", station_id, conn=c)
        return {"token": token}

    @app.get("/api/stations")
    def list_stations(actor=Depends(instructor)):
        from .agent_update import version_state
        from .station_session import current as signed_in
        records = db.all("SELECT id,name,description,simulated,last_seen,state,max_strength,token_secret IS NOT NULL AS token_stored "
                         "FROM stations WHERE archived=0 ORDER BY name")
        for row in records:
            row["token_stored"] = bool(row["token_stored"])
            row["state"] = json.loads(row["state"])
            row["session"] = signed_in(db, row["id"])
            row["online"] = row["last_seen"] is not None and time.time() - row["last_seen"] < 12
            row["version"] = "" if row["simulated"] else version_state(row["state"], app.state.agent_build)
            row["attempt"] = db.one("SELECT a.id,a.trainee_id,u.name AS trainee_name,a.run_id FROM attempts a JOIN users u ON u.id=a.trainee_id WHERE a.station_id=? AND a.status IN ('preparing','ready','running','stopping','attention') ORDER BY a.created DESC LIMIT 1", (row["id"],))
            queue_of = getattr(app.state, "queue_of", None)
            row["queue"] = queue_of(row["id"]) if queue_of else []
            app.state.describe_station(row)
        return records

    @app.get("/api/commands")
    def commands(actor=Depends(instructor)):
        rows = db.all("SELECT c.id,c.station_id,c.kind,c.status,c.created,c.expires,c.result,"
                      "json_remove(c.payload,'$.scenario.track.geometry','$.coach','$.controls') AS payload,s.name AS station_name FROM commands c JOIN stations s ON s.id=c.station_id WHERE c.kind!='controls_devices' ORDER BY c.created DESC LIMIT 100")
        for row in rows:
            row["payload"] = json.loads(row["payload"])
            row["result"] = json.loads(row["result"])
        return rows

    @app.get("/api/audit")
    def audit(actor=Depends(instructor)):
        rows = db.all("SELECT * FROM audit ORDER BY created DESC LIMIT 100")
        for row in rows:
            row["detail"] = json.loads(row["detail"])
        return rows

    # Feature routers are registered before the built frontend fallback.
    from .routes import register_routes
    register_routes(app, db)
    from .manage import register_manage
    from .rides import register_rides
    from .training import release_station
    register_accounts(app, db)
    register_manage(app, db)
    register_rides(app, db)
    from .references import register_references
    register_references(app, db)
    from .backups import register_backups
    register_backups(app, db)
    from .summary import register_summary
    register_summary(app, db)
    from .progress import register_progress
    register_progress(app, db)
    from .classes import register_classes
    register_classes(app, db)
    from .hall import register_hall
    register_hall(app, db)
    from .intercom import register_intercom
    register_intercom(app, db)
    from .game_files import register_game_files
    register_game_files(app, db)
    # Sesje zostawione przez stanowiska usunięte w starszej wersji blokowały kursantów – rozliczamy je przy starcie.
    for row in db.all("SELECT id FROM stations WHERE archived=1"):
        release_station(db, row["id"])

    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="panel")
    return app
