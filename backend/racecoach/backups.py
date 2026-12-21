"""Kopie bazy danych: codzienne, przed aktualizacją centrali i na żądanie, z odtwarzaniem w panelu.

Kopia to jeden plik SQLite w folderze ``backups`` obok bazy i – jeśli instruktor wskaże – w drugim folderze (pendrive, dysk
sieciowy, folder OneDrive). Nazwa niesie rodzaj i czas: ``racecoach-20261220-031500-daily.sqlite3``. Zostaje 14 ostatnich
kopii dziennych, po jednej z 8 wcześniejszych tygodni, 5 sprzed aktualizacji, 5 sprzed odtworzenia i wszystkie ręczne.

Plik klucza tokenów stanowisk nie wchodzi do kopii (station_tokens.py), więc kopia nie ujawnia tokenów. Ustawienia i ostatni
błąd kopii są poza bazą: odtworzenie starszych danych ich nie cofa.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import Field

from .accounts import ACTIVE_ATTEMPT
from .db import SCHEMA_VERSION, dump
from .models import Model

log = logging.getLogger("racecoach.backups")
NAME = re.compile(r"racecoach-(\d{8}-\d{6})-(daily|update|manual|restore)\.sqlite3")
DAILY, WEEKLY, KEEP_OTHER = 14, 8, 5
WARN_AFTER = 2 * 86400        # tyle bez udanej kopii dziennej to ostrzeżenie w panelu
# Co pokazać przed odtworzeniem: (nazwa, tabela, klucz).
COMPARED = (("przejazdy", "attempts", "id"), ("okrążenia", "laps", "attempt_id||':'||lap_no"), ("kursanci", "trainees", "user_id"),
            ("plany", "plans", "id"), ("scenariusze", "exercises", "id"), ("stanowiska", "stations", "id"))


class BackupSettings(Model):
    second: str = Field(default="", max_length=400)


class RestoreIn(Model):
    password: str = Field(max_length=200)


def snapshot(source_path, target):
    """Spójna kopia działającej bazy (z danymi z WAL) zapisana pod docelową nazwą dopiero w całości."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    size = sum(p.stat().st_size for p in (Path(source_path), Path(str(source_path) + "-wal")) if p.exists())
    if shutil.disk_usage(target.parent).free < size + 50_000_000:
        raise OSError("za mało wolnego miejsca na dysku")
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    source = sqlite3.connect(Path(source_path).resolve().as_uri() + "?mode=ro", uri=True)
    copy = sqlite3.connect(part)
    try:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")
        if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise OSError("kopia nie przeszła sprawdzenia")
    finally:
        copy.close()
        source.close()
    os.replace(part, target)


def server_build():
    """Skrót programu centrali – zmienia się przy każdej aktualizacji."""
    digest = hashlib.sha256()
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        digest.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def outdated(names, today=None):
    """Nazwy kopii do usunięcia z jednego folderu."""
    groups = {}
    for name in sorted(names, reverse=True):
        match = NAME.fullmatch(name)
        if match:
            groups.setdefault(match[2], []).append((datetime.strptime(match[1], "%Y%m%d-%H%M%S"), name))
    keep, days, weeks = set(), [], []
    for when, name in groups.get("daily", []):
        day, week = when.date(), when.isocalendar()[:2]
        if len(days) < DAILY:
            if day not in days:
                days.append(day)
                keep.add(name)
        elif week not in weeks and len(weeks) < WEEKLY:
            weeks.append(week)
            keep.add(name)
    for kind in ("update", "restore"):
        keep.update(name for _, name in groups.get(kind, [])[:KEEP_OTHER])
    return [name for kind, rows in groups.items() if kind != "manual" for _, name in rows if name not in keep]


