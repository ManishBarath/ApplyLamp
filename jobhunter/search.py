"""The three search flows. Each one fills the `finds` table with scored results.

python -m jobhunter.search                  run every flow (used by the daily timer)
python -m jobhunter.search boards careers   run some flows
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from urllib.parse import quote, urlsplit

from jobhunter import addons, insights, jobs, llm, outreach, places, preferences, target

FLOWS = ("boards", "careers", "startups")

# Spellings of common skills. Your own list is `skills` under search_preferences in profile.json;
# without one, all of these count.
SKILLS = {
    "Python": r"python",
    "TypeScript": r"typescript",
    "JavaScript": r"javascript",
    "C++": r"c\+\+",
    "C#": r"c#",
    ".NET": r"\.net",
    "Next.js": r"next\.?js",
    "React": r"react",
    "Express/Node": r"express|node\.?js",
    "Remix": r"remix",
    "SQL": r"sql|postgres(ql)?",
    "MongoDB": r"mongo(db)?",
    "Firebase": r"firebase|supabase",
    "AWS": r"aws",
    "LLM/GenAI": r"llms?|gen[- ]?ai|generative ai|agentic|ai agents?",
    "RAG": r"rag",
    "Evals": r"evals?|evaluations",
    "ML": r"machine learning|pytorch|transformers|bert",
    "Linux": r"linux",
}
ENGINEERING = re.compile(
    r"software|full[- ]?stack|back[- ]?end|front[- ]?end|developer|engineer"
    r"|data scien|applied scien|\bai\b|\bml\b|\bsde\b|\bswe\b|machine learning",
    re.I,
)
FLEXIBLE = re.compile(r"\b(contract|contractor|freelance|intern|internship|part[- ]time)\b", re.I)
RESTRICTED = re.compile(
    r"\b(us|u\.s\.|usa|united states|canada|eu|uk)[ -]?(only|based only)"
    r"|must (be )?(based|located|reside|authorized|local)|continental u\.?s"
    r"|local .{0,20}candidate|w2 only|no c2c|security clearance",
    re.I,
)


MONEY = r"(?:[$₹€£]|USD|INR|EUR|GBP|Rs\.?)\s?\d[\d,]*(?:\.\d+)?\s?[kK]?"
PAY = re.compile(
    rf"{MONEY}(?:\s?(?:-|–|to)\s?(?:{MONEY}|\d[\d,]*(?:\.\d+)?\s?[kK]?))?"
    r"(?:\s?(?:/|per|an?)\s?(?:hr|hour|month|mo|year|yr|annum|week|wk)\b)?",
    re.I,
)
PAY_WORDS = re.compile(r"salary|stipend|pay|compensation|rate|ctc|budget|earn", re.I)
UNPAID = re.compile(
    r"\bunpaid\b|\bno stipend\b|without (any )?(stipend|pay)\b"
    r"|stipend\s*:?\s*(none|nil|0)\b|\bvolunteer (role|position|basis)"
    r"|equity[- ]only|commission[- ]only",
    re.I,
)


def pay_in(text):
    """Return a pay range stated in the text, or ''. Funding amounts are ignored."""
    best = ""
    for m in PAY.finditer(text or ""):
        after = text[m.end() : m.end() + 12]
        if re.match(r"\d|\s?(million|billion|mn|bn|m\b|b\b)", after, re.I):
            continue
        found = re.sub(r"\s+", " ", m.group()).strip()
        if re.search(r"(/|per|an?)\s?\w+$", found):
            return found  # has a period, so it is clearly pay
        if not best and PAY_WORDS.search(text[max(0, m.start() - 60) : m.start()]):
            best = found
    return best


def unusable(title):
    """Optional title exclusions configured by the candidate."""
    return any(word.casefold() in title.casefold() for word in preferences.current().get("exclude_titles", []))


def skills_in(text):
    skills = preferences.current().get("skills")
    if skills:
        return [s for s in skills if re.search(rf"(?<![\w.])(?:{SKILLS.get(s) or re.escape(s)})(?![\w+#])", text, re.I)]
    if target.profession():
        return []  # the built-in list is of software skills
    return [name for name, pattern in SKILLS.items() if re.search(rf"(?<![\w.])(?:{pattern})(?![\w+#])", text, re.I)]


def match(title, text="", location=""):
    """Return (0-100, reasons) for a job against the resume."""
    blob = f"{title} {text}"
    found = skills_in(blob)
    score, why = min(len(found), 5) * 8, []
    why.append("Skills: " + ", ".join(found[:6]) if found else "No resume skills seen")
    if target.role(title, ENGINEERING):
        score += 20
    else:
        why.append("Title does not match your work" if target.profession() else "Title is not clearly engineering")
    if target.type_ok(f"{title} {text[:600]}", FLEXIBLE):
        score += 15
        why.append("Job type you want" if target.job_types() else "Contract/intern")
    where = f"{location} {title} {text[:1500]}"
    from jobhunter.boards import reach

    local_match = reach(title, location) in {"local", "remote"}
    if local_match or re.search(r"hires? (remotely )?(in )?(everywhere|worldwide)", where, re.I):
        score += 25
        why.append("Open to your location")
    elif re.search(r"\bremote\b", where, re.I):
        score += 10
        why.append("Remote, check country rules")
    else:
        why.append("May be on-site")
    if target.senior(title):
        score -= 30
        why.append("Senior title")
    years = re.search(r"\b([3-9]|1\d)\+?\s*(?:-\s*\d+\s*)?years", text, re.I)
    if years and int(years.group(1)) >= target.YEARS_TOO_MANY[target.level()]:
        score -= 20
        why.append(f"Asks {years.group(1)}+ years")
    if RESTRICTED.search(where):
        score = min(score, 25)
        why.append("Location restricted")
    return max(0, min(score, 100)), why


def connect():
    db = outreach.connect()
    db.execute("""CREATE TABLE IF NOT EXISTS finds(url TEXT PRIMARY KEY, flow TEXT, platform TEXT,
        company TEXT, key TEXT, title TEXT, location TEXT, score INTEGER, why TEXT, website TEXT,
        email TEXT, team INTEGER, batch TEXT, found TEXT, hidden INTEGER DEFAULT 0)""")
    if "pay" not in {r[1] for r in db.execute("PRAGMA table_info(finds)")}:
        db.execute("ALTER TABLE finds ADD COLUMN pay TEXT DEFAULT ''")
    have = {r[1] for r in db.execute("PRAGMA table_info(finds)")}
    for column, kind in (
        ("about", "TEXT DEFAULT ''"),
        ("ai", "INTEGER"),
        ("ai_why", "TEXT"),
        ("first_seen", "TEXT"),
        ("posted", "TEXT DEFAULT ''"),  # UTC, when the employer published it
        ("spotted", "TEXT"),  # UTC, when it was first read here
    ):
        if column not in have:
            db.execute(f"ALTER TABLE finds ADD COLUMN {column} {kind}")
    # Which job-board system each company uses ('' = none found). Rechecked every 14 days.
    db.execute("""CREATE TABLE IF NOT EXISTS ats(key TEXT PRIMARY KEY, company TEXT, kind TEXT,
        slug TEXT, checked TEXT)""")
    from jobhunter import boards

    boards.prepare(db)
    return db


def parallel(fn, items, workers=8):
    """Run fn on each item concurrently. Yield (item, result or exception) in order."""

    def safe(item):
        try:
            return fn(item)
        except Exception as e:  # one failing source must not stop the rest
            return e

    with ThreadPoolExecutor(workers) as pool:
        yield from zip(items, pool.map(safe, items))


def rested(db, task, hours):
    """True, and noted, when `task` last ran at least `hours` ago. For services that ask to be read rarely."""
    db.execute("CREATE TABLE IF NOT EXISTS runs(task TEXT PRIMARY KEY, last REAL, note TEXT)")
    if db.execute("SELECT 1 FROM runs WHERE task=? AND last > ?", (task, time.time() - hours * 3600)).fetchone():
        return False
    db.execute("INSERT OR REPLACE INTO runs VALUES(?,?,'')", (task, time.time()))
    return True


def duplicate(db, flow, platform, url, company, title):
    """The same opening from two sources: keep the employer's own. True when this copy should be left out."""
    same = (jobs.norm(company), title.strip(), url)
    if not same[0]:
        return False
    where = "key=? AND title=? COLLATE NOCASE AND url!=?"
    if flow == "careers":
        db.execute(f"UPDATE finds SET hidden=3 WHERE flow='boards' AND hidden=0 AND {where}", same)  # 3 = duplicate
        return False
    return flow == "boards" and bool(
        db.execute(f"SELECT 1 FROM finds WHERE {where} AND platform!=?", (*same, platform)).fetchone()
    )


