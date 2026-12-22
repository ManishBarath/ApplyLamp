"""The database, how companies and postings are told apart, and two simple job feeds."""

import html
import json
import re
import sqlite3
import urllib.request
from datetime import date

from jobhunter import preferences, workflow
from jobhunter.paths import ROOT

DB = ROOT / "jobs.db"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "job-finder/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def job(company, title, url, location="", kind="", text="", pay=""):
    return dict(
        company=company,
        title=title,
        url=url,
        location=location or "",
        kind=kind or "",
        text=re.sub(r"<[^>]+>", " ", html.unescape(text or "")),
        pay=pay or "",
    )


def salary(low, high, currency="$", period=""):
    """Format a structured salary range, or '' if none."""
    if not low and not high:
        return ""
    amount = f"{currency}{low:,.0f}" + (f" – {currency}{high:,.0f}" if high and high != low else "")
    return amount + (f" / {period}" if period else "")


def remoteok():
    for j in get("https://remoteok.com/api")[1:]:
        yield job(
            j["company"],
            j["position"],
            j["url"],
            j.get("location"),
            " ".join(j.get("tags", [])),
            j.get("description"),
            salary(j.get("salary_min"), j.get("salary_max"), "$", "year"),
        )


def remotive():
    category = "" if preferences.current().get("profession") else "?category=software-dev"
    for j in get(f"https://remotive.com/api/remote-jobs{category}")["jobs"]:
        yield job(
            j["company_name"],
            j["title"],
            j["url"],
            j.get("candidate_required_location"),
            j.get("job_type"),
            j.get("description"),
            j.get("salary"),
        )


def norm(company):
    name = re.sub(r"\b(inc|llc|ltd|gmbh|corp|pvt)\b\.?", "", company.lower())
    return re.sub(r"[^a-z0-9]", "", name)


def connect():
    db = sqlite3.connect(DB, timeout=30, check_same_thread=False)
    db.create_function("requisition", 1, workflow.requisition, deterministic=True)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS applied(key TEXT PRIMARY KEY, company TEXT, url TEXT, day TEXT);
      CREATE TABLE IF NOT EXISTS contacts(url TEXT PRIMARY KEY, key TEXT, company TEXT, name TEXT,
        headline TEXT, kind TEXT, role TEXT, job_url TEXT, status TEXT, updated TEXT);
    """)

    def applied_columns():
        return {row[1] for row in db.execute("PRAGMA table_info(applied)")}

    have = applied_columns()
    if not {"role", "channel", "status", "requisition"} <= have:
        db.execute("BEGIN IMMEDIATE")
        # Another process may have finished the migration while we waited.
        have = applied_columns()
    for column in ("role", "channel", "status"):
        if column not in have:
            db.execute(f"ALTER TABLE applied ADD COLUMN {column} TEXT DEFAULT ''")
    if "requisition" not in have:
        db.execute("ALTER TABLE applied ADD COLUMN requisition TEXT")
        db.execute("UPDATE applied SET requisition=requisition(url)")
    db.execute("CREATE INDEX IF NOT EXISTS applied_requisition ON applied(requisition)")
    workflow.prepare(db)
    db.commit()
    return db


def record(db, company, url="", role="", channel="manual", key=None, status="applied", commit=True):
    """Deduplicate postings by canonical URL and company-only outreach by company key."""
    company_key = key or norm(company)
    identity = workflow.requisition(url)
    if identity and channel != "email":
        key = company_key + "|" + identity
    added = db.execute(
        """INSERT OR IGNORE INTO applied(key,company,url,day,role,channel,status,requisition)
                          SELECT ?,?,?,?,?,?,?,? WHERE ?='' OR NOT EXISTS
                          (SELECT 1 FROM applied WHERE requisition=?)""",
        (
            key or norm(company),
            company,
            url,
            date.today().isoformat(),
            role,
            channel,
            status,
            identity,
            identity,
            identity,
        ),
    ).rowcount
    if commit:
        db.commit()
    return bool(added)
