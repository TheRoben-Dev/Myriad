"""Limits for live data from the internet."""

MB = 1024 * 1024
CONNECT_SECONDS = 8
READ_SECONDS = 10  # without any data
TOTAL_SECONDS = 25  # for one request with all its redirects
REDIRECTS_MAX = 5
RESPONSE_MAX = 8 * MB
PAGE_READ_SECONDS = 30  # then the process that reads a page is stopped

# After this, an answer that was kept is not even used when the source is down.
KEEP_DAYS = 30
# A page older than this is shown to the user before it is used.
PAGE_OLD_DAYS = 365
# Rates are published on working days. Easter gives a gap of four days without new ones.
RATE_OLD_DAYS = 5

SEARCHES_MAX = 3  # per round
PAGES_PER_SEARCH = 2
RESULTS_SHOWN = 8  # to the model, for each search
LINKS_MAX = 10  # that the user has added to a goal
QUERY_WORDS_MAX = 14

# Watched values. How often the app looks which ones it is time for, not how often it asks a source.
WATCH_LOOK_SECONDS = 30
WATCH_RETRY_MINUTES = 30
WATCHES_MAX = 10  # for one goal
CUSTOM_MAX = 20
