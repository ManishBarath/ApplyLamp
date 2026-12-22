import json
import unittest
from datetime import UTC, datetime
from unittest import mock

from jobhunter import agent, feeds, search

RSS = b"""<rss><channel>
<item><title>Acme: Python Developer Intern</title><region>Anywhere in the World</region><type>Contract</type>
<link>https://weworkremotely.com/remote-jobs/acme-intern</link><pubDate>Tue, 22 Dec 2026 10:00:00 +0000</pubDate>
<description>&lt;p&gt;Build things in Python.&lt;/p&gt;</description></item>
<item><title>No company here</title><link>https://weworkremotely.com/x</link></item>
</channel></rss>"""


class Feeds(unittest.TestCase):
    def setUp(self):
        self.db = search.jobs.sqlite3.connect(":memory:")
        with mock.patch.object(search.jobs, "DB", ":memory:"), mock.patch.object(search.outreach, "connect") as c:
            c.return_value = self.db
            self.db.create_function("requisition", 1, search.jobs.workflow.requisition, deterministic=True)
            self.db.execute("CREATE TABLE applied(key TEXT, url TEXT, requisition TEXT)")
            search.connect()
        agent.prepare(self.db)
        prefs = mock.patch.object(search.preferences, "current", return_value={})
        prefs.start()
        self.addCleanup(prefs.stop)

    def rows(self, what="url"):
        return [r[0] for r in self.db.execute(f"SELECT {what} FROM finds WHERE hidden=0")]

    def test_we_work_remotely(self):
        with mock.patch.object(feeds, "fetch", return_value=RSS):
            feeds.weworkremotely(self.db, lambda m: None)
        self.assertEqual(self.rows("company"), ["Acme"])
        self.assertEqual(self.rows("posted"), ["2026-12-22 10:00:00"])
        self.assertEqual(self.rows("reach"), ["remote"])

    def test_arbeitnow_skips_places_you_cannot_work(self):
        job = {
            "company_name": "Acme",
            "title": "Software Intern",
            "location": "Berlin",
            "remote": False,
            "url": "https://www.arbeitnow.com/jobs/1",
            "description": "&lt;p&gt;text&lt;/p&gt;",
            "created_at": 1797965726,
        }
        reply = {"data": [job, {**job, "url": "https://www.arbeitnow.com/jobs/2", "remote": True, "location": ""}]}
        with mock.patch.object(feeds.boards, "get", return_value=json.loads(json.dumps(reply))):
            feeds.arbeitnow(self.db, lambda m: None)
        self.assertEqual(self.rows(), ["https://www.arbeitnow.com/jobs/2"])
        self.assertTrue(self.rows("posted")[0].startswith("2026-12-"))

    def test_the_employers_own_copy_wins(self):
        def save(flow, platform, url):
            search.save(self.db, flow, platform, url, "Acme Inc", "Software Intern")

        save("boards", "Arbeitnow", "https://a.example/1")
        save("boards", "Himalayas", "https://b.example/1")  # the same job from another feed
        self.assertEqual(self.rows(), ["https://a.example/1"])
        save("careers", "Greenhouse", "https://c.example/1")
        self.assertEqual(self.rows(), ["https://c.example/1"])
        save("careers", "Greenhouse", "https://c.example/2")  # two places at one employer both stay
        self.assertEqual(len(self.rows()), 2)

    def test_tells_you_once_about_fresh_openings_it_cannot_fill(self):
        now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        for url, board, posted in (
            ("https://x.example/fresh", "", now),
            ("https://x.example/old", "", "2020-01-01 00:00:00"),
            ("https://x.example/fillable", "greenhouse:x", now),
        ):
            search.save(self.db, "careers", "X", url, url[-5:], "Software Intern", score=90, posted=posted)
            self.db.execute("UPDATE finds SET reach='remote', board=?, ai=90 WHERE url=?", (board, url))
        conf = agent.DEFAULTS
        news = agent.yours_to_send(self.db, conf, lambda m: None)
        self.assertEqual(len(news), 1)
        self.assertIn("https://x.example/fresh", news[0])
        self.assertEqual(agent.yours_to_send(self.db, conf, lambda m: None), [])

    def test_breezy_and_pinpoint_forms(self):
        from jobhunter import apply

        for url, board, form in (
            ("https://x.breezy.hr/p/1-a", "breezy:x", "https://x.breezy.hr/p/1-a/apply"),
            (
                "https://x.pinpointhq.com/en/postings/1",
                "pinpoint:x",
                "https://x.pinpointhq.com/en/postings/1/applications/new",
            ),
        ):
            self.assertEqual(apply.form_url(url, board), form)
            self.assertEqual(apply.form_url(form, board), form)
            self.assertTrue(apply.known(form, board))
            self.assertFalse(apply.trusted("https://elsewhere.example/apply", board))

    def test_slow_services_rest(self):
        self.assertTrue(search.rested(self.db, "remotive", 6))
        self.assertFalse(search.rested(self.db, "remotive", 6))


if __name__ == "__main__":
    unittest.main()
