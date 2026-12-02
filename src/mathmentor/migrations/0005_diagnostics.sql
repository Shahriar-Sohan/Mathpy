-- 0005_diagnostics.sql
-- Persisted beginner placement diagnostic (F2g) — a dedicated placement
-- workflow, separate from the gated curriculum.
--
-- A diagnostic run assesses the beginner skills (sn.counting,
-- sn.equal_groups) in tier order (easy -> hard). Progression is evidence-
-- gated: a skill only advances to a harder tier after a verified-correct
-- answer. The diagnostic never unlocks skills and never counts as mastery —
-- it is placement evidence only, surfaced separately as strengths / gaps /
-- not-assessed.
--
-- Two tables:
--   diagnostic_runs        one row per run (status: in_progress | completed),
--                          kind: 'start' (from beginning) | 'reassess'
--   diagnostic_questions   one row per question in the run's generated
--                          sequence (private answer_value + seed never
--                          leave the store).

CREATE TABLE IF NOT EXISTS diagnostic_runs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'start'
        CHECK (kind IN ('start', 'reassess')),
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'completed')),
    created_at TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS diagnostic_questions (
    run_id TEXT NOT NULL REFERENCES diagnostic_runs(id),
    position INTEGER NOT NULL,             -- global order in the run's sequence
    skill_id TEXT NOT NULL,
    tier INTEGER NOT NULL,
    tier_name TEXT NOT NULL,               -- 'easy' | 'medium' | 'hard'
    family TEXT NOT NULL,
    prompt TEXT NOT NULL,
    answer_value TEXT NOT NULL,           -- PRIVATE; never leaves the store
    seed INTEGER NOT NULL,                -- server-generated; never leaves the store
    correct INTEGER,                      -- 1/0 once submitted (null = pending)
    graded INTEGER NOT NULL DEFAULT 0
        CHECK (graded IN (0, 1)),         -- 1 when the grader parsed the answer
    verified INTEGER NOT NULL DEFAULT 0
        CHECK (verified IN (0, 1)),       -- 1 only when parsed AND correct
    created_at TEXT NOT NULL,
    submitted_at TEXT,
    PRIMARY KEY (run_id, position)
);

CREATE INDEX IF NOT EXISTS idx_diagnostic_questions_run ON diagnostic_questions(run_id);
