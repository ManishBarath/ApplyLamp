import base64
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobhunter import jobs, llm, onboarding, outreach, preferences, search, web

TEXT = (
    """Ada Example, ada@mail.test, +1 202 555 0123, https://github.com/ada
Built a booking service in Python that serves 200 students. Wrote REST APIs in Django at Harbor Works, 2025. """
    + "Studied computer science. " * 8
)
REPLY = {
    "experience": [
        {
            "company": "Harbor Works",
            "position": "Intern",
            "start_date": "2025",
            "end_date": "",
            "location": "",
            "highlights": ["Wrote REST APIs in Django.", "Led 12 engineers on Kubernetes."],
        }
    ],
    "projects": [
        {"name": "Booking", "date": "", "highlights": ["Built a booking service in Python that serves 200 students."]},
        "junk",
    ],
    "education": [
        {
            "institution": "Example College",
            "area": "Computer science",
            "degree": "BSc",
            "date": "2027",
            "highlights": [],
        }
    ],
    "technical_skills": [{"label": "Languages", "details": "Python"}, {"label": "Cloud", "details": "AWS"}],
    "achievements": None,
}
PROFILE = {
    "first_name": "Ada",
    "last_name": "Example",
    "email": "ada@mail.test",
    "phone": "12",
    "location": "Berlin",
    "country": "Germany",
    "background": "Student.",
    "github": "https://github.com/ada",
    "cities": "Berlin, Hamburg",
    "skills": "Python",
    "goal": "A backend internship.",
}


class OnboardingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for module, name, value in (
            (onboarding, "HERE", self.root),
            (outreach, "HERE", self.root),
            (preferences, "PROFILE", self.root / "profile.json"),
            (jobs, "DB", self.root / "jobs.db"),
        ):
            self.enterContext(patch.object(module, name, value))
        self.enterContext(patch.dict(os.environ))
        for key in onboarding.KEYS:
            os.environ.pop(key, None)

    def test_reading_keeps_only_what_the_resume_says(self):
        with (
            patch.object(onboarding, "pdf_text", return_value=TEXT),
            patch.object(llm, "enabled", return_value=True),
            patch.object(llm, "ask", return_value=REPLY) as ask,
        ):
            got = onboarding.read_resume(
                None, {"pdf": base64.b64encode(b"%PDF").decode(), "first_name": "Ada", "last_name": "Example"}
            )
        prompt = ask.call_args.args[0].split("RESUME")[-1]
        for private in ("Ada", "ada@mail.test", "555", "github.com/ada"):
            self.assertNotIn(private, prompt)
        self.assertEqual(got["sections"]["experience"][0]["highlights"], ["Wrote REST APIs in Django."])
        self.assertEqual([s["label"] for s in got["sections"]["technical_skills"]], ["Languages"])
        self.assertEqual(len(got["dropped"]), 2)

    def test_setup_writes_private_files_once(self):
        with patch.object(
            onboarding.tailor, "render_resume", side_effect=[ValueError("bad phone"), self.root / "printed.pdf"]
        ):
            (self.root / "printed.pdf").write_bytes(b"%PDF-1.4")
            note = onboarding.save(
                None,
                {
                    "profile": PROFILE,
                    "sections": REPLY,
                    "minimum_by_place": {"remote": 900},
                    "keys": {"GEMINI_API_KEY": "A" * 39},
                },
            )["note"]
        self.assertIn("country code", note)
        profile = json.loads((self.root / "profile.json").read_text())
        self.assertEqual((profile["location"], profile["authorized_countries"]), ("Berlin, Germany", ["Germany"]))
        self.assertEqual(profile["search_preferences"]["currency"], "EUR")
        self.assertEqual(profile["search_preferences"]["minimum_by_place"], {"remote": 900})
        for name in ("profile.json", "resume.yaml", ".env", "resume.pdf"):
            self.assertEqual(stat.S_IMODE((self.root / name).stat().st_mode), 0o600, name)
        self.assertTrue(onboarding.configured())
        with self.assertRaisesRegex(ValueError, "already set up"):
            onboarding.save(None, {"profile": PROFILE})

    def test_bad_input_changes_nothing(self):
        for change in ({"email": "ada@example.com"}, {"email": "x"}, {"country": ""}, {"first_name": " "}):
            with self.assertRaises(ValueError):
                onboarding.save(None, {"profile": {**PROFILE, **change}})
        for keys in ({"GEMINI_API_KEY": "short"}, {"GEMINI_API_KEY": "A" * 30 + "\nGMAIL_ADDRESS=x"}, {"PATH": "/tmp"}):
            with self.assertRaises(ValueError):
                onboarding.save_keys(keys)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [])
        with self.assertRaises(ValueError):
            onboarding.pdf_text(b"not a pdf")

    def test_keys_replace_only_their_own_line(self):
        (self.root / ".env").write_text("# mine\nOTHER=1\nGEMINI_API_KEY=old\n")
        onboarding.save_keys({"GEMINI_API_KEY": "B" * 39, "FIRECRAWL_API_KEY": ""})
        self.assertEqual((self.root / ".env").read_text(), "# mine\nOTHER=1\nGEMINI_API_KEY=" + "B" * 39 + "\n")

    def test_dashboard_opens_before_setup(self):
        db = search.connect()
        self.addCleanup(db.close)
        state = web.state(db)
        self.assertFalse(state["configured"])
        self.assertTrue(state["checks"])


if __name__ == "__main__":
    unittest.main()