class Backups:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.database = self.data_dir / "racecoach.sqlite3"
        self.folder = self.data_dir / "backups"
        self.file = self.folder / "stan.json"
        self.lock = threading.Lock()

    def state(self):
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_state(self, **values):
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".tmp")
        part.write_text(dump({**self.state(), **values}), encoding="utf-8")
        os.replace(part, self.file)

    def folders(self):
        second = self.state().get("second")
        return {"main": self.folder, **({"second": Path(second)} if second else {})}

    def make(self, kind):
        """Nowa kopia we wszystkich folderach; zwraca jej nazwę. Błąd drugiego folderu nie psuje kopii na centrali."""
        with self.lock:
            stamp = time.time()
            while (self.folder / (name := f"racecoach-{datetime.fromtimestamp(stamp):%Y%m%d-%H%M%S}-{kind}.sqlite3")).exists():
                stamp += 1
            try:
                snapshot(self.database, self.folder / name)
            except (OSError, sqlite3.Error) as exc:
                self.save_state(error=f"Kopia się nie udała: {exc}")
                raise
            error = ""
            second = self.folders().get("second")
            if second:
                try:
                    if not second.is_dir():
                        raise OSError("folder jest niedostępny")
                    part = (second / name).with_suffix(".part")
                    shutil.copyfile(self.folder / name, part)
                    os.replace(part, second / name)
                except OSError as exc:
                    error = f"Kopia jest na centrali, ale nie w drugim folderze ({second}): {exc}"
            self.save_state(error=error, last=time.time(), **({"last_daily": time.time()} if kind == "daily" else {}))
            for folder in self.folders().values():
                for old in outdated(p.name for p in folder.glob("racecoach-*.sqlite3")) if folder.is_dir() else []:
                    (folder / old).unlink(missing_ok=True)
            return name

    def daily(self):
        """Kopia dzienna, jeśli dziś jej jeszcze nie było. Po błędzie kolejna próba za godzinę."""
        state, now = self.state(), time.time()
        if datetime.fromtimestamp(state.get("last_daily", 0)).date() == datetime.fromtimestamp(now).date() or now - state.get("tried", 0) < 3600:
            return
        self.save_state(tried=now)
        self.make("daily")

    def before_update(self):
        """Przed otwarciem bazy przez nową wersję centrali, zanim zmieni ona układ tabel."""
        build, previous = server_build(), self.state().get("build")
        if previous == build:
            return
        try:
            self.make("update")
            self.save_state(build=build)
        except (OSError, sqlite3.Error) as exc:
            log.error("Kopia przed aktualizacją się nie udała: %s", exc)

    def listing(self):
        found = {}
        for place, folder in self.folders().items():
            for path in folder.glob("racecoach-*.sqlite3") if folder.is_dir() else []:
                match = NAME.fullmatch(path.name)
                if match:
                    row = found.setdefault(path.name, {"name": path.name, "kind": match[2], "places": [], "size": path.stat().st_size,
                                                       "created": datetime.strptime(match[1], "%Y%m%d-%H%M%S").timestamp()})
                    row["places"].append(place)
        return sorted(found.values(), key=lambda r: -r["created"])

    def path(self, name):
        if NAME.fullmatch(name):
            for folder in self.folders().values():
                if (folder / name).is_file():
                    return folder / name
        raise HTTPException(404, "Nie ma już takiej kopii")


def open_copy(path, mode):
    """Kopia otwarta tylko do odczytu, sprawdzona: cała, z tej samej albo starszej wersji i z tego samego trybu."""
    try:
        source = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            if source.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("plik jest uszkodzony")
            version = source.execute("PRAGMA user_version").fetchone()[0]
            kind = source.execute("SELECT value FROM metadata WHERE key='installation_mode'").fetchone()
        except sqlite3.Error:
            source.close()
            raise
    except sqlite3.Error as exc:
        raise HTTPException(422, f"Tej kopii nie da się odczytać: {exc}")
    if version > SCHEMA_VERSION or not kind or kind[0] != mode:
        source.close()
        raise HTTPException(409, "Ta kopia pochodzi z nowszej wersji centrali – najpierw ją zaktualizuj" if version > SCHEMA_VERSION
                            else "Ta kopia pochodzi z innego trybu (demonstracyjnego albo zwykłego)")
    return source


