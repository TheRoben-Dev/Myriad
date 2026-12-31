"""The simulation, published rates and the choice between plans. No model is involved."""

from datetime import UTC, date, datetime, timedelta

import pytest
from test_calculate import FREE, SHORT, SOON, TODAY, goal, judged

from myriad.config.estimates import LEVELS
from myriad.planning.calculate import (
    effects,
    exactly,
    misses_deadline,
    only_repeats_deadline,
    plenty_of_time,
    size,
    time_left,
)
from myriad.planning.numbers import share_in
from myriad.planning.pick import pick
from myriad.planning.rates import applied, candidates, listed_rates
from myriad.planning.schemas import (
    BaseRate,
    Chance,
    Effect,
    Evidence,
    Fact,
    Likelihood,
    PlanRisk,
    RiskSize,
    Step,
    Variant,
)
from myriad.planning.simulate import level, simulate
from myriad.planning.verdict import decide


def step(days, cost=(0, 0), after=()):
    spans = {"days": days, "cost": cost}
    spans = {k: exactly(v) if isinstance(v, int) else size(*v) for k, v in spans.items()}
    return Step(
        action="a", reason="r", owner="o", after=list(after), done_when="d", assumptions=[], **spans
    )


def risk(chance=(0.2, 0.55), source="estimate", at=None, stops=False, days=None, same=None):
    effect = Effect(
        stops=stops, days=size(*days) if days else None, cost=None, same_cause_as=same,
        chance=Likelihood(low=chance[0], high=chance[1], source=source),
    )  # fmt: skip
    return PlanRisk(
        description="d", cause="c", affects="a", step=at, likelihood="medium", impact="high",
        warning_sign="w", prevention="p", fallback="f", reversible="no", effect=effect,
    )  # fmt: skip


def test_exact_numbers_give_an_exact_result():
    result = simulate([step(3, 100), step(4, 50, [1]), step(5)], [], 7, 150)
    assert (result.total_days.low, result.total_days.high) == (7, 7)
    assert (result.total_cost.typical, result.total_cost.source) == (150, "calculated")
    assert (result.chance.middle, result.chance.source) == (1, "calculated")
    assert result.drivers == []
    assert simulate([step(8)], [], 7, None).chance.high == 0


def test_the_same_plan_always_gives_the_same_result():
    plan = ([step((7, 35)), step((30, 180), (10, 100), [1])], [risk(days=(7, 35))], 90, 60)
    assert simulate(*plan) == simulate(*plan)
    assert simulate(*plan) != simulate(*plan, seed=1)


def test_time_follows_the_steps_that_wait():
    side_by_side = simulate([step((7, 35)), step((7, 35))], [], None, None).total_days
    in_a_row = simulate([step((7, 35)), step((7, 35), after=[1])], [], None, None).total_days
    assert in_a_row.typical > 1.5 * side_by_side.typical
    assert 14 < in_a_row.low < in_a_row.high < 70


def test_a_plan_without_limits_has_no_chance():
    assert simulate([step((1, 7))], [risk(days=(1, 7))], None, None).chance is None


def test_a_share_is_as_large_as_the_likelihood():
    result = simulate([step(1)], [risk((0.3, 0.3), stops=True)], None, None)
    assert result.chance.middle == pytest.approx(0.7, abs=0.015)
    assert result.chance.counts == ["stops"]


def test_risks_with_one_cause_happen_together():
    apart = simulate([step(1)], [risk((0.4, 0.4), stops=True)] * 2, None, None)
    second = risk((0.4, 0.4), stops=True, same=1)
    together = simulate([step(1)], [risk((0.4, 0.4), stops=True), second], None, None)
    assert apart.chance.middle == pytest.approx(0.36, abs=0.02)
    assert together.chance.middle > apart.chance.middle + 0.1


