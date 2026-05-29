import sqlite3
import json
from datetime import date
from contextlib import contextmanager


class Database:
    def __init__(self, path: str):
        self.path = path
        self._init()

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def _init(self):
        with self.conn() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS daily (
                    date TEXT PRIMARY KEY,
                    data TEXT NOT NULL DEFAULT '{}'
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    cat TEXT NOT NULL,
                    amount REAL NOT NULL,
                    description TEXT,
                    time TEXT
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS globals (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)

    # ── Daily data ────────────────────────────────────────────────────────────
    def _today(self):
        return date.today().strftime("%Y-%m-%d")

    def get_day(self, day: str) -> dict:
        with self.conn() as c:
            row = c.execute("SELECT data FROM daily WHERE date=?", (day,)).fetchone()
            return json.loads(row["data"]) if row else {}

    def get_today(self) -> dict:
        return self.get_day(self._today())

    def set_today(self, key: str, value):
        day = self._today()
        data = self.get_today()
        data[key] = value
        with self.conn() as c:
            c.execute(
                "INSERT INTO daily (date, data) VALUES (?,?) ON CONFLICT(date) DO UPDATE SET data=?",
                (day, json.dumps(data), json.dumps(data))
            )

    # ── Expenses ──────────────────────────────────────────────────────────────
    def add_expense(self, day: str, cat: str, amount: float, desc: str, time: str):
        with self.conn() as c:
            c.execute(
                "INSERT INTO expenses (date, cat, amount, description, time) VALUES (?,?,?,?,?)",
                (day, cat, amount, desc, time)
            )

    def get_today_expenses(self) -> list:
        return self.get_day_expenses(self._today())

    def get_day_expenses(self, day: str) -> list:
        with self.conn() as c:
            rows = c.execute(
                "SELECT * FROM expenses WHERE date=? ORDER BY id",
                (day,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_month_expenses(self, month: str) -> list:
        """month = '2026-05'"""
        with self.conn() as c:
            rows = c.execute(
                "SELECT * FROM expenses WHERE date LIKE ? ORDER BY date, id",
                (f"{month}%",)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Globals ───────────────────────────────────────────────────────────────
    def get_global(self, key: str):
        with self.conn() as c:
            row = c.execute("SELECT value FROM globals WHERE key=?", (key,)).fetchone()
            if row:
                try:
                    return json.loads(row["value"])
                except Exception:
                    return row["value"]
            return None

    def set_global(self, key: str, value):
        serialized = json.dumps(value)
        with self.conn() as c:
            c.execute(
                "INSERT INTO globals (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=?",
                (key, serialized, serialized)
            )
