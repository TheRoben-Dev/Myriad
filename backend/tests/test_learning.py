"""Following a plan, saying how it went, and what later plans take from it."""

from datetime import date, timedelta

import pytest
from test_pipeline import (
    CHOICE,
    CRITIQUE,
    OTHER_WAY,
    OUTLINES,
    PARSED,
    PLAN,
    STEP,
    TODAY,
    WAY,
    case,  # noqa: F401 - a shared fixture
    choose,
)

from myriad.db.store import NewProject, Settings
from myriad.planning.learning import correction, own_rate
from myriad.planning.schemas import PastGoal

WEEKS = STEP | {
    "action": "Paint the walls",
    "duration": "weeks",
    "pays_for": "paint",
    "cost": "100-1000",
}
RISK = CRITIQUE["risks"][0]


def similar(*alike, total=15):
    """The model's answer. The stand-in cuts it to the goals there are."""
    earlier = [{"number": n, "work": "building", "alike": n in alike} for n in range(1, total + 1)]
    return {"new_work": "building", "earlier": earlier}


NONE = similar()


def plan(case, target="Renovate the kitchen", **answers):
    """A new goal with a plan of two steps that take weeks."""
    case.id = str(case.store.create_project(NewProject(goal=target)).id)
    case.script.answers |= {
        "parse_goal": PARSED | {
            "target": target, "numbers": [], "success": ["It is done"],
            "deadline": {"kind": "none", "date": None, "amount": None, "unit": None},
        },
        "find_gaps": {"questions": []}, "check_numbers": {"checks": []},
        "generate_plan": PLAN | {"steps": [WEEKS, WEEKS | {"after": [1]}]},
        "recall": NONE,
    } | answers  # fmt: skip
    case.run("understand")
    case.run("questions")
    return case.run("plan")


def follow(case, **more):
    body = {"version": 1, "way": 0} | more
    return case.http.put(f"/projects/{case.id}/track", json=body)


def ended(case, days, result="reached", status=204, **more):
    outcome = {"result": result, "ended": str(TODAY)} | more
    body = {"started": str(TODAY - timedelta(days=days)), "outcome": outcome}
    reply = case.http.put(f"/projects/{case.id}/track/outcome", json=body)
    assert reply.status_code == status, reply.text
    return reply


def earlier(case, results, times=2.0, **more):
    """Finished goals that all took `times` as long as the middle of their plan."""
    ids = []
    for n, result in enumerate(results):
        found = plan(case, f"Renovate room {'abcdefghij'[n]}")["latest"]["plan"]
        middle = (found["plain_days"] or found["total_days"])["typical"]
        follow(case)
        ended(case, round(middle * times), result, **more)
        ids.append(case.id)
    return ids


# Following


def test_a_plan_is_followed_step_by_step(case):
    plan(case)
    assert case.read()["track"] is None
    assert follow(case).status_code == 204
    track = case.read()["track"]
    assert (track["version"], track["steps"], track["done"], track["due"]) == (1, 2, {}, False)
    steps = f"/projects/{case.id}/track/steps"
    assert case.http.put(f"{steps}/1", json={"on": str(TODAY)}).status_code == 204
    assert case.read()["track"]["done"] == {"1": str(TODAY)}
    assert case.http.put(f"{steps}/3", json={"on": str(TODAY)}).status_code == 409
    tomorrow = str(TODAY + timedelta(days=1))
    assert case.http.put(f"{steps}/1", json={"on": tomorrow}).status_code == 409
    case.http.put(f"{steps}/2", json={"on": str(TODAY)})
    assert case.read()["track"]["due"]
    case.http.put(f"{steps}/2", json={"on": None})
    assert not case.read()["track"]["due"]
    # Making a new plan does not change which one is followed.
    assert len(case.run("plan")["versions"]) == 2
    assert case.read()["track"]["version"] == 1
    case.http.delete(f"/projects/{case.id}/track")
    assert case.read()["track"] is None


def test_only_a_plan_that_exists_can_be_followed(case):
    plan(case)
    assert follow(case, version=2).status_code == 409
    assert follow(case, way=1).status_code == 409
    ended(case, 1, status=409)  # nothing is followed


