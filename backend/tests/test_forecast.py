"""Forecasts of the user's own numbers: the methods, the tests on the past, and what the plan says."""

import json
import struct
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from chronos_series import series as made_up
from chronos_series import weights
from test_pipeline import PARSED, case  # noqa: F401 - a shared fixture

from myriad.config.forecast import BETTER_BY
from myriad.forecast.backtest import backtest, steps_possible, wilson
from myriad.forecast.chronos import Chronos
from myriad.forecast.methods import lightgbm
from myriad.planning.schemas import Understanding
from myriad.planning.units import period_of, without_period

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
    "series": "S1", "only": None, "rows": "all", "each_period": "sum", "counts": "total",
    "label": "Money saved", "unit": "SEK", "aim": "F1", "direction": "at_least", "so_far": None,
}  # fmt: skip


def pick(*forecasts, helps=True):
    names = dict.fromkeys(["S1", *(f["series"] for f in forecasts)])
    judged = [{"series": s, "about": "money put aside", "helps": helps} for s in names]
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
    answers = ("nonsense", pick(SAVED | {"series": "S9"}), pick(SAVED, helps=False))
    for n, answer in enumerate(answers):
        seen = planned(case, tmp_path, monthly(36 - n), answer, name=f"b{n}.csv")
        assert forecasts(seen) == []


def test_an_aim_that_cannot_be_compared_is_left_out(case, tmp_path):  # noqa: F811
    # What each month adds up to is not a total to reach.
    seen = planned(case, tmp_path, monthly(), pick(SAVED | {"counts": "level"}))
    [found] = forecasts(seen)
    assert (found["aim"], found["chance"], found["state"]) == (None, None, "range")
    assert "cannot be compared" in str([m for n, m in case.script.asked if n == "forecast"])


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
        "only": "food", "rows": "out", "counts": "level", "label": "Food", "aim": None,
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
