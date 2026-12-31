-- Columns in the user's tables that they do not want forecast for this goal. JSON, a list of keys.
ALTER TABLE projects ADD COLUMN not_forecast TEXT;

-- Forecasts are predictions too. SQLite cannot change a CHECK, so the table is made again.
CREATE TABLE new_predictions (
    id         INTEGER PRIMARY KEY,
    plan_id    TEXT NOT NULL REFERENCES plans (id) ON DELETE CASCADE,
    way        INTEGER NOT NULL DEFAULT 0,            -- 0 is the recommended plan, then the others
    kind       TEXT NOT NULL CHECK (kind IN
                   ('verdict', 'goal_rate', 'total_days', 'total_cost', 'chance', 'step_days',
                    'step_cost', 'risk', 'forecast', 'forecast_chance')),
    subject    TEXT NOT NULL,                         -- the step, risk, plan or goal in words
    source     TEXT NOT NULL CHECK (source IN ('calculated', 'data', 'base_rate', 'estimate')),
    level      TEXT,                                  -- low, medium, high, or the verdict
    low        REAL,
    typical    REAL,                                  -- the middle outcome or likelihood
    high       REAL,
    coverage   REAL,                                  -- share of outcomes from low to high, null if they are limits
    unit       TEXT                                   -- share means from 0 to 1
) STRICT;
INSERT INTO new_predictions SELECT * FROM predictions;
DROP TABLE predictions;
ALTER TABLE new_predictions RENAME TO predictions;
