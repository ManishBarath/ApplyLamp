"""Cold email: collect leads, draft, review, send, follow up.

  python -m jobhunter.outreach leads       read the two latest HN "Who is hiring" threads
  python -m jobhunter.outreach add "Company" email@x.com "role"     add a lead by hand
  python -m jobhunter.outreach draft [N]   write drafts/*.txt for you to edit (default 10)
  python -m jobhunter.outreach send        show each draft, send only on 'y'
  python -m jobhunter.outreach followup    one reminder after 6 days if no reply

Sending needs: export GMAIL_ADDRESS=...  GMAIL_APP_PASSWORD=...
"""

import html
import imaplib
import json
import os
import re
import smtplib
import sys
from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import make_msgid

from jobhunter import jobs, places, preferences, target
from jobhunter.paths import ROOT as HERE

DRAFTS = HERE / "drafts"
DAILY_CAP = 20

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
BLOCKED = re.compile(
    r"\b(us|u\.s\.|usa)[ -]?(only|based only)|must be (based|located|authorized) in"
    r"|no (contractors|interns)",
    re.I,
)

NOT_ENGINEERING = re.compile(
    r"business development|\bGTM\b|growth|product manager|marketing|sales"
    r"|commission|designer|recruiter",
    re.I,
)


def profile():
    return json.loads((HERE / "profile.json").read_text())


def wrap(company, middle):
    """Add the greeting and signature. These stay on this machine."""
    me = profile()
    return (
        f"Hi {company} team,\n\n{middle}\n\nCode: {me['github']}\n"
        "Resume attached. Would a short call or a small paid trial task be useful?\n\n"
        "If this is not relevant, no need to reply.\n\n"
        f"Thanks,\n{me['first_name']} {me['last_name']}\n"
    )


def default_body(company, opening):
    pitch = profile()["pitch"]
    work = "\n".join(f"- {w}" for w in pitch["work"])
    return wrap(
        company, f"{opening} {pitch['offer']} {pitch['availability']}\n\n{pitch['background']} Recent work:\n{work}"
    )


def connect():
    db = jobs.connect()
    db.execute("""CREATE TABLE IF NOT EXISTS leads(key TEXT PRIMARY KEY, company TEXT, email TEXT,
        role TEXT, source TEXT, rank INTEGER, sent TEXT, msgid TEXT, followed TEXT, replied TEXT)""")
    if "bounced" not in {row[1] for row in db.execute("PRAGMA table_info(leads)")}:
        db.execute("ALTER TABLE leads ADD COLUMN bounced TEXT")
    if "drafted" not in {row[1] for row in db.execute("PRAGMA table_info(leads)")}:
        db.execute("ALTER TABLE leads ADD COLUMN drafted TEXT")
        for path in DRAFTS.glob("*.txt"):
            db.execute("UPDATE leads SET drafted=? WHERE key=?", (date.today().isoformat(), path.stem))
        db.commit()
    return db


def add(db, company, email, role, source="manual", rank=100):
    return db.execute(
        """INSERT OR IGNORE INTO leads(key,company,email,role,source,rank)
                         VALUES(?,?,?,?,?,?)""",
        (jobs.norm(company), company, email, role, source, rank),
    ).rowcount


