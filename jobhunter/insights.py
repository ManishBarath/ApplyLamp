"""What is due today, and what is working."""

import math
import re
import shutil
import statistics
import subprocess

from jobhunter import preferences, target

REPLIED = ("assessment", "replied", "interview", "offer", "rejected")
NUDGE_DAYS = 5
FOLLOWUP_DAYS = 6
STRONG = 60


def stats(db):
    """Replies and interviews per channel, and with or without a referral."""
    from jobhunter.agent import prepare

    prepare(db)
    referred = {r[0] for r in db.execute("SELECT key FROM contacts WHERE status='referred'")}
    groups = {}
    for key, channel, status, had_interview in db.execute("""SELECT a.key,coalesce(
            (SELECT platform FROM finds WHERE url=a.url AND a.channel='agent'),a.channel),a.status,
            EXISTS(SELECT 1 FROM application_events e WHERE e.application=a.key AND e.stage IN ('interview','offer'))
            FROM applied a WHERE a.status != 'pending' AND NOT EXISTS (SELECT 1 FROM queue q WHERE q.url=a.url AND q.status IN ('unsure','submitting'))"""):
        for group in (
            ("Channel", channel or "manual"),
            ("Referral", "referred" if key.split("|", 1)[0] in referred else "no referral"),
        ):
            row = groups.setdefault(group, {"by": group[0], "name": group[1], "sent": 0, "replies": 0, "interviews": 0})
            row["sent"] += 1
            row["replies"] += status in REPLIED
            row["interviews"] += bool(had_interview or status in ("interview", "offer"))
    return sorted(groups.values(), key=lambda r: (r["by"], -r["sent"]))


def counts(db):
    """New strong matches, email follow-ups due and referral nudges due."""
    one = lambda sql, *args: db.execute(sql, args).fetchone()[0]
    return {
        "new": one(
            """SELECT COUNT(*) FROM finds WHERE hidden=0 AND first_seen=date('now','localtime')
                      AND COALESCE(ai, score) >= ?""",
            STRONG,
        ),
        "followups": one(
            """SELECT COUNT(*) FROM leads WHERE sent <= date('now','localtime', ?)
                      AND followed IS NULL AND replied IS NULL AND bounced IS NULL""",
            f"-{FOLLOWUP_DAYS} days",
        ),
        "nudges": one(
            """SELECT COUNT(*) FROM contacts WHERE status='contacted'
                      AND updated <= date('now','localtime', ?)""",
            f"-{NUDGE_DAYS} days",
        ),
    }


def notify(db):
    """Desktop notification, only when something needs attention."""
    c = counts(db)
    if any(c.values()) and shutil.which("notify-send"):
        subprocess.run(
            [
                "notify-send",
                "job-hunter",
                f"{c['new']} new strong matches, {c['followups']} follow-ups due, {c['nudges']} referral nudges",
            ],
            check=False,
        )


# ---------- what the outcomes teach ----------

MIN_SAMPLE = 20  # fewer applications than this say nothing about a source or role
WAIT_DAYS = 14  # younger applications may still get an answer
POSITIVE = ("assessment", "replied", "interview", "offer")
ROLE_KINDS = (
    ("AI/ML", r"\bai\b|\bml\b|machine learning|data scien|llm|genai"),
    ("Full stack/web", r"full[- ]?stack|web|front[- ]?end|react"),
    ("Backend/general", r"back[- ]?end|software|developer|engineer|python"),
)


def interval(hits, total):
    """95% Wilson interval for a rate, in percent."""
    z, p = 1.96, hits / total
    middle, spread = p + z * z / (2 * total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    scale = 100 / (1 + z * z / total)
    return max(0, round((middle - spread) * scale, 1)), min(100, round((middle + spread) * scale, 1))


def learned(db):
    """Positive reply rates per source and kind of role, and advice only where the data supports it."""
    groups, sent, answered = {}, 0, 0
    kinds = ROLE_KINDS
    if target.profession():
        names = preferences.current().get("role_keywords") or [target.profession()]
        kinds = [(name, re.escape(name)) for name in names]
    for role, source, good, any_answer in db.execute(f"""SELECT a.role,
            COALESCE((SELECT platform FROM finds WHERE url=a.url AND a.channel='agent'), NULLIF(a.channel,''), 'manual'),
            a.status IN {POSITIVE} OR EXISTS(SELECT 1 FROM application_events e WHERE e.application=a.key AND e.stage IN {POSITIVE}),
            a.status IN {REPLIED} FROM applied a
            WHERE a.status NOT IN ('pending','bounced') AND a.day <= date('now','localtime','-{WAIT_DAYS} days')"""):
        sent, answered = sent + 1, answered + bool(any_answer or good)
        kind = next((name for name, pattern in kinds if re.search(pattern, role or "", re.I)), "Other")
        for key in (("Source", source), ("Role", kind)):
            row = groups.setdefault(key, [0, 0])
            row[0], row[1] = row[0] + 1, row[1] + bool(good)
    result = {"applications": sent, "answered": answered, "groups": [], "advice": []}
    if not answered:
        # Zero recorded answers more likely means that nobody is recording them.
        result["advice"] = (
            [
                f"No employer answer is recorded yet for the {sent} applications older than {WAIT_DAYS} days. "
                "Until some are, nothing can be learned about what works."
            ]
            if sent
            else []
        )
        return result
    for (by, name), (total, good) in sorted(groups.items()):
        if total >= MIN_SAMPLE:
            low, high = interval(good, total)
            result["groups"].append(
                {
                    "by": by,
                    "name": name,
                    "sent": total,
                    "positive": good,
                    "rate": round(100 * good / total, 1),
                    "low": low,
                    "high": high,
                }
            )
    for by in ("Source", "Role"):
        rows = sorted((g for g in result["groups"] if g["by"] == by), key=lambda g: g["rate"])
        if len(rows) > 1 and rows[-1]["low"] > rows[0]["high"]:
            best, worst = rows[-1], rows[0]
            result["advice"].append(
                f"{by}: {best['name']} gets positive replies {best['rate']}% of the time and "
                f"{worst['name']} {worst['rate']}%. Prefer {best['name']}."
            )
    if not result["advice"]:
        result["advice"] = ["No clear difference yet between sources or roles."]
    return result


# ---------- how fast ----------


def speed(db):
    """Median minutes from posting to spotting and to sending, for openings spotted within a day of being posted."""
    rows = db.execute("""SELECT (julianday(f.spotted) - julianday(f.posted)) * 1440,
            (julianday(q.updated, 'utc') - julianday(f.posted)) * 1440
        FROM finds f LEFT JOIN queue q ON q.url=f.url AND q.status='submitted'
        WHERE f.posted != '' AND julianday(f.spotted) - julianday(f.posted) BETWEEN 0 AND 1""").fetchall()
    result = {}
    for name, values in (("spotted", [r[0] for r in rows]), ("sent", [r[1] for r in rows if r[1] is not None])):
        result[name] = {"n": len(values), "minutes": round(statistics.median(values)) if values else None}
    return result
