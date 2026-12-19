import json
import sqlite3
import threading
import time
from pathlib import Path


class AgentStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS commands(id TEXT PRIMARY KEY,state TEXT NOT NULL,result TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT,route TEXT NOT NULL,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS parked(id INTEGER PRIMARY KEY,route TEXT NOT NULL,body TEXT NOT NULL,
                                          status INTEGER NOT NULL,reason TEXT NOT NULL,parked REAL NOT NULL);
        """)
        # Rozmiar kolejki jest sprawdzany przy każdej próbce (100 Hz), więc liczymy go na bieżąco: suma po całej
        # tabeli trwała ok. 27 ms po 5 minutach bez centrali i spowalniała nagranie.
        self.outbox_size = self.c.execute("SELECT COALESCE(SUM(LENGTH(body)),0) FROM outbox").fetchone()[0]

    def _push(self, route, text):
        self.c.execute("INSERT INTO outbox(route,body) VALUES (?,?)", (route, text))
        self.outbox_size += len(text)

    def _drop(self, row_id):
        row = self.c.execute("SELECT LENGTH(body) FROM outbox WHERE id=?", (row_id,)).fetchone()
        if row:
            self.c.execute("DELETE FROM outbox WHERE id=?", (row_id,))
            self.outbox_size -= row[0]

    def queue(self, route, body):
        text = json.dumps(body, allow_nan=False)
        with self.lock, self.c:
            self._push(route, text)

    def pending(self):
        with self.lock:
            row = self.c.execute("SELECT * FROM outbox ORDER BY id LIMIT 1").fetchone()
            return dict(row) if row else None

    def delivered(self, row_id):
        with self.lock, self.c:
            self._drop(row_id)

    def park(self, row_id, status, reason):
        """Odkłada wiadomość, której centrala trwale nie przyjmuje (np. próba z innej bazy), żeby nie
        blokowała kolejki. Zostaje w pliku agenta do wglądu; nie jest ponawiana."""
        with self.lock, self.c:
            row = self.c.execute("SELECT * FROM outbox WHERE id=?", (row_id,)).fetchone()
            if row:
                self.c.execute("INSERT OR REPLACE INTO parked VALUES (?,?,?,?,?,?)",
                               (row["id"], row["route"], row["body"], status, reason[:500], time.time()))
                self._drop(row_id)
                # Starsze odłożone wiadomości są usuwane, żeby plik nie rósł bez końca.
                self.c.execute("DELETE FROM parked WHERE id NOT IN (SELECT id FROM parked ORDER BY id DESC LIMIT 200)")

    def parked_count(self):
        with self.lock:
            return self.c.execute("SELECT COUNT(*) FROM parked").fetchone()[0]

    def command(self, command_id):
        with self.lock:
            row = self.c.execute("SELECT * FROM commands WHERE id=?", (command_id,)).fetchone()
            return dict(row) if row else None

    def result(self, command_id, status, result):
        with self.lock, self.c:
            self.c.execute("INSERT OR REPLACE INTO commands VALUES (?,?,?)", (command_id, status, json.dumps(result)))
            self._push(f"/api/agent/commands/{command_id}/result", json.dumps({"status": status, "result": result}))

    def get(self, key):
        with self.lock:
            row = self.c.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None

    def set(self, key, value):
        with self.lock, self.c:
            self.c.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))

    def recover_commands(self):
        with self.lock:
            records = self.c.execute("SELECT id FROM commands WHERE state='running'").fetchall()
        for record in records:
            self.result(record[0], "unknown", {"error": "Agent został uruchomiony ponownie; operacja nie jest powtarzana automatycznie"})

    def size(self):
        return self.outbox_size

    def close(self):
        self.c.close()
