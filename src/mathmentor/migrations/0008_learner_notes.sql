-- 0008_learner_notes.sql
-- Caller-transaction notebook notes (NOTES-02).
--
-- learner_notes stores one learner notebook note per canonical lower-case
-- UUID v4 note_id: a human-readable title, a free-form body, and a
-- revision counter. Rows are written by the caller-owned notebook store
-- (mathmentor.note_store); this migration only creates the table idempotently.
-- The body is intentionally NOT created with an FTS index yet — the
-- notebook store reads/writes rows by note_id only.
--
-- Revisions start at 1 (a new note) and are capped at 2**53 - 1 (the largest
-- exactly representable JSON number), matching the note store's contract.
-- The primary key is BINARY to match the store's ascending-binary ordering.

CREATE TABLE IF NOT EXISTS learner_notes (
    note_id TEXT PRIMARY KEY NOT NULL COLLATE BINARY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    revision INTEGER NOT NULL
        CHECK (typeof(revision) = 'integer' AND revision BETWEEN 1 AND 9007199254740991)
);
