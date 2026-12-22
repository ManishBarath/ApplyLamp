"""Apply on Workday career sites (the agent calls run() below).

  python -m jobhunter.workday URL      fill one job's form up to the review page and stop (sends nothing)

Every Workday employer wants its own account. The agent signs in with your profile email and WORKDAY_PASSWORD
(made once and saved in .env, mode 600). Creating a new account, and Submit, happen only when the agent is allowed
to send (before_submit is given). The verification email is read from Gmail, from Workday's own domain only.
It never guesses: a required question it cannot answer, a CAPTCHA, or a page it does not understand goes to "Needs you".
"""

import email
import email.policy
import imaplib
import os
import re
import secrets
import sys
import time
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

from jobhunter import apply, outreach, runtime, screening
from jobhunter.paths import ROOT as HERE

MAX_PAGES = 10
SENDERS = ("myworkday.com", "workday.com", "myworkdayjobs.com")


def password():
    """The shared password for every Workday account, made on first use."""
    outreach.load_env()
    if not os.environ.get("WORKDAY_PASSWORD"):
        os.environ["WORKDAY_PASSWORD"] = secrets.token_urlsafe(12) + "aA1!"  # Workday wants every kind of character
        env = HERE / ".env"
        with open(env, "a") as f:
            f.write(f"\nWORKDAY_PASSWORD={os.environ['WORKDAY_PASSWORD']}\n")
        os.chmod(env, 0o600)
    return os.environ["WORKDAY_PASSWORD"]


def tenant_of(url):
    m = re.search(r"//([\w-]+)\.wd\d+\.myworkdayjobs\.com", url)
    return m.group(1) if m else ""


def known(db, tenant):
    db.execute("CREATE TABLE IF NOT EXISTS workday_accounts(tenant TEXT PRIMARY KEY, created TEXT)")
    return bool(db.execute("SELECT 1 FROM workday_accounts WHERE tenant=?", (tenant,)).fetchone())


def remember(db, tenant):
    db.execute("INSERT OR IGNORE INTO workday_accounts VALUES(?,?)", (tenant, time.strftime("%Y-%m-%d %H:%M")))
    db.commit()


# ---------- the verification email ----------


def link_in(message):
    """The verify link in a Workday email, or None. Only mail really from Workday's domain, as Gmail checked it."""
    real = email.utils.parseaddr(str(message["From"]))[1].lower().rpartition("@")[2]
    if not any(real == s or real.endswith("." + s) for s in SENDERS) or "dmarc=pass" not in str(
        message["Authentication-Results"]
    ):
        return None
    body = message.get_body(("html", "plain"))
    text = body.get_content() if body else ""
    for url in re.findall(r"https://[\w.-]+\.(?:myworkday|myworkdayjobs)\.com/[^\s\"'<>]+", text):
        url = url.replace("&amp;", "&")
        if re.search(r"verif|activat|confirm", url, re.I):
            return url
    return None


def verification_link(tenant, wait=90):
    """Poll Gmail for the newest verify link that names this employer."""
    user, secret = outreach.credentials()
    deadline = time.time() + wait
    while time.time() < deadline:
        with imaplib.IMAP4_SSL("imap.gmail.com", timeout=30) as inbox:
            inbox.login(user, secret)
            inbox.select("INBOX", readonly=True)
            _, ids = inbox.search(None, "SINCE", date.today().strftime("%d-%b-%Y"), "FROM", '"myworkday.com"')
            for i in reversed(ids[0].split()[-10:]):
                message = email.message_from_bytes(
                    inbox.fetch(i, "(BODY.PEEK[])")[1][0][1], policy=email.policy.default
                )
                link = link_in(message)
                if link and tenant.lower() in link.lower():
                    return link
        time.sleep(8)
    return None


# ---------- reading and filling one page ----------

