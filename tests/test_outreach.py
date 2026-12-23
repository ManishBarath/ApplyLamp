import unittest
from unittest import mock

from jobhunter import outreach, preferences


class HackerNews(unittest.TestCase):
    def test_a_comment_with_an_email_becomes_a_lead(self):
        comment = "Acme | Backend Engineer Intern | Remote<p>Python services. Mail jobs [at] acme.io"
        with mock.patch.object(preferences, "current", return_value={}):
            company, email, role, _ = outreach.parse(comment)
        self.assertEqual((company, email, role), ("Acme", "jobs@acme.io", "Backend Engineer Intern"))


if __name__ == "__main__":
    unittest.main()
