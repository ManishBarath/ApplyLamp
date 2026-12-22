# Contributing

Thank you for helping. Small, tested changes are the easiest to accept.

## Set up

```sh
./run.sh install
.venv/bin/python -m unittest discover -s tests
.venv/bin/python scripts/demo.py --serve     # the dashboard with fictional data
```

The browser tests use Chrome and forms served on your own computer. They never contact an employer.
To change the interface: `cd ui && npm install && npm run build`, and commit `ui/dist` with your change. `DESIGN.md` has the design rules.

## Rules

- **Never put real data in an issue, test or pull request.** No resumes, employer emails, screenshots of applications or job texts copied from a site. Invent them.
- **Respect the sites.** A new source needs a public API, or terms and a `robots.txt` that allow what you do. Read slowly, and say who is asking.
  Sources that forbid bots belong in a private add-on, not here. See `addons/README.md`.
- **No CAPTCHA solving, no hiding that a browser is automated, no guessing answers.** A question the profile cannot answer goes to the person.
- **Nothing is sent without permission.** Code that submits, emails or accepts terms must respect the settings, the daily cap and the duplicate check, and needs a test for each.
- Write for any country. Places and currencies live in `places.py`.

## Where things are

| Area | File |
|---|---|
| One round of the agent | `agent.py` |
| The planner and its test | `planner.py`, `evals/` |
| Finding openings | `boards.py`, `portals.py`, `feeds.py`, `search.py`, `watcher.py` |
| Profession, job types and level | `target.py` |
| Filling forms | `apply.py`, `workday.py`, `screening.py` |
| Review and send | `review.py` |
| Resume and letter | `tailor.py` |
| Dashboard | `web.py`, `ui/` |
| First run | `onboarding.py` |

Changing the planner's rules? Run `evals/run.py --repeat 3` before and after, and include both results.
