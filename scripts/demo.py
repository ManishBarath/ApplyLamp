#!/usr/bin/env python3
"""Record docs/demo.mp4 and docs/dashboard.png from fictional data. Needs Chrome and ffmpeg.

`--serve` keeps the fictional dashboard open instead, and `--export` writes the data of the public demo. Uses a temporary database. It reads none of your own files and contacts no outside service.
"""

import contextlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jobhunter import agent, jobs, llm, outreach, planner, preferences, referrals, search, web

PORT = 8799
SECONDS = 6  # per scene
YES_NO = ["Yes", "No"]
JOBS = [  # company, title, place, pay, score, why, planner choice, planner reason, queue status, questions
    (
        "Northwind Labs",
        "Full Stack Intern",
        "Remote, India",
        "₹ 25,000 /month",
        92,
        "React and Node.js match, and students are welcome.",
        "apply",
        "Remote in India, open to final-year students, and React and Node.js are the main stack.",
        "submitted",
        [],
    ),
    (
        "Blue Heron AI",
        "AI Engineer Intern",
        "Bengaluru",
        "₹ 45,000 /month",
        91,
        "Python and LLM work, on site in a city you chose.",
        "apply",
        "On site in Bengaluru at ₹45,000, above your limit there. Python and LLM APIs match.",
        "ready",
        [],
    ),
    (
        "Lantern Health",
        "Backend Intern",
        "Remote, India",
        "₹ 18,000 /month",
        86,
        "FastAPI and PostgreSQL are on your resume.",
        "apply",
        "Remote, six months, and FastAPI with PostgreSQL is what the resume shows.",
        "ready",
        [],
    ),
    (
        "Marigold Systems",
        "Python Intern",
        "Chennai",
        "₹ 28,000 /month",
        84,
        "Python automation for an internal tools team.",
        "apply",
        "",
        "needs_you",
        [("Are you comfortable working from our Chennai office three days a week?", YES_NO)],
    ),
    (
        "Tidewater",
        "Frontend Intern",
        "Remote",
        "$ 900 /month",
        83,
        "React and TypeScript, asynchronous team.",
        "apply",
        "",
        "needs_you",
        [
            ("Do you have experience with TypeScript?", YES_NO),
            ("Which release are you most proud of, and what was your part in it?", []),
            ("How did you hear about us?", ["A friend", "LinkedIn", "Our website", "University", "Event", "Other"]),
        ],
    ),
    (
        "Juniper Freight",
        "Software Engineer, Contract",
        "Remote, Worldwide",
        "$ 22 /hour",
        80,
        "Short contract on a Node.js service.",
        "apply",
        "",
        "unsure",
        [],
    ),
    (
        "Osprey Robotics",
        "ML Intern",
        "Hyderabad",
        "",
        79,
        "Model evaluation in Python.",
        "ask_user",
        "The post needs a start before 5 January. Your profile gives no date.",
        "asks",
        [],
    ),
    (
        "Cobalt Works",
        "Software Engineer",
        "Remote",
        "",
        88,
        "Python services and good overlap in skills.",
        "skip",
        "The last paragraph asks for 5+ years of experience. You have less than one.",
        None,
        [],
    ),
    (
        "Harbor Lane",
        "AI Intern",
        "Remote, India",
        "₹ 12,000 /month",
        78,
        "The title says AI.",
        "skip",
        "The duties are phone sales and booking demos. There is no software work.",
        None,
        [],
    ),
    (
        "Sundial Labs",
        "Research Engineer Intern",
        "Remote",
        "",
        77,
        "LLM evaluation research.",
        "skip",
        "Asks for a completed Master's or PhD in computer science.",
        None,
        [],
    ),
    (
        "Paper Kite",
        "Web Developer Intern",
        "Remote, India",
        "₹ 9,000 /month",
        72,
        "HTML, CSS and some React.",
        None,
        "",
        None,
        [],
    ),
    (
        "Copperfield",
        "Data Platform Intern",
        "Bengaluru",
        "₹ 40,000 /month",
        68,
        "Python and SQL, with a lot of Spark.",
        None,
        "",
        None,
        [],
    ),
    (
        "Meridian Maps",
        "Android Intern",
        "Chennai",
        "₹ 26,000 /month",
        44,
        "Kotlin, which your resume does not show.",
        None,
        "",
        None,
        [],
    ),
]
SCENES = [
    ("home", "Every application is a lantern. What needs you is one card at a time"),
    ("openings", "Openings from thousands of company sites, scored against your resume"),
    ("decisions", "An AI planner reads each one and gives its reason. You can overrule it"),
    ("applications", "Every application, and advice only when enough answers show a clear gap"),
    ("rules", "You set the goal, the least pay for each place, and the limits"),
]