def test_when_the_deadline_has_passed_the_app_asks(case):
    soon = {"kind": "date", "date": "2027-01-10", "amount": None, "unit": None}
    plan(
        case,
        parse_goal=PARSED
        | {"target": "Renovate the kitchen", "success": ["Done"], "numbers": [], "deadline": soon},
    )
    follow(case)
    case.today = date(2027, 1, 10)
    assert not case.read()["track"]["due"]
    case.today = date(2027, 1, 11)
    assert case.read()["track"]["due"]
    assert case.planner.tracks.summaries(case.today)[case.id]["due"]


def test_the_outcome_is_compared_with_the_plan(case):
    seen = plan(case)["latest"]["plan"]
    follow(case)
    ended(case, 400, cost=seen["total_cost"]["typical"], happened=[1, 9], surprises=["Damp"])
    track = case.read()["track"]
    assert track["outcome"]["happened"] == [1]  # there is no ninth risk
    assert (track["review"]["days"]["actual"], track["review"]["days"]["inside"]) == (400, False)
    assert track["review"]["cost"]["inside"]
    # It can be opened again.
    body = {"started": str(TODAY), "outcome": None}
    case.http.put(f"/projects/{case.id}/track/outcome", json=body)
    assert case.read()["track"]["outcome"] is None


def test_dates_must_be_in_order(case):
    plan(case)
    follow(case)
    ended(case, -1, status=409)
    ended(case, 1, ended=str(TODAY + timedelta(days=1)), status=409)
    ended(case, 1, cost=-5, status=422)


def test_deleting_a_goal_deletes_its_history(case):
    earlier(case, ["reached"])
    case.store.delete_project(case.id)
    assert case.planner.tracks.finished() == []


# Ranges


def past(*ratios, planned=30.0):
    return [
        PastGoal(id=str(n), goal="g", planned=planned, actual=planned * r)
        for n, r in enumerate(ratios)
    ]


def test_too_few_goals_change_nothing():
    found = correction("days", past(1.5, 1.5, 1.5, 1.5), 30)
    assert (found.state, len(found.goals)) == ("too_few", 4)
    assert correction("days", [], 30) is None
    # Another size says nothing about this one.
    assert correction("days", past(*[1.5] * 6, planned=400), 30) is None


def test_the_adjustment_grows_with_the_number_of_goals():
    five, twenty = (correction("days", past(*[1.4] * n), 30) for n in (5, 20))
    assert five.state == twenty.state == "used"
    assert five.usual == pytest.approx(1.4) and 1 < five.factor < twenty.factor < 1.4
    assert (five.tested, five.closer) == (3, 3)


def test_an_adjustment_that_does_not_help_is_not_used():
    # Sometimes much longer and sometimes much shorter: the past does not say which.
    assert correction("days", past(3, 0.3, 3, 0.3, 3, 0.3, 3), 30).state == "no_better"
    assert correction("days", past(*[1.02] * 6), 30).state == "as_planned"


def test_one_strange_goal_does_not_decide():
    found = correction("days", past(1, 1.05, 1, 0.95, 1, 60), 30)
    assert found.factor < 1.2


def test_a_goal_must_be_about_as_large_as_one_of_the_ways():
    goals = past(*[1.4] * 6)
    alone = correction("cost", goals, 30)
    assert alone.state == "used"
    assert correction("cost", goals, 30, 4000) == correction("cost", goals, 4000, 30, 0) == alone
    assert correction("cost", goals, 3000, 4000) is None


@pytest.mark.parametrize(
    "other",
    [
        WEEKS | {"cost": "100-1000"},
        # Doing it yourself, beside a firm that is many times dearer.
        WEEKS | {"cost": "100000-1000000"},
        # Or one that is done within the day.
        WEEKS | {"duration": "hours", "cost": "10000-100000"},
    ],
)
def test_all_ways_get_the_same_adjustment(case, other):
    earlier(case, ["reached"] * 5, cost=5000)
    drafts = [PLAN | {"steps": [WEEKS, WEEKS]}, PLAN | {"steps": [other]}]
    ways = OUTLINES | {"plans": [WAY, OTHER_WAY]}
    seen = plan(case, "Renovate the kitchen", outline_plans=ways, generate_plan=drafts)
    both = [seen["latest"]["plan"], *seen["latest"]["plan"]["others"]]
    assert len(both) == 2
    one, two = ({c["what"]: (c["state"], c["factor"]) for c in w["corrections"]} for w in both)
    assert one == two and {what: c[0] for what, c in one.items()} == {
        "days": "used",
        "cost": "used",
    }
    for way in both:
        for what in ("days", "cost"):
            ratio = way[f"total_{what}"]["typical"] / way[f"plain_{what}"]["typical"]
            assert ratio == pytest.approx(one[what][1], rel=0.02)


