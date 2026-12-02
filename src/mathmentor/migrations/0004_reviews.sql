-- 0004_reviews.sql
-- Persisted due-review scheduling + review attempts (F2d-2).
--
-- review_schedules: one row per playable skill, seeded from passing
-- independent checkpoint/confirmation evidence (NEVER from practice attempts)
-- and advanced only by dedicated review attempts. First-seeded reviews are
-- due tomorrow. Mastery is never derived or revoked from a review schedule.
--
-- attempts.attempt_kind: 'practice' (default, legacy rows) | 'review'. Only
-- review attempts move a schedule; ordinary practice never alters one.

ALTER TABLE attempts ADD COLUMN attempt_kind TEXT NOT NULL DEFAULT 'practice'
    CHECK (attempt_kind IN ('practice', 'review'));

CREATE TABLE IF NOT EXISTS review_schedules (
    skill_id TEXT PRIMARY KEY,
    interval_index INTEGER NOT NULL DEFAULT 0
        CHECK (interval_index BETWEEN 0 AND 4),
    due_date TEXT NOT NULL,
    last_evidence_utc TEXT,
    last_kind TEXT
        CHECK (last_kind IS NULL OR last_kind IN (
            'independent_correct', 'hinted', 'wrong', 'unverified')),
    seeded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_review_schedules_due_date ON review_schedules(due_date);