def fill(db):
    agent.prepare(db)
    today = date.today()
    for n, (company, title, place, pay, score, why, action, reason, status, questions) in enumerate(JOBS):
        key, url = jobs.norm(company), f"https://jobs.lever.co/{jobs.norm(company)}/{n}"
        search.save(
            db,
            "careers",
            "Lever",
            url,
            company,
            title,
            place,
            score,
            ["Skills: Python, React", "Open to your location"],
            pay=pay,
            about="Fictional opening. " * 20,
        )
        db.execute("UPDATE finds SET ai=?,ai_why=?,board='lever:demo',reach='remote' WHERE url=?", (score, why, url))
        if action:
            db.execute(
                "INSERT INTO planner_log(url,at,action,reason,fixed,model,version) VALUES(?,?,?,?,1,'demo',?)",
                (url, f"{today} 09:{n:02}", action, reason, planner.version()),
            )
        if status:
            plan = [{"label": q, "missing": True, "value": None, "choices": choices} for q, choices in questions]
            plan += [
                {"label": "Full name", "value": "Example Candidate"},
                {"label": "Earliest start date", "value": "1 January"},
                {
                    "label": "Why do you want to work here?",
                    "value": f"I want to work on real software with the {company} team.",
                },
            ]
            plan = [{"missing": False, "choices": [], **field} for field in plan]
            detail = {
                "asks": "The planner asks: " + reason,
                "unsure": "Submit was pressed but no confirmation appeared.",
            }.get(status, "")
            agent.put(db, {"url": url, "key": key}, "needs_you" if status == "asks" else status, detail, plan)
        if status == "submitted":
            jobs.record(db, company, url, title, "agent", key)
    for n, (company, title, place) in enumerate(
        (
            ("Fernway", "Backend Developer Internship", "India (work from home)"),
            ("Quillbank", "Python Development Internship", "Hyderabad"),
        )
    ):
        url = f"https://example.com/internship/{n}"
        search.save(
            db,
            "boards",
            "Jobicy",
            url,
            company,
            title,
            place,
            74 - n,
            ["Skills: Python"],
            pay="₹ 15,000 /month",
            about="Fictional opening. " * 20,
        )
    search.save(
        db,
        "startups",
        "Y Combinator",
        "https://example.com/startup",
        "Larkspur",
        "Scheduling software for small clinics",
        "",
        76,
        ["Recently funded"],
        "https://example.com",
        batch="Summer 2026",
        team=6,
    )
    old = today - timedelta(days=30)
    names = (
        "Alder",
        "Birchline",
        "Cinder",
        "Dovetail",
        "Elmwood",
        "Foxglove",
        "Granite",
        "Hollow",
        "Inkwell",
        "Jasper",
    )
    for source, total, good in (("jobicy", 40, 3), ("email", 40, 14)):
        for n in range(total):
            company = f"{names[n % 10]} {('Works', 'Labs', 'Systems', 'Studio')[n // 10]}"
            db.execute(
                "INSERT INTO applied(key,company,url,day,role,channel,status) VALUES(?,?,'',?,?,?,?)",
                (
                    f"{source}{n}",
                    company,
                    str(old + timedelta(days=n % 9)),
                    ("Web Developer Intern", "Python Intern", "AI Intern")[n % 3],
                    source,
                    "interview"
                    if n < good // 2
                    else "replied"
                    if n < good
                    else "rejected"
                    if n % 7 == 0
                    else "applied",
                ),
            )
    for n in (20, 21):  # emailed, and quiet since
        db.execute(
            "INSERT INTO leads(key,company,email,role,source,rank,sent) SELECT key,company,'jobs@example.com',role,'',1,day FROM applied WHERE key=?",
            (f"email{n}",),
        )
    db.execute(
        "INSERT INTO mail_review(id,application,stage,subject) VALUES('demo','jobicy9','interview','Interview invitation: Jasper Works, Python Intern')"
    )
    db.execute(
        "INSERT INTO contacts VALUES('https://example.com/p','larkspur','Larkspur','Asha Example','Engineering lead at Larkspur','engineer','Backend Intern','','contacted',?)",
        (str(today - timedelta(days=7)),),
    )
    db.executemany(
        "INSERT INTO runs VALUES(?,?,?)",
        [
            ("company boards", time.time() - 360, "Company boards: read 399 of 400 due, 17 new openings"),
            ("planner", time.time() - 420, "Planner judged 6 of 6 openings in 3 steps, approved 3."),
        ],
    )
    db.commit()


