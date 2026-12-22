import email.message
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from playwright.sync_api import sync_playwright

from jobhunter import workday

PAGE = b"""<html><body><h2>My Information</h2>
<div data-automation-id="formField-country"><label>Country*</label>
  <button aria-haspopup="listbox" onclick="document.getElementById('l').hidden=false">Select One</button>
  <ul id=l role=listbox hidden><li role=option onclick="pick(this)">United States</li><li role=option onclick="pick(this)">India</li></ul></div>
<div data-automation-id="formField-phone"><label>Phone Number*</label><input type=text></div>
<div data-automation-id="formField-gender"><label>Gender</label>
  <button aria-haspopup="listbox">Select One</button></div>
<div data-automation-id="formField-salary"><label>Expected salary*</label><input type=text></div>
<div data-automation-id="formField-date"><label>Date*</label><input data-automation-id="dateSectionMonth-input"></div>
<script>function pick(li){var b=li.closest('div').querySelector('button');b.innerText=li.innerText;li.parentElement.hidden=true}</script>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *a):
        pass


PROFILE = {
    "first_name": "Test",
    "last_name": "User",
    "email": "t@example.com",
    "phone": "123",
    "location": "Chennai, India",
    "authorized_countries": ["India"],
    "answers": {},
}
DOCS = {"resume": "r.pdf", "letter": "l.pdf", "letter_text": "L", "why": "w"}


class WorkdayTest(unittest.TestCase):
    def test_page_is_planned_and_filled(self):
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            plan = workday.page_plan(page, PROFILE, DOCS, False, True)
            values = {f["label"]: (f["value"], f["missing"]) for f in plan}
            self.assertEqual(values["Country*"], ("India", False))
            self.assertEqual(values["Phone Number*"], ("123", False))
            self.assertEqual(values["Expected salary*"], (None, True))  # only you can answer
            self.assertEqual(values["Date*"][0], "today")
            self.assertNotIn("Gender", values)  # optional and nothing to decline: left alone
            workday.fill(page, [f for f in plan if f["label"] in ("Country*", "Phone Number*")])
            self.assertEqual(page.locator("button").first.inner_text(), "India")
            self.assertEqual(page.locator("input[type=text]").first.input_value(), "123")
            browser.close()

    def test_verification_link_only_from_workday(self):
        def mail(sender, auth):
            m = email.message.EmailMessage()
            m["From"], m["Authentication-Results"] = sender, auth
            m.set_content("Verify: https://acme.wd5.myworkdayjobs.com/en-US/x/verify?t=1&amp;u=2")
            return m

        self.assertEqual(
            workday.link_in(mail("a@myworkday.com", "dmarc=pass")),
            "https://acme.wd5.myworkdayjobs.com/en-US/x/verify?t=1&u=2",
        )
        self.assertIsNone(workday.link_in(mail("a@evil.com", "dmarc=pass")))
        self.assertIsNone(workday.link_in(mail("a@myworkday.com", "dmarc=fail")))


if __name__ == "__main__":
    unittest.main()
