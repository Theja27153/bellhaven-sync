"""SQLite store for proposals, decisions and runs."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .proposals import Proposal

PENDING, APPLYING, APPLIED, REJECTED, CLOSED = "pending", "applying", "applied", "rejected", "closed"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
  key         TEXT PRIMARY KEY,
  kind        TEXT NOT NULL,
  payload     TEXT NOT NULL,
  status      TEXT NOT NULL,
  first_seen  TEXT NOT NULL,
  last_seen   TEXT NOT NULL,
  decided_at  TEXT,
  reason      TEXT NOT NULL DEFAULT '',
  error       TEXT NOT NULL DEFAULT '',
  progress    TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS runs (
  id          INTEGER PRIMARY KEY,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  error       TEXT NOT NULL DEFAULT '',
  stats       TEXT NOT NULL DEFAULT '{}',
  locations   TEXT NOT NULL DEFAULT '[]'
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self._path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def start_run(self) -> int:
        with self._db() as db:
            return db.execute("INSERT INTO runs (started_at) VALUES (?)", (now(),)).lastrowid

    def finish_run(self, run_id: int, stats: dict, locations: list[dict]) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE runs SET finished_at = ?, stats = ?, locations = ? WHERE id = ?",
                (now(), json.dumps(stats), json.dumps(locations), run_id),
            )

    def fail_run(self, run_id: int, error: str) -> None:
        with self._db() as db:
            db.execute("UPDATE runs SET finished_at = ?, error = ? WHERE id = ?", (now(), error, run_id))

    def latest_run(self, successful: bool = False) -> dict | None:
        where = "finished_at IS NOT NULL" + (" AND error = ''" if successful else "")
        with self._db() as db:
            row = db.execute(f"SELECT * FROM runs WHERE {where} ORDER BY id DESC LIMIT 1").fetchone()
        return {**row, "stats": json.loads(row["stats"]), "locations": json.loads(row["locations"])} if row else None

    def sync(self, proposals: list[Proposal]) -> dict:
        """Add new proposals, refresh pending ones, leave decided ones alone."""
        stats = {"new": 0, "pending": 0, "already_decided": 0, "closed": 0}
        stamp = now()
        with self._db() as db:
            # Reserve the write transaction before reading statuses so claims cannot race a refresh.
            db.execute("BEGIN IMMEDIATE")
            known = {r["key"]: r["status"] for r in db.execute("SELECT key, status FROM proposals")}
            unfinished = {
                r["key"] for r in db.execute("SELECT key, progress FROM proposals WHERE status = ?", (PENDING,))
                if json.loads(r["progress"]).get("written")
            }
            for proposal in proposals:
                status = known.get(proposal.key)
                payload = json.dumps(proposal.as_dict())
                if status is None:
                    db.execute(
                        "INSERT INTO proposals (key, kind, payload, status, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?)",
                        (proposal.key, proposal.kind, payload, PENDING, stamp, stamp),
                    )
                    stats["new"] += 1
                elif proposal.key in unfinished:
                    stats["pending"] += 1
                elif status in (PENDING, CLOSED):
                    db.execute(
                        "UPDATE proposals SET payload = ?, status = ?, last_seen = ?, error = '' WHERE key = ?",
                        (payload, PENDING, stamp, proposal.key),
                    )
                    stats["pending"] += 1
                else:
                    db.execute("UPDATE proposals SET last_seen = ? WHERE key = ?", (stamp, proposal.key))
                    stats["already_decided"] += 1

            found = {p.key for p in proposals}
            for key, status in known.items():
                if status == PENDING and key not in found and key not in unfinished:
                    db.execute("UPDATE proposals SET status = ? WHERE key = ?", (CLOSED, key))
                    stats["closed"] += 1
        return stats

    def rejected_edits(self) -> frozenset[tuple[str, str, str]]:
        """(account, field, value) for every rejected change, so it can't come back inside another fix."""
        return frozenset(
            (write["account_id"], name, value)
            for item in self.items(REJECTED)
            for write in item["writes"] if write["action"] == "update"
            for name, value in write["fields"].items()
        )

    def items(self, status: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM proposals WHERE status = ? ORDER BY decided_at DESC, rowid", (status,))
            return [self._item(r) for r in rows]

    def item(self, key: str) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM proposals WHERE key = ?", (key,)).fetchone()
        return self._item(row) if row else None

    def counts(self) -> dict[str, int]:
        with self._db() as db:
            return dict(db.execute("SELECT status, COUNT(*) FROM proposals GROUP BY status").fetchall())

    def claim(self, key: str) -> bool:
        # only one request can claim it, so a double click does not write twice
        return self._move(key, PENDING, APPLYING)

    def mark_applied(self, key: str) -> None:
        self._move(key, APPLYING, APPLIED, decided_at=now(), error="")

    def release(self, key: str, error: str) -> None:
        self._move(key, APPLYING, PENDING, error=error)

    def reject(self, key: str, reason: str) -> bool:
        # A partial approval has already changed the CRM. It must be resumed or manually reconciled.
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status, progress FROM proposals WHERE key = ?", (key,)).fetchone()
            if not row or row["status"] != PENDING or json.loads(row["progress"]).get("written"):
                return False
            db.execute("UPDATE proposals SET status = ?, decided_at = ?, reason = ?, error = '' WHERE key = ?",
                       (REJECTED, now(), reason, key))
            return True

    def reopen(self, key: str) -> bool:
        return self._move(key, REJECTED, PENDING, decided_at=None, reason="")

    def save_progress(self, key: str, progress: dict) -> None:
        with self._db() as db:
            db.execute("UPDATE proposals SET progress = ? WHERE key = ?", (json.dumps(progress), key))

    def release_interrupted(self) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE proposals SET status = ?, error = ? WHERE status = ?",
                (PENDING, "The app stopped while writing this. Approving again picks up where it left off.", APPLYING),
            )

    def _move(self, key: str, old: str, new: str, **columns) -> bool:
        assignments = "".join(f", {name} = ?" for name in columns)
        with self._db() as db:
            cursor = db.execute(
                f"UPDATE proposals SET status = ?{assignments} WHERE key = ? AND status = ?",
                (new, *columns.values(), key, old),
            )
        return cursor.rowcount == 1

    @staticmethod
    def _item(row: sqlite3.Row) -> dict:
        record = dict(row)
        return {**json.loads(record.pop("payload")), **record, "progress": json.loads(record["progress"])}
