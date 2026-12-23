"""Free job sources that replace most Firecrawl searches: public feeds and job-alert emails."""

import email
import email.policy
import imaplib
import json
import os
import re
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import quote
from zoneinfo import ZoneInfo

from jobhunter import boards, jobs, outreach, preferences, search, target
from jobhunter.reading import fetch, utc, xml


def keep(title, text=""):
    return bool(
        title
        and not search.unusable(title)
        and not target.senior(title)
        and not target.off_field(title)
        and not search.UNPAID.search(f"{title} {text}")
        and target.broad(title)
    )


def store(db, platform, url, company, title, location, text="", pay="", reach="", extra=(), posted=""):
    if db.execute("SELECT 1 FROM finds WHERE url=?", (url,)).fetchone():
        db.execute("UPDATE finds SET found=? WHERE url=?", (date.today().isoformat(), url))
        return 0
    score, why = search.match(title, text, location)
    if reach == "remote?":
        score, why = min(score, 40), why + ["Remote, but lists another country"]
    search.save(
        db,
        "boards",
        platform,
        url,
        company,
        title,
        location,
        score,
        [*why, *extra],
        pay=pay or search.pay_in(text),
        about=text,
        posted=posted,
    )
    db.execute("UPDATE finds SET reach=? WHERE url=?", (reach, url))
    return 1


def jobicy(db, log):
    """Remote jobs with the countries each one accepts."""
    new = 0
    industry = "" if target.profession() else "&industry=dev"
    for j in boards.get(f"https://jobicy.com/api/v2/remote-jobs?count=100{industry}").get("jobs") or []:
        kind = " ".join(j.get("jobType") or [])
        title, geo = unescape(j["jobTitle"]), j.get("jobGeo") or ""
        if not target.type_ok(f"{title} {kind}") or not keep(title):
            continue
        boards.note_links(db, "", j.get("jobDescription"))
        text = jobs.job("", "", "", text=j.get("jobDescription"))["text"]
        new += store(
            db,
            "Jobicy",
            j["url"],
            unescape(j["companyName"]),
            title,
            f"Remote, {geo}",
            f"{kind} {text}",
            reach=boards.reach(title, geo, True),
            posted=utc(j.get("pubDate")),
        )
    db.commit()
    log(f"Jobicy: {new} new")


def _offer(db, platform, url, company, title, location, kind, text, posted, remote):
    """Store one posting from a feed if it is your kind of work and can be done from where you are."""
    reach = boards.reach(title, location, remote)
    if not reach or not target.type_ok(f"{title} {kind}") or not keep(title, text):
        return 0
    shown = f"Remote, {location}".rstrip(", ") if remote else location
    return store(db, platform, url, company, title, shown, f"{kind} {text}", reach=reach, posted=posted)


def weworkremotely(db, log):
    """The public RSS feed. We Work Remotely lets anyone use it if links point back to them."""
    new = 0
    for j in xml(fetch("https://weworkremotely.com/remote-jobs.rss", accept="application/rss+xml")).iter("item"):
        company, colon, title = (j.findtext("title") or "").partition(": ")
        if not colon:
            continue
        where = j.findtext("region") or j.findtext("country") or ""
        boards.note_links(db, "", j.findtext("description"))
        text = jobs.job("", "", "", text=j.findtext("description"))["text"]
        new += _offer(
            db,
            "We Work Remotely",
            j.findtext("link"),
            company,
            title,
            where,
            j.findtext("type") or "",
            text,
            utc(j.findtext("pubDate")),
            True,
        )
    db.commit()
    log(f"We Work Remotely: {new} new")


def arbeitnow(db, log):
    """The free public API: jobs in Europe, mostly Germany, in every profession. Links point back to them."""
    new = 0
    for j in boards.get("https://www.arbeitnow.com/api/job-board-api")["data"]:
        boards.note_links(db, "", j.get("description"))
        new += _offer(
            db,
            "Arbeitnow",
            j["url"],
            j["company_name"],
            j["title"],
            j.get("location") or "",
            " ".join(j.get("job_types") or []),
            jobs.job("", "", "", text=j.get("description"))["text"],
            utc((j.get("created_at") or 0) * 1000 or None),
            bool(j.get("remote")),
        )
    db.commit()
    log(f"Arbeitnow: {new} new")


# ---------- government job services. Keyless, and read only when you look for work in that country ----------


def looking_in(places):
    """Do your country, cities or remote regions match?"""
    prefs = preferences.current()
    mine = [preferences.home(), *(prefs.get("cities") or []), *(prefs.get("remote_regions") or [])]
    return bool(re.search(places, " / ".join(mine), re.I))


def _local_time(value, zone):
    """A time that the service gives without its time zone, as UTC."""
    try:
        return utc(datetime.fromisoformat(value).replace(tzinfo=ZoneInfo(zone)).isoformat())
    except (TypeError, ValueError):
        return ""


def jobtech(db, log):
    """The Swedish Public Employment Service's open data (CC0): every profession. One search per thing you want."""
    if not looking_in(r"sweden|sverige|stockholm|g(ö|o|othen)t?(e)?(borg|burg)|malm(ö|o)|uppsala"):
        return
    found = {}
    for query in target.board_queries(("intern",)):
        url = "https://jobsearch.api.jobtechdev.se/search?limit=100&sort=pubdate-desc&published-after=1500&q="
        found.update({j["id"]: j for j in json.loads(fetch(url + quote(query), timeout=90))["hits"]})
    new = 0
    for j in found.values():
        company = (j.get("employer") or {}).get("name") or ""
        apply_at = (j.get("application_details") or {}).get("url")
        boards.note_links(db, company, apply_at)
        place = j.get("workplace_address") or {}
        new += _offer(
            db,
            "Platsbanken",
            j["webpage_url"],
            company,
            j["headline"],
            ", ".join(filter(None, (place.get("municipality"), "Sweden"))),
            (j.get("working_hours_type") or {}).get("label") or "",
            (j.get("description") or {}).get("text") or "",
            _local_time(j.get("publication_date"), "Europe/Stockholm"),
            False,
        )
    db.commit()
    log(f"Platsbanken (Sweden): {new} new")


