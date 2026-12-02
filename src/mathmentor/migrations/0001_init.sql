-- 0001_init.sql
-- Initial MathMentor persistence schema (single local process).
-- The curriculum graph remains the source of truth for *what is playable*;
-- attempts/seeds/hints/progress live in `attempts`.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY,
    skill_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    prompt TEXT NOT NULL,
    answer_kind TEXT NOT NULL,
    answer_value TEXT NOT NULL,   -- private; never leaves the store
    seed INTEGER NOT NULL,        -- server-generated; never leaves the store
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'submitted')),
    hint_level INTEGER NOT NULL DEFAULT 0,
    assistance TEXT NOT NULL DEFAULT 'none'
        CHECK (assistance IN ('none', 'hint')),
    parsed TEXT,                  -- learner's parsed answer (null = unparseable)
    correct INTEGER,              -- 1/0 once submitted
    verified INTEGER NOT NULL DEFAULT 0
        CHECK (verified IN (0, 1)), -- 1 only when parseable AND correct
    message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    submitted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_attempts_skill_id ON attempts(skill_id);
