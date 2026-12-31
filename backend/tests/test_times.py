"""Times in words are compared by code, as money is."""

import pytest

from myriad.planning.schemas import Fact
from myriad.planning.times import waiting_check, wrong_times


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        # From a real run, with 51 days left.
        ("The delivery takes 6 weeks, which exceeds your deadline of 51 days.", True),
        ("Delivery takes 6 weeks, which exceeds the deadline.", True),
        ("The delivery takes 8 weeks, which exceeds your deadline of 51 days.", False),
        ("The delivery takes 6 weeks, which does not exceed your deadline.", False),
        ("The delivery takes 4 to 6 weeks and fits within the 51 days you have.", False),
        ("The delivery takes 4 to 9 weeks, which exceeds the 51 days.", False),
        ("The delivery takes 9 weeks, which is within your deadline.", True),
        ("The delivery takes 9 weeks, which fits within 51 days.", True),
        ("Leveransen tar 6 veckor, vilket överstiger din deadline på 51 dagar.", True),
        ("Leveransen tar sex veckor, vilket är längre än de 51 dagar du har.", True),
        ("Leveransen tar 6 veckor, vilket är kortare än de 51 dagar du har.", False),
        ("Leveransen tar 9 veckor och ryms inom 51 dagar.", True),
        ("Leveransen på 6 veckor ryms inte inom 51 dagar.", True),
        # Nothing is compared here.
        ("You have 10 days and the delivery takes more than 6 weeks.", False),
        ("Train every 2 weeks for 3 months.", False),
        ("It takes 6 weeks. That exceeds your budget.", False),
        ("It takes 6 weeks, which exceeds your budget.", False),
        ("The rent for 3 months is more than you have saved in 1 year.", False),
        # A month is not an exact number of days.
        ("It takes 1 month, which is longer than 30 days.", False),
    ],
)
def test_the_longer_time_is_called_the_longer(text, wrong):
    assert bool(wrong_times(text, 51)) is wrong


def fact(number, label, value, unit=None):
    kind = "text" if isinstance(value, str) else "number"
    return Fact(number=number, source="web", status="known", label=label, input=kind, unit=unit,
                value=value)  # fmt: skip


@pytest.mark.parametrize(
    ("facts", "needed", "met"),
    [
        ([fact(1, "delivery time", 6, "weeks")], 42, True),
        ([fact(1, "leveranstid för soffan", "8 till 10 veckor")], 70, False),
        # Another shop is quicker.
        ([fact(1, "delivery time", 9, "weeks"), fact(2, "delivery time", 10, "days")], 10, True),
        ([fact(1, "delivery cost", 6, "weeks")], None, None),
        ([fact(1, "time to train", 6, "weeks")], None, None),
        ([fact(1, "delivery time", 6, "SEK")], None, None),
    ],
)
def test_a_delivery_is_compared_with_the_days_left(facts, needed, met):
    found = waiting_check(facts, 51)
    assert (found and found.needed, found and found.met) == (needed, met)
    assert waiting_check(facts, None) is None