def test_a_delay_only_counts_where_it_happens():
    # The second step is so short that a week more changes nothing.
    steps = [step(100), step(1)]
    assert simulate(steps, [risk((1, 1), at=2, days=(7, 8))], None, None).total_days.high == 100
    assert simulate(steps, [risk((1, 1), at=1, days=(7, 8))], None, None).total_days.low > 106


def test_a_result_is_as_weak_as_what_it_rests_on():
    published = risk((0.3, 0.4), "base_rate", stops=True)
    assert simulate([step(1)], [published], 7, None).chance.source == "base_rate"
    # From a real run: "100 % to 100 %" that rested on guessed times only.
    sure = simulate([step((1, 2))], [], 100, None).chance
    assert (sure.low, sure.high, sure.source) == (1, 1, "estimate")
    assert simulate([step((100, 200))], [], 10, None).chance.source == "estimate"
    assert simulate([step((1, 2))], [published], 100, None).chance.source == "estimate"
    # Without a deadline the time does not count, so neither does the guess about it.
    assert simulate([step((1, 2))], [published], None, None).chance.source == "base_rate"
    assert simulate([step((7, 35))], [published], 14, None).chance.source == "estimate"
    # Nor is a delay known because its likelihood is.
    late = risk((0.5, 0.6), "base_rate", days=(1, 60))
    result = simulate([step(5)], [late], 20, None)
    assert result.chance.source == result.total_days.source == "estimate"


def test_what_matters_most_comes_first():
    steps = [step((1, 2)), step((30, 180), (10, 20)), step((1, 7), (1000, 10000))]
    found = simulate(steps, [], None, 5000).drivers
    assert [(d.kind, d.number, d.moves) for d in found][:2] == [
        ("step_cost", 3, "cost"), ("step_days", 2, "days"),
    ]  # fmt: skip
    assert found[0].low < found[0].high


def test_levels():
    assert [level(s) for s in (0, 0.3, 0.5, 0.7, 1)] == ["low", "low", "medium", "high", "high"]


def test_effects_of_risks():
    sizes = [
        RiskSize(
            risk=1, only_too_little_money=False, effect="delay_and_cost", delay="weeks", cost="10-100",
            same_cause_as=None,
        )
    ]  # fmt: skip
    # From a real run: a budget that was too small got a cost of its own.
    marked = [sizes[0].model_copy(update={"only_too_little_money": True})]
    text = risk().model_copy(update={"description": "Your budget does not cover the premises"})
    short = effects(marked, [text], {})[0]
    assert (short.days.low, short.cost, short.stops) == (7, None, False)
    risks = [risk(), risk()]
    first, second = effects(sizes, risks, {2: PASSED})
    assert (first.days.low, first.cost.high, first.chance.source) == (7, 100, "estimate")
    assert (second.days, second.stops, second.chance.source) == (None, False, "base_rate")


@pytest.mark.parametrize(
    "text",
    [
        "The service provider cannot arrive before the Sunday deadline",
        "Permit delays prevent you from opening by the deadline",
        "Förseningar i myndighetsbeslut",
        "Dolda driftskostnader äter upp din budget",
        "Du hinner inte boka tid för förarprov före deadline",
        "Tidsplanen spricker på grund av väder",
    ],
)
def test_real_trouble_counts_even_if_the_model_calls_it_a_shortage(text):
    size = RiskSize(
        risk=1, only_too_little_money=True, effect="delay_and_cost", delay="weeks", cost="10-100",
        same_cause_as=None,
    )  # fmt: skip
    effect = effects([size], [risk().model_copy(update={"description": text})], {})[0]
    assert effect.days and effect.cost


