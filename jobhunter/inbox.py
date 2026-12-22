"""Read-only application mail. Ambiguous matches remain in the mailbox."""

import email
import email.policy
import imaplib
import re
from datetime import date, timedelta

from jobhunter import outreach

STAGES = [
    ("rejected", r"unfortunately|not selected|unsuccessful|application rejection"),
    ("offer", r"offer letter|offer of employment"),
    ("interview", r"interview invitation|invite.*interview|schedule.*interview"),
    ("assessment", r"assessment invitation|coding assessment|take.home assessment"),
    ("receipt", r"application received|received your application|thanks? you for applying|thank you for applying"),
]


def match(subject, applications):
    subject = " ".join(subject.casefold().split())
    stage = next((name for name, pattern in STAGES if re.search(pattern, subject)), None)
    if not stage:
        return None
    hits = [
        key
        for key, company, role in applications
        if company
        and role
        and all(
            re.search(r"(?<!\w)" + re.escape(term.strip().casefold()) + r"(?!\w)", subject) for term in (company, role)
        )
    ]
    return (hits[0], stage) if len(hits) == 1 else None


def sync(db, log):
    sender, password = outreach.credentials()
    apps = db.execute("SELECT key,company,role FROM applied").fetchall()
    since = (date.today() - timedelta(days=14)).strftime("%d-%b-%Y")
    with imaplib.IMAP4_SSL("imap.gmail.com", timeout=30) as mail:
        mail.login(sender, password)
        mail.select("INBOX", readonly=True)
        status, ids = mail.uid("search", None, "SINCE", since)
        if status != "OK":
            raise ValueError("Mailbox search failed.")
        for uid in ids[0].split()[-200:]:
            status, parts = mail.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT)])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            msg = email.message_from_bytes(parts[0][1], policy=email.policy.default)
            subject, identifier = str(msg.get("Subject", "")), msg.get("Message-ID")
            hit = match(subject, apps)
            if hit and identifier:
                db.execute(
                    "INSERT OR IGNORE INTO mail_review(id,application,stage,subject) VALUES(?,?,?,?)",
                    (str(identifier), *hit, subject[:500]),
                )
        db.commit()
    log("Application inbox checked.")
