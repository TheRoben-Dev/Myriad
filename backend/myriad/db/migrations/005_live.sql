-- What Myriad wants to look up online for a goal, what the user said about it, and what was sent.
CREATE TABLE lookups (
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    number     INTEGER NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('proposed', 'approved', 'skipped', 'done', 'failed')),
    content    TEXT NOT NULL,                         -- JSON, see planning/schemas.py
    PRIMARY KEY (project_id, number)
) STRICT;

-- When Myriad last chose what to look up. Null means that it has not.
ALTER TABLE projects ADD COLUMN looked_up TEXT;

-- Answers from sources that allow it. The key is a checksum of the request.
CREATE TABLE live_cache (
    key        TEXT PRIMARY KEY,
    source     TEXT NOT NULL,
    content    TEXT NOT NULL,
    fetched_at TEXT NOT NULL
) STRICT;

-- Facts can now come from the web. SQLite cannot change a CHECK, so the table is made again.
CREATE TABLE new_facts (
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    number     INTEGER NOT NULL,
    source     TEXT NOT NULL CHECK (source IN ('goal', 'answer', 'file', 'web')),
    status     TEXT NOT NULL CHECK (status IN ('asked', 'known', 'unknown', 'unsure', 'unused')),
    content    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, number)
) STRICT;
INSERT INTO new_facts SELECT project_id, number, source, status, content, updated_at FROM facts;
DROP TABLE facts;
ALTER TABLE new_facts RENAME TO facts;
