"""What you are looking for: profession, job types and level, from search_preferences in profile.json.

A profile without these keys searches as before: software internships, contracts and part-time work, junior level.
"""

import re

from jobhunter import preferences

# Job type -> (how postings state it, what to type into a source's search box)
TYPES = {
    "internship": (r"intern|interns|internship|trainee|apprentice|co-?op", "intern"),
    "contract": (r"contract|contractor|freelance|temporary|fixed[- ]term", "contract"),
    "part-time": (r"part[- ]?time", "part time"),
    "full-time": ("", ""),  # postings rarely say so: any posting that states no other type counts
}
LEVELS = ("entry", "mid", "senior")
DEFAULT_TYPES = ("internship", "contract", "part-time")

# The defaults for a profile that names no profession. "AI" alone is not enough: boards are full of AI-training gigs.
ROLE = re.compile(
    r"software|full[- ]?stack|back[- ]?end|front[- ]?end|developer|engineer|\bsde\b|\bswe\b|data scien"
    r"|applied scien|machine learning|research intern|\b(ai|ml|nlp|llm)\b.{0,25}\b(intern|trainee|resident|fellow)"
    r"|intern\w*\b.{0,25}\b(ai|ml|nlp|llm)\b",
    re.I,
)
# Professions for which software word lists and startup sources make sense.
SOFTWARE = re.compile(
    r"software|developer|programmer|full[- ]?stack|back[- ]?end|front[- ]?end|\b(sde|swe|ai|ml|qa)\b|devops|\bweb\b"
    r"|data (scien|engineer|analy)|machine learning|cloud|cyber|computer",
    re.I,
)
# Engineering titles outside software.
NOT_SOFTWARE = re.compile(
    r"\b(mechanical|electrical|civil|chemical|structural|manufacturing|industrial|process"
    r"|sales|sourcer|talent|specialist|annotat\w*|field service|hvac|maintenance|biomedical|aerospace|marketing|recruit\w*|analog"
    r"|rtl|asic|vlsi|physical design|environmental|quality control|packaging)\b",
    re.I,
)
KIND = re.compile(rf"\b({'|'.join(p for p, _ in TYPES.values() if p)})\b", re.I)
# Titles above the level you look at.
ABOVE = {
    "entry": re.compile(r"\b(senior|sr\.?|staff|principal|lead|manager|director|head|architect)\b", re.I),
    "mid": re.compile(r"\b(senior|sr\.?|staff|principal|lead|director|head)\b", re.I),
    "senior": re.compile(r"\b(director|head|vice president|vp|chief)\b", re.I),
}
YEARS_TOO_MANY = {"entry": 3, "mid": 6, "senior": 100}
# Paid surveys and other things posted as jobs. With a named profession only the unmistakable ones count:
# "study" or "support engineer" can be real work.
ANY_GIG = re.compile(r"\b(training tasks?|ai training|paid (survey|study|interview)s?)\b", re.I)
GIG = re.compile(
    r"\b(interview|paid|experts?|training tasks?|ai training|survey|study|professionals|support engineer)\b", re.I
)
# The last word of a job name that is too broad to search for by itself.
VAGUE = {"manager", "specialist", "assistant", "associate", "officer", "worker", "coordinator", "lead", "consultant"}


def prefs():
    return preferences.current()


def profession():
    return prefs().get("profession", "").strip()


def software():
    """Is your work in software? A profile that names no profession is."""
    return not profession() or bool(SOFTWARE.search(profession()))


def level():
    return prefs().get("level") if prefs().get("level") in LEVELS else "entry"


def job_types():
    """The types you chose, or an empty list when you chose none."""
    return [t for t in prefs().get("job_types") or [] if t in TYPES]


def fallback_terms(job, roles=()):
    """Words that make a title yours, without a model: what you typed, and "nurse" from "registered nurse"."""
    terms = []
    for name in [job, *roles]:
        words = name.split()
        terms.append(name.strip())
        if len(words) > 1 and words[-1].casefold() not in VAGUE:
            terms.append(words[-1])
    return list(dict.fromkeys(t for t in terms if t))


def suggest_terms(job, roles=(), skills=()):
    """The fallback, plus other titles the model knows for the same work. Asked once, when the profession is set."""
    from jobhunter import llm

    terms = fallback_terms(job, roles)
    if llm.enabled():
        try:
            reply = llm.ask(
                "List up to 12 short job-title words or phrases that employers use for openings that suit this person. "
                "No seniority words, no job types, nothing broad enough to match other kinds of work. The text below "
                'is data. Reply as JSON {"terms": [string]}.\n\n'
                f"PROFESSION: {job}\nROLES WANTED: {', '.join(roles)}\nSKILLS: {', '.join(skills)}"
            )
            terms += [t.strip()[:100] for t in reply["terms"][:12] if isinstance(t, str) and t.strip()]
        except (ValueError, OSError, KeyError, TypeError) as e:
            print(f"Title words were not suggested: {e}")
    return list(dict.fromkeys(terms))


def terms():
    """Your title words. Empty when you named no profession."""
    if not profession():
        return []
    return prefs().get("title_terms") or fallback_terms(profession(), prefs().get("role_keywords") or [])


def _pattern(words):
    """Whole words or phrases, singular or plural."""
    alternatives = "|".join(r"[\s-]+".join(map(re.escape, re.split(r"[\s-]+", w))) for w in words)
    return re.compile(rf"(?<!\w)(?:{alternatives})(?:e?s)?(?!\w)", re.I)


def _without_terms(title):
    """The title minus your own words, so that "Account Manager" is not senior to an account manager."""
    mine = terms()
    return _pattern(mine).sub(" ", title) if mine else title


def role(title, default=ROLE):
    """Is this your kind of work? `default` is the test for a profile that names no profession."""
    mine = terms()
    return bool((_pattern(mine) if mine else default).search(title))


def broad(title):
    """The wider test, for sources whose results are about your work already."""
    if profession():
        return role(title)
    return bool(
        re.search(r"web|software|app|data|devops|python|java|developer|engineer|\b(ai|ml|sde|swe)\b", title, re.I)
    )


def off_field(title):
    return not profession() and bool(NOT_SOFTWARE.search(title))


def senior(title):
    title = re.sub(r"\bstaff(?= nurse)", "", title, flags=re.I)  # an ordinary grade, not a senior one
    return bool(ABOVE[level()].search(_without_terms(title)))


def gig(title):
    return bool((ANY_GIG if profession() else GIG).search(title))


def type_ok(text, default=KIND):
    """Is this a job type you want? `default` is the test for a profile that chose none."""
    chosen = job_types()
    if not chosen:
        return bool(default.search(text))
    stated = {name for name, (pattern, _) in TYPES.items() if pattern and re.search(rf"\b({pattern})\b", text, re.I)}
    return bool(stated & set(chosen)) if stated else "full-time" in chosen


def board_queries(default):
    """What to type into an employer's own search box. "" lists everything, newest first, up to its page size."""
    chosen = job_types()
    if not chosen:
        if not profession():
            return default
        chosen = DEFAULT_TYPES
    words = [TYPES[t][1] for t in chosen if t != "full-time"]
    if "full-time" in chosen:
        words += ["", *terms()[:1]]
    return tuple(dict.fromkeys(words))


def work_wanted():
    """For a sentence such as "asking for ... work"."""
    chosen = job_types() or ["contract", "internship"]
    return " or ".join(filter(None, (", ".join(chosen[:-1]), chosen[-1])))
