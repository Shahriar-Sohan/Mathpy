'use client';

// Notebook: a saved-note list with an inline detail region, plus the New note
// form wired in below it.
//
// Every value on this page comes from listNotes/getNote/createNote through
// lib/note-api.ts. The page renders exactly what the server returned: it
// never parses, normalizes or converts note text. Notes saved on this page
// are kept in page-local summaries (the body is never retained) and merged
// ahead of the fetched rows, so a save made while an initial or page request
// is still in flight is never lost. A stale or aborted detail response never
// replaces the note that is currently selected, and outstanding requests are
// cancelled when the learner navigates away.

import { useCallback, useEffect, useRef, useState } from 'react';
import NotebookCreateForm from '../../components/NotebookCreateForm';
import {
  getNote,
  listNotes,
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

  const inFlight = useRef(false);
  const listControllerRef = useRef<AbortController | null>(null);
  const detailControllerRef = useRef<AbortController | null>(null);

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
    setSelectedId((previous) => (previous === noteId ? null : noteId));
  }, []);

  const retryDetail = useCallback(() => {
    setDetailRetryToken((token) => token + 1);
  }, []);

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