def parse(comment):
    """Return (company, email, role, rank) from a HN job comment, or None."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", comment.replace("<p>", "\n")))
    text = re.sub(r"\s*[\[({<]\s*at\s*[\])}>]\s*", "@", text, flags=re.I)
    text = re.sub(r"\s*[\[({<]\s*dot\s*[\])}>]\s*", ".", text, flags=re.I)
    found = EMAIL.search(text)
    if not found or not re.search(r"\bremote\b", text, re.I) or BLOCKED.search(text):
        return None
    head = [p.strip() for p in text.strip().split("\n")[0].split("|")]
    if len(head) < 2:
        return None
    roles = [
        p
        for p in (re.sub(r"https?://\S+", "", h).strip() for h in head[1:])
        if p
        and target.role(p, jobs.ROLE)
        and (target.profession() or not NOT_ENGINEERING.search(p))
        and not (target.senior(p) if target.profession() else jobs.SENIOR.search(p))
    ]
    if not roles:
        return None
    company = re.sub(r"\s*\(.*?\)|https?://\S+", "", head[0]).strip()
    if not company or len(company) > 50 or company.upper().startswith("SEEKING"):
        return None
    rank = (
        3 * bool(re.search(r"\b(contract|contractor|intern|freelance)", text, re.I))
        + 2
        * bool(
            re.search(
                r"worldwide|anywhere|global" + (f"|{places.pattern(preferences.home())}" if preferences.home() else ""),
                text,
                re.I,
            )
        )
        + bool(re.search(r"python|typescript|react|next\.js|\.net|LLM", text, re.I))
    )
    return company, found.group().rstrip("."), roles[0][:100], rank


def leads(db):
    stories = jobs.get("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=12")[
        "hits"
    ]
    threads = [s for s in stories if "who is hiring" in s["title"].lower()][:2]
    for story in threads:
        new = 0
        item = jobs.get(f"https://hn.algolia.com/api/v1/items/{story['objectID']}")
        for c in item["children"]:
            lead = parse(c.get("text") or "")
            if lead:
                company, email, role, rank = lead
                new += add(db, company, email, role, f"https://news.ycombinator.com/item?id={c['id']}", rank)
        db.commit()
        print(f"{story['title']}: {new} new leads")


def subject():
    if not (target.profession() or target.job_types()):
        return "Contract/intern developer, available now"
    return f"{target.work_wanted().capitalize()} {target.profession() or 'developer'}, available now"


def opening(company, role, source):
    if "news.ycombinator.com" in source or source == "manual":
        return f"I saw you are hiring ({role})"
    if "ycombinator.com/companies/" in source and role:
        return f"I came across {company} ({role.rstrip('.')})"
    return f"I have been looking at what {company} is building"


def draft_one(db, key):
    """Write the draft file for one lead and remember that it was drafted."""
    company, email, role, source = db.execute(
        "SELECT company, email, role, source FROM leads WHERE key=?", (key,)
    ).fetchone()
    DRAFTS.mkdir(exist_ok=True)
    path = DRAFTS / f"{key}.txt"
    path.write_text(
        f"To: {email}\nSubject: {subject()}\n"
        f"Source: {source}\n\n{default_body(company, opening(company, role, source))}"
    )
    db.execute("UPDATE leads SET drafted=? WHERE key=?", (date.today().isoformat(), key))
    db.commit()
    return path


def draft(db, limit):
    DRAFTS.mkdir(exist_ok=True)
    rows = db.execute("""SELECT key, company, email, role, source FROM leads
        WHERE sent IS NULL AND drafted IS NULL AND NOT EXISTS (SELECT 1 FROM applied a WHERE a.key=leads.key OR substr(a.key,1,length(leads.key)+1)=leads.key||'|')
        ORDER BY rank DESC""").fetchall()
    made = 0
    for key, _company, _email, _role, source in rows:
        if made >= limit:
            break
        path = draft_one(db, key)
        made += 1
        print(path.relative_to(HERE), "<-", source)
    print(f"{made} drafts. Read each source post and edit the draft before sending.")


def load_env():
    """Read KEY=value lines from .env. Variables already exported win."""
    path = HERE / ".env"
    for line in path.read_text().splitlines() if path.exists() else []:
        key, sep, value = line.partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def credentials():
    load_env()
    try:
        return os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"].replace(" ", "")
    except KeyError as e:
        sys.exit(f"Set {e.args[0]} first.")


def message(sender, to, subject, body, attach=True, reply_to_id=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, to, subject, make_msgid()
    if reply_to_id:
        m["In-Reply-To"] = m["References"] = reply_to_id
    m.set_content(body)
    if attach:
        resume = json.loads((HERE / "profile.json").read_text())["resume"]
        m.add_attachment((HERE / resume).read_bytes(), maintype="application", subtype="pdf", filename=resume)
    return m


def sent_today(db):
    today = date.today().isoformat()
    return db.execute("SELECT COUNT(*) FROM leads WHERE sent=? OR followed=?", (today, today)).fetchone()[0]


def deliver(sender, password, m):
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(sender, password)
        smtp.send_message(m)


def read_draft(key):
    """Return (headers, body) of a draft file."""
    head, _, body = (DRAFTS / f"{key}.txt").read_text().partition("\n\n")
    return dict(line.split(": ", 1) for line in head.splitlines() if ": " in line), body


def send_one(db, key):
    """Send one reviewed draft and record it. Raise ValueError if it must not be sent."""
    if sent_today(db) >= DAILY_CAP:
        raise ValueError("Daily cap reached.")
    row = db.execute("SELECT company, source, role FROM leads WHERE key=? AND sent IS NULL", (key,)).fetchone()
    if (
        not row
        or db.execute(
            "SELECT 1 FROM applied WHERE key=? OR substr(key,1,length(?)+1)=?||'|'", (key, key, key)
        ).fetchone()
    ):
        raise ValueError("Already contacted, or not a known lead.")
    fields, body = read_draft(key)
    if not EMAIL.fullmatch(fields.get("To", "")) or not fields.get("Subject") or not body.strip():
        raise ValueError("Draft needs one valid To address, a Subject and a body.")
    sender, password = credentials()
    m = message(sender, fields["To"], fields["Subject"], body)
    deliver(sender, password, m)
    db.execute(
        "UPDATE leads SET sent=?, msgid=?, email=? WHERE key=?",
        (date.today().isoformat(), m["Message-ID"], fields["To"], key),
    )
    db.commit()
    jobs.record(db, row[0], row[1], row[2], "email", key)


def send(db):
    credentials()
    for path in sorted(DRAFTS.glob("*.txt")):
        key = path.stem
        if (
            db.execute("SELECT 1 FROM leads WHERE key=? AND sent IS NULL", (key,)).fetchone() is None
            or db.execute(
                "SELECT 1 FROM applied WHERE key=? OR substr(key,1,length(?)+1)=?||'|'", (key, key, key)
            ).fetchone()
        ):
            continue
        print(f"\n{'=' * 60}\n{path.read_text()}")
        choice = input("Send? [y]es / [n]ext / [q]uit: ").strip().lower()
        if choice == "q":
            return
        if choice != "y":
            continue
        try:
            send_one(db, key)
            print("Sent.")
        except ValueError as e:
            print(e)


def followup_body(company):
    return (
        f"Hi {company} team,\n\nFollowing up on my note about {target.work_wanted()} "
        "work. Is there an update on the role?\n\nThanks,\n" + profile()["first_name"].split()[0]
    )


SHARED_DOMAINS = (
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "yahoo.com",
    "proton.me",
    "protonmail.com",
    "icloud.com",
)


def check_replies(db):
    """Mark replies and bounces. Return follow-ups due as (key, company, email, body)."""
    sender, password = credentials()
    cutoff = (date.today() - timedelta(days=6)).isoformat()
    today = date.today().isoformat()
    rows = db.execute("""SELECT key, company, email, sent, msgid FROM leads
        WHERE sent IS NOT NULL AND replied IS NULL AND bounced IS NULL""").fetchall()
    due = []
    with imaplib.IMAP4_SSL("imap.gmail.com") as inbox:
        inbox.login(sender, password)
        # All Mail also holds replies you archived; fall back to the inbox elsewhere.
        if inbox.select('"[Gmail]/All Mail"', readonly=True)[0] != "OK":
            inbox.select("INBOX", readonly=True)

        def found(*criteria):
            status, hit = inbox.search(None, *criteria)
            return status == "OK" and bool(hit[0])

        for key, company, email, sent, msgid in rows:
            since = date.fromisoformat(sent).strftime("%d-%b-%Y")
            domain = email.split("@")[1].lower()
            # A shared mail provider's domain would match strangers, so use the full address.
            who = email if domain in SHARED_DOMAINS else domain
            in_thread = msgid and found("SINCE", since, "HEADER", "In-Reply-To", f'"{msgid}"')
            if in_thread or found("SINCE", since, "FROM", f'"{who}"', "NOT", "FROM", f'"{sender}"'):
                db.execute("UPDATE leads SET replied=? WHERE key=?", (today, key))
                db.execute("UPDATE applied SET status='replied' WHERE key=? AND status='applied'", (key,))
                print(f"{company}: replied, check your inbox")
            elif found("SINCE", since, "FROM", '"mailer-daemon"', "TEXT", f'"{email}"'):
                db.execute("UPDATE leads SET bounced=? WHERE key=?", (today, key))
                db.execute("UPDATE applied SET status='bounced' WHERE key=?", (key,))
                print(f"{company}: email to {email} bounced")
            elif sent <= cutoff and not db.execute("SELECT followed FROM leads WHERE key=?", (key,)).fetchone()[0]:
                due.append((key, company, email, followup_body(company)))
        db.commit()
    return due


def send_followup(db, key, body):
    if sent_today(db) >= DAILY_CAP:
        raise ValueError("Daily cap reached.")
    row = db.execute(
        """SELECT email, msgid FROM leads WHERE key=? AND sent IS NOT NULL
                        AND followed IS NULL AND replied IS NULL AND bounced IS NULL""",
        (key,),
    ).fetchone()
    if not row:
        raise ValueError("No follow-up due for this company.")
    sender, password = credentials()
    deliver(
        sender,
        password,
        message(sender, row[0], f"Re: {subject()}", body, attach=False, reply_to_id=row[1]),
    )
    db.execute("UPDATE leads SET followed=? WHERE key=?", (date.today().isoformat(), key))
    db.commit()


def followup(db):
    for key, _, email, body in check_replies(db):
        print(f"\nTo: {email}\n\n{body}")
        if input("Send follow-up? [y/N]: ").strip().lower() == "y":
            try:
                send_followup(db, key, body)
            except ValueError as e:
                print(e)


def main():
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    db = connect()
    if cmd == "leads":
        leads(db)
    elif cmd == "add" and len(args) == 3:
        print("added" if add(db, *args) else "company already in leads")
        db.commit()
    elif cmd == "draft":
        draft(db, int(args[0]) if args else 10)
    elif cmd == "send":
        send(db)
    elif cmd == "followup":
        followup(db)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
