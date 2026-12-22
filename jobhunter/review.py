"""Open one application in a visible Chrome window with the plan filled in. You press Submit.

  python -m jobhunter.review URL [HOST]

HOST is needed when the form is on a service the agent does not know: naming it is your yes to typing there.
Nothing here clicks Submit or solves a CAPTCHA. The application is recorded only when a confirmation is seen.
The line starting with {"review": tells the dashboard what was filled. Nothing is printed after it.
"""

import json
import os
import re
import sys
import time
from urllib.parse import urlsplit

from jobhunter import agent, jobs, outreach, runtime, screening, search, tailor, workflow
from jobhunter.paths import ROOT as HERE

WINDOW_MINUTES = 60  # a forgotten window must not hold back the agent for ever
# Narrower than apply.DONE: you browse here yourself, and postings say "thank you for your interest".
SENT = re.compile(
    r"thank(s| you) for (applying|your application)|application (has been |was )?(successfully )?(submitted|received)"
    r"|successfully (submitted|applied)|we('ve| have) received your application",
    re.I,
)


def opening(db, url):
    cur = db.execute("SELECT * FROM finds WHERE url=?", (url,))
    row = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], row)) if row else None


def may_be_sent(db, url):
    return bool(
        db.execute("SELECT 1 FROM applied WHERE requisition=requisition(?)", (url,)).fetchone()
        or db.execute(
            """SELECT 1 FROM queue WHERE requisition(url)=requisition(?)
            AND status IN ('submitted','unsure','submitting')""",
            (url,),
        ).fetchone()
    )


def destination(job):
    """(the host your details would be typed on, whether it is a service the agent knows)."""
    from jobhunter import apply

    address = apply.form_url(job["url"], job["board"])
    return urlsplit(address).hostname or "", apply.known(address, job["board"])


def allowed(url, board, host):
    """May this page get your details, or be believed when it says they arrived? `host` is the one you agreed to."""
    from jobhunter import apply

    return apply.trusted(url, board) and (apply.known(url, board) or urlsplit(url).hostname == host)


def prepared(db, job):
    """The answers to copy by hand, where no window can be opened."""
    profile, docs = outreach.profile(), tailor.load(job) or {}
    row = db.execute("SELECT plan FROM queue WHERE url=?", (job["url"],)).fetchone()
    basics = {
        k: profile.get(k) for k in ("first_name", "last_name", "email", "phone", "location", "linkedin", "github")
    }
    answers = {k.replace("_", " ").capitalize(): v for k, v in basics.items()}
    answers |= {
        f["label"]: f["value"] for f in json.loads((row and row[0]) or "[]") if not str(f["value"]).endswith(".pdf")
    }
    answers |= {"Why this company": docs.get("why"), "Cover letter": docs.get("letter_text")}
    return [{"label": k, "value": str(v)} for k, v in answers.items() if v]


def documents(job):
    """The tailored files, or your own resume when none can be made."""
    try:
        return tailor.make(job)
    except Exception as e:  # no model, no quota or a short posting: still open the form
        print(f"Not tailored: {e}")
    own = outreach.profile().get("resume")
    return tailor.load(job) or {
        "resume": str(HERE / own) if own else None,
        "letter": None,
        "letter_text": "",
        "why": "",
    }


def fill_form(page, job, docs, consent, here):
    """Open the form and type every answer there is. Return (note, plan, labels left for you)."""
    from jobhunter import apply

    moved = "The page moved to another site, so nothing was typed.", [], []
    page.goto(apply.form_url(job["url"], job["board"]), wait_until="domcontentloaded", timeout=45000)
    if not here(page.url):
        return moved
    profile = {**outreach.profile(), "reviewed": job["screening_answers"]}
    plan = apply.read_form(page, profile, docs, consent, apply.country_of(job["location"]))
    if not here(page.url):  # a script may move the page after it loads
        return moved
    if plan is None:
        return "No application form was found, so nothing was typed.", [], []
    left = []
    for f in sorted(plan, key=lambda f: f["type"] != "file"):  # one at a time: one failure must not stop the rest
        try:
            apply.fill(page, [f])
        except Exception:
            left.append(f["label"])
        if not f["value"] and not f.get("filled"):
            left.append(f["label"])
    if not any(f["type"] == "file" and f["value"] == docs["resume"] and f["label"] not in left for f in plan):
        left.append("Resume")
    return "", apply.described(plan), left


