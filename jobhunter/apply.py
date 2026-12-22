"""Read an application form, decide every answer from your facts, fill it in, and send it when that is allowed."""

import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import sync_playwright

from jobhunter import outreach, places, runtime, screening

# (profile key, label pattern). Anything not listed is left for you to answer.
FIELDS = [
    ("first_name", r"^first name"),
    ("last_name", r"^last name"),
    ("full_name", r"^(full )?name\b|^full legal name"),
    ("email", r"^e-?mail"),
    ("phone", r"^phone"),
    ("location", r"^(current )?location"),
    ("linkedin", r"linkedin"),
    ("github", r"github|portfolio|website"),
    ("school", r"^(school|university|college)"),
    ("degree", r"^degree"),
    ("discipline", r"^(discipline|major|field of study)"),
    ("graduation", r"graduation (date|year)|expected graduation|end date year|year of graduation"),
    ("work_authorization", r"authori[sz]ed to work|work authori[sz]ation|legally"),
    ("sponsorship", r"sponsorship|visa"),
    ("start_date", r"start date|when can you start|earliest start"),
    ("notice_period", r"notice period"),
    ("rate", r"(hourly|expected|desired) (rate|salary|compensation)|salary expectation"),
    ("hours", r"^(?:weekly availability|hours per week|how many hours per week can you work)[? ]*$"),
]


def form_url(url, board=""):
    if board.startswith("greenhouse:"):  # the plain form, also for jobs shown on a company's own site
        job_id = re.search(r"gh_jid=(\d+)|/jobs/(\d+)", url)
        if job_id:
            return (
                f"https://job-boards.greenhouse.io/embed/job_app?for={board.split(':', 1)[1]}"
                f"&token={job_id.group(1) or job_id.group(2)}"
            )
    parts = urlsplit(url)
    if board.startswith("recruitee:"):  # also on the employer's own domain
        return urlunsplit(parts._replace(path=parts.path.rstrip("/").removesuffix("/c/new") + "/c/new"))
    if board.startswith(("breezy:", "pinpoint:")):
        end = "/apply" if board.startswith("breezy:") else "/applications/new"
        return urlunsplit(parts._replace(path=parts.path.rstrip("/").removesuffix(end) + end))
    suffixes = {
        "jobs.lever.co": "/apply",
        "jobs.eu.lever.co": "/apply",
        "jobs.ashbyhq.com": "/application",
        "apply.workable.com": "/apply/",
    }
    suffix = suffixes.get(parts.hostname)
    if suffix:
        path = parts.path.rstrip("/").removesuffix(suffix.rstrip("/")) + suffix
        return urlunsplit(parts._replace(path=path))
    return url


# ---------- reading and answering a form without a person ----------

