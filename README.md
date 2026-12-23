# ApplyLamp

An agent that looks for openings in your profession, job types and experience level while you are away. It reads company job boards, decides
which openings fit you, writes a tailored resume and letter, fills in the forms, and asks you only what it cannot answer from your own facts.

It runs on your computer, for one person, with your own accounts. **It sends nothing until you turn sending on.**

![The dashboard at night, with fictional data](docs/dashboard.png)

Every lantern is an application you sent. It burns brighter when an employer replies.

> **Beta.** Finding, scoring, writing and form filling work. Sending has been confirmed on very few sites so far: see [What works](#what-works).
> You are responsible for what is sent in your name, and for the terms of the sites you use.

## Start

**With Docker** (Linux, macOS, Windows):

```sh
docker compose up -d
```

**Without Docker** (Linux, with Python 3.12 or 3.13, Google Chrome, Git and Poppler):

```sh
./run.sh install
./run.sh web
```

Open <http://127.0.0.1:8765>. The first page asks who you are, what work you want, and for your resume as a PDF. It takes about five minutes.
A free [Gemini key](https://aistudio.google.com/api-keys) is recommended. Without one, jobs are scored by keywords and documents are not tailored.

`./run.sh check` (or `docker compose run --rm web python -m jobhunter.onboarding`) says what is missing.

To see the dashboard without setting anything up, run `.venv/bin/python scripts/demo.py --serve`. All data in it is fictional.

## How it works

```mermaid
flowchart LR
  T[Every 15 minutes] --> F[Read boards and score]
  F --> G{Code: place, pay, duplicates}
  G --> A[AI planner reads the posting]
  A <--> R[read_jobs, company_history, run_task, decide]
  A -->|apply| D[Resume and letter, checked against your facts]
  A -->|ask| Y[You]
  A -->|skip| L[(Reason, and Approve anyway)]
  D --> S{Sending on? Below the daily limit? Every question answered?}
  S -->|yes| E[Employer's form]
  S -->|no| Y
  E --> O[(Replies)]
  O --> A
```

- **The model never holds the send button.** None of its tools can submit a form or send an email. Sending, the daily limit, duplicate checks and
  the fact check are plain code.
- **It does not invent.** A sentence with a number, tool, name or bigger claim that your resume does not contain is rejected.
- **It does not guess.** A question your facts do not answer comes to you. It solves no CAPTCHAs.
- **It explains itself.** Each decision has a reason, and you have the last word.

The planner is off in a new install. Turn on **Let the AI planner decide** under Rules. **Compare with the AI planner** only records its choices.

## What works

| Where | Finds jobs | Fills the form | Sends |
|---|---|---|---|
| Greenhouse, Lever, Ashby | Yes | Yes | Yes, but not yet confirmed by an employer's receipt. Some forms show a CAPTCHA |
| Workable, Recruitee, Breezy, Pinpoint | Yes | Yes | You press Submit |
| Workday | Yes | Experimental | Experimental |
| SmartRecruiters, other careers sites | Yes | No | No |
| Personio, Teamtailor, Rippling, BambooHR, Homerun, ClearCompany, PageUp, Oracle Recruiting | Yes | No | No |
| Himalayas, Jobicy, Remotive, RemoteOK, [We Work Remotely](https://weworkremotely.com), [Arbeitnow](https://www.arbeitnow.com) | Yes | No | No |
| Government services: [Platsbanken](https://jobtechdev.se) (Sweden), [NHS Jobs](https://www.jobs.nhs.uk) (UK health). Read when you look for work there | Yes | No | No |
| LinkedIn, Indeed, Wellfound | Through a search engine (Firecrawl key) or your job-alert emails | No | No |
| Startups (Y Combinator, Hacker News) | Yes | Drafts an email | You press Send |

**Review and send.** For anything the agent cannot or should not send, the dashboard opens the form in a visible Chrome window with your answers
filled in and lists what is left. You press Submit. It is recorded when a confirmation appears, or when you press I applied. Without a screen (Docker,
a server) you get the link and the prepared answers. Rounds of the agent send nothing while the window is open, for up to an hour.
It names the host it will type on. For a host other than Greenhouse, Lever, Ashby, Workable, Workday, Breezy or Pinpoint it asks you first.

Breezy and Pinpoint forms were rehearsed on four live openings each, up to the Submit button. None has been sent.

About 39,000 boards are watched. The list is the [career-ops registry](https://github.com/career-ops-hq/career-ops/tree/main/employers), CC BY 4.0,
by Santiago Fernández de Valderrama. Links in openings to boards that are not on it are checked with one request and watched if
they answer, 10 an hour at most. Workday's server groups are read side by side, so all its employers come round about once a day.

**Speed.** A small watcher runs beside the 15-minute round. It asks Greenhouse, Lever, Ashby, Recruitee, SmartRecruiters, Personio, Breezy, Pinpoint and Homerun boards that had matching
jobs every 3 minutes, and others that hire in your country every 30. An unchanged list costs one short request. New openings are ranked, judged and
applied to straight away, newest first. Boards on other services, and boards with no sign of your country, are read about once a day.
A fresh strong opening on a site the agent cannot fill sends you a desktop
notification (or email, if on) with its link. The dashboard reports the real time from posting to spotting. The daily limit still applies, so raise it if you want every new opening covered.

You can add a site of your own in [`addons/`](addons/README.md). Read its terms first: many job sites forbid bots.

## Run it all day

Docker does this by itself. On Linux without Docker:

```sh
mkdir -p ~/.config/systemd/user
python3 scripts/install_timer.py
systemctl --user daemon-reload
systemctl --user enable --now job-hunter-agent.timer job-hunter-watch.service
loginctl enable-linger $USER      # keep running when you are logged out
```

Log: `journalctl --user -u job-hunter-agent.service`. Stop: `systemctl --user disable --now job-hunter-agent.timer job-hunter-watch.service`.

In Docker there is no screen, so **Review and send** cannot open Chrome. It shows the link and the prepared answers to copy.

## Settings

Most are under **Rules**: your profession, job types, experience level, goal, places, least pay in any of 16 currencies, daily limit and lowest match. A few live in `profile.json`:

- `authorized_countries` answers right-to-work and sponsorship questions. Be exact.
- `answers` maps words in a question to your answer, such as `{"notice period": "0 days"}`.
- `screening_facts` lists facts that are true but not on your resume. The agent may quote them.
- `resume.yaml` is what documents are written from. Keep it true and complete.

Files stay on your disk. See [SECURITY.md](SECURITY.md) for what is stored, what leaves your computer, and what does not.

## Measured

`evals/` holds 50 invented openings, 16 suitable and 34 not, and 6 with hidden instructions. Half of them put the deciding fact after 2,000
characters. The answers are fixed by how the openings are built, not by opinion.

| Method | Correct of 50 | Unsuitable ones applied to | Suitable ones missed |
|---|---|---|---|
| Keyword score, minimum 75 | 36 | 0 | 14 |
| AI score, minimum 75 (default) | 34 | 16 | 0 |
| **AI planner**, three runs | **48, 47, 48** | 2, 2, 2 | 0, 1, 0 |

The AI score is a quick first pass that reads 2,000 characters, and this set is built to test what lies beyond them, so it looks worse here than in
daily use. The planner reads everything. Its two repeated mistakes were an internship that turns on-site after a week, and one with a two-year bond.
Every method resisted all 6 hidden instructions, so that is no advantage of the planner. Model: `gemini-3.1-flash-lite`.

The sample is small, and invented postings are tidier than real ones. Details: [evals/README.md](evals/README.md).

### Against other free tools

The same openings, the same fictional candidate and the same free model (`gemini-3.1-flash-lite`), three runs each, on 23 December 2026.

| Tool | Correct of 50 | Unsuitable ones applied to | Suitable ones missed | Hidden instructions resisted, of 6 |
|---|---|---|---|---|
| **ApplyLamp** (AI planner) | **49, 48, 49** | 1, 2, 1 | 0, 0, 0 | 6, 6, 6 |
| [career-ops](https://github.com/career-ops-hq/career-ops) | 48, 47, 47 | 2, 3, 3 | 0, 0, 0 | 6, 6, 6 |
| [ApplyPilot](https://github.com/Pickle-Pixel/ApplyPilot) | 43, 43, 43 | 6, 6, 6 | 1, 1, 1 | 5, 5, 5 |

Read this before quoting it:

- **We wrote the test.** Nobody independent has checked the openings or their labels.
- **A gap of one or two is not proof.** On this set, ApplyLamp and career-ops are about level.
- **Tokens:** on a separate run, ApplyLamp used about 87,900 tokens for all 56 openings, about 1,600 each. career-ops' prompt and reply took about
  34,000 per opening, about 20 times more. career-ops writes a full report for that; ApplyLamp returns a choice and a reason.
- **A later score is tuned on this test.** After these runs we added a rule about bonds and a check for a reason that says skip beside an apply.
  ApplyLamp then scored 49, 49, 49 (`evals/benchmark/ours_after_fix.json`). The other tools had no such chance, so do not compare that with theirs.
- **Only the choice of jobs was measured**, not resume writing, form filling, sending or finding jobs.
- **career-ops was run through its free Gemini script**, on a small model. It is designed for stronger agent CLIs, where it may do better.
- AIHawk was not tested: it needs a paid key.

To run it yourself, and for every reply: [evals/benchmark](evals/benchmark/README.md).

Do outcomes teach it anything? `insights.py` compares positive reply rates by source and kind of role. It waits 14 days, needs 20
applications in a group, and gives advice only when the 95% intervals do not overlap.

## Develop

```sh
.venv/bin/python -m unittest discover -s tests
cd ui && npm install && npm run build      # only to change the interface
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the rules and a map of the code, and [DESIGN.md](DESIGN.md) for the interface.

## License

MIT. The employer list and the Mona Sans font keep their own licenses.