def test_new_ranges_follow_the_history(case):
    earlier(case, ["reached"] * 5, cost=5000)
    seen = plan(case, "Renovate the kitchen")["latest"]["plan"]
    time, cost = seen["corrections"]
    assert (time["what"], time["state"], len(time["goals"])) == ("days", "used", 5)
    assert time["usual"] == pytest.approx(2, rel=0.05) and 1.4 < time["factor"] < 1.7
    ratio = seen["total_days"]["typical"] / seen["plain_days"]["typical"]
    assert ratio == pytest.approx(time["factor"], rel=0.01)
    assert seen["steps"][0]["days"]["low"] == pytest.approx(7 * time["factor"])
    # It is still an estimate, so it does not become a percentage.
    assert seen["total_days"]["source"] == "estimate"
    assert cost["what"] == "cost" and seen["total_cost"]["low"] > seen["plain_cost"]["low"]

    # A corrected plan that holds must not teach Myriad to take the correction back.
    follow(case)
    ended(case, round(seen["plain_days"]["typical"] * 2), cost=5000)
    again = plan(case, "Renovate the hall")["latest"]["plan"]["corrections"][0]
    assert again["factor"] > time["factor"]

    case.store.save_settings(Settings(learn=["rates", "lessons"]))
    plain = case.run("plan")["latest"]["plan"]
    assert (plain["corrections"], plain["plain_days"]) == ([], None)
    assert plain["total_days"]["typical"] == pytest.approx(seen["plain_days"]["typical"])


def test_what_the_user_leaves_out_or_drops_does_not_count(case):
    earlier(case, ["reached"] * 3, counts=False)
    earlier(case, ["dropped"] * 3)
    seen = plan(case, "Renovate the kitchen")["latest"]["plan"]
    assert (seen["corrections"], seen["own_rate"]) == ([], None)


# Own rate


@pytest.mark.parametrize(("alike", "total"), [([1, 2, 3, 4, 5], 5), ([2], 1), ([], None)])
def test_similar_goals_are_counted(case, alike, total):
    earlier(case, ["reached", "missed", "reached", "partly", "reached"])
    seen = plan(case, "Renovate the kitchen", recall=similar(*alike))["latest"]["plan"]
    rate = seen["own_rate"]
    assert (rate and rate["total"]) == total
    if total == 5:
        assert (rate["reached"], rate["enough"]) == (3, True)
        assert 0.2 < rate["low"] < 0.6 < rate["high"] < 0.9
        assert {"goal_rate"} <= {p["kind"] for p in case.predictions() if p["source"] == "data"}
    asked = [m[1]["content"] for n, m in case.script.asked if n == "recall"][-1]
    assert "1. Renovate room a" in asked
    # How they went must not decide which ones are chosen.
    assert "missed" not in asked and "partly" not in asked


def test_a_goal_that_the_user_seldom_reaches_is_not_simply_feasible(case):
    earlier(case, ["missed"] * 6)
    verdict = plan(case, "Renovate the kitchen", recall=similar(1, 2, 3, 4, 5, 6))["latest"][
        "plan"
    ]["verdict"]
    assert (verdict["code"], verdict["source"]) == ("with_changes", "data")
    assert verdict["reasons"][0]["code"] == "few_reached"
    assert verdict["reasons"][0]["values"] == {"reached": 0, "total": 6}


def test_every_earlier_goal_must_be_judged(case):
    earlier(case, ["reached"] * 3)
    wrong = similar(1, total=2)
    wrong["earlier"][1]["number"] = 7
    case.script.exact = True
    count = case.script.count("recall")
    seen = plan(case, "Renovate the kitchen", recall=[wrong, similar(1, 3, total=3)])
    assert case.script.count("recall") == count + 2
    assert seen["latest"]["plan"]["own_rate"]["total"] == 2
    said = str([m for n, m in case.script.asked if n == "recall"][-1])
    assert "There is no earlier goal 7" in said and "Earlier goal 3 is missing" in said
    # After three tries, what it did answer is used.
    seen = plan(case, "Renovate the hall", recall=wrong)
    assert seen["latest"]["plan"]["own_rate"]["total"] == 1


