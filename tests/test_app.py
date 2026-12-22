import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
from jobhunter import agent, boards, feeds, insights, jobs, llm, outreach, referrals, search, tailor

PROFILE = {
    "first_name": "Test",
    "last_name": "User",
    "email": "private@example.com",
    "github": "https://github.com/example",
    "resume": "r.pdf",
    "pitch": {
        "offer": "and can help.",
        "availability": "Free now.",
        "background": "A student.",
        "work": ["Built a thing."],
    },
}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        # Never touch the real database or drafts, and never send mail.
        for patch in (
            mock.patch.object(jobs, "DB", self.dir / "test.db"),
            mock.patch.object(outreach, "DRAFTS", self.dir),
            mock.patch.object(outreach, "profile", lambda: PROFILE),
            mock.patch.object(outreach, "credentials", lambda: ("me@example.com", "x")),
            mock.patch.object(outreach, "message", lambda *a, **k: {"Message-ID": "<1>"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.deliver = mock.patch.object(outreach, "deliver").start()
        self.addCleanup(mock.patch.stopall)
        self.db = search.connect()
        self.addCleanup(self.db.close)

    def lead(self, company="Acme"):
        outreach.add(self.db, company, "jobs@acme.test", "Intern")
        key = jobs.norm(company)
        outreach.draft_one(self.db, key)
        return key

    def test_sends_once_only(self):
        key = self.lead()
        outreach.send_one(self.db, key)
        with self.assertRaises(ValueError):
            outreach.send_one(self.db, key)
        self.assertEqual(self.deliver.call_count, 1)

    def test_daily_cap_blocks_sending(self):
        key = self.lead()
        with mock.patch.object(outreach, "DAILY_CAP", 0), self.assertRaises(ValueError):
            outreach.send_one(self.db, key)
        self.deliver.assert_not_called()

    def test_one_application_per_company(self):
        self.assertTrue(jobs.record(self.db, "Acme Inc"))
        self.assertFalse(jobs.record(self.db, "ACME"))

    def test_current_employer_filter(self):
        works = referrals.works_at
        self.assertTrue(works("Postman", "Engineer @ Postman | Ex-Jio", ""))
        self.assertFalse(works("Postman", "QA | API Testing | Postman", ""))
        self.assertFalse(works("Postman", "Engineer @ Keller Postman LLC", ""))
        self.assertFalse(works("Postman", "Ex-intern at Postman", ""))

    def test_gemini_never_gets_contact_details(self):
        with mock.patch.object(llm, "ask", return_value={"body": "Hello."}) as ask:
            body = llm.pitch("Acme", "Intern", "Makes things")
        sent = ask.call_args[0][0]
        for private in ("private@example.com", "github.com", "Test User"):
            self.assertNotIn(private, sent)
        self.assertIn("Test User", body)

    def test_rank_ignores_bad_answers(self):
        search.save(self.db, "boards", "X", "https://example.com/u1", "Acme", "Intern", about="Python work")
        answers = [{"id": 9, "score": 1}, {"id": "x"}, {"id": 0, "score": 500, "reason": "good"}]
        with mock.patch.object(llm, "ask", return_value=answers):
            self.assertEqual(llm.rank(self.db), 1)
        self.assertEqual(self.db.execute("SELECT ai FROM finds").fetchone()[0], 100)
        self.assertEqual(insights.counts(self.db)["new"], 1)

    def test_stats(self):
        jobs.record(self.db, "Acme", channel="email")
        self.db.execute("UPDATE applied SET status='interview'")
        row = insights.stats(self.db)[0]
        self.assertEqual((row["name"], row["replies"], row["interviews"]), ("email", 1, 1))

    @mock.patch(
        "jobhunter.preferences.current", lambda: {"home_country": "India", "cities": ["Bengaluru", "Hyderabad"]}
    )
    def test_where_a_job_can_be_done(self):
        for title, place, remote, expected in (
            ("Intern", "Bengaluru, India", False, "local"),
            ("Intern", "Hyderabad", False, "local"),
            ("Intern", "Pune, India", False, ""),
            ("Intern", "Remote", False, "remote"),
            ("Intern", "Remote - India", False, "remote"),
            ("Intern", "Anywhere", True, "remote"),
            ("Intern", "Remote - US", False, "remote?"),
            ("Intern", "Berlin", True, "remote?"),
            ("Intern", "New York (not remote)", False, ""),
        ):
            self.assertEqual(boards.reach(title, place, remote), expected, (title, place))

    def test_only_software_internships_and_contracts(self):
        ok = lambda title, kind="": boards.wanted({"title": title, "kind": kind, "location": "Remote", "remote": True})
        self.assertTrue(ok("Software Engineer Intern"))
        self.assertTrue(ok("Backend Developer", "Contract"))
        for title in (
            "Software Engineer",
            "Senior Software Engineer (Contract)",
            "Mechanical Engineering Intern",
            "Recruiter (Contract)",
            "Software Engineers: Interview (Contract)",
        ):
            self.assertFalse(ok(title), title)

    def sweep(self, jobs_now):
        self.db.execute("UPDATE watch SET due=0")
        with mock.patch.dict(boards.READ, {"lever": lambda board: iter(jobs_now)}):
            return boards.sweep(self.db, 10, lambda m: None)

    @mock.patch("jobhunter.preferences.current", lambda: {"cities": ["Chennai"]})
    def test_board_jobs_are_saved_once_and_closed_when_gone(self):
        boards.watch(self.db, "lever", "acme", "Acme")
        post = boards.item("Software Engineer Intern", "https://jobs.lever.co/acme/1", "Chennai", text="Python " * 50)
        self.assertEqual(self.sweep([post]), 1)
        self.assertEqual(self.sweep([post]), 0)
        self.assertEqual(
            self.db.execute("SELECT hidden, reach, board FROM finds").fetchone(), (0, "local", "lever:acme")
        )
        self.sweep([])
        self.assertEqual(self.db.execute("SELECT hidden FROM finds").fetchone()[0], 2)

    def test_reads_job_data_published_by_careers_sites(self):
        page = (
            '<script type="application/ld+json">{"@graph":[{"@type":"JobPosting","title":"Dev Intern","jobLocation":'
            '{"address":{"addressLocality":"Chennai","addressCountry":"IN"}}}]}</script>'
        )
        data = boards.posting(page)
        self.assertEqual((data["title"], boards.place_of(data)), ("Dev Intern", "Chennai, IN"))

    def test_alert_email_links(self):
        page = (
            '<a href="https://www.linkedin.com/comm/jobs/view/4012345678?trk=x">Software Intern</a>'
            '<p>Acme · Chennai, India</p><a href="https://www.linkedin.com/comm/jobs/view/4012345678">View job</a>'
        )
        _, _, pattern, address = feeds.ALERTS[0]
        self.assertEqual(
            list(feeds.parse_alert(page, pattern, address)),
            [("https://www.linkedin.com/jobs/view/4012345678", "Software Intern", "Acme", "Chennai, India")],
        )

    CV = {
        "sections": {
            "experience": [
                {
                    "company": "Hathor",
                    "position": "Intern",
                    "highlights": [
                        "Cut file handling time by **60%** by designing a new interface in React Native.",
                        "Built a page with .NET MAUI for file uploads.",
                    ],
                }
            ],
            "projects": [
                {"name": "A (Flask)", "highlights": ["Built an API with Flask for students."]},
                {"name": "B (Python)", "highlights": ["Classified 3,000 headlines with Python and BERT."]},
            ],
            "technical_skills": [{"label": "Languages", "details": "Python, C#"}],
        }
    }

    def test_tailoring_cannot_invent_facts(self):
        bullets = lambda *texts: {
            "experience": [{"i": 0, "bullets": [{"from": n, "text": t} for n, t in enumerate(texts)]}]
        }
        original = self.CV["sections"]["experience"][0]["highlights"]
        for lie in (
            "Cut file handling time by 90% by designing a new interface in React Native.",
            "Cut file handling time by 60% by designing a new interface in Kubernetes.",
            "Led a team that cut file handling time by 60% with React Native.",
            "Cut file handling time by 60% for Google by designing a React Native interface.",
            "Cut file handling time by designing a new interface in React Native.",
        ):  # loses the number
            cv, _ = tailor.merge(self.CV, bullets(lie, original[1]))
            self.assertEqual(cv["sections"]["experience"][0]["highlights"], original, lie)
        honest = "Designed a new React Native interface that cut file handling time by 60%."
        cv, refused = tailor.merge(
            self.CV, {**bullets(honest), "projects": [{"i": 1, "bullets": []}], "skills": {"Languages": ["C#", "Rust"]}}
        )
        self.assertEqual(cv["sections"]["experience"][0]["highlights"], [honest, original[1]])
        self.assertEqual([p["name"] for p in cv["sections"]["projects"]], ["B (Python)", "A (Flask)"])
        self.assertEqual(cv["sections"]["technical_skills"][0]["details"], "C#, Python")

    def test_letter_drops_unsupported_sentences(self):
        text, refused = tailor.checked_prose(
            "I built a Flask API. I know Kubernetes well. Acme fits my Flask work.",
            "Built a Flask API",
            "Acme uses Kubernetes",
            3,
        )
        self.assertEqual((text, refused), ("I built a Flask API. Acme fits my Flask work.", ["kubernetes"]))

    def test_agent_sends_nothing_by_default(self):
        self.assertFalse(agent.DEFAULTS["submit"] or agent.DEFAULTS["consent"])


FORM = """<form onsubmit="fetch('/sent',{method:'POST',body:JSON.stringify(Object.fromEntries([...new FormData(this)].map(
([k,v])=>[k,v.name||v])))}).then(()=>document.body.innerText='Thank you for applying');return false">
<div class=field><label for=n>Full name *</label><input id=n name=name required></div>
<div class=field><label for=e>Email *</label><input id=e name=email type=email required></div>
<div class=field><label>Resume/CV *</label><input id=resume name=resume type=file></div>
<div class=field><label for=w>Why do you want to work here?</label><textarea id=w name=why></textarea></div>
<div class=field><label for=a>Are you authorized to work in India? *</label><select id=a name=auth required>
<option value="">Select</option><option value=1>Yes</option><option value=0>No</option></select></div>
<fieldset><legend>Gender</legend><label><input type=radio name=g value=m>Man</label><label><input type=radio name=g value=x>Prefer not to say</label></fieldset>
<div class=field><input aria-hidden=true required class=helper value=x></div>EXTRA
<button>Submit application</button></form>"""


class FormCase(unittest.TestCase):
    """Fills and submits a form served on this machine. Needs the .venv Python (Playwright) and Chrome."""

    def run_form(self, extra="", send=True, countries=("India",), profile_facts=None):
        try:
            from jobhunter import apply
        except ImportError:
            self.skipTest("run with .venv/bin/python")
        sent = []

        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(FORM.replace("EXTRA", extra).encode())

            def do_POST(self):
                sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        resume = Path(tmp.name, "cv.pdf")
        resume.write_bytes(b"%PDF-1.4")
        docs = {"resume": str(resume), "letter": str(resume), "letter_text": "Letter", "why": "Because it fits."}
        profile = {**PROFILE, "location": "Chennai, India", "phone": "1", "authorized_countries": list(countries)}
        profile.update(profile_facts or {})
        before = mock.Mock()
        with (
            mock.patch.object(outreach, "profile", lambda: profile),
            mock.patch("jobhunter.llm.enabled", return_value=False),
            mock.patch.object(apply, "LOCAL_FORMS", True),
        ):
            result = apply.run(
                {
                    "url": f"http://127.0.0.1:{server.server_port}/",
                    "board": "lever:x",
                    "reach": "local",
                    "location": "Chennai, India",
                },
                docs,
                False,
                before if send else None,
            )
        return result, sent, before

    def test_submits_a_complete_form_once(self):
        (status, detail, _), sent, before = self.run_form()
        self.assertEqual(status, "submitted", detail)
        self.assertEqual(
            sent,
            [
                {
                    "name": "Test User",
                    "email": "private@example.com",
                    "resume": "cv.pdf",
                    "why": "Because it fits.",
                    "auth": "1",
                    "g": "x",
                }
            ],
        )
        before.assert_called_once()

    def test_resolves_student_eligibility_before_first_submit(self):
        from test_screening import CV, ELIGIBILITY, PROFILE

        extra = (
            '<div class="field"><label for="student">'
            + ELIGIBILITY
            + '</label><select id="student" name="student" required><option value=""></option><option>Yes</option><option>No</option></select></div>'
        )
        with (
            mock.patch("jobhunter.tailor.master", return_value={"cv": CV}),
            mock.patch("jobhunter.llm.enabled", return_value=False),
        ):
            (status, detail, plan), sent, before = self.run_form(extra, profile_facts=PROFILE)
        self.assertEqual(status, "submitted", detail)
        self.assertEqual(sent[0]["student"], "Yes")
        self.assertTrue(next(f["evidence"] for f in plan if f["label"] == ELIGIBILITY))
        before.assert_called_once()

    def test_degree_is_matched_by_level(self):
        from jobhunter import apply

        field = lambda kind, *texts: {"type": kind, "label": "Degree*", "options": [{"text": t} for t in texts]}
        pick = lambda degree, f: apply.answer(f, {**PROFILE, "location": "x", "degree": degree}, {}, False, True)
        self.assertEqual(pick("B.E. Computer Science", field("combobox")), "Bachelor")
        self.assertEqual(pick("B.Tech", field("select", "B.Tech", "M.Tech")), "B.Tech")
        self.assertEqual(pick("M.Sc Physics", field("select", "Bachelor's Degree", "Master's Degree")), "Master")
        self.assertEqual(pick("Diploma", field("combobox")), "Diploma")
        past = {"type": "combobox", "label": "Start date month", "options": []}
        self.assertIsNone(
            apply.answer(past, {**PROFILE, "location": "x", "start_date": "Immediately"}, {}, False, True)
        )

    def test_yes_and_no_buttons_are_a_question(self):
        extra = """<div class="field"><label class="required">Do you know Python?</label><div role="group">
            <button type="button" aria-pressed="false">Yes</button><button type="button" aria-pressed="false">No</button>
            <input type="checkbox" name="hiddenbox"></div></div><input type="hidden" name="python" id="py">
            <script>document.querySelectorAll("[aria-pressed]").forEach(b => b.onclick = () => {
              document.querySelectorAll("[aria-pressed]").forEach(o => o.setAttribute("aria-pressed", o === b)); py.value = b.textContent; });</script>"""
        (status, _, plan), sent, _ = self.run_form(extra)
        self.assertEqual((status, sent), ("needs_you", []))
        self.assertEqual(next(f["choices"] for f in plan if "Python" in f["label"]), ["Yes", "No"])
        (status, detail, _), sent, _ = self.run_form(extra, profile_facts={"answers": {"know python": "No"}})
        self.assertEqual(status, "submitted", detail)
        self.assertEqual(sent[0]["python"], "No")

    def test_scroll_button_and_unlisted_school(self):
        extra = """<button type="button">Apply</button>
            <div class="field"><label for="s">School*</label><input id="s" role="combobox" autocomplete="off"><div id="list"></div></div>
            <input type="hidden" name="school" id="chosen">
            <script>s.oninput = () => { list.replaceChildren(...["Christian Brothers University", "Other"]
              .filter(t => t.toLowerCase().includes(s.value.toLowerCase())).map(t => Object.assign(document.createElement("div"),
                {role: "option", textContent: t, onclick: () => { chosen.value = t; list.replaceChildren(); }}))); };</script>"""
        (status, detail, _), sent, before = self.run_form(extra, profile_facts={"school": "Unlisted College"})
        self.assertEqual(status, "submitted", detail)
        self.assertEqual(sent[0]["school"], "Other")
        before.assert_called_once()

    def test_dry_run_sends_nothing(self):
        (status, _, _), sent, _ = self.run_form(send=False)
        self.assertEqual((status, sent), ("ready", []))

    def test_unknown_required_question_stops_it(self):
        for extra, countries in (
            ("<div class=field><label for=q>Expected salary *</label><input id=q name=q></div>", ["India"]),
            (
                "<div class=field><label><input type=checkbox name=c required>I agree to the privacy policy</label></div>",
                ["India"],
            ),
            ("", []),
        ):
            (status, detail, _), sent, before = self.run_form(extra, countries=countries)
            self.assertEqual((status, sent), ("needs_you", []), detail)
            before.assert_not_called()


if __name__ == "__main__":
    unittest.main()
