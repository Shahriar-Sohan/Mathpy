'use client';

// Notebook: a saved-note list with an inline detail region, plus the New note
// form wired in below it.
//
// Every value on this page comes from listNotes/getNote/createNote/updateNote
// through lib/note-api.ts. The page renders exactly what the server returned:
// it never parses, normalizes or converts note text. Notes saved on this page
// are kept in page-local summaries (the body is never retained) and merged
// ahead of the fetched rows, so a save made while an initial or page request
// is still in flight is never lost. A stale or aborted detail response never
// replaces the note that is currently selected, and outstanding requests are
// cancelled when the learner navigates away.

import { useCallback, useEffect, useRef, useState } from 'react';
import NotebookCreateForm from '../../components/NotebookCreateForm';
import NotebookEditForm, {
  type NotebookEditInput,
} from '../../components/NotebookEditForm';
import {
  getNote,
  listNotes,
  updateNote,
  type NoteRecord,
  type NoteSummary,
} from '../../lib/note-api';

const PAGE_SIZE = 20;

function dedupeById(records: NoteSummary[]): NoteSummary[] {
  const seen = new Set<string>();
  return records.filter((record) => {
    if (seen.has(record.note_id)) return false;
    seen.add(record.note_id);
    return true;
  });
}

function appendNewRecords(
  existing: NoteSummary[],
  incoming: NoteSummary[],
): NoteSummary[] {
  const seen = new Set(existing.map((record) => record.note_id));
  const next = existing.slice();
  for (const record of incoming) {
    if (seen.has(record.note_id)) continue;
    seen.add(record.note_id);
    next.push(record);
  }
  return next;
}

type DetailStatus = 'idle' | 'loading' | 'ready' | 'error';

// Exactly one inline editor can be open at a time: the note id it belongs to
// and the revision the form was opened against (also the form's remount key).
type InlineEditTarget = { noteId: string; revision: number };

