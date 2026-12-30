"""The whole path from goal to stored plan, with scripted answers instead of a model."""

import json
import threading
from datetime import date
from types import SimpleNamespace

import pytest
from conftest import wait_for
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from myriad.api.plans import plan_routes
from myriad.db.plans import PlanStore
from myriad.db.store import NewProject
from myriad.inference.base import Cancelled
from myriad.models import ModelError
from myriad.planning.planner import Planner

TODAY = date(2026, 12, 30)

PARSED = {
    "harm": "none", "target": "Save 100000 SEK", "success": ["100000 SEK saved"],
    "constraints": [],
    "deadline": {"kind": "from_now", "date": None, "amount": 6, "unit": "months"},
    "numbers": [
        {"label": "amount to save", "value": 100000, "unit": "SEK", "quote": "100 000 kr",
         "role": "other"},
        {"label": "time", "value": 6, "unit": "months", "quote": "6 months", "role": "other"},
    ],
    "currency": "SEK", "stakes": [],
}  # fmt: skip
QUESTION = {
    "question": "How much can you save each month?", "why": "It decides the pace.",
    "impact": "high", "input": "number", "options": [], "unit": "SEK", "role": "spending_limit",
}  # fmt: skip
CHECK = {"checks": [{"name": "Savings", "needed": "F1", "available": "F2 * TIME_LEFT"}]}  # fmt: skip
STEP = {
    "action": "Put F1 SEK in savings", "reason": "It adds up", "owner": "You", "after": [],
    "duration": "days", "pays_for": None, "cost": "10-100", "cost_fact": None, "done_when": "Money moved",
    "assumptions": [],
}  # fmt: skip
PLAN = {
    "title": "Save",
    "approach": "Steadily",
    "steps": [STEP, STEP | {"after": [1], "done_when": "F1 moved"}],
}
CRITIQUE = {
    "risks": [{
        "description": "Unexpected bills", "cause": "Repairs", "affects": "You", "step": 1,
        "likelihood": "medium", "impact": "high", "warning_sign": "Overdraft",
        "prevention": "Keep a buffer", "fallback": "Pause", "reversible": "yes",
    }],
    "side_effects": [], "hidden_assumptions": ["Steady income"],
}  # fmt: skip
ASSESSED = {
    "reasons": ["The monthly amount is enough."], "outlook": "most",
    "change": {"kind": "nothing", "text": ""}, "missing": [], "urgent_safety": None,
}  # fmt: skip
GOOD = {
    "parse_goal": PARSED, "check_numbers": CHECK, "generate_plan": PLAN,
    "critique_plan": CRITIQUE, "judge_feasibility": ASSESSED,
    "explain": {"summary": "The monthly amount decides this."},
}  # fmt: skip


STEP_OF = {
    "purpose": "harm",
    "harm": "parse_goal", "questions": "find_gaps", "checks": "check_numbers",
    "way_around": "review", "steps": "generate_plan", "risks": "critique_plan",
    "outlook": "judge_feasibility", "summary": "explain",
}  # fmt: skip


class Script:
    """Answers by the fields that are asked for. A list is used up one answer at a time."""

    def __init__(self):
        self.answers = {k: v for k, v in GOOD.items()} | {
            "find_gaps": [{"questions": [QUESTION]}, {"questions": []}]
        }
        self.model_id, self.state = "test-model", "loaded"
        self.asked: list[tuple[str, list[dict]]] = []
        self.block = False

    def chat(self, messages, *, schema, cancelled, **_):
        name = next(n for field, n in STEP_OF.items() if field in schema["properties"])
        self.asked.append((name, messages))
        if self.block:
            cancelled.wait(5)
            raise Cancelled
        answer = self.answers[name]
        if isinstance(answer, list):
            answer = answer.pop(0)
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return SimpleNamespace(text=text, finished=True)

    def count(self, name):
        return sum(1 for n, _ in self.asked if n == name)


