CREATE TABLE models (
    id            TEXT PRIMARY KEY,
    source        TEXT NOT NULL CHECK (source IN ('catalog', 'import')),
    name          TEXT NOT NULL,
    path          TEXT NOT NULL UNIQUE,
    size          INTEGER NOT NULL CHECK (size > 0),
    layers        INTEGER,
    context_limit INTEGER,
    added_at      TEXT NOT NULL
) STRICT;
