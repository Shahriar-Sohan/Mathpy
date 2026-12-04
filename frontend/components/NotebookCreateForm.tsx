'use client';

// Standalone accessible New note form (NOTES-05C).
//
// A small "New note" surface: it never edits, updates or deletes an existing
// note, never parses or normalizes note text, and never invents an id —
// every request carries one locally generated lowercase UUIDv4. An
// identical repeat request keeps its id and payload so a duplicate save
// stays idempotent; changing either field starts a new request with a fresh
// id. The form preserves the draft on failure, unlocks itself so a repeat
// can be retried, and only clears the fields after a verified successful
// response. While a save is in flight the fields are read-only, and any
// synchronous edit that slips through is stashed and restored instead of
// being cleared by the success path. It is not mounted yet — mounting is a later task.

import { useId, useRef, useState, type FormEvent } from 'react';
import { createNote, type CreateNoteInput, type NoteRecord } from '../lib/note-api';

function generateNoteId(): string {
  // Opaque, locally generated; carries no meaning and is never displayed.
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID().toLowerCase();
  }
  // Insecure contexts expose getRandomValues but no randomUUID (e.g. plain
  // HTTP on a LAN) — build a version-4 UUID from random bytes instead.
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
    bytes[8] = (bytes[8] & 0x3f) | 0x80; // RFC 4122 variant
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
  // No secure randomness at all: fail honestly rather than fake an id.
  throw new Error('Secure random generation is unavailable in this browser.');
}

export interface NotebookCreateFormProps {
  /** Called with the stored record once the save succeeds. */
  onSaved: (note: NoteRecord) => void;
}

export default function NotebookCreateForm({ onSaved }: NotebookCreateFormProps) {
  const uid = useId();
  const headingId = `${uid}-heading`;
  const titleId = `${uid}-title`;
  const bodyId = `${uid}-note`;
  const bodyHintId = `${uid}-note-hint`;

  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [status, setStatus] = useState<{ kind: 'success' | 'error'; message: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // One request at a time. The payload and its id are frozen per request and
  // reused on an unchanged retry, so a repeat never duplicates a record.
  const inFlight = useRef(false);
  const noteIdRef = useRef<string | null>(null);
  const requestKeyRef = useRef<string | null>(null);
  // Synchronous edits that land in the same window as a submit (before the
  // readOnly flag re-renders) are stashed here instead of being applied or
  // cleared by the success path.
  const queuedEditsRef = useRef<{ title?: string; body?: string }>({});

  function resetForm() {
    setTitle('');
    setBody('');
    noteIdRef.current = null;
    requestKeyRef.current = null;
  }

  function applyQueuedEdits() {
    const queued = queuedEditsRef.current;
    queuedEditsRef.current = {};
    if (queued.title !== undefined) setTitle(queued.title);
    if (queued.body !== undefined) setBody(queued.body);
  }

  function handleTitleChange(value: string) {
    if (inFlight.current) {
      queuedEditsRef.current.title = value;
      return;
    }
    setTitle(value);
  }

  function handleBodyChange(value: string) {
    if (inFlight.current) {
      queuedEditsRef.current.body = value;
      return;
    }
    setBody(value);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // Ignore a second trigger while a request is in flight.
    if (inFlight.current) return;

    // Validate presence only; the backend still rejects non-canonical text.
    // Nothing is ever parsed, normalized or converted here.
    if (!title.trim()) {
      setStatus({ kind: 'error', message: 'Enter a title.' });
      return;
    }
    if (!body.trim()) {
      setStatus({ kind: 'error', message: 'Enter the note text.' });
      return;
    }

    // An identical repeat keeps its id so the save stays idempotent; a
    // changed title or note starts a new request with a fresh id.
    const key = JSON.stringify([title, body]);
    if (requestKeyRef.current !== key || !noteIdRef.current) {
      let generated: string;
      try {
        generated = generateNoteId();
      } catch {
        // No id is rendered or used; the user is told honestly.
        setStatus({ kind: 'error', message: 'This browser cannot generate a note id.' });
        return;
      }
      noteIdRef.current = generated;
      requestKeyRef.current = key;
    }

    // Freeze one payload for this request: the frozen reference is the only
    // thing sent, and the draft can change while the request is in flight.
    const frozenId = noteIdRef.current;
    const input: CreateNoteInput = { note_id: frozenId, title, body };

    inFlight.current = true;
    setSubmitting(true);
    setStatus(null);

    try {
      const res = await createNote(input);
      // Only a verified successful response may clear the form.
      if (res.ok && res.data && res.data.note_id === frozenId) {
        setStatus({ kind: 'success', message: 'Note saved.' });
        resetForm();
        try {
          onSaved(res.data);
        } catch {
          // The record is safely stored; a parent callback failure must not
          // resurrect the form.
        }
        return;
      }
      // Preserve the draft and the frozen payload so an identical retry
      // keeps its id.
      setStatus({ kind: 'error', message: 'Could not save the note. Try again.' });
    } catch {
      setStatus({ kind: 'error', message: 'Could not save the note. Try again.' });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
      applyQueuedEdits();
    }
  }

  const labelStyle = { display: 'block', fontSize: 13, fontWeight: 600, marginBottom: 6 } as const;
  const hintStyle = { fontSize: 12, margin: '6px 0 0' } as const;

  return (
    <section
      className="card"
      aria-labelledby={headingId}
      style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0, width: '100%' }}
    >
      <h2 id={headingId} style={{ margin: 0, fontSize: 18, letterSpacing: '-0.01em' }}>
        New note
      </h2>

      <form onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0 }}>
          {/* Title (required) — single line */}
          <div style={{ minWidth: 0 }}>
            <label htmlFor={titleId} style={labelStyle}>
              Title <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
            </label>
            <input
              id={titleId}
              className="answer-input"
              type="text"
              autoComplete="off"
              required
              aria-required="true"
              value={title}
              readOnly={submitting}
              onChange={(e) => handleTitleChange(e.target.value)}
              style={{ width: '100%', minHeight: 44 }}
            />
          </div>

          {/* Note (required) — plain text textarea */}
          <div style={{ minWidth: 0 }}>
            <label htmlFor={bodyId} style={labelStyle}>
              Note <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
            </label>
            <textarea
              id={bodyId}
              className="answer-input"
              rows={4}
              aria-describedby={bodyHintId}
              aria-required="true"
              required
              value={body}
              readOnly={submitting}
              onChange={(e) => handleBodyChange(e.target.value)}
              style={{ width: '100%', minHeight: 44, resize: 'vertical' as const }}
            />
            <p id={bodyHintId} className="muted" style={hintStyle}>
              Plain text. Line breaks are preserved.
            </p>
          </div>

          {/* Visible confirmation / error — announced via aria-live */}
          {status?.kind === 'success' && (
            <div
              role="status"
              aria-live="polite"
              className="notice"
              style={{
                borderColor: 'rgba(74,222,128,0.4)',
                color: 'var(--accent)',
                fontWeight: 600,
              }}
            >
              {status.message}
            </div>
          )}
          {status?.kind === 'error' && (
            <div role="alert" aria-live="assertive" className="error-note" style={{ margin: 0 }}>
              {status.message}
            </div>
          )}

          <button
            type="submit"
            className="btn btn-primary"
            disabled={submitting}
            style={{ alignSelf: 'flex-start', minHeight: 44 }}
          >
            {submitting ? 'Saving…' : 'Save note'}
          </button>
        </div>
      </form>
    </section>
  );
}
