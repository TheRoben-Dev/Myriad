"""When and how much Myriad learns from how earlier goals went. All of it is statistics on the user's
own goals, on this computer."""

# Fewer finished goals than this say too little, so nothing is adjusted or counted.
GOALS_MIN = 5

# The adjustment is held back as if this many more goals had gone exactly as planned.
HELD_BACK = 3

# Only goals of about the same size are compared: at most this many times longer or shorter, and dearer
# or cheaper.
SIZE_FACTOR = 5

# Dates have no hours, so shorter plans than this say nothing about time.
DAYS_MIN = 2

# One goal that went very differently must not decide. Also the most that a plan is ever changed.
RATIO_MAX = 4
FACTOR_MIN, FACTOR_MAX = 0.5, 2.5

# A smaller change than this is nothing beside ranges that are wide already.
NOTICEABLE = 0.05

# The share of own goals is shown with a range that holds the true share 8 times of 10.
RATE_Z = 1.2816

# Lessons that are given to the model, the newest first, and how many risks they may add to a plan.
LESSONS_MAX = 8
NEW_RISKS_MAX = 2
# Earlier goals that the model may choose the similar ones from, the newest first.
CANDIDATES_MAX = 15
