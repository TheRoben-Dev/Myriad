"""Forecasts of the user's own numbers: the methods, the tests on the past, and what the plan says."""

import json
import struct
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from chronos_series import series as made_up
from chronos_series import weights
from test_pipeline import ASSESSED, PARSED, PLAN, STEP, case  # noqa: F401

from myriad.config.forecast import BETTER_BY
from myriad.db.files import StoredFile
from myriad.forecast.backtest import backtest, steps_possible, wilson
from myriad.forecast.chronos import Chronos
from myriad.forecast.methods import TooShort, lightgbm
from myriad.planning import series
from myriad.planning.pipeline import taken_as_effect
from myriad.planning.prompts import number_text
from myriad.planning.schemas import Evidence, Fact, PickedSeries, Understanding
from myriad.planning.units import period_of, without_period
from myriad.planning.verdict import Enough, denied

DATA = Path(__file__).parent / "data"
LGB = {"lightgbm": lightgbm}


# The models


def write_weights(path: Path, tensors: dict[str, np.ndarray]) -> Path:
    about, parts, at = {}, [], 0
    for name, values in tensors.items():
        raw = values.astype(np.float32).tobytes()
        about[name] = {
            "dtype": "F32", "shape": list(values.shape), "data_offsets": [at, at + len(raw)],
        }  # fmt: skip
        parts.append(raw)
        at += len(raw)
    head = json.dumps(about).encode()
    path.write_bytes(struct.pack("<Q", len(head)) + head + b"".join(parts))
    return path


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    shapes = json.loads((DATA / "chronos.json").read_text())["shapes"]
    return write_weights(tmp_path_factory.mktemp("model") / "tiny.safetensors", weights(shapes))


@pytest.mark.parametrize("name", made_up())
def test_chronos_gives_the_same_as_the_published_code(tiny, name):
    history, steps = made_up()[name]
    expected = json.loads((DATA / "chronos.json").read_text())["expected"][name]
    found = Chronos.load(tiny).forecast(history, steps)
    assert np.abs(found - expected).max() <= 1e-4 * max(history.std(), 1)


def test_chronos_refuses_what_it_cannot_read(tiny, tmp_path):
    model = Chronos.load(tiny)
    for history in ([], [1.0, np.nan]):
        with pytest.raises(ValueError):
            model.forecast(np.array(history), 2)
    (tmp_path / "broken").write_bytes(b"\xff" * 100)
    with pytest.raises(ValueError):
        Chronos.load(tmp_path / "broken")


def weekdays(size, noise=2.0):
    """Busy on workdays, quiet at weekends."""
    days = np.arange(size)
    return 100.0 - 60 * (days % 7 >= 5) + np.random.default_rng(1).normal(0, noise, size)


def test_lightgbm_gives_the_same_answer_every_time():
    first, again = (lightgbm(weekdays(120), 7, 7) for _ in range(2))
    assert (first == again).all()
    assert first.min() < 60 < first.max()  # it has seen that weekends differ


# The tests on the past


def test_a_simple_method_wins_when_there_is_nothing_to_learn():
    noise = np.random.default_rng(2).normal(50, 5, 60)
    result = backtest(noise, 6, 12, LGB)
    assert not result.fitted and result.method == result.simple_method == "average"
    assert result.tried == ["lightgbm"]  # it was tried, and lost
    assert result.state == "chance" and result.low[-1] < 50 < result.high[-1]


def test_a_model_is_used_when_it_is_clearly_better():
    days = np.arange(210)
    # Weekly and slowly higher, which none of the simple methods can follow at once.
    result = backtest(weekdays(210) + 0.5 * days, 14, 7, LGB)
    assert result.fitted and result.method == "lightgbm"
    assert result.error < (1 - BETTER_BY) * result.simple_error


def test_a_model_that_fails_is_left_out():
    def broken(history, steps, season):
        raise RuntimeError("no")

    def strange(history, steps, season):
        return np.full(steps, np.nan)

    result = backtest(weekdays(60), 7, 7, {"broken": broken, "strange": strange})
    assert result.tried == [] and not result.fitted


def test_too_little_history_gives_nothing():
    assert steps_possible(9) == 0 and steps_possible(12) == 2
    assert backtest(np.arange(12.0), 3, 12, {}) is None
    assert backtest(np.arange(12.0), 2, 12, {}).state == "range"  # too few tests for a percentage