def nhs(db, log):
    """NHS Jobs' documented XML search: health service openings in the UK, clinical and not."""
    if not looking_in(r"united kingdom|\buk\b|england|scotland|wales|london|manchester|birmingham"):
        return
    found = {}
    for query in target.board_queries(("apprentice",)):
        url = "https://www.jobs.nhs.uk/api/v1/search_xml?limit=100&sort=publicationDateDesc&keyword="
        body = fetch(url + quote(query), accept="application/xml", timeout=60)
        found.update({j.findtext("url"): j for j in xml(body).iter("vacancyDetails")})
    new = 0
    for url, j in found.items():
        where = " / ".join(filter(None, (p.text for p in j.iterfind("locations/location"))))
        new += _offer(
            db,
            "NHS Jobs",
            url,
            j.findtext("employer"),
            j.findtext("title"),
            f"{where}, United Kingdom",
            j.findtext("type") or "",
            f"{j.findtext('salary') or ''} {j.findtext('description') or ''}",
            _local_time(j.findtext("postDate"), "Europe/London"),
            False,
        )
    db.commit()
    log(f"NHS Jobs (UK): {new} new")


def fresh(db, log):
    """The feeds that are updated hourly."""
    for source in (weworkremotely, arbeitnow, jobtech, nhs):
        try:
            source(db, log)
        except Exception as e:  # one broken feed must not stop the others
            log(f"{source.__name__}: FAILED {e}")


# ---------- job alerts that arrive in your Gmail ----------

# Sender, platform, and how to turn a tracking link into the plain job address.
ALERTS = [
    (
        "linkedin.com",
        "LinkedIn",
        r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?\"]*-)?(\d+)",
        "https://www.linkedin.com/jobs/view/{}",
    ),
    ("indeed.com", "Indeed", r"indeed\.com/[^\"\s]*?\bjk=([0-9a-f]{16})", "https://www.indeed.com/viewjob?jk={}"),
    ("naukri.com", "Naukri", r"naukri\.com/job-listings-([\w-]+)", "https://www.naukri.com/job-listings-{}"),
    ("wellfound.com", "Wellfound", r"wellfound\.com/jobs/(\d+[\w-]*)", "https://wellfound.com/jobs/{}"),
]


def parse_alert(page, pattern, address):
    """Yield (url, title, company, location) for each job linked in an alert email."""
    found = {}
    for m in re.finditer(r"<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>(.{0,1500})", page, re.S | re.I):
        hit = re.search(pattern, unescape(m.group(1)))
        clean = lambda h: [t for t in (re.sub(r"\s+", " ", unescape(x)).strip() for x in re.split(r"<[^>]+>", h)) if t]
        title = clean(m.group(2))
        if not hit or not title or len(title[0]) < 4 or re.match(r"(view|see|apply|jobs? )", title[0], re.I):
            continue
        after = clean(re.split(r"<a\b", m.group(3))[0])
        rest = title[1:] + after
        company, _, place = (rest[0] if rest else "").partition(" · ")
        found.setdefault(address.format(hit.group(1)), (title[0], company, place or (rest[1] if len(rest) > 1 else "")))
    for url, (title, company, place) in found.items():
        yield url, title, company, place


def alerts(db, log):
    """Read job-alert emails (read-only, only from the senders above)."""
    outreach.load_env()
    if not (os.environ.get("GMAIL_ADDRESS") and os.environ.get("GMAIL_APP_PASSWORD")):
        return  # Gmail is optional
    user, password = outreach.credentials()
    since = (date.today() - timedelta(days=2)).strftime("%d-%b-%Y")
    new = mails = 0
    with imaplib.IMAP4_SSL("imap.gmail.com", timeout=30) as inbox:
        inbox.login(user, password)
        if inbox.select('"[Gmail]/All Mail"', readonly=True)[0] != "OK":
            inbox.select("INBOX", readonly=True)
        for sender, platform, pattern, address in ALERTS:
            _, ids = inbox.search(None, "SINCE", since, "FROM", f'"{sender}"')
            for i in ids[0].split()[-20:]:
                message = email.message_from_bytes(
                    inbox.fetch(i, "(BODY.PEEK[])")[1][0][1], policy=email.policy.default
                )
                # Anyone can fake the From name, so use the real domain and Gmail's own check.
                real = email.utils.parseaddr(str(message["From"]))[1].lower().rpartition("@")[2]
                if not (real == sender or real.endswith("." + sender)) or "dmarc=pass" not in str(
                    message["Authentication-Results"]
                ):
                    continue
                body = message.get_body(("html",))
                mails += bool(body)
                for url, title, company, place in parse_alert(body.get_content(), pattern, address) if body else ():
                    reach = boards.reach(title, place)
                    if keep(title) and target.type_ok(title) and reach:
                        new += store(
                            db, platform, url, company, title, place, title, reach=reach, extra=["From an email alert"]
                        )
    db.commit()
    log(f"Email alerts: {mails} read, {new} new openings")
