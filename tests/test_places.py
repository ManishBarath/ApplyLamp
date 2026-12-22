import gzip
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobhunter import addons, apply, boards, jobs, net, places, preferences, search


class PlacesTest(unittest.TestCase):
    def test_pay_in_any_currency(self):
        for pay, code, expected in (
            ("₹ 5,000 - 10,000 /month", "INR", 5000),
            ("INR 6,00,000 – INR 9,00,000 / year-salary", "INR", 50000),
            ("₹ 6 LPA", "INR", 50000),
            ("$120K – $150K / year", "USD", 10000),
            ("$120 - $150K per year", "USD", 10000),
            ("$25.50/hour", "USD", 25.5 * places.HOURS),
            ("€3.000 - 4.000", "EUR", None),
            ("£30,000 per annum", "GBP", 2500),
            ("$ 900 /month", "INR", None),
            ("₹ 1,000 /week", "INR", 1000 * 52 / 12),
            ("₹ 800 per day", "INR", None),
            ("Competitive", "USD", None),
            ("", "USD", None),
            (None, "USD", None),
        ):
            got = places.monthly(pay, code)
            self.assertEqual(
                None if got is None else round(got, 2), None if expected is None else round(expected, 2), (pay, code)
            )

    def test_countries(self):
        for text, expected in (
            ("Remote - US", {"united states"}),
            ("tell us about yourself", set()),
            ("U.K. or Germany", {"united kingdom", "germany"}),
            ("Austin, USA", {"united states"}),
            ("Indiana", set()),
            ("Dubai", {"uae"}),
        ):
            self.assertEqual(places.mentioned(text), expected, text)

    def test_reach_follows_your_settings(self):
        for prefs, title, place, expected in (
            ({"home_country": "Germany", "cities": ["Berlin"]}, "Intern", "Berlin", "local"),
            ({"home_country": "Germany"}, "Intern", "Remote, Germany", "remote"),
            ({"home_country": "Germany"}, "Intern", "Remote, India", "remote?"),
            ({"home_country": "United States"}, "Intern", "Remote (US)", "remote"),
            ({"home_country": "Nigeria"}, "Intern", "Anywhere, remote", "remote"),
            ({}, "Intern", "Bengaluru, India", ""),
        ):
            with (
                patch.object(preferences, "current", return_value=prefs),
                patch.object(preferences, "PROFILE", Path("/nonexistent")),
            ):
                self.assertEqual(boards.reach(title, place), expected, (prefs, place))

    def test_right_to_work(self):
        ask = lambda label, mine, sponsor=False, here="": apply.authorized(
            label, sponsor, {"authorized_countries": mine}, here
        )
        self.assertEqual(ask("Are you authorized to work in the US?", ["USA"]), "Yes")
        self.assertEqual(ask("Are you legally authorized to work in the United States?", ["India"]), "No")
        self.assertEqual(ask("Will you require sponsorship to work in the UK?", ["United Kingdom"], True), "No")
        self.assertEqual(ask("Will you need sponsorship?", ["Germany"], True, "germany"), "No")
        self.assertIsNone(ask("Are you authorized to work in the EU?", ["Germany"]))
        self.assertIsNone(ask("Are you authorized to work?", ["Germany"]))
        self.assertIsNone(ask("Authorized to work in the US or Canada?", ["Canada"]))
        self.assertIsNone(ask("Authorized to work in the US?", []))


class SafetyTest(unittest.TestCase):
    def test_details_are_typed_only_on_the_boards_own_site(self):
        for url, board, expected in (
            ("https://jobs.lever.co/acme/1/apply", "lever:acme", True),
            ("https://jobs.eu.lever.co/acme/1", "lever:eu:acme", True),
            ("https://evil.example/jobs.lever.co/1", "lever:acme", False),
            ("https://jobs.lever.co.evil.example/1", "lever:acme", False),
            ("http://jobs.lever.co/acme/1", "lever:acme", False),
            ("https://notlever.co/1", "lever:acme", False),
            ("file:///etc/passwd", "recruitee:x", False),
            ("http://127.0.0.1:8765/", "recruitee:x", False),
            ("https://jobs.example.com/o/dev", "recruitee:x", True),
            ("https://acme.wd3.myworkdayjobs.com/x/job/1", "workday:acme", True),
        ):
            self.assertEqual(apply.trusted(url, board), expected, url)

    def test_a_form_elsewhere_is_never_opened(self):
        with (
            patch.object(apply, "sync_playwright", side_effect=AssertionError("opened")),
            patch("jobhunter.outreach.profile", return_value={}),
        ):
            status, detail, _ = apply.run(
                {"url": "https://evil.example/1", "board": "lever:x", "location": "Remote"}, {}, True, lambda: None
            )
        self.assertEqual(status, "needs_you")

    def test_only_the_public_web_is_read(self):
        address = lambda ip: [(2, 1, 6, "", (ip, 443))]
        for url, ip, expected in (
            ("https://example.com/jobs", "93.184.215.14", True),
            ("http://example.com", "93.184.215.14", True),
            ("https://intranet.example", "192.168.1.1", False),
            ("http://localhost:8765/", "127.0.0.1", False),
            ("https://meta.example", "169.254.169.254", False),
            ("https://v6.example", "::1", False),
        ):
            with patch("socket.getaddrinfo", return_value=address(ip)):
                self.assertEqual(net.public(url), expected, url)
        for url in ("file:///etc/passwd", "ftp://example.com/x", "", "https://"):
            self.assertFalse(net.public(url), url)
        with patch.object(net, "public", return_value=False), self.assertRaises(urllib.error.URLError):
            net._Careful().redirect_request(
                urllib.request.Request("https://example.com"), None, 302, "", {}, "file:///etc/passwd"
            )

    def test_a_small_file_cannot_fill_the_memory(self):
        self.assertEqual(net.unpack(gzip.compress(b"hello")), b"hello")
        with patch.object(net, "LARGEST", 1000), self.assertRaises(ValueError):
            net.unpack(gzip.compress(b"0" * 100_000))

    def test_only_web_addresses_are_saved(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DB", Path(tmp) / "jobs.db"):
            db = search.connect()
            for url in ("file:///etc/passwd", "javascript:alert(1)", "", None, "--again", "https://example.com/1"):
                search.save(db, "careers", "X", url, "Acme", "Developer")
            self.assertEqual(db.execute("SELECT url FROM finds").fetchall(), [("https://example.com/1",)])
            db.close()

    def test_addons_are_found_and_a_broken_one_is_left_out(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(addons, "FOLDER", Path(tmp)):
            Path(tmp, "good.py").write_text(
                "NAME = 'Good'\ndef run(job, docs, consent, before_submit=None): return 'ready', '', []\n"
            )
            Path(tmp, "bad.py").write_text("raise RuntimeError('no')\n")
            addons.loaded.cache_clear()
            self.addCleanup(addons.loaded.cache_clear)
            with patch("builtins.print"):
                self.assertEqual(list(addons.with_form()), ["Good"])


if __name__ == "__main__":
    unittest.main()