def save(
    db,
    flow,
    platform,
    url,
    company,
    title,
    location="",
    score=0,
    why=(),
    website="",
    email="",
    team=0,
    batch="",
    pay="",
    about="",
    posted="",
):
    """Insert or refresh a result. Hidden results stay hidden."""
    if not re.match(r"https?://[^\s/]", str(url or "")):
        return  # postings are untrusted: no file: or javascript: address gets in
    if duplicate(db, flow, platform, url, company, title):
        return
    db.execute(
        """INSERT INTO finds(url,flow,platform,company,key,title,location,score,why,website,
                    email,team,batch,found,pay,about,first_seen,posted,spotted)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'))
                  ON CONFLICT(url) DO UPDATE SET score=excluded.score, why=excluded.why, pay=excluded.pay,
                    title=excluded.title, location=excluded.location, found=excluded.found, about=excluded.about""",
        (
            url,
            flow,
            platform,
            company,
            jobs.norm(company),
            title,
            location,
            score,
            json.dumps(list(why)),
            website,
            email,
            team or 0,
            batch,
            date.today().isoformat(),
            pay,
            (about or "")[:4000],
            date.today().isoformat(),
            posted,
        ),
    )


def firecrawl(endpoint, payload):
    outreach.load_env()
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key:
        raise ValueError("Add FIRECRAWL_API_KEY to .env")
    req = urllib.request.Request(
        f"https://api.firecrawl.dev/v2/{endpoint}",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "job-finder/0.1"},
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)["data"]