# Like apply.SCAN, for Workday's own widgets: dropdowns are buttons, dates are three boxes.
SCAN = r"""() => {
  const text = n => (n ? n.innerText || n.textContent || "" : "").replace(/\s+/g, " ").trim();
  const out = [];
  let n = 0;
  for (const box of document.querySelectorAll("[data-automation-id^='formField-']")) {
    if (!(box.offsetWidth || box.offsetHeight || box.getClientRects().length)) continue;
    const label = text(box.querySelector("label, legend, [data-automation-id='formLabel']"));
    const must = /[*\u2731]/.test(label) || !!box.querySelector("[aria-required='true'], [required]");
    const mark = e => { e.dataset.jh = ++n; return n; };
    const file = box.querySelector("input[type=file]");
    const drop = box.querySelector("button[aria-haspopup='listbox']");
    const search = box.querySelector("[data-automation-id='multiselectInputContainer'] input");
    const month = box.querySelector("[data-automation-id='dateSectionMonth-input']");
    const radios = [...box.querySelectorAll("input[type=radio]")], checks = [...box.querySelectorAll("input[type=checkbox]")];
    const field = box.querySelector("textarea, input[type=text], input[type=number], input[type=tel], input[type=email], input:not([type])");
    if (file) out.push({id: mark(file), type: "file", label: label || "Resume/CV", required: must, options: []});
    else if (drop) out.push({id: mark(drop), type: "dropdown", label, required: must, options: [],
      filled: !/^select( one)?$/i.test(text(drop)) && !!text(drop)});
    else if (search) out.push({id: mark(search), type: "combobox", label, required: must, options: [],
      filled: !!box.querySelector("[data-automation-id='selectedItem'], [data-automation-id='selectedItemList'] li")});
    else if (month) out.push({id: mark(month), type: "date", label, required: must, options: [], filled: !!month.value});
    else if (radios.length) out.push({id: n + 1, type: "radio", label, required: must, options: radios.map(r => ({id: mark(r),
      text: text(r.closest("label") || r.parentElement) || r.value})), filled: radios.some(r => r.checked)});
    else if (checks.length) out.push({id: n + 1, type: "checkbox", label: label || text(box), required: must,
      options: checks.map(c => ({id: mark(c), text: text(c.closest("label") || c.parentElement) || label})), filled: checks.some(c => c.checked)});
    else if (field) out.push({id: mark(field), type: field.tagName === "TEXTAREA" ? "textarea" : "text", label, required: must,
      options: [], filled: !!field.value});
  }
  return out;
}"""


def fill(page, plan):
    """Type the planned answers. Raise if one does not stick, so nothing half-filled is sent."""
    at = lambda i: page.locator(f"[data-jh='{i}']")
    rest = []
    for f in plan:
        if not f["value"]:
            continue
        if f["type"] == "dropdown":
            at(f["id"]).click()
            page.wait_for_timeout(600)
            choices = page.locator("[role='option'], ul[role='listbox'] li")
            texts = [{"id": n, "text": t.strip()} for n, t in enumerate(choices.all_inner_texts())]
            hit = apply.choose(texts, f["value"])
            if not hit:
                page.keyboard.press("Escape")
                raise ValueError(f"No matching choice for: {f['label']}")
            choices.nth(hit["id"]).click()
            page.wait_for_timeout(300)
        elif f["type"] == "combobox":
            box = at(f["id"])
            box.click()
            box.press_sequentially(f["value"].split(",")[0], delay=40)
            box.press("Enter")
            page.wait_for_timeout(1800)
            choices = page.locator("[role='option'], [data-automation-id='promptOption']")
            texts = [{"id": n, "text": t.strip()} for n, t in enumerate(choices.all_inner_texts())]
            hit = apply.choose(texts, f["value"]) or apply.choose(texts, f["value"].split(",")[0])
            if not hit:
                raise ValueError(f"No matching choice for: {f['label']}")
            choices.nth(hit["id"]).click()
            page.wait_for_timeout(300)
        elif f["type"] == "date":
            at(f["id"]).click()
            page.keyboard.type(date.today().strftime("%m%d%Y"), delay=60)
        else:
            rest.append(f)
    apply.fill(page, rest)


def answer(f, profile, docs, consent, here):
    if f["type"] not in ("date", "file") and f["label"] in profile.get("reviewed", {}):
        return profile["reviewed"][f["label"]]
    if f["type"] == "date":
        return "today" if re.search(r"^date\b|today|signature date", f["label"], re.I) else None
    if f["type"] == "dropdown" and re.search(r"^degree", f["label"], re.I):
        return profile.get("degree") or None
    if re.search(r"^country( / territory)?\b|^country phone code", f["label"], re.I) and f["type"] == "dropdown":
        return (
            profile.get("country_phone_code")
            if re.search(r"phone code", f["label"], re.I)
            else profile.get("location", "").split(",")[-1].strip() or None
        )
    if re.search(r"^phone device type", f["label"], re.I):
        return "Mobile"
    return apply.answer({**f, "type": "select" if f["type"] == "dropdown" else f["type"]}, profile, docs, consent, here)


def page_plan(page, profile, docs, consent, here, scan=None):
    """Plan one page. Fields that already hold a value are left alone."""
    fields = scan if scan is not None else page.evaluate(SCAN)
    plan = []
    for f in fields:
        value = answer(f, profile, docs, consent, here)
        if f.get("filled", False):
            value = None
        if value and f["options"] and not apply.choose(f["options"], value):
            value = None
        if value or (f["required"] and not f.get("filled")):
            plan.append({**f, "label": f["label"], "value": value, "missing": not value})
    return plan