def test_the_chance_follows_the_range():
    noise = np.random.default_rng(2).normal(50, 5, 60)
    result = backtest(noise, 6, 12, {})
    low, middle, high = result.chance(50, True)
    assert 0.35 < middle < 0.65 and low < middle < high
    assert result.chance(90, True)[1] < 0.01 and result.chance(90, False)[1] > 0.99
    # Seldom exactly 0 or 1, because there were not that many tests.
    assert result.chance(90, True)[2] > 0.05
    # What has never moved says nothing about how likely it is to.
    assert backtest(np.full(40, 7.0), 3, 12, {}).chance(8, True) is None


def test_ranges_that_would_not_have_held_are_not_shown():
    # Calm for a long time, and then wild.
    random = np.random.default_rng(4)
    wild = np.arange(1, 31) ** 2 * random.choice([-1, 1], 30)
    result = backtest(np.concatenate((random.normal(0, 0.1, 30), wild)), 2, 12, {})
    assert result.state == "unreliable" and result.chance(0, True) is None


def test_a_total_counts_only_the_steps_that_are_left():
    steady = np.full(40, 100.0)
    result = backtest(steady, 5, 12, {}, total=True, skip=2)
    assert list(result.middle) == [0, 0, 100, 200, 300]


def test_wilson():
    low, high = wilson(0.5, 10)
    assert (round(low, 2), round(high, 2)) == (0.31, 0.69)
    assert wilson(0, 5)[0] == pytest.approx(0)


# Reading the tables


def test_periods_in_units():
    assert [period_of(u) for u in ("SEK per month", "kr/vecka", "SEK", "km/h", None)] == [
        "month", "week", None, None, None,
    ]  # fmt: skip
    assert without_period("SEK per month") == "SEK" and without_period("km/h") == "km/h"


SAVED = {
    "series": "S1", "only": [], "rows": "all", "each_period": "sum", "counts": "total",
    "label": "Money saved", "unit": "SEK", "aim": "F1", "direction": "at_least", "so_far": None,
}  # fmt: skip


def pick(*forecasts, link="measures"):
    names = dict.fromkeys(["S1", *(f["series"] for f in forecasts)])
    judged = [{"series": s, "about": "money put aside", "link": link} for s in names]
    return {"judged": judged, "forecasts": list(forecasts)}


def months(count, last=(2026, 11)):
    """The months up to `last`, oldest first."""
    end = last[0] * 12 + last[1] - 1
    return [f"{n // 12}-{n % 12 + 1:02}" for n in range(end - count + 1, end + 1)]


def monthly(count=36, amount=10_000, noise=800, **more):
    values = np.random.default_rng(5).normal(amount, noise, count).round()
    lines = [f"{m},{v:.0f}" for m, v in zip(months(count, **more), values, strict=True)]
    return "month,saved\n" + "\n".join(lines) + "\n"


def planned(case, tmp_path, text, picks, name="budget.csv", **answers):  # noqa: F811
    case.script.answers |= {
        "find_gaps": {"questions": []}, "find_in_tables": {"queries": []}, "forecast": picks,
    } | answers  # fmt: skip
    case.run("understand")
    case.attach(tmp_path / name, text)
    case.run("questions")
    seen = case.run("plan")
    assert seen["stage"] == "planned", seen["job"]
    return seen


def forecasts(seen):
    return seen["latest"]["plan"]["forecasts"]


def test_a_total_is_compared_with_the_goal(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(), pick(SAVED))
    [found] = forecasts(seen)
    # Saving 100 000 until the end of June at about 10 000 a month is not enough.
    assert (found["state"], found["period"], found["aim"]) == ("chance", "month", 100_000)
    assert (found["periods"], found["until"], found["whole_way"]) == (36, "2027-06-30", True)
    # December has nearly passed and nothing is known about it, so it does not count.
    assert found["ahead"][0]["start"] == "2027-01-01" and len(found["ahead"]) == 6
    end = found["ahead"][-1]
    assert end["low"] < 60_000 < end["high"] and found["chance"]["middle"] < 0.05
    assert found["simple_method"] and found["tests"] and found["ranged"]
    # The model gets the result and no percentage, and it is told what it does not show.
    prompt = next(m for n, m in case.script.asked if n == "generate_plan")[1]["content"]
    said = prompt.split("<if_nothing_changes>")[1].split("</if_nothing_changes>")[0]
    assert "Money saved, added up until 2027-06-30: about" in said and "%" not in said
    assert "not show what a plan or a step leads to" in said
    # The verdict is about the plan and stays.
    assert seen["latest"]["plan"]["verdict"]["code"] == "feasible"