export default function NotebookPage() {
  const [notes, setNotes] = useState<NoteSummary[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [failedCursor, setFailedCursor] = useState<string | null>(null);

  // Page-local summaries of notes saved on this page, kept ahead of the
  // fetched rows and merged in the visible list below. The body is never
  // retained here.
  const [savedNotes, setSavedNotes] = useState<NoteSummary[]>([]);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<NoteRecord | null>(null);
  const [detailStatus, setDetailStatus] = useState<DetailStatus>('idle');
  const [detailRetryToken, setDetailRetryToken] = useState(0);

  // The single open inline editor (if any) and the page-level polite
  // announcement that mirrors each editor transition.
  const [editing, setEditing] = useState<InlineEditTarget | null>(null);
  const [announcement, setAnnouncement] = useState('');

  const inFlight = useRef(false);
  const listControllerRef = useRef<AbortController | null>(null);
  const detailControllerRef = useRef<AbortController | null>(null);
  // The page cannot change the form's focus contract, so it scopes the
  // mounted form for the Title field and keeps the Edit button it came from.
  const editFormHostRef = useRef<HTMLDivElement | null>(null);
  const editButtonRef = useRef<HTMLButtonElement | null>(null);
  // Set when an editor closes; focus moves to the Edit button once it is
  // mounted again (after a cancel-refresh, that is only when detail is ready).
  const pendingEditFocusRef = useRef<string | null>(null);

  const load = useCallback(async (cursor: string | null) => {
    // One request at a time: a second trigger while a page is in flight is
    // ignored, so pages can never be fetched or appended in parallel.
    if (inFlight.current) return;
    inFlight.current = true;
    const controller = new AbortController();
    listControllerRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const result = await listNotes({
        limit: PAGE_SIZE,
        ...(cursor === null ? {} : { afterId: cursor }),
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      if (result.ok && result.data) {
        const page = result.data;
        setNotes((previous) =>
          cursor === null
            ? dedupeById(page.items)
            : appendNewRecords(previous, page.items),
        );
        setNextCursor(page.next_after_id);
        setFailedCursor(null);
      } else {
        // The server answer is never quoted verbatim — this page renders a
        // generic message instead of raw API errors.
        setError('Could not load notes. Check that the backend is running, then try again.');
        setFailedCursor(cursor);
      }
    } catch {
      if (controller.signal.aborted) return;
      setError('Could not load notes. Check that the backend is running, then try again.');
      setFailedCursor(cursor);
    } finally {
      if (listControllerRef.current === controller && !controller.signal.aborted) {
        setLoading(false);
        inFlight.current = false;
      }
    }
  }, []);

  useEffect(() => {
    void load(null);
  }, [load]);

  // Outstanding requests are cancelled when the learner navigates away.
  useEffect(() => {
    return () => {
      listControllerRef.current?.abort();
      detailControllerRef.current?.abort();
    };
  }, []);

  // One inline detail region at a time. The effect is keyed on the selected
  // id (and the retry token): when the selection changes, the previous
  // request is aborted and its late result is discarded by the cancelled
  // flag, so a stale response can never replace the note that is selected now.
  useEffect(() => {
    if (selectedId === null) {
      setDetailStatus('idle');
      setDetail(null);
      return;
    }
    const controller = new AbortController();
    detailControllerRef.current = controller;
    let cancelled = false;
    setDetailStatus('loading');
    setDetail(null);

    getNote(selectedId, controller.signal)
      .then((result) => {
        if (cancelled || controller.signal.aborted) return;
        if (result.ok && result.data) {
          setDetail(result.data);
          setDetailStatus('ready');
        } else {
          // Generic copy only — the raw API answer is never rendered.
          setDetailStatus('error');
        }
      })
      .catch(() => {
        if (cancelled || controller.signal.aborted) return;
        setDetailStatus('error');
      });

    return () => {
      cancelled = true;
      controller.abort();
      if (detailControllerRef.current === controller) {
        detailControllerRef.current = null;
      }
    };
  }, [selectedId, detailRetryToken]);

  const toggleNote = useCallback((noteId: string) => {
    // While an editor is open every disclosure toggle is aria-disabled; this
    // guard makes the block real, so a click cannot unmount a draft.
    if (editing !== null) return;
    setSelectedId((previous) => (previous === noteId ? null : noteId));
  }, [editing]);

  // Show the detail as loading right away: a cancel-triggered refresh must not
  // leave the Edit button mounted for one commit (focus would be lost when the
  // loading state replaces it).
  const retryDetail = useCallback(() => {
    setDetailStatus('loading');
    setDetail(null);
    setDetailRetryToken((token) => token + 1);
  }, []);

  // Exactly one editor is open at a time and it belongs to the selected note;
  // a selection change discards it instead of carrying a draft to another note.
  useEffect(() => {
    setEditing(null);
    pendingEditFocusRef.current = null;
  }, [selectedId]);

  // Opening the editor moves focus deliberately into its Title field. The form
  // has no focus prop, so the page scopes the first control inside the host.
  useEffect(() => {
    if (editing === null) return;
    const title = editFormHostRef.current?.querySelector<HTMLInputElement>('input');
    title?.focus();
  }, [editing]);

  // Closing the editor returns focus to the Edit button once that button is
  // mounted again. After a save it already exists; after a cancel it waits for
  // the refreshed detail to become ready.
  useEffect(() => {
    if (editing !== null) return;
    const target = pendingEditFocusRef.current;
    if (target === null) return;
    if (detailStatus === 'ready' && detail && detail.note_id === target) {
      const button = editButtonRef.current;
      if (button) {
        pendingEditFocusRef.current = null;
        button.focus();
      }
      return;
    }
    if (
      detailStatus === 'idle' ||
      detailStatus === 'error' ||
      (detailStatus === 'ready' && detail && detail.note_id !== target)
    ) {
      // The selection moved away or the refresh failed; never move focus into
      // a different note's editor.
      pendingEditFocusRef.current = null;
    }
  }, [editing, detailStatus, detail]);

  const openEditor = useCallback((note: NoteRecord) => {
    // The revision is part of the form's remount key: a save must create a new
    // form instance, never swap the note under an unsaved draft.
    setEditing({ noteId: note.note_id, revision: note.revision });
    setAnnouncement('Editing note.');
  }, []);

  // The form owns the draft and its generic conflict/error copy. This handler
  // only persists one attempt and applies the server's stored record: a 409 or
  // any other failure returns without touching the detail, the summaries or
  // the editor, so the draft stays exactly as the learner left it.
  const handleEditSave = useCallback(
    async (input: NotebookEditInput): Promise<'saved' | 'conflict' | 'error'> => {
      if (editing === null) return 'error';
      const noteId = editing.noteId;
      try {
        const result = await updateNote(noteId, input);
        if (result.ok && result.data && result.data.note_id === noteId) {
          const saved = result.data;
          // Only a matching record replaces the open detail; the summary is
          // rewritten in place so the visible row never duplicates or moves.
          setDetail((current) =>
            current && current.note_id === noteId ? saved : current,
          );
          setNotes((previous) =>
            previous.map((note) =>
              note.note_id === noteId
                ? { ...note, title: saved.title, revision: saved.revision }
                : note,
            ),
          );
          setSavedNotes((previous) =>
            previous.map((note) =>
              note.note_id === noteId
                ? { ...note, title: saved.title, revision: saved.revision }
                : note,
            ),
          );
          pendingEditFocusRef.current = noteId;
          setEditing(null);
          setAnnouncement('Changes saved.');
          return 'saved';
        }
        if (result.status === 409) return 'conflict';
        return 'error';
      } catch {
        // The form renders a generic message; raw failures never reach the page.
        return 'error';
      }
    },
    [editing],
  );

  // Cancel explicitly discards the draft by unmounting the form, then refreshes
  // the selected note to the latest server revision through the existing detail
  // retry. Focus returns to the Edit button when that detail is ready.
  const handleEditCancel = useCallback(() => {
    const current = editing;
    if (current === null) return;
    pendingEditFocusRef.current = current.noteId;
    setEditing(null);
    setAnnouncement('Edit cancelled.');
    retryDetail();
  }, [editing, retryDetail]);

  // The stored record is verified by the form before this callback runs; the
  // summary is derived from it, never from the draft, so the visible row
  // reflects what was actually stored. The body is dropped here on purpose.
  const handleNoteSaved = useCallback((record: NoteRecord) => {
    const summary: NoteSummary = {
      note_id: record.note_id,
      title: record.title,
      revision: record.revision,
    };
    setSavedNotes((previous) => [
      summary,
      ...previous.filter((note) => note.note_id !== summary.note_id),
    ]);
  }, []);

  // One visible list: page-local newly saved summaries first (they win on
  // id conflicts), then the fetched rows, deduped by id.
  const visibleNotes = dedupeById([...savedNotes, ...notes]);

  return (
    <div className="shell" style={{ maxWidth: 760 }}>
      <main id="main">
        <a
          className="btn btn-ghost"
          href="/"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            minHeight: 44,
            padding: '0 14px',
            fontSize: 14,
          }}
        >
          ← Back to Today
        </a>

        <h1 className="h2" id="notebook-heading" style={{ margin: '18px 0 6px' }}>
          Notebook
        </h1>
        <p className="sub">Keep the steps and ideas you want to revisit.</p>

        <section aria-labelledby="notebook-heading">
          {/* Page-level polite status: the editor form unmounts on success, so
              the saved announcement lives here and is always in the DOM. */}
          <div
            role="status"
            aria-live="polite"
            style={{
              position: 'absolute',
              width: 1,
              height: 1,
              padding: 0,
              margin: -1,
              overflow: 'hidden',
              clip: 'rect(0 0 0 0)',
              whiteSpace: 'nowrap',
              border: 0,
            }}
          >
            {announcement}
          </div>

          {loading && visibleNotes.length === 0 && (
            <div className="notice" role="status">
              Loading notes…
            </div>
          )}

          {visibleNotes.length > 0 && (
            <ul
              aria-label="Saved notes"
              style={{
                listStyle: 'none',
                margin: 0,
                padding: 0,
                display: 'flex',
                flexDirection: 'column',
                gap: 10,
              }}
            >
              {visibleNotes.map((note) => {
                const isOpen = selectedId === note.note_id;
                const regionId = `note-detail-${note.note_id}`;
                const toggleId = `note-toggle-${note.note_id}`;
                return (
                  <li
                    key={note.note_id}
                    className="card"
                    style={{
                      padding: 0,
                      overflow: 'hidden',
                      minWidth: 0,
                    }}
                  >
                    <button
                      type="button"
                      id={toggleId}
                      className="btn btn-ghost"
                      aria-expanded={isOpen}
                      aria-controls={regionId}
                      aria-disabled={editing !== null}
                      onClick={() => toggleNote(note.note_id)}
                      style={{
                        width: '100%',
                        minHeight: 44,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 10,
                        padding: '10px 12px',
                        textAlign: 'left',
                        borderRadius: 0,
                        border: 0,
                        minWidth: 0,
                      }}
                    >
                      <span
                        style={{
                          minWidth: 0,
                          overflowWrap: 'anywhere',
                          wordBreak: 'break-word',
                        }}
                      >
                        {note.title}
                      </span>
                      <span className="muted" style={{ fontSize: 12, flexShrink: 0 }}>
                        {isOpen ? 'Hide details' : 'Show details'}
                      </span>
                    </button>

                    <div
                      id={regionId}
                      role="region"
                      aria-labelledby={toggleId}
                      hidden={!isOpen}
                      style={{
                        borderTop: '1px solid var(--line)',
                        padding: '12px 14px',
                        minWidth: 0,
                      }}
                    >
                      {isOpen && detailStatus === 'loading' && (
                        <div className="notice" role="status">
                          Loading note…
                        </div>
                      )}

                      {isOpen && detailStatus === 'error' && (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'flex-start' }}>
                          <p className="error-note" role="alert" style={{ margin: 0 }}>
                            Could not load this note. Try again.
                          </p>
                          <button
                            type="button"
                            className="btn btn-ghost"
                            style={{ minHeight: 44, padding: '0 14px' }}
                            onClick={retryDetail}
                          >
                            Retry
                          </button>
                        </div>
                      )}

                      {isOpen && detailStatus === 'ready' && detail && (
                        <div style={{ minWidth: 0 }}>
                          <div className="muted mono" style={{ fontSize: 12, marginBottom: 8 }}>
                            rev {detail.revision}
                          </div>
                          <div
                            style={{
                              whiteSpace: 'pre-wrap',
                              overflowWrap: 'anywhere',
                              wordBreak: 'break-word',
                              fontSize: 15,
                              lineHeight: 1.6,
                              minWidth: 0,
                            }}
                          >
                            {detail.body}
                          </div>

                          {/* The current detail stays readable while the single
                              inline editor sits below it. The button is hidden
                              only while its own editor is open, then remounts
                              as the focus target for save/cancel. */}
                          {editing?.noteId === detail.note_id ? null : (
                            <button
                              ref={editButtonRef}
                              type="button"
                              className="btn btn-ghost"
                              onClick={() => openEditor(detail)}
                              style={{
                                marginTop: 12,
                                minHeight: 44,
                                padding: '0 14px',
                                fontSize: 13,
                              }}
                            >
                              Edit note
                            </button>
                          )}

                          {editing?.noteId === detail.note_id && (
                            <div ref={editFormHostRef} style={{ marginTop: 14, minWidth: 0 }}>
                              <NotebookEditForm
                                key={`${detail.note_id}:${detail.revision}`}
                                note={detail}
                                onSave={handleEditSave}
                                onCancel={handleEditCancel}
                              />
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {error && (
            <div
              className="card"
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'flex-start',
                gap: 10,
                marginTop: visibleNotes.length > 0 ? 14 : 0,
                minWidth: 0,
              }}
            >
              <p className="error-note" role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
                {error}
              </p>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 44, padding: '0 14px' }}
                disabled={loading}
                onClick={() => void load(failedCursor)}
              >
                Retry
              </button>
            </div>
          )}

          {!loading && !error && visibleNotes.length === 0 && (
            <div className="notice">No notes saved yet.</div>
          )}

          {!error && nextCursor && (
            <div style={{ marginTop: 14 }}>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 44, padding: '0 14px' }}
                disabled={loading}
                aria-busy={loading}
                onClick={() => void load(nextCursor)}
              >
                {loading ? 'Loading…' : 'Load more'}
              </button>
            </div>
          )}
        </section>

        <div style={{ marginTop: 24 }}>
          <NotebookCreateForm onSaved={handleNoteSaved} />
        </div>
      </main>
    </div>
  );
}
