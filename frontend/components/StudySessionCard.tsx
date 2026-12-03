'use client';

// Timed study session card (DAILY-02B) — the durable, resumable wrapper around
// the daily plan. A session is server-side state: the card renders whatever the
// server returns, never a local clock or a fake "work done" badge.
//
// Honest behavior contract:
// - planned time comes from the immutable snapshot (frozen at start);
//   measured active time comes from the server row (capped accrual) — never
//   ticking wall time while idle or while unvisited;
// - the exit stage shows the server-issued question; the backend grades it;
// - nothing is ever marked "completed" by the learner or claimed as done;
// - every stale click is refused loudly and re-rendered from the 409 body;
// - paused exit submit is disabled (and the server refuses it too).

import { useCallback, useEffect, useState } from 'react';
import {
  sessionFetch,
  type SessionExitResponse,
  type SessionExitView,
  type SessionView,
} from '../lib/api';

interface StudySessionCardProps {
  /** The budget selected on the Today view (shared with the plan card). */
  budget: number;
  /** Resolves a skill id to its title (from the live state). */
  titleFor: (skillId: string) => string;
  /** Opens the lesson for the session's learning skill (theory stage). */
  onLaunchLesson: (skillId: string) => void;
  /** Opens practice for the session's learning skill (practice stage). */
  onLaunchPractice: (skillId: string) => void;
}

