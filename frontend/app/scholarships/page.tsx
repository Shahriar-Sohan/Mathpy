'use client';

// Read-only list of stored scholarship deadlines.
//
// Every value on this page comes from the deadline endpoint through
// listScholarshipDeadlines. Dates and offset-aware instants are displayed
// exactly as stored: this page never parses, normalizes or converts them,
// and it adds no status beyond what the store returned.

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  listScholarshipDeadlines,
  type ScholarshipDeadlineRecord,
} from '../../lib/scholarship-api';
import ScholarshipDeadlineForm from '../../components/ScholarshipDeadlineForm';

const PAGE_SIZE = 20;

function dedupeById(
  records: ScholarshipDeadlineRecord[],
): ScholarshipDeadlineRecord[] {
  const seen = new Set<string>();
  return records.filter((record) => {
    if (seen.has(record.award_id)) return false;
    seen.add(record.award_id);
    return true;
  });
}

function appendNewRecords(
  existing: ScholarshipDeadlineRecord[],
  incoming: ScholarshipDeadlineRecord[],
): ScholarshipDeadlineRecord[] {
  const seen = new Set(existing.map((record) => record.award_id));
  const next = existing.slice();
  for (const record of incoming) {
    if (seen.has(record.award_id)) continue;
    seen.add(record.award_id);
    next.push(record);
  }
  return next;
}

function precisionLabel(record: ScholarshipDeadlineRecord): string {
  if (record.precision === 'date') return 'Date only';
  if (record.precision === 'instant') return 'Exact time';
  return 'Not supplied';
}

function DeadlineRow({ record }: { record: ScholarshipDeadlineRecord }) {
  const storedValue =
    record.precision !== 'unknown' &&
    typeof record.iso_value === 'string' &&
    record.iso_value.length > 0
      ? record.iso_value
      : null;

  return (
    <li
      className="card"
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
        padding: '14px 16px',
        minWidth: 0,
      }}
    >
      <h2
        style={{
          margin: 0,
          fontSize: 17,
          lineHeight: 1.35,
          letterSpacing: '-0.01em',
          overflowWrap: 'anywhere',
        }}
      >
        {record.display_name}
      </h2>

      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'baseline',
          gap: '6px 10px',
          minWidth: 0,
        }}
      >
        <span className="tag pending" style={{ textTransform: 'none' }}>
          {precisionLabel(record)}
        </span>
        {storedValue ? (
          <time
            className="mono"
            dateTime={storedValue}
            style={{
              fontSize: 13,
              overflowWrap: 'anywhere',
              wordBreak: 'break-word',
            }}
          >
            {storedValue}
          </time>
        ) : record.precision === 'unknown' ? null : (
          <span className="muted" style={{ fontSize: 13 }}>
            Not supplied
          </span>
        )}
      </div>

      <div
        className="muted"
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '2px 8px',
          minWidth: 0,
          fontSize: 13,
          overflowWrap: 'anywhere',
          wordBreak: 'break-word',
        }}
      >
        <span style={{ fontWeight: 700, color: 'var(--ink)' }}>
          Source supplied
        </span>
        {record.source ? (
          <span className="mono" style={{ fontSize: 12, minWidth: 0 }}>
            {record.source.reference} · version {record.source.version}
          </span>
        ) : (
          <span>None supplied</span>
        )}
      </div>
    </li>
  );
}

export default function ScholarshipsPage() {
  const [records, setRecords] = useState<ScholarshipDeadlineRecord[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [failedCursor, setFailedCursor] = useState<string | null>(null);
  const [savedItems, setSavedItems] = useState<ScholarshipDeadlineRecord[]>([]);
  const inFlight = useRef(false);

  const load = useCallback(async (cursor: string | null) => {
    // One request at a time: a second trigger while a page is in flight is
    // ignored, so pages can never be fetched or appended in parallel.
    if (inFlight.current) return;
    inFlight.current = true;
    setLoading(true);
    setError(null);

    try {
      const result = await listScholarshipDeadlines({
        limit: PAGE_SIZE,
        ...(cursor === null ? {} : { afterAwardId: cursor }),
      });

      if (result.ok && result.data) {
        const page = result.data;
        setRecords((previous) =>
          cursor === null
            ? dedupeById(page.items)
            : appendNewRecords(previous, page.items),
        );
        setNextCursor(page.next_after_award_id);
        setFailedCursor(null);
      } else {
        setError(
          result.error
            ? `Could not load scholarship deadlines. ${result.error}`
            : 'Could not load scholarship deadlines.',
        );
        setFailedCursor(cursor);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? `Could not load scholarship deadlines. ${err.message}`
          : 'Could not load scholarship deadlines.',
      );
      setFailedCursor(cursor);
    } finally {
      setLoading(false);
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void load(null);
  }, [load]);

  // A freshly saved record is kept separately and shown immediately, even if
  // the initial fetch or a pagination load is still in flight. Only the
  // visible list is derived from it; server cursor/error/loading state is
  // never touched here.
  const handleSaved = useCallback((record: ScholarshipDeadlineRecord) => {
    setSavedItems((previous) => [
      record,
      ...previous.filter((item) => item.award_id !== record.award_id),
    ]);
  }, []);

  // One row per award: page-local saved records win and sit first until a
  // reload, then the server page re-renders the full truth.
  const visibleRecords = dedupeById([...savedItems, ...records]);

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

        <h1
          className="h2"
          id="deadline-list-heading"
          style={{ margin: '18px 0 6px' }}
        >
          Scholarship deadlines
        </h1>
        <p className="sub">
          Track dates you supply. A saved deadline is not an eligibility check.
        </p>

        <section aria-labelledby="deadline-list-heading">
          {loading && visibleRecords.length === 0 && (
            <div className="notice" role="status">
              Loading deadlines…
            </div>
          )}

          {visibleRecords.length > 0 && (
            <ul
              aria-label="Saved scholarship deadlines"
              style={{
                listStyle: 'none',
                margin: 0,
                padding: 0,
                display: 'flex',
                flexDirection: 'column',
                gap: 10,
              }}
            >
              {visibleRecords.map((record) => (
                <DeadlineRow key={record.award_id} record={record} />
              ))}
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
                marginTop: visibleRecords.length > 0 ? 14 : 0,
                minWidth: 0,
              }}
            >
              <p
                className="error-note"
                role="alert"
                style={{ margin: 0, overflowWrap: 'anywhere' }}
              >
                {error}
              </p>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 44 }}
                disabled={loading}
                onClick={() => void load(failedCursor)}
              >
                Retry
              </button>
            </div>
          )}

          {!loading && !error && visibleRecords.length === 0 && (
            <div className="notice">No deadlines saved yet.</div>
          )}

          {!error && nextCursor && (
            <div style={{ marginTop: 14 }}>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 44 }}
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
          <ScholarshipDeadlineForm onSaved={handleSaved} />
        </div>
      </main>
    </div>
  );
}