def test_similar_goals_are_only_chosen_again_when_something_is_new(case):
    earlier(case, ["reached"])
    plan(case, "Renovate the kitchen", recall=similar(1))
    count = case.script.count("recall")
    case.run("plan")
    assert case.script.count("recall") == count
    # A bad answer costs nothing but the comparison.
    seen = plan(case, "Renovate the hall", recall="bad")
    assert seen["stage"] == "planned" and seen["latest"]["plan"]["own_rate"] is None


def test_without_a_history_nothing_is_asked(case):
    plan(case)
    assert case.script.count("recall") == case.script.count("use_lessons") == 0
    assert "earlier_goals" not in str(case.script.asked)
    assert "recall" not in str(case.planner._steps)


def test_a_share_of_none_or_all_still_has_a_range(case):
    ids = earlier(case, ["reached"] * 5)
    rate = own_rate(case.planner.tracks.finished())
    assert len(ids) == rate.total == rate.reached == 5
    assert rate.low < 0.8 and rate.high == pytest.approx(1)


# Lessons


def new_risk(**more):
    return {"lesson": 1, "applies": True, "covered_by": None, "risk": None} | more


def with_lesson(case, answer):
    earlier(case, ["reached"], surprises=["The wall was damp"])
    answers = {"recall": similar(1), "use_lessons": {"lessons": answer}}
    return plan(case, "Renovate the bathroom", **answers)["latest"]["plan"]["risks"]


def test_a_surprise_becomes_a_risk_or_marks_one(case):
    damp = RISK | {"description": "The walls behind the tiles are damp"}
    risks = with_lesson(case, [new_risk(risk=damp)])
    assert [r["description"] for r in risks] == ["Unexpected bills", damp["description"]]
    assert risks[0]["lesson"] is None
    assert risks[1]["lesson"] == {"goal": "Renovate room a", "text": "The wall was damp"}
    assert risks[1]["effect"]  # it counts in the simulation too
    asked = next(m for n, m in reversed(case.script.asked) if n == "find_gaps")[1]["content"]
    assert "The wall was damp" in asked and "happened before" in asked


@pytest.mark.parametrize(
    ("answer", "count", "marked"),
    [
        ([new_risk(covered_by=1)], 1, True),
        ([new_risk(applies=False)], 1, False),
        ([new_risk(risk=RISK | {"description": "unexpected bills"})], 1, True),
        # Wrong three times: the plan goes on without it.
        ([new_risk()], 1, False),
        ([new_risk(risk=RISK | {"cause": "It happens in 40 % of homes"})], 1, False),
        ([new_risk(lesson=4, covered_by=1)], 1, False),
    ],
)
def test_a_lesson_is_checked(case, answer, count, marked):
    risks = with_lesson(case, answer)
    assert (len(risks), bool(risks[0]["lesson"])) == (count, marked)


def test_a_risk_that_came_true_is_a_lesson(case):
    earlier(case, ["reached"], happened=[1])
    plan(case, "Renovate the bathroom", recall=similar(1), use_lessons={"lessons": []})
    asked = next(m for n, m in reversed(case.script.asked) if n == "use_lessons")[1]["content"]
    assert "1. Unexpected bills (in: Renovate room a)" in asked


def test_a_choice_gets_lessons_but_no_share(case):
    earlier(case, ["reached"] * 5, surprises=["The buyer never came"])
    case.id = str(case.store.create_project(NewProject(goal="Keep or sell")).id)
    case.script.answers |= {
        "recall": similar(1, 2, 3, 4, 5), "use_lessons": {"lessons": [new_risk(covered_by=1)]},
        "critique_plan": CRITIQUE,
    }  # fmt: skip
    seen = choose(case)["latest"]["plan"]
    assert CHOICE["options"] and seen["own_rate"] is None
    assert seen["risks"][0]["lesson"]["text"] == "The buyer never came"


# The page about it


def test_the_history_counts_how_often_the_predictions_held(case):
    earlier(case, ["reached"] * 3, times=1.0)
    earlier(case, ["reached", "missed"], times=9.0, happened=[1])
    seen = case.http.get("/history").json()
    found = seen["calibration"]
    # A goal that was missed was not finished, so its time says nothing.
    assert found["days"] == {"total": 4, "inside": 3}
    assert found["risks"]["medium"] == {"total": 5, "happened": 2}
    assert (found["goals"], len(seen["goals"])) == (5, 5)
