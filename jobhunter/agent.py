"""The 24/7 agent. A systemd timer runs one round every 15 minutes.

  python -m jobhunter.agent            run one round
  python -m jobhunter.agent loop       run rounds forever, one every 15 minutes (used by Docker)
  python -m jobhunter.agent status     show settings, last runs and the queue

Each round runs whatever is due: company boards, free feeds, email alerts, web search,
ranking, then a tailored resume and letter for the best new jobs, then their forms.
It submits nothing until "submit" is true in agent.json (or the switch in the web page).
"""

import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

from jobhunter import (
    addons,
    boards,
    feeds,
    inbox,
    insights,
    jobs,
    llm,
    net,
    outreach,
    planner,
    preferences,
    screening,
    search,
    workflow,
)
from jobhunter.paths import ROOT as HERE

SETTINGS = HERE / "agent.json"
OUTBOX = HERE / ".unsent_news"
DEFAULTS = {
    "cooldown_days": 0,
    "sync_inbox": False,
    "planner": False,  # True: the planner logs its own choices beside the fixed pipeline, and sends nothing
    "planner_control": False,  # True: only openings the planner approves are prepared or sent
    "paused": False,
    "submit": False,  # False: check the form and list the answers, send nothing
    "consent": False,  # True: tick required "I agree to the privacy policy" boxes for you
    "min_score": 75,  # AI match needed before documents are made
    "daily_cap": 10,  # most applications sent in a day
    "documents_per_day": 150,
    "email_me": False,  # True: email yourself when a job is ready or needs you
    "firecrawl_reserve": 250,  # web search stops when fewer credits are left this month
}
PER_ROUND = 15  # jobs handled in one round; the service timeout must be long enough for these
APPLY_ON = (
    "greenhouse",
    "lever",
    "ashby",
    "workday",
    "workable",
    "recruitee",
    "breezy",
    "pinpoint",
)  # forms the agent can read
PREVIEW_ONLY = ("workable:", "recruitee:", "breezy:", "pinpoint:")  # checked and prepared, but you press Submit
STATUSES = {
    "review": "Queued for review",
    "ready": "Ready",
    "needs_you": "Needs you",
    "submitted": "Submitted",
    "unsure": "Check if it was sent",
    "submitting": "Check if it was sent",
    "failed": "Failed",
    "skipped": "Skipped",
}


def settings():
    saved = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save_settings(changes):
    new = settings()
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise ValueError("Unknown setting.")
        new[key] = value is True if isinstance(DEFAULTS[key], bool) else max(0, min(1000, int(value)))
    SETTINGS.write_text(json.dumps(new, indent=1) + "\n")
    return new