# ---------- flow 1: job boards ----------


def web_searches():
    """Search-engine queries for sites that are not read directly, and the address of a single posting."""
    near = preferences.home()
    searches = {
        "LinkedIn": (
            [
                "site:linkedin.com/jobs/view remote contract software engineer",
                f"site:linkedin.com/jobs/view software developer intern remote {near}".strip(),
            ],
            r"linkedin\.com/jobs/view/",
        ),
        "Indeed": (
            [
                "site:indeed.com/viewjob remote contract software developer",
                f"site:indeed.com/viewjob software developer intern remote {near}".strip(),
            ],
            r"indeed\.com/viewjob",
        ),
        "Wellfound": (
            [
                "site:wellfound.com/jobs remote contract software engineer",
                "site:wellfound.com/jobs software engineer intern remote everywhere",
            ],
            r"wellfound\.com/jobs/\d+",
        ),
    }
    if not (target.profession() or target.job_types()):
        return searches
    what = target.profession() or "software developer"
    kinds = " OR ".join(f'"{target.TYPES[t][1] or "full time"}"' for t in target.job_types() or target.DEFAULT_TYPES)
    sites = {"LinkedIn": "linkedin.com/jobs/view", "Indeed": "indeed.com/viewjob", "Wellfound": "wellfound.com/jobs"}
    return {
        name: ([f"site:{sites[name]} remote {what} {kinds}", f"site:{sites[name]} {what} {kinds} {near}".strip()], page)
        for name, (_, page) in searches.items()
    }


def split_title(platform, title):
    """Return (role, company). Company is '' when the listing does not name it."""
    title = re.sub(r"\s*[|\-–]\s*(LinkedIn|Indeed|Wellfound|Internshala|Jobs)\b.*$", "", title).strip()
    m = re.match(r"(.+?) hiring (.+?)(?: in .+)?$", title)
    if platform == "LinkedIn" and m:
        return m.group(2), m.group(1)
    m = re.match(r"(.+) at ([^•|]+)", title)
    if m and platform != "Indeed":
        return m.group(1).strip(), m.group(2).strip(" .…")
    return title, ""