@pytest.mark.parametrize(
    ("text", "late"),
    [
        ("The service provider cannot arrive before the Sunday deadline", True),
        ("Legal or permit delays prevent you from opening by the 2027-12-31 deadline", True),
        ("You fail to meet the Sunday deadline due to the volume of furniture", True),
        ("Du hinner inte boka tid för förarprov före deadline", True),
        ("Deadlinen missas på grund av väder", True),
        ("The permit takes longer than expected", False),
        ("Rushing towards the deadline leads to injuries", False),
        ("You do not enjoy running", False),
    ],
)
def test_a_missed_deadline_counts_whatever_the_size(text, late):
    size = RiskSize(
        risk=1, only_too_little_money=False, effect="delay", delay="a few minutes", cost="1-10",
        same_cause_as=None,
    )  # fmt: skip
    named = risk((0.5, 0.9)).model_copy(update={"description": text, "likelihood": "high"})
    named.effect = effects([size], [named], {})[0]
    assert named.effect.misses_deadline is late
    result = simulate([step((0.04, 0.5))], [named], 4, None)
    assert (result.chance.middle < 0.5) is late
    if late:
        assert result.drivers[0].moves == "late"
        # Without a deadline it is a delay like any other.
        assert simulate([step(1)], [named], None, None).chance is None


MINUTES, DAYS, WEEKS = (0.007, 0.042), (1, 7), (7, 35)


@pytest.mark.parametrize(
    ("text", "size", "left", "kept"),
    [
        # From real runs: easy errands became "only with changes", or showed a high risk beside a high
        # chance, because of these.
        ("Du hinner inte genomföra köpet innan deadline den 2027-01-02", MINUTES, 2, False),
        ("You fail to identify the genre before the deadline", MINUTES, 3, False),
        ("Du hinner inte genomföra köpet", MINUTES, 3, False),
        ("Du hinner inte till butiken innan lördagen", MINUTES, 3, False),
        ("You run out of time", MINUTES, 3, False),
        ("You do not get to the shop today", (0.0007, 0.0104), 0, False),
        # These name a cause, or the steps do need the time.
        ("The service provider cannot arrive before the Sunday deadline", MINUTES, 4, True),
        ("You do not get there in time because the shop closes early", MINUTES, 3, True),
        ("Du hinner inte dit eftersom bussarna är inställda", MINUTES, 3, True),
        ("Legal or permit delays prevent you from opening by the 2027-12-31 deadline", DAYS, 366, True),
        ("You fail to meet the Sunday deadline due to the volume of furniture", DAYS, 4, True),
        ("Du hinner inte boka tid för förarprov före deadline", WEEKS, 90, True),
        ("Du hinner inte träna tillräckligt", WEEKS, 90, True),
        ("You do not find the shop", MINUTES, 3, True),
    ],
)  # fmt: skip
def test_a_risk_that_only_repeats_the_deadline_is_left_out(text, size, left, kept):
    deadline = TODAY + timedelta(days=left)
    steps = [step(size), step(size, after=[1])]
    named = risk((0.5, 0.9)).model_copy(update={"description": text})
    repeats = plenty_of_time(steps, time_left(deadline, TODAY)) and only_repeats_deadline(
        named, deadline, TODAY
    )
    assert repeats is not kept


@pytest.mark.parametrize(
    ("text", "left", "late"),
    [
        ("Du hinner inte till butiken innan lördagen", 3, True),
        ("The parcel does not arrive before Saturday", 3, True),
        ("The parcel does not arrive before Saturday", 4, False),  # that is Sunday
        ("Butiken öppnar inte före lördag", 10, False),  # not this one
        ("The paint is not dry by 2 January", 3, True),
        ("Färgen torkar inte före den 2 januari", 3, True),
        ("The shop is not open today", 0, True),
        ("Varan kommer inte före i morgon", 1, True),
        ("You are too tired after a long day", 0, False),
    ],
)
def test_the_day_of_the_deadline_can_have_other_names(text, left, late):
    assert misses_deadline(text, TODAY + timedelta(days=left), TODAY) is late


def test_a_deadline_today_leaves_the_rest_of_the_day():
    assert [time_left(TODAY + timedelta(days=n), TODAY) for n in (-1, 0, 1)] == [-1, 0.5, 1]
    assert time_left(None, TODAY) is None
    errand = simulate([step((0.007, 0.042))], [], time_left(TODAY, TODAY), None)
    assert errand.chance.middle == 1
    assert simulate([step((1, 7))], [], time_left(TODAY, TODAY), None).chance.middle == 0


