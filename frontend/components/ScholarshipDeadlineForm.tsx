'use client';

// Standalone scholarship deadline entry form (AWARD06-B).
//
// A small "Add a deadline" surface: it never edits an existing record, never
// infers a time zone or a cutoff, and never claims eligibility — it passes
// the caller's original ISO text through to the typed save helper unchanged.
// A locally generated, opaque award id is reused for repeat identical
// requests and retained on retry until success, so repeat saves stay
// idempotent instead of duplicating a record. Nothing is ever reset except
// on success, and no raw key is ever shown.

import {
  useId,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import {
  saveScholarshipDeadline,
  type ScholarshipDeadlineRecord,
  type SaveScholarshipDeadlineInput,
} from '../lib/scholarship-api';

const EXAMPLE_INSTANT = '2026-06-01T13:30:00+05:30';

type Precision = 'unknown' | 'date' | 'instant';

const PRECISION_OPTIONS: ReadonlyArray<{ value: Precision; label: string }> = [
  { value: 'unknown', label: 'Not supplied' },
  { value: 'date', label: 'Date only' },
  { value: 'instant', label: 'Exact time' },
];

export interface ScholarshipDeadlineFormProps {
  /** Called with the stored record once the save succeeds. */
  onSaved: (record: ScholarshipDeadlineRecord) => void;
}

function generateAwardId(): string {
  // Opaque, locally generated; carries no meaning and is never displayed.
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `awd-${crypto.randomUUID()}`;
  }
  return `awd-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 14)}`;
}

