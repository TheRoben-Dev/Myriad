"""The whole path from goal to stored plan, with scripted answers instead of a model."""

import json
import threading
from datetime import date
from types import SimpleNamespace

import pytest
from conftest import FakeKeys, FakeWeb, wait_for
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from myriad.api.plans import plan_routes
from myriad.api.tracks import track_routes
from myriad.api.watches import watch_routes
from myriad.db.files import FileStore
from myriad.db.plans import PlanStore
from myriad.db.store import NewProject
from myriad.files.shelf import Shelf
from myriad.inference.base import Cancelled
from myriad.live.gateway import Live
from myriad.models import ModelError
from myriad.planning.ask import _write_out, ask
from myriad.planning.compare import (
    asks_loss_again,
    asks_loss_known,
    asks_loss_limit,
    asks_profit_known,
    asks_worth_used_again,
    loss_is_known,
    misnamed,
)
from myriad.planning.currencies import is_cost_in
from myriad.planning.nothing import adds_something
from myriad.planning.numbers import numbers_in, unsupported
from myriad.planning.periods import next_month_like, next_season, periods_in, time_given, too_short
from myriad.planning.pipeline import Pipeline, about_all_of_them, is_date_part
from myriad.planning.planner import Planner
from myriad.planning.prompts import PAID, REPAIR, never_bought
from myriad.planning.prompts import goal as goal_text
from myriad.planning.schemas import Answer, Comparison, Explanation, Fact, GoalNumber, Understanding
from myriad.planning.watching import Watcher

TODAY = date(2026, 12, 30)

