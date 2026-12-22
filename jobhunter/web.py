"""Local web UI. Run `python -m jobhunter.web` and open http://127.0.0.1:8765"""

import contextlib
import io
import json
import re
import secrets
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jobhunter import (
    agent,
    insights,
    jobs,
    llm,
    onboarding,
    outreach,
    places,
    planner,
    preferences,
    referrals,
    runtime,
    search,
    workflow,
)
from jobhunter import review as review_window
from jobhunter import tailor as documents_for
from jobhunter.paths import ROOT as HERE

PORT = 8765
BIND = "0.0.0.0" if runtime.DOCKER else "127.0.0.1"  # Docker publishes the port to this machine only, see compose.yaml
MAX_BODY = 12_000_000
# The server can send email, so other websites must not be able to call it.
TOKEN = secrets.token_urlsafe(24)
LOCK = threading.Lock()  # one change at a time: no double sends
SEARCH_LOCK = threading.Lock()  # searches are slow, so they do not block other actions
STATUSES = ["applied", "assessment", "replied", "interview", "offer", "rejected", "bounced"]
FRESH_DAYS = 21  # results not seen again for this long are hidden


def rows(db, sql, *args):
    cur = db.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur]


def applications(db):
    """Every application, with email history for the cold emails."""
    items = rows(
        db,
        """SELECT a.*, l.email, l.followed, l.replied, l.bounced,
            CAST(julianday('now','localtime') - julianday(l.sent) AS INTEGER) AS age
        FROM applied a LEFT JOIN leads l ON l.key=a.key AND a.channel='email'
        ORDER BY a.day DESC, a.company""",
    )
    history = {}
    for event in rows(db, "SELECT application,stage,occurred FROM application_events ORDER BY id"):
        history.setdefault(event.pop("application"), []).append(event)
    for item in items:
        item["events"] = history.get(item["key"], [])
        if item["email"]:
            item["draft"] = outreach.followup_body(item["company"])
    return items


def state(db):
    flows = {}
    for flow in search.FLOWS:
        found = rows(
            db,
            """SELECT f.*, a.kind AS board FROM finds f
            LEFT JOIN ats a ON a.key=f.key AND f.flow='startups'
            WHERE f.flow=? AND f.hidden=0 AND f.found >= date('now', ?)
            AND NOT EXISTS (SELECT 1 FROM applied ap WHERE ap.requisition=requisition(f.url)
                  OR (f.flow='startups' AND f.key=ap.key))
            ORDER BY COALESCE(f.ai, f.score) DESC, f.found DESC""",
            flow,
            f"-{FRESH_DAYS} days",
        )
        # The same job is often posted on several sites: keep the best-scored copy.
        seen, unique = set(), []
        for f in found:
            same = (f["key"] or f["url"], re.sub(r"[^a-z0-9]", "", f["title"].lower())[:40])
            if same in seen:
                continue
            seen.add(same)
            f["why"] = json.loads(f["why"])
            _, evidence = preferences.evaluate(f, preferences.current())
            f["why"].extend(evidence)
            del f["about"]  # large, and the page does not show it
            if f["board"]:
                f["why"].append(f"Has a {f['board'].title()} job board")
            unique.append(f)
        flows[flow] = unique[:250]
    return {
        "flows": flows,
        "saved_answers": rows(db, "SELECT label,value FROM screening_answers WHERE scope='' ORDER BY label"),
        "mail_review": rows(
            db,
            "SELECT m.*,a.company,a.role,a.url FROM mail_review m JOIN applied a ON a.key=m.application WHERE reviewed=0",
        ),
        "preferences": preferences.current(),
        "goal": preferences.goal(),
        "configured": onboarding.configured(),
        "home": preferences.home(),
        "currency": preferences.currency(),
        "paid_in": places.currencies_by_country(),
        "currencies": {code: sign for code, (sign, _) in places.CURRENCIES.items()},
        "countries": sorted(name.title() if name != "uae" else "UAE" for name in places.COUNTRIES),
        "checks": [] if onboarding.configured() else onboarding.check(),
        "applied": applications(db),
        "stats": insights.stats(db),
        "learned": insights.learned(db),
        "today": db.execute("SELECT date('now','localtime')").fetchone()[0],
        "strong": insights.STRONG,
        "nudge_days": insights.NUDGE_DAYS,
        "followup_days": insights.FOLLOWUP_DAYS,
        "gemini": llm.enabled(),
        "agent": agent.view(db),
        "sent_today": outreach.sent_today(db),
        "cap": outreach.DAILY_CAP,
        "statuses": STATUSES,
        "contacts": referrals.listing(db),
        "referral_statuses": referrals.STATUSES,
    }


