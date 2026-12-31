"""Numbers, units, formulas and the rules that decide the verdict. No model is involved."""

from datetime import date

import pytest

from myriad.planning.calculate import BadFormula, numeric_values, run_check
from myriad.planning.numbers import numbers_in, percentages, unsupported
from myriad.planning.pipeline import same_question
from myriad.planning.schemas import (
    Assessment,
    Change,
    Check,
    Fact,
    ProposedCheck,
    Range,
    Understanding,
)  # fmt: skip
from myriad.planning.units import amount, with_period
from myriad.planning.verdict import blocker, decide
from myriad.region import currency_for

TODAY = date(2026, 12, 30)


def number(n, value, unit, **more):
    fact = {"number": n, "source": "answer", "status": "known", "label": f"Fact {n}"}
    return Fact(**fact | {"input": "number", "unit": unit, "value": value} | more)


def goal(deadline=None):
    return Understanding(
        target="t", success=["s"], constraints=[], deadline=deadline, currency="SEK", stakes=[]
    )


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Save 100 000 kr", {100000}),
        ("Spara 100\u2009000 kr eller 200\u202f000", {100000, 200000}),
        ("100k by May", {100, 100000}),
        ("1,500 or 2.5", {1500, 1.5, 2.5}),
        ("två miljoner", {2, 2e6}),
        ("nothing", set()),
        ("", set()),
    ],
)
def test_numbers_in_text(text, found):
    assert numbers_in(text) == found


def test_unsupported_numbers_and_percentages():
    assert unsupported("Save 5 000 kr in 7 weeks", {5000}) == ["7"]
    found = percentages("a 73 % chance, 10 procent, ten percent, often percent")
    assert found == ["73 %", "10 procent", "ten percent"]


def test_units():
    assert amount(7, "timmar per vecka") == amount(1, "hours a day")
    assert amount(3, "months").dimensions == {"days": 1}
    assert amount(4, "hours").dimensions == {"hours": 1}
    assert amount(5, "kr/månad").dimensions == {"sek": 1, "days": -1}
    assert with_period("SEK", "How much can you save each month?") == "SEK per month"
    assert with_period("SEK", "How much do you have in total?") == "SEK"


VALUES = numeric_values(
    [number(1, 100000, "SEK"), number(2, 10000, "kr"), number(3, 5000, "SEK per month"),
     number(4, 3, "months"), number(5, 7, "hours per week")],
    182,
)  # fmt: skip


def test_check_is_calculated_with_units():
    check = ProposedCheck(name="n", needed="F1", available="F2 + F3 * TIME_LEFT")
    result = run_check(check, VALUES)
    assert (result.needed, round(result.available), result.unit) == (100000, 39895, "SEK")
    assert result.met is False


def test_conversion_factors_change_nothing():
    formulas = ("F2 + F3 * (TIME_LEFT / 30)", "F2 + F3 * 12 * TIME_LEFT / 365")
    for formula in formulas:
        check = ProposedCheck(name="n", needed="F1", available=formula)
        assert round(run_check(check, VALUES).available) == 39895


@pytest.mark.parametrize(
    ("needed", "available"),
    [
        ("F1", "6 * F3 * TIME_LEFT"),  # numbers of its own
        ("F1", "30 * F3"),  # a rate, whatever the factor
        ("F4", "F5 * TIME_LEFT"),  # calendar time against hours of work
        ("F1", "F1 - F2"),  # the same fact on both sides
        ("F3", "F1 / TIME_LEFT"),  # rates
        ("F1", "F2 + F3"),  # different units added
        ("F1", "F9"),
        ("F1", "F2 / (F3 - F3)"),
        ("F1", "__import__('os')"),
        ("F1", "F2 ** F2"),
        ("F1", "F2 +"),
    ],
)
def test_bad_formulas_are_refused(needed, available):
    with pytest.raises(BadFormula):
        run_check(ProposedCheck(name="n", needed=needed, available=available), VALUES)


def span(low, typical, high):
    return Range(low=low, typical=typical, high=high, source="estimate")


def judged(outlook, kind="nothing", missing=()):
    change = Change(kind=kind, text="" if kind == "nothing" else "More time")
    return Assessment(
        reasons=["r"], outlook=outlook, change=change, missing=list(missing), urgent_safety=None
    )


def broken(hard):
    return Check(
        name="Savings", needed=100, available=40, needed_formula="F1", available_formula="F2",
        unit="SEK", hard=hard, met=False,
    )  # fmt: skip


FREE, SHORT = span(0, 0, 0), span(1, 5, 10)
SOON = date(2027, 1, 29)  # 30 days left