# Finds every control, its question, its choices and whether it is required.
SCAN = r"""() => {
  const text = n => (n ? n.innerText || n.textContent || "" : "").replace(/\s+/g, " ").trim();
  const shown = e => e.type === "file" || !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const question = e => {
    const ids = (e.getAttribute("aria-labelledby") || "").split(" ").map(i => document.getElementById(i)).filter(Boolean);
    const own = ids.map(text).join(" ") || text(e.labels && e.labels[0]) || e.getAttribute("aria-label") || "";
    const box = e.closest("fieldset, .application-question, [class*='fieldEntry'], .field-wrapper, .field");
    const head = box && box.querySelector("legend, .application-label, label, [class*='question-title'], [class*='label']");
    return {own, group: text(head), must: !!(box && box.querySelector("[class*='required'], .required")), box};
  };
  const out = [], groups = {}, boxes = new Set();
  let n = 0;
  for (const e of document.querySelectorAll("input, textarea, select")) {
    const type = e.tagName === "INPUT" ? e.type : e.tagName.toLowerCase();
    if (["hidden", "submit", "button", "image", "reset", "search"].includes(type) || e.disabled) continue;
    if (/captcha/i.test(e.name + e.id) || (!shown(e) && !["radio", "checkbox"].includes(type))) continue;
    if (!["file", "radio", "checkbox"].includes(type) && e.closest("[aria-hidden='true']")) continue;
    const q = question(e), choice = type === "radio" || type === "checkbox";
    // Ashby shows Yes and No as two buttons and keeps a hidden checkbox behind them.
    const pair = type === "checkbox" && e.parentElement ? [...e.parentElement.querySelectorAll(":scope > button[aria-pressed]")] : [];
    e.dataset.jh = ++n;
    // In a box with several controls, the box's "required" mark speaks for the first one only.
    const first = !q.box || !boxes.has(q.box);
    if (q.box) boxes.add(q.box);
    const blank = type === "select" && e.options[0] && !e.options[0].value ? " " + text(e.options[0]) : "";
    const label = type === "file" ? [q.group, q.own, e.id, e.name].join(" ") : choice ? (q.group || q.own)
      : (q.own || (q.group || e.placeholder || "") + (first ? "" : blank || " (part)"));
    const must = e.required || e.getAttribute("aria-required") === "true" || /[*\u2731]/.test(q.own)
      || (first && (q.must || /[*\u2731]/.test(q.group)));
    if (pair.length > 1) {
      out.push({id: n, type: "buttons", label: q.group || q.own, required: must, filled: pair.some(b => b.getAttribute("aria-pressed") === "true"),
        options: pair.map(b => { b.dataset.jh = ++n; return {id: n, text: text(b)}; })});
    } else if (choice) {
      const key = type + ":" + (e.name || label);
      if (!groups[key]) out.push(groups[key] = {id: n, type, label, required: must, options: []});
      groups[key].options.push({id: n, text: q.own || e.value});
      groups[key].required = groups[key].required || must;
    } else {
      out.push({id: n, type: e.getAttribute("role") === "combobox" ? "combobox" : type, label, required: must,
        filled: !!e.value && type !== "select", options: type === "select" ? [...e.options].filter(o => o.value)
          .map(o => ({id: o.value, text: text(o)})) : []});
    }
  }
  return out;
}"""

EXTRA = [  # (profile key, question). Checked before FIELDS.
    ("first_name", r"^preferred first name"),
    ("full_name", r"^(your |legal )?(full )?name\b|preferred name"),
    ("country", r"country (of residence|where you|do you|are you)|^country\b|currently reside|which country"),
    ("city", r"^(current )?city|city and country"),
    ("phone", r"phone|mobile number"),
    ("location", r"where are you (currently )?(based|located)|current location"),
    ("linkedin", r"linkedin"),
    ("github", r"github|portfolio|personal (web)?site|^website|other website"),
    (
        "school",
        r"current (school|university|college)|which (school|university|college)|name of (your )?(school|university|college)",
    ),
]
DEGREES = [
    ("Bachelor", r"b\.? ?(e|tech|sc|s|a|c\.?a)\b|bachelor"),
    ("Master", r"m\.? ?(e|tech|sc|s|c\.?a)\b|master(?!.*business)"),
]
PERSONAL = re.compile(
    r"gender|\brace\b|ethnic|veteran|disabilit|sexual|pronoun|transgender|hispanic|religion|caste|age range", re.I
)
CONSENT = re.compile(
    r"privacy|consent|i agree|i acknowledge|terms|data (processing|protection)|i certify|i confirm|true and (complete|accurate)",
    re.I,
)
DECLINE = re.compile(r"decline|prefer not|do(n't| not) wish|choose not|not to (say|answer|disclose)", re.I)


def authorized(label, sponsor, profile, here=""):
    """Answer a right-to-work question from authorized_countries in the profile, or None if it is not clear-cut.

    `here` is the country the job is in, for questions that name none."""
    mine = {places.country(c) for c in profile.get("authorized_countries") or []}
    asked = places.mentioned(label, mine) or ({here} if here else set())
    if not mine or len(asked) != 1 or (asked == {"european union"} and "european union" not in mine):
        return None  # a right to work in one EU country may or may not cover the question
    allowed = asked <= mine
    return ("No" if allowed else "Yes") if sponsor else ("Yes" if allowed else "No")


