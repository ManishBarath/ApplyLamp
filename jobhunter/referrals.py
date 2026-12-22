"""Find people at a company to ask for a referral, and track where each request stands.

Uses public search results only. Nothing is ever sent: you copy the note and send it yourself.
"""

import json
import re
from datetime import date

from jobhunter import jobs, places, preferences, search, target
from jobhunter.paths import ROOT

STATUSES = ["to contact", "contacted", "replied", "referred", "declined"]
PER_GROUP = 3
GROUPS = ("alumni", "recruiter", "engineer")
PROFILE_URL = re.compile(r"https?://([a-z]{2,3}\.)?linkedin\.com/in/([^/?#]+)")
RECRUITER = re.compile(r"recruit|talent|hiring|people (team|partner|operations)|\bHR\b", re.I)
ENGINEER = re.compile(r"engineer|developer|\bSDE\b|\bSWE\b|\bMTS\b|member of technical", re.I)
PAST = re.compile(r"\b(ex|former|formerly|previously|past)\b", re.I)


# The address LinkedIn gives to profiles from a country.
NEAR = {
    "india": "in.",
    "united kingdom": "uk.",
    "canada": "ca.",
    "germany": "de.",
    "france": "fr.",
    "australia": "au.",
    "singapore": "sg.",
    "brazil": "br.",
    "netherlands": "nl.",
    "ireland": "ie.",
    "spain": "es.",
    "italy": "it.",
    "poland": "pl.",
    "nigeria": "ng.",
    "kenya": "ke.",
    "south africa": "za.",
    "pakistan": "pk.",
    "philippines": "ph.",
    "uae": "ae.",
}


def profile():
    return json.loads((ROOT / "profile.json").read_text())


def works_at(company, headline, description):
    """True only if the result shows the company as the current employer.

    A mention is not enough: it may be a surname, a tool, another firm or a past job.
    """
    want = jobs.norm(company)
    clean = lambda text: jobs.norm(re.sub(r"[.…!\s]+$", "", text))
    if clean(headline) == want:
        return True
    # In a list such as "API Testing | Postman" the name is a skill, so require "@" or "at".
    for part in re.split(r"[|•·,]| - | – ", headline):
        pieces = re.split(r"@|\bat\b", part)
        if len(pieces) > 1 and not PAST.search(part) and clean(pieces[-1]) == want:
            return True
    name = r"[\s.]*".join(map(re.escape, want))
    month = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w* \d{4}"
    return bool(
        re.search(rf"Experience: {name}\s*(·|$)", description, re.I)
        or re.search(rf"\b{name} {month} - Present", description, re.I)
    )


def parse(company, result, school, own_slug, group):
    """Turn one search result into a person, or None if it does not qualify."""
    url = PROFILE_URL.match(result.get("url", ""))
    if not url or url.group(2).lower() == own_slug:
        return None
    title = re.sub(r"\s*\|\s*LinkedIn\s*$", "", result.get("title", ""))
    name, _, headline = title.partition(" - ")
    description = result.get("description", "")
    if not works_at(company, headline, description):
        return None
    if school and school.lower() in f"{headline} {description}".lower():
        kind = "alumni"
    elif RECRUITER.search(headline):
        kind = "recruiter"
    elif target.role(f"{headline} {description[:120]}", ENGINEER):
        kind = "engineer"
    else:
        return None
    if group == "alumni" and kind != "alumni":
        return None
    return {
        "url": result["url"],
        "name": name.strip(),
        "headline": headline.strip(),
        "kind": kind,
        "near": bool(url.group(1)) and url.group(1) == NEAR.get(places.country(preferences.home())),
    }


