CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL            -- JSON
) STRICT;

CREATE TABLE projects (
    id         TEXT PRIMARY KEY,
    goal       TEXT NOT NULL CHECK (length(goal) > 0),
    created_at TEXT NOT NULL,      -- ISO 8601, UTC
    updated_at TEXT NOT NULL
) STRICT;
