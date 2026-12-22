"""Watch company job boards and careers sites directly. Free: no Firecrawl.

  python -m jobhunter.boards update       download the employer list (about 39,000 boards)
  python -m jobhunter.boards sweep [N]    read the N boards that are due (default 600)
  python -m jobhunter.boards add URL      watch one board or careers site
  python -m jobhunter.boards status

Boards that hire near you are read every 30 minutes, the rest about once a day.
The employer list is the career-ops registry, CC BY 4.0, Santiago Fernández de
Valderrama: https://github.com/career-ops-hq/career-ops/tree/main/employers
"""

import hashlib
import json
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlsplit

from jobhunter import jobs, net, places, portals, preferences, target
from jobhunter.paths import ROOT
from jobhunter.reading import AGENT, Busy, Unchanged, _reading, fetch, get, item, listing, utc

REGISTRY = "https://github.com/career-ops-hq/career-ops"
# Registry folder -> how it is read. "site" boards are crawled through their sitemap.
KINDS = {
    "greenhouse": "greenhouse",
    "lever": "lever",
    "ashby": "ashby",
    "workable": "workable",
    "smartrecruiters": "smartrecruiters",
    "recruitee": "recruitee",
    "workday": "workday",
    "phenom": "site",
    "successfactors": "site",
    **{name: name for name in portals.READ},
}
HOT, WARM, COLD, DEAD = 30 * 60, 3 * 3600, 24 * 3600, 30 * 86400  # seconds between reads
# Services that can be asked often. The watcher reads them: every 3 minutes where jobs matched, every 30 in your country.
FAST = ("greenhouse", "lever", "ashby", "recruitee", "smartrecruiters", "personio", "breezy", "pinpoint", "homerun")
FAST_HOT, FAST_WARM = 3 * 60, 30 * 60
WORKERS = {
    "greenhouse": 6,
    "lever": 3,
    "ashby": 4,
    "workable": 1,
    "smartrecruiters": 3,
    "recruitee": 3,
    "workday": 1,
    "site": 8,
    **dict.fromkeys(portals.READ, 2),
    "personio": 1,
}
SITE_DELAY = 3  # seconds between requests to one careers site
SITE_PAGES = 12  # new job pages read from one careers site per visit

WORLD = re.compile(r"worldwide|anywhere|everywhere|\bglobal", re.I)
REMOTE = re.compile(r"\bremote\b|work from home|\bwfh\b|distributed|home[- ]based", re.I)
NOT_REMOTE = re.compile(r"\b(not|non|no)[- ]+(a )?remote|remote sensing", re.I)


def at_home(location):
    """Is this place in your country or one of your cities? Such boards are read more often."""
    prefs = preferences.current()
    return any(
        re.search(places.pattern(name), location or "", re.I)
        for name in [preferences.home(), *(prefs.get("cities") or [])]
        if name.strip()
    )


def reach(title, location, remote=False):
    """Where the job can be done: 'local', 'remote', 'remote?' (names another country) or ''."""
    where = f"{location} {title}"
    prefs = preferences.current()
    if any(city.casefold() in where.casefold() for city in prefs.get("cities") or [] if city.strip()):
        return "local"
    if not remote and (not REMOTE.search(where) or NOT_REMOTE.search(where)):
        return ""
    regions = prefs.get("remote_regions") or []
    if WORLD.search(where) or any(
        re.search(places.pattern(r), where, re.I) for r in [*regions, preferences.home()] if r.strip()
    ):
        return "remote"
    # "Remote" alone names no country. Anything left over is a place the job is tied to.
    rest = re.sub(r"[^a-z]+", " ", REMOTE.sub(" ", location.lower()))
    rest = re.sub(r"\b(fully|only|friendly|first|or|and|hybrid|work|home|office|flexible|location|any)\b", " ", rest)
    return "remote?" if rest.strip() else "remote"


# ---------- reading ----------


def greenhouse(board):
    base = f"https://boards-api.greenhouse.io/v1/boards/{quote(board)}/jobs"
    for j in listing(base)["jobs"]:

        def more(i=j["id"]):
            return {"text": get(f"{base}/{i}").get("content")}

        yield item(
            j["title"],
            j["absolute_url"],
            (j.get("location") or {}).get("name"),
            detail=more,
            posted=j.get("first_published"),
        )


