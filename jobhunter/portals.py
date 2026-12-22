"""Readers for more applicant tracking systems. Each uses a list the service publishes without a login.

These boards are read only: applications are not filled in or sent on them.
"""

from urllib.parse import quote

from jobhunter import target
from jobhunter.reading import get, item, listing, xml

TT = "{https://teamtailor.com/locations}"
PAGEUP = "{http://pageuppeople.com/}"
ATOM = "{http://www.w3.org/2005/Atom}"


def joined(*parts, sep=", "):
    return sep.join(str(p) for p in parts if p)


def personio(board):
    base = f"https://{quote(board)}.jobs.personio.de"
    for j in listing(f"{base}/xml?language=en", xml).iter("position"):
        offices = [j.findtext("office")] + [o.text for o in j.findall("additionalOffices/office")]
        yield item(
            j.findtext("name"),
            f"{base}/job/{j.findtext('id')}",
            joined(*offices, sep=" / "),
            joined(j.findtext("employmentType"), j.findtext("schedule"), sep=" ").replace("_", " "),
            " ".join(v.text or "" for v in j.findall("jobDescriptions/jobDescription/value")),
            posted=j.findtext("createdAt"),
        )


def teamtailor(board):
    for j in listing(f"https://{quote(board)}.teamtailor.com/jobs.rss", xml).iter("item"):
        places = [
            joined(p.findtext(f"{TT}city") or p.findtext(f"{TT}name"), p.findtext(f"{TT}country"))
            for p in j.iter(f"{TT}location")
        ]
        yield item(
            j.findtext("title"),
            j.findtext("link"),
            joined(*places, sep=" / "),
            text=j.findtext("description"),
            remote=j.findtext("remoteStatus") == "fully",
            posted=j.findtext("pubDate"),
        )


def rippling(board):
    base, found = f"https://api.rippling.com/platform/api/ats/v1/board/{quote(board)}/jobs", {}
    for j in listing(base):  # a job is listed once for each of its places
        found.setdefault(j["uuid"], (j, []))[1].append((j.get("workLocation") or {}).get("label"))
    for uuid, (j, places) in found.items():

        def more(i=uuid):
            full = get(f"{base}/{i}")
            return {
                "text": " ".join((full.get("description") or {}).values()),
                "kind": (full.get("employmentType") or {}).get("id"),
                "posted": full.get("createdOn"),
            }

        yield item(j["name"], j["url"], joined(*places, sep=" / "), detail=more)


def breezy(board):
    for j in listing(f"https://{quote(board)}.breezy.hr/json?verbose=true"):
        places = j.get("locations") or [j.get("location") or {}]
        yield item(
            j["name"],
            j["url"],
            joined(*(joined(p.get("name"), (p.get("country") or {}).get("name")) for p in places), sep=" / "),
            (j.get("type") or {}).get("name"),
            j.get("description"),
            j.get("salary"),
            any(p.get("is_remote") for p in places),
            posted=j.get("published_date"),
        )


def pinpoint(board):
    for j in listing(f"https://{quote(board)}.pinpointhq.com/postings.json")["data"]:
        place = j.get("location") or {}
        shown = j.get("compensation_visible")
        yield item(
            j["title"],
            j["url"],
            joined(place.get("city") or place.get("name"), place.get("province")),
            j.get("employment_type_text"),
            joined(j.get("description"), j.get("key_responsibilities"), j.get("skills_knowledge_expertise"), sep=" "),
            j.get("compensation") if shown else "",
            j.get("workplace_type") == "remote",
        )


def bamboohr(board):
    base = f"https://{quote(board)}.bamboohr.com/careers"
    for j in listing(f"{base}/list")["result"]:
        place, other = j.get("location") or {}, j.get("atsLocation") or {}

        def more(i=j["id"]):
            full = get(f"{base}/{i}/detail")["result"]["jobOpening"]
            at = full.get("location") or {}
            return {
                "text": full.get("description"),
                "location": joined(at.get("city"), at.get("state"), at.get("addressCountry")),
            }

        yield item(
            j["jobOpeningName"],
            f"{base}/{j['id']}",
            joined(place.get("city") or other.get("city"), place.get("state"), other.get("country")),
            j.get("employmentStatusLabel"),
            remote=j.get("isRemote") or str(j.get("locationType")) == "1",
            detail=more,
        )