def credits_left():
    outreach.load_env()
    req = urllib.request.Request(
        "https://api.firecrawl.dev/v2/team/credit-usage",
        headers={"Authorization": f"Bearer {os.environ['FIRECRAWL_API_KEY']}", "User-Agent": "job-finder/0.1"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["data"]["remainingCredits"]


def search_boards(db, log):
    from jobhunter import feeds

    feeds.fresh(db, log)
    search_feeds(db, log)
    search_web(db, log)


def search_web(db, log, reserve=0):
    """LinkedIn, Indeed and Wellfound through Firecrawl: about 24 credits per run. The only paid-quota step."""
    outreach.load_env()
    if not os.environ.get("FIRECRAWL_API_KEY"):
        return log("Web search skipped: no FIRECRAWL_API_KEY in .env")
    left = credits_left()
    if left < max(reserve, 30):
        return log(f"Web search skipped: {left} Firecrawl credits left this month")
    tasks = [(platform, query, pattern) for platform, (queries, pattern) in web_searches().items() for query in queries]
    counts = {platform: 0 for platform, _, _ in tasks}
    failed = {}
    hits = parallel(
        lambda t: firecrawl("search", {"query": t[1], "limit": 20, "tbs": "qdr:m"}), tasks, workers=2
    )  # Firecrawl allows 2 at a time on this plan
    for (platform, _, pattern), result in hits:
        if isinstance(result, Exception):
            failed[platform] = result
            continue
        for hit in result.get("web", []):
            url, text = hit["url"], hit.get("description") or ""
            if not re.search(pattern, url):
                continue
            role, company = split_title(platform, hit.get("title") or "")
            if unusable(role) or UNPAID.search(f"{role} {text}") or not target.broad(role):
                continue
            score, why = match(role, text)
            save(db, "boards", platform, url, company, role, "", score, why, pay=pay_in(text), about=text)
            counts[platform] += 1
    db.commit()
    for platform, n in counts.items():
        log(
            f"{platform}: {n} listings" + (f" (some searches FAILED: {failed[platform]})" if platform in failed else "")
        )


def search_feeds(db, log):
    """Sources that cost nothing."""
    from jobhunter import feeds

    sources = {
        "Jobicy": feeds.jobicy,
        **{name: module.search for name, module in addons.loaded().items() if hasattr(module, "search")},
    }
    for name, source in sources.items():
        try:
            source(db, log)
        except Exception as e:
            log(f"{name}: FAILED {e}")
    try:
        log(f"Himalayas: {search_himalayas(db)} listings you can take")
    except Exception as e:
        log(f"Himalayas: FAILED {e}")
    others = [("RemoteOK", jobs.remoteok)]
    if rested(db, "remotive", 6):  # Remotive asks for four reads a day at most
        others.append(("Remotive", jobs.remotive))
    for (platform, _), result in parallel(lambda f: list(f[1]()), others):
        log(
            f"{platform}: FAILED {result}"
            if isinstance(result, Exception)
            else f"{platform}: {_from_feed(db, 'boards', platform, result)} listings"
        )


HIMALAYAS_QUERIES = [
    "software engineer",
    "full stack developer",
    "python developer",
    "ai engineer",
    "backend developer",
    "frontend developer",
]
SENIORITY_OK = {
    "entry": {"Entry-level", "Mid-level"},
    "mid": {"Entry-level", "Mid-level"},
    "senior": {"Mid-level", "Senior", "Manager"},
}
HIMALAYAS_TYPES = {"contract": "Contractor", "internship": "Intern", "part-time": "Part Time", "full-time": "Full Time"}


def search_himalayas(db):
    """Himalayas lists the countries each remote job accepts, so filter on yours exactly."""
    home = places.country(preferences.home())
    mine = [target.profession(), *(preferences.current().get("role_keywords") or [])[:5]]
    queries = mine if target.profession() else HIMALAYAS_QUERIES
    kinds = [HIMALAYAS_TYPES[t] for t in target.job_types() or target.DEFAULT_TYPES]
    tasks = [(q, kind, page) for q in queries for kind in kinds for page in (1, 2)]
    seniority = SENIORITY_OK[target.level()]
    url = "https://himalayas.app/jobs/api/search?q={}&employment_type={}&page={}"
    count, now = 0, time.time()
    for _, result in parallel(lambda t: jobs.get(url.format(quote(t[0]), quote(t[1]), t[2]))["jobs"], tasks, 4):
        for j in [] if isinstance(result, Exception) else result:
            countries = j.get("locationRestrictions") or []
            if countries and home not in map(places.country, countries):
                continue
            if (
                (j.get("expiryDate") or now + 1) < now
                or not set(j.get("seniority") or []) & seniority
                or not target.role(j["title"], ENGINEERING)
                or target.senior(j["title"])
                or unusable(j["title"])
            ):
                continue
            place = "Worldwide" if not countries else f"{preferences.home()} + {len(countries) - 1} more"
            text = jobs.job("", "", "", text=j.get("description")).get("text")
            score, why = match(j["title"], f"{j['employmentType']} {text}", place)
            if UNPAID.search(text):
                continue
            pay = jobs.salary(
                j.get("minSalary"), j.get("maxSalary"), (j.get("currency") or "") + " ", j.get("salaryPeriod") or "year"
            )
            save(
                db,
                "boards",
                "Himalayas",
                j["guid"],
                j["companyName"],
                j["title"],
                place,
                score,
                why,
                pay=pay,
                about=text,
            )
            count += 1
    db.commit()
    return count


def _from_feed(db, flow, platform, postings, company_name=None):
    count = 0
    for j in postings:
        title = j["title"]
        if (
            unusable(title)
            or UNPAID.search(f"{title} {j['text']}")
            or not target.role(title, ENGINEERING)
            or target.senior(title)
            or not target.type_ok(f"{title} {j['kind']}", FLEXIBLE)
        ):
            continue
        score, why = match(title, f"{j['kind']} {j['text']}", j["location"])
        save(
            db,
            flow,
            platform,
            j["url"],
            company_name or j["company"],
            title,
            j["location"],
            score,
            why,
            pay=j.get("pay") or pay_in(j["text"]),
            about=j["text"],
        )
        count += 1
    db.commit()
    return count


# ---------- flow 2: company career portals ----------


def search_careers(db, log):
    """Read the company boards that are due. See boards.py for the schedule."""
    from jobhunter import boards

    discover(db, log)
    for kind, slug, company in db.execute("SELECT kind, slug, company FROM ats WHERE kind != ''").fetchall():
        boards.watch(db, kind, slug, company)
    if not db.execute("SELECT 1 FROM watch LIMIT 1 OFFSET 1000").fetchone():
        log(f"Employer list: {boards.update(db)} boards added")
    db.commit()
    return boards.sweep(db, log=log)


def slugs_for(company, url, website):
    """Likely board names: the YC page slug, the company name, the website name."""
    names = [jobs.norm(company), re.sub(r"[^a-z0-9-]", "", company.lower().replace(" ", "-"))]
    if "ycombinator.com/companies/" in url:
        names.insert(0, url.rstrip("/").rsplit("/", 1)[-1])
    host = urlsplit(website or "").netloc.removeprefix("www.")
    if host:
        names.append(host.split(".")[0])
    return list(dict.fromkeys(n for n in names if n))


def probe(names):
    """Return (kind, slug) of the first public job board found, or ('', '')."""
    urls = {
        "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}",
        "lever": "https://api.lever.co/v0/postings/{}?limit=1",
        "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
    }
    for name in names:
        for kind, url in urls.items():
            try:
                jobs.get(url.format(name))
                return kind, name
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise  # rate limited or down: do not cache a wrong "none"
    return "", ""


def discover(db, log):
    """Find the public job board of each startup in the outreach flow."""
    stale = (date.today() - timedelta(days=14)).isoformat()
    todo = db.execute(
        """SELECT f.key, f.company, f.url, f.website FROM finds f
        LEFT JOIN ats a ON a.key=f.key WHERE f.flow='startups' AND f.key != ''
        AND (a.key IS NULL OR a.checked < ?) GROUP BY f.key""",
        (stale,),
    ).fetchall()
    found = 0
    for (key, company, _url, _website), result in parallel(lambda r: probe(slugs_for(*r[1:])), todo, 12):
        if isinstance(result, Exception):
            continue
        db.execute(
            "INSERT OR REPLACE INTO ats VALUES(?,?,?,?,?)",
            (key, company, result[0], result[1], date.today().isoformat()),
        )
        found += bool(result[0])
    db.commit()
    if todo:
        log(f"Checked {len(todo)} startups for a public job board: {found} found")
    return found


# ---------- flow 3: startups to cold email ----------


def startup_score(c):
    text = " ".join([c.get("one_liner") or "", c.get("long_description") or "", *c.get("tags", [])])
    found = skills_in(text)
    score, why = min(len(found), 3) * 8, []
    if found:
        why.append("Overlap: " + ", ".join(found[:4]))
    if not target.profession() and re.search(r"\bai\b|developer tools|llm|infrastructure|saas", text, re.I):
        score += 16
        why.append("AI / dev tools")
    regions, near = " ".join(c.get("regions", [])), preferences.home()
    if near and re.search(places.pattern(near), regions, re.I):
        score += 28
        why.append(f"Operates in {near}")
    elif re.search(r"fully remote", regions, re.I):
        score += 24
        why.append("Fully remote")
    elif re.search(r"remote", regions, re.I):
        score += 14
        why.append("Some remote")
    year = int((re.search(r"20\d\d", c.get("batch") or "") or [0])[0])
    if year >= 2025:
        score += 20
        why.append(f"Recently funded (YC {c['batch']})")
    elif (c.get("team_size") or 0) >= 50:
        score += 12
        why.append(f"Established ({c['team_size']} people)")
    return min(score, 100), why


def search_startups(db, log):
    if not target.software():  # Y Combinator and Hacker News hire for software
        return log("Startup sources are skipped: they hire for software work.")
    try:
        companies = jobs.get("https://yc-oss.github.io/api/companies/hiring.json")
        scored = sorted(
            ((startup_score(c), c) for c in companies if c.get("status") == "Active" and c.get("website")),
            key=lambda x: x[0][0],
            reverse=True,
        )
        recent = [x for x in scored if (x[1].get("batch") or "")[-4:] >= "2025"][:100]
        big = [x for x in scored if (x[1].get("team_size") or 0) >= 50][:60]
        for (score, why), c in recent + big:
            save(
                db,
                "startups",
                "Y Combinator",
                c["url"],
                c["name"],
                c.get("one_liner") or "",
                c.get("all_locations") or "",
                score,
                why,
                c["website"],
                "",
                c.get("team_size"),
                c.get("batch") or "",
                about=c.get("long_description") or c.get("one_liner") or "",
            )
        db.commit()
        log(f"Y Combinator: {len(recent)} recently funded, {len(big)} established")
    except Exception as e:
        log(f"Y Combinator: FAILED {e}")
    try:
        # Hacker News posts that publish an application email.
        with __import__("contextlib").redirect_stdout(None):
            outreach.leads(db)
        new = [
            r
            for r in db.execute("""SELECT company,email,role,source FROM leads
            WHERE source LIKE 'http%news.ycombinator%'""").fetchall()
            if not db.execute("SELECT 1 FROM finds WHERE url=?", (r[3],)).fetchone()
        ]
        items = parallel(lambda r: jobs.get("https://hn.algolia.com/api/v1/items/" + r[3].split("=")[-1]), new)
        for (company, email, role, source), item in items:
            if not isinstance(item, Exception):
                text = jobs.job("", "", "", text=item.get("text"))["text"]
                if UNPAID.search(text):
                    continue
                score, why = match(role, text)
                save(
                    db,
                    "startups",
                    "Hacker News",
                    source,
                    company,
                    role,
                    "",
                    score,
                    why,
                    "",
                    email,
                    pay=pay_in(text),
                    about=text,
                )
        db.commit()
        log(f"Hacker News: {len(new)} new posts with a published email")
    except Exception as e:
        log(f"Hacker News: FAILED {e}")


SEARCH = {"boards": search_boards, "careers": search_careers, "startups": search_startups}


def ai_rank(db, log):
    """Second-pass ranking. Skipped without a key, and a failure never loses search results."""
    if not llm.enabled():
        log("Gemini ranking skipped: no GEMINI_API_KEY in .env")
        return
    try:
        log(f"Gemini: ranked {llm.rank(db)} jobs")
    except Exception as e:
        log(f"Gemini ranking FAILED: {e}")


def find_emails(website):
    """Return addresses the company itself publishes on its own domain. Never guesses."""
    domain = urlsplit(website if "//" in website else "https://" + website).netloc.removeprefix("www.")
    if not domain:
        return []
    found = []
    for path in ("", "/careers", "/contact", "/about"):
        try:
            page = firecrawl(
                "scrape", {"url": f"https://{domain}{path}", "formats": ["markdown"], "onlyMainContent": False}
            )
        except Exception:
            continue
        for email in outreach.EMAIL.findall(page.get("markdown") or ""):
            email = email.lower().rstrip(".")
            if (
                email.split("@")[1].endswith(domain)
                and email not in found
                and not re.match(r"(privacy|security|legal|abuse|dpo|press|support|sales|billing)@", email)
            ):
                found.append(email)
        if any(re.match(r"(jobs|careers|hiring|recruit|talent|founders?|hr)\w*@", e) for e in found):
            break
    hiring = re.compile(r"^(jobs|careers|hiring|recruit|talent|founders?|hr)")
    return sorted(found, key=lambda e: not hiring.match(e))


def main():
    flows = sys.argv[1:] or list(FLOWS)
    db = connect()
    for flow in flows:
        print(f"## {flow} ({date.today()})", flush=True)
        SEARCH[flow](db, lambda m: print(m, flush=True))
    ai_rank(db, lambda m: print(m, flush=True))
    insights.notify(db)


if __name__ == "__main__":
    main()
