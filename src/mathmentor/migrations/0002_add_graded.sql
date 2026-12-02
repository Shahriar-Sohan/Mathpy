-- 0002_add_graded.sql
-- Distinguish a parseable-but-wrong answer from an unparseable (unverified)
-- one. `verified` means "parseable AND correct"; it cannot by itself tell a
-- wrong answer from an unparsed one. Add `graded`: 1 when the grader saw the
-- answer (parsed), 0 when it could not be parsed.
ALTER TABLE attempts ADD COLUMN graded INTEGER NOT NULL DEFAULT 0
    CHECK (graded IN (0, 1));

-- Backfill existing rows: a non-null `parsed` means the grader saw the answer.
UPDATE attempts SET graded = 1 WHERE parsed IS NOT NULL;
