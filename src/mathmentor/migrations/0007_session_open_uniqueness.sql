-- Harden the one-open-session invariant (DAILY-02R).
--
-- 0006 created study_sessions with an ordinary status index, which leaves
-- the at-most-one-open invariant to application code. Under a concurrent
-- start, two transactions could both pass the open-row check and both INSERT
-- — two open sessions, a permanently ambiguous state. This migration adds a
-- partial unique index so the database itself refuses a second in_progress
-- row; application code serializes its check+insert with BEGIN IMMEDIATE and
-- treats a unique-constraint violation as a lost race (re-reads the winner).
--
-- The index is additive and non-destructive: existing v6 databases gain the
-- constraint without data changes. It only covers rows with
-- status='in_progress'; completed rows are untouched.

CREATE UNIQUE INDEX IF NOT EXISTS uq_study_sessions_open
    ON study_sessions(status)
    WHERE status = 'in_progress';