function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${r.toString().padStart(2, '0')}`;
}

function isPaused(session: SessionView): boolean {
  return session.paused_at !== null && session.paused_at !== undefined;
}

const STAGE_CHIPS = ['theory', 'practice', 'corrections', 'exit'] as const;

export default function StudySessionCard({
  budget,
  titleFor,
  onLaunchLesson,
  onLaunchPractice,
}: StudySessionCardProps) {
  const [session, setSession] = useState<SessionView | null>(null);
  const [exitView, setExitView] = useState<SessionExitView | null>(null);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [exitAnswer, setExitAnswer] = useState('');

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    const res = await sessionFetch<{ session: SessionView | null }>('/api/session');
    if (res.ok && res.data) {
      setSession(res.data.session);
      if (res.data.session?.current_stage === 'exit') {
        const exitRes = await sessionFetch<SessionExitResponse>('/api/session/exit');
        if (exitRes.ok && exitRes.data) {
          setExitView(exitRes.data.exit);
        }
      } else {
        setExitView(null);
      }
    } else {
      setError(res.error ?? 'Could not load the study session.');
    }
    setLoading(false);
  }, []);

  useEffect(() => { void load(); }, [load]);

  const loadExit = useCallback(async () => {
    const res = await sessionFetch<SessionExitResponse>('/api/session/exit');
    if (res.ok && res.data) {
      setSession(res.data.session);
      setExitView(res.data.exit);
      return;
    }
    if (res.conflict) {
      setSession(res.conflict.session);
      setExitView(res.conflict.exit);
    }
  }, []);

  async function runMutation(
    label: string,
    path: string,
    body: Record<string, unknown>,
  ): Promise<{ session?: SessionView; exit?: SessionExitView | null } | null> {
    setWorking(true);
    setError(null);
    setNotice(null);
    const res = await sessionFetch<{ session?: SessionView; exit?: SessionExitView | null }>(path, {
      method: 'POST',
      body: JSON.stringify(body),
    });
    setWorking(false);
    if (res.ok && res.data) {
      const data = res.data;
      if (data.session) setSession(data.session);
      if (data.session && data.session.current_stage === 'exit') {
        // The server may have completed the session — carry the exit view along.
        if (data.exit !== undefined) {
          setExitView(data.exit);
        } else {
          void loadExit();
        }
      } else {
        setExitView(data.exit ?? null);
      }
      return data;
    }
    if (res.conflict) {
      // 409: the stale action was refused — the server's state is authoritative.
      setSession(res.conflict.session);
      setExitView(res.conflict.exit ?? null);
      setNotice(
        res.conflict.detail
          ? `${label} refused — ${res.conflict.detail}. Showing the current session.`
          : `${label} refused — showing the current session.`,
      );
      setError(null);
      return null;
    }
    setError(res.error ?? `${label} failed.`);
    return null;
  }

  async function startSession() {
    await runMutation('Start', '/api/session/start', { capacity_minutes: budget });
  }

  async function pause() {
    if (!session) return;
    await runMutation('Pause', '/api/session/pause', { session_id: session.session_id, revision: session.revision });
  }

  async function resume() {
    if (!session) return;
    await runMutation('Resume', '/api/session/resume', { session_id: session.session_id, revision: session.revision });
  }

  async function advance() {
    if (!session) return;
    await runMutation('Advance', '/api/session/advance', { session_id: session.session_id, revision: session.revision });
  }

  async function submitExit() {
    if (!session) return;
    const a = exitAnswer.trim();
    if (!a) { setError('Enter your exit answer first.'); return; }
    const data = await runMutation('Exit submit', '/api/session/exit/submit', {
      session_id: session.session_id,
      revision: session.revision,
      answer: a,
    });
    if (data?.exit !== undefined && data.exit !== null) setExitView(data.exit);
    if (data?.session?.status === 'completed') setExitAnswer('');
  }

  const paused = session ? isPaused(session) : false;
  const atExit = session?.current_stage === 'exit';
  const completed = session?.status === 'completed';
  const currentStage = session?.current_stage ?? null;
  const learningSkillId = session?.learning_skill_id ?? null;
  const learningSkillTitle = learningSkillId ? titleFor(learningSkillId) : null;
  const dueAtExit = atExit && exitView !== null && exitView?.status !== 'submitted';

  // The exit input must be locked while the session is paused (server refuses too).
  const exitSubmitDisabled = working || !dueAtExit || paused;

  return (
    <div id="study-session" className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div className="row-between" style={{ gap: 10, alignItems: 'center' }}>
        <div className="section-title" style={{ marginTop: 0 }}>Study session</div>
        <button type="button" className="btn btn-ghost btn-sm" disabled={working || loading} onClick={() => void load()}>
          Refresh
        </button>
      </div>

      {loading && <div className="notice">Loading the study session…</div>}
      {error && <div className="error-note" role="alert">{error}</div>}
      {notice && <div className="notice" role="status">{notice}</div>}

      {!loading && !session && (
        <>
          <p className="muted" style={{ margin: 0 }}>
            No study session yet — start one for the selected budget ({budget} min).
          </p>
          <div className="skill-actions">
            <button type="button" className="btn btn-primary" disabled={working} onClick={() => void startSession()}>
              Start session
            </button>
          </div>
        </>
      )}

      {session && (
        <>
          <div className="row-between" style={{ gap: 10, alignItems: 'center' }}>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: 17, fontWeight: 600 }}>
                {completed ? 'Session completed' : 'Session in progress'}
                {completed && <span className="tag playable" style={{ marginLeft: 8 }}>completed</span>}
              </div>
              <div className="muted" style={{ fontSize: 13 }}>
                {session.date} · budget {session.capacity_minutes} min · revision {session.revision}
              </div>
            </div>
            <span className={`tag ${paused ? 'pending' : 'playable'}`}>
              {completed ? 'completed' : paused ? 'paused' : 'in progress'}
            </span>
          </div>

          <div className="muted" style={{ fontSize: 13 }}>
            Stage: <strong style={{ color: 'var(--ink)' }}>{currentStage}</strong>
            {learningSkillTitle ? <> · learning <strong style={{ color: 'var(--ink)' }}>{learningSkillTitle}</strong></> : null}
          </div>

          <div className="row-between" style={{ gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <span className="muted" style={{ fontSize: 13 }}>
              planned <strong style={{ color: 'var(--ink)' }}>{session.current_stage_minutes} min</strong>
              {' · '}measured active <strong style={{ color: 'var(--ink)' }}>{formatClock(session.active_seconds)}</strong>
              {paused ? <> · paused at {session.paused_at}</> : null}
            </span>
            <span className="muted" style={{ fontSize: 12 }}>
              active time is server-accrued (bounded), never a live ticking clock
            </span>
          </div>

          <div
            role="list"
            aria-label="Session stages"
            className="stack"
            style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', padding: 0 }}
          >
            {session.stages.map((stage) => {
              const exactStage = stage.stage as typeof currentStage;
              const isCurrent = exactStage === currentStage;
              const isPast = session.current_stage !== stage.stage && STAGE_CHIPS.indexOf(exactStage as never) < STAGE_CHIPS.indexOf(currentStage as never);
              return (
                <span
                  key={stage.stage}
                  role="listitem"
                  className={`tag ${isCurrent ? 'playable' : 'pending'}`}
                  style={{ opacity: isPast && !isCurrent ? 0.7 : 1 }}
                  aria-current={isCurrent ? 'true' : undefined}
                >
                  {stage.label}{isCurrent ? ' · current' : isPast ? ' · past' : ''}
                </span>
              );
            })}
          </div>

          {paused && (
            <div className="notice" role="status">
              Paused — no time accrues while paused. Resume to continue.
            </div>
          )}

          {completed ? (
            <>
              {exitView && <ExitResult exitView={exitView} />}
              <div className="skill-actions">
                <button type="button" className="btn btn-primary" disabled={working} onClick={() => void startSession()}>
                  Start a new session
                </button>
              </div>
              <div className="muted" style={{ fontSize: 12 }}>
                Completed sessions are immutable. Start a fresh session, or revisit the lesson.
              </div>
            </>
          ) : (
            <>
              {/* Launch controls for the stage's skill */}
              {currentStage === 'theory' && learningSkillId && (
                <div className="skill-actions">
                  <button type="button" className="btn btn-primary" disabled={working} onClick={() => onLaunchLesson(learningSkillId)}>
                    Read lesson
                  </button>
                </div>
              )}
              {currentStage === 'practice' && learningSkillId && (
                <div className="skill-actions">
                  <button type="button" className="btn btn-primary" disabled={working} onClick={() => onLaunchPractice(learningSkillId)}>
                    Start practice
                  </button>
                </div>
              )}
              {currentStage === 'corrections' && (
                <div className="notice">
                  Corrections are reflection-only today: revisit the slips from practice. The backend does not
                  produce a per-mistake corrections artifact, so no specific mistakes are claimed here.
                </div>
              )}

              {atExit ? (
                <ExitForm
                  exitView={exitView}
                  answer={exitAnswer}
                  setAnswer={setExitAnswer}
                  working={working}
                  paused={paused}
                  disabled={exitSubmitDisabled}
                  onSubmit={() => void submitExit()}
                />
              ) : (
                <div className="skill-actions" style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <button type="button" className="btn btn-primary" disabled={working} onClick={() => void advance()}>
                    Advance stage
                  </button>
                  {paused ? (
                    <button type="button" className="btn btn-primary" disabled={working} onClick={() => void resume()}>
                      Resume session
                    </button>
                  ) : (
                    <button type="button" className="btn btn-ghost" disabled={working} onClick={() => void pause()}>
                      Pause session
                    </button>
                  )}
                </div>
              )}

              {atExit && (
                <div className="skill-actions" style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  {paused ? (
                    <button type="button" className="btn btn-primary" disabled={working} onClick={() => void resume()}>
                      Resume session
                    </button>
                  ) : (
                    <button type="button" className="btn btn-ghost" disabled={working} onClick={() => void pause()}>
                      Pause session
                    </button>
                  )}
                </div>
              )}
            </>
          )}

          <div className="muted" style={{ fontSize: 12 }}>
            {atExit
              ? 'The exit stage is terminal — there is no advance. The wrap-up question is server-issued and one-time; the backend grades it.'
              : 'Advancing is explicit and revision-guarded — it moves the pointer, it never grades or grants anything.'}
          </div>
        </>
      )}
    </div>
  );
}

function ExitResult({ exitView }: { exitView: SessionExitView }) {
  const verified = exitView.verified === true;
  const graded = exitView.graded === true;
  const heading = verified ? 'Verified ✓' : graded ? 'Not quite' : 'Unverified';
  return (
    <div
      className={`card feedback ${verified ? 'good' : 'bad'}`}
      style={{ padding: 14 }}
    >
      <div className="row-between" style={{ gap: 10 }}>
        <strong style={{ fontSize: 19 }}>{heading}</strong>
        <span className={`tag ${verified ? 'playable' : 'pending'}`}>
          {verified ? 'verified' : graded ? 'incorrect' : 'unverified'}
        </span>
      </div>
      {exitView.message ? (
        <div className="muted" style={{ marginTop: 8 }}>{exitView.message}</div>
      ) : null}
      {exitView.parsed ? (
        <div className="muted mono" style={{ marginTop: 6, fontSize: 13 }}>parsed: {exitView.parsed}</div>
      ) : null}
      <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
        {verified
          ? 'Verified by the backend.'
          : graded
            ? 'Graded by the backend — the exit result never counts as mastery.'
            : 'Not graded — the answer could not be parsed.'}
        {exitView.submitted_at ? ` · submitted ${exitView.submitted_at}` : ''}
      </div>
    </div>
  );
}

interface ExitFormProps {
  exitView: SessionExitView | null;
  answer: string;
  setAnswer: (value: string) => void;
  working: boolean;
  paused: boolean;
  disabled: boolean;
  onSubmit: () => void;
}

function ExitForm({ exitView, answer, setAnswer, working, paused, disabled, onSubmit }: ExitFormProps) {
  if (!exitView) {
    return (
      <div className="notice" role="status">
        Wrap up — the server issues one graded exit question when the session reaches the exit stage. Waiting for it…
      </div>
    );
  }
  if (exitView.status === 'submitted') {
    return (
      <div className="card" style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div className="muted" style={{ fontSize: 12 }}>Exit question</div>
        <div className="prompt-box" style={{ fontSize: 15 }}>{exitView.prompt}</div>
        <p style={{ margin: 0 }}>
          <strong>Already submitted</strong> — the wrap-up answer is one-shot. The result is shown below.
        </p>
      </div>
    );
  }
  return (
    <div className="card" style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="section-title" style={{ marginTop: 0, fontSize: 13 }}>Exit — one graded question</div>
      <div className="prompt-box" style={{ fontSize: 15 }}>{exitView.prompt}</div>
      <div className="muted" style={{ fontSize: 12 }}>
        Server-issued, one-time — the backend grades it; nothing is graded in your browser.
      </div>
      <div className="answer-row">
        <input
          className="answer-input"
          type="text"
          inputMode="text"
          aria-label="Exit answer"
          autoFocus
          value={answer}
          disabled={paused}
          onChange={(e) => setAnswer(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') onSubmit(); }}
          placeholder="Type your answer…"
        />
        <button type="button" className="btn btn-primary" disabled={disabled} onClick={onSubmit}>
          {working ? 'Submitting…' : 'Submit exit answer'}
        </button>
      </div>
      {paused && (
        <div className="notice" role="status">
          Session is paused — submit is disabled. Resume to continue.
        </div>
      )}
    </div>
  );
}
