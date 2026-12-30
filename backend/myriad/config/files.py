"""Limits for files, so that a huge or broken one cannot take over the computer."""

MB = 1024 * 1024
FILE_SIZE_MAX = 300 * MB
READ_SECONDS = 180  # then the reading process is stopped
FILES_MAX = 20  # per goal
TEXT_MAX = 5_000_000  # characters kept from one document
PASSAGE_SIZE = 3_000  # characters. One page or section is one passage, or several if it is long
OCR_PAGES_MAX = 40  # scanned pages take about a second each
SHEETS_MAX = 20
COLUMNS_MAX = 200

# What the model gets to see. It never gets a whole dataset.
SAMPLE_ROWS = 5
CELL_SIZE = 60
COLUMNS_SHOWN = 40
SEARCH_SIZE = 9_000  # characters of a document in one call
SEARCH_CALLS = 3  # per file, for the parts that fit the goal best

# Queries written by the model.
QUERY_SECONDS = 5
QUERY_ROWS = 100
QUERY_MEMORY = "1GB"