def lever(board):
    region, _, name = board.rpartition(":")
    host = "api.eu.lever.co" if region == "eu" else "api.lever.co"
    for j in listing(f"https://{host}/v0/postings/{quote(name)}?mode=json"):
        c, r = j.get("categories") or {}, j.get("salaryRange") or {}
        yield item(
            j["text"],
            j["hostedUrl"],
            " / ".join(c.get("allLocations") or [c.get("location") or ""]),
            c.get("commitment"),
            f"{j.get('descriptionPlain') or ''} {j.get('additionalPlain') or ''} "
            + " ".join(f"{x.get('text')} {x.get('content')}" for x in j.get("lists") or []),
            jobs.salary(
                r.get("min"),
                r.get("max"),
                (r.get("currency") or "") + " ",
                (r.get("interval") or "").replace("per-", ""),
            ),
            j.get("workplaceType") == "remote",
            posted=j.get("createdAt"),
        )


def ashby(board):
    for j in listing(f"https://api.ashbyhq.com/posting-api/job-board/{quote(board)}?includeCompensation=true")["jobs"]:
        places = [j.get("location") or ""] + [x.get("location") or "" for x in j.get("secondaryLocations") or []]
        yield item(
            j["title"],
            j["jobUrl"],
            " / ".join(filter(None, places)),
            j.get("employmentType"),
            j.get("descriptionPlain"),
            (j.get("compensation") or {}).get("scrapeableCompensationSalarySummary"),
            j.get("isRemote"),
            posted=j.get("publishedAt"),
        )


def workable(board):
    url = f"https://apply.workable.com/api/v1/widget/accounts/{quote(board)}"
    for j in get(url)["jobs"]:

        def more(code=j["shortcode"]):
            full = [x for x in get(url + "?details=true")["jobs"] if x["shortcode"] == code]
            return {"text": full[0].get("description")} if full else {}

        yield item(
            j["title"],
            j["url"],
            ", ".join(filter(None, (j.get("city"), j.get("country")))),
            j.get("employment_type"),
            remote=j.get("telecommuting"),
            detail=more,
        )


def smartrecruiters(board):
    base, seen = f"https://api.smartrecruiters.com/v1/companies/{quote(board)}/postings", set()
    for query in target.board_queries(("intern", "contract")):
        for j in get(f"{base}?limit=100&q={quote(query)}")["content"]:
            if j["id"] in seen:
                continue
            seen.add(j["id"])
            place = j.get("location") or {}

            def more(i=j["id"]):
                parts = ((get(f"{base}/{i}").get("jobAd") or {}).get("sections") or {}).values()
                return {"text": " ".join((p or {}).get("text") or "" for p in parts if isinstance(p, dict))}

            yield item(
                j["name"],
                f"https://jobs.smartrecruiters.com/{board}/{j['id']}",
                place.get("fullLocation") or place.get("city"),
                (j.get("typeOfEmployment") or {}).get("label"),
                remote=place.get("remote"),
                detail=more,
                posted=j.get("releasedDate"),
            )


def recruitee(board):
    for j in listing(f"https://{board}.recruitee.com/api/offers/")["offers"]:
        yield item(
            j["title"],
            j["careers_url"],
            j.get("location"),
            f"{j.get('employment_type_code') or ''}".replace("_", " "),
            f"{j.get('description') or ''} {j.get('requirements') or ''}",
            remote=j.get("remote"),
            posted=j.get("published_at"),
        )


def workday(board):
    tenant, server, site = board.split("/", 2)
    host = f"https://{tenant}.{server}.myworkdayjobs.com"
    api, seen = f"{host}/wday/cxs/{tenant}/{site}", set()
    for query in target.board_queries(("intern",)):  # by default one search per employer: its internships
        reply = get(f"{api}/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": query})
        for j in reply["jobPostings"]:
            path = j.get("externalPath")
            if not path or path in seen:
                continue
            seen.add(path)

            def more(p=path):
                info = get(api + p)["jobPostingInfo"]
                return {
                    "text": info.get("jobDescription"),
                    "kind": info.get("timeType"),
                    "location": " / ".join([info.get("location") or "", *(info.get("additionalLocations") or [])]),
                }

            # "3 Locations" hides the cities; the path holds the first one.
            yield item(
                j.get("title"),
                f"{host}/{site}{path}",
                f"{j.get('locationsText') or ''} {path.split('/')[2] if path.count('/') > 2 else ''}",
                remote=REMOTE.search(j.get("remoteType") or ""),
                detail=more,
            )
        if not query and (reply.get("total") or 0) <= 20:
            break  # the first page held everything


