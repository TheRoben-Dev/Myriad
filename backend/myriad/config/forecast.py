"""When a forecast of the user's own numbers is made, trusted and shown."""

# Complete days, weeks, months or years that a forecast needs behind it before the first test.
HISTORY_MIN = 8

# Each test hides the newest part of the history and forecasts it. At most this many, evenly spread.
TESTS_MAX = 40
# Tests overlap, so they are counted as if they stood side by side. Fewer than this give no range at all.
TESTS_FOR_RANGE = 2
# And fewer than this give a range but no percentage.
TESTS_FOR_CHANCE = 3

# A fitted model is only used if its errors are at least this much smaller than those of the best simple
# method, and it was closer in more than half of the tests.
BETTER_BY = 0.05

# The range should hold 8 of 10 outcomes. Each test gets a range from only the tests that had ended before
# it. If fewer than this share fell inside, the ranges are too narrow and nothing is shown.
RANGE_SHARE = 0.8
RANGE_SHARE_MIN = 0.6
RANGE_TESTS_MIN = 4

# How far ahead to look when the goal has no deadline.
STEPS_WITHOUT_DEADLINE = {"day": 30, "week": 13, "month": 12, "year": 3}

# Days, weeks and so on until the pattern starts again.
SEASON = {"day": 7, "week": 52, "month": 12, "year": 1}

# The longest history that is used. More changes little and takes time.
HISTORY_MAX = {"day": 1100, "week": 520, "month": 240, "year": 100}

# A single value in more of the periods than this is missing: it cannot be forecast.
GAPS_MAX = 0.2

# Numbers that are less like the one before than this (their correlation) are amounts or measurements of
# their own, and no balance.
APART_MAX = 0.4

# How many columns the model may choose from, how many forecasts a plan has, and points kept for the chart.
CHOICES_MAX = 12
FORECASTS_MAX = 2
SHOWN_MAX = 60

# A period is most of the way there. Shorter horizons than this many steps are first tried in a finer one.
STEPS_WANTED = 3

# Dates and periods read from one table.
DATES_MAX = 60_000
