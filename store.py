"""SQLite store for proposals and reviewer decisions. This is what makes re-runs safe."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path(__file__).parent / "data" / "sync.db"


def connect():
    DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS proposals (
            key TEXT PRIMARY KEY, type TEXT, title TEXT, payload TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS decisions (
            key TEXT PRIMARY KEY, decision TEXT, decided_at TEXT, result TEXT);
    """)
    return con


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_proposals(proposals):
    """Queue proposals that have never been decided. Returns how many are new."""
    con, new = connect(), 0
    for p in proposals:
        if con.execute("SELECT 1 FROM decisions WHERE key=? AND decision IN ('approved','rejected')",
                       (p["key"],)).fetchone():
            continue  # already decided: never re-propose
        cur = con.execute("INSERT OR IGNORE INTO proposals VALUES (?,?,?,?,?)",
                          (p["key"], p["type"], p["title"], json.dumps(p), now()))
        new += cur.rowcount
    con.commit()
    return new


def pending():
    """Proposals with no final decision (a failed apply stays pending so it can be retried)."""
    rows = connect().execute("""
        SELECT p.payload, d.decision, d.result FROM proposals p
        LEFT JOIN decisions d ON d.key = p.key
        WHERE d.decision IS NULL OR d.decision = 'failed'
        ORDER BY p.type, p.title""").fetchall()
    out = []
    for r in rows:
        p = json.loads(r["payload"])
        p["last_error"] = json.loads(r["result"]).get("error") if r["decision"] == "failed" else None
        out.append(p)
    return out


def decided():
    rows = connect().execute("""
        SELECT p.payload, d.decision, d.decided_at, d.result FROM proposals p
        JOIN decisions d ON d.key = p.key WHERE d.decision IN ('approved','rejected')
        ORDER BY d.decided_at""").fetchall()
    return [dict(json.loads(r["payload"]), decision=r["decision"], decided_at=r["decided_at"],
                 result=json.loads(r["result"] or "{}")) for r in rows]


def record(key, decision, result=None):
    con = connect()
    con.execute("INSERT OR REPLACE INTO decisions VALUES (?,?,?,?)",
                (key, decision, now(), json.dumps(result or {})))
    con.commit()


def counts():
    con = connect()
    total = con.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
    by = dict(con.execute("SELECT decision, COUNT(*) FROM decisions GROUP BY decision").fetchall())
    return {"total": total, "pending": total - by.get("approved", 0) - by.get("rejected", 0), **by}


def saved_result(key):
    """Whatever was saved for this proposal so far (e.g. a CHOW's new account id)."""
    row = connect().execute("SELECT result FROM decisions WHERE key=?", (key,)).fetchone()
    return json.loads(row["result"]) if row and row["result"] else {}


def reopen(key):
    """Undo a REJECT: the proposal goes back to the pending queue.
    Approved proposals can't be reopened: their change is already in the CRM."""
    con = connect()
    cur = con.execute("DELETE FROM decisions WHERE key=? AND decision='rejected'", (key,))
    con.commit()
    return cur.rowcount == 1