def confirmations(page):
    return len(SENT.findall(page.locator("body").inner_text()))


def watch(browser, context, here, before, seconds):
    """Wait while you work in the window. True once a confirmation appears where `here(url)` is true."""
    from jobhunter import apply

    end = time.time() + seconds
    while context.pages and browser.is_connected() and time.time() < end:
        for page in context.pages:
            try:
                if here(page.url) and confirmations(page) > before and not apply.submit_button(page):
                    return True
                page.wait_for_timeout(1000)
            except Exception:  # the page is loading or was just closed
                time.sleep(0.2)
    return False


def record(db, job, plan):
    with db:
        jobs.record(db, job["company"], job["url"], job["title"], job["platform"], job["key"], commit=False)
        db.execute("UPDATE applied SET status='applied' WHERE url=? AND status='pending'", (job["url"],))
        agent.put(db, job, "submitted", "You pressed Submit and the confirmation appeared.", plan or None)


def show(db, job, report, headless=False, seconds=WINDOW_MINUTES * 60, agreed=""):
    """Fill the form, report what is left, then wait for you. Record it only if a confirmation is seen."""
    from playwright.sync_api import sync_playwright

    from jobhunter import apply, workday

    board = "workday:" if job["board"].startswith("workday:") else job["board"]
    if not apply.trusted(apply.form_url(job["url"], job["board"]), board):
        return report({"error": "The form is on another site, so it was not opened. Use Read the posting."})
    host, familiar = destination(job)
    if not familiar and agreed != host:
        return report(
            {
                "error": f"{host} is not a service the agent knows, so nothing was opened. "
                f"To type your details there, run: python -m jobhunter.review {job['url']!r} {host}"
            }
        )
    here = lambda url: allowed(url, board, host)
    inferred = {label: result[0] for label, result in screening.saved(db, job["url"]).items()}
    job = {**job, "screening_answers": {**inferred, **workflow.answers(db, job["url"])}}
    docs, consent = documents(job), agent.settings()["consent"]
    with sync_playwright() as p:
        browser = runtime.launch(p, headless=headless)
        try:
            plan, left, note, before = [], [], "", 0
            if board == "workday:":
                page = workday.open_page(browser, no_viewport=True)
            else:
                page = browser.new_context(no_viewport=True).new_page()
            try:
                if board == "workday:":
                    _, detail, plan = workday.walk(page, job, docs, consent)
                    note, left = detail, [f["label"] for f in plan if f["missing"]]
                else:
                    note, plan, left = fill_form(page, job, docs, consent, here)
                before = confirmations(page)
            except Exception as e:
                note = f"Could not fill the form: {(str(e).splitlines() or [type(e).__name__])[0]}"
            filled = sum(bool(f["value"]) for f in plan)
            report({"host": host, "note": note, "unfilled": list(dict.fromkeys(left)), "filled": filled})
            if watch(browser, page.context, here, before, seconds):
                record(db, job, plan)
                watch(browser, page.context, here, float("inf"), seconds)  # leave the confirmation on screen
        finally:
            browser.close()


def report(result):
    """One line for the dashboard, which then stops listening."""
    print(json.dumps({"review": result}), flush=True)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    os.dup2(1, 2)


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    db = search.connect()
    agent.prepare(db)
    with agent.apply_lock() as free:
        job = opening(db, sys.argv[1])
        if not free:
            report({"error": "Another application is being filled or is open. Close it or try in a few minutes."})
        elif not job:
            report({"error": "Unknown opening. Reload the page."})
        elif may_be_sent(db, job["url"]):
            report({"error": "This application was already sent, or may have been. Check your email first."})
        else:
            show(db, job, report, agreed=sys.argv[2] if len(sys.argv) > 2 else "")


if __name__ == "__main__":
    os.chdir(HERE)
    main()
