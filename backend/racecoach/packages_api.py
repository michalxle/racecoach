"""Instalacja pakietów stanowisk z panelu: zlecenia, postęp, restart programu stanowiska, własny plik CSP i serwer grupowy."""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .agent_update import version_state
from .app import instructor, require_row, station
from .controls import station_profile
from .db import dump
from .group_server import GroupServer, ReachTest
from .models import GroupServerUpdate, PackagesInstall
from .packages import CATALOG, CSP_LIMIT, MOD_LIMIT, PackageError, PackageStore, python_libraries
from .readiness import ONLINE_S, readiness

log = logging.getLogger(__name__)
INSTALL_TTL = 3600
INSTALLING = ("install_packages", "update_agent", "restart_agent")
NAMES = {"libraries": "Biblioteki (nakładki, głos, ściszanie, baza DD)", "csp": "Custom Shaders Patch", "apps": "Aplikacje RaceCoach w grze",
         "ddcontrol": "Sterownik bazy DD", "voice-pack": "Nagrane frazy trenera", "agent": "Program stanowiska"}
ORDER = ("agent", "libraries", "csp", "apps", "ddcontrol", "voice-pack")


def installing(db, station_id):
    """Trwające zlecenie instalacji albo restartu stanowiska (w tym czasie nie można zacząć jazdy)."""
    marks = ",".join("?" * len(INSTALLING))
    return db.one(f"SELECT id,kind,status,created FROM commands WHERE station_id=? AND kind IN ({marks}) AND status IN ('queued','accepted','running') "
                  "AND expires>? ORDER BY created LIMIT 1", (station_id, *INSTALLING, time.time()))


def mod_state(state, mod):
    """Czy tor albo auto z centrali jest w grze na stanowisku: "missing", "outdated" (inna wersja z RaceCoach), "ok" albo "unknown"."""
    catalog = state.get("catalog")
    if not catalog:
        return "unknown"
    present = {":".join(c.lower().split(":")[:2]) for c in catalog}
    ours, worst = (state.get("packages") or {}).get("mods") or {}, "ok"
    for i in mod["items"]:
        key = f"{i['kind']}:{i['id']}"
        if key.lower() not in present:
            return "missing"
        if ours.get(key) not in (None, mod["sha256"]):
            worst = "outdated"
    return worst