def prepare(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS screening_review(url TEXT PRIMARY KEY,version TEXT,signature TEXT,answers TEXT);
      CREATE TABLE IF NOT EXISTS runs(task TEXT PRIMARY KEY, last REAL, note TEXT);
      CREATE TABLE IF NOT EXISTS told(url TEXT PRIMARY KEY);
      CREATE TABLE IF NOT EXISTS queue(url TEXT PRIMARY KEY, key TEXT, status TEXT, detail TEXT,
        plan TEXT, tries INTEGER DEFAULT 0, created TEXT, updated TEXT);""")
    planner.prepare(db)


def put(db, job, status, detail="", plan=None):
    now = time.strftime("%Y-%m-%d %H:%M")
    db.execute(
        """INSERT INTO queue(url,key,status,detail,plan,tries,created,updated) VALUES(?,?,?,?,?,1,?,?)
                  ON CONFLICT(url) DO UPDATE SET status=excluded.status, detail=excluded.detail,
                    plan=COALESCE(excluded.plan, plan), tries=tries+1, updated=excluded.updated""",
        (job["url"], job["key"], status, detail[:500], json.dumps(plan) if plan is not None else None, now, now),
    )
    db.commit()


def candidates(db, conf, limit):
    """Best jobs the agent may handle: fits, can be done from where you are, and not applied to before."""
    extra = addons.with_form()
    marks = ",".join("?" * len(extra)) or "''"
    cur = db.execute(
        f"""SELECT f.* FROM finds f LEFT JOIN queue q ON q.url=f.url
        WHERE f.hidden=0 AND (f.flow='careers' OR f.platform IN ({marks})) AND f.reach IN ('local','remote') AND COALESCE(f.ai, CASE WHEN ? THEN f.score END) >= ?
          AND (q.status IN ('review','ready') OR f.found >= date('now','-3 days')) AND (length(f.about) >= 200 OR f.platform IN ({marks})) AND f.key != ''
          AND NOT EXISTS (SELECT 1 FROM applied a WHERE a.requisition=requisition(f.url)
              OR (? > 0 AND (a.key=f.key OR substr(a.key,1,length(f.key)+1)=f.key||'|')
                  AND a.day>date('now','localtime',?)))
          AND NOT EXISTS (SELECT 1 FROM queue other WHERE other.url != f.url
              AND requisition(other.url)=requisition(f.url) AND other.status NOT IN ('failed','skipped'))
          AND (q.url IS NULL OR q.status='review' OR (q.status='failed' AND q.tries < 3) OR (q.status='ready' AND ?))
        ORDER BY q.status='review' DESC, f.posted DESC, f.ai DESC, f.score DESC""",
        (
            *extra,
            not llm.enabled(),
            conf["min_score"],
            *extra,
            conf["cooldown_days"],
            f"-{conf['cooldown_days']} days",
            conf["submit"],
        ),
    )
    names = [c[0] for c in cur.description]
    rows, companies, identities = [], set(), set()
    approved = planner.verdicts(db) if conf.get("planner_control") else None
    for r in cur:
        job = dict(zip(names, r))
        identity = workflow.requisition(job["url"])
        if identity in identities:
            continue
        if not preferences.evaluate(job, preferences.current())[0]:
            continue
        if approved is not None and approved.get(job["url"]) != "apply":
            continue  # not judged yet counts as no
        if (job["board"].split(":")[0] in APPLY_ON or job["platform"] in extra) and job["key"] not in companies:
            identities.add(identity)
            companies.add(job["key"])
            rows.append(job)
    return rows[:limit]


@contextlib.contextmanager
def apply_lock():
    """One process applies at a time, so the daily cap and duplicate checks hold.

    Yields False, without waiting, when another one has it: an agent round or a window you are reviewing."""
    with open(HERE / ".apply.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def status_in_queue(db, job):
    row = db.execute("SELECT status FROM queue WHERE url=?", (job["url"],)).fetchone()
    return row and row[0]


def send_form(db, job, addon, docs, consent, may_send):
    """Check the form, or send it when allowed. Return (status, detail, plan)."""
    from jobhunter import apply

    # Written before the click: if anything crashes after it, the job is never sent twice.
    def before():
        with db:
            if not jobs.record(
                db, job["company"], job["url"], job["title"], "agent", job["key"], status="pending", commit=False
            ):
                raise ValueError("This application has already been recorded.")
            put(db, job, "submitting", "Check your receipt before retrying.")

    submit = before if may_send else None
    if addon:
        return addon.run(job, docs, consent, submit)
    if job["board"].startswith("workday:"):
        from jobhunter import workday

        return workday.run(job, docs, consent, submit)
    return apply.run(job, docs, consent, submit)


def settle(db, job, status, detail):
    """Record what the outcome means for the opening. Return (status, detail) for the queue."""
    if job["board"].startswith(PREVIEW_ONLY) and status == "ready":
        return "needs_you", "Preview complete. Review and submit the form manually."
    if status == "already":  # applied earlier, by you: record it so it is never tried again
        jobs.record(db, job["company"], job["url"], job["title"], job["platform"], job["key"])
        status = "skipped"
    if status == "skipped":
        db.execute("UPDATE finds SET hidden=1 WHERE url=?", (job["url"],))
    if status == "rejected":  # the page itself says it was not sent
        db.execute(
            "DELETE FROM applied WHERE requisition(url)=? AND url=? AND channel='agent'",
            (workflow.requisition(job["url"]), job["url"]),
        )
        status = "needs_you"
    if status == "submitted":
        db.execute("UPDATE applied SET status='applied' WHERE url=? AND status='pending'", (job["url"],))
    return status, detail


def headline(job, status, detail):
    return f"{STATUSES[status]}: {job['title']} at {job['company']}" + (f" ({detail})" if detail else "")


def handle(db, conf, log):
    """Make documents for the best new jobs, then check or submit their forms."""
    from jobhunter import tailor

    one = lambda sql: db.execute(sql).fetchone()[0]
    room = conf["documents_per_day"] - one("SELECT COUNT(*) FROM queue WHERE created >= date('now','localtime')")
    sent = one(
        "SELECT COUNT(*) FROM queue WHERE status IN ('submitted','unsure','submitting') AND updated >= date('now','localtime')"
    )
    extra, news, down = addons.with_form(), [], set()  # down: sites that need you to sign in, or have had enough today
    for job in candidates(db, conf, PER_ROUND):
        if not net.online(fresh=True):
            log("Offline: the remaining jobs wait for the next round.")
            break
        inferred = screening.saved(db, job["url"])
        reviewed = workflow.answers(db, job["url"])
        job["screening_answers"] = {**{label: result[0] for label, result in inferred.items()}, **reviewed}
        may_send = conf["submit"] and sent < conf["daily_cap"]
        queued = status_in_queue(db, job)
        if job["board"].startswith(PREVIEW_ONLY) or queued == "review":
            may_send = False
        if (queued == "ready" and not may_send) or (not queued and room <= 0):
            continue
        if may_send and outreach.profile().get("email", "").lower().endswith("@example.com"):
            raise ValueError("Personalize profile.json before enabling submission.")
        if job["platform"] in down:
            continue
        try:
            addon = extra.get(job["platform"])
            if hasattr(addon, "describe") and len(job["about"] or "") < 200:
                job["about"] = addon.describe(job["url"]) or job["about"]
                db.execute("UPDATE finds SET about=? WHERE url=?", (job["about"], job["url"]))
            docs = tailor.make(job)
            room -= not queued
            status, detail, plan = send_form(db, job, addon, docs, conf["consent"], may_send)
        except llm.Busy as e:
            log(str(e))
            break
        except Exception as e:
            status, detail, plan = "failed", f"{type(e).__name__}: {e}", None
            if status_in_queue(db, job) == "submitting":
                status, detail = "unsure", "The browser failed after Submit was pressed. " + detail
        for field in plan or []:
            label = field["label"]
            if not field.get("missing") and label in inferred and label not in reviewed:
                field["evidence"] = inferred[label][1]
        if status != "submitted" and not net.online(fresh=True):
            # A page that did not load looks like a closed job or a broken form: trust none of it.
            if status_in_queue(db, job) == "submitting":  # Submit was pressed: never send it again
                put(db, job, "unsure", "The network dropped after Submit was pressed. Check your email.", plan)
                news.append(headline(job, "unsure", ""))
            log("Offline: stopped. The remaining jobs wait for the next round.")
            break
        if status == "login":  # nothing was tried: do not use up this job
            down.add(job["platform"])
            news.append(detail)
            log(detail)
            continue
        status, detail = settle(db, job, status, detail)
        if "application limit was reached" in detail:  # stop before using up more jobs
            down.add(job["platform"])
        if status in ("submitted", "unsure"):
            sent += 1
        put(db, job, status, detail, plan)
        news.append(headline(job, status, detail))
        log(news[-1])
    return news


def tell(conf, news):
    if news and shutil.which("notify-send"):
        subprocess.run(["notify-send", "job-hunter", "\n".join(news)[:400]], check=False)
    if not conf["email_me"]:
        return
    news = (OUTBOX.read_text().splitlines() if OUTBOX.exists() else []) + news
    if not news:
        return
    try:
        sender, password = outreach.credentials()
        outreach.deliver(
            sender,
            password,
            outreach.message(
                sender,
                sender,
                f"job-hunter: {len(news)} update(s)",
                "\n".join(news) + "\n\nOpen http://127.0.0.1:8765\n",
                attach=False,
            ),
        )
    except OSError:  # no network: send it with a later round
        OUTBOX.write_text("\n".join(news[-50:]) + "\n")
    else:
        OUTBOX.unlink(missing_ok=True)


def rank(db, log):
    total = 0
    for _ in range(3):
        done = llm.rank(db)
        total += done
        if not done:
            break
    log(f"Gemini ranked {total} jobs")


def feeds_task(db, log):
    search.search_feeds(db, log)


def web_task(db, log):
    search.search_web(db, log, settings()["firecrawl_reserve"])


# (name, minutes between runs, function)
TASKS = [
    ("employer list", 7 * 1440, lambda db, log: log(f"Employer list: {boards.update(db)} new boards")),
    ("email alerts", 15, feeds.alerts),
    ("new feeds", 60, feeds.fresh),
    ("linked boards", 60, boards.check_links),
    ("free feeds", 120, feeds_task),
    ("startups", 1440, search.search_startups),
    ("web search", 2 * 1440, web_task),
    ("company boards", 15, lambda db, log: search.search_careers(db, log)),
    ("application inbox", 60, inbox.sync),
    ("screening review", 15, screening.review),
    ("ranking", 15, rank),
    ("planner", 480, planner.shadow),
]


def tick(db, log=print):
    conf = settings()
    if conf["paused"]:
        return log("Paused.")
    if not net.online(fresh=True):
        return log("Offline: nothing was run.")
    prepare(db)
    last = dict(db.execute("SELECT task, last FROM runs"))
    for name, minutes, task in TASKS:
        if name == "application inbox" and not conf["sync_inbox"]:
            continue
        if name == "ranking" and not llm.enabled():
            continue
        if name == "planner":
            if not (conf["planner"] or conf["planner_control"]):
                continue
            if not llm.enabled():
                if conf["planner_control"]:
                    log("The planner is in control but has no model key, so nothing new is sent.")
                continue
            minutes = 15 if conf["planner_control"] else minutes
        if time.time() - last.get(name, 0) < minutes * 60 - 120:
            continue
        notes, finished = [], time.time()
        try:
            task(db, lambda m, notes=notes: (notes.append(str(m)), log(m)))
        except (Exception, SystemExit) as e:  # one broken source must not stop the rest
            notes.append(f"FAILED {type(e).__name__}: {e}")
            log(f"{name}: {notes[-1]}")
            finished = time.time() - max(0, minutes - 60) * 60  # try again within the hour
            if not isinstance(e, (ValueError, OSError, SystemExit)):
                traceback.print_exc()
        if not net.online(fresh=True):  # not recorded as run, so it runs again once back online
            db.commit()
            log(f"Offline during {name}: stopped.")
            break
        db.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?)", (name, finished, "; ".join(notes)[:600]))
        db.commit()
    apply_round(db, conf, log)


def yours_to_send(db, conf, log):
    """Fresh strong openings on sites the agent cannot fill: tell you at once, so you can be early."""
    extra, news = addons.with_form(), []
    approved = planner.verdicts(db) if conf["planner_control"] else {}
    cur = db.execute(
        """SELECT * FROM finds f WHERE hidden=0 AND reach IN ('local','remote') AND posted >= datetime('now','-1 day')
        AND COALESCE(ai, CASE WHEN ? THEN score END) >= ?
        AND url NOT IN (SELECT url FROM queue UNION SELECT url FROM told)
        AND NOT EXISTS (SELECT 1 FROM applied a WHERE a.requisition=requisition(f.url))
        ORDER BY posted DESC""",
        (not llm.enabled(), conf["min_score"]),
    )
    names = [c[0] for c in cur.description]
    for job in [dict(zip(names, r)) for r in cur]:
        fillable = job["board"].split(":")[0] in APPLY_ON or job["platform"] in extra
        if fillable or approved.get(job["url"]) == "skip" or not preferences.evaluate(job, preferences.current())[0]:
            continue
        db.execute("INSERT INTO told VALUES(?)", (job["url"],))
        news.append(f"Apply now: {job['title']} at {job['company']} {job['url']}")
        log(news[-1])
        if len(news) == 3:  # the rest follow with later rounds
            break
    db.commit()
    return news


def apply_round(db, conf, log):
    with apply_lock() as free:
        if not free:
            return log("Another application is open, so the forms wait for the next round.")
        tell(conf, handle(db, conf, log) + yours_to_send(db, conf, log))


def view(db):
    """Everything the web page shows about the agent."""
    prepare(db)
    cur = db.execute("""SELECT q.*, f.company, f.title, f.location, COALESCE(f.ai,f.score) AS ai, f.pay FROM queue q JOIN finds f ON f.url=q.url
        WHERE q.status != 'skipped' AND (q.status IN ('submitted','unsure','submitting')
              OR q.url NOT IN (SELECT url FROM applied)) ORDER BY q.status IN ('needs_you','unsure','submitting') DESC,q.updated DESC LIMIT 250""")
    names = [c[0] for c in cur.description]
    queue = [dict(zip(names, r)) for r in cur]
    for q in queue:
        q["plan"] = json.loads(q["plan"] or "[]")
        for field in q["plan"]:
            if field.get("missing"):
                field["reusable"] = workflow.reusable(field["label"])
    total, checked, india, week = db.execute("""SELECT COUNT(*), SUM(checked IS NOT NULL), SUM(india),
        SUM(checked > strftime('%s','now') - 86400) FROM watch""").fetchone()
    coverage = [
        dict(zip(("platform", "found", "eligible", "submitted", "blocked", "uncertain"), row))
        for row in db.execute(
            """
        SELECT f.platform,count(*),sum(f.reach IN ('remote','local') AND coalesce(f.ai,f.score)>=?),
        sum(CASE WHEN q.status='submitted' THEN 1 ELSE 0 END),
        sum(CASE WHEN q.status='needs_you' THEN 1 ELSE 0 END),
        sum(CASE WHEN q.status IN ('unsure','submitting') THEN 1 ELSE 0 END)
        FROM finds f LEFT JOIN queue q ON q.url=f.url WHERE f.flow!='startups'
        GROUP BY f.platform ORDER BY 4 DESC,2 DESC""",
            (settings()["min_score"],),
        )
    ]
    return {
        "coverage": coverage,
        "planner": planner.view(db),
        "speed": insights.speed(db),
        "settings": settings(),
        "queue": queue,
        "statuses": STATUSES,
        "runs": [
            {"task": t, "minutes": int((time.time() - at) / 60), "note": n}
            for t, at, n in db.execute("SELECT task,last,note FROM runs ORDER BY last DESC")
        ],
        "boards": {"total": total, "checked": checked or 0, "india": india or 0, "day": week or 0},
    }


def loop():
    """A round every 15 minutes, for places without systemd such as Docker."""
    while True:
        subprocess.run([sys.executable, "-m", "jobhunter.agent"], check=False)
        time.sleep(15 * 60)


def main():
    if sys.argv[1:] == ["loop"]:
        return loop()
    db = search.connect()
    prepare(db)
    if sys.argv[1:] == ["status"]:
        v = view(db)
        print(json.dumps({k: v[k] for k in ("settings", "boards", "runs")}, indent=1))
        for q in v["queue"]:
            print(f"{STATUSES[q['status']]} | {q['company']} | {q['title']} | {q['detail']}")
        return
    with open(HERE / ".agent.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return print("Another round is still running.")
        print(f"## {time.strftime('%Y-%m-%d %H:%M')}", flush=True)
        tick(db, lambda m: print(m, flush=True))


if __name__ == "__main__":
    os.chdir(HERE)
    main()
