// Typed same-origin client for the notebook note endpoints mounted at
// /api/notes.
//
// These helpers only transport caller-supplied values. They never parse,
// normalize or convert note text: a title, body or id is sent exactly as
// supplied, and any `signal` is forwarded unchanged to the underlying fetch.

import { apiFetch } from './api';

/** One stored note summary: never includes the body. */
export interface NoteSummary {
  note_id: string;
  title: string;
  revision: number;
}

/** One stored note record, including the body. */
export interface NoteRecord extends NoteSummary {
  body: string;
}

/** One bounded list page of note summaries. */
export interface NotePage {
  items: NoteSummary[];
  /** Last returned note id when another page exists, otherwise `null`. */
  next_after_id: string | null;
}

/** A note to create: exactly the JSON keys `note_id`, `title` and `body`. */
export interface CreateNoteInput {
  note_id: string;
  title: string;
  body: string;
}

/** A note update: exactly the JSON keys `title`, `body` and `expected_revision`. */
export interface UpdateNoteInput {
  title: string;
  body: string;
  expectedRevision: number;
}

export interface ListNotesParams {
  /** Page size in 1..50; omitted leaves the server default. */
  limit?: number;
  /** The previous page's last `note_id` (keyset cursor). */
  afterId?: string;
  /** Forwards cancellation to the underlying request. */
  signal?: AbortSignal;
}

/** Result envelope returned by the shared `apiFetch` helper. */
export interface NoteResult<T> {
  ok: boolean;
  status: number;
  data: T | null;
  error: string | null;
}

const NOTES_PATH = '/api/notes';

/** Fetch one bounded page of note summaries. */
export async function listNotes(
  params: ListNotesParams = {},
): Promise<NoteResult<NotePage>> {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set('limit', String(params.limit));
  if (params.afterId !== undefined) query.set('after_id', params.afterId);
  const search = query.toString();
  return apiFetch<NotePage>(
    search ? `${NOTES_PATH}?${search}` : NOTES_PATH,
    { signal: params.signal },
  );
}

/** Fetch one note record by id. */
export async function getNote(
  noteId: string,
  signal?: AbortSignal,
): Promise<NoteResult<NoteRecord>> {
  return apiFetch<NoteRecord>(`${NOTES_PATH}/${encodeURIComponent(noteId)}`, {
    signal,
  });
}

/** Create one note from a JSON POST body with exactly the input keys. */
export async function createNote(
  input: CreateNoteInput,
  signal?: AbortSignal,
): Promise<NoteResult<NoteRecord>> {
  return apiFetch<NoteRecord>(NOTES_PATH, {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  });
}

/** Replace one note with a JSON PUT body carrying the revision precondition. */
export async function updateNote(
  noteId: string,
  input: UpdateNoteInput,
  signal?: AbortSignal,
): Promise<NoteResult<NoteRecord>> {
  return apiFetch<NoteRecord>(`${NOTES_PATH}/${encodeURIComponent(noteId)}`, {
    method: 'PUT',
    body: JSON.stringify({
      title: input.title,
      body: input.body,
      expected_revision: input.expectedRevision,
    }),
    signal,
  });
}