def find(company):
    """Search the web and return up to PER_GROUP people of each kind, those in your country first."""
    me = profile()
    school = me.get("school", "")
    own = me.get("linkedin", "").rstrip("/").rsplit("/", 1)[-1].lower()
    near = preferences.home()
    queries = {
        "recruiter": f'site:linkedin.com/in "{company}" technical recruiter {near}',
        "engineer": f'site:linkedin.com/in "{target.profession() or "software engineer"} at {company}" {near}',
    }
    if school:
        queries["alumni"] = f'site:linkedin.com/in "{company}" "{school}"'
    people, errors = {}, []
    run = lambda g: search.firecrawl("search", {"query": queries[g], "limit": 20}).get("web", [])
    for group, results in search.parallel(run, list(queries)):
        if isinstance(results, Exception):
            errors.append(results)
            continue
        for result in results:
            person = parse(company, result, school, own, group)
            if person:
                people.setdefault(person["url"], person)
    if len(errors) == len(queries):
        raise ValueError(f"People search failed: {errors[0]}")
    ordered = sorted(people.values(), key=lambda p: not p["near"])
    return [p for kind in GROUPS for p in [q for q in ordered if q["kind"] == kind][:PER_GROUP]]


def unnamed_role():
    return f"a {target.profession()} role" if target.profession() else "an engineering role"


def messages(person, company, role, job_url):
    """Return (connection note of at most 300 characters, longer message)."""
    me = profile()
    first = (person["name"].split() or ["there"])[0]
    full = f"{me['first_name']} {me['last_name']}"
    short_role = (role or unnamed_role())[:60]
    who = f"an applicant for {short_role}"
    if person["kind"] == "alumni" and me.get("school"):
        who += f" from {me['school']}"
    ask = "Could I send you my resume?" if person["kind"] == "recruiter" else "Would you be open to referring me?"
    note = f"Hi {first}, I'm {me['first_name']}, {who}. I'm applying for {short_role} at {company[:40]}. {ask}"
    longer = (
        f"Hi {first},\n\nThanks for connecting. I'm {who}, and I'm applying for "
        f"{role or unnamed_role()} at {company}."
        + (f"\n{job_url}" if job_url else "")
        + f"\n\n{ask} I can share my resume and a short summary to make it easy.\n\n"
        f"GitHub: {me['github']}\n\nThanks,\n{full}"
    )
    return note[:300], longer


def listing(db, key=None):
    """Saved people with their drafted messages, for one company or all."""
    cur = db.execute(
        """SELECT *, CAST(julianday('now','localtime') - julianday(updated) AS INTEGER) AS age
        FROM contacts WHERE ? IS NULL OR key=? ORDER BY company, kind, name""",
        (key, key),
    )
    names = [c[0] for c in cur.description]
    people = [dict(zip(names, row)) for row in cur]
    for p in people:
        p["note"], p["message"] = messages(p, p["company"], p["role"], p["job_url"])
    return people


def lookup(db, company, role="", job_url="", again=False):
    """People for one company. Search only the first time, or when asked again."""
    key = jobs.norm(company)
    if not key:
        raise ValueError("Enter the company name.")
    if again or not db.execute("SELECT 1 FROM contacts WHERE key=?", (key,)).fetchone():
        for p in find(company):
            db.execute(
                """INSERT OR IGNORE INTO contacts(url,key,company,name,headline,kind,role,
                            job_url,status,updated) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    p["url"],
                    key,
                    company,
                    p["name"],
                    p["headline"],
                    p["kind"],
                    role,
                    job_url,
                    STATUSES[0],
                    date.today().isoformat(),
                ),
            )
    # The latest job you applied for is the one the message should mention.
    if role or job_url:
        db.execute("UPDATE contacts SET role=?, job_url=? WHERE key=? AND status=?", (role, job_url, key, STATUSES[0]))
    db.commit()
    return listing(db, key)


def set_status(db, url, status):
    if status not in STATUSES:
        raise ValueError("Unknown status.")
    db.execute("UPDATE contacts SET status=?, updated=? WHERE url=?", (status, date.today().isoformat(), url))
    db.commit()
