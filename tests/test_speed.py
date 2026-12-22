import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobhunter import agent, boards, insights, jobs, net, preferences, reading, search, watcher


def posting(n=1, posted="2026-12-01T10:00:00Z"):
    return boards.item(
        "Software Engineer Intern", f"https://jobs.lever.co/acme/{n}", "Chennai", text="Python " * 50, posted=posted
    )


class SpeedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for module, name, value in (
            (jobs, "DB", self.root / "jobs.db"),
            (preferences, "PROFILE", self.root / "profile.json"),
            (agent, "SETTINGS", self.root / "agent.json"),
            (agent, "HERE", self.root),
        ):
            self.enterContext(patch.object(module, name, value))
        self.enterContext(patch.object(preferences, "current", return_value={"cities": ["Chennai"]}))
        self.enterContext(patch.object(net, "online", return_value=True))
        self.db = search.connect()
        self.addCleanup(self.db.close)
        agent.prepare(self.db)
        boards.watch(self.db, "lever", "acme", "Acme")

    def sweep(self, reader, **more):
        self.db.execute("UPDATE watch SET due=0")
        with patch.dict(boards.READ, {"lever": reader}):
            return boards.sweep(self.db, 10, lambda m: None, **more)

    def test_posting_times_are_read_as_utc_and_days_are_not_guessed(self):
        self.assertEqual(boards.utc("2026-12-16T04:49:42-05:00"), "2026-12-16 09:49:42")
        self.assertEqual(boards.utc(0), "1970-01-01 00:00:00")
        self.assertEqual(boards.utc("2026-12-01 10:00:00 UTC"), "2026-12-01 10:00:00")
        for value in ("2026-12-01", "", None, "soon", 10**20):
            self.assertEqual(boards.utc(value), "", value)

    def test_an_unchanged_list_is_not_read_again(self):
        seen = []

        def fetch(url, etag="", **_):
            seen.append(etag)
            if etag == '"v1"':
                raise boards.Unchanged
            boards._reading.tag = '"v1"'
            return b"[]"

        with patch.object(reading, "fetch", fetch):
            for _ in range(2):
                self.sweep(boards.lever)
        self.assertEqual(seen, ["", '"v1"'])
        self.assertEqual(self.db.execute("SELECT fails FROM watch").fetchone()[0], 0)

    def test_new_rules_read_every_list_again(self):
        self.db.execute("UPDATE watch SET etag='oldrules \"v1\"'")
        asked = []

        def fetch(url, etag="", **_):
            asked.append(etag)
            return b"[]"

        with patch.object(reading, "fetch", fetch):
            self.sweep(boards.lever)
        self.assertEqual(asked, [""])

    def test_server_not_modified_is_understood(self):
        error = urllib.error.HTTPError("u", 304, "", {}, None)
        with patch.object(net, "open_public", side_effect=error), self.assertRaises(boards.Unchanged):
            boards.fetch("https://example.com/x", etag='"a"')

    def test_watcher_reads_likely_boards_and_the_round_leaves_them_alone(self):
        boards.watch(self.db, "lever", "other", "Other")
        self.db.execute("UPDATE watch SET india=1 WHERE board='acme'")
        self.db.execute("UPDATE watch SET due=0")
        boards_of = lambda fast: {r[1] for r in boards.due_boards(self.db, 40, fast)}
        self.assertEqual(boards_of(False), {"acme", "other"})  # no watcher: the round reads everything
        self.db.execute("INSERT INTO runs VALUES('watch', ?, '')", (time.time(),))
        self.assertEqual(boards_of(True), {"acme"})
        self.assertEqual(boards_of(False), {"other"})
        self.assertLess(boards.next_read("lever", 1, 0, True), boards.next_read("lever", 0, 1, True))
        self.assertEqual(boards.next_read("workday", 1, 0, True), boards.HOT)

    def test_a_new_opening_is_applied_to_in_the_same_pass(self):
        self.db.execute("UPDATE watch SET india=1")
        with (
            patch.dict(boards.READ, {"lever": lambda board: iter([posting()])}),
            patch.object(watcher.llm, "enabled", return_value=False),
            patch.object(agent, "handle", return_value=[]) as handle,
        ):
            self.assertEqual(watcher.look(self.db, lambda m: None), 1)
        handle.assert_called_once()
        self.assertEqual(
            self.db.execute("SELECT posted, spotted IS NOT NULL FROM finds").fetchone(), ("2026-12-01 10:00:00", 1)
        )

    def test_nothing_new_or_paused_does_nothing(self):
        with patch.object(agent, "handle") as handle:
            self.assertEqual(watcher.look(self.db, lambda m: None), 0)
            agent.save_settings({"paused": True})
            self.assertEqual(watcher.look(self.db, lambda m: None), 0)
        handle.assert_not_called()

    def test_speed_counts_only_postings_spotted_within_a_day(self):
        self.assertEqual(insights.speed(self.db)["spotted"], {"n": 0, "minutes": None})
        for n, minutes in ((1, 4), (2, 10), (3, 60 * 24 * 30)):
            search.save(self.db, "careers", "Lever", f"https://x.test/{n}", "A", "Dev")
            self.db.execute(
                "UPDATE finds SET spotted=datetime('now'), posted=datetime('now', ?) WHERE url=?",
                (f"-{minutes} minutes", f"https://x.test/{n}"),
            )
        self.assertEqual(insights.speed(self.db)["spotted"], {"n": 2, "minutes": 7})
        self.assertEqual(insights.speed(self.db)["sent"]["n"], 0)


if __name__ == "__main__":
    unittest.main()