def record(folder):
    from playwright.sync_api import sync_playwright

    size = {"width": 1280, "height": 800}
    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        )  # draws the scene without a GPU
        context = browser.new_context(viewport=size, reduced_motion="reduce")
        context.add_init_script("try { localStorage.sky = 'night' } catch {}")
        page = context.new_page()
        page.set_default_timeout(8000)
        for n, (tab, caption) in enumerate(SCENES):
            page.goto("about:blank")  # a changed #tab alone would not reload the page
            page.goto(f"http://127.0.0.1:{PORT}/#{tab}")
            page.wait_for_selector("main h1")
            page.wait_for_timeout(1200)
            if tab == "home":
                page.screenshot(path=str(ROOT / "docs" / "dashboard.png"))
            page.evaluate(
                """text => { const box = document.createElement('div'); box.textContent = text;
                box.style.cssText = 'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);width:max-content;max-width:90%;z-index:99;background:#0c181f;color:#ffd09b;box-shadow:0 10px 40px #000a;'
                  + 'padding:14px 22px;border-radius:8px;font-weight:700;font-size:21px;text-align:center'; document.body.append(box); }""",
                caption,
            )
            page.screenshot(path=f"{folder}/scene{n}.png")
        browser.close()


@contextlib.contextmanager
def served(port=PORT):
    """The dashboard over a temporary database of fictional jobs."""
    state = web.state
    person = {**json.loads((ROOT / "evals/candidate.json").read_text()), "github": "https://github.com/example"}
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(jobs, "DB", Path(tmp) / "jobs.db"),
        patch.object(preferences, "PROFILE", Path(tmp) / "profile.json"),
        patch.object(agent, "SETTINGS", Path(tmp) / "agent.json"),
        patch.object(outreach, "profile", lambda: person),
        patch.object(referrals, "profile", lambda: person),
        patch.object(outreach, "load_env", lambda: None),
        patch.object(llm, "enabled", lambda: True),
        patch.object(web, "PORT", port),
        patch.object(web, "state", lambda db: {**state(db), "configured": True}),
    ):
        preferences.PROFILE.write_text(
            json.dumps(
                {
                    "goal": "Land a remote contract or internship, or on-site work in Bengaluru, Hyderabad or Chennai.",
                    "search_preferences": {
                        "home_country": "India",
                        "currency": "INR",
                        "cities": ["Bengaluru", "Hyderabad", "Chennai"],
                        "remote_regions": ["India"],
                        "remote": True,
                        "skills": ["Python", "React", "SQL"],
                        "minimum_by_place": {"remote": 5000, "Chennai": 25000, "Bengaluru": 40000},
                    },
                }
            )
        )
        agent.save_settings({"planner_control": True, "submit": True, "sync_inbox": True})
        with contextlib.closing(search.connect()) as db:
            fill(db)
        server = ThreadingHTTPServer(("127.0.0.1", port), web.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield Path(tmp)
        finally:
            server.shutdown()
            server.server_close()


def export():
    """What the public demo starts from: the same fictional data, as the dashboard would receive it."""
    with served(), contextlib.closing(search.connect()) as db:
        state = web.state(db)
    state["agent"]["boards"] = {"total": 28699, "checked": 28699, "india": 0, "day": 9120}
    state["checks"] = []
    (ROOT / "ui/src/demo-data.json").write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Wrote ui/src/demo-data.json. Now: cd ui && npm run demo")


def main():
    if "--export" in sys.argv:
        return export()
    with served() as tmp:
        if "--serve" in sys.argv:
            print(f"Demo at http://127.0.0.1:{PORT}  (Ctrl+C to stop)", flush=True)
            threading.Event().wait()
        record(tmp)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-framerate",
                f"1/{SECONDS}",
                "-i",
                f"{tmp}/scene%d.png",
                "-r",
                "10",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "28",
                "-movflags",
                "+faststart",
                str(ROOT / "docs" / "demo.mp4"),
            ],
            check=True,
        )
    print("Wrote docs/demo.mp4 and docs/dashboard.png")


if __name__ == "__main__":
    main()
