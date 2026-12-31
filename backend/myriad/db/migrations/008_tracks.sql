-- The plan that the user follows for a goal, and how it went. One for each goal.
CREATE TABLE tracks (
    project_id TEXT PRIMARY KEY REFERENCES projects (id) ON DELETE CASCADE,
    plan_id    TEXT NOT NULL REFERENCES plans (id) ON DELETE CASCADE,
    state      TEXT NOT NULL CHECK (state IN ('following', 'finished')),
    content    TEXT NOT NULL                          -- JSON, see planning/tracking.py
) STRICT;

-- Which earlier goals are like this one, and what that was decided from. JSON.
ALTER TABLE projects ADD COLUMN similar TEXT;