JOB_PAGE = re.compile(r"/(jobs?|careers?|positions?|openings?|vacanc\w+|opportunit\w+)/[^?#]*\w{4}", re.I)
SLUG = re.compile(r"intern(ship)?s?([^a-z]|$)|trainee|apprentice|contract(or)?([^a-z]|$)|freelance|part-?time", re.I)


def likely(url):
    """Does the address of a job page suggest a job type or title that you want?"""
    if not (target.job_types() or target.profession()):
        return bool(SLUG.search(url))
    words = re.sub(r"[-_+/]|%20", " ", urlsplit(url).path)
    wants_full_time = "full-time" in target.job_types()
    return target.type_ok(words) and (not wants_full_time or target.role(words))


def posting(page):
    """Return the JobPosting data that a page publishes for search engines, or None."""
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack += node
            elif isinstance(node, dict):
                if "JobPosting" in str(node.get("@type")):
                    return node
                stack += [v for v in node.values() if isinstance(v, (dict, list))]
    if "JobPosting" not in page:
        return None

    def prop(name):
        m = re.search(
            rf'itemprop="{name}"(?:[^>]*content="([^"]*)"[^>]*>|[^>]*>(.*?)</(?:span|h1|h2|div|p)>)', page, re.S
        )
        return unescape(re.sub(r"<[^>]+>", " ", m.group(1) or m.group(2) or "")).strip() if m else ""

    m = re.search(r'itemprop="description"[^>]*>(.*)', page, re.S)
    return {
        "title": prop("title"),
        "description": m.group(1)[:20000] if m else "",
        "jobLocation": {"address": prop("jobLocation") or prop("addressLocality") or prop("streetAddress")},
    }


def place_of(data):
    places = data.get("jobLocation") or []
    names = []
    for p in places if isinstance(places, list) else [places]:
        address = p.get("address") if isinstance(p, dict) else p
        if isinstance(address, dict):
            address = ", ".join(
                str(address.get(k))
                for k in ("addressLocality", "addressRegion", "addressCountry")
                if address.get(k) and not isinstance(address.get(k), dict)
            )
        names.append(str(address or ""))
    return " / ".join(filter(None, names))


