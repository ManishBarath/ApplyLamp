import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobhunter import boards, llm, preferences, search, target

NURSE = {"profession": "Registered Nurse", "job_types": ["full-time"], "level": "mid"}


def using(prefs):
    return patch.object(preferences, "current", lambda: prefs)


def job(title, kind=""):
    return {"title": title, "kind": kind, "location": "Remote", "remote": True}


class Target(unittest.TestCase):
    def test_a_profile_without_the_new_keys_searches_as_before(self):
        with using({}):
            self.assertTrue(boards.wanted(job("Software Engineer Intern")))
            for title in ("Software Engineer", "Senior Developer Intern", "Mechanical Engineer Intern", "Nurse Intern"):
                self.assertFalse(boards.wanted(job(title)), title)
            self.assertEqual(target.board_queries(("intern",)), ("intern",))
            self.assertIn("software engineer", search.web_searches()["LinkedIn"][0][0])
            self.assertEqual(target.work_wanted(), "contract or internship")

    def test_profession_type_and_level_come_from_settings(self):
        with using(NURSE):
            self.assertTrue(boards.wanted(job("ICU Nurses")))
            self.assertTrue(boards.wanted(job("Clinical Study Nurse", "Full time")))
            for title, kind in (("Software Engineer", ""), ("Senior Nurse", ""), ("Nurse", "Part time")):
                self.assertFalse(boards.wanted(job(title, kind)), title)
            self.assertIn("", target.board_queries(("intern",)))
            self.assertIn("Registered Nurse", search.web_searches()["Indeed"][0][0])
            self.assertEqual(search.skills_in("Python and React"), [])
            self.assertTrue(boards.likely("https://x.test/jobs/staff-nurse-123"))
            self.assertFalse(boards.likely("https://x.test/jobs/sales-manager-123"))

    def test_your_own_title_words_are_not_read_as_seniority(self):
        with using({"profession": "Account Manager"}):
            self.assertFalse(target.senior("Account Manager"))
            self.assertTrue(target.senior("Senior Account Manager"))

    def test_title_words_without_a_model(self):
        with patch.object(llm, "enabled", return_value=False):
            self.assertEqual(target.suggest_terms("Graphic Designer"), ["Graphic Designer", "Designer"])
            self.assertEqual(target.suggest_terms("Account Manager"), ["Account Manager"])

    def test_saving_sets_and_clears_the_keys(self):
        lists = dict.fromkeys(("role_keywords", "cities", "skills", "exclude_titles", "remote_regions"), [])
        with tempfile.TemporaryDirectory() as tmp, patch.object(llm, "enabled", return_value=False):
            path = Path(tmp) / "profile.json"
            path.write_text("{}")
            with patch.object(preferences, "PROFILE", path):
                preferences.save(None, {**lists, "remote": True, **NURSE})
                saved = json.loads(path.read_text())["search_preferences"]
                self.assertEqual(saved["title_terms"], ["Registered Nurse", "Nurse"])
                preferences.save(None, {**lists, "remote": True, **saved, "profession": "Chef", "minimum_by_place": {}})
                self.assertEqual(preferences.current()["title_terms"], ["Chef"])
                preferences.save(None, {**lists, "remote": True, "profession": "", "job_types": [], "level": ""})
                left = json.loads(path.read_text())["search_preferences"]
                self.assertFalse({"profession", "title_terms", "job_types", "level"} & set(left))


if __name__ == "__main__":
    unittest.main()