def test_forecasts_are_stored_as_predictions(case, tmp_path):  # noqa: F811
    planned(case, tmp_path, monthly(), pick(SAVED))
    with case.store.db.connect() as conn:
        rows = conn.execute(
            "SELECT kind, source, low, high, coverage, unit FROM predictions "
            "WHERE kind LIKE 'forecast%'"
        ).fetchall()
    assert [r["kind"] for r in rows] == ["forecast", "forecast_chance"]
    assert rows[0]["source"] == "data" and rows[0]["coverage"] == 0.8 and rows[0]["unit"] == "SEK"


def test_no_table_means_no_question_about_forecasts(case, tmp_path):  # noqa: F811
    case.script.answers["find_gaps"] = {"questions": []}
    case.run("understand")
    case.run("questions")
    seen = case.run("plan")
    assert forecasts(seen) == [] and case.script.count("forecast") == 0
    assert "if_nothing_changes" not in str(case.script.asked)


def test_a_table_without_dates_is_not_asked_about(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, "what,cost\nrent,8000\nfood,3000\ncar,500\n", pick(SAVED))
    assert forecasts(seen) == [] and case.script.count("forecast") == 0


def test_a_failed_answer_does_not_stop_the_plan(case, tmp_path):  # noqa: F811
    answers = ("nonsense", pick(SAVED | {"series": "S9"}), pick(SAVED, link="pays"))
    for n, answer in enumerate(answers):
        seen = planned(case, tmp_path, monthly(36 - n), answer, name=f"b{n}.csv")
        assert forecasts(seen) == []


def test_an_aim_that_cannot_be_compared_is_left_out(case, tmp_path):  # noqa: F811
    # What each month adds up to is not a total to reach.
    seen = planned(case, tmp_path, monthly(), pick(SAVED | {"counts": "level"}))
    [found] = forecasts(seen)
    assert (found["aim"], found["chance"], found["state"]) == (None, None, "range")
    assert "not per month or any other period" in str(
        [m for n, m in case.script.asked if n == "forecast"]
    )


def test_what_is_saved_already_counts(case, tmp_path):  # noqa: F811
    have = {"label": "saved so far", "value": 45_000, "unit": "SEK", "quote": "45 000 kr",
            "role": "other"}  # fmt: skip
    goal = PARSED | {"numbers": [*PARSED["numbers"], have]}
    with case.store.db.connect() as conn:
        conn.execute("UPDATE projects SET goal = 'Save 100 000 kr in 6 months. I have 45 000 kr'")
    seen = planned(
        case, tmp_path, monthly(), pick(SAVED | {"so_far": "F2"}), parse_goal=goal,
    )  # fmt: skip
    [found] = forecasts(seen)
    assert found["so_far"] == 45_000 and found["ahead"][0]["middle"] > 50_000
    assert found["chance"]["middle"] > 0.8


def test_payments_are_added_up_and_filtered(case, tmp_path):  # noqa: F811
    """An export with several payments a week: only food, as plus numbers, and no half months."""
    random, lines, day = np.random.default_rng(6), ["day,amount,category"], date(2024, 1, 20)
    while day < date(2026, 12, 12):
        lines.append(f"{day},-{random.integers(150, 250)},food")
        if day.day < 4:
            lines.append(f"{day},30000,salary")
        day += timedelta(days=int(random.integers(1, 4)))
    food = SAVED | {
        "only": ["food"], "rows": "out", "counts": "level", "label": "Food", "aim": None,
        "direction": None,
    }  # fmt: skip
    seen = planned(case, tmp_path, "\n".join(lines) + "\n", pick(food), name="bank.csv")
    [found] = forecasts(seen)
    assert (found["history"][0]["start"], found["history"][-1]["start"]) == (
        "2024-02-01", "2026-11-01",
    )  # fmt: skip
    assert all(2000 < h["value"] < 4500 for h in found["history"])
    assert found["ahead"][-1]["low"] >= 0
    asked = next(m for n, m in case.script.asked if n == "forecast")[1]["content"]
    assert 'Groups in "category": food, salary' in asked and "both plus and minus" in asked