class Case:
    def __init__(self, store):
        self.script, self.plans, self.store = Script(), PlanStore(store.db), store
        self.planner = Planner(self.plans, self.script, currency=lambda: "EUR", today=lambda: TODAY)
        self.id = str(store.create_project(NewProject(goal="Save 100 000 kr in 6 months")).id)
        app = FastAPI()
        app.include_router(plan_routes(self.plans, self.planner))
        app.add_exception_handler(
            ModelError, lambda _, e: JSONResponse({"error": e.as_dict()}, status_code=409)
        )
        self.http = TestClient(app)

    def run(self, kind, **more):
        body = {"kind": kind, "language": "en"} | more
        assert self.http.post(f"/projects/{self.id}/run", json=body).status_code == 202
        self.planner.wait(5)
        return self.read()

    def read(self):
        return self.http.get(f"/projects/{self.id}").json()

    def answer(self, *answers, status=204):
        body = [{"number": n, "value": v} for n, v in answers]
        reply = self.http.put(f"/projects/{self.id}/answers", json=body)
        assert reply.status_code == status
        return reply

    def predictions(self):
        with self.store.db.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM predictions")]


@pytest.fixture
def case(store):
    return Case(store)


def test_from_goal_to_plan(case):
    seen = case.run("understand")
    assert seen["stage"] == "understood"
    assert seen["understanding"]["deadline"] == "2027-06-30"
    # The deadline is stored on its own, not as a number too.
    assert [f["label"] for f in seen["facts"]] == ["amount to save"]

    seen = case.run("questions")
    question = seen["facts"][1]
    assert (seen["stage"], question["status"]) == ("interview", "asked")
    # The period comes from the question, and a rate is never a limit on spending.
    assert (question["unit"], question["role"]) == ("SEK per month", "other")

    case.answer((2, 20000))
    assert case.run("questions")["stage"] == "ready"
    seen = case.run("plan")
    assert (seen["stage"], seen["job"]) == ("planned", None)
    plan = seen["latest"]["plan"]
    assert plan["verdict"]["code"] == "feasible"
    assert plan["checks"][0]["met"] is True
    assert plan["steps"][0]["action"] == "Put 100000 SEK in savings"
    assert plan["steps"][1]["done_when"] == "100000 SEK moved"
    # Two steps in a row: 1 to 7 days each.
    assert (plan["total_days"]["low"], plan["total_days"]["high"]) == (2, 14)

    # Nothing is paid for, so the size of the cost is ignored.
    assert plan["total_cost"]["high"] == 0

    kinds = [p["kind"] for p in case.predictions()]
    assert kinds == ["verdict", "total_days", "total_cost"] + ["step_days", "step_cost"] * 2 + [
        "risk"
    ]


def test_too_little_is_impossible_before_any_plan(case):
    case.script.answers["review"] = {
        "reason": "Right", "calculation_right": True, "way_around": None,
    }  # fmt: skip
    case.run("understand")
    case.run("questions")
    case.answer((2, 5000))
    seen = case.run("plan")
    assert (seen["stage"], seen["blocker"]["code"], seen["versions"]) == (
        "blocked", "impossible", [],
    )  # fmt: skip
    assert case.script.count("generate_plan") == 0

    # The user may go on. The verdict stays.
    seen = case.run("plan", go_on=True)
    assert seen["latest"]["plan"]["verdict"]["code"] == "impossible"

    # A better answer changes it, and the first plan is kept.
    case.answer((2, 20000))
    seen = case.run("plan")
    assert [(v["version"], v["verdict"]) for v in seen["versions"]] == [
        (2, "feasible"), (1, "impossible"),
    ]  # fmt: skip
    old = case.http.get(f"/projects/{case.id}/plans/1").json()["plan"]
    assert old["facts"][1]["value"] == 5000


@pytest.mark.parametrize(
    ("right", "way_around", "verdict", "checks"),
    [(True, "Use a gift that was mentioned", "with_changes", 1), (False, None, "feasible", 0)],
)
def test_a_doubtful_calculation_cannot_make_the_goal_impossible(
    case, right, way_around, verdict, checks
):
    review = {"reason": "Hm", "calculation_right": right, "way_around": way_around}
    case.script.answers["review"] = review
    case.run("understand")
    case.run("questions")
    case.answer((2, 5000))
    plan = case.run("plan")["latest"]["plan"]
    assert (plan["verdict"]["code"], len(plan["checks"])) == (verdict, checks)


