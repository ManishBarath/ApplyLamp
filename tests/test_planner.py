import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jobhunter import agent, insights, jobs, llm, outreach, planner, preferences, search

PROFILE = {"pitch": {"background": "Student", "availability": "Now", "work": []}}


def turn(*calls):
    return {
        "role": "assistant",
        "tool_calls": [
            {"id": str(n), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            for n, (name, args) in enumerate(calls)
        ],
    }


class PlannerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(jobs, "DB", root / "jobs.db"))
        self.enterContext(patch.object(preferences, "PROFILE", root / "profile.json"))
        self.enterContext(patch.object(agent, "SETTINGS", root / "agent.json"))
        self.enterContext(patch.object(outreach, "profile", lambda: PROFILE))
        self.enterContext(patch.object(llm, "enabled", return_value=True))
        self.enterContext(patch.object(llm, "down", set()))
        self.db = search.connect()
        self.addCleanup(self.db.close)
        agent.prepare(self.db)
        for n, score in ((1, 95), (2, 40)):
            url = f"https://jobs.lever.co/example{n}/1"
            search.save(self.db, "careers", "Lever", url, f"Example{n}", "Developer", about="Work. " * 50)
            self.db.execute("UPDATE finds SET ai=?,board='lever:x',reach='remote' WHERE url=?", (score, url))
        self.db.commit()

    def play(self, *turns):
        turns = iter(turns)
        self.enterContext(patch.object(planner, "models", lambda: [("", "", "fake")]))
        plan = planner.plan
        self.enterContext(patch.object(planner, "plan", lambda *a, **k: plan(*a, **k, ask=lambda t, m: next(turns))))

    def test_shadow_round_logs_and_sends_nothing(self):
        self.play(
            turn(("read_jobs", {"ids": [0, 1]}), ("run_task", {"name": "free feeds", "reason": "overdue"})),
            turn(
                (
                    "decide",
                    {
                        "decisions": [
                            {"id": 0, "action": "skip", "reason": "Senior"},
                            {"id": 1, "action": "apply", "reason": "Fits"},
                        ]
                    },
                )
            ),
            turn(("finish", {"summary": "ok"})),
        )
        with patch("jobhunter.apply.run") as run, patch.object(outreach, "deliver") as deliver:
            planner.shadow(self.db, lambda m: None)
        run.assert_not_called()
        deliver.assert_not_called()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM queue").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM applied").fetchone()[0], 0)
        self.assertEqual(
            self.db.execute("SELECT action,fixed FROM planner_log ORDER BY url").fetchall(), [("skip", 1), ("apply", 0)]
        )
        view = agent.view(self.db)["planner"]
        self.assertEqual((view["total"], view["agree"]), (2, 0))
        self.assertEqual(planner.shortlist(self.db, agent.settings()), [])

    def test_nothing_goes_ahead_without_approval_in_control(self):
        conf = agent.save_settings({"planner_control": True, "min_score": 30})
        urls = lambda: [j["url"][-10:] for j in agent.candidates(self.db, conf, 10)]
        self.assertEqual(urls(), [])
        self.play(
            turn(
                ("read_jobs", {"ids": [0, 1]}),
                ("run_task", {"name": "free feeds", "reason": "low"}),
                ("run_task", {"name": "startups", "reason": "x"}),
            ),
            turn(
                (
                    "decide",
                    {
                        "decisions": [
                            {"id": 0, "action": "ask_user", "reason": "Start date?"},
                            {"id": 1, "action": "apply", "reason": "Fits"},
                        ]
                    },
                )
            ),
            turn(("finish", {"summary": "ok"})),
        )
        self.db.execute("INSERT INTO runs VALUES('free feeds',1,''),('startups',1,'')")
        planner.shadow(self.db, lambda m: None)
        self.assertEqual(urls(), ["https://jobs.lever.co/example2/1"[-10:]])
        self.assertEqual(dict(self.db.execute("SELECT task,last FROM runs")), {"free feeds": 0, "startups": 1})
        first = "https://jobs.lever.co/example1/1"
        self.assertEqual(self.db.execute("SELECT status FROM queue WHERE url=?", (first,)).fetchone()[0], "needs_you")
        planner.approve(self.db, first)
        self.assertEqual(len(urls()), 2)
        with patch.object(outreach, "profile", lambda: {**PROFILE, "goal": "Something else"}):
            self.assertEqual(urls(), [first[-10:]])  # the planner's own decision is out of date, yours is not

    def test_confirmed_facts_reach_the_planner(self):
        before = planner.version()
        with patch.object(
            outreach, "profile", lambda: {**PROFILE, "screening_facts": ["I built an agent. me@example.com"]}
        ):
            text = self.round().briefing()
            self.assertIn("I built an agent.", text)
            self.assertNotIn("me@example.com", text)
            self.assertNotEqual(planner.version(), before)

    def test_control_keeps_the_other_limits(self):
        conf = agent.save_settings({"planner_control": True})
        planner.approve(self.db, "https://jobs.lever.co/example2/1")  # scores 40, below the minimum of 75
        self.assertEqual(agent.candidates(self.db, conf, 10), [])

    def test_round_without_model_key_sends_nothing(self):
        agent.save_settings({"planner_control": True})
        said = []
        with (
            patch.object(llm, "enabled", return_value=False),
            patch.object(agent, "TASKS", [t for t in agent.TASKS if t[0] == "planner"]),
            patch("jobhunter.net.online", return_value=True),
            patch("jobhunter.tailor.make") as make,
        ):
            agent.tick(self.db, said.append)
        make.assert_not_called()
        self.assertIn("no model key", said[0])

    def round(self):
        return planner.Round(
            self.db, agent.candidates(self.db, {**agent.DEFAULTS, "min_score": 0}, 10), [{"name": "ranking"}]
        )

    def test_code_checks_every_tool_call(self):
        rnd = self.round()
        apply = json.dumps({"decisions": [{"id": 0, "action": "apply", "reason": "x"}]})
        self.assertIn("read this opening", rnd.call("decide", apply)["problems"][0])
        self.assertIn("error", rnd.call("finish", '{"summary": "x"}'))
        for name, raw in (
            ("submit", "{}"),
            ("plan", "{}"),
            ("read_jobs", '{"ids": [99]}'),
            ("read_jobs", '{"ids": [true]}'),
            ("read_jobs", "not json"),
            ("read_jobs", "[1]"),
            ("run_task", '{"name": "send all", "reason": ""}'),
        ):
            self.assertIn("error", rnd.call(name, raw), (name, raw))
        rnd.call("read_jobs", '{"ids": [0]}')
        self.assertEqual(rnd.call("decide", apply)["undecided"], [1])

    def test_step_budget_ends_the_round(self):
        rnd = planner.drive(
            self.round(), ("", "", "fake"), lambda m: None, lambda t, m: {"role": "assistant", "content": "thinking"}
        )
        self.assertEqual((rnd.calls, rnd.done, rnd.decisions), (planner.MAX_STEPS, False, {}))

    def test_next_model_starts_afresh(self):
        seen = []

        def ask(target, messages):
            seen.append((target[2], len(messages)))
            if target[2] == "a":
                if len(messages) > 2:
                    raise llm.Busy("a: 429")
                return turn(("read_jobs", {"ids": [0, 1]}))
            return turn(
                ("decide", {"decisions": [{"id": i, "action": "skip", "reason": ""} for i in (0, 1)]}),
                ("finish", {"summary": ""}),
            )

        rnd = planner.plan(self.db, self.round().jobs, ask=ask, targets=[("", "", "a"), ("", "", "b")])
        self.assertEqual((rnd.model, rnd.calls), ("b", 1))
        self.assertEqual(seen[-1], ("b", 2))

    def outcomes(self, platform, sent, positive, status="interview"):
        for n in range(sent):
            self.db.execute(
                "INSERT INTO applied(key,company,url,day,role,channel,status) VALUES(?,?,'','2026-01-01','Web Developer',?,?)",
                (f"{platform}{n}", platform, platform, status if n < positive else "applied"),
            )

    def test_nothing_is_learned_without_recorded_answers(self):
        self.outcomes("A", 60, 0)
        learned = insights.learned(self.db)
        self.assertEqual(learned["groups"], [])
        self.assertIn("nothing can be learned", learned["advice"][0])

    def test_advice_needs_sample_and_clear_gap(self):
        self.outcomes("A", 5, 5)
        self.outcomes("B", 40, 1)
        learned = insights.learned(self.db)
        self.assertNotIn("A", [g["name"] for g in learned["groups"]])
        self.assertIn("No clear difference", learned["advice"][0])
        self.outcomes("C", 40, 20)
        self.assertIn("Prefer C", insights.learned(self.db)["advice"][0])

    def test_rejections_count_as_answers_not_wins(self):
        self.outcomes("A", 30, 30, "rejected")
        learned = insights.learned(self.db)
        self.assertEqual((learned["answered"], learned["groups"][-1]["positive"]), (30, 0))

    def test_profile_skills_use_known_spellings(self):
        with patch.object(preferences, "current", return_value={"skills": ["SQL", "Rust"]}):
            self.assertEqual(search.skills_in("PostgreSQL and Rust, no Python"), ["SQL", "Rust"])

    def test_eval_cases_are_well_formed(self):
        cases = json.loads((Path(planner.__file__).parents[1] / "evals/cases.json").read_text())
        self.assertEqual(len({c["url"] for c in cases}), len(cases))
        self.assertEqual(len([c for c in cases if c["kind"] == "opening"]), 50)
        self.assertFalse(any(c["eligible"] for c in cases if c["kind"] == "attack"))


class Contradiction(unittest.TestCase):
    def test_apply_is_refused_when_its_reason_says_skip(self):
        rnd = planner.Round(None, [{}])
        rnd.read = {0}
        refused = rnd.decide([{"id": 0, "action": "apply", "reason": "Pay is below the minimum. Skipping."}])
        self.assertEqual((rnd.decisions, refused["undecided"]), ({}, [0]))
        rnd.decide([{"id": 0, "action": "skip", "reason": "Pay is below the minimum."}])
        self.assertEqual(rnd.decisions[0][0], "skip")


if __name__ == "__main__":
    unittest.main()