class Installer:
    """Przygotowanie plików na centrali w tle; samą instalację robi stanowisko (polecenie install_packages)."""

    def __init__(self, app, db, store):
        self.app, self.db, self.store = app, db, store
        self.jobs = {}          # stanowisko → {"state": "preparing"|"failed", "text", "percent", "error", "at"}
        self.lock = threading.Lock()

    def start(self, stations, wanted, csp, ddcontrol, actor_id, mods=None):
        ids = [s["id"] for s in stations]
        with self.lock:
            for s in stations:
                if (self.jobs.get(s["id"]) or {}).get("state") == "preparing" or installing(self.db, s["id"]):
                    raise HTTPException(409, f"{s['name']}: instalacja już trwa")
            for station_id in ids:
                self.jobs[station_id] = {"state": "preparing", "text": "Centrala przygotowuje pliki", "percent": None, "error": "", "at": time.time()}
        threading.Thread(target=self.work, args=(stations, wanted, csp, ddcontrol, actor_id, mods or {}), daemon=True, name="packages").start()

    def set(self, ids, **values):
        with self.lock:
            for station_id in ids:
                self.jobs[station_id] = {"error": "", "percent": None, "at": time.time(), **values}

    def work(self, stations, wanted, csp, ddcontrol, actor_id, mods):
        from .training import enqueue
        prepared, errors, recordings = {}, {}, {}

        def get(key, text, load):
            """Każdy plik przygotowujemy raz, także dla wielu stanowisk; błąd jednego pakietu nie zatrzymuje pozostałych."""
            if key not in prepared and key not in errors:
                waiting = [s["id"] for s in stations if (self.jobs.get(s["id"]) or {}).get("state") == "preparing"]
                try:
                    prepared[key] = load(lambda p: self.set(waiting, state="preparing", text=text, percent=p))
                except Exception as exc:
                    if not isinstance(exc, PackageError):
                        log.exception("Nie przygotowano pakietu %s", key)
                    errors[key] = str(exc)
            return prepared.get(key)
        for s in stations:
            state = json.loads(s["state"] or "{}")
            items, failed, needs = [], [], wanted[s["id"]]
            python = (state.get("packages") or {}).get("python", "3.12")

            def entry(row):
                return {k: row[k] for k in ("file", "sha256", "size")}
            # Nagrywanie fraz trwa kilka minut, więc nie wstrzymuje pakietów potrzebnych do jazdy (druga część niżej).
            for name in (n for n in ORDER if n in needs and n not in ("agent", "voice-pack")):
                try:
                    if name == "libraries":
                        files = python_libraries(("overlay", "voice", "ducking", "base"), python)
                        if not files:
                            raise PackageError(f"Na stanowisku jest Python {python}, dla którego nie ma gotowych bibliotek. Zainstaluj na nim Python 3.12 "
                                               "i uruchom START-Stanowisko.bat -Reinstall")
                        total = sum(f["size"] for f in files)
                        done = 0
                        for f in files:
                            if get(f["sha256"], "Centrala pobiera biblioteki", lambda p, f=f, done=done: self.store.ensure(
                                    f, "library", lambda q: p(round((done + f["size"] * q / 100) * 100 / total)))) is None:
                                raise PackageError(errors[f["sha256"]])
                            done += f["size"]
                        items.append({"id": name, "name": NAMES[name], "files": [{**entry(f), "group": f["group"], "name": f["name"]} for f in files]})
                        continue
                    if name == "csp":
                        # Stanowiska mogą mieć różne wersje: z samym WeatherFX albo z RainFX.
                        row = get("csp:" + csp[s["id"]], "Centrala pobiera Custom Shaders Patch", lambda p: self.store.csp_entry(csp[s["id"]], p))
                    elif name == "ddcontrol":
                        row = get("ddcontrol", "Centrala pobiera sterownik bazy DD", lambda p: self.store.ddcontrol_entry(ddcontrol))
                    else:
                        items.append({"id": name, "name": NAMES[name]})
                        continue
                    if row is None:
                        raise PackageError(errors["csp:" + csp[s["id"]] if name == "csp" else name])
                    extra = {"commit": row["commit"], "version": row["version"]} if name == "ddcontrol" else {}
                    items.append({"id": name, "name": NAMES[name], "files": [entry(row)], **extra})
                except PackageError as exc:
                    failed.append(f"{NAMES[name]}: {exc}")
            items += [{"id": "mod", "name": m["name"], "files": [entry(m)], "items": m["items"]} for m in mods.get(s["id"], [])]
            with self.db.transaction() as c:
                if "agent" in needs:
                    enqueue(c, s["id"], "update_agent", self.app.state.agent_order, ttl=600)
                if items:
                    enqueue(c, s["id"], "install_packages", {"items": items}, ttl=INSTALL_TTL)
                self.db.audit(actor_id, "packages.install", s["id"], {"items": [i["id"] for i in items], "agent": "agent" in needs, "failed": failed}, c)
            if "voice-pack" in needs:
                recordings[s["id"]] = failed
            elif failed:
                # Reszta pakietów i tak się instaluje; błąd centrali zostaje widoczny razem z wynikiem stanowiska.
                self.set([s["id"]], state="failed", text="", error="; ".join(failed))
            else:
                with self.lock:
                    self.jobs.pop(s["id"], None)
        if recordings:
            self.set(recordings, state="preparing", text="Centrala nagrywa frazy trenera (jednorazowo, kilka minut)")
            pack = get("voice-pack", "Centrala nagrywa frazy trenera (jednorazowo, kilka minut)", self.store.ensure_voice_pack)
            for station_id, failed in recordings.items():
                if pack:
                    order = {"id": "voice-pack", "name": NAMES["voice-pack"], "files": [{k: pack[k] for k in ("file", "sha256", "size")}]}
                    with self.db.transaction() as c:
                        enqueue(c, station_id, "install_packages", {"items": [order]}, ttl=INSTALL_TTL)
                else:
                    failed.append(f"{NAMES['voice-pack']}: {errors['voice-pack']}")
                if failed:
                    self.set([station_id], state="failed", text="", error="; ".join(failed))
                else:
                    with self.lock:
                        self.jobs.pop(station_id, None)

    def status(self, row):
        """Postęp albo ostatni wynik dla karty stanowiska."""
        job = self.jobs.get(row["id"])
        active = installing(self.db, row["id"])
        if job and job["state"] == "preparing" and not active:
            return {"state": "running", "text": job["text"], "percent": job["percent"], "error": "", "results": []}
        if active:
            live = row["state"].get("install") or {}
            if live and active["status"] == "running":
                text = f"{live.get('name')}: {live.get('step', '').lower()}"
            elif active["kind"] == "install_packages":
                text = "Czeka na stanowisko"
            else:
                text = "Aktualizacja programu stanowiska" if active["kind"] == "update_agent" else "Ponowne uruchamianie programu stanowiska"
            return {"state": "running", "text": text, "percent": live.get("percent"), "error": "", "results": []}
        marks = ",".join("?" * len(INSTALLING))
        last = self.db.one(f"SELECT kind,status,result,created FROM commands WHERE station_id=? AND kind IN ({marks}) ORDER BY created DESC,rowid DESC LIMIT 1",
                           (row["id"], *INSTALLING))
        central = job["error"] if job and time.time() - job["at"] < 3600 else ""
        if not last or time.time() - last["created"] > 3600:
            return {"state": "failed", "text": "", "percent": None, "error": central, "results": []} if central else None
        result = json.loads(last["result"] or "{}")
        ok = last["status"] == "succeeded"
        if result.get("restarting") and not row["online"]:
            return {"state": "running", "text": "Stanowisko uruchamia się ponownie", "percent": None, "error": "", "results": result.get("results", [])}
        errors = [] if ok else [result.get("error") or "Stanowisko nie odpowiedziało na czas"]
        return {"state": "done" if ok and not central else "failed", "text": {"restart_agent": "Program stanowiska uruchomiony ponownie",
                "update_agent": "Program stanowiska zaktualizowany"}.get(last["kind"], "Instalacja zakończona") if ok else "", "percent": None,
                "error": "; ".join(e for e in errors + [central] if e), "results": result.get("results", []), "finished": last["created"]}


