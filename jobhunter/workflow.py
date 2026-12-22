"""Durable decisions shared by the scheduled worker and local dashboard."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def requisition(url):
    parts = urlsplit(url or "")
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"gh_src", "referrer"}
    ]
    path = parts.path.rstrip("/")
    if parts.hostname in {"jobs.lever.co", "jobs.eu.lever.co", "apply.workable.com"}:
        path = path.removesuffix("/apply")
    if parts.hostname == "jobs.ashbyhq.com":
        path = path.removesuffix("/application")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(sorted(query)), ""))


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS mail_review(id TEXT PRIMARY KEY, application TEXT, stage TEXT,
            subject TEXT, reviewed INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS screening_answers(
            scope TEXT, label TEXT, value TEXT NOT NULL, PRIMARY KEY(scope,label));
        CREATE TABLE IF NOT EXISTS application_events(
            id INTEGER PRIMARY KEY, application TEXT, stage TEXT, occurred TEXT);
        CREATE INDEX IF NOT EXISTS events_by_application ON application_events(application);
        CREATE TRIGGER IF NOT EXISTS application_created AFTER INSERT ON applied BEGIN
            INSERT INTO application_events(application,stage,occurred) VALUES(new.key,new.status,datetime('now'));
        END;
        CREATE TRIGGER IF NOT EXISTS application_updated AFTER UPDATE OF status ON applied
        WHEN new.status IS NOT old.status BEGIN
            INSERT INTO application_events(application,stage,occurred) VALUES(new.key,new.status,datetime('now'));
        END;
        CREATE TRIGGER IF NOT EXISTS application_deleted AFTER DELETE ON applied BEGIN
            DELETE FROM application_events WHERE application=old.key;
        END;
    """)


def answers(db, url):
    return dict(
        db.execute(
            """SELECT label,value FROM screening_answers
        WHERE scope IN ('',?) ORDER BY scope='' DESC""",
            (url,),
        )
    )


def reusable(label):
    return not re.search(
        r"\b(agree|consent|certify|nda|agreement|signature|commit|available|availability|travel|relocate|weekends?)\b",
        label,
        re.I,
    )


def resume(db, data):
    url = data["url"]
    with db:
        changed = db.execute(
            """UPDATE queue SET status='review',detail='Answers saved for review',
            updated=datetime('now','localtime') WHERE url=? AND status='needs_you' RETURNING plan""",
            (url,),
        ).fetchone()
        if not changed:
            raise ValueError("This application is no longer waiting for answers.")
        missing = {f["label"] for f in json.loads(changed[0] or "[]") if f["missing"]}
        entries = data["answers"]
        if not missing or {e["label"] for e in entries} != missing:
            raise ValueError("Answer every outstanding question.")
        for entry in entries:
            label, value = entry["label"], entry["value"].strip()
            if not value or len(value) > 5000:
                raise ValueError("Enter an answer between 1 and 5000 characters.")
            db.execute("INSERT OR REPLACE INTO screening_answers VALUES(?,?,?)", (url, label, value))
            if entry.get("reuse") is True and reusable(label):
                db.execute("INSERT OR REPLACE INTO screening_answers VALUES('',?,?)", (label, value))
        from jobhunter import planner

        planner.approve(db, url, "You answered its questions.")


def reconcile(db, data):
    if not data.get("evidence", "").strip():
        raise ValueError("Describe the confirmation or employer receipt.")
    with db:
        row = db.execute(
            """UPDATE queue SET status='submitted',detail=?,updated=datetime('now','localtime')
            WHERE url=? AND status IN ('unsure','submitting') RETURNING url""",
            (data["evidence"][:500], data["url"]),
        ).fetchone()
        if not row:
            raise ValueError("This application is no longer awaiting confirmation.")
        db.execute("UPDATE applied SET status='applied' WHERE url=? AND status='pending'", row)


def forget(db, data):
    with db:
        db.execute("DELETE FROM screening_answers WHERE scope='' AND label=?", (data["label"],))