def test_a_shortage_of_money_does_not_stop_the_plan_too():
    size = RiskSize(
        risk=1, only_too_little_money=True, effect="stops", delay="days", cost="1-10",
        same_cause_as=None,
    )  # fmt: skip
    short = risk().model_copy(update={"description": "Your budget does not cover the premises"})
    assert not effects([size], [short], {})[0].stops


def test_listed_figures_say_which_risk_they_count():
    found = {r.id: r.risk for r in listed_rates()}
    # Someone who starts smoking again is not the opposite of the share who quit in a year.
    assert not found["quit-smoking"] and not found["weight-kept-off"]
    assert found["driving-test-school"] and found["running-injury"]


@pytest.mark.parametrize(
    ("goal_text", "risk_text", "counted"),
    [
        ("Pass the driving test", "You fail the driving test", True),
        ("Pass the driving test", "You do not pass on the first try of the test", True),
        ("Pass the driving test", "You fail to practise enough before the test", False),
        ("Pass the driving test", "The cost of failing the test exceeds your budget", False),
        ("Ta körkort", "Du blir underkänd på uppkörningen", True),
        ("Ta körkort", "Du misslyckas med att öva inför provet", False),
        ("Run a marathon", "A knee injury stops the training", True),
        ("Springa ett maraton", "En knäskada stoppar träningen", True),
        ("Run a marathon", "The race is cancelled", False),
        ("Open a café", "The business goes bankrupt in the first year", True),
        ("Open a café", "The permit is delayed", False),
    ],
)
def test_a_listed_figure_knows_its_risk(goal_text, risk_text, counted):
    understanding = goal().model_copy(update={"target": goal_text, "success": []})
    found = candidates(understanding, [], "en")
    assert found and any(c.is_about(risk_text) for c in found) is counted


# Published rates

PASSED = BaseRate(
    what="Tests passed", low=0.4, high=0.4, population="All", period="2024", fit="close",
    difference="d", name="n", url=None, published=None, quote=None,
)  # fmt: skip


def test_a_rate_is_widened_for_the_user():
    low, high = applied(PASSED)
    assert 0.3 < low < 0.4 < high < 0.5
    far = applied(PASSED.model_copy(update={"fit": "partly"}))
    assert far[0] < low and far[1] > high
    low, high = applied(PASSED.model_copy(update={"opposite": True}))
    assert low < 0.6 < high
    assert applied(PASSED.model_copy(update={"low": 0, "high": 1})) != (0, 1)


@pytest.mark.parametrize(
    ("text", "share"),
    [
        ("About 35 % pass the first time.", (0.35, 0.35)),
        ("Between 20 and 30 percent give up.", (0.2, 0.3)),
        ("20–30 % slutar", (0.2, 0.3)),
        ("3 of 10 fail", (0.3, 0.3)),
        ("one in five shops closes", (0.2, 0.2)),
        ("40 % of men and 60 % of women", None),
        ("It rose by 140 %", None),
        ("They won 5 in 2020", None),
        ("The fee is 300 SEK", None),
    ],
)
def test_shares_in_a_quote(text, share):
    assert share_in(text) == (pytest.approx(share) if share else None)


def test_the_list_is_complete():
    rates = listed_rates()
    assert len({r.id for r in rates}) == len(rates)
    for rate in rates:
        assert 0 < rate.low <= rate.high < 1
        for text in (rate.what, rate.population, rate.period):
            assert set(text) == {"en", "sv"}
        assert date.fromisoformat(rate.checked)


