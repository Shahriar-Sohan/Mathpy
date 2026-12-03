'use client';

// Mistake repair inside the corrections stage (REMEDY-01).
//
// Shows the learner's own recent graded-incorrect practice answers, the honest
// authored worked example (the mistake's skill when it is eligible, otherwise
// the nearest useful eligible prerequisite — never a fabricated misconception),
// and an actionable fresh retry that the backend generates anew from the same
// skill. Nothing is graded in the browser: the backend grades the retry through
// the shared submit route, and no retry grants mastery.

import { useCallback, useEffect, useState } from 'react';
import {
  apiFetch,
  type MistakeView,
  type MistakesResponse,
  type RetryResponse,
  type SubmitResponse,
} from '../lib/api';

function formatTime(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

export default function RemediationPanel() {
  const [data, setData] = useState<MistakesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [retryAttempt, setRetryAttempt] = useState<RetryResponse | null>(null);
  const [retryFeedback, setRetryFeedback] = useState<SubmitResponse | null>(null);
  const [retryAnswer, setRetryAnswer] = useState('');
  const [retrySourceId, setRetrySourceId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    const res = await apiFetch<MistakesResponse>('/api/remediation/mistakes');
    if (res.ok && res.data) {
      setData(res.data);
    } else {
      setError(res.error ?? 'Could not load recent mistakes.');
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function startRetry(attemptId: string) {
    setBusy(attemptId);
    setError(null);
    setRetryFeedback(null);
    setRetryAttempt(null);
    setRetryAnswer('');
    setRetrySourceId(attemptId);
    const res = await apiFetch<RetryResponse>(`/api/remediation/${attemptId}/retry`, {
      method: 'POST',
    });
    if (res.ok && res.data) {
      setRetryAttempt(res.data);
    } else {
      setRetrySourceId(null);
      setError(res.error ?? 'Fresh retry could not be started.');
    }
    setBusy(null);
  }

  async function submitRetry() {
    if (!retryAttempt) return;
    const answer = retryAnswer.trim();
    if (!answer) {
      setError('Type your answer before submitting the retry.');
      return;
    }
    setSubmitting(true);
    setError(null);
    const res = await apiFetch<SubmitResponse>(`/api/attempts/${retryAttempt.attempt_id}/submit`, {
      method: 'POST',
      body: JSON.stringify({ answer }),
    });
    setSubmitting(false);
    if (res.ok && res.data) {
      setRetryFeedback(res.data);
      return;
    }
    setError(res.error ?? 'Retry submission failed.');
  }

  function resetRetry() {
    setRetryAttempt(null);
    setRetryFeedback(null);
    setRetryAnswer('');
    setRetrySourceId(null);
  }

  if (loading) {
    return <div className="notice" role="status">Loading recent mistakes…</div>;
  }
  if (error && !data) {
    return <div className="error-note" role="alert">{error}</div>;
  }
  if (!data || data.mistakes.length === 0) {
    return (
      <div className="notice" role="status">
        No recent practice mistakes — nothing is claimed here. Review your practice above, or advance the
        stage.
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div className="section-title" style={{ marginTop: 0, fontSize: 13 }}>
        Corrections — recover from your recent mistakes
      </div>
      {data.total > data.mistakes.length ? (
        <div className="muted" style={{ fontSize: 12 }}>
          Showing the {data.mistakes.length} most recent of {data.total} mistakes.
        </div>
      ) : null}

      {data.mistakes.map((mistake) => (
        <MistakeCard
          key={mistake.attempt_id}
          mistake={mistake}
          expanded={expandedId === mistake.attempt_id}
          onToggle={() => setExpandedId(expandedId === mistake.attempt_id ? null : mistake.attempt_id)}
          retrying={busy === mistake.attempt_id}
          onRetry={() => void startRetry(mistake.attempt_id)}
        />
      ))}

      {error ? <div className="error-note" role="alert">{error}</div> : null}

      {retryAttempt ? (
        <FreshRetryCard
          attempt={retryAttempt}
          feedback={retryFeedback}
          answer={retryAnswer}
          setAnswer={setRetryAnswer}
          submitting={submitting}
          onSubmit={() => void submitRetry()}
          onReset={resetRetry}
          onRetryAgain={retrySourceId ? () => void startRetry(retrySourceId) : undefined}
        />
      ) : null}
    </div>
  );
}

function MistakeCard({
  mistake,
  expanded,
  onToggle,
  retrying,
  onRetry,
}: {
  mistake: MistakeView;
  expanded: boolean;
  onToggle: () => void;
  retrying: boolean;
  onRetry: () => void;
}) {
  const worked = mistake.worked_example;
  return (
    <div className="card" style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="row-between" style={{ gap: 10 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 15, fontWeight: 600 }}>{mistake.skill_title}</div>
          <div className="muted" style={{ fontSize: 12 }}>
            {mistake.submitted_at ? formatTime(mistake.submitted_at) : 'submitted earlier'}
            {mistake.assistance !== 'none' ? ` · assistance: ${mistake.assistance}` : ''}
          </div>
        </div>
        <span className="tag pending">wrong</span>
      </div>

      <div className="prompt-box">{mistake.prompt}</div>

      <div style={{ display: 'flex', gap: 10, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <span className="muted" style={{ fontSize: 12 }}>Your answer</span>
        <span className="mono" style={{ fontSize: 15 }}>{mistake.parsed ?? '—'}</span>
      </div>

      {mistake.message ? <div className="muted" style={{ fontSize: 13 }}>{mistake.message}</div> : null}
      {mistake.why ? (
        <div className="muted" style={{ fontSize: 12 }}>
          Why it matters: {mistake.why}
        </div>
      ) : null}

      {worked ? (
        <div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            aria-expanded={expanded}
            aria-label={expanded ? 'Hide worked example' : 'Show worked example'}
            onClick={onToggle}
          >
            {expanded ? 'Hide worked example' : 'Show worked example'}
          </button>
          {expanded ? <WorkedExample worked={worked} /> : null}
        </div>
      ) : (
        <div className="notice" role="status" style={{ fontSize: 12 }}>
          No honest worked example for this skill (or its eligible prerequisites) is available yet —
          revisit the lesson instead of guessing.
        </div>
      )}

      <div>
        <button type="button" className="btn btn-primary" disabled={retrying} onClick={onRetry}>
          {retrying ? 'Generating fresh question…' : 'Retry with a fresh question'}
        </button>
      </div>
    </div>
  );
}

function WorkedExample({
  worked,
}: {
  worked: NonNullable<MistakeView['worked_example']>;
}) {
  return (
    <div className="card" style={{ padding: 12, marginTop: 8, display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div className="muted" style={{ fontSize: 12 }}>
        {worked.label}
      </div>
      <strong style={{ fontSize: 15 }}>{worked.title}</strong>
      {worked.prompt ? <div className="prompt-box">{worked.prompt}</div> : null}
      {worked.steps.length > 0 ? (
        <ol style={{ margin: 0, paddingLeft: 22 }}>
          {worked.steps.map((step, index) => (
            <li key={index} style={{ marginBottom: 4 }}>{step}</li>
          ))}
        </ol>
      ) : null}
      {worked.answer ? (
        <div className="muted" style={{ fontSize: 13 }}>
          Answer: <span className="mono">{worked.answer}</span>
        </div>
      ) : null}
    </div>
  );
}

function FreshRetryCard({
  attempt,
  feedback,
  answer,
  setAnswer,
  submitting,
  onSubmit,
  onReset,
  onRetryAgain,
}: {
  attempt: RetryResponse;
  feedback: SubmitResponse | null;
  answer: string;
  setAnswer: (value: string) => void;
  submitting: boolean;
  onSubmit: () => void;
  onReset: () => void;
  onRetryAgain?: () => void;
}) {
  const graded = feedback?.graded === true;
  const verified = feedback?.verified === true;
  const heading = verified ? 'Verified ✓' : graded ? 'Not quite' : 'Unverified';
  return (
    <div className="card" style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10, borderColor: 'var(--accent, var(--muted))' }}>
      <div className="section-title" style={{ marginTop: 0, fontSize: 13 }}>
        Fresh retry — a new question of the same skill
      </div>
      <div className="muted" style={{ fontSize: 12 }}>
        The backend generated this from a different variant — not a replay of the missed prompt. Practice
        through the same submit route; nothing here grants mastery.
      </div>

      <div className="prompt-box" style={{ fontSize: 15 }}>{attempt.prompt}</div>

      {!feedback ? (
        <div className="answer-row">
          <input
            className="answer-input"
            type="text"
            inputMode="text"
            aria-label="Fresh retry answer"
            autoFocus
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') onSubmit(); }}
            placeholder="Type your answer…"
          />
          <button type="button" className="btn btn-primary" disabled={submitting} onClick={onSubmit}>
            {submitting ? 'Submitting…' : 'Submit retry'}
          </button>
        </div>
      ) : (
        <div
          className={`card feedback ${verified ? 'good' : 'bad'}`}
          style={{ padding: 12 }}
        >
          <div className="row-between" style={{ gap: 10 }}>
            <strong style={{ fontSize: 18 }}>{heading}</strong>
            <span className={`tag ${verified ? 'playable' : 'pending'}`}>
              {verified ? 'verified' : graded ? 'incorrect' : 'unverified'}
            </span>
          </div>
          {feedback.message ? (
            <div className="muted" style={{ marginTop: 8 }}>{feedback.message}</div>
          ) : null}
          {feedback.parsed ? (
            <div className="muted mono" style={{ marginTop: 6, fontSize: 13 }}>parsed: {feedback.parsed}</div>
          ) : null}
          <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
            {verified
              ? 'Verified by the backend — it is still practice, not mastery credit.'
              : graded
                ? 'Graded by the backend — still practice, not mastery credit.'
                : 'Not graded — the answer could not be parsed.'}
          </div>
        </div>
      )}

      {feedback && onRetryAgain ? (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onRetryAgain}>
            Retry again
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onReset}>
            Close
          </button>
        </div>
      ) : null}
    </div>
  );
}