def register_packages(app, db):
    store = PackageStore(app.state.data_dir)
    group = GroupServer(db, app.state.data_dir, app.state.server_manager, store)
    installer = Installer(app, db, store)
    app.state.package_store, app.state.group_server, app.state.installer = store, group, installer
    checks = app.state.server_checks = {}       # stanowisko → wynik sprawdzenia połączenia z serwerem gry
    reach = {"test": None, "until": 0}

    def weather_choice(station_id):
        """Wybrana pogoda w grze: weatherfx, rainfx albo None (bez wyboru: deszcz, gdy centrala ma taką wersję)."""
        row = db.one("SELECT value FROM settings WHERE key=?", ("weather:" + station_id,))
        return json.loads(row["value"]) if row else None

    def describe(row):
        """Uzupełnia wiersz listy stanowisk: gotowość, postęp i wersja."""
        check = checks.get(row["id"])
        pack = store.voice_pack()
        row["readiness"] = readiness(row["state"], row["online"], row["version"], group.status(),
                                     check if check and check.get("host") == group.host() else None, pack["sha256"] if pack else None,
                                     station_profile(db, row["id"]), store.csp_default(weather_choice(row["id"])))
        row["weather_choice"] = weather_choice(row["id"])
        row["mods"] = [] if row["simulated"] else [{"sha256": m["sha256"], "name": m["name"], "state": mod_state(row["state"], m)} for m in store.mods()]
        row["install"] = installer.status(row)
    app.state.describe_station = describe

    def free(source):
        state = json.loads(source["state"] or "{}")
        if source["simulated"]:
            raise HTTPException(409, f"{source['name']}: stanowisko demonstracyjne nie ma pakietów")
        if not source["last_seen"] or time.time() - source["last_seen"] > ONLINE_S:
            raise HTTPException(409, f"{source['name']}: stanowisko jest offline – włącz je i spróbuj ponownie")
        if state.get("game") != "idle" or state.get("replay") or db.one("SELECT id FROM attempts WHERE station_id=? AND status IN "
                                                                        "('preparing','ready','running','stopping','attention')", (source["id"],)):
            raise HTTPException(409, f"{source['name']}: poczekaj na koniec jazdy i zamknięcie gry")
        return state

    @app.get("/api/packages")
    def overview(actor=Depends(instructor)):
        pack = store.voice_pack()
        return {"csp": store.csp_list(), "csp_page": CATALOG["csp"]["page"], "voice_pack": {"ready": bool(pack), "count": pack["count"] if pack else 0},
                "mods": store.mods(), "server": group.status()}

    @app.get("/api/packages/ddcontrol")
    def ddcontrol(actor=Depends(instructor)):
        versions, error = store.ddcontrol_versions()
        return {"versions": versions, "error": error, "page": CATALOG["ddcontrol"]["page"]}

    @app.post("/api/packages/install", status_code=202)
    def install(body: PackagesInstall, actor=Depends(instructor)):
        """Bez listy pakietów instaluje wszystko, czego stanowisku brakuje („Przygotuj stanowisko”)."""
        stations, wanted, skipped, mods, versions = [], {}, [], {}, {}
        if body.weather == "rainfx" and not store.csp_default()["rain"]:
            raise HTTPException(409, "Centrala nie ma jeszcze wersji z RainFX. Pobierz plik .zip z Patreona autora i dodaj go w „Pakiety i serwer”")
        picked = [m for m in store.mods() if m["sha256"] in (body.mods or [])]
        if body.mods and not picked:
            raise HTTPException(409, "Tego pliku nie ma już w centrali – dodaj go ponownie")
        for station_id in dict.fromkeys(body.station_ids):
            source = require_row(db, "stations", station_id)
            try:
                state = free(source)
                if "packages" not in state.get("capabilities", []) and "agent.update" not in state.get("capabilities", []):
                    raise HTTPException(409, f"{source['name']}: ta wersja programu stanowiska nie przyjmuje pakietów. Skopiuj na ten komputer nowy folder RaceCoach "
                                             "i uruchom START-Stanowisko.bat")
                if "packages" in state.get("capabilities", []) and not state.get("packages"):
                    raise HTTPException(409, f"{source['name']}: stanowisko jeszcze sprawdza pakiety – spróbuj za chwilę")
            except HTTPException as exc:
                if len(body.station_ids) == 1:
                    raise
                skipped.append(exc.detail)
                continue
            default = store.csp_default(body.weather or weather_choice(station_id))
            version = version_state(state, app.state.agent_build)
            pack = store.voice_pack()
            missing = set(readiness(state, True, version, group.status(), voice_pack=pack["sha256"] if pack else None, csp=default)["missing"])
            chosen = set(body.items) if body.items is not None else set() if body.mods else missing
            if body.weather:
                chosen = {"csp"}
            if "rain" in chosen:        # deszcz jest częścią Custom Shaders Patch w wersji dodanej przez instruktora
                chosen = chosen - {"rain"} | {"csp"}
            wants = [m for m in picked if mod_state(state, m) in ("missing", "outdated")]
            if wants and "packages.mods" not in state.get("capabilities", []):
                skipped.append(f"{source['name']}: najpierw zaktualizuj program stanowiska, bo ta wersja nie przyjmuje torów i aut")
                continue
            if "packages" not in state.get("capabilities", []):
                # Starszy program: najpierw aktualizacja, po niej stanowisko zgłosi, czego mu brakuje.
                chosen &= {"agent"}
                chosen |= {"agent"}
            if "agent" in chosen and version != "different":
                chosen.discard("agent")
            if not chosen and not wants:
                skipped.append(f"{source['name']}: niczego nie brakuje")
                continue
            stations.append(source)
            versions[source["id"]] = body.csp or default["sha256"]
            wanted[source["id"]], mods[source["id"]] = chosen, wants
        if not stations:
            raise HTTPException(409, "; ".join(skipped) or "Nie ma czego instalować")
        if body.weather:
            with db.transaction() as c:
                for s in stations:
                    c.execute("INSERT OR REPLACE INTO settings VALUES (?,?,?)", ("weather:" + s["id"], dump(body.weather), time.time()))
        installer.start(stations, wanted, versions, body.ddcontrol, actor["id"], mods)
        return {"stations": len(stations), "skipped": skipped, "items": {k: [NAMES[n] for n in ORDER if n in v] + [m["name"] for m in mods[k]] for k, v in wanted.items()}}

    @app.post("/api/stations/{station_id}/restart", status_code=202)
    def restart(station_id: str, actor=Depends(instructor)):
        from .training import enqueue
        source = require_row(db, "stations", station_id)
        state = free(source)
        if "packages" not in state.get("capabilities", []):
            raise HTTPException(409, "Ta wersja programu stanowiska nie umie uruchomić się ponownie sama – zaktualizuj ją")
        if installing(db, station_id):
            raise HTTPException(409, "Poczekaj na koniec instalacji")
        with db.transaction() as c:
            enqueue(c, station_id, "restart_agent", {}, ttl=120)
            db.audit(actor["id"], "station.restart", station_id, conn=c)
        return {"ok": True}

    @app.post("/api/stations/{station_id}/check", status_code=202)
    def check(station_id: str, actor=Depends(instructor)):
        from .training import enqueue
        source = require_row(db, "stations", station_id)
        free(source)
        with db.transaction() as c:
            enqueue(c, station_id, "check_packages", {}, ttl=120)
        checks.pop(station_id, None)
        return {"ok": True}

    # ------------------------------------------------------------------ własne pliki: CSP z deszczem, tory i auta
    async def receive(request, limit, add, too_big):
        """Plik z przeglądarki na dysk (bywa większy niż pamięć), potem sprawdzenie i dodanie do magazynu."""
        if int(request.headers.get("content-length") or 0) > limit:
            raise HTTPException(413, too_big)
        store.folder.mkdir(parents=True, exist_ok=True)
        temporary, size = store.folder / f"upload-{uuid.uuid4().hex}.part", 0
        try:
            with temporary.open("wb") as f:
                async for block in request.stream():
                    size += len(block)
                    if size > limit:
                        raise HTTPException(413, too_big)
                    f.write(block)
            from starlette.concurrency import run_in_threadpool
            return await run_in_threadpool(add, temporary)
        except PackageError as exc:
            raise HTTPException(422, str(exc))
        except OSError as exc:
            raise HTTPException(507, f"Centrala nie zapisała pliku: {exc.strerror or exc}")
        finally:
            temporary.unlink(missing_ok=True)

    @app.post("/api/packages/csp", status_code=201)
    async def upload_csp(request: Request, name: str = "", actor=Depends(instructor)):
        added = await receive(request, CSP_LIMIT, lambda path: store.add_csp(path, name or "własny plik"), "Plik jest za duży jak na Custom Shaders Patch")
        db.audit(actor["id"], "packages.csp_added", added["sha256"], {"name": name[:120], "version": added["version"], "rain": added["rain"]})
        return added

    @app.post("/api/packages/mods", status_code=201)
    async def upload_mod(request: Request, name: str = "", actor=Depends(instructor)):
        added = await receive(request, MOD_LIMIT, lambda path: store.add_mod(path, name), "Plik jest za duży (ponad 3 GB)")
        db.audit(actor["id"], "packages.mod_added", added["sha256"], {"name": added["name"], "items": added["items"]})
        return added

    @app.delete("/api/packages/mods/{sha}")
    def delete_mod(sha: str, actor=Depends(instructor)):
        try:
            store.remove_mod(sha)
        except PackageError as exc:
            raise HTTPException(409, str(exc))
        db.audit(actor["id"], "packages.mod_removed", sha)
        return {"ok": True}

    @app.delete("/api/packages/csp/{sha}")
    def delete_csp(sha: str, actor=Depends(instructor)):
        try:
            store.remove_csp(sha)
        except PackageError as exc:
            raise HTTPException(409, str(exc))
        db.audit(actor["id"], "packages.csp_removed", sha)
        return {"ok": True}

    @app.get("/api/agent/packages/{sha}")
    def package_file(sha: str, source=Depends(station)):
        path = store.path(sha)
        if not path:
            raise HTTPException(404, "Nie ma takiej paczki")
        return FileResponse(path, media_type="application/octet-stream")

    # ------------------------------------------------------------------ serwer grupowy
    @app.post("/api/server/install", status_code=202)
    def install_server(actor=Depends(instructor)):
        try:
            group.install(actor["id"])
        except PackageError as exc:
            raise HTTPException(409, str(exc))
        return {"ok": True}

    @app.put("/api/server")
    def update_server(body: GroupServerUpdate, actor=Depends(instructor)):
        manager = app.state.server_manager
        if manager.process is not None and manager.process.poll() is None:
            raise HTTPException(409, "Trwa sesja grupowa – zakończ ją przed zmianą serwera")
        if body.enabled and not group.exe.is_file():
            raise HTTPException(409, "Najpierw zainstaluj AssettoServer")
        group.save(actor["id"], enabled=body.enabled, host=body.host)
        checks.clear()
        return group.status()

    # ------------------------------------------------------------------ połączenie stanowisk z serwerem
    def check_connections():
        """Wolne stanowiska, których połączenia z bieżącym adresem serwera jeszcze nie sprawdzono (wołane co sekundę)."""
        now = time.time()
        host, status = group.host(), group.status()
        ports = status["ports"]
        pending = []
        if status["configured"]:
            for source in db.all("SELECT * FROM stations WHERE archived=0 AND simulated=0"):
                state = json.loads(source["state"] or "{}")
                known = checks.get(source["id"])
                if "packages" in state.get("capabilities", []) and source["last_seen"] and now - source["last_seen"] < ONLINE_S \
                        and state.get("game") == "idle" and (not known or known.get("host") != host or (known.get("blocked") and now - known["at"] > 120)) \
                        and not installing(db, source["id"]):
                    pending.append(source["id"])
        for command in db.all("SELECT station_id,status,result FROM commands WHERE kind='check_server' AND status NOT IN ('queued','accepted','running') AND created>?", (now - 90,)):
            result = json.loads(command["result"] or "{}")
            known = checks.get(command["station_id"])
            if known and known.get("waiting") and (command["status"] != "succeeded" or result.get("host") == known["host"]):
                checks[command["station_id"]] = {"host": known["host"], "blocked": result.get("blocked") or [], "at": now,
                                                 "error": "" if command["status"] == "succeeded" else "Stanowisko nie wykonało sprawdzenia"}
        manager = app.state.server_manager
        if pending and not (group.job and group.job["state"] == "running") and (manager.process is None or manager.process.poll() is not None):
            if reach["test"] is None:
                try:
                    reach["test"] = ReachTest(ports["tcp"], ports["udp"])
                except PackageError as exc:
                    for station_id in pending:
                        checks[station_id] = {"host": host, "blocked": [], "error": str(exc), "at": now}
                    return
            from .training import enqueue
            with db.transaction() as c:
                for station_id in pending:
                    checks[station_id] = {"host": host, "blocked": [], "at": now, "waiting": True, "error": ""}
                    enqueue(c, station_id, "check_server", {"host": host, **ports}, ttl=40)
            reach["until"] = now + 45
        if reach["test"] and (now > reach["until"] or not any(v.get("waiting") for v in checks.values())):
            reach["test"].close()
            reach["test"] = None

    def release_ports():
        """Tuż przed startem sesji grupowej porty muszą być wolne dla serwera gry."""
        if reach["test"]:
            reach["test"].close()
            reach["test"] = None
    app.state.check_connections, app.state.release_server_ports = check_connections, release_ports
    group.release = release_ports