def test_a_level_uses_weeks_when_months_are_too_long(case, tmp_path):  # noqa: F811
    goal = PARSED | {
        "target": "Weigh 78 kg", "success": ["78 kg"], "currency": None,
        "deadline": {"kind": "from_now", "date": None, "amount": 6, "unit": "weeks"},
        "numbers": [{"label": "weight", "value": 78, "unit": "kg", "quote": "78 kg", "role": "other"}],
    }  # fmt: skip
    with case.store.db.connect() as conn:
        conn.execute("UPDATE projects SET goal = 'Weigh 78 kg in 6 weeks'")
    random = np.random.default_rng(7)
    days = [date(2026, 3, 1) + timedelta(days=n) for n in range(303)]
    lines = [f"{d},{88 - n * 0.02 + random.normal(0, 0.4):.1f}" for n, d in enumerate(days)]
    weight = SAVED | {
        "each_period": "average", "counts": "level", "unit": "kg", "label": "Weight",
        "direction": "at_most",
    }  # fmt: skip
    seen = planned(
        case, tmp_path, "day,weight\n" + "\n".join(lines) + "\n", pick(weight), parse_goal=goal,
        check_numbers={"checks": []},
    )  # fmt: skip
    [found] = forecasts(seen)
    assert (found["period"], found["state"], found["aim"]) == ("week", "chance", 78)
    assert 80 < found["ahead"][-1]["middle"] < 83 and found["chance"]["middle"] < 0.1


def test_short_and_broken_histories_say_so(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(5), pick(SAVED))
    [found] = forecasts(seen)
    assert (found["state"], found["periods"], found["ahead"]) == ("too_short", 5, [])
    assert "if_nothing_changes" not in str(case.script.asked[-1])


def test_a_deadline_further_away_than_can_be_tested(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(14), pick(SAVED))
    [found] = forecasts(seen)
    # Seven months are needed, and 14 months of history allow three.
    assert (found["whole_way"], found["until"], found["chance"]) == (False, "2027-02-28", None)


def test_no_deadline_is_not_one_far_away(case, tmp_path):  # noqa: F811
    set_goal(case, "Spend at most 1 500 kr per month on restaurants")
    goal = PER_MONTH | {"deadline": {"kind": "none", "date": None, "amount": None, "unit": None}}
    right = FOOD | {"only": ["restaurants"], "aim": "F1", "direction": "at_most"}
    until = date(2026, 12, 12)
    for text in (bank(until), bank(until).split("2025-09-", 1)[0].rsplit("\n", 1)[0] + "\n"):
        seen = planned(case, tmp_path, text, pick(right), name="bank.csv", parse_goal=goal)
        [found] = forecasts(seen)
        assert (found["has_deadline"], found["whole_way"], found["aim"]) == (False, True, 1500)
        assert found["chance"] is None


def test_missing_months_are_not_zero(case, tmp_path):  # noqa: F811
    lines = monthly(36).splitlines()
    del lines[20]
    seen = planned(case, tmp_path, "\n".join(lines) + "\n", pick(SAVED))
    assert min(h["value"] for h in forecasts(seen)[0]["history"]) > 5000


def test_a_forecast_can_be_left_out(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(), pick(SAVED))
    key, asked = forecasts(seen)[0]["key"], case.script.count("forecast")
    path = f"/projects/{case.id}/forecasts"
    assert case.http.put(path, json={"key": key, "leave_out": True}).status_code == 204
    seen = case.read()
    assert seen["not_forecast"] == [key] and forecasts(seen)  # until the next plan
    assert forecasts(case.run("plan")) == [] and case.script.count("forecast") == asked
    case.http.put(path, json={"key": key, "leave_out": False})
    assert forecasts(case.run("plan"))


def test_a_choice_has_no_forecast(case, tmp_path):  # noqa: F811
    options = Understanding(
        target="Choose", success=[], constraints=[], options=["Keep", "Sell"], matters=[],
        deadline=None, currency=None, stakes=[],
    )  # fmt: skip
    case.attach(tmp_path / "budget.csv", monthly())
    assert not case.planner._can_forecast(case.id, options)
    assert case.planner._can_forecast(case.id, options.model_copy(update={"options": []}))


# What Gemma did wrong on the Mac


