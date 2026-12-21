"""SQLite storage: enrolled people, security events and alerts."""
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

from config import DB_PATH

AUTHORIZED = "authorized"
UNRECOGNIZED = "unrecognized"
REVOKED = "revoked"
STATUSES = (AUTHORIZED, UNRECOGNIZED, REVOKED)

SCHEMA = """
CREATE TABLE IF NOT EXISTS visitors (
    id          INTEGER PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    authorized  INTEGER NOT NULL DEFAULT 1,
    enrolled_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admins (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,
    status     TEXT NOT NULL,            -- authorized | unrecognized | revoked
    visitor    TEXT,
    confidence REAL,                     -- LBPH distance (lower = closer match)
    snapshot   TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS alerts (
    id           INTEGER PRIMARY KEY,
    ts           TEXT NOT NULL,
    level        TEXT NOT NULL,          -- info | warning | critical
    message      TEXT NOT NULL,
    event_id     INTEGER,
    acknowledged INTEGER NOT NULL DEFAULT 0
);
"""


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def init_db():
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")      # lets the server read while detection writes
        conn.executescript(SCHEMA)


# ---- Single administrator ----

def get_admin(username):
    with connect() as conn:
        row = conn.execute("SELECT id, username, password_hash FROM admins WHERE username = ?",
                           (username,)).fetchone()
    return dict(row) if row else None


def admin_exists():
    with connect() as conn:
        return conn.execute("SELECT 1 FROM admins LIMIT 1").fetchone() is not None


def create_admin(username, password_hash):
    with connect() as conn:
        conn.execute("INSERT INTO admins (id, username, password_hash, created_at) VALUES (1, ?, ?, ?)",
                     (username, password_hash, now_iso()))


# ---- People and access ----

def ensure_visitor(name):
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO visitors (name, authorized, enrolled_at) VALUES (?, 1, ?)",
                     (name, now_iso()))


def list_visitors():
    with connect() as conn:
        rows = conn.execute("SELECT name, authorized, enrolled_at FROM visitors ORDER BY name").fetchall()
    return [dict(r) for r in rows]


def set_access(name, allowed):
    with connect() as conn:
        cur = conn.execute("UPDATE visitors SET authorized = ? WHERE name = ?", (1 if allowed else 0, name))
        return cur.rowcount > 0


def is_authorized(name):
    with connect() as conn:
        row = conn.execute("SELECT authorized FROM visitors WHERE name = ?", (name,)).fetchone()
    return bool(row and row["authorized"])


def delete_visitor(name):
    with connect() as conn:
        cur = conn.execute("DELETE FROM visitors WHERE name = ?", (name,))
        return cur.rowcount > 0


# ---- Events ----

def log_event(status, visitor, confidence, snapshot=None):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO events (ts, status, visitor, confidence, snapshot) VALUES (?, ?, ?, ?, ?)",
            (now_iso(), status, visitor, confidence, snapshot))
        return cur.lastrowid


def recent_events(limit=50, status=None, offset=0):
    sql = "SELECT id, ts, status, visitor, confidence, snapshot FROM events"
    params = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def last_event():
    rows = recent_events(limit=1)
    return rows[0] if rows else None


def today_counts():
    start = datetime.combine(date.today(), datetime.min.time()).isoformat(timespec="seconds")
    with connect() as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM events WHERE ts >= ? GROUP BY status",
                            (start,)).fetchall()
    counts = {s: 0 for s in STATUSES}
    counts.update({r["status"]: r["n"] for r in rows})
    return counts


# ---- Alerts ----

def add_alert(level, message, event_id=None):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO alerts (ts, level, message, event_id, acknowledged) VALUES (?, ?, ?, ?, 0)",
            (now_iso(), level, message, event_id))
        return cur.lastrowid


def list_alerts(open_only=False, limit=50):
    sql = "SELECT id, ts, level, message, event_id, acknowledged FROM alerts"
    if open_only:
        sql += " WHERE acknowledged = 0"
    sql += " ORDER BY id DESC LIMIT ?"
    with connect() as conn:
        rows = conn.execute(sql, (limit,)).fetchall()
    return [dict(r) for r in rows]


def acknowledge_alert(alert_id):
    with connect() as conn:
        cur = conn.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
        return cur.rowcount > 0


def open_alert_count():
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM alerts WHERE acknowledged = 0").fetchone()[0]
