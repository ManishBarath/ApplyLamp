"""Optional candidate-defined eligibility rules, evaluated again before applying."""

import json
import re
from functools import lru_cache
from pathlib import Path

from jobhunter import places
from jobhunter.paths import ROOT

PROFILE = ROOT / "profile.json"


@lru_cache(maxsize=1)
def _read(version):
    return json.loads(PROFILE.read_text()).get("search_preferences", {})


def current():
    return _read(PROFILE.stat().st_mtime_ns) if PROFILE.exists() else {}


def goal():
    return json.loads(PROFILE.read_text()).get("goal", "") if PROFILE.exists() else ""


def home():
    """Your country: home_country, or the first one you may work in. Empty when neither is set."""
    named = current().get("home_country")
    if named or not PROFILE.exists():
        return named or ""
    return next(iter(json.loads(PROFILE.read_text()).get("authorized_countries") or []), "")


def own_places():
    """Words for where you live and want to work. A letter may use them although the resume does not."""
    if not PROFILE.exists():
        return set()
    profile, prefs = json.loads(PROFILE.read_text()), current()
    names = [profile.get("location"), home(), *(prefs.get("cities") or []), *(prefs.get("remote_regions") or [])]
    return set(re.findall(r"\w+", " ".join(filter(None, names)).lower())) | (
        {"indian"} if places.country(home()) == "india" else set()
    )


def currency(prefs=None):
    prefs = current() if prefs is None else prefs
    if prefs.get("currency") in places.CURRENCIES:
        return prefs["currency"]
    return "INR" if "minimum_monthly_inr" in prefs else places.paid_in(home())


def place_minimum(job, minimums):
    """The lowest minimum among the places this job can be done from, or 0."""
    place = job.get("location", "").casefold()
    remote = job.get("reach") == "remote" or re.search(r"\bremote\b|work from home", place)
    return min(
        (
            amount
            for name, amount in minimums.items()
            if (remote if name.casefold() == "remote" else name.casefold() in place)
        ),
        default=0,
    )


def evaluate(job, prefs):
    title = job.get("title", "").casefold()
    place = job.get("location", "").casefold()
    evidence = []
    if any(term.casefold() in title for term in prefs.get("exclude_titles", [])):
        return False, ["Excluded title: " + job["title"]]
    if job.get("reach") == "remote" and "remote_regions" in prefs:
        from jobhunter.boards import reach

        if reach(job.get("title", ""), job.get("location", ""), remote=True) not in {"remote", "local"}:
            return False, ["Remote region needs verification: " + job.get("location", "")]
    roles = prefs.get("role_keywords", [])
    if roles and not any(term.casefold() in title for term in roles):
        return False, ["Role outside target"]
    if roles:
        evidence.append("Target role: " + job["title"])
    if job.get("reach") == "local" and "cities" in prefs:
        if not any(city.casefold() in place for city in prefs["cities"]):
            return False, ["Location outside preferred cities"]
        evidence.append("Preferred location: " + job["location"])
    if job.get("reach") == "remote" and prefs.get("remote") is False:
        return False, ["Remote roles excluded"]
    code = currency(prefs)
    sign, offered = places.CURRENCIES[code][0], places.monthly(job.get("pay"), code)
    wanted = place_minimum(job, prefs.get("minimum_by_place", {}))
    if wanted and offered is not None and offered < wanted:
        return False, [f"Below your minimum of {sign}{wanted:,} a month here: {job['pay']}"]
    if wanted and offered is None:
        evidence.append(f"Pay not stated: check it is at least {sign}{wanted:,} a month")
    minimum = prefs.get("minimum_monthly", prefs.get("minimum_monthly_inr", 0))
    if minimum:
        if offered is None:
            return False, ["Monthly pay needs verification"]
        if offered < minimum:
            return False, ["Below minimum pay: " + job["pay"]]
        evidence.append("Advertised pay: " + job["pay"])
    return True, evidence


def save_work(prefs, changes):
    """Profession, job types, level and title words. An empty value removes the key, which restores the default."""
    from jobhunter import target

    before = prefs.get("profession", ""), prefs.get("title_terms", [])
    types, level = changes.get("job_types", prefs.get("job_types", [])), changes.get("level", prefs.get("level", ""))
    job = changes.get("profession", before[0])
    words = changes.get("title_terms", before[1])
    if (
        not isinstance(types, list)
        or any(t not in target.TYPES for t in types)
        or level not in ("", *target.LEVELS)
        or not isinstance(job, str)
        or len(job) > 100
        or not isinstance(words, list)
        or len(words) > 100
        or any(not isinstance(w, str) or len(w) > 100 for w in words)
    ):
        raise ValueError("Check the profession, job types, level and title words.")
    job, words = job.strip(), list(dict.fromkeys(w.strip() for w in words if w.strip()))
    if job and (not words or (job != before[0] and words == before[1])):
        words = target.suggest_terms(job, prefs.get("role_keywords", []), prefs.get("skills", []))
    for key, value in (("profession", job), ("job_types", types), ("level", level), ("title_terms", job and words)):
        if value:
            prefs[key] = value
        else:
            prefs.pop(key, None)


def save(db, changes):
    if not PROFILE.exists():
        raise ValueError("Set up your details in the dashboard first.")
    profile = json.loads(PROFILE.read_text())
    prefs = profile.setdefault("search_preferences", {})
    for key in ("role_keywords", "cities", "skills", "exclude_titles", "remote_regions"):
        values = changes[key]
        if (
            not isinstance(values, list)
            or len(values) > 100
            or any(not isinstance(v, str) or len(v) > 100 for v in values)
        ):
            raise ValueError("Use up to 100 short entries per field.")
        prefs[key] = list(dict.fromkeys(v.strip() for v in values if v.strip()))
    minimum = changes.get("minimum_monthly", 0)
    if type(minimum) is not int or minimum < 0 or type(changes["remote"]) is not bool:
        raise ValueError("Check the pay and remote settings.")
    code = changes.get("currency") or currency(prefs)
    if code not in places.CURRENCIES:
        raise ValueError("Choose a currency from the list.")
    prefs.pop("minimum_monthly_inr", None)
    prefs.update(minimum_monthly=minimum, currency=code, remote=changes["remote"])
    if "home_country" in changes:
        prefs["home_country"] = str(changes["home_country"]).strip()[:60]
    if "minimum_by_place" in changes:
        floors = changes["minimum_by_place"]
        if (
            not isinstance(floors, dict)
            or len(floors) > 30
            or any(
                not name.strip() or len(name) > 100 or type(amount) is not int or amount < 0
                for name, amount in floors.items()
            )
        ):
            raise ValueError("Give each place a name and a whole number.")
        prefs["minimum_by_place"] = {name.strip(): amount for name, amount in floors.items()}
    if "goal" in changes:
        if not isinstance(changes["goal"], str) or len(changes["goal"]) > 1000:
            raise ValueError("Keep the goal under 1,000 characters.")
        profile["goal"] = changes["goal"].strip()
    save_work(prefs, changes)
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile("w", dir=PROFILE.parent, delete=False) as tmp:
        json.dump(profile, tmp, indent=2, ensure_ascii=False)
    Path(tmp.name).replace(PROFILE)
    _read.cache_clear()
