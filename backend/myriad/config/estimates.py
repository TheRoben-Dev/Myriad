"""How the model's judgement becomes numbers, and when a goal gets which verdict.

A language model may not write numbers of its own. It picks a size from these lists, and code uses
the range. The ranges are wide on purpose, because the choice is only a judgement.
"""

# Calendar days for one step, from the lowest to the highest that is reasonable. The list must cover
# everything from an errand to a career: without minutes, the model picked `months` for a walk to
# the shop.
DURATIONS: dict[str, tuple[float, float]] = {
    "a few minutes": (0.0007, 0.0104),  # 1 to 15 minutes
    "up to an hour": (0.007, 0.042),  # 10 to 60 minutes
    "hours": (0.04, 0.5),
    "days": (1, 7),
    "weeks": (7, 35),
    "months": (30, 180),
    "years": (365, 1460),
}

# Cost of one step in the user's currency.
COSTS: dict[str, tuple[float, float]] = {
    "1-10": (1, 10),
    "10-100": (10, 100),
    "100-1000": (100, 1_000),
    "1000-10000": (1_000, 10_000),
    "10000-100000": (10_000, 100_000),
    "100000-1000000": (100_000, 1_000_000),
    "over 1000000": (1_000_000, 10_000_000),
}

# With this many important questions answered "I don't know", no verdict is given.
UNKNOWN_LIMIT = 3

QUESTIONS_PER_ROUND = 3
QUESTIONS_MAX = 10
REPAIRS = 2

# Factors between minutes, hours, days, weeks, months and years that a formula may contain.
CONVERSIONS = {4.33, 4.345, 7, 12, 24, 30, 30.4, 30.42, 30.44, 31, 52, 60, 365, 365.25}