def country_of(location):
    """The one country a posting is in, or ''."""
    found = places.mentioned(location)
    return found.pop() if len(found) == 1 else ""


# Where each kind of board keeps its forms. Your details are never typed into another site.
HOSTS = {
    "greenhouse": r"(^|\.)greenhouse\.io$",
    "lever": r"(^|\.)lever\.co$",
    "ashby": r"(^|\.)ashbyhq\.com$",
    "workable": r"(^|\.)workable\.com$",
    "workday": r"(^|\.)myworkdayjobs\.com$",
    "breezy": r"(^|\.)breezy\.hr$",
    "pinpoint": r"(^|\.)pinpointhq\.com$",
}


def trusted(url, board):
    """Is this the address of a form on the service the board belongs to?"""
    parts = urlsplit(url)
    if parts.hostname in ("127.0.0.1", "localhost"):
        return LOCAL_FORMS
    host = HOSTS.get(board.split(":")[0], r"\.")
    return parts.scheme == "https" and bool(re.search(host, parts.hostname or ""))


LOCAL_FORMS = False  # the tests serve forms on this machine


def known(url, board):
    """Is it on a service named in HOSTS? Any other host needs your yes before review types into it."""
    return board.split(":")[0] in HOSTS and trusted(url, board)


def answer(field, profile, docs, consent, here):
    """Return the answer to one question, or None when only you can answer it."""
    label = re.sub(r"\s*[*\u2731]\s*|\(required\)", " ", field["label"], flags=re.I).strip()
    if field["type"] == "file":
        if re.search(r"cover", label, re.I):
            return docs["letter"]
        return docs["resume"] if re.search(r"resume|\bcv\b|curriculum", label, re.I) else None
    if field["label"] in profile.get("reviewed", {}):
        return profile["reviewed"][field["label"]]
    for pattern, value in (profile.get("answers") or {}).items():  # your own saved answers win
        if re.search(pattern, label, re.I):
            return str(value)
    if PERSONAL.search(label):  # never guessed: decline when there is such a choice
        return next((o["text"] for o in field["options"] if DECLINE.search(o["text"])), None)
    if re.search(r"sponsor|visa|immigration", label, re.I):
        return authorized(label, True, profile, here)
    if re.search(r"authori[sz]ed|right to work|legally|work permit|eligib\w+ to work", label, re.I):
        return authorized(label, False, profile, here)
    if re.search(r"\b(nda|non.disclosure|employment agreement|arbitration|non.compete)\b", label, re.I):
        return None
    if CONSENT.search(label) and field["type"] in ("checkbox", "radio", "buttons", "select", "combobox"):
        return (
            (field["options"][0]["text"] if field["type"] == "checkbox" and len(field["options"]) == 1 else "Yes")
            if consent
            else None
        )
    if field["type"] == "textarea" or re.search(r"cover letter", label, re.I):
        if re.search(r"cover letter|additional information|anything else", label, re.I):
            return docs["letter_text"] if re.search(r"cover letter", label, re.I) else None
        if re.search(
            r"why (do|are|would) you|why (this|us\b|our)|what (interests|attracts|excites|draws) you|interest(ed)? (in|about)|motivat",
            label,
            re.I,
        ):
            return docs["why"] or None
    data = {
        **profile,
        "full_name": f"{profile['first_name']} {profile['last_name']}",
        "city": profile["location"].split(",")[0],
        "country": profile["location"].split(",")[-1].strip(),
    }
    for key, pattern in EXTRA + [f for f in FIELDS if f[0] not in ("work_authorization", "sponsorship")]:
        if len(label) < 120 and re.search(pattern, label, re.I):
            if key == "start_date" and re.search(r"^start date (month|year)\b", label, re.I):
                continue  # when a school or job in the past began, not when you can start
            if key in {"hours", "start_date", "notice_period", "rate"} and re.search(
                r"\balso\b|\bcommit\w*\b|\b(weekends?|on.?site|Monday|shifts?)\b|\bfor \d+ months?\b", label, re.I
            ):
                continue
            if key in {"github", "linkedin"} and not re.fullmatch(
                r"(?:(?:your|personal) )?(?:github|linkedin|portfolio|website)(?: (?:profile|link|url|address))*[?: ]*",
                label,
                re.I,
            ):
                continue
            if key == "degree" and field["type"] in ("select", "combobox"):
                mine = profile.get("degree") or ""
                level = next((name for name, short in DEGREES if re.match(short, mine, re.I)), None)
                return level if level and not (field["options"] and choose(field["options"], mine)) else mine or None
            return data.get(key) or None
    return None