export default function ScholarshipDeadlineForm({ onSaved }: ScholarshipDeadlineFormProps) {
  const uid = useId();
  const headingId = `${uid}-heading`;
  const nameId = `${uid}-award-name`;
  const precisionId = `${uid}-precision`;
  const dateId = `${uid}-date`;
  const instantId = `${uid}-instant`;
  const instantHintId = `${uid}-instant-hint`;
  const referenceId = `${uid}-source-reference`;
  const versionId = `${uid}-source-version`;

  const [displayName, setDisplayName] = useState('');
  const [precision, setPrecision] = useState<Precision>('unknown');
  const [dateValue, setDateValue] = useState('');
  const [instantValue, setInstantValue] = useState('');
  const [reference, setReference] = useState('');
  const [version, setVersion] = useState('');
  const [status, setStatus] = useState<{ kind: 'success' | 'error'; message: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // One POST at a time; the id and its request key survive retries until a
  // save succeeds so an identical repeat stays idempotent.
  const inFlight = useRef(false);
  const awardIdRef = useRef<string | null>(null);
  const requestKeyRef = useRef<string | null>(null);

  function resetForm() {
    setDisplayName('');
    setPrecision('unknown');
    setDateValue('');
    setInstantValue('');
    setReference('');
    setVersion('');
    awardIdRef.current = null;
    requestKeyRef.current = null;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // Ignore a second trigger while a request is in flight.
    if (inFlight.current) return;

    // Validate presence; the backend still rejects non-canonical text.
    // Nothing is ever parsed, normalized or converted here.
    if (!displayName.trim()) {
      setStatus({ kind: 'error', message: 'Enter the award name.' });
      return;
    }

    const knownChoice = precision !== 'unknown';
    const iso =
      precision === 'date' ? dateValue : precision === 'instant' ? instantValue : '';

    if (knownChoice && !iso.trim()) {
      setStatus({
        kind: 'error',
        message:
          precision === 'date' ? 'Enter the deadline date.' : 'Enter the exact time in ISO format.',
      });
      return;
    }

    if (knownChoice && !reference.trim()) {
      setStatus({ kind: 'error', message: 'Enter the source reference.' });
      return;
    }
    if (knownChoice && !version.trim()) {
      setStatus({ kind: 'error', message: 'Enter the source version.' });
      return;
    }

    // A repeat of an identical request keeps its id (idempotent save); any
    // change starts a new opaque id for a new request.
    const key = JSON.stringify([displayName, precision, iso, knownChoice ? [reference, version] : null]);
    if (requestKeyRef.current !== key || !awardIdRef.current) {
      awardIdRef.current = generateAwardId();
      requestKeyRef.current = key;
    }

    const input: SaveScholarshipDeadlineInput =
      precision === 'date'
        ? {
            award_id: awardIdRef.current,
            display_name: displayName,
            precision: 'date',
            iso_value: iso,
            source: { reference, version },
          }
        : precision === 'instant'
          ? {
              award_id: awardIdRef.current,
              display_name: displayName,
              precision: 'instant',
              iso_value: iso,
              source: { reference, version },
            }
          : {
              award_id: awardIdRef.current,
              display_name: displayName,
              precision: 'unknown',
            };

    inFlight.current = true;
    setSubmitting(true);
    setStatus(null);

    try {
      const res = await saveScholarshipDeadline(input);
      if (res.ok && res.data) {
        // Reset only after success; keep the confirmation visible.
        setStatus({ kind: 'success', message: 'Deadline saved.' });
        resetForm();
        try {
          onSaved(res.data);
        } catch {
          // The record is safely stored; a parent callback failure must not
          // resurrect the form.
        }
        return;
      }
      // Preserve the form and the id so the user can retry the same request.
      setStatus({ kind: 'error', message: res.error ?? 'Could not save the deadline.' });
    } catch (err) {
      setStatus({
        kind: 'error',
        message: err instanceof Error ? err.message : 'Could not save the deadline.',
      });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  const labelStyle = { display: 'block', fontSize: 13, fontWeight: 600, marginBottom: 6 } as const;
  const hintStyle = { fontSize: 12, margin: '6px 0 0' } as const;
  const controlStyle = { width: '100%', minHeight: 44 } as const;

  return (
    <section
      className="card"
      aria-labelledby={headingId}
      style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0, width: '100%' }}
    >
      <div style={{ minWidth: 0 }}>
        <h2 id={headingId} style={{ margin: 0, fontSize: 18, letterSpacing: '-0.01em' }}>
          Add a deadline
        </h2>
        <p className="muted" style={{ margin: '6px 0 0', fontSize: 13 }}>
          Enter the deadline exactly as you have it — we never infer a time zone or a cutoff, and a
          saved deadline is not an eligibility check.
        </p>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0 }}>
          {/* Award name (required) */}
          <div style={{ minWidth: 0 }}>
            <label htmlFor={nameId} style={labelStyle}>
              Award name <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
            </label>
            <input
              id={nameId}
              className="answer-input"
              type="text"
              autoComplete="off"
              maxLength={512}
              required
              aria-required="true"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              style={controlStyle}
            />
          </div>

          {/* Precision selector (required) */}
          <div style={{ minWidth: 0 }}>
            <label htmlFor={precisionId} style={labelStyle}>
              Deadline precision <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
            </label>
            <select
              id={precisionId}
              className="answer-input"
              required
              aria-required="true"
              value={precision}
              onChange={(e) => setPrecision(e.target.value as Precision)}
              style={controlStyle}
            >
              {PRECISION_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          {/* Date — native date control, Date only */}
          {precision === 'date' && (
            <div style={{ minWidth: 0 }}>
              <label htmlFor={dateId} style={labelStyle}>
                Date <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
              </label>
              <input
                id={dateId}
                className="answer-input"
                type="date"
                required
                aria-required="true"
                value={dateValue}
                onChange={(e) => setDateValue(e.target.value)}
                style={controlStyle}
              />
            </div>
          )}

          {/* Exact time — free ISO text with the example, never converted */}
          {precision === 'instant' && (
            <div style={{ minWidth: 0 }}>
              <label htmlFor={instantId} style={labelStyle}>
                Exact time (ISO) <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
              </label>
              <input
                id={instantId}
                className="answer-input"
                type="text"
                autoComplete="off"
                inputMode="text"
                placeholder={EXAMPLE_INSTANT}
                aria-describedby={instantHintId}
                required
                aria-required="true"
                value={instantValue}
                onChange={(e) => setInstantValue(e.target.value)}
                style={controlStyle}
              />
              <p id={instantHintId} className="muted" style={hintStyle}>
                Enter the deadline exactly as a full ISO instant with its own UTC offset — e.g.{' '}
                <span className="mono">{EXAMPLE_INSTANT}</span>. We never guess the zone or cutoff.
              </p>
            </div>
          )}

          {/* Source — required for the known choices only */}
          {precision !== 'unknown' && (
            <>
              <div style={{ minWidth: 0 }}>
                <label htmlFor={referenceId} style={labelStyle}>
                  Source reference <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
                </label>
                <input
                  id={referenceId}
                  className="answer-input"
                  type="text"
                  autoComplete="off"
                  maxLength={512}
                  required
                  aria-required="true"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  style={controlStyle}
                />
              </div>
              <div style={{ minWidth: 0 }}>
                <label htmlFor={versionId} style={labelStyle}>
                  Source version <span aria-hidden="true" style={{ color: 'var(--warn)' }}>*</span>
                </label>
                <input
                  id={versionId}
                  className="answer-input"
                  type="text"
                  autoComplete="off"
                  maxLength={512}
                  required
                  aria-required="true"
                  value={version}
                  onChange={(e) => setVersion(e.target.value)}
                  style={controlStyle}
                />
              </div>
            </>
          )}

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
            style={{ width: '100%', minHeight: 44 }}
          >
            {submitting ? 'Saving…' : 'Save deadline'}
          </button>
        </div>
      </form>
    </section>
  );
}
