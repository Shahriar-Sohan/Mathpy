'use client';

// Standalone revision-aware inline note edit form (NOTES-08A).
//
// A compact "Edit note" surface for an already-opened note: it prefills the
// Title and Note from the passed note, sends exactly `{ title, body,
// expectedRevision }` to the caller's onSave after validation, and renders
// the outcome. It never refetches, never overwrites a draft silently, never
// parses or normalizes note text, and never makes a network request of its
// own — onSave is the only side effect.
//
// The parent MUST remount this component (e.g. via React `key` on the note
// ID and the note revision) to reflect a saved revision. Swapping `note`
// in place while a draft exists would silently replace unsaved edits; the
// component does not try to detect that, so the contract is on the parent.
//
// While a save is in flight the attempt is frozen and the fields are read-only;
// a second trigger is ignored. On conflict or error the draft is preserved
// untouched and no retry or refresh is attempted — the user sees the message
// and decides what to do next. It is not mounted yet — mounting is a later task.

import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { NoteRecord } from '../lib/note-api';

/** Exact payload sent to onSave once the draft validates. */
export interface NotebookEditInput {
  title: string;
  body: string;
  expectedRevision: number;
}

export interface NotebookEditFormProps {
  /**
   * The note being edited. Prefilled as the initial draft and the revision
   * guard; do not swap this object for a different note without remounting
   * the component (via React `key`), or an unsaved draft is silently replaced.
   */
  note: NoteRecord;
  /**
   * Persists the revision-guarded draft. Returns 'saved' on success,
   * 'conflict' when the note changed elsewhere, 'error' for anything else —
   * never throw a raw error the component would render.
   */
  onSave: (input: NotebookEditInput) => Promise<'saved' | 'conflict' | 'error'>;
  /** Called when Cancel is clicked; the parent owns any navigation or discard handling. */
  onCancel: () => void;
}

export default function NotebookEditForm({ note, onSave, onCancel }: NotebookEditFormProps) {
  const uid = useId();
  const headingId = `${uid}-heading`;
  const titleId = `${uid}-title`;
  const bodyId = `${uid}-note`;
  const bodyHintId = `${uid}-note-hint`;

  const [title, setTitle] = useState(note.title);
  const [body, setBody] = useState(note.body);
  const [status, setStatus] = useState<{ kind: 'success' | 'conflict' | 'error'; message: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // One request at a time. The frozen payload is the only thing sent, and
  // the draft is never reset — a conflict or error leaves it exactly as the
  // user left it.
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const queuedEditsRef = useRef<{ title?: string; body?: string }>({});

  useEffect(() => {
    return () => {
      mounted.current = false;
    };
  }, []);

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

    // Freeze one attempt for this request: the frozen reference is the only
    // thing sent, and the draft cannot be lost even if it begins to change.
    const input: NotebookEditInput = {
      title,
      body,
      expectedRevision: note.revision,
    };

    inFlight.current = true;
    setSubmitting(true);
    setStatus(null);

    try {
      const result = await onSave(input);
      if (!mounted.current) return;
      if (result === 'saved') {
        // The draft is left untouched — the parent remounts the form with the
        // new revision, so nothing is silently replaced or cleared here.
        setStatus({ kind: 'success', message: 'Note saved.' });
      } else if (result === 'conflict') {
        setStatus({
          kind: 'conflict',
          message: 'This note changed elsewhere. Your draft is still here.',
        });
      } else {
        setStatus({ kind: 'error', message: 'Could not save the note. Try again.' });
      }
    } catch {
      // Raw exceptions are never rendered — the failure is surfaced generically.
      if (!mounted.current) return;
      setStatus({ kind: 'error', message: 'Could not save the note. Try again.' });
    } finally {
      inFlight.current = false;
      if (mounted.current) {
        setSubmitting(false);
        applyQueuedEdits();
      }
    }
  }

  function handleCancel() {
    // The Cancel button is disabled while a save is in flight, so a click
    // always lands on an idle form. The parent owns navigation/discard.
    if (inFlight.current) return;
    onCancel();
  }

  const labelStyle = { display: 'block', fontSize: 13, fontWeight: 600, marginBottom: 6 } as const;
  const hintStyle = { fontSize: 12, margin: '6px 0 0' } as const;
  const controlStyle = { width: '100%', minHeight: 44 } as const;

  return (
    <section
      className="card"
      aria-labelledby={headingId}
      style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 390, width: '100%', minWidth: 0 }}
    >
      <h3 id={headingId} style={{ margin: 0, fontSize: 16, letterSpacing: '-0.01em' }}>
        Edit note
      </h3>

      <form onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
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
              style={controlStyle}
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
              rows={3}
              required
              aria-required="true"
              aria-describedby={bodyHintId}
              value={body}
              readOnly={submitting}
              onChange={(e) => handleBodyChange(e.target.value)}
              style={{ ...controlStyle, resize: 'vertical' as const }}
            />
            <p id={bodyHintId} className="muted" style={hintStyle}>
              Plain text. Line breaks are preserved.
            </p>
          </div>

          {/* Visible confirmation / conflict / error — announced via aria-live */}
          {status?.kind === 'success' && (
            <div
              role="status"
              aria-live="polite"
              className="notice"
              style={{
                borderColor: 'rgba(74,222,128,0.4)',
                color: 'var(--accent)',
                fontWeight: 600,
                fontSize: 13,
                padding: '10px 12px',
                borderRadius: 10,
              }}
            >
              {status.message}
            </div>
          )}
          {status?.kind === 'conflict' && (
            <div
              role="alert"
              aria-live="assertive"
              className="notice"
              style={{
                borderColor: 'rgba(245,196,81,0.4)',
                color: 'var(--warn)',
                fontWeight: 600,
                fontSize: 13,
                padding: '10px 12px',
                borderRadius: 10,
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

          <div
            style={{
              display: 'flex',
              gap: 10,
              flexWrap: 'wrap',
              alignItems: 'center',
              minWidth: 0,
            }}
          >
            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting}
              style={{ minHeight: 44 }}
            >
              {submitting ? 'Saving…' : 'Save changes'}
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              disabled={submitting}
              onClick={handleCancel}
              style={{ minHeight: 44 }}
            >
              Cancel
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