def bank(until=date(2026, 12, 12)):
    random, lines, day = np.random.default_rng(6), ["day,amount,category"], date(2024, 1, 20)
    while day < until:
        lines.append(f"{day},-{random.integers(150, 250)},food")
        if day.day < 4:
            lines += [f"{day},30000,salary", f"{day},-9000,rent"]
        if random.random() < 0.3:
            lines.append(f"{day},-{random.integers(200, 600)},restaurants")
        day += timedelta(days=int(random.integers(1, 4)))
    return "\n".join(lines) + "\n"


def told(case):  # noqa: F811
    """What the model was asked to correct."""
    return str([m[3:] for n, m in case.script.asked if n == "forecast"])


FOOD = SAVED | {
    "only": ["food"], "rows": "out", "counts": "level", "label": "Food", "aim": None, "direction": None,
}  # fmt: skip
PER_MONTH = PARSED | {
    "target": "Spend at most 1500 kr per month on restaurants", "success": ["1500 kr per month"],
    "numbers": [{"label": "limit", "value": 1500, "unit": "SEK per month",
                 "quote": "1 500 kr per month", "role": "other"}],
}  # fmt: skip


def set_goal(case, text):  # noqa: F811
    with case.store.db.connect() as conn:
        conn.execute("UPDATE projects SET goal = ?", (text,))


def test_money_that_only_pays_for_the_goal_is_not_forecast(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, bank(), pick(FOOD, link="pays"), name="bank.csv")
    assert forecasts(seen) == [] and 'its link is not "measures"' in told(case)


def test_a_goal_that_is_no_number_has_no_forecast(case, tmp_path):  # noqa: F811
    """Asked without the table, because a bank export made a trip a question of the account."""
    kind = {"decided_by": "if the trip is booked", "kind": "result"}
    seen = planned(case, tmp_path, bank(), pick(FOOD), name="bank.csv", kind_of_goal=kind)
    assert forecasts(seen) == [] and case.script.count("forecast") == 0
    asked = next(m for n, m in case.script.asked if n == "kind_of_goal")[1]["content"]
    assert "bank.csv" not in asked and "Save 100000 SEK" in asked


def test_a_budget_is_nothing_to_reach(case, tmp_path):  # noqa: F811
    set_goal(case, "Plan a trip for at most 20 000 kr in 6 months")
    goal = PARSED | {"target": "A trip", "success": ["It is booked"], "numbers": [
        {"label": "budget", "value": 20_000, "unit": "SEK", "quote": "20 000 kr", "role": "spending_limit"}
    ]}  # fmt: skip
    salary = FOOD | {"only": ["salary"], "rows": "in", "counts": "total", "aim": "F1",
                     "direction": "at_least"}  # fmt: skip
    seen = planned(case, tmp_path, bank(), pick(salary), name="bank.csv", parse_goal=goal)
    assert "is the most the user will spend" in told(case)
    assert [f["aim"] for f in forecasts(seen)] == [None]


@pytest.mark.parametrize("each", ["last", "average"])
def test_an_amount_for_each_month_is_no_balance(case, tmp_path, each):  # noqa: F811
    wrong = SAVED | {"each_period": each, "counts": "level"}
    seen = planned(case, tmp_path, monthly(), [pick(wrong), pick(SAVED)])
    [found] = forecasts(seen)
    assert (found["each_period"], found["counts"], found["aim"]) == ("sum", "total", 100_000)
    assert "they are no balance" in told(case)
    asked = next(m for n, m in case.script.asked if n == "forecast")[1]["content"]
    assert "newest first" in asked and "does not build on the one before" in asked


def test_a_balance_that_grows_is_one(case, tmp_path):  # noqa: F811
    lines = [f"{m},{20_000 + 3000 * n}" for n, m in enumerate(months(30))]
    balance = SAVED | {"each_period": "last", "counts": "level", "label": "Balance"}
    seen = planned(case, tmp_path, "month,saved\n" + "\n".join(lines) + "\n", pick(balance))
    [found] = forecasts(seen)
    assert (found["each_period"], found["aim"]) == ("last", 100_000)
    assert case.script.count("forecast") == 1


