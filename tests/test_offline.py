import os
import sqlite3
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobhunter import agent, boards


class Offline(unittest.TestCase):
    def test_round_is_skipped(self):
        db, said = sqlite3.connect(":memory:"), []
        self.addCleanup(db.close)
        with (
            mock.patch.object(agent.net, "online", return_value=False),
            mock.patch.object(agent, "settings", return_value=agent.DEFAULTS),
        ):
            agent.tick(db, said.append)
        self.assertEqual(said, ["Offline: nothing was run."])

    def test_failed_reads_stay_due(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE finds(url TEXT); CREATE TABLE seen(url TEXT, day TEXT)")
        boards.prepare(db)
        boards.watch(db, "lever", "acme", "Acme")
        before = db.execute("SELECT due, fails FROM watch").fetchall()
        with (
            mock.patch.object(boards, "read", side_effect=OSError("no route")),
            mock.patch.object(boards.net, "online", return_value=False),
        ):
            boards.sweep(db, 10, lambda m: None)
        self.assertEqual(db.execute("SELECT due, fails FROM watch").fetchall(), before)


if __name__ == "__main__":
    unittest.main()