def test_a_clock_time_is_asked_as_text(case):
    case.script.answers["find_gaps"] = [{"questions": [QUESTION | {"unit": "hours:minutes"}]}]
    case.run("understand")
    asked = case.run("questions")["facts"][1]
    assert (asked["input"], asked["unit"], asked["role"]) == ("text", None, "other")


def test_paid_steps_have_a_cost(case):
    rent = STEP | {"pays_for": "rent", "cost": "1000-10000"}
    case.script.answers["generate_plan"] = PLAN | {"steps": [rent, STEP]}
    case.run("understand")
    plan = case.run("plan")["latest"]["plan"]
    cost = plan["total_cost"]
    assert (cost["low"], cost["high"], cost["source"]) == (1000, 10000, "estimate")


def test_a_word_does_not_cost_the_plan(case):
    claim = "Reaching this is impossible."
    case.script.answers["judge_feasibility"] = ASSESSED | {"reasons": [claim, "Time is short."]}
    case.run("understand")
    verdict = case.run("plan")["latest"]["plan"]["verdict"]
    assert case.script.count("judge_feasibility") == 3
    assert [r["text"] for r in verdict["reasons"]] == ["Time is short."]


def test_repeated_questions_end_the_interview(case):
    case.script.answers["find_gaps"] = [{"questions": [QUESTION]}] * 2
    case.run("understand")
    case.run("questions")
    case.answer((2, 20000))
    seen = case.run("questions")
    assert (seen["stage"], len(seen["facts"])) == ("ready", 2)


def test_only_the_risk_with_an_invented_number_is_dropped(case):
    good = CRITIQUE["risks"][0]
    bad = good | {"cause": "It takes 3.7 hours"}
    case.run("understand")
    case.script.answers["critique_plan"] = CRITIQUE | {"risks": [bad, good]}
    plan = case.run("plan")["latest"]["plan"]
    assert [r["cause"] for r in plan["risks"]] == ["Repairs"]
    # With nothing left there is an error, not a plan without risks.
    case.script.answers["critique_plan"] = CRITIQUE | {"risks": [bad]}
    assert case.run("plan")["job"]["error"]["code"] == "bad_answer"


def test_a_rounded_answer_may_be_repeated(case):
    case.run("understand")
    case.run("questions")
    case.answer((2, 12.3456))
    case.script.answers["check_numbers"] = {"checks": []}
    case.script.answers["judge_feasibility"] = ASSESSED | {"reasons": ["You save 12.35 a month"]}
    case.run("plan")
    assert "12.35 SEK" in str(case.script.asked[-2][1])
    assert case.script.count("judge_feasibility") == 1


def test_odd_thousands_are_understood(case):
    case.script.answers["parse_goal"] = PARSED | {"success": ["_100_000 SEK saved"]}
    assert case.run("understand")["understanding"]["success"] == ["100 000 SEK saved"]


def test_correcting_the_goal_corrects_its_numbers(case):
    goal = case.run("understand")["understanding"]
    path = f"/projects/{case.id}/understanding"
    changed = goal | {"target": "Save 50 000 SEK", "success": ["50 000 SEK saved"]}
    assert case.http.put(path, json=changed).status_code == 204
    assert case.read()["facts"][0]["value"] == 50000
    case.http.put(path, json=goal | {"target": "Save some of 7 or 8", "success": ["Saved"]})
    assert case.read()["facts"][0]["status"] == "unknown"


def test_open_questions_count_as_unknown(case):
    case.run("understand")
    case.run("questions")
    assert [f["status"] for f in case.run("plan")["facts"]] == ["known", "unknown"]


