"""Drives the dashboard in Chrome over a temporary database. Needs the .venv Python (Playwright) and Chrome."""

import contextlib
import json
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import demo

from jobhunter import agent, outreach, preferences, search

PAGES = ("home", "openings", "decisions", "applications", "people", "rules")


class DashboardTest(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright

        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        self.enterContext(demo.served(self.port))
        self.browser = self.enterContext(sync_playwright()).chromium.launch(channel="chrome")
        self.addCleanup(self.browser.close)
        self.problems = []

    def open(self, place, width=1280, height=800):
        page = self.browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
        page.set_default_timeout(8000)
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.goto(f"http://127.0.0.1:{self.port}/#{place}")
        page.wait_for_selector("main h1")
        return page

    def pick(self, page, company):
        """Open one task from the whole list."""
        page.get_by_role("button", name="See the whole list").click()
        page.get_by_role("dialog").locator(".line", has_text=company).click()
        page.get_by_role("dialog").wait_for(state="detached")

    def one(self, sql, *args):
        with contextlib.closing(search.connect()) as db:
            return db.execute(sql, args).fetchone()

    def test_answering_questions(self):
        page = self.open("home")
        self.pick(page, "Tidewater")
        page.get_by_role("button", name="Save 3 answers").click()
        self.assertEqual(page.get_by_text("This one needs an answer.").count(), 3)
        page.get_by_role("radio", name="Yes").check()
        page.get_by_role("textbox", name="Which release").fill("A booking app.")
        self.pick(page, "Marigold")  # what was typed survives looking elsewhere
        self.pick(page, "Tidewater")
        self.assertEqual(page.get_by_role("textbox", name="Which release").input_value(), "A booking app.")
        page.get_by_label("How did you hear about us?").select_option("LinkedIn")
        page.get_by_role("button", name="Save 3 answers").click()
        page.get_by_text("Saved. The agent checks the form again").wait_for()
        self.assertEqual(self.one("SELECT status FROM queue WHERE url LIKE '%tidewater%'")[0], "review")
        self.assertEqual(self.one("SELECT value FROM screening_answers WHERE label LIKE 'Do you have%'")[0], "Yes")
        page.get_by_text("7 things need you").first.wait_for()
        self.assertEqual(self.problems, [])

    def test_overruling_the_planner_and_a_reply(self):
        page = self.open("decisions")
        page.locator(".verdict", has_text="Harbor Lane").get_by_role("button", name="Approve anyway").click()
        page.get_by_text("Approved. Your limits still apply.").wait_for()
        self.assertEqual(
            self.one("SELECT action,model FROM planner_log WHERE url LIKE '%harborlane%'"), ("apply", "you")
        )
        page.get_by_role("navigation").get_by_role("button", name="Home").click()
        page.get_by_role("button", name="Record interview").click()
        page.get_by_text("Recorded", exact=True).wait_for()
        self.assertEqual(self.one("SELECT status FROM applied WHERE key='jobicy9'")[0], "interview")
        self.assertEqual(self.problems, [])

    def test_nothing_is_emailed_without_confirmation(self):
        with patch.object(outreach, "send_followup", return_value=None) as send:
            page = self.open("home")
            self.pick(page, "Alder Systems")
            page.get_by_role("button", name="Send follow-up").click()
            page.get_by_role("dialog").get_by_role("button", name="Cancel").click()
            page.get_by_role("dialog").wait_for(state="detached")
            send.assert_not_called()
            page.get_by_role("button", name="Send follow-up").click()
            page.get_by_role("dialog").get_by_role("button", name="Send", exact=True).click()
            page.get_by_text("Follow-up sent").wait_for()
            send.assert_called_once()
        self.assertEqual(self.problems, [])

    def test_rules_are_saved_and_sending_is_confirmed(self):
        agent.save_settings({"submit": False})
        page = self.open("rules")
        switch = page.get_by_role("switch", name="Send applications for me")
        switch.click()
        page.get_by_role("button", name="Cancel").click()
        page.get_by_role("dialog").wait_for(state="detached")
        self.assertFalse(agent.settings()["submit"])
        switch.click()
        page.get_by_role("button", name="Turn on").click()
        page.get_by_text("Saved", exact=True).wait_for()
        self.assertTrue(agent.settings()["submit"])
        page.get_by_role("spinbutton", name="Least pay in Chennai").fill("30000")
        page.get_by_role("button", name="Save what you want").click()
        page.get_by_text("The agent judges openings again").wait_for()
        saved = json.loads(preferences.PROFILE.read_text())
        self.assertEqual(
            saved["search_preferences"]["minimum_by_place"], {"remote": 5000, "Chennai": 30000, "Bengaluru": 40000}
        )
        self.assertTrue(saved["goal"].startswith("Land a remote"))
        self.assertEqual(self.problems, [])

    def test_filter_keyboard_and_untrusted_text(self):
        with contextlib.closing(search.connect()) as db:
            search.save(
                db,
                "careers",
                "Lever",
                "https://jobs.lever.co/evil/1",
                "Evil",
                "<img src=x onerror=window.hacked=1>",
                "Remote",
                99,
            )
            db.commit()
        page = self.open("openings")
        self.assertIsNone(page.evaluate("window.hacked ?? null"))
        self.assertIn("<img", page.locator(".detail h2").inner_text())
        page.locator(".rows .line").first.focus()
        page.keyboard.press("ArrowDown")
        page.locator(".detail", has_text="Blue Heron").wait_for()
        page.keyboard.press("/")
        page.keyboard.type("copperfield")
        page.locator(".detail", has_text="Copperfield").wait_for()
        self.assertEqual(page.locator(".rows .line").count(), 1)
        page.locator("#filter").blur()
        page.keyboard.press("4")
        page.get_by_role("heading", name="Applications").wait_for()
        page.keyboard.press("Control+k")
        page.keyboard.type("rules")
        page.keyboard.press("Enter")
        page.get_by_role("heading", name="Rules", exact=True).wait_for()
        self.assertEqual(self.problems, [])

    def test_every_page_fits_a_phone(self):
        for place in PAGES:
            page = self.open(place, 375, 760)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375, place)
            if place == "openings":
                page.locator(".line", has_text="Lantern Health").click()
                self.assertFalse(page.locator(".rows").is_visible())
                page.get_by_role("button", name="Back to the list").click()
                self.assertTrue(page.locator(".rows").is_visible())
            page.close()
        self.assertEqual(self.problems, [])

    def test_first_run(self):
        from jobhunter import onboarding, web

        root = preferences.PROFILE.parent
        preferences.PROFILE.unlink()
        read = {
            "sections": {
                "experience": [
                    {"company": "Harbor Works", "position": "Intern", "highlights": ["Wrote APIs in Django."]}
                ],
                "projects": [],
                "education": [],
                "technical_skills": [{"label": "Languages", "details": "Python"}],
                "summary": [],
                "achievements": [],
            },
            "dropped": ["Led 9 people (not in your resume: 9)"],
        }
        pdf = root / "cv.pdf"
        pdf.write_bytes(b"%PDF-1.4 test")
        real = web.state
        with (
            patch.object(onboarding, "HERE", root),
            patch.object(
                web,
                "state",
                lambda db: {**real(db), "configured": onboarding.configured(), "checks": onboarding.check()},
            ),
            patch.dict(web.ACTIONS, {"read_resume": lambda db, d: read}),
            patch.object(onboarding, "pdf_text", return_value="x"),
            patch.object(onboarding.tailor, "render_resume", return_value=pdf),
        ):
            page = self.open("home")
            page.get_by_role("button", name="Continue").click()
            page.get_by_text("Add your first name.").wait_for()
            for label, value in (
                ("First name", "Ada"),
                ("Last name", "Example"),
                ("Email", "ada@mail.test"),
                ("City", "Berlin"),
                ("Country", "Germany"),
                ("About you", "A student."),
            ):
                page.get_by_label(label, exact=label != "About you").fill(value)
            page.get_by_role("button", name="Continue").click()
            page.get_by_label("Your profession").fill("Web developer")
            page.get_by_label("Cities you would work in").fill("Berlin")
            page.get_by_label("Currency").select_option("EUR")
            page.get_by_label("Least pay in Berlin").fill("1500")
            page.get_by_role("button", name="Continue").click()
            page.locator("input[type=file]").set_input_files(str(pdf))
            page.get_by_text("Wrote APIs in Django.").wait_for()
            page.get_by_role("button", name="Continue").click()
            page.get_by_role("button", name="Finish").click()
            page.get_by_role("navigation").get_by_role("button", name="Openings").wait_for()
        saved = json.loads(preferences.PROFILE.read_text())
        self.assertEqual(saved["search_preferences"]["minimum_by_place"], {"Berlin": 1500})
        self.assertEqual((saved["search_preferences"]["currency"], saved["authorized_countries"]), ("EUR", ["Germany"]))
        self.assertFalse(agent.DEFAULTS["submit"])
        self.assertEqual(self.problems, [])

    def test_only_built_files_are_served(self):
        import urllib.error
        import urllib.request

        read = lambda path: urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}").status
        self.assertEqual(read("/ui/app.js"), 200)
        for path in ("/ui/../web.py", "/ui/%2e%2e/web.py", "/ui/package.json", "/ui/src/main.jsx", "/ui/.env"):
            with self.assertRaises(urllib.error.HTTPError, msg=path) as refused:
                read(path)
            refused.exception.close()


if __name__ == "__main__":
    unittest.main()