def choose(options, value):
    """Return the option that says the same as value, or None."""
    value = value.lower().strip()
    texts = [(o, o["text"].lower().strip()) for o in options]
    return next((o for o, t in texts if t == value), None) or next(
        (o for o, t in texts if re.match(re.escape(value) + r"\b", t)), None
    )


def make_plan(fields, profile, docs, consent, here):
    """Decide every answer. A required question without a usable answer is marked missing."""
    plan = []
    for f in fields:
        value = answer(f, profile, docs, consent, here)
        if value and f["options"] and not choose(f["options"], value):
            value = None
        if value or f["required"]:
            plan.append({**f, "label": f["label"], "value": value, "missing": not value and not f.get("filled")})
    return plan


def fill(page, plan):
    """Type the planned answers. Raise if one does not stick, so nothing half-filled is sent."""
    at = lambda i: page.locator(f"[data-jh='{i}']")
    for f in sorted(plan, key=lambda f: f["type"] != "file"):  # resume first: some forms overwrite fields after it
        if not f["value"]:
            continue
        box = at(f["id"])
        if f["type"] == "file":
            box.set_input_files(f["value"])
            page.wait_for_timeout(4000)
        elif f["type"] == "select":
            box.select_option(choose(f["options"], f["value"])["id"])
        elif f["type"] in ("radio", "checkbox"):
            at(choose(f["options"], f["value"])["id"]).check(force=True)
        elif f["type"] == "buttons":
            pressed = at(choose(f["options"], f["value"])["id"])
            pressed.click()
            page.wait_for_timeout(300)
            if pressed.get_attribute("aria-pressed") != "true":
                raise ValueError(f"Could not choose {f['value']} for: {f['label']}")
        elif f["type"] == "combobox":
            box.click()
            box.press_sequentially(f["value"].split(",")[0], delay=40)
            page.wait_for_timeout(2000)
            choices = page.get_by_role("option")
            texts = [{"id": n, "text": t} for n, t in enumerate(choices.all_inner_texts())]
            hit = choose(texts, f["value"]) or choose(texts, f["value"].split(",")[0])
            if not hit and re.match(
                r"(school|university|college)\b", f["label"], re.I
            ):  # an unlisted school has its own choice
                box.fill("")
                box.press_sequentially("Other", delay=40)
                page.wait_for_timeout(2000)
                hit = next(
                    ({"id": n} for n, t in enumerate(choices.all_inner_texts()) if t.strip().lower() == "other"), None
                )
            if not hit:
                raise ValueError(f"No matching choice for: {f['label']}")
            choices.nth(hit["id"]).click()
        else:
            box.fill(f["value"])
            if not box.input_value():
                raise ValueError(f"Could not fill: {f['label']}")