def test_a_number_from_the_column_itself_is_no_start():
    fact = Fact(
        number=2, source="file", status="known", label="current savings", input="number", unit="SEK",
        value=8320,
        evidence=Evidence(
            file_id="1", file="b.csv", place="table", where="b", sql="SELECT max(saved) FROM b",
            scanned=False, certain=True, file_changed_at="", found_at="",
        ),
    )  # fmt: skip
    one = series.Series(
        ref="S1", file=StoredFile(id="1", name="b.csv", size=1, changed_at="", added_at="", status="ready"),
        query=lambda _: [], table="b", dates="month", day="", values="saved", signed=False, rows=9,
        first=date(2026, 1, 1), last=date(2026, 9, 1), average=8000,
    )  # fmt: skip
    aim = fact.model_copy(
        update={"number": 1, "source": "goal", "evidence": None, "value": 100_000}
    )
    picked = PickedSeries(**SAVED | {"so_far": "F2"})
    [problem] = series.problems(picked, {"S1": one}, [aim, fact])
    assert "was read from these numbers themselves" in problem
    assert series.problems(PickedSeries(**SAVED), {"S1": one}, [aim, fact]) == []


@pytest.mark.parametrize("wrong", [{"each_period": "average"}, {"counts": "total"}, {"aim": None}])
def test_an_aim_per_month_is_kept(case, tmp_path, wrong):  # noqa: F811
    set_goal(case, "Spend at most 1 500 kr per month on restaurants in 6 months")
    right = FOOD | {"only": ["restaurants"], "aim": "F1", "direction": "at_most"}
    seen = planned(
        case, tmp_path, bank(), [pick(right | wrong), pick(right)], name="bank.csv", parse_goal=PER_MONTH,
    )  # fmt: skip
    [found] = forecasts(seen)
    assert (found["aim"], found["each_period"], found["unit"]) == (1500, "sum", "SEK")
    assert case.script.count("forecast") == 2


def test_names_and_groups_as_the_model_writes_them(case, tmp_path):  # noqa: F811
    named = FOOD | {
        "series": 'S1 "amount" by "day" in bank.csv, table bank',
        "only": ["Food, restaurants"],
    }
    seen = planned(case, tmp_path, bank(), pick(named), name="bank.csv")
    [found] = forecasts(seen)
    assert found["only"] == ["food", "restaurants"] and "Write only its name" not in told(case)
    [food] = forecasts(planned(case, tmp_path, bank(date(2026, 12, 9)), pick(FOOD), name="b2.csv"))
    assert found["ahead"][0]["middle"] > food["ahead"][0]["middle"]


def test_a_table_without_groups_has_none_to_choose(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(), pick(SAVED | {"only": ["saved"]}))
    assert forecasts(seen)[0]["only"] == [] and case.script.count("forecast") == 1
    assert "Groups in" not in str(case.script.asked)


def test_only_the_rows_that_are_left_out_are(case, tmp_path):  # noqa: F811
    both = pick(FOOD, FOOD | {"only": ["restaurants"], "label": "Restaurants"})
    seen = planned(case, tmp_path, bank(), both, name="bank.csv")
    keys = [f["key"] for f in forecasts(seen)]
    assert len(set(keys)) == 2
    path = f"/projects/{case.id}/forecasts"
    case.http.put(path, json={"key": keys[0], "leave_out": True})
    assert [f["key"] for f in forecasts(case.run("plan"))] == keys[1:]


def test_a_time_that_is_no_time_does_not_stop_the_goal(case):  # noqa: F811
    for deadline in (
        {"kind": "from_now", "date": None, "amount": None, "unit": None},
        {"kind": "date", "date": None, "amount": None, "unit": None},
        {"kind": "date", "date": "sommar", "amount": None, "unit": None},
        {"kind": "from_now", "date": None, "amount": 7, "unit": "months"},
    ):
        case.script.answers["parse_goal"] = PARSED | {
            "deadline": deadline, "success": ["Done"], "numbers": PARSED["numbers"][:1],
        }  # fmt: skip
        _, understanding, _ = case.understood("Save 100 000 kr from this summer")
        assert understanding.deadline is None


def test_a_forecast_is_not_written_as_an_effect(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(), pick(SAVED))
    middle = number_text(forecasts(seen)[0]["ahead"][-1]["middle"])
    bare = f"You will have {middle} SEK by then."
    case.script.answers["explain"] = {"summary": f"Start with the largest cost. {bare}"}
    asked = case.script.count("explain")
    assert case.run("plan")["latest"]["plan"]["summary"] == "Start with the largest cost."
    assert case.script.count("explain") == asked + 3
    said = f"If nothing changes, you will have {middle} SEK by then."
    case.script.answers["explain"] = {"summary": said}
    assert case.run("plan")["latest"]["plan"]["summary"] == said