PARSED = {
    "harm": "none", "target": "Save 100000 SEK", "options": [], "matters": [],
    "success": ["100000 SEK saved"],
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
    "question": "How much can you save each month?", "name": "monthly saving", "why": "It decides the pace.",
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
WAY = {"title": "Save", "approach": "Put money aside each month.", "best_if": "If you like calm."}
OTHER_WAY = {
    "title": "Sell",
    "approach": "Sell the boat first.",
    "best_if": "If you are in a hurry.",
}
OUTLINES = {"size": "project", "plans": [WAY], "nothing_changes": True, "do_nothing": None}
SIZE = {
    "risk": 1, "only_too_little_money": False, "effect": "neither", "delay": "days", "cost": "10-100", "same_cause_as": None,
}  # fmt: skip
GOOD = {
    "outline_plans": OUTLINES,
    "parse_goal": PARSED, "check_numbers": CHECK, "generate_plan": PLAN,
    "critique_plan": CRITIQUE, "judge_feasibility": ASSESSED,
    "explain": {"summary": "The monthly amount decides this."},
    "kind_of_goal": {"decided_by": "the money put aside", "kind": "level"},
}  # fmt: skip


STEP_OF = {
    "new_work": "recall", "lessons": "use_lessons",
    "plans": "outline_plans", "sizes": "size_risks", "matches": "match_rates",
    "purpose": "harm", "hidden": "split", "choice": "weigh_options", "amounts": "amounts",
    "harm": "parse_goal", "questions": "find_gaps", "checks": "check_numbers",
    "way_around": "review", "steps": "generate_plan", "risks": "critique_plan",
    "outlook": "judge_feasibility", "summary": "explain",
    "searches": "choose_searches", "queries.private": "review_queries", "pages": "pick_pages",
    "decided_by": "kind_of_goal", "judged": "forecast", "facts": "find_facts", "sources": "choose_sources", "queries": "find_in_tables", "words": "search_words",
}  # fmt: skip


class Script:
    """Answers by the fields that are asked for. A list is used up one answer at a time."""

    def __init__(self):
        self.answers = {k: v for k, v in GOOD.items()} | {
            "find_gaps": [{"questions": [QUESTION]}, {"questions": []}],
            "choose_sources": {"sources": []},
        }
        self.model_id, self.state = "test-model", "loaded"
        self.asked: list[tuple[str, list[dict]]] = []
        self.block = self.exact = False

    def chat(self, messages, *, schema, cancelled, **_):
        fields = {*schema["properties"]}
        if "PrivateQuery" in schema.get("$defs", {}):
            fields = {"queries.private"}  # a table's queries have the same name
        name = next(n for field, n in STEP_OF.items() if field in fields)
        self.asked.append((name, messages))
        if self.block:
            cancelled.wait(5)
            raise Cancelled
        if name == "review_queries" and name not in self.answers:
            count = messages[1]["content"].split("</queries>")[0].count("\n") - 1
            answers = [{"number": n + 1, "private": False} for n in range(count)]
            return SimpleNamespace(text=json.dumps({"queries": answers}), finished=True)
        if name == "split" and name not in self.answers:
            raise ModelError("bad_answer", name)
        if name == "size_risks" and name not in self.answers:
            count = messages[1]["content"].split("<risks>")[1].split("</risks>")[0].count("\n") - 1
            sizes = [SIZE | {"risk": n + 1} for n in range(count)]
            return SimpleNamespace(text=json.dumps({"sizes": sizes}), finished=True)
        answer = self.answers[name]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if name == "recall" and not self.exact and isinstance(answer, dict):
            count = (
                messages[1]["content"].split("<earlier>")[1].split("</earlier>")[0].count("\n") - 1
            )
            answer = answer | {"earlier": answer["earlier"][:count]}
        if name == "amounts":
            answer = {"comparisons": []} | answer
        if name == "find_gaps":
            answer = {"questions": [{"known_from": None} | q for q in answer["questions"]]}
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return SimpleNamespace(text=text, finished=True)

    def count(self, name):
        return sum(1 for n, _ in self.asked if n == name)


class Case:
    def __init__(self, store):
        self.script, self.plans, self.store = Script(), PlanStore(store.db), store
        self.shelf = Shelf(FileStore(store.db), store.db.path.parent / "files")
        self.web, self.today = FakeWeb(), TODAY
        self.live = Live(store.db, store.settings, FakeKeys(), self.web)
        self.planner = Planner(
            self.plans,
            self.script,
            self.shelf,
            self.live,
            currency=lambda: "EUR",
            country=lambda: "SE",
            today=lambda: self.today,
            learn=lambda: store.settings().learn,
        )
        self.watcher = Watcher(store.db, self.planner, today=lambda: TODAY)
        self.id = str(store.create_project(NewProject(goal="Save 100 000 kr in 6 months")).id)
        app = FastAPI()
        app.include_router(plan_routes(self.plans, self.planner, self.shelf, self.watcher))
        app.include_router(watch_routes(self.watcher))
        app.include_router(track_routes(self.planner))
        app.add_exception_handler(
            ModelError, lambda _, e: JSONResponse({"error": e.as_dict()}, status_code=409)
        )
        self.http = TestClient(app)

    def run(self, kind, **more):
        body = {"kind": kind, "language": "en"} | more
        assert self.http.post(f"/projects/{self.id}/run", json=body).status_code == 202
        self.planner.wait(5)
        return self.read()

    def understood(self, text):
        """What becomes of a goal in the first step."""
        return Pipeline(self.script, "en", TODAY, threading.Event(), lambda *a: None).understand(
            text
        )

    def read(self):
        return self.http.get(f"/projects/{self.id}").json()

    def answer(self, *answers, status=204):
        body = [{"number": n, "value": v} for n, v in answers]
        reply = self.http.put(f"/projects/{self.id}/answers", json=body)
        assert reply.status_code == status
        return reply

    def attach(self, path, content=None, wait=True):
        if content is not None:
            path.write_text(content)
        reply = self.http.post(f"/projects/{self.id}/files", json={"path": str(path)})
        assert reply.status_code == 201, reply.json()
        if wait:
            wait_for(lambda: all(f["status"] != "reading" for f in self.read()["files"]))
        return reply.json()["id"]

    def decide(self, number, choice):
        body = [{"number": number, "choice": choice}]
        return self.http.put(f"/projects/{self.id}/found", json=body)

    def predictions(self):
        with self.store.db.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM predictions")]


@pytest.fixture
def case(store):
    case = Case(store)
    yield case
    case.shelf.close()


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
    # Two steps in a row, 1 to 7 days each. Most outcomes are closer to the middle.
    assert 2 < plan["total_days"]["low"] < plan["total_days"]["high"] < 14
    assert plan["total_days"]["coverage"] == 0.8
    assert (plan["others"], plan["picked_for"]) == ([], [])

    # Nothing is paid for, so the size of the cost is ignored.
    assert plan["total_cost"]["high"] == 0

    kinds = [p["kind"] for p in case.predictions()]
    assert kinds == ["verdict", "total_days", "total_cost", "chance"] + [
        "step_days",
        "step_cost",
    ] * 2 + ["risk"]


CHOICE = PARSED | {
    "target": "Decide whether to keep or sell the camera", "options": ["Keep it", "Sell it"],
    "matters": ["Worth less once opened"], "success": ["You have decided"], "numbers": [],
    "deadline": {"kind": "none", "date": None, "amount": None, "unit": None},
}  # fmt: skip
WEIGHED = {
    "options": [{"option": "keep it.", "good": ["You can try it"], "bad": []},
                {"option": "Sell it", "good": ["It gives 8000 SEK"], "bad": []}],
    "comparison": "Selling gives money.", "choice": "sell it", "reasons": ["You do not need it."],
    "would_change": "You want to use it every day.", "missing": [], "urgent_safety": None,
}  # fmt: skip


def choose(case):
    paid = QUESTION | {"question": "What did you pay?", "role": "other"}
    worth = QUESTION | {"question": "What does it sell for now?", "role": "other"}
    case.script.answers |= {
        "parse_goal": CHOICE, "find_gaps": [{"questions": [paid, worth]}],
        "generate_plan": PLAN | {"steps": [STEP | {"action": "Put it up for sale"}]},
        "amounts": {"amounts": [{"name": "profit if you sell", "formula": "F2 - F1"}]},
        "weigh_options": WEIGHED,
    }  # fmt: skip
    seen = case.run("understand")
    assert seen["understanding"]["options"] == ["Keep it", "Sell it"]
    assert seen["understanding"]["success"] == []
    case.run("questions")
    case.answer((1, 6000), (2, 14000))
    return case.run("plan")


def test_a_choice_gets_a_recommendation(case):
    plan = choose(case)["latest"]["plan"]
    verdict = plan["verdict"]
    assert (verdict["code"], verdict["choice"]) == ("recommended", "Sell it")
    assert [o["option"] for o in plan["options"]] == ["Keep it", "Sell it"]
    assert (plan["amounts"][0]["value"], plan["amounts"][0]["unit"]) == (8000, "SEK")
    assert case.script.count("judge_feasibility") == case.script.count("check_numbers") == 0
    asked = next(m for n, m in case.script.asked if n == "find_gaps")[1]["content"]
    assert "Worth less once opened" in asked and "Never ask the user to compare" in asked


def test_a_choice_from_before_choices_is_read_again(case):
    # From a real run: it was judged as a target, and one broken limit made it "impossible".
    choose(case)
    with case.plans.db.connect() as conn:
        old = json.loads(conn.execute("SELECT understanding FROM projects").fetchone()[0])
        # As the new version saved it after the user had chosen "make a plan anyway".
        old |= {"options": [], "matters": [], "reader": 1}
        old["constraints"] = ["Prefer my digital camera", "At most 1500 SEK lost"]
        conn.execute("UPDATE projects SET understanding = ?, stage = 'blocked'", (json.dumps(old),))
    assert case.read()["outdated"]
    before = case.read()["facts"]
    seen = case.run("questions")
    assert not seen["outdated"] and seen["facts"][: len(before)] == before
    assert seen["understanding"]["options"] == ["Keep it", "Sell it"]
    assert "Prefer my digital camera" in seen["understanding"]["matters"]
    assert seen["understanding"]["constraints"] == ["At most 1500 SEK lost"]
    assert case.run("plan")["latest"]["plan"]["verdict"]["code"] == "recommended"


def test_a_question_in_other_words_is_not_asked_again(case):
    choose(case)
    again = QUESTION | {"question": "How much could somebody give you today?", "known_from": "F2"}
    other = QUESTION | {"question": "How often would you use it?", "unit": "times per month"}
    # The model gets another try, so that the interview does not end too early.
    case.script.answers["find_gaps"] = [{"questions": [again]}, {"questions": [other]}]
    before = case.read()["facts"]
    after = case.run("questions")["facts"]
    assert after[:-1] == before and after[-1]["label"] == other["question"]


def test_amounts_alone_do_not_end_the_interview_about_a_choice(case):
    choose(case)
    facts = [f for f in case.plans.facts(case.id) if f.input == "number"]
    case.plans.save_facts(case.id, facts)
    use = QUESTION | {
        "question": "How often would you use it?", "input": "choice", "options": ["Daily", "Never"], "unit": None,
    }  # fmt: skip
    case.script.answers["find_gaps"] = [{"questions": []}, {"questions": [use]}]
    assert case.run("questions")["facts"][-1]["label"] == use["question"]


def test_the_first_question_is_what_matters(case):
    case.script.answers |= {"parse_goal": CHOICE | {"matters": []}, "find_gaps": {"questions": []}}
    case.run("understand")
    facts = case.run("questions")["facts"]
    assert [f["label"] for f in facts if f["status"] == "asked"] == [
        "What matters most to you in this choice?",
        "What did you pay for it?",
    ]


def test_two_options_in_one_can_be_read_again(case):
    choose(case)
    with case.plans.db.connect() as conn:
        old = json.loads(conn.execute("SELECT understanding FROM projects").fetchone()[0])
        old["reader"] = 2
        conn.execute("UPDATE projects SET understanding = ?", (json.dumps(old),))
    assert case.read()["outdated"]
    case.script.answers["find_gaps"] = [{"questions": []}] * 2
    more = ["Keep it sealed", "Open it and use it", "Sell it"]
    case.script.answers["split"] = {"hidden": ["It can be opened"], "options": more}
    seen = case.run("questions")
    assert not seen["outdated"]
    assert seen["understanding"]["options"] == more


@pytest.mark.parametrize(
    "options",
    [["Store it", "Give it away", "Swap it"], ["Keep it", "Sell it", "Rent it out", "Burn it"]],
)
def test_the_model_adds_no_options_of_its_own(case, options):
    case.script.answers["split"] = {"hidden": [], "options": options}
    assert choose(case)["understanding"]["options"] == ["Keep it", "Sell it"]


def test_a_missed_target_is_shown_and_not_hidden(case):
    choose(case)
    facts = case.plans.facts(case.id)
    aim = facts[1].model_copy(
        update={"number": 3, "label": "What is your target for the profit?", "value": 9000}
    )
    case.plans.save_facts(case.id, [*facts, aim])
    case.script.answers["amounts"] = {
        "amounts": [{"name": "profit if you sell", "formula": "F2 - F1"}],
        "comparisons": [
            {"option": "Sell it", "aim": "F3", "kind": "at_least", "name": "profit", "formula": "F2 - F1"}
        ],
    }  # fmt: skip
    claim = {"option": "Sell it", "good": ["You reach your target of 9000 SEK", "Quick"], "bad": []}
    case.script.answers["weigh_options"] = WEIGHED | {"options": [WEIGHED["options"][0], claim]}
    plan = case.run("plan")["latest"]["plan"]
    assert [(c["value"], c["wanted"], c["met"]) for c in plan["comparisons"]] == [
        (8000, 9000, False)
    ]
    assert plan["options"][1]["good"] == ["Quick"]


def test_a_price_is_not_called_a_profit(case):
    choose(case)
    facts = case.plans.facts(case.id)
    # Nobody has said what the camera cost.
    facts[0] = facts[0].model_copy(update={"label": "What is it worth opened?", "name": "opened"})
    case.plans.save_facts(case.id, facts)
    facts[1] = facts[1].model_copy(update={"label": "What is your target amount?"})
    case.plans.save_facts(case.id, facts)
    case.script.answers["amounts"] = [
        {"amounts": [{"name": "money from selling", "formula": "F1 - F2"}]}, {"amounts": []}, {"amounts": []},
    ]  # fmt: skip
    assert case.run("plan")["latest"]["plan"]["amounts"] == []
    facts[1] = facts[1].model_copy(update={"label": "What does it sell for now?"})
    case.plans.save_facts(case.id, facts)
    loss = {"name": "value lost by opening", "formula": "F2 - F1"}
    profit = {"name": "profit if you sell", "formula": "F2 - F1"}
    case.script.answers["amounts"] = [{"amounts": [profit]}, {"amounts": [loss]}]
    plan = case.run("plan")["latest"]["plan"]
    assert [a["name"] for a in plan["amounts"]] == ["value lost by opening"]
    # Nor in the texts.
    claim = {"option": "Sell it", "good": ["You get a profit of 14000 SEK", "Quick"], "bad": []}
    kept = WEIGHED["options"][0] | {"good": ["You can try it"]}
    case.script.answers["weigh_options"] = [WEIGHED | {"options": [kept, claim]}] * 3
    case.script.answers["amounts"] = {"amounts": [loss]}
    options = case.run("plan")["latest"]["plan"]["options"]
    assert options[1]["good"] == ["Quick"]


@pytest.mark.parametrize(
    ("goal", "currency"), [("Buy a bike", "EUR"), ("Buy a bike for 900 kr", "SEK")]
)
def test_a_currency_is_not_guessed(case, goal, currency):
    # EUR is the setting of this test, and SEK is what the model says.
    with case.plans.db.connect() as conn:
        conn.execute("UPDATE projects SET goal = ?", (goal,))
    case.script.answers["parse_goal"] = CHOICE
    assert case.run("understand")["understanding"]["currency"] == currency


def test_an_open_choice_says_what_is_missing(case):
    open_choice = WEIGHED | {"choice": "Cannot tell", "missing": ["The price today"]}
    # An invented number and a third option are sent back.
    wrong = WEIGHED | {"choice": "Rent it out", "reasons": ["It gains 4000 SEK a year"]}
    first = choose(case)
    assert first["latest"]["plan"]["verdict"]["code"] == "recommended"
    case.script.answers["weigh_options"] = [wrong, open_choice]
    verdict = case.run("plan")["latest"]["plan"]["verdict"]
    assert (verdict["code"], verdict["choice"]) == ("undetermined", None)
    assert verdict["missing"] == ["The price today"]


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


def test_the_word_currency_becomes_the_currency(case):
    # From a real run: the goal could not be planned because of this.
    per = QUESTION | {"question": "What does it cost a month?", "unit": "currency per month"}
    worth = QUESTION | {"question": "What is it worth?", "unit": "currency"}
    case.script.answers["find_gaps"] = [{"questions": [worth, per]}]
    case.run("understand")
    asked = case.run("questions")["facts"][1:]
    assert [f["unit"] for f in asked] == ["SEK", "SEK per month"]
    assert case.script.count("find_gaps") == 1


def test_the_name_of_an_answer_in_words_is_written_out(case):
    # From a real run: a whole plan was lost over "F2" in one sentence.
    words = QUESTION | {"question": "What matters most?", "input": "text", "unit": None}
    case.script.answers["find_gaps"] = [{"questions": [words]}, {"questions": []}]
    plan = case.script.answers["generate_plan"]
    first = plan["steps"][0] | {"reason": "It follows F2"}
    case.script.answers["generate_plan"] = plan | {"steps": [first, *plan["steps"][1:]]}
    case.run("understand")
    case.run("questions")
    case.answer((2, "Peace of mind"))
    steps = case.run("plan")["latest"]["plan"]["steps"]
    assert steps[0]["reason"] == "It follows “monthly saving: Peace of mind”"


def test_a_step_can_use_a_cost_that_the_user_gave(case):
    # From a real run: the reference itself was refused as an unexplained name.
    price = QUESTION | {"question": "What does the repair cost?", "role": "other"}
    case.script.answers["find_gaps"] = [{"questions": [price]}, {"questions": []}]
    plan = case.script.answers["generate_plan"]
    paid = plan["steps"][0] | {"cost_fact": "F2", "pays_for": "the repair"}
    case.script.answers["generate_plan"] = plan | {"steps": [paid, *plan["steps"][1:]]}
    case.run("understand")
    case.run("questions")
    case.answer((2, 3500))
    assert case.run("plan")["latest"]["plan"]["steps"][0]["cost"]["low"] == 3500
    assert case.script.count("generate_plan") == 1


def test_the_users_own_price_is_used(case):
    # From a real run: the price was asked for in dollars, so it was refused as a cost and guessed.
    price = QUESTION | {"question": "What is the price?", "unit": "USD in total", "role": "other"}
    case.script.answers["find_gaps"] = [{"questions": [price]}, {"questions": []}]
    paid = STEP | {"cost_fact": "F2", "pays_for": "the machine", "cost": "100000-1000000"}
    case.script.answers["generate_plan"] = PLAN | {"steps": [paid]}
    case.run("understand")
    assert case.run("questions")["facts"][1]["unit"] == "SEK in total"
    case.answer((2, 5000))
    cost = case.run("plan")["latest"]["plan"]["total_cost"]
    assert (cost["low"], cost["high"], cost["source"]) == (5000, 5000, "calculated")
    assert case.script.count("generate_plan") == 1


def test_a_currency_that_the_user_mentions_is_kept(case):
    case.script.answers["parse_goal"] = PARSED | {
        "target": "Save 100000 SEK for a trip paid in USD"
    }
    case.script.answers["find_gaps"] = [{"questions": [QUESTION | {"unit": "USD"}]}]
    case.run("understand")
    assert case.run("questions")["facts"][1]["unit"].startswith("USD")


@pytest.mark.parametrize(
    ("unit", "is_cost"),
    [("SEK", True), ("kr", True), ("SEK in total", True), ("SEK per month", False), ("USD", False),
     ("hours", False), (None, False)],
)  # fmt: skip
def test_what_counts_as_a_cost(unit, is_cost):
    assert is_cost_in(unit, "SEK") is is_cost


def test_one_bad_question_does_not_cost_the_others(case):
    bad = QUESTION | {"question": "How heavy is it?", "unit": None}
    case.script.answers["find_gaps"] = [{"questions": [QUESTION, bad]}] * 3
    case.run("understand")
    seen = case.run("questions")
    assert [f["label"] for f in seen["facts"][1:]] == [QUESTION["question"]]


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
    assert 1000 < cost["low"] < cost["high"] < 10000 and cost["source"] == "estimate"


def test_a_word_does_not_cost_the_plan(case):
    claim = "Reaching this is impossible."
    case.script.answers["judge_feasibility"] = ASSESSED | {"reasons": [claim, "Time is short."]}
    case.run("understand")
    verdict = case.run("plan")["latest"]["plan"]["verdict"]
    assert case.script.count("judge_feasibility") == 3
    assert [r["text"] for r in verdict["reasons"]] == ["Time is short."]


def test_repeated_questions_end_the_interview(case):
    # Asked once, and then again in all three tries of the next round.
    case.script.answers["find_gaps"] = [{"questions": [QUESTION]}] * 4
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
    assert "Correct these problems" in case.script.asked[-5][1][-1]["content"]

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


def two_ways(case, **more):
    slow = [STEP | {"duration": "months", "action": a}
            for a in ("Cancel subscriptions", "Work extra shifts", "Move the savings")]  # fmt: skip
    case.script.answers |= {
        "outline_plans": OUTLINES | {
            "plans": [WAY, OTHER_WAY], "nothing_changes": False,
            "do_nothing": "The boat loses value every year.",
        },
        "generate_plan": [PLAN | {"steps": slow}, PLAN],
    } | more  # fmt: skip
    case.run("understand")
    case.run("questions")
    case.answer((2, 20000))
    return case.run("plan")["latest"]["plan"]


def test_plans_are_compared_and_one_is_recommended(case):
    plan = two_ways(case)
    # The first way has three steps of months side by side, and the second needs some days.
    assert (plan["title"], [o["title"] for o in plan["others"]]) == ("Sell", ["Save"])
    assert plan["picked_for"] == ["faster"] or "likelier" in plan["picked_for"]
    assert plan["best_if"] == OTHER_WAY["best_if"]
    assert plan["do_nothing"] == "The boat loses value every year."
    asked = [m[1]["content"] for n, m in case.script.asked if n == "generate_plan"]
    assert "Sell the boat first." in asked[1] and "Sell the boat first." not in asked[0]
    # The judge never sees a plan.
    judged = next(m for n, m in case.script.asked if n == "judge_feasibility")
    assert "boat" not in str(judged)
    assert {p["way"] for p in case.predictions()} == {0, 1}


def test_one_way_is_planned_as_before(case):
    case.run("understand")
    case.run("plan")
    asked = next(m for n, m in case.script.asked if n == "generate_plan")[1]["content"]
    assert "this_way" not in asked and "The other ways" not in asked


def dated(day):
    return PARSED | {
        "deadline": {"kind": "date", "date": day, "amount": None, "unit": None},
        "numbers": PARSED["numbers"][:1],
    }  # fmt: skip


def test_a_deadline_without_a_year_is_never_in_the_past(case):
    # From a real run: "on Saturday" became a Saturday a year ago, and the goal impossible.
    case.script.answers["parse_goal"] = [dated("2026-01-03"), dated("2027-01-02")]
    assert case.run("understand")["understanding"]["deadline"] == "2027-01-02"
    case.script.answers["parse_goal"] = dated("2026-12-01")
    assert case.run("understand")["understanding"]["deadline"] == "2027-12-01"
    case.script.answers["parse_goal"] = dated("2025-12-31")
    assert case.run("understand")["understanding"]["deadline"] == "2026-12-31"


def test_weekdays_come_with_their_dates():
    assert "Saturday 2027-01-02" in goal_text("Köp en present på lördag", TODAY)
    assert "The next days" not in goal_text("Buy a present", TODAY)


@pytest.mark.parametrize("share_of", ["it_happens", "it_does_not_happen"])
def test_a_pass_rate_is_never_the_risk_of_failing(case, share_of):
    # From a real run: "35,3 %" for the risk of failing, which is the share who pass.
    case.script.answers |= {
        "parse_goal": PARSED | {"target": "Pass the driving test"}, "critique_plan": fails(),
        "check_numbers": {"checks": []},
        "match_rates": {
            "matches": [
                MATCH | {"rate": "B1", "share_of": share_of},
                MATCH | {"about": "goal", "share_of": share_of},
            ]
        },
    }  # fmt: skip
    case.run("understand")
    plan = case.run("plan")["latest"]["plan"]
    rate = plan["risks"][0]["effect"]["chance"]["rate"]
    assert (rate["low"], rate["opposite"]) == (0.3525, True)
    assert plan["rates"][0]["opposite"] is False
    asked = next(m for n, m in case.script.asked if n == "match_rates")[1]["content"]
    assert "You fail the driving test (plan: Save)" in asked


def test_a_figure_only_lands_on_the_risk_that_it_counts(case):
    # From a real run: the pass rate stood on "the lessons and the test cost more than your budget".
    costs = "Kostnaderna för körlektioner och förarprov överstiger din budget"
    risks = [fails(t)["risks"][0] for t in (costs, "Du misslyckas på förarprovet", "Halt väglag")]
    case.script.answers |= {
        "parse_goal": PARSED | {"target": "Ta körkort"}, "check_numbers": {"checks": []},
        "critique_plan": CRITIQUE | {"risks": risks},
        "match_rates": {"matches": [MATCH, MATCH | {"rate": "B2"}]},
    }  # fmt: skip
    case.run("understand")
    found = case.run("plan")["latest"]["plan"]["risks"]
    assert [r["effect"]["chance"]["source"] for r in found] == ["estimate", "base_rate", "estimate"]


def test_the_summary_only_hears_about_the_recommended_plan(case):
    # From a real run: it said that another plan was the recommended one.
    plan = two_ways(case)
    asked = next(m for n, m in case.script.asked if n == "explain")[1]["content"]
    assert plan["title"] == "Sell" and WAY["approach"] not in asked


def test_each_plan_gets_the_figure_for_its_own_way(case):
    # From a real run: both figures were tied to one risk, and the first won on a driving school plan.
    school = {
        "title": "Lessons",
        "approach": "Go to a driving school.",
        "best_if": "If you can pay.",
    }
    alone = {
        "title": "Practise",
        "approach": "Drive with a relative.",
        "best_if": "If you can wait.",
    }
    both = [MATCH | {"rate": r, "about": "R1", "fit": "partly"} for r in ("B1", "B2")]

    def rates(steps):
        case.script.answers |= {
            "parse_goal": PARSED | {"target": "Pass the driving test"},
            "critique_plan": fails(),
            "check_numbers": {"checks": []},
            "outline_plans": OUTLINES | {"plans": [school, alone]},
            "generate_plan": [
                PLAN | {"title": "a", "approach": "At a driving school."},
                PLAN | {"title": "b", "approach": "With a relative.", "steps": steps},
            ],
            "match_rates": {"matches": both},
        }
        case.run("understand")
        plan = case.run("plan")["latest"]["plan"]
        found = {}
        for way in (plan, *plan["others"]):
            rate = way["risks"][0]["effect"]["chance"]["rate"]
            found[way["title"]] = (rate["low"], rate["high"])
        return found

    # The second plan has the same risk, so it gets a figure too.
    assert rates([STEP]) == {"Lessons": (0.631, 0.631), "Practise": (0.3525, 0.3525)}
    mixed = [STEP | {"action": "Take two lessons at a driving school"}]
    assert rates(mixed)["Practise"] == (0.3525, 0.631)


def test_a_figure_that_is_passed_over_is_asked_about(case):
    of_goal = MATCH | {"about": "goal", "share_of": "it_happens"}
    case.script.answers |= {
        "parse_goal": PARSED | {"target": "Pass the driving test"}, "critique_plan": fails(),
        "check_numbers": {"checks": []},
        "match_rates": [{"matches": []}, {"matches": [of_goal, MATCH | {"rate": "B2"}]}],
    }  # fmt: skip
    case.run("understand")
    assert len(case.run("plan")["latest"]["plan"]["rates"]) == 1
    assert "B1 is missing" in str(case.script.asked) and case.script.count("match_rates") == 2


def test_an_errand_gets_one_plan(case):
    # From a real run: a kiosk and the post office became two plans for buying stamps.
    outlines = {"size": "errand", "plans": [WAY, OTHER_WAY], "nothing_changes": False,
                "do_nothing": "The letter is late."}  # fmt: skip
    plan = two_ways(case, outline_plans=outlines, generate_plan=PLAN)
    assert (plan["title"], plan["others"], plan["do_nothing"]) == ("Save", [], None)


@pytest.mark.parametrize(
    ("text", "says_more"),
    [
        ("The goal is not reached.", False),
        ("You will not reach your target before the deadline.", False),
        ("You will not run the marathon in October.", False),
        ("Målet nås inte.", False),
        ("Du kommer inte att springa maraton i oktober.", False),
        ("The goal is not reached. The rent goes on every month.", True),
        ("The monthly rent may become a liability if you do not secure the lease.", False),
        ("The leak spreads to the floor below.", True),
        ("You will not have to pay for a coach or risk an injury.", True),
        ("Hyran fortsätter att kosta pengar.", True),
    ],
)
def test_doing_nothing_must_say_something(text, says_more):
    goal = Understanding(
        target="Run a marathon in October", success=["Springa maraton i oktober"],
        constraints=[], deadline=None, currency=None, stakes=[],
    )  # fmt: skip
    assert adds_something(text, goal) is says_more


@pytest.mark.parametrize(
    ("text", "size", "period"),
    [
        ("Follow a structured program for 24 weeks", "up to an hour", "for 24 weeks"),
        ("Follow the 24-week program", "hours", "24-week"),
        ("Train for at least 12 to 16 weeks", "days", "for at least 12 to 16 weeks"),
        ("Träna enligt schemat i sex månader", "weeks", "i sex månader"),
        ("Följ ett 12-veckors program", "days", "12-veckors"),
        ("Study for 24 weeks", "months", None),
        ("Train for 3 hours a week", "hours", None),
        ("Compare the last 3 months of spending", "hours", None),
    ],
)
def test_a_period_in_a_step_must_fit_its_size(text, size, period):
    assert too_short(text, size) == period


def test_a_step_that_is_shorter_than_it_says_is_asked_about_once(case):
    long = STEP | {"action": "Follow the program for 24 weeks", "duration": "up to an hour"}
    case.script.answers["generate_plan"] = [
        PLAN | {"steps": [long]}, PLAN | {"steps": [long | {"duration": "months"}]},
    ]  # fmt: skip
    case.run("understand")
    plan = case.run("plan")["latest"]["plan"]
    assert plan["steps"][0]["days"]["high"] == 180
    # It can be about something else, such as a lease. Then the size stands.
    lease = STEP | {"action": "Sign a lease for 12 months", "duration": "hours"}
    case.script.answers["generate_plan"] = [PLAN | {"steps": [lease]}] * 2
    plan = case.run("plan")["latest"]["plan"]
    assert plan["steps"][0]["days"]["high"] == 0.5
    assert case.script.count("generate_plan") == 4


def test_one_failed_plan_does_not_cost_the_others(case):
    plan = two_ways(case, generate_plan=["bad", "bad", "bad", PLAN])
    assert (plan["title"], plan["others"]) == ("Sell", [])


def test_without_different_ways_there_is_still_a_plan(case):
    plan = two_ways(case, outline_plans=["bad"] * 3, generate_plan=PLAN)
    assert (plan["title"], plan["others"], plan["do_nothing"]) == ("Save", [], None)


def test_a_choice_has_no_other_ways(case):
    choose(case)
    assert case.script.count("outline_plans") == 0


def test_risks_count_in_the_simulation(case):
    sizes = {"sizes": [SIZE | {"effect": "stops"}]}
    plan = two_ways(case, generate_plan=[PLAN, PLAN], size_risks=sizes)
    assert plan["chance"]["counts"] == ["time", "stops"]
    assert plan["chance"]["low"] < plan["chance"]["high"] < 1
    assert plan["chance"]["source"] == "estimate"
    assert plan["drivers"][0]["kind"] == "risk"
    # A list that never fits is left out, and the risks are still shown.
    case.script.answers["size_risks"] = {"sizes": []}
    case.script.answers["generate_plan"] = PLAN
    plan = case.run("plan")["latest"]["plan"]
    assert plan["risks"] and not plan["risks"][0]["effect"]["stops"]


def test_a_risk_far_dearer_than_the_plan_is_asked_about_again(case):
    two_ways(case, outline_plans="bad")
    paid = PLAN | {"steps": [STEP | {"pays_for": "a new pump", "cost": "1000-10000"}]}
    much = {"sizes": [SIZE | {"effect": "cost", "cost": "100000-1000000"}]}
    less = {"sizes": [SIZE | {"effect": "cost", "cost": "1000-10000"}]}
    for answers, tries, high in (
        ([much, less], 2, 10_000),
        (much, 3, 1_000_000),
        (less, 1, 10_000),
    ):
        before = case.script.count("size_risks")
        case.script.answers |= {"generate_plan": paid, "size_risks": answers}
        plan = case.run("plan")["latest"]["plan"]
        assert case.script.count("size_risks") == before + tries
        assert plan["risks"][0]["effect"]["cost"]["high"] == high
    # Nothing to compare with when the plan is free.
    before = case.script.count("size_risks")
    case.script.answers |= {"generate_plan": PLAN, "size_risks": much}
    case.run("plan")
    assert case.script.count("size_risks") == before + 1


MATCH = {
    "rate": "B1", "about": "R1", "share_of": "it_does_not_happen", "fit": "close",
    "population": "Drivers", "period": "A year", "difference": "You practise more.",
}  # fmt: skip


def fails(text="You fail the driving test"):
    risk = CRITIQUE["risks"][0]
    return CRITIQUE | {"risks": [risk | {"description": text}]}


def test_a_published_rate_replaces_the_guess(case):
    goal = PARSED | {"target": "Pass the driving test"}
    of_goal = MATCH | {"about": "goal", "share_of": "it_happens"}
    case.script.answers |= {
        "parse_goal": goal, "check_numbers": {"checks": []}, "critique_plan": fails(),
        "size_risks": {"sizes": [SIZE | {"effect": "stops"}]},
        "match_rates": {"matches": [MATCH, of_goal, MATCH | {"rate": "B2", "fit": "poor"}]},
    }  # fmt: skip
    case.run("understand")
    plan = case.run("plan")["latest"]["plan"]
    chance = plan["risks"][0]["effect"]["chance"]
    # 35.25 % pass, so about 65 % do not, and a little wider for this user.
    assert chance["low"] < 1 - 0.3525 < chance["high"] and chance["source"] == "base_rate"
    assert chance["rate"]["name"].startswith("STR") and chance["rate"]["low"] == 0.3525
    # What the model writes about people and time is not used when the source is known.
    assert chance["rate"]["population"].startswith("All tests in Sweden")
    # The times are still guesses, and there is a deadline.
    assert plan["chance"]["source"] == "estimate"
    assert [r["low"] for r in plan["rates"]] == [0.3525]
    judged = next(m for n, m in case.script.asked if n == "judge_feasibility")[1]["content"]
    assert "35.2 %" in judged or "35.3 %" in judged
    assert "goal_rate" in [p["kind"] for p in case.predictions()]


def test_a_rate_that_does_not_exist_is_refused(case):
    goal = PARSED | {"target": "Pass the driving test"}
    wrong = [
        MATCH | {"rate": "B9"}, MATCH | {"about": "R7"}, MATCH | {"difference": "Only 12 % do it"},
    ]  # fmt: skip
    case.script.answers |= {
        "parse_goal": goal, "check_numbers": {"checks": []}, "match_rates": {"matches": wrong},
    }  # fmt: skip
    case.run("understand")
    plan = case.run("plan")["latest"]["plan"]
    assert plan["rates"] == [] and plan["risks"][0]["effect"]["chance"]["source"] == "estimate"


def test_no_published_rate_means_no_extra_question(case):
    case.run("understand")
    case.run("plan")
    assert case.script.count("match_rates") == 0


def test_plans_from_before_can_still_be_read(case):
    case.run("understand")
    case.run("plan")
    new = (
        "others",
        "picked_for",
        "do_nothing",
        "rates",
        "simulation",
        "chance",
        "drivers",
        "best_if",
    )
    with case.plans.db.connect() as conn:
        old = json.loads(conn.execute("SELECT content FROM plans").fetchone()[0])
        for name in new:
            old.pop(name)
        old["risks"][0].pop("effect")
        old["total_days"].pop("coverage")
        conn.execute("UPDATE plans SET content = ?", (json.dumps(old),))
    plan = case.read()["latest"]["plan"]
    assert (plan["others"], plan["chance"], plan["risks"][0]["effect"]) == ([], None, None)


def test_an_errand_today_is_feasible_without_a_risk_that_repeats_the_deadline(case):
    risk = CRITIQUE["risks"][0] | {"description": "Du hinner inte genomföra köpet"}
    step = STEP | {"action": "Buy it", "done_when": "Bought", "duration": "up to an hour"}
    case.script.answers |= {
        "parse_goal": dated("2026-12-30") | {"numbers": []}, "check_numbers": {"checks": []},
        "outline_plans": OUTLINES | {"size": "errand"},
        "generate_plan": PLAN | {"steps": [step]}, "critique_plan": CRITIQUE | {"risks": [risk]},
    }  # fmt: skip
    case.run("understand")
    plan = case.run("plan")["latest"]["plan"]
    assert (plan["verdict"]["code"], plan["days_left"], plan["risks"]) == ("feasible", 0, [])
    assert plan["chance"]["level_low"] == "high"
    prompts = [m[1]["content"] for n, m in case.script.asked if n in ("generate_plan", "explain")]
    assert all("2026-12-30, today. The rest of the day is left" in p for p in prompts)
    assert "Du hinner inte" not in prompts[-1]


def test_unexpected_errors_are_shown(case):
    case.script.answers.pop("parse_goal")
    assert case.run("understand")["job"]["error"]["code"] == "planning_failed"
    assert threading.active_count() < 20


@pytest.mark.parametrize(
    ("answer", "verdict", "reason"),
    [({"outlook": "if_changed"}, "feasible", "judgement"),
     ({"outlook": "cannot_tell"}, "undetermined", "judgement"),
     ({"reasons": ["It costs 98765."]}, "undetermined", "not_judged"),
     ({"reasons": ["It costs 98765."], "urgent_safety": "See a doctor first."}, "undetermined", "not_judged")],
)  # fmt: skip
def test_a_judgement_that_makes_no_sense_does_not_cost_the_plan(case, answer, verdict, reason):
    # The change is "nothing" and nothing is missing, which fits none of these.
    case.script.answers["judge_feasibility"] = ASSESSED | answer
    case.run("understand")
    case.run("questions")
    case.answer((2, 20000))
    seen = case.run("plan")
    assert (seen["stage"], case.script.count("judge_feasibility")) == ("planned", 3)
    plan = seen["latest"]["plan"]
    assert (plan["verdict"]["code"], plan["verdict"]["reasons"][0]["code"]) == (verdict, reason)
    assert plan["urgent_safety"] == answer.get("urgent_safety")


@pytest.mark.parametrize(
    ("text", "amount", "unit"),
    [("Byta jobb i Sverige inom ett halvår", 6, "months"),
     ("Byta jobb inom det närmaste halvåret", 6, "months"),
     ("Byta jobb inom ett halvt år", 6, "months"),
     ("Change jobs within half a year", 6, "months"),
     ("Change jobs within a year and a half", 18, "months"),
     ("Byta jobb inom ett och ett halvt år", 18, "months"),
     ("Learn to swim within the next 6 weeks", 6, "weeks"),
     ("Learn to swim within a year", 1, "years"),
     ("Köpa bil inom två år", 2, "years"), ("Köpa bil inom två kvartal", 6, "months"),
     ("Köpa bil inom 1,5 år", 18, "months"),
     ("Köpa bil inom året", None, None), ("Answer customers within two days", None, None),
     ("Get a permit within two years of moving", None, None),
     ("Finish within 1 year and 6 months", None, None),
     ("Byta jobb om ett halvår", None, None)],
)  # fmt: skip
def test_the_time_given_for_a_goal(text, amount, unit):
    given = time_given(text, [])
    assert (given and given.amount, given and given.unit) == (amount, unit)


def test_a_time_with_another_word_counts_when_the_model_calls_it_a_limit():
    text = "Byta jobb om ett halvår"
    assert periods_in(text)[0].amount == time_given(text, ["Om ett halvår"]).amount == 6


NO_TIME = {"kind": "none", "date": None, "amount": None, "unit": None}


@pytest.mark.parametrize(
    "deadline",
    [NO_TIME, {"kind": "from_now", "date": None, "amount": 1, "unit": "years"},
     {"kind": "from_now", "date": None, "amount": 6, "unit": "months"}],
)  # fmt: skip
def test_half_a_year_becomes_a_deadline(case, deadline):
    text = "Byta jobb i Sverige inom ett halvår"
    case.script.answers["parse_goal"] = PARSED | {
        "target": "Byta jobb i Sverige", "success": ["Du har ett nytt jobb inom 6 månader"],
        "constraints": ["Inom ett halvår"], "deadline": deadline, "numbers": [],
    }  # fmt: skip
    _, understanding, _ = case.understood(text)
    assert understanding.deadline == date(2027, 6, 30)
    assert case.script.count("parse_goal") == 1
    assert understanding.constraints == ([] if deadline["amount"] != 6 else ["Inom ett halvår"])


GUITAR = "earn to play guitar well enough to play five songs by summer"


@pytest.mark.parametrize(
    ("text", "written", "target"),
    [(f"L{GUITAR}", "Play five songs by summer", f"L{GUITAR}"),
     (f"I want to l{GUITAR}", "Play five songs by summer", f"L{GUITAR}"),
     (f"L{GUITAR}, trust me!", "Play five songs by summer", "Play five songs by summer"),
     ("Learn to play guitar by summer", "Learn to play the guitar by summer", None),
     ("Byta jobb i Sverige", "Change jobs in Sweden", None)],
)  # fmt: skip
def test_the_target_keeps_what_the_goal_is_about(case, text, written, target):
    case.script.answers["parse_goal"] = PARSED | {
        "target": written, "success": ["Done"], "numbers": [], "deadline": NO_TIME
    }  # fmt: skip
    _, understanding, _ = case.understood(text)
    assert understanding.target == (target or written)


@pytest.mark.parametrize(
    ("text", "deadline", "expected"),
    [("Change to a heat pump before winter", date(2026, 12, 31), date(2027, 11, 30)),
     ("Byta till värmepump innan vintern", date(2027, 2, 28), date(2027, 11, 30)),
     ("Learn to ski by winter", date(2027, 2, 28), date(2028, 2, 29)),
     ("Change to a heat pump before winter", date(2027, 5, 31), None),  # in the south
     ("Learn to ski this winter", date(2027, 2, 28), None),
     ("Öppna kafé till sommaren", date(2027, 8, 31), None)],
)  # fmt: skip
def test_before_a_season_that_has_begun_means_the_next_one(text, deadline, expected):
    assert next_season(text, deadline, date(2026, 12, 31)) == expected


def test_a_date_in_words_is_checked_like_one_in_digits():
    allowed = {1, 3, 2027}
    assert unsupported("Den trettonde mars är för sent.", allowed) == ["trettonde mars"]
    assert unsupported("It closes on the thirteenth of March", allowed) == ["thirteenth of March"]
    assert unsupported("Ready by March twenty-first", allowed) == ["March twenty-first"]
    assert not unsupported("Den första mars, och i andra hand den tredje mars", allowed)
    assert not unsupported("Den andra butiken är den fjärde", allowed)
    assert 13 in numbers_in("before the thirteenth of March")


@pytest.mark.parametrize(
    ("value", "unit", "quote", "part"),
    [(2027, "YYYY-MM-DD", "on 2027-01-06", True), (6, "", "on 2027-01-06", True),
     (2027, "year", "den 9 januari 2027", True), (9, "", "den 9 januari 2027", True),
     (15, "people", "15 people on 2027-01-06", False), (15, "", "15 people on 2027-01-06", False),
     (2027, "year", "before 2027", True), (2027, "words", "2027 words", False), (2, "years", "in 2 years", False),
     (1, "year", "within 1 year", False), (6, "SEK", "6 SEK on 6 January", False)],
)  # fmt: skip
def test_a_part_of_a_date_is_no_number_of_the_goal(value, unit, quote, part):
    number = GoalNumber(label="x", value=value, unit=unit, quote=quote, role="other")
    assert is_date_part(number) == part


@pytest.mark.parametrize(
    ("text", "years", "expected"),
    [("Write a novel in a year and a half", 1.5, date(2028, 6, 30)),
     ("Skriva en roman på ett och ett halvt år", 1.5, date(2028, 6, 30)),
     ("Learn to sail within the next couple of years", 2, date(2028, 12, 30)),
     ("Lära mig segla inom ett par år", 2, date(2028, 12, 30))],
)  # fmt: skip
def test_times_in_words_do_not_stop_the_goal(case, text, years, expected):
    """From real runs with Gemma: the novel gave no plan, and the couple of years no deadline."""
    quote = text.partition(" in ")[2] or text.partition(" på ")[2] or text
    case.script.answers["parse_goal"] = PARSED | {
        "target": text, "success": ["Done"],
        "deadline": {"kind": "from_now", "date": None, "amount": years, "unit": "years"},
        "numbers": [{"label": "time", "value": years, "unit": "years", "quote": quote, "role": "other"}]
        if years % 1 else [],
    }  # fmt: skip
    _, understanding, facts = case.understood(text)
    assert (understanding.deadline, facts) == (expected, [])
    assert case.script.count("parse_goal") == 1


@pytest.mark.parametrize(
    ("text", "known"),
    [("Bli skuldfri innan jag fyller 40", False), ("Be free of debt before I turn 40", False),
     ("We may be free of debt when I turn 40", False),
     ("I'm 38 and want to be free of debt before I turn 40", True),
     # The date stands beside the age.
     ("Be free of debt before I turn 40 in June 2046", True),
     ("Vara skuldfri innan min dotter fyller 18 den 3 maj 2046", True),
     ("Be free of debt when mum turns 60 on 12 March", True),
     ("Vara skuldfri innan jag fyller 40 i sommar", True),
     ("Be free of debt before I turn 40 next year", True)],
)  # fmt: skip
def test_an_age_is_no_date_when_the_user_has_not_said_theirs(case, text, known):
    case.script.answers["parse_goal"] = dated("2046-12-31") | {
        "target": "Bli skuldfri", "success": ["Inga skulder"], "numbers": [],
    }  # fmt: skip
    _, understanding, _ = case.understood(text)
    assert (understanding.deadline is not None) == known
    if not known:
        [limit] = understanding.constraints
        assert limit.lower() in text.lower() and "40" in limit


@pytest.mark.parametrize(
    ("text", "today", "expected"),
    [("Paint the shed by December", date(2026, 12, 31), date(2027, 12, 31)),
     ("Måla boden i april", date(2026, 4, 30), date(2027, 4, 30)),
     ("Paint the shed by the end of December", date(2026, 12, 31), None),
     ("Paint the shed before December ends", date(2026, 12, 31), None),
     ("Paint the shed before December is over", date(2026, 12, 31), None),
     ("Måla boden innan december är slut", date(2026, 12, 31), None),
     ("Paint the shed by December 31", date(2026, 12, 31), None),
     ("Paint the shed today", date(2026, 12, 31), None),
     ("Paint the shed by December", date(2026, 12, 20), None)],
)  # fmt: skip
def test_a_month_that_ends_today_means_the_next_one(text, today, expected):
    assert next_month_like(text, today, today) == expected


def test_a_step_is_not_repeated(case):
    often = PLAN | {"steps": [STEP] * 4}
    case.script.answers["generate_plan"] = [often, PLAN, PLAN]
    case.run("understand")
    case.run("questions")
    case.run("plan")
    assert "Steps 1, 2, 3, 4 are the same" in str(case.script.asked)


@pytest.mark.parametrize(
    ("text", "written"),
    [("Öva F3 minuter", "Öva 3 minuter per vecka"), ("Öva F3", "Öva 3 minuter per vecka"),
     ("Öva F3 minuter per vecka.", "Öva 3 minuter per vecka."),
     ("Öva F3 per vecka", "Öva 3 minuter per vecka"), ("Öva F3 varje vecka.", "Öva 3 minuter per vecka."),
     ("Öva F3 i månaden", "Öva 3 minuter per vecka i månaden")],
)  # fmt: skip
def test_a_unit_is_written_once(text, written):
    answer = Explanation(summary=text)
    _write_out(answer, {"F3": "3 minuter per vecka"})
    assert answer.summary == written


def test_a_repair_is_not_judged_by_its_price_alone(case):
    """From a real run: the age was never asked, and a machine of 14 years was repaired as it cost less."""
    options = ["Repair the old washing machine", "Buy a new one"]
    price = QUESTION | {"question": "What is the cost to repair it?", "unit": "SEK"}
    age = QUESTION | {"question": "How old is it?", "unit": "years", "role": "other"}
    case.script.answers |= {
        "parse_goal": CHOICE | {"options": options, "target": "Repair or buy a new one"},
        "find_gaps": [{"questions": [price]}, {"questions": [price, age]}, {"questions": []}],
        "weigh_options": WEIGHED
        | {"choice": options[1], "options": [o | {"option": n} for o, n in zip(WEIGHED["options"], options, strict=True)]},
        "amounts": {"amounts": []},
    }  # fmt: skip
    case.run("understand")
    facts = case.run("questions")["facts"]
    assert [f["label"] for f in facts][-2:] == [price["question"], age["question"]]
    assert facts[-2]["role"] == "other"  # what a repair costs is no spending limit
    case.answer((facts[-2]["number"], 3500), (facts[-1]["number"], 14))
    assert case.run("plan")["latest"]["plan"]["verdict"]["choice"] == options[1]
    asked = next(m for n, m in case.script.asked if n == "weigh_options")[1]["content"]
    assert "A repair mends this fault" in asked


@pytest.mark.parametrize(
    ("option", "repair"),
    [("Repair the car", True), ("Laga cykeln", True), ("Reparera taket", True),
     ("Laga middag hemma", False), ("Fix the interest rate", False), ("Buy a new car", False)],
)  # fmt: skip
def test_what_a_repair_is(option, repair):
    assert bool(REPAIR.search(option)) == repair


def test_what_may_be_lost_is_asked_when_a_thing_becomes_worth_less(case):
    """From a real run: a loss of 4 300 was fine, as nobody had asked that 1 500 was the most."""
    options = ["Store it unopened", "Start using it", "Sell it"]
    fun = QUESTION | {
        "question": "How much would you enjoy it?", "input": "choice", "options": ["Very", "Little"], "unit": None,
    }  # fmt: skip
    limit = QUESTION | {"question": "How much money would you accept to lose at most?"}
    now = QUESTION | {"question": "What is it worth unopened?", "role": "other"}
    after = QUESTION | {"question": "What is it worth once it is opened?", "role": "other"}
    case.script.answers |= {
        "parse_goal": CHOICE | {"options": options},
        "find_gaps": [
            {"questions": [now, after]},
            {"questions": [fun]},
            {"questions": [fun, limit]},
        ],
    }
    case.run("understand")
    case.run("questions")
    asked = "accept to lose at most on that option"
    assert asked not in str(case.script.asked)  # there is no loss to compare with yet
    case.answer((1, 4100), (2, 11500), (3, 7200))
    labels = [f["label"] for f in case.run("questions")["facts"]][3:]
    assert labels == [fun["question"], limit["question"]] and asked in str(case.script.asked)


@pytest.mark.parametrize(
    ("question", "limit"),
    [("How much would you lose if you opened the camera?", False), ("What would the loss be after use?", False),
     ("Hur mycket förlorar du om du öppnar den?", False), ("How much can you afford to lose?", True),
     ("What loss would you be comfortable with?", True), ("What is the most you would accept to lose?", True),
     ("Hur mycket pengar kan du tänka dig att förlora på att öppna kameran?", True),
     ("Hur mycket skulle du kunna tänka dig att förlora på att öppna den?", True),
     ("How much would you be okay losing?", True), ("What loss could you live with?", True),
     ("Hur mycket får du förlora på att öppna den?", True), ("Hur stor förlust kan du leva med?", True),
     ("Hur mycket skulle du förlora på att öppna den?", False), ("Hur stor blir förlusten om du använder den?", False),
     ("How much value is lost when you open it?", False),
     ("How much would you lose if you sold it in fine condition?", False),
     ("How much would you lose if it is in okay condition?", False),
     ("Would you lose more than 2000 SEK if you opened it?", False),
     ("Skulle du förlora mer än 2000 kr om du öppnade den?", False),
     ("What loss would you be fine with?", True), ("How much would it be okay to lose?", True),
     ("You do not want to lose more than how much?", True), ("How much could you lose and be okay with it?", True),
     ("Hur mycket vill du inte förlora mer än?", True), ("Hur mycket är det okej att förlora?", True),
     ("Hur mycket är du beredd att förlora?", True), ("How much would you spend at most?", False)],
)  # fmt: skip
def test_the_loss_itself_is_no_limit(question, limit):
    assert asks_loss_limit(question) == limit
    fact = {"source": "answer", "input": "number", "unit": "SEK", "status": "known"}
    worth = Fact(number=1, label="What is it worth unopened?", value=11500, **fact)
    opened = Fact(number=2, label="What is it worth once it is opened?", value=7200, **fact)
    assert not asks_loss_known(question, [worth])
    if "lose" in question or "loss" in question:
        assert asks_loss_known(question, [worth, opened]) == (not limit)


@pytest.mark.parametrize(
    ("question", "unit", "right"),
    [("What is the current market price of your shares?", "SEK per share", True),
     ("What was the original purchase price of your shares?", "SEK per share", True),
     ("Vad är dina aktier värda?", "SEK per aktie", True),
     ("What is each of your shares worth?", "SEK per share", False),
     ("What is the price of the tiles?", "SEK per tile", False),
     ("What does the fabric cost?", "SEK per metre", False), ("What do you pay for your flat?", "SEK per month", False)],
)  # fmt: skip
def test_the_value_of_all_is_not_the_value_of_one(question, unit, right):
    assert about_all_of_them(question, unit) == right


@pytest.mark.parametrize(
    ("options", "total"), [(["Sell the shares", "Keep the shares"], True), (["Sell online", "Sell in town"], False)]
)  # fmt: skip
def test_the_value_of_all_shares_is_asked_for(case, options, total):
    """From a real run: the unit was "SEK per share", and 45 000 for all of them became the price of one."""
    now = QUESTION | {
        "question": "What is the current market price of your shares?", "name": "current share price",
        "unit": "SEK per share", "role": "other",
    }  # fmt: skip
    paid = now | {
        "question": "What was the original purchase price of your shares?",
        "name": "purchase price",
    }
    case.script.answers |= {
        "parse_goal": CHOICE | {"options": options},
        "find_gaps": {"questions": [now, paid]},
    }
    case.run("understand")
    facts = [f for f in case.run("questions")["facts"] if "shares" in f["label"]]
    assert len(facts) == 2
    for fact in facts:
        assert fact["label"].endswith("shares, all of them together?") == total
        assert fact["unit"] == ("SEK" if total else "SEK per share")


def test_the_log_says_why_an_answer_was_unusable(caplog):
    """A real run ended in an error that nobody could explain. What the user wrote is not in the log."""

    class Shape(Answer):
        title: str
        note: str

    class Model:
        replies = iter(
            ['{"title": "secret-boat", "secret-key": 1}', '{"title": "null", "note": "secret-boat"}', "secret-boat"]
        )  # fmt: skip

        def chat(self, *_, **__):
            return SimpleNamespace(finished=True, text=next(self.replies, "{}"))

    def check(answer):
        return [f"The text {answer.note} is wrong"]

    with caplog.at_level("INFO", "myriad.planning"), pytest.raises(ModelError):
        ask(Model(), "critique_plan", "", "", Shape, check=check)
    last = caplog.records[-1]
    assert last.levelname == "WARNING" and "critique_plan: no usable answer" in last.getMessage()
    assert "wrong shape (" in caplog.text and "title is empty, 1 in the content" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize("early", [True, False])
def test_the_limit_is_asked_also_when_the_loss_was(case, early):
    """From a real run: "How much would you lose?" got 2 300, and was then the most the user would accept."""
    options = ["Store it unopened", "Start using it", "Sell it"]
    loss = QUESTION | {"question": "How much would you lose if you opened the camera?"}
    limit = QUESTION | {"question": "How much money would you accept to lose at most?"}
    now = QUESTION | {"question": "What is it worth unopened?", "role": "other"}
    after = QUESTION | {"question": "What is it worth once it is opened?", "role": "other"}
    first = [[loss, now], [after]] if early else [[now, after], [loss]]
    case.script.answers |= {
        "parse_goal": CHOICE | {"options": options},
        "find_gaps": [{"questions": q} for q in (*first, [limit], [limit], [limit])],
    }
    case.run("understand")
    values = {loss["question"]: 2300, now["question"]: 11500, after["question"]: 7200}
    for _ in range(4):
        facts = case.run("questions")["facts"]
        labels = [f["label"] for f in facts]
        if limit["question"] in labels:
            break
        case.answer(
            *((f["number"], values.get(f["label"], 4100)) for f in facts if f["status"] == "asked")
        )
    assert limit["question"] in labels
    assert (loss["question"] in labels) == early


def test_an_unknown_loss_is_not_within_a_limit(case):
    """From a real run: "within your 1000 SEK limit", and nobody knew what it was worth once opened."""
    fact = {"source": "answer", "input": "number", "unit": "SEK", "status": "known"}
    limit = Fact(number=1, label="What is the most you would accept to lose?", value=1000, **fact)
    worth = Fact(number=2, label="What is it worth unopened?", value=12700, **fact)
    opened = Fact(number=3, label="What is it worth once it is opened?", value=12000, **fact)
    facts = [limit, worth]
    assert not loss_is_known(facts) and loss_is_known([*facts, opened])
    wrong = "The loss is within your 1000 SEK limit if the price stays up."
    assert "not known how much would be lost" in misnamed(wrong, [], [], facts)[0]
    assert misnamed("You get 12700 SEK, which is more than nothing.", [], [], facts) == []
    known = Comparison(
        option="Use it", name="loss if you use it", value=700, formula="F2 - F3", aim="F1", wanted=1000,
        kind="at_most", unit="SEK", met=True,
    )  # fmt: skip
    assert misnamed(wrong, [], [known], [*facts, opened]) == []


@pytest.mark.parametrize(
    ("options", "asked", "added"),
    [(["Keep it", "Sell it"], "What does it sell for now?", True),
     (["Keep it", "Sell it"], "How much did you pay for the camera?", False),
     (["Keep it", "Give it away"], "What is it worth?", False)],
)  # fmt: skip
def test_what_was_paid_is_always_asked_when_selling(case, options, asked, added):
    """From real runs: right in all 8 that asked for it, and wrong in all 8 that did not."""
    price = QUESTION | {"question": asked, "role": "other"}
    case.script.answers |= {
        "parse_goal": CHOICE | {"options": options},
        "find_gaps": [{"questions": [price]}, {"questions": []}],
    }
    case.run("understand")
    labels = [f["label"] for f in case.run("questions")["facts"]]
    assert labels == (["What did you pay for it?"] if added else []) + [asked]
    # An unknown answer is an answer too.
    case.answer(*((n, None) for n in range(1, len(labels) + 1)))
    assert [f["label"] for f in case.run("questions")["facts"]] == labels


@pytest.mark.parametrize(
    ("text", "paid"),
    [("How much did you pay for the camera?", True), ("What was the original purchase price?", True),
     ("Hur mycket betalade du för kameran?", True), ("Vad köpte du den för?", True),
     ("What is the most you would pay for film?", False), ("Vad är den värd idag?", False)],
)  # fmt: skip
def test_what_asks_for_the_price_paid(text, paid):
    assert bool(PAID.search(text)) == paid


@pytest.mark.parametrize(
    ("label", "known"),
    [("Vad är kameran värd i öppnat skick?", True), ("Vad får du för den om du öppnar den?", True),
     ("What could you sell it for if you open it?", True), ("What is it worth if the seal is broken?", True),
     ("Vad är den värd om förseglingen är bruten?", True), ("What is it worth on the open market?", False),
     ("Vad är den värd oöppnad på begäran?", False), ("What is it worth unused?", False)],
)  # fmt: skip
def test_ways_to_ask_for_the_value_after_use(label, known):
    fact = {"source": "answer", "input": "number", "unit": "SEK", "status": "known"}
    worth = Fact(number=1, label="What does it sell for sealed?", value=11500, **fact)
    assert loss_is_known([worth, Fact(number=2, label=label, value=7200, **fact)]) == known


@pytest.mark.parametrize(
    ("question", "again"),
    [("What is the maximum you would pay for the experience of using the camera?", True),
     ("Hur mycket är du villig att förlora som mest?", True), ("How much can you spend at most?", False),
     ("How much would you be willing to spend on film and accessories to use the camera?", False),
     ("What is the maximum you would pay per month to use it?", False),
     ("Hur mycket är du villig att lägga på film och tillbehör för att använda den?", False),
     ("What is the most you would spend on trying film photography?", True),
     ("How much are you willing to pay to try a film camera?", True),
     ("How often would you use it?", False)],
)  # fmt: skip
def test_the_most_to_lose_is_asked_once(question, again):
    limit = Fact(
        number=1, label="What is the most you would accept to lose?", value=1500, unit="SEK",
        source="answer", input="number", status="known",
    )  # fmt: skip
    assert asks_loss_again(question, [limit]) == again
    assert not asks_loss_again(question, [])


@pytest.mark.parametrize(
    ("text", "bought"),
    [("Should I sell the watch I inherited or keep it?", False), ("Sell the guitar I got from my uncle?", False),
     ("It was a gift", False), ("Ska jag sälja klockan jag ärvt?", False),
     ("Jag fick den av mormor", False), ("Sälja mina egna ljus eller behålla dem", False),
     ("Ska jag sälja de hemgjorda ljusen?", False), ("We make candles", False),
     ("Should I sell my old sofa?", True), ("Ska jag sälja min egen bil?", True),
     ("Keep my camera or sell it and make good money", True), ("Sell it or give it to a friend", True),
     ("Jag fick av min moster en klocka", False), ("Sell my handmade rugs?", False), ("It was passed down to me", False),
     ("Should I sell my grandfather's old watch?", False), ("Ska jag sälja morfars klocka eller min farfars ur?", False),
     ("Sell it at the present market price?", True), ("The shop gave me a discount", True),
     ("I make 30 000 a month", True), ("I make 30,000 SEK a month", True), ("I have made up my mind", True),
     ("jag gör av med mycket bensin", True), ("Jag fick rabatt av butiken", True), ("Sell my own bus?", True),
     ("I got a good price from my dealer", True), ("I got the camera from my dealer", True),
     ("I got a good offer from my neighbour", True), ("Jag fick ett bra pris av min handlare", True),
     ("Jag fick ett bud av min granne", True), ("Jag fick kameran av min handlare", True),
     ("I got it from a friend", False), ("It came from my parents, I got it from our parents", False),
     ("jag fick av mina föräldrar en ring", False), ("Ska jag sälja mormors ring?", False),
     ("My aunt gave me a ring", False), ("My grandfather left me his watch", False),
     ("Sell my mother's old ring?", False), ("Sell my late father's car?", False),
     ("Should I sell my mother's car?", True), ("My boss gave me a raise", True),
     ("My friend gave me some advice", True), ("I follow my grandfather's advice", True),
     ("I got it cheap from a friend", True), ("I got it for 500 from a friend", True),
     ("Jag fick den billigt av en vän", True), ("Jag följer mormors råd", True), ("Min chef gav mig löneförhöjning", True),
     ("I got it from my best friend", False), ("Jag fick klockan av min äldsta bror", False),
     ("Jag fick den av en vän", False),
     ("I bought it with money I inherited", True), ("Jag köpte den för pengar jag ärvt", True)],
)  # fmt: skip
def test_what_was_never_bought(text, bought):
    assert (not never_bought(text)) == bought


@pytest.mark.parametrize(
    ("goal", "options", "asked"),
    [("Keep or sell the watch I inherited?", ["Keep it", "Sell it"], False),
     ("Keep or sell my watch?", ["Keep it", "Trade it in"], True),
     ("Where do I sell my watch?", ["Sell it online", "Sell it in a shop"], False)],
)  # fmt: skip
def test_what_was_paid_is_only_asked_when_it_matters(case, goal, options, asked):
    """Gemma's description leaves words out, so what the user wrote counts."""
    case.script.answers |= {
        "parse_goal": CHOICE | {"options": options, "target": "Decide about the watch"},
        "find_gaps": {"questions": []},
    }
    case.id = str(case.store.create_project(NewProject(goal=goal)).id)
    case.run("understand")
    labels = [f["label"] for f in case.run("questions")["facts"]]
    assert ("What did you pay for it?" in labels) == asked


@pytest.mark.parametrize(
    "text",
    ["Hur mycket har du betalat för kameran?", "How much did the old film camera cost?",
     "What did you buy it for?", "Vad var köpepriset?", "How much did it cost?", "What did your old bike cost?"],
)  # fmt: skip
def test_more_ways_to_ask_for_the_price_paid(text):
    assert PAID.search(text)


@pytest.mark.parametrize(
    ("question", "again"),
    [("How much would you sell the camera for if it is opened and used?", True),
     ("Vad kan du sälja den för i öppnat skick?", True), ("How often would it be used?", False),
     ("How much profit would you make?", True), ("How much profit would you be happy with?", False),
     ("What does it sell for unopened in the shop?", False),
     ("How much would you value the experience of using film photography?", False),
     ("How much would you enjoy using it, whatever it is worth?", False),
     ("Hur högt värderar du upplevelsen av att använda den?", False),
     ("How important is the profit to you?", False), ("How much profit would make you sell?", False)],
)  # fmt: skip
def test_what_is_known_is_not_asked_in_other_words(question, again):
    fact = {"source": "answer", "input": "number", "unit": "SEK"}
    facts = [
        Fact(number=1, label="What did you pay for it?", value=5200, status="known", **fact),
        Fact(number=2, label="What is it worth unopened?", value=12700, status="known", **fact),
        Fact(number=3, label="What is its value after being opened?", status="unknown", **fact),
    ]
    assert (asks_worth_used_again(question, facts) or asks_profit_known(question, facts)) == again
    assert not asks_worth_used_again(question, facts[:2])
    assert not asks_profit_known(question, facts[1:])
