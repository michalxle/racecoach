from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


def uid() -> str:
    return uuid.uuid4().hex


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


SCHEMA_VERSION = 15
SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('instructor','trainee','service')), password_hash TEXT NOT NULL,
 created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trainees (
 user_id TEXT PRIMARY KEY REFERENCES users(id), notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tracks (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, layout TEXT NOT NULL, length REAL NOT NULL,
 geometry TEXT NOT NULL, sections TEXT NOT NULL, version TEXT NOT NULL, source TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exercises (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, track_id TEXT NOT NULL REFERENCES tracks(id),
 car TEXT NOT NULL, conditions TEXT NOT NULL, duration INTEGER NOT NULL, mode TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS plans (
 id TEXT PRIMARY KEY, trainee_id TEXT NOT NULL REFERENCES trainees(user_id), title TEXT NOT NULL,
 created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_items (
 id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id), exercise_id TEXT NOT NULL REFERENCES exercises(id),
 title TEXT NOT NULL, goal TEXT NOT NULL, criteria TEXT NOT NULL, mode TEXT NOT NULL,
 sequence INTEGER NOT NULL, scheduled TEXT, status TEXT NOT NULL DEFAULT 'planned', revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS stations (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, simulated INTEGER NOT NULL,
 created REAL NOT NULL, last_seen REAL, state TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, mode TEXT NOT NULL, exercise_id TEXT NOT NULL REFERENCES exercises(id),
 scenario TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, ended REAL
);
CREATE TABLE IF NOT EXISTS attempts (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), trainee_id TEXT NOT NULL REFERENCES trainees(user_id),
 station_id TEXT NOT NULL REFERENCES stations(id), plan_item_id TEXT REFERENCES plan_items(id),
 status TEXT NOT NULL, config TEXT NOT NULL DEFAULT '{}', note TEXT NOT NULL DEFAULT '',
 result TEXT NOT NULL DEFAULT '{}', last_seq INTEGER NOT NULL DEFAULT -1, created REAL NOT NULL,
 UNIQUE(run_id,station_id), UNIQUE(run_id,trainee_id)
);
CREATE TABLE IF NOT EXISTS commands (
 id TEXT PRIMARY KEY, station_id TEXT NOT NULL REFERENCES stations(id), kind TEXT NOT NULL,
 payload TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL,
 result TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS commands_station ON commands(station_id,created);
CREATE TABLE IF NOT EXISTS telemetry_chunks (
 attempt_id TEXT NOT NULL REFERENCES attempts(id), chunk_id TEXT NOT NULL,
 first_seq INTEGER NOT NULL, last_seq INTEGER NOT NULL, count INTEGER NOT NULL,
 checksum TEXT NOT NULL, data BLOB NOT NULL, created REAL NOT NULL,
 PRIMARY KEY(attempt_id,chunk_id)
);
CREATE TABLE IF NOT EXISTS audit (
 id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
 detail TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS laps (
 attempt_id TEXT NOT NULL REFERENCES attempts(id), lap_no INTEGER NOT NULL, lap INTEGER NOT NULL,
 time_ms INTEGER NOT NULL, valid INTEGER NOT NULL, offtracks INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT '',
 tips TEXT NOT NULL DEFAULT '{}', trace TEXT, created REAL NOT NULL,
 PRIMARY KEY(attempt_id,lap_no)
);
CREATE INDEX IF NOT EXISTS laps_valid ON laps(valid,time_ms);
CREATE TABLE IF NOT EXISTS weather_changes (
 id TEXT PRIMARY KEY, change_id TEXT NOT NULL, run_id TEXT NOT NULL REFERENCES runs(id), station_id TEXT,
 target TEXT NOT NULL, transition REAL NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}',
 command_id TEXT, created REAL NOT NULL, updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS weather_changes_run ON weather_changes(run_id,created);
CREATE TABLE IF NOT EXISTS session_templates (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS station_queue (
 id TEXT PRIMARY KEY, station_id TEXT NOT NULL REFERENCES stations(id), trainee_id TEXT NOT NULL REFERENCES trainees(user_id),
 exercise_id TEXT NOT NULL REFERENCES exercises(id), created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS incidents (
 id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES attempts(id), kind TEXT NOT NULL, lap_no INTEGER NOT NULL,
 progress REAL NOT NULL, x REAL NOT NULL, z REAL NOT NULL, speed REAL NOT NULL, other TEXT NOT NULL, t REAL NOT NULL,
 created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS incidents_attempt ON incidents(attempt_id,t);
CREATE TABLE IF NOT EXISTS penalties (
 id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES attempts(id), other_id TEXT REFERENCES attempts(id), kind TEXT NOT NULL,
 seconds INTEGER NOT NULL, status TEXT NOT NULL, lap INTEGER, reason TEXT NOT NULL DEFAULT '', at REAL NOT NULL,
 progress REAL, auto INTEGER NOT NULL, created REAL NOT NULL, decided REAL, decided_by TEXT
);
CREATE INDEX IF NOT EXISTS penalties_attempt ON penalties(attempt_id,status);
CREATE TABLE IF NOT EXISTS car_events (
 id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES attempts(id), kind TEXT NOT NULL, assist TEXT,
 stage TEXT NOT NULL DEFAULT '', lap_no INTEGER NOT NULL, stint INTEGER NOT NULL, t REAL NOT NULL,
 detail TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS car_events_attempt ON car_events(attempt_id,created);
CREATE TABLE IF NOT EXISTS station_controls (
 station_id TEXT PRIMARY KEY REFERENCES stations(id), profile TEXT NOT NULL, source TEXT NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trainee_controls (
 trainee_id TEXT PRIMARY KEY REFERENCES trainees(user_id), overrides TEXT NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trainee_devices (
 trainee_id TEXT NOT NULL REFERENCES trainees(user_id), device TEXT NOT NULL, overrides TEXT NOT NULL, updated REAL NOT NULL,
 PRIMARY KEY(trainee_id,device)
);
CREATE TABLE IF NOT EXISTS station_configs (
 id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL COLLATE NOCASE, profile TEXT NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS shared_laps (
 attempt_id TEXT NOT NULL REFERENCES attempts(id), trainee_id TEXT NOT NULL REFERENCES trainees(user_id), lap INTEGER NOT NULL,
 actor TEXT NOT NULL REFERENCES users(id), created REAL NOT NULL, PRIMARY KEY(attempt_id,trainee_id)
);
CREATE TABLE IF NOT EXISTS reference_choices (
 trainee_id TEXT NOT NULL REFERENCES trainees(user_id), track TEXT NOT NULL, layout TEXT NOT NULL, car TEXT NOT NULL,
 source TEXT NOT NULL, attempt_id TEXT REFERENCES attempts(id), PRIMARY KEY(trainee_id,track,layout,car)
);
CREATE TABLE IF NOT EXISTS exercise_references (
 exercise_id TEXT PRIMARY KEY REFERENCES exercises(id), attempt_id TEXT NOT NULL REFERENCES attempts(id),
 lap INTEGER NOT NULL, actor TEXT NOT NULL REFERENCES users(id), updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS user_settings (
 user_id TEXT PRIMARY KEY REFERENCES users(id), nickname TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
 key TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS station_sessions (
 station_id TEXT PRIMARY KEY REFERENCES stations(id), trainee_id TEXT NOT NULL REFERENCES trainees(user_id),
 started REAL NOT NULL, seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS classes (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, mode TEXT NOT NULL, starts REAL NOT NULL, duration INTEGER NOT NULL,
 exercises TEXT NOT NULL, capacity INTEGER NOT NULL, open_signup INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'planned', room INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS class_members (
 class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE, trainee_id TEXT NOT NULL REFERENCES trainees(user_id) ON DELETE CASCADE,
 station_id TEXT REFERENCES stations(id) ON DELETE SET NULL, self_signed INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
 PRIMARY KEY(class_id,trainee_id)
);
CREATE TABLE IF NOT EXISTS class_trainings (
 id TEXT PRIMARY KEY, class_id TEXT NOT NULL, trainee_id TEXT NOT NULL, position INTEGER NOT NULL, source TEXT NOT NULL,
 plan_item_id TEXT REFERENCES plan_items(id) ON DELETE SET NULL, exercise_id TEXT REFERENCES exercises(id) ON DELETE SET NULL,
 quick TEXT, status TEXT NOT NULL, attempt_id TEXT REFERENCES attempts(id) ON DELETE SET NULL,
 FOREIGN KEY(class_id,trainee_id) REFERENCES class_members(class_id,trainee_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS class_trainings_attempt ON class_trainings(attempt_id);
CREATE TABLE IF NOT EXISTS wheel_access (
 trainee_id TEXT PRIMARY KEY REFERENCES trainees(user_id), status TEXT NOT NULL, until REAL, reason TEXT NOT NULL DEFAULT '',
 place TEXT NOT NULL DEFAULT '', updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ride_requests (
 id TEXT PRIMARY KEY, trainee_id TEXT NOT NULL REFERENCES trainees(user_id), station_id TEXT NOT NULL REFERENCES stations(id),
 payload TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', run_id TEXT, created REAL NOT NULL,
 decided REAL, decided_by TEXT
);
"""


# Scenariusz sesji bez obrysu toru (ok. 70 KB): na listach z setkami przejazdów obrysy ważyły megabajty i zajmowały
# centralę na kilkanaście sekund. Obrys zostaje przy trwających sesjach i w analizie pojedynczego przejazdu.
LIGHT_SCENARIO = "json_remove(r.scenario,'$.track.geometry') AS scenario"


class Database:
    def __init__(self, path: str | Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.lock = threading.RLock()
        self.migrate()

    def migrate(self):
        """Brakujące tabele i kolumny: po otwarciu starszej bazy i po odtworzeniu starszej kopii."""
        with self.lock:
            self.connection.executescript(SCHEMA)
            if "game_id" not in {row[1] for row in self.connection.execute("PRAGMA table_info(tracks)")}:
                self.connection.execute("ALTER TABLE tracks ADD COLUMN game_id TEXT")
                self.connection.execute("UPDATE tracks SET game_id=id")
            exercise_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(exercises)")}
            if "hardware_profile" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN hardware_profile TEXT")
            # car_settings: opony, zużycie, paliwo, uszkodzenia i asysty wymuszane na czas sesji (NULL = bez zmian).
            if "car_settings" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN car_settings TEXT")
            # archived: scenariusz ukryty po usunięciu (ma historię); kind: 'scenario' albo 'quick' (szybki przejazd).
            if "archived" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
            if "kind" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN kind TEXT NOT NULL DEFAULT 'scenario'")
            # successor_id: nowsza rewizja, która zastąpiła ten scenariusz (wskazówka przy archiwum).
            if "successor_id" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN successor_id TEXT")
            # created: data dodania scenariusza (sortowanie list); dla starszych z dziennika zdarzeń.
            if "created" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN created REAL")
                self.connection.execute("UPDATE exercises SET created=(SELECT MIN(created) FROM audit WHERE target=exercises.id AND action LIKE 'exercise.%')")
            # trainings_set: instruktor ustalił treningi tej osoby (0 = z planu na dzień zajęć); queue: idle, running, break, paused, stopped.
            member_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(class_members)")}
            for column in ("trainings_set INTEGER NOT NULL DEFAULT 0", "queue TEXT NOT NULL DEFAULT 'idle'", "next_at REAL", "left_s REAL",
                           "queue_note TEXT NOT NULL DEFAULT ''"):
                if column.split()[0] not in member_columns:
                    self.connection.execute(f"ALTER TABLE class_members ADD COLUMN {column}")
            # outlap: okrążenie wyjazdowe z boksu na początku sesji – nie liczy się do wyścigu.
            lap_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(laps)")}
            if "outlap" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN outlap INTEGER NOT NULL DEFAULT 0")
            # race_lap: okrążenie rozpoczęte po sygnale startu wyścigu (NULL = wyścig bez sygnału).
            if "race_lap" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN race_lap INTEGER")
            # stint: odcinek jazdy (nowy po pit stopie lub zmianie opon/ABS/TC); mixed: zmiana w tym okrążeniu;
            # car: mieszanka i poziomy ABS/TC odczytane z gry na końcu okrążenia.
            if "stint" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN stint INTEGER NOT NULL DEFAULT 1")
            if "mixed" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN mixed INTEGER NOT NULL DEFAULT 0")
            if "car" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN car TEXT")
            # facts: fakty z okrążenia do oceny według zasad instruktora (NULL = starszy agent).
            if "facts" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN facts TEXT")
            # stage: etap sesji, w którym przejechano okrążenie – practice, qualify albo race (NULL = starszy agent).
            if "stage" not in lap_columns:
                self.connection.execute("ALTER TABLE laps ADD COLUMN stage TEXT")
            # note: uwaga instruktora przy ostatniej zmianie statusu pozycji planu (widoczna dla kursanta).
            item_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(plan_items)")}
            if "note" not in item_columns:
                self.connection.execute("ALTER TABLE plan_items ADD COLUMN note TEXT NOT NULL DEFAULT ''")
            # before: status sprzed trwającej jazdy; przerwana jazda go przywraca.
            if "before" not in item_columns:
                self.connection.execute("ALTER TABLE plan_items ADD COLUMN before TEXT")
            # targets: kryteria zaliczenia z liczb (targets.py); criteria zostaje opisem słownym.
            if "targets" not in item_columns:
                self.connection.execute("ALTER TABLE plan_items ADD COLUMN targets TEXT NOT NULL DEFAULT '[]'")
            # summary: podsumowanie jazdy ze stanowiska; goal: cel na następną jazdę zmieniony przez instruktora (NULL = z podsumowania);
            # reference_ms: czas wzorca z początku jazdy.
            attempt_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(attempts)")}
            for column in ("summary TEXT", "goal TEXT", "reference_ms INTEGER"):
                if column.split()[0] not in attempt_columns:
                    self.connection.execute(f"ALTER TABLE attempts ADD COLUMN {column}")
            # drill: ćwiczony odcinek toru {name,start,end} (NULL = całe okrążenia).
            if "drill" not in exercise_columns:
                self.connection.execute("ALTER TABLE exercises ADD COLUMN drill TEXT")
            station_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(stations)")}
            for column in ("content", "overlay"):
                if column not in station_columns:
                    self.connection.execute(f"ALTER TABLE stations ADD COLUMN {column} TEXT NOT NULL DEFAULT '{{}}'")
            # description: opis/lokalizacja z panelu; token_secret: token zaszyfrowany kluczem spoza bazy
            # (station_tokens.py) do podglądu; archived: stanowisko usunięte z historią przejazdów.
            if "description" not in station_columns:
                self.connection.execute("ALTER TABLE stations ADD COLUMN description TEXT NOT NULL DEFAULT ''")
            if "token_secret" not in station_columns:
                self.connection.execute("ALTER TABLE stations ADD COLUMN token_secret TEXT")
            if "archived" not in station_columns:
                self.connection.execute("ALTER TABLE stations ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
            # max_strength: limit mocy bazy ustawiony w panelu (NULL = limit podany przy starcie agenta).
            if "max_strength" not in station_columns:
                self.connection.execute("ALTER TABLE stations ADD COLUMN max_strength INTEGER")
            # config_id: konfiguracja sterowania i bazy DD wspólna dla wielu stanowisk (station_configs.py).
            if "config_id" not in station_columns:
                self.connection.execute("ALTER TABLE stations ADD COLUMN config_id TEXT REFERENCES station_configs(id)")
            self.connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            self.connection.commit()

    @contextmanager
    def transaction(self):
        with self.lock:
            try:
                yield self.connection
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise

    def one(self, query, args=()):
        with self.lock:
            row = self.connection.execute(query, args).fetchone()
            return dict(row) if row else None

    def all(self, query, args=()):
        with self.lock:
            return [dict(row) for row in self.connection.execute(query, args).fetchall()]

    def audit(self, actor, action, target, detail=None, conn=None):
        values = (uid(), actor, action, target, dump(detail or {}), time.time())
        if conn is not None:
            conn.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", values)
        else:
            with self.transaction() as c:
                c.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", values)

    def close(self):
        with self.lock:
            self.connection.close()