@pytest.mark.parametrize(
    ("sentence", "wrong"),
    [("Din vikt blir 80,75 kg till sommaren.", True), ("Om inget ändras blir den 80,75 kg.", False),
     ("Your weight is 80.75 kg by then", True), ("If you carry on as before, it is 80.75 kg", False),
     ("You weigh 84 kg now", False),
     ("This will result in about 80.75 kg if nothing changes.", True),
     ("Du sparar mer, vilket ger 80,75 kg om inget ändras.", True)],
)  # fmt: skip
def test_words_that_say_what_a_forecast_is_about(sentence, wrong):
    assert taken_as_effect(sentence, {80.75}) == wrong


def test_the_judge_does_not_see_the_forecast(case, tmp_path):  # noqa: F811
    planned(case, tmp_path, monthly(), pick(SAVED))
    asked = {n: m[1]["content"] for n, m in case.script.asked}
    assert "<if_nothing_changes>" in asked["generate_plan"]
    assert "<if_nothing_changes>" not in asked["judge_feasibility"]


def test_a_model_that_needs_more_history_is_tested_on_the_later_days():
    history = weekdays(30) * 1.0
    seen = []

    def late(known, steps, season):
        seen.append(len(known))
        if len(known) < 16:
            raise TooShort
        return weekdays(60)[len(known) : len(known) + steps]

    result = backtest(history, 5, 7, {"late": late})
    assert min(seen) < 16 and result.tried == ["late"] and result.method == "late"
    # Two tests side by side are the least.
    late_only = lambda known, s, n: late(known, s, n) if len(known) > 24 else late(known[:1], s, n)
    assert backtest(history, 5, 7, {"late": late_only}).tried == []


TOO_LOW = ASSESSED | {
    "outlook": "almost_none",
    "reasons": ["Your savings and surplus are insufficient to reach the target within the time."],
    "change": {"kind": "more_time", "text": "Take more time."},
}


def test_a_verdict_does_not_deny_what_the_table_shows(case, tmp_path):  # noqa: F811
    """From a real run: "unrealistic" beside a forecast of 99%."""
    seen = planned(case, tmp_path, monthly(amount=25_000), pick(SAVED), judge_feasibility=TOO_LOW)
    assert forecasts(seen)[0]["chance"]["low"] > 0.67
    verdict = seen["latest"]["plan"]["verdict"]
    assert verdict["code"] == "feasible"
    assert "most likely reach" in verdict["reasons"][0]["text"]
    assert "never say that it is too little" in str(case.script.asked)
    # When the table does not show it, the opinion counts.
    case.script.answers["forecast"] = pick(SAVED | {"aim": None, "direction": None})
    assert case.run("plan")["latest"]["plan"]["verdict"]["code"] == "unrealistic"


def test_something_else_can_still_stop_the_goal(case, tmp_path):  # noqa: F811
    other = TOO_LOW | {"reasons": ["The account is locked until the year after."]}
    seen = planned(case, tmp_path, monthly(amount=25_000), pick(SAVED), judge_feasibility=other)
    assert seen["latest"]["plan"]["verdict"]["code"] == "unrealistic"
    assert case.script.count("judge_feasibility") == 2


@pytest.mark.parametrize(
    ("text", "wrong"),
    [("The average savings rate is too low", True), ("Your savings will not reach the target", True),
     ("Ditt överskott räcker inte till målet", True), ("Sparandet är för lågt för att nå målet", True),
     ("Your surplus is more than enough", False), ("If the car breaks, your savings are not enough", False),
     ("The evenings are too short for training", False)],
)  # fmt: skip
def test_words_that_deny_the_sums(text, wrong):
    assert denied(text, Enough("", "")) == wrong


def test_a_forecast_is_no_target_in_a_step(case, tmp_path):  # noqa: F811
    seen = planned(case, tmp_path, monthly(), pick(SAVED))
    middle = number_text(forecasts(seen)[0]["ahead"][-1]["middle"])
    aims = STEP | {"action": f"Check that you are on track to exceed {middle} if nothing changes"}
    case.script.answers["generate_plan"] = [PLAN | {"steps": [aims]}, PLAN | {"steps": [STEP]}]
    plan = case.run("plan")["latest"]["plan"]
    assert middle not in plan["steps"][0]["action"]
    assert "Use the user's own target there" in str(case.script.asked)
