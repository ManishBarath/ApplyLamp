import unittest

from scripts.compare import compare


class ComparisonTest(unittest.TestCase):
    def test_paired_results_and_missing_row(self):
        row = dict(posting="1", eligible="1", selected="1", ready="1", review_minutes="2", wrong_answers="0")
        self.assertEqual(
            list(compare([{**row, "tool": "a"}, {**row, "tool": "b", "wrong_answers": "1"}])),
            [["a", 1, 1, 1, 0, 0, 2], ["b", 1, 1, 0, 0, 1, 2]],
        )
        with self.assertRaises(ValueError):
            list(compare([{**row, "tool": "a"}, {**row, "tool": "b", "posting": "2"}]))
