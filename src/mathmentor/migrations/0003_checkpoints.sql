-- 0003_checkpoints.sql
-- Independent beginner checkpoint evidence (F2b).
-- A checkpoint is a persistent, server-generated set of ten distinct question
-- prompts derived from a skill's graph exercise spec. Private keys (answer
-- literals) are stored here and never leave the store before scoring.
-- checkpoint kind: 'checkpoint' (first, e.g. practice checkpoint) or
-- 'confirmation' (fresh confirmation on a later UTC date required before
-- unlocking mastery). One-shot: after submission a checkpoint is immutable.

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    skill_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('checkpoint', 'confirmation')),
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'submitted')),
    passed INTEGER,                    -- 1/0 once submitted (null = in progress)
    score INTEGER,                      -- correct count (0..total) once submitted
    application_correct INTEGER,        -- 1/0 once submitted (application item)
    min_correct INTEGER NOT NULL,       -- pass threshold (e.g. 8)
    total INTEGER NOT NULL,             -- question count (e.g. 10)
    created_at TEXT NOT NULL,
    submitted_at TEXT,
    submitted_date TEXT                 -- UTC YYYY-MM-DD of the submission
);

CREATE TABLE IF NOT EXISTS checkpoint_questions (
    checkpoint_id TEXT NOT NULL REFERENCES checkpoints(id),
    position INTEGER NOT NULL,
    kind TEXT NOT NULL,
    prompt TEXT NOT NULL,
    answer_value TEXT NOT NULL,       -- PRIVATE; never leaves the store
    seed INTEGER NOT NULL,            -- server-generated; never leaves the store
    application INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (checkpoint_id, position)
);

CREATE INDEX IF NOT EXISTS idx_checkpoints_skill_id ON checkpoints(skill_id);