@pytest.mark.parametrize(
    ("expected", "source", "case"),
    [
        ("feasible", "estimate", {}),
        ("with_changes", "estimate", {"assessment": judged("if_changed", "more_time")}),
        ("with_changes", "estimate", {"days": span(10, 60, 90)}),
        ("with_changes", "calculated", {"checks": [broken(hard=False)]}),
        ("unrealistic", "estimate", {"assessment": judged("almost_none")}),
        ("unrealistic", "estimate", {"days": span(31, 60, 90)}),
        ("unrealistic", "estimate", {"cost": span(600, 700, 800)}),
        ("undetermined", "estimate", {"assessment": judged("cannot_tell", missing=["x"])}),
        ("impossible", "calculated", {"checks": [broken(hard=True)]}),
        ("impossible", "calculated", {"deadline": date(2026, 12, 29)}),
    ],
)
def test_every_verdict(expected, source, case):
    facts = [number(1, 500, "SEK", role="spending_limit")]
    verdict = decide(
        goal(case.get("deadline", SOON)), facts, case.get("checks", []), case.get("days", SHORT),
        case.get("cost", FREE), case.get("assessment", judged("most")), TODAY,
    )  # fmt: skip
    assert (verdict.code, verdict.source) == (expected, source)
    assert verdict.reasons


def test_a_deadline_today_is_not_too_late():
    # From a real run: "buy milk today" was unrealistic, because no whole day was left.
    errand = decide(goal(TODAY), [], [], span(0.01, 0.02, 0.04), FREE, judged("most"), TODAY)
    assert errand.code == "feasible"
    long = decide(goal(TODAY), [], [], span(1.4, 2.6, 5), FREE, judged("most"), TODAY)
    assert (long.code, long.reasons[0].code, long.reasons[0].values) == (
        "unrealistic", "time_low_today", {"needed": 1},
    )  # fmt: skip
    assert long.change.values["days"] >= 2


def test_the_change_that_helps_is_enough_for_a_normal_outcome():
    # From a real run: "19 795 kr more" for a plan that usually costs six times the budget.
    facts = [number(1, 60000, "SEK", role="spending_limit")]
    cost = span(79795, 343210, 900000)
    verdict = decide(goal(), facts, [], SHORT, cost, judged("most"), TODAY)
    assert verdict.reasons[0].values == {"needed": 80000, "available": 60000}
    assert verdict.change.values == {"amount": 280000}
    # Rounding never hides that the limit is broken.
    close = decide(goal(), facts, [], SHORT, span(60300, 60400, 61000), judged("most"), TODAY)
    assert close.reasons[0].values["needed"] == 60300 and close.change.values == {"amount": 400}


def test_a_rough_cost_alone_is_not_unrealistic():
    # From a real run: a driving course in the size 10 000 to 100 000, with 15 000 to spend.
    facts = [number(1, 15000, "SEK", role="spending_limit")]
    kept = ["Pengarna räcker inte till fler lektioner.", "Du har tillräckligt med tid."]

    def verdict(outlook, least):
        found = judged(outlook, "nothing" if outlook == "most" else "more_money")
        found.reasons = ["Du har tillräckligt med sparade pengar.", *kept]
        cost = span(20000, 36000, 66000)
        return decide(goal(), facts, [], SHORT, cost, found, TODAY, least=(1, least))

    found = verdict("most", 10000)
    assert (found.code, found.reasons[0].values["needed"]) == ("with_changes", 36000)
    assert [r.text for r in found.reasons[1:]] == kept
    assert verdict("if_changed", 10000).code == "unrealistic"
    # When not even the lowest end of every step fits, it is.
    assert verdict("most", 16000).code == "unrealistic"


def test_judgement_alone_is_never_impossible():
    for outlook in ("most", "if_changed", "almost_none", "cannot_tell"):
        verdict = decide(goal(), [], [], SHORT, FREE, judged(outlook, "other", ["x"]), TODAY)
        assert verdict.code != "impossible"
    assert blocker(goal(), [broken(hard=False)], TODAY) is None


def test_three_unknown_important_answers_cannot_be_judged():
    facts = [
        number(n, None, "h", status="unknown", impact="high", label=f"Q{n}") for n in (1, 2, 3)
    ]
    verdict = decide(goal(), facts, [], SHORT, FREE, judged("most"), TODAY)
    assert (verdict.code, verdict.missing) == ("undetermined", ["Q1", "Q2", "Q3"])


def test_calculated_reasons_come_first():
    verdict = decide(
        goal(SOON), [], [broken(hard=False)], SHORT, FREE, judged("almost_none"), TODAY
    )
    assert [r.code for r in verdict.reasons] == ["check_broken", "judgement"]


def test_currency_of_a_region():
    assert [currency_for(n) for n in ("en_SE", "sv-SE@x=y", "zh_Hans_JP", "en_US@rg=sezzzz")] == [
        "SEK", "SEK", "JPY", "SEK",
    ]  # fmt: skip
    assert currency_for("C") is None and currency_for(None) is None


def test_reworded_questions_are_the_same():
    assert same_question(
        "Vilken nuvarande träningsnivå har du inom simning, cykling och löpning?",
        "Vilken är din nuvarande träningsnivå inom simning, cykling och löpning?",
    )
    assert not same_question(
        "How much money do you currently have saved for this goal?",
        "How much money can you save each month for this goal?",
    )
