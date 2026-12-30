-- The user's own files. The text and tables are copied in, the file itself stays where it is.
CREATE TABLE files (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    size       INTEGER NOT NULL,
    sha256     TEXT NOT NULL,
    changed_at TEXT NOT NULL,                         -- when the file itself was last changed
    added_at   TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('reading', 'ready', 'failed')),
    error      TEXT,
    kind       TEXT,                                  -- tables, document or image
    content    TEXT,                                  -- JSON: tables with their columns, notes
    searched   TEXT,                                  -- JSON: how much the model has read, or null
    UNIQUE (project_id, sha256)
) STRICT;

CREATE TABLE passages (
    file_id TEXT NOT NULL REFERENCES files (id) ON DELETE CASCADE,
    number  INTEGER NOT NULL,
    place   TEXT NOT NULL,                            -- page, section, sheet, text or image
    place_name TEXT NOT NULL,                         -- such as the page number
    scanned INTEGER NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY (file_id, number)
) STRICT;

-- Facts can now come from files, and wait for the user to confirm them. SQLite cannot change a
-- CHECK, so the table is made again.
CREATE TABLE new_facts (
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    number     INTEGER NOT NULL,
    source     TEXT NOT NULL CHECK (source IN ('goal', 'answer', 'file')),
    status     TEXT NOT NULL CHECK (status IN ('asked', 'known', 'unknown', 'unsure', 'unused')),
    content    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, number)
) STRICT;
INSERT INTO new_facts SELECT project_id, number, source, status, content, updated_at FROM facts;
DROP TABLE facts;
ALTER TABLE new_facts RENAME TO facts;
