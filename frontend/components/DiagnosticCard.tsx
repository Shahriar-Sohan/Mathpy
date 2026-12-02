'use client';

// Placement diagnostic card (F2g) — a small dedicated placement workflow.
// Evidence-gated: only verified-correct answers advance a skill to harder
// tiers. Dependent skills open only once the prerequisite is demonstrated in
// THIS placement run. Strengths / gaps / not-assessed are shown separately.
// It never unlocks a skill, never counts as mastery, and never schedules a review.

import { useCallback, useEffect, useState } from 'react';
import { apiFetch, type DiagnosticView } from '../lib/api';

const TIER_LABEL: Record<string, string> = { easy: 'Easy', medium: 'Medium', hard: 'Hard' };

function tierLabel(tierName: string | null): string {
  return tierName ? (TIER_LABEL[tierName] ?? tierName) : '—';
}

interface DiagnosticCardProps {
  /** Opens the counting lesson directly — a bypass, with no diagnostic POST. */
  onStartFromBeginning?: () => void;
}

export default function DiagnosticCard({ onStartFromBeginning }: DiagnosticCardProps) {
  const [view, setView] = useState<DiagnosticView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    const res = await apiFetch<DiagnosticView>('/api/diagnostic');
    if (res.ok && res.data) {
      setView(res.data);
      setError(null);
    } else {
      setError(res.error ?? 'Diagnostic unavailable.');
    }
    setLoading(false);
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function start(kind: 'start' | 'reassess') {
    setBusy(true);
    setError(null);
    const res = await apiFetch<DiagnosticView>('/api/diagnostic/start', {
      method: 'POST',
      body: JSON.stringify({ kind }),
    });
    setBusy(false);
    if (res.ok && res.data) {
      setView(res.data);
      setAnswer('');
    } else {
      setError(res.error ?? 'Could not start the diagnostic.');
    }
  }

  // The bypass: open the counting lesson directly. No diagnostic POST —
  // no run, no evidence, no rows.
  function startFromBeginning() {
    if (onStartFromBeginning) {
      onStartFromBeginning();
      return;
    }
    // Fallback (the page always provides the callback): behave like placement.
    void start('start');
  }

  async function submit() {
    const a = answer.trim();
    if (!a) { setError('Enter your answer first.'); return; }
    if (!view?.run) return;
    setBusy(true);
    setError(null);
    const res = await apiFetch<DiagnosticView>(`/api/diagnostic/${encodeURIComponent(view.run.id)}/answer`, {
      method: 'POST',
      body: JSON.stringify({ answer: a }),
    });
    setBusy(false);
    if (res.ok && res.data) {
      setView(res.data);
      setAnswer('');
    } else {
      setError(res.error ?? 'Could not submit the answer.');
    }
  }

  const run = view?.run ?? null;
  const current = view?.current ?? null;
  const submitted = view?.submitted ?? [];
  const lastSubmitted = submitted.length > 0 ? submitted[submitted.length - 1] : null;
  const results = view?.results ?? null;
  const totalQuestions = results?.per_skill.reduce((n, s) => n + s.total_tiers, 0) ?? 0;

  return (
    <section className="card" aria-label="Placement diagnostic">
      <div className="row-between">
        <div>
          <div className="section-title" style={{ marginTop: 0 }}>Placement diagnostic</div>
          <p className="muted" style={{ fontSize: 13, margin: '6px 0 0' }}>
            A quick placement check — separate from practice, checkpoint and reviews. It never
            unlocks a skill and never counts as mastery.
          </p>
        </div>
        <span className="tag pending">placement</span>
      </div>

      {error && <div className="error-note" role="alert" style={{ marginTop: 10 }}>{error}</div>}

      {loading && <div className="notice" style={{ marginTop: 10 }}>Loading the diagnostic…</div>}

      {!loading && !run && (
        <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div className="notice">
            Answer the first, easy counting question first. Only correct evidence moves you to
            harder questions — a dependent skill opens only once the prerequisite is demonstrated
            in this run. Strengths / gaps / not-assessed are shown separately — this is
            placement evidence, not a mastery gate.
          </div>
          <button className="btn btn-primary" disabled={busy} onClick={() => void start('start')}>
            Try placement →
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={startFromBeginning}>
            Start from beginning
          </button>
        </div>
      )}

      {!loading && run && run.status === 'in_progress' && current && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 12 }}>
          <div className="row-between">
            <div className="muted" style={{ fontSize: 13 }}>
              Step {current.position + 1} of {totalQuestions} · {current.title} ·{' '}
              <span className="mono">{tierLabel(current.tier_name)} tier</span>
            </div>
            <div className="muted" style={{ fontSize: 12 }}>
              {submitted.filter((q) => q.correct).length}/{submitted.length} correct so far
            </div>
          </div>
          <div className="prompt-box" style={{ fontSize: 18, padding: 14 }}>{current.prompt}</div>
          <div className="row-between" style={{ gap: 10 }}>
            <span className="muted" style={{ fontSize: 12 }}>
              No hints — an honest check. Harder tiers follow only on correct evidence.
            </span>
          </div>
          {lastSubmitted && (
            <div className={`notice ${lastSubmitted.correct ? '' : 'warn'}`} role="status">
              {lastSubmitted.correct
                ? `Correct ✓ — the next, harder question is ready.`
                : `Not quite — counted as a gap. The run ends here.`}
            </div>
          )}
          <div className="answer-row">
            <input
              className="answer-input"
              type="text"
              inputMode="numeric"
              aria-label="Your answer"
              autoFocus
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void submit(); }}
              placeholder="Type your answer…"
            />
            <button className="btn btn-primary" disabled={busy} onClick={() => void submit()}>
              {busy ? 'Checking…' : 'Check answer'}
            </button>
          </div>
          <div className="skill-actions">
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={startFromBeginning}>
              Start from beginning
            </button>
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => void start('reassess')}>
              Reassess
            </button>
          </div>
        </div>
      )}

      {!loading && run && run.status === 'in_progress' && !current && (
        <div className="notice" style={{ marginTop: 12 }}>The diagnostic is finishing — reload shortly.</div>
      )}

      {!loading && run && run.status === 'completed' && results && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 12 }}>
          <div className="grid stats" style={{ marginTop: 0 }}>
            <div className="card stat"><div className="n">{results.strength_count}</div><div className="l">Strengths</div></div>
            <div className="card stat"><div className="n">{results.gap_count}</div><div className="l">Gaps</div></div>
            <div className="card stat"><div className="n">{results.not_assessed_count}</div><div className="l">Not assessed</div></div>
          </div>
          <ul className="stack" style={{ listStyle: 'none', padding: 0, margin: 0, gap: 8 }}>
            {results.per_skill.map((s) => {
              const tag = s.outcome === 'strength' ? 'mastered' : s.outcome === 'gap' ? 'locked' : s.outcome === 'partial' ? 'playable' : 'pending';
              const detail =
                s.outcome === 'strength'
                  ? `Strength — ${s.total_tiers}/${s.total_tiers} tiers correct`
                  : s.outcome === 'gap'
                    ? `Gap — failed the ${tierLabel(s.failed_tier_name)} tier (${s.reason})`
                    : s.outcome === 'partial'
                      ? `Partial — ${s.passed_tiers}/${s.total_tiers} tiers correct`
                      : 'Not assessed';
              return (
                <li key={s.skill_id} className="row-between" style={{ gap: 10, borderBottom: '1px solid var(--line)', paddingBottom: 8 }}>
                  <div>
                    <div style={{ fontSize: 15, fontWeight: 600 }}>{s.title}</div>
                    <div className="muted" style={{ fontSize: 13 }}>{detail}</div>
                  </div>
                  <span className={`tag ${tag}`}>{s.outcome}</span>
                </li>
              );
            })}
          </ul>
          <div className="notice">
            This diagnostic is placement evidence only — it unlocks nothing and counts as no mastery.
            Practice and checkpoints remain the way to learn.
          </div>
          <div className="skill-actions">
            <button className="btn btn-primary" disabled={busy} onClick={() => void start('start')}>
              Try placement →
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={startFromBeginning}>
              Start from beginning
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => void start('reassess')}>
              Reassess
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