DONE = re.compile(
    r"thank(s| you) for (applying|your (application|interest))|application (has been |was )?(successfully )?"
    r"(submitted|received)|successfully (submitted|applied)|we('ve| have) received your application",
    re.I,
)
CAPTCHA = "iframe[src*='hcaptcha'][title*='challenge' i], iframe[src*='recaptcha'][title*='challenge' i], iframe[src*='turnstile']"


def described(plan):
    """The plan as the dashboard shows it."""
    return [
        {
            **{k: f[k] for k in ("label", "value", "required", "missing")},
            "choices": [o["text"] for o in f.get("options", [])],
            "evidence": f.get("evidence"),
        }
        for f in plan
    ]


def read_form(page, profile, docs, consent, here):
    """Wait for the form on the open page and plan every answer. None when there is no form."""
    try:
        page.wait_for_selector(
            "input[type=file], input[type=email], input[name*=email i]", state="attached", timeout=20000
        )
    except Exception:
        return None
    page.wait_for_timeout(1500)
    plan = make_plan(page.evaluate(SCAN), profile, docs, consent, here)
    screening.resolve(plan, profile)
    return plan


def submit_button(page):
    """The one button that sends the form, or None. Some pages also have an "Apply" button that only scrolls to it."""
    for name in (r"^\s*submit( application| your application)?\s*$", r"^\s*apply\s*$", r"^\s*send\s*$"):
        button = page.get_by_role("button", name=re.compile(name, re.I))
        if button.count():
            return button if button.count() == 1 else None
    return None


def run(job, docs, consent, before_submit=None):
    """Check one form. Submit it only when before_submit is given. Return (status, detail, plan)."""
    profile = {**outreach.profile(), "reviewed": job.get("screening_answers", {})}
    here, address = country_of(job["location"]), form_url(job["url"], job["board"])
    if not trusted(address, job["board"]):
        return "needs_you", "The form is on another site, so nothing was typed. Open the posting and check it.", []
    with sync_playwright() as p:
        browser = runtime.launch(p)
        try:
            page = browser.new_page(viewport={"width": 1200, "height": 1600})
            page.goto(address, wait_until="domcontentloaded", timeout=45000)
            plan = read_form(page, profile, docs, consent, here)
            if not trusted(page.url, job["board"]):  # it redirected: fill nothing
                return "needs_you", "The page moved to another site, so nothing was typed.", []
            if plan is None:
                return "needs_you", "No application form was found on the page.", []
            shown = described(plan)
            missing = [f["label"] for f in plan if f["missing"]]
            if not any(f["type"] == "file" and f["value"] == docs["resume"] for f in plan):
                return "needs_you", "The resume field was not found.", shown
            if missing:
                return "needs_you", f"{len(missing)} question(s) only you can answer: " + "; ".join(missing), shown
            if not before_submit:
                return "ready", "Every required question has an answer. Nothing was sent.", shown
            try:
                fill(page, plan)
            except Exception as e:
                return "needs_you", f"Could not fill the form: {e}", shown
            if page.locator(CAPTCHA).locator("visible=true").count():
                return "needs_you", "The form asks for a CAPTCHA.", shown
            button = submit_button(page)
            if not button:
                return "needs_you", "The Submit button was not clear.", shown
            before_submit()
            button.click()
            for _ in range(20):
                page.wait_for_timeout(1000)
                if DONE.search(page.locator("body").inner_text()):
                    page.screenshot(path=str(Path(docs["resume"]).with_name("submitted.png")), full_page=True)
                    return "submitted", "", shown
            page.screenshot(path=str(Path(docs["resume"]).with_name("after_submit.png")), full_page=True)
            if button.count() and page.locator("[aria-invalid='true'], :invalid:not(form):not(fieldset)").count():
                return "rejected", "The form did not accept an answer, so it was not sent. See after_submit.png.", shown
            asked = " It shows a CAPTCHA." if page.locator(CAPTCHA).locator("visible=true").count() else ""
            return "unsure", "Submit was pressed but no confirmation appeared." + asked, shown
        finally:
            browser.close()