def next_button(page):
    return page.locator(
        "[data-automation-id='pageFooterNextButton'], [data-automation-id='bottom-navigation-next-button']"
    )


def problems(page):
    return [
        t.strip()
        for t in page.locator(
            "[data-automation-id='errorMessage'], [data-automation-id='errorBanner']"
        ).all_inner_texts()
        if t.strip()
    ]


# ---------- the account ----------

SIGN_IN = "[data-automation-id='signInContent'], [data-automation-id='signInSubmitButton'], [data-automation-id='createAccountSubmitButton']"


def sign_in(page, profile, create):
    box = lambda name: page.locator(f"input[data-automation-id='{name}']")
    if create:
        page.locator("[data-automation-id='createAccountLink']").click()
        page.wait_for_selector("input[data-automation-id='verifyPassword']", timeout=15000)
        box("email").fill(profile["email"])
        box("password").fill(password())
        box("verifyPassword").fill(password())
        tick = page.locator("input[data-automation-id='createAccountCheckbox']")
        if tick.count():
            tick.check(force=True)
        page.locator("[data-automation-id='createAccountSubmitButton']").click(force=True)
    else:
        box("email").fill(profile["email"])
        box("password").fill(password())
        page.locator("[data-automation-id='signInSubmitButton']").click(force=True)
    page.wait_for_timeout(5000)


def logged_in(page):
    return not page.locator(SIGN_IN).locator("visible=true").count()


CAPTCHA = apply.CAPTCHA


def open_page(browser, **kwargs):
    agent = (
        f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{browser.version} Safari/537.36"
    )
    return browser.new_context(user_agent=agent, **kwargs).new_page()


def run(job, docs, consent, before_submit=None):
    """Fill one Workday application. Create the account and Submit only when before_submit is given.
    Return (status, detail, plan)."""
    if not apply.trusted(job["url"], "workday:"):
        return "needs_you", "The form is not on Workday, so nothing was typed. Open the posting and check it.", []
    if not tenant_of(job["url"]):
        return "needs_you", "This is not a Workday address.", []
    with sync_playwright() as p:
        browser = runtime.launch(p)
        try:
            page = open_page(browser, viewport={"width": 1300, "height": 1800})
            return walk(page, job, docs, consent, before_submit)
        finally:
            browser.close()


def press_apply(page):
    """From the posting to the form. Workday first asks how you want to fill it."""
    page.locator("[data-automation-id='adventureButton']").first.click()
    page.wait_for_timeout(2500)
    manual = page.locator("[data-automation-id='applyManually']")
    if manual.count():
        manual.first.click()
        page.wait_for_timeout(2500)


def open_form(page, url):
    """Go to the sign-in page or the first page of the form. Return (status, detail) when that fails."""
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_selector("[data-automation-id='adventureButton']", timeout=25000)
    except Exception:
        gone = re.search(r"no longer|not (found|available)|expired", page.locator("body").inner_text(), re.I)
        return "skipped" if gone else "needs_you", "No Apply button was found on the page."
    press_apply(page)
    try:
        page.wait_for_selector(
            f"{SIGN_IN}, [data-automation-id='bottom-navigation-next-button'], "
            "[data-automation-id='pageFooterNextButton']",
            timeout=20000,
        )
    except Exception:
        return "needs_you", "The sign-in page was not found."
    if not apply.trusted(page.url, "workday:"):  # before any password or detail is typed
        return "needs_you", "The page moved to another site, so nothing was typed."
    return None


def create_account(page, url, profile, tenant):
    """Make the account and confirm the email if asked. Return (status, detail) when that fails."""
    sign_in(page, profile, create=True)
    if page.locator("[data-automation-id='errorMessage']").count():
        return "needs_you", "Could not create an account: " + "; ".join(problems(page))[:200]
    if not logged_in(page):  # the employer wants the email confirmed first
        link = verification_link(tenant)
        if not link:
            return "needs_you", "No verification email arrived. Check your inbox."
        page.goto(link, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4000)
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector("[data-automation-id='adventureButton']", timeout=25000)
        press_apply(page)
        if not logged_in(page):
            sign_in(page, profile, create=False)
    return None


