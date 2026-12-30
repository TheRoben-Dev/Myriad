ALTER TABLE projects ADD COLUMN stage TEXT NOT NULL DEFAULT 'new';
ALTER TABLE projects ADD COLUMN understanding TEXT;   -- JSON, see planning/schemas.py

-- What Myriad knows: numbers and facts from the goal text, and questions with their answers.
CREATE TABLE facts (
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    number     INTEGER NOT NULL,                      -- shown to the model as F1, F2, ...
    source     TEXT NOT NULL CHECK (source IN ('goal', 'answer')),
    status     TEXT NOT NULL CHECK (status IN ('asked', 'known', 'unknown')),
    content    TEXT NOT NULL,                         -- JSON, see planning/schemas.py
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, number)
) STRICT;

-- Plans are never changed. A new plan is a new version, with the facts it was based on.
CREATE TABLE plans (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    version    INTEGER NOT NULL,
    model_id   TEXT NOT NULL,
    verdict    TEXT NOT NULL,
    content    TEXT NOT NULL,                         -- JSON
    created_at TEXT NOT NULL,
    UNIQUE (project_id, version)
) STRICT;

-- One row for everything a plan claims about the future, so it can be compared with what happens.
CREATE TABLE predictions (
    id         INTEGER PRIMARY KEY,
    plan_id    TEXT NOT NULL REFERENCES plans (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN
                   ('verdict', 'total_days', 'total_cost', 'step_days', 'step_cost', 'risk')),
    subject    TEXT NOT NULL,                         -- the step, risk or goal in words
    source     TEXT NOT NULL CHECK (source IN ('calculated', 'estimate')),
    level      TEXT,                                  -- low, medium, high, or the verdict
    low        REAL,
    high       REAL,
    unit       TEXT
) STRICT;
