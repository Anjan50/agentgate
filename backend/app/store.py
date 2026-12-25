"""Scan storage in one SQLite file. No database server to run or pay for."""
import json
import sqlite3
import threading
import time
import uuid

from . import config

_lock = threading.Lock()
_connection: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _connection
    if _connection is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _connection = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _connection.row_factory = sqlite3.Row
        _connection.execute(
            """CREATE TABLE IF NOT EXISTS scans (
                 id TEXT PRIMARY KEY, kind TEXT, target_key TEXT, label TEXT, status TEXT,
                 created REAL, finished REAL, verdict TEXT, score INTEGER, error TEXT, report TEXT)"""
        )
        _connection.execute("CREATE INDEX IF NOT EXISTS scans_target ON scans(target_key, created)")
        # A scan that was mid-run when the server stopped can never finish. Say so.
        _connection.execute(
            "UPDATE scans SET status='error', error='Server stopped before this scan finished. Run it again.' "
            "WHERE status IN ('queued','running')"
        )
        _connection.commit()
    return _connection


def create(kind: str, target_key: str, label: str) -> str:
    scan_id = uuid.uuid4().hex[:12]
    with _lock:
        _db().execute(
            "INSERT INTO scans (id, kind, target_key, label, status, created) VALUES (?,?,?,?,?,?)",
            (scan_id, kind, target_key, label, "queued", time.time()),
        )
        _db().commit()
    return scan_id


def update(scan_id: str, **fields) -> None:
    if "report" in fields:
        fields["report"] = json.dumps(fields["report"])
    columns = ", ".join(f"{name}=?" for name in fields)
    with _lock:
        _db().execute(f"UPDATE scans SET {columns} WHERE id=?", (*fields.values(), scan_id))
        _db().commit()


def _row(row: sqlite3.Row | None, full: bool) -> dict | None:
    if row is None:
        return None
    data = {key: row[key] for key in row.keys() if key != "report"}
    report = json.loads(row["report"]) if row["report"] else {}
    if full:
        data.update(report)
    else:
        data["counts"] = report.get("counts")
    return data


def get(scan_id: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
    return _row(row, full=True)


def recent(limit: int = 30) -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT * FROM scans ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
    return [_row(row, full=False) for row in rows]


def previous_done(target_key: str, before_id: str) -> dict | None:
    with _lock:
        row = _db().execute(
            "SELECT * FROM scans WHERE target_key=? AND status='done' AND id<>? ORDER BY created DESC LIMIT 1",
            (target_key, before_id),
        ).fetchone()
    return _row(row, full=True)


def pending_count() -> int:
    with _lock:
        return _db().execute("SELECT COUNT(*) FROM scans WHERE status IN ('queued','running')").fetchone()[0]