def enter_account(page, job, profile, may_create):
    """Sign in with this employer's account, making one if allowed. Return (status, detail) when that fails."""
    from jobhunter import search

    if logged_in(page):
        return None
    if page.locator(CAPTCHA).locator("visible=true").count():
        return "needs_you", "The sign-in asks for a CAPTCHA."
    db, tenant = search.connect(), tenant_of(job["url"])
    if known(db, tenant):
        sign_in(page, profile, create=False)
    elif not may_create:
        return "ready", f"No {tenant} account yet. One is made when sending is allowed. Nothing was sent."
    else:
        failed = create_account(page, job["url"], profile, tenant)
        if failed:
            return failed
        remember(db, tenant)
    if not logged_in(page):
        return "needs_you", "Sign-in failed: " + "; ".join(problems(page))[:200]
    return None


def on_review_page(page, head):
    button = next_button(page)
    text = button.first.inner_text() if button.count() else ""
    return bool(re.search(r"^review", head, re.I) or re.fullmatch(r"\s*submit\s*", text, re.I))


def fill_page(page, head, plan):
    """Type one page's answers and go to the next. Return why it could not, or ""."""
    missing = [f["label"] for f in plan if f["missing"]]
    if missing:
        return f"{len(missing)} question(s) only you can answer on '{head}': " + "; ".join(missing)
    try:
        fill(page, [f for f in plan if f["type"] != "file"])
    except Exception as e:
        return f"Could not fill '{head}': {e}"
    if page.locator(CAPTCHA).locator("visible=true").count():
        return "The form asks for a CAPTCHA."
    next_button(page).first.click()
    page.wait_for_timeout(3000)
    if problems(page):
        return f"'{head}' was not accepted: " + "; ".join(problems(page))[:300]
    return ""


def fill_pages(page, profile, docs, consent, here):
    """Fill every page up to the review page. Return (why it stopped early or "", what was answered)."""
    shown, seen = [], set()
    for _ in range(MAX_PAGES):
        page.wait_for_timeout(2500)
        head = page.locator("h2").first.inner_text() if page.locator("h2").count() else ""
        if on_review_page(page, head):
            return "", shown
        plan = page_plan(page, profile, docs, consent, here)
        if head in seen and not plan:
            return f"Stuck on the page '{head}'.", shown
        seen.add(head)
        files = [f for f in plan if f["type"] == "file" and f["value"]]
        if files:  # a resume can fill the other boxes, so look again after it
            fill(page, files)
            plan = [f for f in page_plan(page, profile, docs, consent, here) if f["type"] != "file"] + [
                f for f in files if f["missing"]
            ]
        screening.resolve(plan, profile)
        shown += apply.described(plan)
        stopped = fill_page(page, head, plan)
        if stopped:
            return stopped, shown
    return "The form has more pages than expected.", shown


def press_submit(page, docs, before_submit):
    """Press Submit on the review page and read what came of it. Return (status, detail)."""
    button = page.get_by_role("button", name=re.compile(r"^\s*submit\s*$", re.I))
    if button.count() != 1:
        return "needs_you", "The Submit button was not clear."
    before_submit()
    button.click()
    for _ in range(25):
        page.wait_for_timeout(1000)
        if re.search(
            apply.DONE.pattern + r"|application submitted|congratulations", page.locator("body").inner_text(), re.I
        ):
            page.screenshot(path=str(Path(docs["resume"]).with_name("submitted.png")), full_page=True)
            return "submitted", ""
    page.screenshot(path=str(Path(docs["resume"]).with_name("after_submit.png")), full_page=True)
    if problems(page):
        return "rejected", "The form did not accept an answer, so it was not sent: " + "; ".join(problems(page))[:200]
    return "unsure", "Submit was pressed but no confirmation appeared."


def walk(page, job, docs, consent, before_submit=None):
    """Fill the pages on an open browser page, up to the review page."""
    profile = {**outreach.profile(), "reviewed": job.get("screening_answers", {})}
    failed = open_form(page, job["url"]) or enter_account(page, job, profile, bool(before_submit))
    if failed:
        return *failed, []
    stopped, shown = fill_pages(page, profile, docs, consent, apply.country_of(job["location"]))
    if stopped:
        return "needs_you", stopped, shown
    if not before_submit:
        return "ready", "Every page is filled up to the review page. Nothing was sent.", shown
    return *press_submit(page, docs, before_submit), shown


if __name__ == "__main__":
    import json

    from jobhunter import tailor

    if len(sys.argv) < 2:
        sys.exit(__doc__)
    from jobhunter import search

    row = search.connect().execute("SELECT * FROM finds WHERE url=?", (sys.argv[1],)).fetchone()
    if not row:
        sys.exit("Find this job in the app first, so the documents can be tailored.")
    names = [c[0] for c in search.connect().execute("SELECT * FROM finds LIMIT 0").description]
    job = dict(zip(names, row))
    print(json.dumps(run(job, tailor.make(job), False), indent=1))