def compare(db, source):
    """Ile danych zniknie, a ile wróci po odtworzeniu kopii."""
    rows, tables = [], {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for title, table, key in COMPARED:
        old = {r[0] for r in source.execute(f"SELECT {key} FROM {table}")} if table in tables else set()
        new = {r["k"] for r in db.all(f"SELECT {key} AS k FROM {table}")}
        rows.append({"name": title, "lost": len(new - old), "back": len(old - new)})
    return rows


def restore(db, source):
    """Podmienia zawartość działającej bazy. Stanowiska zachowują obecne tokeny, a wszyscy logują się od nowa."""
    with db.lock:
        stations = db.all("SELECT * FROM stations")
        db.connection.commit()
        source.backup(db.connection)
        db.migrate()
        with db.transaction() as c:
            known = {r["id"]: dict(r) for r in c.execute("SELECT * FROM stations").fetchall()}
            for row in stations:
                if row["id"] in known:
                    # Token zmieniony albo unieważniony po zrobieniu kopii nie może zacząć znów działać.
                    c.execute("UPDATE stations SET token_hash=?,token_secret=?,archived=?,last_seen=?,state=? WHERE id=?",
                              (row["token_hash"], row["token_secret"], row["archived"], row["last_seen"], row["state"], row["id"]))
                else:
                    keys = [k for k in row if k != "config_id"]     # konfiguracji nowszej niż kopia już nie ma
                    c.execute(f"INSERT INTO stations({','.join(keys)}) VALUES ({','.join('?' * len(keys))})", [row[k] for k in keys])
            # Kopia mogła powstać w trakcie jazdy – tamte sesje dawno się skończyły.
            now = time.time()
            c.execute(f"UPDATE attempts SET status='interrupted',note=CASE WHEN note='' THEN 'Przerwane: odtworzono kopię danych' ELSE note END "
                      f"WHERE {ACTIVE_ATTEMPT} OR status='failed'")
            c.execute("UPDATE runs SET status='interrupted',ended=COALESCE(ended,?) WHERE status NOT IN ('completed','interrupted')", (now,))
            c.execute("UPDATE plan_items SET status=COALESCE(before,'ready'),before=NULL WHERE status='running'")
            c.execute("UPDATE class_trainings SET status='failed' WHERE status='running'")
            c.execute("UPDATE class_members SET queue='stopped',next_at=NULL,queue_note='Odtworzono kopię danych' WHERE queue IN ('running','break','paused')")
            c.execute("UPDATE commands SET status='rejected',result=? WHERE status IN ('queued','accepted','running')",
                      (dump({"error": "Anulowane: odtworzono kopię danych"}),))
            c.execute("UPDATE ride_requests SET status='expired',decided=? WHERE status='pending'", (now,))
            for table in ("auth_sessions", "station_sessions"):
                c.execute(f"DELETE FROM {table}")


def register_backups(app, db):
    from .app import instructor
    from .security import password_matches
    backups = app.state.backups

    @app.get("/api/backups")
    def list_backups(actor=Depends(instructor)):
        state = backups.state()
        late = time.time() - max(state.get("last_daily", 0), app.state.started) > WARN_AFTER
        return {"items": backups.listing(), "second": state.get("second", ""), "folder": str(backups.folder), "last": state.get("last"),
                "warning": state.get("error") or ("Od ponad dwóch dni nie powstała kopia dzienna" if late else "")}

    @app.post("/api/backups", status_code=201)
    def make_backup(actor=Depends(instructor)):
        try:
            name = backups.make("manual")
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(500, f"Kopia się nie udała: {exc}")
        db.audit(actor["id"], "backup.create", name)
        return {"name": name, "warning": backups.state().get("error", "")}

    @app.put("/api/backups/settings")
    def settings(body: BackupSettings, actor=Depends(instructor)):
        second = body.second.strip().strip('"')
        if second:
            folder = Path(second)
            if not folder.is_absolute() or not folder.is_dir():
                raise HTTPException(422, "Nie ma takiego folderu na komputerze centrali. Podaj pełną ścieżkę, np. E:\\Kopie")
            if folder.resolve() == backups.folder.resolve():
                raise HTTPException(422, "To folder, w którym kopie już są – wskaż inny dysk")
            try:
                probe = folder / ".racecoach-proba"
                probe.write_text("", encoding="utf-8")
                probe.unlink()
            except OSError as exc:
                raise HTTPException(422, f"Centrala nie może zapisywać w tym folderze: {exc.strerror}")
        backups.save_state(second=second, error="")
        db.audit(actor["id"], "backup.settings", second or "-")
        return {"ok": True}

    @app.get("/api/backups/{name}/download")
    def download(name: str, actor=Depends(instructor)):
        path = backups.path(name)
        db.audit(actor["id"], "backup.download", name)
        return FileResponse(path, media_type="application/octet-stream", filename=name)

    @app.get("/api/backups/{name}")
    def preview(name: str, actor=Depends(instructor)):
        source = open_copy(backups.path(name), "demo" if app.state.demo else "live")
        try:
            return {"changes": compare(db, source)}
        finally:
            source.close()

    @app.delete("/api/backups/{name}")
    def delete(name: str, actor=Depends(instructor)):
        backups.path(name)
        for folder in backups.folders().values():
            (folder / name).unlink(missing_ok=True)
        db.audit(actor["id"], "backup.delete", name)
        return {"ok": True}

    @app.post("/api/backups/{name}/restore")
    def restore_backup(name: str, body: RestoreIn, actor=Depends(instructor)):
        if not app.state.login_limiter.allow("restore:" + actor["id"]):
            raise HTTPException(429, "Zbyt wiele prób. Spróbuj ponownie za 5 minut")
        stored = db.one("SELECT password_hash FROM users WHERE id=?", (actor["id"],))
        if not stored or not password_matches(body.password, stored["password_hash"]):
            raise HTTPException(403, "Niepoprawne hasło")
        source = open_copy(backups.path(name), "demo" if app.state.demo else "live")
        try:
            # Blokada bazy od sprawdzenia do podmiany: w tym czasie nikt nie zacznie jazdy.
            with db.lock:
                if db.one(f"SELECT id FROM attempts WHERE {ACTIVE_ATTEMPT}") or db.one(
                        "SELECT id FROM commands WHERE status IN ('queued','accepted','running') AND expires>? AND kind!='controls_devices'", (time.time(),)):
                    raise HTTPException(409, "Trwa jazda albo stanowisko wykonuje polecenie. Odtwórz kopię, gdy wszystkie będą wolne")
                try:
                    safety = backups.make("restore")
                except (OSError, sqlite3.Error) as exc:
                    raise HTTPException(500, f"Nie udało się zabezpieczyć obecnych danych, więc niczego nie zmieniono: {exc}")
                restore(db, source)
                db.audit(actor["id"], "backup.restore", name, {"safety": safety})
        finally:
            source.close()
        return {"ok": True, "safety": safety}
