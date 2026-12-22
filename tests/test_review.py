import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from jobhunter import agent, apply, jobs, outreach, preferences, review, runtime, search, tailor, target, web

PROFILE = {
    "first_name": "Test",
    "last_name": "User",
    "email": "private@example.com",
    "location": "Chennai, India",
    "pitch": {"background": "Student.", "availability": "Now.", "work": []},
}
FORM = b"""<form method=post><label>Full name*<input name=name required></label>
<label>Email*<input type=email name=email required></label>
<label>Resume/CV*<input type=file name=resume required></label>
<label>Favourite colour*<input name=colour required></label>
<button>Submit application</button></form>"""


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.resume = root / "cv.pdf"
        self.resume.write_bytes(b"%PDF-1.4")
        master = root / "resume.yaml"
        master.write_text(
            json.dumps(
                {
                    "cv": {
                        "sections": {
                            k: [] for k in ("experience", "projects", "education", "technical_skills", "achievements")
                        }
                    }
                }
            )
        )
        for patch in (
            mock.patch.object(jobs, "DB", root / "jobs.db"),
            mock.patch.object(preferences, "PROFILE", root / "profile.json"),
            mock.patch.object(tailor, "MASTER", master),
            mock.patch.object(tailor, "DOCS", root / "documents"),
            mock.patch.object(outreach, "profile", lambda: PROFILE),
            mock.patch.object(agent, "SETTINGS", root / "agent.json"),
            mock.patch.object(agent, "HERE", root),
            mock.patch.object(apply, "LOCAL_FORMS", True),
            mock.patch("jobhunter.llm.enabled", return_value=False),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.posts = posts = []

        class Page(BaseHTTPRequestHandler):
            def reply(self, body):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(FORM)

            def do_POST(self):
                posts.append(self.path)
                self.reply(b"<h1>Thank you for applying</h1>")

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.db = search.connect()
        self.addCleanup(self.db.close)
        agent.prepare(self.db)
        self.url = f"http://127.0.0.1:{server.server_port}/"
        search.save(self.db, "careers", "Lever", self.url, "Example", "Developer", "Chennai, India", about="A" * 220)
        self.db.execute("UPDATE finds SET board='own:x'")
        self.db.commit()
        self.docs = {"resume": str(self.resume), "letter": str(self.resume), "letter_text": "L", "why": "W"}

    def show(self, seconds, press=False, agreed="127.0.0.1"):
        reports, seen = [], []
        real = review.watch

        def watch(browser, context, here, before, seconds):
            page = context.pages[0]
            if before != float("inf"):
                seen.append(page.get_by_label("Full name").input_value())
                seen.append(list(self.posts))
                if press:  # you, not the agent
                    page.get_by_label("Favourite colour").fill("blue")
                    page.get_by_role("button", name="Submit application").click()
            return real(browser, context, here, before, seconds)

        job = review.opening(self.db, self.url)
        with mock.patch.object(review, "documents", return_value=self.docs), mock.patch.object(review, "watch", watch):
            review.show(self.db, job, reports.append, headless=True, seconds=seconds, agreed=agreed)
        return reports[0], seen

    def test_fills_lists_what_is_left_and_never_submits(self):
        result, (name, posts) = self.show(seconds=1)
        self.assertEqual(name, "Test User")
        self.assertEqual(result["unfilled"], ["Favourite colour*"])
        self.assertEqual(posts, [])
        self.assertEqual(self.posts, [])
        self.assertFalse(review.may_be_sent(self.db, self.url))

    def test_an_unknown_host_needs_your_yes(self):
        result, seen = self.show(seconds=1, agreed="")
        self.assertIn("127.0.0.1", result["error"])
        self.assertEqual(seen, [])  # no window was opened
        with (
            mock.patch.object(runtime, "screen", return_value=False),
            self.assertRaisesRegex(ValueError, "Confirm first"),
        ):
            web.review(self.db, {"url": self.url})
        self.assertEqual(web.destination(self.db, {"url": self.url}), {"host": "127.0.0.1", "known": False})
        self.assertTrue(apply.known("https://jobs.lever.co/a/1", "lever:a"))
        self.assertFalse(apply.known("https://jobs.lever.co.evil.test/a", "lever:a"))
        self.assertFalse(review.allowed("https://elsewhere.test/", "own:x", "careers.test"))
        self.assertTrue(review.allowed("https://careers.test/done", "own:x", "careers.test"))

    def test_records_only_a_seen_confirmation(self):
        self.show(seconds=5, press=True)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.db.execute("SELECT status FROM queue").fetchone()[0], "submitted")
        self.assertTrue(review.may_be_sent(self.db, self.url))

    def test_one_browser_apply_at_a_time(self):
        with agent.apply_lock() as first, agent.apply_lock() as second:
            self.assertEqual((first, second), (True, False))

    def test_without_a_screen_you_get_link_and_answers(self):
        agent.put(self.db, review.opening(self.db, self.url), "ready", "", [{"label": "Colour", "value": "blue"}])
        with mock.patch.object(runtime, "screen", return_value=False), mock.patch("subprocess.Popen") as popen:
            result = web.review(self.db, {"url": self.url, "host": "127.0.0.1"})
        popen.assert_not_called()
        self.assertEqual(result["link"], self.url)
        self.assertIn({"label": "Colour", "value": "blue"}, result["answers"])
        self.assertIn({"label": "Email", "value": "private@example.com"}, result["answers"])


class ProfessionTest(unittest.TestCase):
    def as_a(self, profession):
        return mock.patch.object(target, "profession", return_value=profession)

    def test_word_list_follows_your_profession(self):
        with self.as_a(""):
            self.assertEqual(tailor.techs("React and phlebotomy"), {"react"})
        with self.as_a("Registered Nurse"):
            self.assertEqual(tailor.techs("a swift response, phlebotomy and triage"), {"phlebotomy", "triage"})

    def test_startup_sources_are_for_software(self):
        notes = []
        with self.as_a("Accountant"), mock.patch.object(jobs, "get") as get:
            search.search_startups(None, notes.append)
        get.assert_not_called()
        self.assertIn("skipped", notes[0])

    def test_eval_reads_every_profession(self):
        import importlib.util

        folder = Path(__file__).parent.parent / "evals"
        spec = importlib.util.spec_from_file_location("evals_run", folder / "run.py")
        run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run)
        for _, candidate, cases in run.profession_sets(json.loads((folder / "professions.json").read_text())):
            with run.world(cases, candidate) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finds").fetchone()[0], len(cases))


if __name__ == "__main__":
    unittest.main()
