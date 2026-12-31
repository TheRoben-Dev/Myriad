-- Values that Myriad keeps an eye on for a goal, and the limit the user has set for each.
CREATE TABLE watches (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    -- crossed: the user has not decided yet. kept: the user kept the plan. ended: the day has passed.
    state      TEXT NOT NULL CHECK (state IN ('watching', 'crossed', 'kept', 'ended')),
    content    TEXT NOT NULL                          -- JSON, see planning/watching.py
) STRICT;
CREATE INDEX watches_project ON watches (project_id);