def site(host, known=frozenset()):
    """Read a careers site politely: robots.txt, then its sitemaps, then only new job pages."""
    root = f"https://{host}"
    robots = urllib.robotparser.RobotFileParser()
    try:
        robots.parse(fetch(root + "/robots.txt", accept="text/plain").decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError:
        robots.parse([])  # no robots.txt: no rules
    delay = max(SITE_DELAY, robots.crawl_delay(AGENT) or 0)
    if delay > 60:
        raise Busy(f"{host} asks for {delay}s between requests")

    def page(url):
        if not robots.can_fetch(AGENT, url):
            return ""
        time.sleep(delay)
        return fetch(url, accept="text/html,application/xml").decode("utf-8", "replace")

    maps = robots.site_maps() or [root + "/sitemap.xml"]
    # The same jobs repeat per language. English, or the first one, is enough.
    maps = ([m for m in maps if re.search(r"/(en|us|in|global)[/_-]", m)] or maps)[:2]
    urls, left = [], 6
    while maps and left:
        left -= 1
        text = page(maps.pop(0))
        locs = [unescape(u) for u in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", text)]
        if "<sitemapindex" in text:
            maps += [u for u in locs if urlsplit(u).netloc == host][:4]
        else:
            urls += locs
    # Most sites put the job title in the address, so others are skipped without a request.
    wanted = [u for u in dict.fromkeys(urls) if urlsplit(u).netloc == host and JOB_PAGE.search(u) and likely(u)]
    for url in [u for u in wanted if u in known]:
        yield item("", url)  # still open
    for url in [u for u in wanted if u not in known][:SITE_PAGES]:
        data = posting(page(url))
        if data:
            yield item(
                unescape(str(data.get("title") or "")),
                url,
                place_of(data),
                str(data.get("employmentType") or ""),
                str(data.get("description") or ""),
                remote=data.get("jobLocationType") == "TELECOMMUTE",
            )


READ = {
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "workable": workable,
    "smartrecruiters": smartrecruiters,
    "recruitee": recruitee,
    "workday": workday,
    "site": site,
    **portals.READ,
}
# A missing job has closed.
COMPLETE = {"greenhouse", "lever", "ashby", "workable", "recruitee", *portals.COMPLETE}


# ---------- the watch list ----------


def prepare(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS watch(kind TEXT, board TEXT, company TEXT, due REAL DEFAULT 0,
        checked REAL, fails INTEGER DEFAULT 0, india INTEGER DEFAULT 0, matches INTEGER DEFAULT 0,
        PRIMARY KEY(kind, board));
      CREATE INDEX IF NOT EXISTS watch_due ON watch(due);
      CREATE TABLE IF NOT EXISTS seen(url TEXT PRIMARY KEY, day TEXT);""")
    if "board" not in {r[1] for r in db.execute("PRAGMA table_info(finds)")}:
        db.execute("ALTER TABLE finds ADD COLUMN board TEXT DEFAULT ''")
    if "reach" not in {r[1] for r in db.execute("PRAGMA table_info(finds)")}:
        db.execute("ALTER TABLE finds ADD COLUMN reach TEXT DEFAULT ''")
    if "etag" not in {r[1] for r in db.execute("PRAGMA table_info(watch)")}:
        db.execute("ALTER TABLE watch ADD COLUMN etag TEXT DEFAULT ''")


def watch(db, kind, board, company, due=0):
    return db.execute(
        "INSERT OR IGNORE INTO watch(kind,board,company,due) VALUES(?,?,?,?)", (kind, board, company, due)
    ).rowcount


def update(db):
    """Load the employer registry. New boards are spread over the next day."""
    prepare(db)
    added, now = 0, time.time()
    with tempfile.TemporaryDirectory() as tmp:
        # A sparse clone downloads the list only, not the whole project.
        for command in (
            ["clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", REGISTRY, tmp],
            ["-C", tmp, "sparse-checkout", "set", "employers/boards"],
        ):
            done = subprocess.run(["git", *command], capture_output=True, text=True, timeout=300)
            if done.returncode:
                raise ValueError(f"Could not download the employer list: {done.stderr.strip()[-200:]}")
        for path in Path(tmp, "employers", "boards").glob("*/*.ndjson"):
            kind = KINDS.get(path.parent.name)
            for line in path.read_text().splitlines() if kind else []:
                row = json.loads(line)
                board = row["board"]
                if row.get("region") == "eu":
                    if kind == "greenhouse":
                        continue  # a separate service
                    board = "eu:" + board
                if kind == "site" and "/" in board:
                    continue
                added += watch(db, kind, board, row["name"], now + random.random() * COLD)
    db.commit()
    prioritize(db)
    return added


def prioritize(db):
    """Workday boards you care about are read first. They are listed in priority_workday.txt."""
    path = ROOT / "priority_workday.txt"
    boards_ = (
        [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]
        if path.exists()
        else []
    )
    for board in boards_:
        watch(db, "workday", board, board.split("/")[0])
    marked = (
        db.execute(
            f"UPDATE watch SET matches=MAX(matches, 50), due=MIN(due, ?) WHERE kind='workday' AND checked IS NULL "
            f"AND board IN ({','.join('?' * len(boards_))})",
            [time.time(), *boards_],
        ).rowcount
        if boards_
        else 0
    )
    db.commit()
    return marked


def parse_url(url):
    """Return (kind, board) for a job board address."""
    for kind, pattern in (
        ("greenhouse", r"greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
        ("lever", r"jobs\.lever\.co/([\w.-]+)"),
        ("ashby", r"jobs\.ashbyhq\.com/([^/?#]+)"),
        ("workable", r"apply\.workable\.com/([\w-]+)"),
        ("smartrecruiters", r"smartrecruiters\.com/([\w-]+)"),
        ("recruitee", r"//([\w-]+)\.recruitee\.com"),
        *portals.URLS,
    ):
        m = re.search(pattern, url)
        if m:
            return kind, m.group(1)
    m = re.search(r"//([\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/[^/]+/sites/([\w-]+)", url)
    if m:
        return "oraclecloud", "/".join(m.groups())
    m = re.search(r"//([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/?#]+)", url)
    if m:
        return "workday", "/".join(m.groups())
    return "site", urlsplit(url if "//" in url else "https://" + url).netloc


# ---------- new boards, found in the links of openings ----------

LINK = re.compile(r"https?://[^\s\"'<>)\]]+")
CHECKS = 10  # new boards tried per run, one request each


def note_links(db, company, *texts):
    """Remember links to boards on services that are read here. company is "" when the link is not its own."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS boardlinks(kind TEXT, board TEXT, company TEXT, tried INTEGER DEFAULT 0, "
        "PRIMARY KEY(kind, board))"
    )
    for url in LINK.findall(unescape(" ".join(t or "" for t in texts))):
        kind, board = parse_url(url)
        if kind != "site" and board.lower() not in ("embed", "v1", "api", "app", "www", "j"):
            db.execute(
                "INSERT OR IGNORE INTO boardlinks(kind,board,company) VALUES(?,?,?)",
                (kind, board, company or board.split("/")[0]),
            )


def has_jobs(kind, board):
    """One request: does this board exist and list anything?"""
    if kind == "workday":
        tenant, server, name = board.split("/", 2)
        api = f"https://{tenant}.{server}.myworkdayjobs.com/wday/cxs/{tenant}/{name}/jobs"
        return bool(get(api, {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""}).get("total"))
    if kind == "smartrecruiters":  # its reader searches for your words, which says nothing about the board
        return bool(get(f"https://api.smartrecruiters.com/v1/companies/{quote(board)}/postings?limit=1")["totalFound"])
    return next(iter(READ[kind](board)), None) is not None


def check_links(db, log=print):
    """Watch the linked boards that are new and answer. Links are collected from saved openings too."""
    prepare(db)
    for company, url, about in db.execute("SELECT company, url, about FROM finds WHERE board=''").fetchall():
        note_links(db, company, url)
        note_links(db, "", about)  # a link inside a description may be another company's
    db.execute(
        "UPDATE boardlinks SET tried=1 WHERE EXISTS(SELECT 1 FROM watch w WHERE w.kind=boardlinks.kind "
        "AND w.board=boardlinks.board COLLATE NOCASE)"
    )
    todo = db.execute("SELECT kind, board, company FROM boardlinks WHERE tried=0 LIMIT ?", (CHECKS,)).fetchall()
    added, refused = 0, set()
    for kind, board, company in todo:
        if kind in refused:
            continue
        try:
            if has_jobs(kind, board):
                added += watch(db, kind, board, company)
        except Busy:
            refused.add(kind)
            continue  # ask again another time
        except urllib.error.HTTPError:
            pass  # no such board
        except OSError:
            continue  # the network, not the board
        except Exception as e:  # not the list that was expected
            log(f"{kind} {board}: {e}")
        db.execute("UPDATE boardlinks SET tried=1 WHERE kind=? AND board=?", (kind, board))
    db.commit()
    if todo:
        log(f"Linked company boards: tried {len(todo)}, {added} added")
    return added


def wanted(j):
    """Cheap test on the title, job type and place, before any description is downloaded."""
    from jobhunter import search

    title = j["title"]
    return bool(
        target.type_ok(f"{title} {j['kind']}")
        and not target.senior(title)
        and target.role(title)
        and not target.gig(title)
        and not target.off_field(title)
        and not search.unusable(title)
        and reach(title, j["location"], j["remote"])
    )


def read(kind, board, known, etag=""):
    """Return (all urls, any job in your country, the matching jobs, the list's version). Runs in a thread."""
    urls, india, found = [], False, []
    _reading.etag, _reading.new = etag, ""
    for j in READ[kind](board, known) if kind == "site" else READ[kind](board):
        urls.append(j["url"])
        india = india or at_home(j["location"])
        if j["url"] in known or not j["title"] or not wanted(j):
            continue
        if j["detail"]:
            more = j["detail"]()
            j["text"] = jobs.job("", "", "", text=more.get("text"))["text"]
            j["location"] = more.get("location") or j["location"]
            j["kind"] = f"{j['kind']} {more.get('kind') or ''}".strip()
            j["posted"] = utc(more.get("posted")) or j["posted"]
        found.append(j)
    return urls, india, found, _reading.new


def rules():
    """Changes with your search rules, so that unchanged boards are read again in full."""
    return hashlib.sha256(json.dumps(preferences.current(), sort_keys=True).encode()).hexdigest()[:8]


def watcher_alive(db):
    db.execute("CREATE TABLE IF NOT EXISTS runs(task TEXT PRIMARY KEY, last REAL, note TEXT)")
    return bool(db.execute("SELECT 1 FROM runs WHERE task='watch' AND last > ?", (time.time() - 900,)).fetchone())


def due_boards(db, limit, fast):
    """The watcher reads likely boards on fast services. The full round reads the rest, or all if no watcher runs."""
    now, due = time.time(), []
    likely = f"(matches>0 OR india=1) AND kind IN ({','.join('?' * len(FAST))})"
    where = f"AND {likely}" if fast else f"AND NOT ({likely})" if watcher_alive(db) else ""
    for kind in READ:
        if fast and kind not in FAST:
            continue
        share = {"site": limit // 10, "workable": limit // 8, "workday": limit // 12}.get(kind, limit // 4)
        due += db.execute(
            f"SELECT kind,board,company,etag FROM watch WHERE kind=? AND due<=? {where} "
            "ORDER BY matches>0 DESC, due LIMIT ?",
            (kind, now, *(FAST if where else ()), share),
        ).fetchall()
    return due if len(due) <= limit else random.sample(due, limit)


def lane(kind, board):
    """Which queue reads a board. Workday's server groups are separate, so four queues run side by side.

    Each group stays in one queue, so no group is asked more often than before."""
    if kind != "workday":
        return kind
    server = board.split("/")[1] if "/" in board else ""
    return f"workday {server if server in ('wd1', 'wd3', 'wd5') else 'other'}"


def next_read(kind, matches, home, fast):
    """Seconds until a board is read again."""
    if fast and kind in FAST and (matches or home):
        return FAST_HOT if matches else FAST_WARM
    if kind == "site":
        return WARM if matches or home else COLD
    return HOT if matches else WARM if home else COLD


def sweep(db, limit=600, log=print, fast=False):
    """Read the boards that are due. Return the number of new matching jobs."""
    from jobhunter import search

    prepare(db)
    now, today = time.time(), jobs.date.today().isoformat()
    due, version = due_boards(db, limit, fast), rules()
    frequent = fast or watcher_alive(db)
    known = {u for (u,) in db.execute("SELECT url FROM finds")} | {u for (u,) in db.execute("SELECT url FROM seen")}
    paused, limits, lock = set(), {}, threading.Lock()

    def one(row):
        kind, board, _, tag = row
        if kind in paused:
            return Busy("paused")
        try:
            old, _, etag = (tag or "").partition(" ")
            return read(kind, board, known, etag if old == version else "")
        except Busy as e:
            if kind != "site" and "403" not in str(e):  # one careers site says nothing about the others
                with lock:
                    limits[kind] = limits.get(kind, 0) + 1
                    if limits[kind] >= 2:  # two refusals: leave that service alone for six hours
                        paused.add(kind)
            return e
        except Exception as e:
            return e

    new, read_ok, errors = 0, 0, {}
    pools = {lane(k, b): ThreadPoolExecutor(WORKERS[k]) for k, b, *_ in due}
    for row, future in [(r, pools[lane(*r[:2])].submit(one, r)) for r in due]:
        kind, board, company, _ = row
        result = future.result()
        if str(result) == "paused":
            db.execute("UPDATE watch SET due=? WHERE kind=? AND board=?", (now + 3600, kind, board))
            continue
        if isinstance(result, Unchanged):
            read_ok += 1
            db.execute("UPDATE finds SET found=? WHERE board=? AND hidden=0", (today, f"{kind}:{board}"))
            matches, home = db.execute(
                "SELECT matches, india FROM watch WHERE kind=? AND board=?", (kind, board)
            ).fetchone()
            db.execute(
                "UPDATE watch SET due=?, checked=?, fails=0 WHERE kind=? AND board=?",
                (now + next_read(kind, matches, home, frequent) * random.uniform(0.9, 1.1), now, kind, board),
            )
            db.commit()
            continue
        if isinstance(result, Exception):
            if not isinstance(result, urllib.error.HTTPError) and not net.online():
                log("Offline: the remaining boards stay due.")
                break
            errors[kind] = errors.get(kind, 0) + 1
            gone = isinstance(result, urllib.error.HTTPError) and result.code in (404, 410, 422)
            # Slowed down: try again in six hours. Gone: monthly. Otherwise: tomorrow.
            wait = 6 * 3600 if "429" in str(result) else DEAD if gone else COLD
            db.execute("UPDATE watch SET due=?, fails=fails+1 WHERE kind=? AND board=?", (now + wait, kind, board))
            continue
        urls, india, found, etag = result
        read_ok += 1
        for j in found:
            text = j["text"]
            db.execute("INSERT OR IGNORE INTO seen VALUES(?,?)", (j["url"], today))
            place = reach(j["title"], j["location"], j["remote"])
            if not place or search.UNPAID.search(f"{j['title']} {text}"):
                continue
            shown = (
                j["location"]
                if place == "local" or REMOTE.search(j["location"])
                else f"Remote, {j['location']}".rstrip(", ")
            )
            score, why = search.match(j["title"], f"{j['kind']} {text}", shown)
            if place == "remote?":
                score, why = min(score, 40), why + ["Remote, but lists another country"]
            search.save(
                db,
                "careers",
                kind.title() if kind != "site" else "Careers site",
                j["url"],
                company,
                j["title"],
                shown,
                score,
                why,
                pay=j["pay"] or search.pay_in(text),
                about=text,
                posted=j["posted"],
            )
            db.execute("UPDATE finds SET board=?, reach=? WHERE url=?", (f"{kind}:{board}", place, j["url"]))
            new += 1
        mine = [u for (u,) in db.execute("SELECT url FROM finds WHERE board=? AND hidden=0", (f"{kind}:{board}",))]
        still = set(urls)
        for url in mine:
            if url in still:
                db.execute("UPDATE finds SET found=? WHERE url=?", (today, url))
            elif kind in COMPLETE:
                db.execute("UPDATE finds SET hidden=2 WHERE url=?", (url,))  # 2 = closed by the employer
        matches = sum(u in still for u in mine)
        wait = next_read(kind, matches, india, frequent)
        db.execute(
            "UPDATE watch SET due=?, checked=?, fails=0, india=?, matches=?, etag=? WHERE kind=? AND board=?",
            (
                now + wait * random.uniform(0.9, 1.1),
                now,
                int(india),
                matches,
                f"{version} {etag}" if etag else "",
                kind,
                board,
            ),
        )
        db.commit()
    for pool in pools.values():
        pool.shutdown(cancel_futures=True)
    db.commit()
    log(
        f"Company boards: read {read_ok} of {len(due)} due, {new} new openings"
        + (f", errors {errors}" if errors else "")
        + (f", slowed down by {sorted(paused)}" if paused else "")
    )
    return new


def main():
    from jobhunter import search

    db = search.connect()
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if cmd == "update":
        print(f"{update(db)} boards added")
    elif cmd == "sweep":
        sweep(db, int(args[0]) if args else 600)
    elif cmd == "add" and args:
        kind, board = parse_url(args[0])
        print(
            "added" if watch(db, kind, board, args[1] if len(args) > 1 else board) else "already watched", kind, board
        )
        db.commit()
    elif cmd == "status":
        for row in db.execute("""SELECT kind, COUNT(*), SUM(checked IS NOT NULL), SUM(india), SUM(matches), SUM(fails>0)
                                 FROM watch GROUP BY kind"""):
            print("{}: {} boards, {} read, {} hire in India, {} open matches, {} failing".format(*row))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
