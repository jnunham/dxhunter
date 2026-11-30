import json
import sqlite3


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS state(name TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS spots(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
        """)

    def get(self, key, default=None):
        row = self.db.execute("SELECT body FROM state WHERE name=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, **updates):
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO state VALUES(?,?)",
                [
                    (key, json.dumps(value, separators=(",", ":")))
                    for key, value in updates.items()
                ],
            )

    def recent(self):
        return [
            json.loads(r[0])
            for r in self.db.execute("SELECT body FROM spots ORDER BY id")
        ]

    def append(self, rows):
        if not rows:
            return
        with self.db:
            self.db.executemany(
                "INSERT INTO spots VALUES(?,?)",
                [(r["id"], json.dumps(r)) for r in rows],
            )
            self.db.execute("DELETE FROM spots WHERE id<=?", (rows[-1]["id"] - 12000,))
