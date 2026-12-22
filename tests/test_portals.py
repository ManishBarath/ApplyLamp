"""Offline tests of the readers in portals.py. All employers and jobs are invented."""

import json
import unittest
from unittest.mock import patch

from jobhunter import boards, portals, reading

PERSONIO = b"""<?xml version="1.0" encoding="UTF-8"?><workzag-jobs><position><id>7</id><office>Chennai</office>
<additionalOffices><office>Remote</office></additionalOffices><name>Software Engineer Intern</name>
<employmentType>intern</employmentType><schedule>full-time</schedule><jobDescriptions><jobDescription>
<name>Role</name><value><![CDATA[<p>Write Python. <!DOCTYPE html></p>]]></value></jobDescription></jobDescriptions>
<createdAt>2026-01-02T10:00:00+01:00</createdAt></position></workzag-jobs>"""

TEAMTAILOR = b"""<rss version="2.0" xmlns:tt="https://teamtailor.com/locations"><channel><item>
<title>Developer Intern</title><link>https://acme.teamtailor.com/jobs/1</link>
<description>&lt;p&gt;Python&lt;/p&gt;</description><pubDate>Fri, 02 Jan 2026 10:00:00 +0100</pubDate>
<remoteStatus>fully</remoteStatus><tt:locations><tt:location><tt:city>Pune</tt:city><tt:country>India</tt:country>
</tt:location></tt:locations></item></channel></rss>"""

PAGEUP = b"""<rss version="2.0"><channel xmlns:job="http://pageuppeople.com/"><item><title>Data Intern</title>
<link>https://careers.pageuppeople.com/1/cw/en/job/2</link><pubDate>Fri, 02 Jan 2026 09:00:00 Z</pubDate>
<job:location>Delhi</job:location><job:workType>Contract</job:workType><job:description>SQL</job:description>
</item></channel></rss>"""

HOMERUN = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Web Developer Intern</title>
<link href="https://acme.homerun.co/web"/><location><name>Utrecht</name></location><type><name>Internship</name></type>
<description>React</description></entry></feed>"""

JSON = {
    "rippling": [
        {
            "uuid": "u1",
            "name": "Software Intern",
            "url": "https://ats.rippling.com/acme/jobs/u1",
            "workLocation": {"label": place},
        }
        for place in ("Chennai, IN", "Remote")
    ],
    "breezy": [
        {
            "name": "ML Intern",
            "url": "https://acme.breezy.hr/p/1",
            "type": {"name": "Contract"},
            "salary": "",
            "published_date": "2026-01-02T09:00:00.000Z",
            "description": "Python",
            "locations": [{"name": "Austin, TX", "country": {"name": "United States"}, "is_remote": True}],
        }
    ],
    "pinpoint": {
        "data": [
            {
                "title": "Intern Engineer",
                "url": "https://acme.pinpointhq.com/p/1",
                "workplace_type": "onsite",
                "location": {"city": "Chennai"},
                "employment_type_text": "Internship",
                "description": "C++",
                "compensation": "INR 1",
                "compensation_visible": False,
            }
        ]
    },
    "bamboohr": {
        "result": [
            {
                "id": "3",
                "jobOpeningName": "QA Intern",
                "location": {"city": "Chennai"},
                "locationType": "1",
                "employmentStatusLabel": "Intern",
            }
        ]
    },
    "clearcompany": {
        "results": [
            {
                "positionTitle": "Intern",
                "applyLink": "https://acme.clearcompany.com/careers/jobs/1",
                "location": "Remote",
                "description": "text",
            }
        ]
    },
    "oraclecloud": {
        "items": [
            {
                "requisitionList": [
                    {
                        "Id": "9",
                        "Title": "Software Intern",
                        "PrimaryLocation": "Chennai, India",
                        "WorkplaceTypeCode": "ORA_REMOTE",
                        "secondaryLocations": [{"Name": "Pune, India"}],
                    }
                ]
            }
        ]
    },
}
XML = {"personio": PERSONIO, "teamtailor": TEAMTAILOR, "pageup": PAGEUP, "homerun": HOMERUN}


class PortalTest(unittest.TestCase):
    def read(self, kind, board="acme"):
        body = XML.get(kind) or json.dumps(JSON[kind]).encode()
        with patch.object(reading, "fetch", lambda url, **_: body), patch.object(reading.time, "sleep"):
            return list(portals.READ[kind](board))

    def test_every_reader_returns_the_job(self):
        boards_of = {"oraclecloud": "acme.fa.ocs.oraclecloud.com/CX_1", "pageup": "1/cw/en"}
        for kind in portals.READ:
            (job,) = self.read(kind, boards_of.get(kind, "acme"))
            self.assertTrue(job["title"] and job["url"].startswith("https://"), kind)

    def test_details_are_taken_from_the_list(self):
        job = self.read("personio")[0]
        self.assertEqual((job["location"], job["posted"]), ("Chennai / Remote", "2026-01-02 09:00:00"))
        self.assertIn("Write Python", job["text"])
        job = self.read("teamtailor")[0]
        self.assertEqual((job["location"], job["remote"], job["posted"]), ("Pune, India", True, "2026-01-02 09:00:00"))
        self.assertEqual(self.read("pageup", "1/cw/en")[0]["posted"], "2026-01-02 09:00:00")
        self.assertEqual(self.read("rippling")[0]["location"], "Chennai, IN / Remote")
        self.assertTrue(self.read("breezy")[0]["remote"])
        self.assertEqual(self.read("pinpoint")[0]["pay"], "")

    def test_a_description_fetched_later_brings_the_posting_time(self):
        job = self.read("oraclecloud", "acme.fa.ocs.oraclecloud.com/CX_1")[0]
        full = {"items": [{"ExternalDescriptionStr": "Go", "ExternalPostedStartDate": "2026-01-02T09:00:00+00:00"}]}
        with patch.object(portals, "get", lambda url: full):
            self.assertEqual(job["detail"]()["posted"], "2026-01-02T09:00:00+00:00")
        self.assertEqual(self.read("oraclecloud", "evil.example/CX_1"), [])

    def test_xml_that_declares_entities_is_refused(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY b "bb">]><a>&b;</a>'
        for body in (bomb, bomb.decode().encode("utf-16")):
            with self.assertRaises(ValueError):
                reading.xml(body)

    def test_addresses_are_recognised(self):
        for url, expected in (
            ("https://acme.jobs.personio.de/job/1", ("personio", "acme")),
            ("https://acme.teamtailor.com/jobs", ("teamtailor", "acme")),
            ("https://ats.rippling.com/en-GB/acme/jobs", ("rippling", "acme")),
            ("https://careers.pageuppeople.com/1/cw/en/listing/", ("pageup", "1/cw/en")),
            (
                "https://acme.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs",
                ("oraclecloud", "acme.fa.ocs.oraclecloud.com/CX_1"),
            ),
        ):
            self.assertEqual(boards.parse_url(url), expected, url)


if __name__ == "__main__":
    unittest.main()
