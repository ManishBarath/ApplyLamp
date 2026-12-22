import io
import json
import unittest
import urllib.error
from unittest import mock

from jobhunter import boards, feeds, search

NHS = b"""<nhsJobs><vacancyDetails><title>Staff Nurse</title><employer>A Trust</employer><type>Permanent</type>
<url>https://beta.jobs.nhs.uk/candidate/jobadvert/1</url><postDate>2026-12-22T10:00:00.5</postDate>
<locations><location>Leeds, LS1</location></locations></vacancyDetails></nhsJobs>"""
SWEDEN = {
    "hits": [
        {
            "id": "1",
            "webpage_url": "https://arbetsformedlingen.se/platsbanken/annonser/1",
            "headline": "Nurse",
            "employer": {"name": "Care AB"},
            "workplace_address": {"municipality": "Uppsala"},
            "publication_date": "2026-12-22T10:00:00",
            "description": {"text": "Care."},
            "application_details": {"url": "https://careab.teamtailor.com/jobs/2"},
        }
    ]
}


class Discovery(unittest.TestCase):
    def setUp(self):
        self.db = search.jobs.sqlite3.connect(":memory:")
        self.db.create_function("requisition", 1, search.jobs.workflow.requisition, deterministic=True)
        self.db.execute("CREATE TABLE applied(key TEXT, url TEXT, requisition TEXT)")
        with mock.patch.object(search.outreach, "connect", return_value=self.db):
            search.connect()
        boards.prepare(self.db)
        self.mine = {"profession": "Nurse", "job_types": ["full-time"], "home_country": "Sweden", "cities": ["Uppsala"]}
        for module in (search.preferences, search.target):
            name = "current" if module is search.preferences else "prefs"
            patch = mock.patch.object(module, name, return_value=self.mine)
            patch.start()
            self.addCleanup(patch.stop)

    def rows(self, sql):
        return self.db.execute(sql).fetchall()

    def test_only_new_boards_that_answer_are_watched(self):
        boards.watch(self.db, "lever", "Known", "Known")
        boards.note_links(
            self.db,
            "",
            "see https://jobs.lever.co/known/1 and https://jobs.ashbyhq.com/gone",
            'href="https://jobs.lever.co/fresh/2" https://example.org/careers',
        )

        def has_jobs(kind, board):
            if board == "gone":
                raise urllib.error.HTTPError("u", 404, "no", {}, io.BytesIO())
            return True

        with mock.patch.object(boards, "has_jobs", side_effect=has_jobs) as asked:
            self.assertEqual(boards.check_links(self.db, lambda m: None), 1)
            self.assertEqual(boards.check_links(self.db, lambda m: None), 0)  # nothing is asked twice
        self.assertEqual(asked.call_count, 2)
        self.assertEqual(self.rows("SELECT board FROM watch ORDER BY board"), [("Known",), ("fresh",)])

    def test_a_refusal_is_tried_again(self):
        boards.note_links(self.db, "", "https://jobs.lever.co/later")
        with mock.patch.object(boards, "has_jobs", side_effect=boards.Busy("429")):
            boards.check_links(self.db, lambda m: None)
        self.assertEqual(self.rows("SELECT tried FROM boardlinks"), [(0,)])

    def test_sweden(self):
        with mock.patch.object(feeds, "fetch", return_value=json.dumps(SWEDEN).encode()):
            feeds.jobtech(self.db, lambda m: None)
        self.assertEqual(self.rows("SELECT company, posted FROM finds"), [("Care AB", "2026-12-22 09:00:00")])
        self.assertEqual(
            self.rows("SELECT kind, board, company FROM boardlinks"), [("teamtailor", "careab", "Care AB")]
        )

    def test_nhs_is_read_only_for_the_uk(self):
        with mock.patch.object(feeds, "fetch", return_value=NHS) as fetch:
            feeds.nhs(self.db, lambda m: None)
            fetch.assert_not_called()
            self.mine.update(home_country="United Kingdom", cities=["Leeds"])
            feeds.nhs(self.db, lambda m: None)
        self.assertEqual(self.rows("SELECT company, posted FROM finds"), [("A Trust", "2026-12-22 10:00:00")])

    def test_workday_server_groups_have_their_own_queue(self):
        self.assertEqual(boards.lane("workday", "a/wd5/x"), "workday wd5")
        self.assertEqual(boards.lane("workday", "a/wd103/x"), "workday other")
        self.assertEqual(boards.lane("lever", "a"), "lever")


if __name__ == "__main__":
    unittest.main()