def homerun(board):
    for j in listing(f"https://feed.homerun.co/{quote(board)}", xml).iter(f"{ATOM}entry"):
        link = j.find(f"{ATOM}link")
        yield item(
            j.findtext(f"{ATOM}title"),
            link.get("href") if link is not None else "",
            joined(*(p.findtext(f"{ATOM}name") for p in j.findall(f"{ATOM}location")), sep=" / "),
            j.findtext(f"{ATOM}type/{ATOM}name"),
            j.findtext(f"{ATOM}description") or j.findtext(f"{ATOM}content"),
        )


def clearcompany(board):
    for j in listing(f"https://careers-api.clearcompany.com/v1/{quote(board)}")["results"]:
        yield item(j["positionTitle"], j["applyLink"], j.get("location"), text=j.get("description"))


def pageup(board):
    for j in listing(f"https://careers.pageuppeople.com/{quote(board)}/rss/", xml).iter("item"):
        yield item(
            j.findtext("title"),
            j.findtext("link"),
            j.findtext(f"{PAGEUP}location"),
            j.findtext(f"{PAGEUP}workType"),
            j.findtext(f"{PAGEUP}description"),
            posted=j.findtext("pubDate"),
        )


def oraclecloud(board):
    """Oracle Recruiting. The board is "host/site". One search per employer finds its internships."""
    host, _, site = board.partition("/")
    if not host.endswith(".oraclecloud.com"):
        return
    api, site = f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisition", quote(site)
    found = {}
    for query in target.board_queries(("intern",)):
        reply = listing(
            f"{api}s?onlyData=true&expand=requisitionList.secondaryLocations"
            f"&finder=findReqs;siteNumber={site},limit=100,keyword={quote(query)},sortBy=POSTING_DATES_DESC"
        )
        found.update({j["Id"]: j for j in reply["items"][0].get("requisitionList") or []})
    for j in found.values():

        def more(i=j["Id"]):
            full = get(f"{api}Details?expand=all&onlyData=true&finder=ById;Id=%22{quote(str(i))}%22,siteNumber={site}")
            full = full["items"][0]
            parts = ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr")
            return {
                "text": joined(*(full.get(p) for p in parts), sep=" "),
                "kind": full.get("JobSchedule"),
                "posted": full.get("ExternalPostedStartDate"),
            }

        places = [j.get("PrimaryLocation")] + [p.get("Name") for p in j.get("secondaryLocations") or []]
        yield item(
            j["Title"],
            f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{quote(str(j['Id']))}",
            joined(*places, sep=" / "),
            remote=j.get("WorkplaceTypeCode") == "ORA_REMOTE",
            detail=more,
        )


READ = {
    f.__name__: f
    for f in (
        personio,
        teamtailor,
        rippling,
        breezy,
        pinpoint,
        bamboohr,
        homerun,
        clearcompany,
        pageup,
        oraclecloud,
    )
}
# These lists hold every open job. Teamtailor, PageUp and ClearCompany may cut long lists; Oracle is a search.
COMPLETE = {"personio", "rippling", "breezy", "pinpoint", "bamboohr", "homerun"}
# How to recognise a board's address. Oracle has two parts and is matched in boards.parse_url.
URLS = (
    ("personio", r"//([\w-]+)\.jobs\.personio\.(?:de|com)"),
    ("teamtailor", r"//([\w-]+)\.teamtailor\.com"),
    ("rippling", r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)"),
    ("breezy", r"//([\w-]+)\.breezy\.hr"),
    ("pinpoint", r"//([\w-]+)\.pinpointhq\.com"),
    ("bamboohr", r"//([\w-]+)\.bamboohr\.com"),
    ("homerun", r"feed\.homerun\.co/([\w-]+)"),
    ("homerun", r"//([\w-]+)\.homerun\.co"),
    ("clearcompany", r"careers-api\.clearcompany\.com/v1/([\w-]+)"),
    ("pageup", r"careers\.pageuppeople\.com/(\d+/\w+/[\w-]+)"),
)