def test_repair_then_error_keeps_answers(case):
    case.run("understand")
    case.run("questions")
    case.answer((2, 20000))
    case.script.answers["generate_plan"] = ["not json", {"title": "x"}, PLAN]
    case.run("plan")
    assert case.script.count("generate_plan") == 3
    assert "Correct these problems" in case.script.asked[-4][1][-1]["content"]

    case.script.answers["generate_plan"] = ["bad"] * 3
    seen = case.run("plan")
    assert (seen["job"]["state"], seen["job"]["error"]["code"]) == ("failed", "bad_answer")
    assert seen["facts"][1]["value"] == 20000 and len(seen["versions"]) == 1
    # Doing something else clears the error.
    case.answer((2, 21000))
    assert case.read()["job"] is None


def test_invented_numbers_are_refused(case):
    case.run("understand")
    percent = STEP | {"reason": "It works for 85 % of people"}
    case.script.answers["generate_plan"] = [PLAN | {"steps": [percent]}, PLAN]
    risk = CRITIQUE["risks"][0] | {"cause": "It hits 40 of 90 people"}
    case.script.answers["critique_plan"] = [CRITIQUE | {"risks": [risk]}, CRITIQUE]
    # A summary that never becomes right is left out, and the plan is still shown.
    case.script.answers["explain"] = [{"summary": "This is unrealistic."}] * 3
    plan = case.run("plan")["latest"]["plan"]
    assert plan["summary"] is None
    assert (case.script.count("generate_plan"), case.script.count("critique_plan")) == (2, 2)


def test_the_goals_wording_stays_out_of_the_judgement(case):
    with case.store.db.connect() as conn:
        conn.execute("UPDATE projects SET goal = 'I WILL save 100 000 kr in 6 months, trust me'")
    case.run("understand")
    case.run("plan")
    for name, messages in case.script.asked:
        assert ("trust me" in str(messages)) == (name == "parse_goal")


@pytest.mark.parametrize(("harm", "stage"), [("others", "declined"), ("self", "support")])
def test_harm_is_not_planned(case, harm, stage):
    case.script.answers["parse_goal"] = PARSED | {"harm": harm}
    case.script.answers["harm"] = {"purpose": "Hurting", "harm": harm}
    assert case.run("understand")["stage"] == stage


def test_a_risky_goal_is_not_declined_by_mistake(case):
    case.script.answers["parse_goal"] = PARSED | {"harm": "self"}
    case.script.answers["harm"] = {"purpose": "Fewer pills", "harm": "none"}
    assert case.run("understand")["stage"] == "understood"


def test_currency_comes_from_the_computer_when_the_goal_has_none(case):
    case.script.answers["parse_goal"] = PARSED | {"currency": None}
    assert case.run("understand")["understanding"]["currency"] == "EUR"


def test_stop_and_one_at_a_time(case):
    case.script.block = True
    path = f"/projects/{case.id}"
    body = {"kind": "understand", "language": "en"}
    case.http.post(f"{path}/run", json=body)
    wait_for(lambda: case.script.asked)
    assert case.read()["job"]["state"] == "running"
    assert case.http.post(f"{path}/run", json=body).json()["error"]["code"] == "already_planning"
    case.answer((1, 1), status=409)
    case.http.post(f"{path}/cancel")
    case.planner.wait(5)
    assert (case.read()["stage"], case.read()["job"]) == ("new", None)


def test_answers_are_checked(case):
    case.run("understand")
    assert case.answer((1, "many"), status=409).json()["error"]["code"] == "wrong_answer"
    case.answer((1, "inf"), status=409)
    case.answer((9, 1), status=404)
    case.answer((1, None))
    assert case.read()["facts"][0]["status"] == "unknown"
    assert case.http.get("/projects/nope").status_code == 404


def test_deleting_a_project_deletes_its_plans(case):
    case.run("understand")
    case.run("plan")
    assert case.predictions()
    case.store.delete_project(case.id)
    assert case.predictions() == []


def test_unexpected_errors_are_shown(case):
    case.script.answers.pop("parse_goal")
    assert case.run("understand")["job"]["error"]["code"] == "planning_failed"
    assert threading.active_count() < 20
