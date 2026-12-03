import json
import sqlite3


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY, source TEXT NOT NULL, started_at REAL NOT NULL, vehicle_id INTEGER, boot_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS samples (
            id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id),
            received_at REAL NOT NULL, payload TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS sample_session ON samples(session, id);
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id),
            time REAL NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS event_session ON events(session, id);
        """)

    def session(self, ident, source, now, vehicle, boot):
        with self.db:
            self.db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)", (ident, source, now, vehicle, boot))

    def sample(self, ident, now, sample):
        with self.db:
            self.db.execute("INSERT INTO samples(session, received_at, payload) VALUES (?, ?, ?)",
                            (ident, now, json.dumps(sample, allow_nan=False)))

    def event(self, ident, now, kind, payload):
        with self.db:
            self.db.execute("INSERT INTO events(session,time,kind,payload) VALUES (?, ?, ?, ?)",
                            (ident, now, kind, json.dumps(payload, allow_nan=False)))

    def sessions(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM sessions ORDER BY started_at DESC LIMIT 100")]

    def history(self, ident, limit=600):
        rows = self.db.execute("SELECT payload FROM samples WHERE session=? ORDER BY id DESC LIMIT ?", (ident, limit))
        return [json.loads(row[0]) for row in reversed(list(rows))]

    def laps(self, ident):
        rows = self.db.execute("SELECT payload FROM events WHERE session=? AND kind='lap' ORDER BY id", (ident,))
        return [json.loads(row[0]) for row in rows]

    def export(self, ident):
        for row in self.db.execute("SELECT payload FROM samples WHERE session=? ORDER BY id", (ident,)):
            yield json.loads(row[0])