@pytest.mark.parametrize(
    ("target", "found"),
    [
        ("Open a café in Uppsala", 2),
        ("Starta ett företag", 2),
        ("Run a marathon in under four hours", 1),
        ("Klara uppkörningen och ta körkort", 2),
        ("Sluta röka före sommaren", 1),
        ("Buy milk", 0),
        ("Save for a boat", 0),
    ],
)
def test_the_list_only_offers_what_fits(target, found):
    about = goal().model_copy(update={"target": target, "success": []})
    assert len(candidates(about, [], "en")) == found


def test_a_fact_from_a_page_can_be_a_rate():
    def fact(n, quote, value, status="known"):
        now = datetime.now(UTC).isoformat()
        evidence = Evidence(
            file_id="x", file="example.org", place="page", where="", quote=quote, scanned=False,
            certain=True, file_changed_at=now, found_at=now,
        )  # fmt: skip
        return Fact(
            number=n, source="web", status=status, label="Who finish", input="number", unit="%",
            value=value, evidence=evidence,
        )  # fmt: skip

    facts = [
        fact(1, "Around 42 % finish the course.", 42),
        fact(2, "The fee is 300 SEK.", 300),
        fact(3, "Around 42 % finish within 3 years.", 3),
        fact(4, "Around 42 % finish the course.", 42, "unsure"),
    ]
    assert [(c.ref, c.low) for c in candidates(goal(), facts, "en")] == [("F1", 0.42)]


# The verdict


def test_few_who_succeed_is_not_simply_feasible():
    def verdict(**more):
        rate = PASSED.model_copy(update={"low": 0.1, "high": 0.1} | more)
        return decide(goal(SOON), [], [], SHORT, FREE, judged("most"), TODAY, rates=[rate])

    found = verdict()
    assert (found.code, found.source) == ("with_changes", "base_rate")
    assert found.reasons[0].code == "few_succeed"
    assert verdict(fit="partly").code == "feasible"
    assert verdict(low=0.6, high=0.6).code == "feasible"
    # A rate can never make a goal impossible or unrealistic on its own.
    assert verdict(low=0.01, high=0.01).code == "with_changes"


def test_only_a_chance_that_is_low_when_read_kindly_changes_the_verdict():
    def verdict(high):
        chance = Chance(
            low=0.05, middle=0.1, high=high, level_low="low", level_high=level(high),
            source="estimate", counts=["stops"],
        )  # fmt: skip
        return decide(goal(), [], [], SHORT, FREE, judged("most"), TODAY, chance=chance).code

    assert verdict(LEVELS[0] - 0.1) == "with_changes"
    assert verdict(LEVELS[0] + 0.1) == "feasible"


# Choosing between plans


def variant(days=10, cost=100, chance=None, lasting=0):
    result = chance is not None and Chance(
        low=chance, middle=chance, high=chance, level_low="low", level_high="low",
        source="estimate", counts=["time"],
    )  # fmt: skip
    return Variant(
        title="t", approach="a", steps=[], total_days=exactly(days), total_cost=exactly(cost),
        chance=result or None, risks=[risk()] * lasting, side_effects=[], assumptions=[],
    )  # fmt: skip


@pytest.mark.parametrize(
    ("plans", "best", "why"),
    [
        ([variant()], 0, []),
        ([variant(chance=0.3), variant(chance=0.8, cost=900)], 1, ["likelier"]),
        ([variant(chance=0.75, lasting=1), variant(chance=0.7)], 1, ["less_lasting"]),
        ([variant(cost=500), variant(cost=100)], 1, ["cheaper"]),
        ([variant(days=9), variant(days=2)], 1, ["faster"]),
        # Rough numbers that nearly agree leave the order as it was.
        ([variant(days=10), variant(days=9)], 0, ["close"]),
        # Nothing is likely, but one can work.
        ([variant(chance=0.0), variant(chance=0.04, cost=900)], 1, ["likelier"]),
        ([variant(chance=0.0), variant(chance=0.0, cost=10)], 1, ["cheaper"]),
    ],
)
def test_the_plan_to_recommend(plans, best, why):
    assert pick(plans) == (best, why)