def found(db, url):
    items = rows(db, "SELECT * FROM finds WHERE url=?", url)
    if not items:
        raise ValueError("Unknown item. Reload the page.")
    return items[0]


def one_line(value):
    return " ".join(str(value).split())


def run_search(db, d):
    if d["flow"] not in search.FLOWS:
        raise ValueError("Unknown flow.")
    log = []
    with contextlib.redirect_stdout(io.StringIO()):
        search.SEARCH[d["flow"]](db, log.append)
        search.ai_rank(db, log.append)
    return {"log": "\n".join(log)}


def destination(db, d):
    """Where "Review and send" would type your details, to say so before it does."""
    host, known = review_window.destination(found(db, d["url"]))
    return {"host": host, "known": known}


def review(db, d):
    """Open the filled form in a visible window for you to submit. Without a screen, give the link and answers."""
    item = found(db, d["url"])
    host, known = review_window.destination(item)
    if not known and d.get("host") != host:
        raise ValueError(f"Confirm first that your details may be typed on {host}.")
    if not runtime.screen():
        return {"link": item["url"], "answers": review_window.prepared(db, item)}
    window = subprocess.Popen(
        [runtime.tool("python"), "-m", "jobhunter.review", item["url"], host],
        cwd=HERE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    last = ""
    for line in window.stdout:  # the window stays open long after this first report
        if line.startswith('{"review":'):
            window.stdout.close()
            threading.Thread(target=window.wait, daemon=True).start()
            report = json.loads(line)["review"]
            if "error" in report:
                raise ValueError(report["error"])
            return report
        last = line.strip() or last
    window.wait()
    raise ValueError(last or "Could not open the window.")


def mark(db, d):
    item = found(db, d["url"])
    company = item["company"] or one_line(d.get("company", ""))
    if not jobs.norm(company):
        raise ValueError("Enter the company name.")
    if not jobs.record(db, company, item["url"], item["title"], item["platform"]):
        raise ValueError("This application is already recorded.")


def compose(db, d):
    """Prepare the email for one startup. Nothing is sent here."""
    item = found(db, d["url"])
    key = item["key"]
    if (
        db.execute("SELECT 1 FROM leads WHERE key=? AND sent IS NOT NULL", (key,)).fetchone()
        or db.execute(
            "SELECT 1 FROM applied WHERE key=? OR substr(key,1,length(?)+1)=?||'|'", (key, key, key)
        ).fetchone()
    ):
        raise ValueError("You already contacted this company.")
    if not db.execute("SELECT 1 FROM leads WHERE key=?", (key,)).fetchone():
        outreach.add(db, item["company"], item["email"] or "", item["title"], item["url"])
        db.commit()
    path = outreach.DRAFTS / f"{key}.txt"
    if not path.exists():
        outreach.draft_one(db, key)
    fields, body = outreach.read_draft(key)
    to, options = fields.get("To", "").strip(), []
    if not to and item["website"]:
        options = search.find_emails(item["website"])
        to = options[0] if options else ""
    return {
        "key": key,
        "company": item["company"],
        "to": to,
        "options": options,
        "subject": fields.get("Subject", ""),
        "body": body,
        "source": item["url"],
        "website": item["website"],
    }


def tailor(db, d):
    """Rewrite the draft on screen with Gemini. Nothing is saved or sent."""
    item = found(db, d["url"])
    return {"body": llm.pitch(item["company"], item["title"], item["about"] or item["title"])}


def run_tailor(db, d, *flags):
    """Run tailor.py for one job. Runs in .venv, which has RenderCV."""
    item = found(db, d["url"])
    done = subprocess.run(
        [
            runtime.tool("python"),
            "-m",
            "jobhunter.tailor",
            item["url"],
            *flags,
            *(["--again"] if d.get("again") else []),
        ],
        cwd=HERE,
        capture_output=True,
        text=True,
        timeout=900,
    )
    if done.returncode:
        raise ValueError((done.stderr.strip().splitlines() or ["Could not write it."])[-1])
    return json.loads(done.stdout)


def documents(db, d):
    """Make the tailored resume and letter for one job."""
    result = run_tailor(db, d)
    return {k: result[k] for k in ("letter_text", "missing", "kept_original", "refused", "model")}


def why(db, d):
    """The "why this company" answer for one job, without making documents."""
    return run_tailor(db, d, "--why")


def approve(db, d):
    if not found(db, d["url"]):
        raise ValueError("Unknown opening.")
    with db:
        planner.approve(db, d["url"])


def skip(db, d):
    db.execute("UPDATE queue SET status='skipped' WHERE url=?", (d["url"],))
    db.execute("UPDATE finds SET hidden=1 WHERE url=?", (d["url"],))
    db.commit()


def save(db, d):
    row = db.execute("SELECT source FROM leads WHERE key=?", (d["key"],)).fetchone()
    if not row:  # also stops path tricks in `key`
        raise ValueError("Unknown lead.")
    (outreach.DRAFTS / f"{d['key']}.txt").write_text(
        f"To: {one_line(d['to'])}\nSubject: {one_line(d['subject'])}\nSource: {row[0]}\n\n{d['body']}"
    )


def send(db, d):
    save(db, d)  # send exactly what is on screen
    outreach.send_one(db, d["key"])


def add_company(db, d):
    company, website = one_line(d["company"]), one_line(d["website"])
    if "//" not in website:
        website = "https://" + website
    if not jobs.norm(company) or "." not in urlsplit(website).netloc:
        raise ValueError("Enter a company name and its website.")
    search.save(db, "startups", "Added by you", website, company, "", "", 50, ["Added by you, not scored"], website)
    db.commit()


def add_application(db, d):
    company = one_line(d["company"])
    if not jobs.norm(company):
        raise ValueError("Enter a company name.")
    if not jobs.record(db, company, one_line(d.get("url", "")), one_line(d.get("role", ""))):
        raise ValueError("This application is already recorded.")


def hide(db, d):
    db.execute("UPDATE finds SET hidden=1 WHERE url=?", (d["url"],))
    db.commit()


def set_status(db, d):
    if d["status"] not in STATUSES:
        raise ValueError("Unknown status.")
    db.execute("UPDATE applied SET status=? WHERE key=?", (d["status"], d["key"]))
    db.commit()


def people(db, d):
    return {
        "people": referrals.lookup(
            db, one_line(d["company"]), one_line(d.get("role", "")), one_line(d.get("url", "")), bool(d.get("again"))
        )
    }


def review_mail(db, d):
    with db:
        row = db.execute(
            """UPDATE mail_review SET reviewed=1 WHERE id=? AND reviewed=0
            RETURNING application,stage,subject""",
            (d["id"],),
        ).fetchone()
        if not row:
            raise ValueError("This message was already reviewed.")
        if d.get("accept") is True:
            key, stage, subject = row
            url = db.execute("SELECT url FROM applied WHERE key=?", (key,)).fetchone()[0]
            db.execute(
                "UPDATE queue SET status='submitted',detail=? WHERE url=? AND status IN ('unsure','submitting')",
                (subject, url),
            )
            if stage == "receipt":
                db.execute("UPDATE applied SET status='applied' WHERE key=? AND status='pending'", (key,))
            else:
                db.execute("UPDATE applied SET status=? WHERE key=?", (stage, key))


def replies(db, _):
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        outreach.check_replies(db)
    return {"log": log.getvalue()}


ACTIONS = {
    "read_resume": onboarding.read_resume,
    "setup": onboarding.save,
    "keys": onboarding.keys,
    "forget_answer": workflow.forget,
    "preferences": preferences.save,
    "review_mail": review_mail,
    "resume": workflow.resume,
    "confirm": workflow.reconcile,
    "search": run_search,
    "destination": destination,
    "review": review,
    "mark": mark,
    "compose": compose,
    "save": save,
    "send": send,
    "company": add_company,
    "application": add_application,
    "hide": hide,
    "status": set_status,
    "replies": replies,
    "people": people,
    "tailor": tailor,
    "documents": documents,
    "why": why,
    "skip": skip,
    "approve": approve,
    "settings": lambda db, d: agent.save_settings(d),
    "contact_status": lambda db, d: referrals.set_status(db, d["url"], d["status"]),
    "followup": lambda db, d: outreach.send_followup(db, d["key"], d["body"]),
}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="application/json"):
        data = (
            body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body).encode()
        )
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "forbidden"})
        if self.path.startswith("/ui/"):  # the built page; only plain file names, so nothing outside is reachable
            name = self.path.removeprefix("/ui/")
            kind = {".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}.get(Path(name).suffix)
            if kind and re.fullmatch(r"[\w-]+\.\w+", name) and (HERE / "ui/dist" / name).is_file():
                return self.reply(200, (HERE / "ui/dist" / name).read_bytes(), kind)
        if self.path == "/":
            page = (HERE / "web.html").read_text().replace("__TOKEN__", TOKEN)
            return self.reply(200, page, "text/html")
        if self.path == "/api/state" and self.headers.get("X-Token") == TOKEN:
            with contextlib.closing(search.connect()) as db:
                return self.reply(200, state(db))
        if self.path.startswith("/doc?"):  # opened in a tab, so the token is in the address
            query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            if query.get("token") == TOKEN and query.get("which") in ("resume", "letter"):
                row = (
                    search.connect()
                    .execute("SELECT url, company FROM finds WHERE url=?", (query.get("url"),))
                    .fetchone()
                )
                made = row and documents_for.load({"url": row[0], "company": row[1]})
                if made:
                    return self.reply(200, Path(made[query["which"]]).read_bytes(), "application/pdf")
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.local() or not secrets.compare_digest(self.headers.get("X-Token") or "", TOKEN):
            return self.reply(403, {"error": "Reload the page."})
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 <= size <= MAX_BODY:
            return self.reply(413, {"error": "That is too large. Files may be up to 8 MB."})
        name = self.path.removeprefix("/api/")
        action = ACTIONS.get(name)
        if not action:
            return self.reply(404, {"error": "not found"})
        try:
            data = json.loads(self.rfile.read(size) or "{}")
            lock = {
                "search": SEARCH_LOCK,
                "people": contextlib.nullcontext(),
                "tailor": contextlib.nullcontext(),
                "read_resume": contextlib.nullcontext(),
                "documents": contextlib.nullcontext(),
                "why": contextlib.nullcontext(),
                "review": contextlib.nullcontext(),  # apply_lock allows only one window
            }.get(name, LOCK)
            with lock, contextlib.closing(search.connect()) as db:
                result = action(db, data)
            self.reply(200, result or {})
        except SystemExit as e:  # raised when credentials are missing
            self.reply(400, {"error": str(e)})
        except Exception as e:
            self.reply(400, {"error": str(e)})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Open http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
