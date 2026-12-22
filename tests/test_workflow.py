import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jobhunter import agent, inbox, insights, jobs, preferences, search, web, workflow


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(jobs, "DB", root / "jobs.db"))
        self.enterContext(patch.object(preferences, "PROFILE", root / "profile.json"))
        self.db = search.connect()
        self.addCleanup(self.db.close)
        agent.prepare(self.db)
        self.url = "https://jobs.lever.co/example/one"
        search.save(self.db, "careers", "Lever", self.url, "Example", "Developer", about="A" * 220)
        self.db.execute("UPDATE finds SET ai=95,board='lever:example',reach='remote'")
        self.job = {"url": self.url, "key": "example"}
        self.db.commit()

    def block(self):
        agent.put(
            self.db, self.job, "needs_you", "Missing graduation year", [{"label": "Graduation year?", "missing": True}]
        )

    def test_dashboard_reads_while_worker_has_write_lock(self):
        self.db.execute("BEGIN IMMEDIATE")
        self.db.execute("UPDATE finds SET hidden=1 WHERE url=?", (self.url,))
        reader = search.connect()
        self.addCleanup(reader.close)
        state = web.state(reader)
        self.assertIn(self.url, [job["url"] for job in state["flows"]["careers"]])
        self.assertTrue(self.db.in_transaction)

    def test_durable_answer_then_preview(self):
        self.block()
        workflow.resume(self.db, {"url": self.url, "answers": [{"label": "Graduation year?", "value": "2028"}]})
        reopened = search.connect()
        self.addCleanup(reopened.close)
        self.assertEqual(workflow.answers(reopened, self.url), {"Graduation year?": "2028"})
        self.assertEqual(workflow.answers(reopened, "another"), {})

        def run(job, docs, consent, callback):
            self.assertIsNone(callback)
            self.assertEqual(job["screening_answers"]["Graduation year?"], "2028")
            return "ready", "Reviewed", []

        with (
            patch("jobhunter.net.online", return_value=True),
            patch("jobhunter.tailor.make", return_value={}),
            patch("jobhunter.apply.run", run),
        ):
            agent.handle(reopened, {**agent.DEFAULTS, "submit": True}, lambda _: None)
        self.assertEqual(reopened.execute("SELECT status FROM queue").fetchone()[0], "ready")

    def test_employer_commitment_stays_scoped(self):
        label = "Can you commit to six months?"
        agent.put(self.db, self.job, "needs_you", "", [{"label": label, "missing": True}])
        workflow.resume(self.db, {"url": self.url, "answers": [{"label": label, "value": "Yes", "reuse": True}]})
        self.assertEqual(workflow.answers(self.db, self.url)[label], "Yes")
        self.assertNotIn(label, workflow.answers(self.db, "another"))

    def test_invalid_answer_rolls_back(self):
        self.block()
        with self.assertRaises(ValueError):
            workflow.resume(self.db, {"url": self.url, "answers": []})
        self.assertEqual(self.db.execute("SELECT status FROM queue").fetchone()[0], "needs_you")

    def test_distinct_openings_and_tracking_alias(self):
        self.assertTrue(jobs.record(self.db, "Example", self.url))
        self.assertFalse(jobs.record(self.db, "Example", self.url + "/apply?utm_source=feed"))
        self.assertTrue(jobs.record(self.db, "Example", self.url + "2"))

    def test_minimum_by_place(self):
        prefs = {"currency": "INR", "minimum_by_place": {"remote": 5000, "Chennai": 25000, "Bangalore": 40000}}
        for place, reach, pay, expected in (
            ("India (work from home)", "remote", "₹ 4,000 - 9,000 /month", False),
            ("India (work from home)", "remote", "₹ 5,000 /month", True),
            ("India (work from home)", "remote", "₹ 1,000 /week", False),
            ("Chennai", "local", "₹ 20,000 - 30,000 /month", False),
            ("Chennai", "local", "₹ 25,000 /month", True),
            ("Bangalore", "local", "₹ 30,000 /month", False),
            ("Bangalore", "local", "INR 6,00,000 – INR 9,00,000 / year-salary", True),
            ("Remote – India / Bangalore", "local", "₹ 8,000 /month", True),
            ("Bangalore", "local", "", True),
            ("Remote", "remote", "$20 per hour", True),
        ):
            job = {"title": "Developer", "location": place, "reach": reach, "pay": pay}
            self.assertEqual(preferences.evaluate(job, prefs)[0], expected, (place, pay))

    def test_recruitee_is_prepared_but_never_submitted(self):
        self.db.execute("UPDATE finds SET board='recruitee:example'")

        def run(job, docs, consent, callback):
            self.assertIsNone(callback)
            return "ready", "", []

        with (
            patch("jobhunter.net.online", return_value=True),
            patch("jobhunter.tailor.make", return_value={}),
            patch("jobhunter.apply.run", run),
        ):
            agent.handle(self.db, {**agent.DEFAULTS, "submit": True}, lambda _: None)
        self.assertEqual(self.db.execute("SELECT status FROM queue").fetchone()[0], "needs_you")
        from jobhunter import apply

        self.assertEqual(
            apply.form_url("https://jobs.example.com/o/dev/", "recruitee:example"),
            "https://jobs.example.com/o/dev/c/new",
        )

    def test_inbox_outcome_and_history(self):
        jobs.record(self.db, "Example", self.url, "Developer", "agent", status="pending")
        key = self.db.execute("SELECT key FROM applied").fetchone()[0]
        apps = [(key, "Example", "Developer")]
        subject = "Interview invitation for Developer at Example"
        self.assertEqual(inbox.match(subject, apps), (key, "interview"))
        self.assertIsNone(inbox.match(subject, apps + apps))
        agent.put(self.db, self.job, "unsure")
        self.db.execute("INSERT INTO mail_review VALUES(?,?,?,?,0)", ("mail", key, "interview", subject))
        web.review_mail(self.db, {"id": "mail", "accept": True})
        web.set_status(self.db, {"status": "rejected", "key": key})
        self.assertEqual(insights.stats(self.db)[0]["interviews"], 1)
        self.assertEqual(self.db.execute("SELECT status FROM queue").fetchone()[0], "submitted")

    def test_fresh_dashboard_and_preferences(self):
        self.assertIn("agent", web.state(self.db))
        allowed, why = preferences.evaluate(
            {"title": "Developer", "reach": "remote", "pay": "₹6,000/month"}, {"minimum_monthly_inr": 8000}
        )
        self.assertFalse(allowed)
        self.assertIn("6,000", why[0])
