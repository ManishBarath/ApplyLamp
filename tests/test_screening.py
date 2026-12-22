import json
import sqlite3
import unittest
from datetime import date
from unittest.mock import Mock, patch

from jobhunter import agent, screening, workflow

ELIGIBILITY = (
    "We welcome applications only from 1st, 2nd, 3rd or 4th-year students pursuing Computer Science, IT, "
    "Software, AI, Data Science, or any related technical degree/diploma. Do you meet this eligibility?"
)
GRAD = str(date.today().year + 1)
PROFILE = {"pitch": {"background": "I am a final-year Computer Science student.", "work": []}, "graduation": GRAD}
CV = {
    "sections": {
        "education": [
            {
                "area": "Computer Science",
                "degree": "BE",
                "date": f"{int(GRAD) - 4} – {GRAD}",
                "institution": "Example",
                "highlights": [],
            }
        ],
        "experience": [],
        "achievements": [],
        "technical_skills": [],
        "projects": [{"name": "Scheduling app", "highlights": ["Built a mobile app with React Native."]}],
    }
}


class ScreeningTest(unittest.TestCase):
    def test_student_rule_requires_matching_discipline_and_dates(self):
        yes = screening.school_answer(ELIGIBILITY, PROFILE, CV, date(int(GRAD) - 1, 12, 1))
        self.assertEqual(yes[0], "Yes")
        self.assertIsNone(screening.school_answer(ELIGIBILITY, PROFILE, CV, date(int(GRAD) + 1, 1, 1)))
        self.assertIsNone(
            screening.school_answer(
                ELIGIBILITY.replace("Computer Science", "Civil Engineering"), PROFILE, CV, date.today()
            )
        )
        self.assertIsNone(
            screening.school_answer(ELIGIBILITY.replace("IT,", "IT, with a 9 GPA,"), PROFILE, CV, date.today())
        )

    def test_only_supported_excerpts_and_real_choices(self):
        fields = [
            {"label": "Do you have experience with React Native?", "choices": ["Yes", "No"]},
            {"label": "Do you have experience with Kotlin?"},
            {"label": "Are you available on weekends?"},
        ]
        model = Mock(
            side_effect=[
                [{"question": 0, "facts": [0], "binary": True}, {"question": 1, "facts": [0], "binary": True}],
                [0],
            ]
        )
        out = screening.infer(fields, PROFILE, CV, model)
        self.assertEqual(list(out), [fields[0]["label"]])
        self.assertEqual(out[fields[0]["label"]][0], "Yes")
        self.assertIn("weekends", model.call_args_list[0].args[0])

    def test_examples_in_a_question_are_not_requirements(self):
        cv = {
            "sections": {
                **CV["sections"],
                "projects": [{"name": "Tutor", "highlights": ["Called the Gemini API and retried failed requests."]}],
            }
        }
        reply = [{"question": 0, "facts": [0], "answer": "I called the Gemini API and retried failed requests."}]
        ask = lambda label: screening.infer([{"label": label}], PROFILE, cv, Mock(side_effect=[reply, [0]]))
        self.assertTrue(
            ask("Have you used an LLM API (such as OpenAI, Gemini, or similar)? Explain how you handled errors.")
        )
        self.assertFalse(ask("Have you used an LLM API (such as OpenAI, Claude, or similar)? Explain."))
        self.assertFalse(ask("Have you used an LLM API (such as Gemini)? Explain how you handled validation."))
        self.assertFalse(ask("Have you used the OpenAI API? Explain."))

    def test_repeated_labels_are_left_to_the_candidate(self):
        model = Mock(side_effect=[[{"question": 0, "facts": [0], "binary": True}], []])
        fields = [{"label": "YES", "choices": ["YES"]}] * 3 + [{"label": "Do you have experience with React Native?"}]
        self.assertEqual(screening.infer(fields, PROFILE, CV, model), {})
        self.assertNotIn('"YES"', model.call_args_list[0].args[0])

    def test_project_response_and_link_use_selected_resume_entry(self):
        from copy import deepcopy

        cv = deepcopy(CV)
        cv["sections"]["projects"][0]["name"] += " [repo](https://github.com/example/schedule)"
        value = "I built a scheduling app with React Native."
        model = Mock(side_effect=[[{"question": 0, "facts": [0], "answer": value}], [0]])
        label = "Describe a project you built with React Native and share its repository link."
        answer, proof = screening.infer([{"label": label, "type": "textarea"}], PROFILE, cv, model)[label]
        self.assertEqual(answer, value + "\nhttps://github.com/example/schedule")
        self.assertIn("mobile app", proof)
        self.assertNotIn("https://github.com", model.call_args_list[0].args[0])

    def test_existing_block_resumes_and_partial_block_keeps_evidence(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        agent.prepare(db)
        db.execute("CREATE TABLE applied(key,status)")
        workflow.prepare(db)
        for url, labels in (("one", [ELIGIBILITY]), ("two", [ELIGIBILITY, "Can you work nights?"])):
            agent.put(db, {"url": url, "key": url}, "needs_you", "", [{"label": q, "missing": True} for q in labels])
        with (
            patch("jobhunter.outreach.profile", return_value=PROFILE),
            patch("jobhunter.tailor.master", return_value={"cv": CV}),
            patch("jobhunter.llm.enabled", return_value=False),
        ):
            screening.review(db, lambda _: None)
            self.assertEqual(screening.saved(db, "one")[ELIGIBILITY][0], "Yes")
        rows = dict(db.execute("SELECT url,status FROM queue"))
        self.assertEqual(rows, {"one": "review", "two": "needs_you"})
        plan = json.loads(db.execute("SELECT plan FROM queue WHERE url='two'").fetchone()[0])
        self.assertIn("Computer Science", plan[0]["evidence"])
        self.assertTrue(plan[1]["missing"])
