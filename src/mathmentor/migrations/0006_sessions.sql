-- 0006_sessions.sql
-- Durable, timed study sessions (DAILY-02A).
--
-- A study session is a persisted, at-most-one-open run of the time-budgeted
-- daily plan (theory / practice / corrections / exit). The plan snapshot
-- (budget, stages, learning skill) is immutable from start; the mutable state
-- is the stage machine (current stage, revision, pause state, accrued active
-- time). Actual active time is bounded-idle accrual — strictly separate from
-- the plan budget — and never derived from mere navigation.
--
-- session_exit_questions: one row per session — the fresh, one-time exit
-- question issued at the exit stage. The private key (answer_value, seed)
-- never leaves the store; only the prompt and grading outcome are exposed.

CREATE TABLE IF NOT EXISTS study_sessions (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'completed')),
    date TEXT NOT NULL,                            -- UTC YYYY-MM-DD of the start
    capacity_minutes INTEGER NOT NULL,
    learning_skill_id TEXT,                        -- the skill the session serves
    plan_json TEXT NOT NULL,                       -- immutable plan snapshot (JSON)
    current_stage TEXT NOT NULL DEFAULT 'theory'
        CHECK (current_stage IN ('theory', 'practice', 'corrections', 'exit')),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    active_seconds INTEGER NOT NULL DEFAULT 0
        CHECK (active_seconds >= 0),
    paused_at TEXT,                                 -- wall clock when paused (null = active)
    created_at TEXT NOT NULL,
    last_event_at TEXT NOT NULL,                   -- last accrual-relevant event (wall clock)
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_study_sessions_status ON study_sessions(status);

CREATE TABLE IF NOT EXISTS session_exit_questions (
    session_id TEXT PRIMARY KEY REFERENCES study_sessions(id),
    id TEXT NOT NULL,
    skill_id TEXT NOT NULL,
    kind TEXT NOT NULL,                            -- exercise family (grading context)
    prompt TEXT NOT NULL,
    answer_kind TEXT NOT NULL,                     -- 'integer' | 'fraction' | 'expression'
    answer_value TEXT NOT NULL,                    -- PRIVATE; never leaves the store
    seed INTEGER NOT NULL,                         -- server-generated; never leaves the store
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'submitted')),
    correct INTEGER,                                -- 1/0 once submitted
    graded INTEGER NOT NULL DEFAULT 0
        CHECK (graded IN (0, 1)),                  -- 1 when the grader parsed the answer
    verified INTEGER NOT NULL DEFAULT 0
        CHECK (verified IN (0, 1)),                -- 1 only when parsed AND correct
    parsed TEXT,                                  -- learner's parsed answer (null = unparseable)
    message TEXT,
    created_at TEXT NOT NULL,
    submitted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_session_exit_questions_skill ON session_exit_questions(skill_id);
