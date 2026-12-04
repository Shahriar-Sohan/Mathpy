'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import DecimalGrid from '../components/DecimalGrid';
import DiagnosticCard from '../components/DiagnosticCard';
import FractionStrip from '../components/FractionStrip';
import MatrixEntryTable, { isBoundValidMatrixEntryTable } from '../components/MatrixEntryTable';
import MatrixTransposeVisual, { isBoundValidTransposeVisual } from '../components/MatrixTransposeVisual';
import PlaceValueTable from '../components/PlaceValueTable';
import SignedNumberLine from '../components/SignedNumberLine';
import StudySessionCard from '../components/StudySessionCard';
import {
  apiFetch,
  type Attempt,
  type CheckpointResultResponse,
  type CheckpointStartResponse,
  type DailyPlanResponse,
  type HintResponse,
  type ReviewStartResponse,
  type ReviewSubmitResponse,
  type SkillDetail,
  type SkillView,
  type StateResponse,
  type SubmitResponse,
} from '../lib/api';

type View =
  | { name: 'today' }
  | { name: 'lesson'; skill: SkillDetail }
  | { name: 'practice'; attempt: Attempt; skill: SkillView; detail: SkillDetail | null }
  | { name: 'checkpoint'; checkpoint: CheckpointStartResponse; skill: SkillDetail }
  | { name: 'review'; attempt: ReviewStartResponse; skill: SkillView };

const SCRATCHPAD_KEY = 'mathmentor.scratchpad.v1';
const DEFAULT_PLAN_CAPACITY_MINUTES = 60;
const DAILY_PLAN_BUDGETS = [15, 30, 60, 90, 120] as const;

function formatWhen(iso: string | null): string {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

// Equal-parts strip is shown only when the authored metadata is present and bound-valid
// (integers, denominator 2..12, 0 <= numerator <= denominator). Anything else falls back
// to the lesson's original visual text.
function isBoundValidFractionStrip(strip: { numerator: number; denominator: number } | undefined | null): strip is { numerator: number; denominator: number } {
  if (!strip || typeof strip !== 'object') return false;
  const { numerator, denominator } = strip;
  return (
    typeof numerator === 'number' && typeof denominator === 'number' &&
    Number.isFinite(numerator) && Number.isFinite(denominator) &&
    Number.isInteger(numerator) && Number.isInteger(denominator) &&
    denominator >= 2 && denominator <= 12 &&
    numerator >= 0 && numerator <= denominator
  );
}

type PlaceValuePlace = 'ones' | 'tens' | 'hundreds' | 'thousands';

// The native place-value table is shown only when the authored metadata is
// present and bound-valid: a finite integer 10..9999 and one of the four known
// places. Anything else quietly hides the table and keeps the lesson's existing
// visual text, so old lessons and fraction lessons are unchanged.
function isPlaceValuePlace(value: unknown): value is PlaceValuePlace {
  return value === 'ones' || value === 'tens' || value === 'hundreds' || value === 'thousands';
}

function isBoundValidPlaceValueTable(
  table: { number?: unknown; highlight_place?: unknown } | undefined | null,
): table is { number: number; highlight_place: PlaceValuePlace } {
  if (!table || typeof table !== 'object') return false;
  const { number, highlight_place: highlightPlace } = table;
  return (
    typeof number === 'number' && Number.isFinite(number) && Number.isInteger(number) &&
    number >= 10 && number <= 9999 &&
    isPlaceValuePlace(highlightPlace)
  );
}

type BoundValidNumberLine = {
  minimum: number;
  maximum: number;
  points: readonly number[];
};

// The signed-number line is shown only when the authored metadata is present
// and bound-valid: two distinct whole-number points inside a finite integer
// range that straddles zero, bounded to [-20, 20]. The metadata is treated as
// unknown until every field is checked, so malformed JSON falls back to the
// lesson's original visual text instead of mounting a broken chart.
function isBoundValidNumberLine(line: unknown): line is BoundValidNumberLine {
  if (!line || typeof line !== 'object') return false;
  const { minimum, maximum, points } = line as {
    minimum?: unknown;
    maximum?: unknown;
    points?: unknown;
  };
  if (
    typeof minimum !== 'number' || !Number.isFinite(minimum) || !Number.isInteger(minimum) ||
    typeof maximum !== 'number' || !Number.isFinite(maximum) || !Number.isInteger(maximum) ||
    minimum < -20 || maximum > 20 || minimum >= 0 || maximum <= 0
  ) {
    return false;
  }
  if (!Array.isArray(points) || points.length !== 2) return false;
  const [first, second] = points;
  return (
    typeof first === 'number' && Number.isFinite(first) && Number.isInteger(first) &&
    typeof second === 'number' && Number.isFinite(second) && Number.isInteger(second) &&
    first !== second &&
    first >= minimum && first <= maximum &&
    second >= minimum && second <= maximum
  );
}

type BoundValidDecimalGrid = {
  numerator: number;
  denominator: number;
};

// The decimal grid is shown only when the authored metadata is present and
// bound-valid: a whole-number fraction whose denominator is exactly 10 or
// exactly 100, with 1 <= numerator <= denominator - 1. The metadata is
// treated as unknown until every field is checked, so malformed or
// out-of-range JSON falls back to the lesson's original visual text instead
// of mounting a misleading chart.
function isBoundValidDecimalGrid(grid: unknown): grid is BoundValidDecimalGrid {
  if (!grid || typeof grid !== 'object') return false;
  const { numerator, denominator } = grid as {
    numerator?: unknown;
    denominator?: unknown;
  };
  if (
    typeof denominator !== 'number' || (denominator !== 10 && denominator !== 100) ||
    typeof numerator !== 'number' || !Number.isFinite(numerator) || !Number.isInteger(numerator)
  ) {
    return false;
  }
  return numerator >= 1 && numerator < denominator;
}

function skillTitle(state: StateResponse | null, id: string): string {
  return state?.skills.find((s) => s.id === id)?.title ?? id;
}

// The symbolic family takes expressions, not bare numbers — use a text input.
// Matrix answers need commas, semicolons and signs, so they also use a text
// input (a numeric keyboard can hide the required punctuation on phones).
function answerInputMode(family: string | null | undefined): 'text' | 'numeric' {
  return family === 'symbolic_equivalence' || family === 'matrix_transpose' ? 'text' : 'numeric';
}

function answerPlaceholder(family: string | null | undefined): string {
  if (family === 'symbolic_equivalence') return 'Type your expression…';
  if (family === 'matrix_transpose') return 'Separate rows with semicolons…';
  return 'Type your answer…';
}

// Skills with an editable Python lab (PYLAB-01). The lab page is served by the
// FastAPI backend at /api/labs/python/{skill_id}; it shows a bounded teaching
// subset, never standard Python, and is never a mastery channel.
const PYTHON_LABS: Record<string, string> = {
  'sn.counting': 'Rover trail',
  'sn.equal_groups': 'Cargo rows',
};

function lockReasonText(reason: string | null): string {
  if (reason === 'pending') return 'Not playable yet — content pending';
  if (reason === 'locked') return 'Locked — prerequisites not yet mastered';
  return reason ? `Not available (${reason})` : '';
}

export default function Page() {
  const [view, setView] = useState<View>({ name: 'today' });
  const [state, setState] = useState<StateResponse | null>(null);
  const [dailyBudget, setDailyBudget] = useState<number>(DEFAULT_PLAN_CAPACITY_MINUTES);
  const [dailyPlan, setDailyPlan] = useState<DailyPlanResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [hint, setHint] = useState<HintResponse | null>(null);
  const [result, setResult] = useState<SubmitResponse | null>(null);
  const [answer, setAnswer] = useState('');

  const [chkAnswers, setChkAnswers] = useState<string[]>([]);
  const [chkResult, setChkResult] = useState<CheckpointResultResponse | null>(null);

  const [reviewAttempt, setReviewAttempt] = useState<ReviewStartResponse | null>(null);
  const [reviewHint, setReviewHint] = useState<HintResponse | null>(null);
  const [reviewResult, setReviewResult] = useState<ReviewSubmitResponse | null>(null);
  const [reviewAnswer, setReviewAnswer] = useState('');

  const [working, setWorking] = useState(false); // busy flag during API calls
  const [actionError, setActionError] = useState<string | null>(null);
  const [scratch, setScratch] = useState('');

  useEffect(() => {
    const saved = typeof window !== 'undefined' ? window.localStorage.getItem(SCRATCHPAD_KEY) : null;
    if (saved) setScratch(saved);
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => {
      try { window.localStorage.setItem(SCRATCHPAD_KEY, scratch); } catch { /* private mode */ }
    }, 250);
    return () => window.clearTimeout(t);
  }, [scratch]);

  const loadState = useCallback(async () => {
    const res = await apiFetch<StateResponse>('/api/state');
    if (res.ok && res.data) {
      setState(res.data);
      setLoadError(null);
    } else {
      setLoadError(res.error ?? 'Could not reach the MathMentor backend.');
      setState(null);
    }
    setLoading(false);
  }, []);

  useEffect(() => { void loadState(); }, [loadState]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const res = await apiFetch<DailyPlanResponse>(`/api/daily-plan?minutes=${dailyBudget}`);
      if (cancelled) return;
      setDailyPlan(res.ok && res.data ? res.data : null);
    })();
    return () => { cancelled = true; };
  }, [dailyBudget]);

  const continueTarget = useMemo(() => {
    if (!state) return null;
    const eligible = state.skills.filter((s) => s.eligible);
    return eligible[0] ?? null;
  }, [state]);

  async function startLesson(skillId: string) {
    const res = await apiFetch<SkillDetail>(`/api/skills/${encodeURIComponent(skillId)}`);
    if (res.ok && res.data) {
      setView({ name: 'lesson', skill: res.data });
    } else {
      setLoadError(res.error ?? 'Skill not available');
    }
  }

  async function beginPractice(skillId: string) {
    setWorking(true);
    setActionError(null);
    setResult(null);
    setHint(null);
    const res = await apiFetch<Attempt>(`/api/practice/${encodeURIComponent(skillId)}`, { method: 'POST' });
    setWorking(false);
    if (res.ok && res.data) {
      const attemptData = res.data as Attempt;
      setAttempt(attemptData);
      setAnswer('');
      const skill = state?.skills.find((s) => s.id === skillId) ?? null;
      const lessonView = view.name === 'lesson' ? view.skill : null;
      if (!skill) {
        setActionError('Could not load the skill.');
        return;
      }
      setView({
        name: 'practice',
        attempt: attemptData,
        skill,
        detail: lessonView,
      });
      setLoadError(null);
    } else {
      setActionError(res.error ?? 'Could not start practice.');
    }
  }

  async function revealHint() {
    if (!attempt) return;
    setWorking(true);
    setActionError(null);
    const res = await apiFetch<HintResponse>(`/api/attempts/${encodeURIComponent(attempt.attempt_id)}/hint`, { method: 'POST' });
    setWorking(false);
    if (res.ok && res.data) {
      setHint(res.data);
    } else {
      setActionError(res.error ?? 'Hint unavailable.');
    }
  }

  async function submitAnswer() {
    if (!attempt) return;
    const a = answer.trim();
    if (!a) { setActionError('Enter your answer first.'); return; }
    setWorking(true);
    setActionError(null);
    const res = await apiFetch<SubmitResponse>(`/api/attempts/${encodeURIComponent(attempt.attempt_id)}/submit`, {
      method: 'POST',
      body: JSON.stringify({ answer: a }),
    });
    setWorking(false);
    if (res.ok && res.data) {
      setResult(res.data);
      setAttempt({ ...attempt, status: res.data.status, submitted_at: res.data.submitted_at });
      void loadState();
    } else {
      setActionError(res.error ?? 'Submit failed.');
    }
  }

  // --- checkpoints (F2e) ────────────────────────────────────────────────────

  async function startCheckpoint(skillId: string, kind: 'checkpoint' | 'confirmation') {
    setWorking(true);
    setActionError(null);
    setChkResult(null);
    setChkAnswers([]);
    const path = kind === 'confirmation'
      ? `/api/skills/${encodeURIComponent(skillId)}/checkpoint/confirmation`
      : `/api/skills/${encodeURIComponent(skillId)}/checkpoint`;
    const res = await apiFetch<CheckpointStartResponse>(path, { method: 'POST' });
    setWorking(false);
    if (res.ok && res.data) {
      const skill = state?.skills.find((s) => s.id === skillId) ?? null;
      if (!skill) {
        setActionError('Could not load the skill.');
        return;
      }
      const detailRes = await apiFetch<SkillDetail>(`/api/skills/${encodeURIComponent(skillId)}`);
      const detail: SkillDetail = detailRes.ok && detailRes.data
        ? detailRes.data
        : { ...skill, lesson: null, worked_example: null };
      setChkAnswers(new Array(res.data.questions.length).fill(''));
      setView({ name: 'checkpoint', checkpoint: res.data, skill: detail });
    } else {
      setActionError(res.error ?? 'Could not start the checkpoint.');
    }
  }

  async function submitCheckpoint() {
    if (view.name !== 'checkpoint') return;
    setWorking(true);
    setActionError(null);
    const res = await apiFetch<CheckpointResultResponse>(`/api/checkpoints/${encodeURIComponent(view.checkpoint.checkpoint_id)}/submit`, {
      method: 'POST',
      body: JSON.stringify({ answers: chkAnswers }),
    });
    setWorking(false);
    if (res.ok && res.data) {
      setChkResult(res.data);
      void loadState();
    } else {
      setActionError(res.error ?? 'Could not submit the checkpoint.');
    }
  }

  // --- scheduled reviews (F2e) ─────────────────────────────────────────────

  async function startReview(skillId: string) {
    const skill = state?.skills.find((s) => s.id === skillId) ?? null;
    if (!skill) { setActionError('Could not load the skill.'); return; }
    setWorking(true);
    setActionError(null);
    setReviewResult(null);
    setReviewHint(null);
    setReviewAnswer('');
    const res = await apiFetch<ReviewStartResponse>(`/api/reviews/${encodeURIComponent(skillId)}`, { method: 'POST' });
    setWorking(false);
    if (res.ok && res.data) {
      setReviewAttempt(res.data);
      setView({ name: 'review', attempt: res.data, skill });
    } else {
      setActionError(res.error ?? 'Could not start the review.');
    }
  }

  async function revealReviewHint() {
    if (!reviewAttempt) return;
    setWorking(true);
    setActionError(null);
    const res = await apiFetch<HintResponse>(`/api/attempts/${encodeURIComponent(reviewAttempt.attempt_id)}/hint`, { method: 'POST' });
    setWorking(false);
    if (res.ok && res.data) {
      setReviewHint(res.data);
    } else {
      setActionError(res.error ?? 'Hint unavailable.');
    }
  }

  async function submitReview() {
    if (view.name !== 'review') return;
    const a = reviewAnswer.trim();
    if (!a) { setActionError('Enter your answer first.'); return; }
    setWorking(true);
    setActionError(null);
    const res = await apiFetch<ReviewSubmitResponse>(`/api/reviews/${encodeURIComponent(reviewAttempt?.attempt_id ?? view.attempt.attempt_id)}/submit`, {
      method: 'POST',
      body: JSON.stringify({ answer: a }),
    });
    setWorking(false);
    if (res.ok && res.data) {
      setReviewResult(res.data);
      setReviewAttempt({ ...view.attempt, status: res.data.status });
      void loadState();
    } else {
      setActionError(res.error ?? 'Submit failed.');
    }
  }

  async function refreshAndReturnToToday() {
    await loadState();
    setView({ name: 'today' });
    resetFlowState();
  }

  function resetFlowState() {
    setAttempt(null); setHint(null); setResult(null); setAnswer('');
    setChkResult(null); setChkAnswers([]);
    setReviewAttempt(null); setReviewHint(null); setReviewResult(null); setReviewAnswer('');
    setActionError(null);
  }

  // ---- render helpers ────────────────────────────────────────------------

  const healthDot = state ? 'ok' : 'err';

  const Header = () => (
    <div className="topbar">
      <div className="brand">
        <div className="brand-mark" aria-hidden="true">M</div>
        <div>
          <h1>MathMentor</h1>
          <p>Operate step by step — {state?.graph.profile_id ?? 'beginner practice'}</p>
        </div>
      </div>
      <span className="pill">
        <span className={`dot ${healthDot}`} />
        {state ? `${state.version} · live` : 'backend down'}
      </span>
    </div>
  );

  const TodayView = () => (
    <div>
      <h2 className="h2">Today</h2>
      <p className="sub">Continue learning one skill at a time. Your progress is saved on this device.</p>

      {loadError && <div className="notice warn">{loadError}</div>}
      {loading && <div className="notice">Loading your progress…</div>}

      {state && (
        <>
          <div className="grid stats">
            <div className="card stat"><div className="n">{state.summary.playable_skills}</div><div className="l">Playable</div></div>
            <div className="card stat"><div className="n">{state.summary.eligible_skills}</div><div className="l">Eligible now</div></div>
            <div className="card stat"><div className="n">{state.summary.mastered_skills}</div><div className="l">Mastered</div></div>
            <div className="card stat"><div className="n">{state.summary.pending_skills}</div><div className="l">Pending</div></div>
          </div>

          <DiagnosticCard onStartFromBeginning={() => void startLesson('sn.counting')} />

          <div className="section-title">Scheduled reviews</div>
          {state.due_reviews.length === 0 ? (
            <div className="notice">No reviews are due today. Reviews are scheduled after a passing checkpoint and surface here when due.</div>
          ) : (
            <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {state.due_reviews.map((r) => {
                const title = skillTitle(state, r.skill_id);
                return (
                  <div className="row-between" key={r.skill_id} style={{ gap: 10 }}>
                    <div>
                      <div style={{ fontSize: 16, fontWeight: 600 }}>{title}</div>
                      <div className="muted" style={{ fontSize: 13 }}>
                        Due {r.due_date} · interval {r.interval_index}
                        {r.mastered ? ' · mastered' : ''}
                      </div>
                    </div>
                    {r.eligible ? (
                      <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void startReview(r.skill_id)}>Review now</button>
                    ) : (
                      <span className="muted" style={{ fontSize: 13 }}>{lockReasonText(r.lock_reason)}</span>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          <div className="section-title">Daily plan — time budgeted</div>
          {dailyPlan ? (
            <div id="daily-plan" className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div className="row-between" style={{ gap: 10, flexWrap: 'wrap' }}>
                <label htmlFor="daily-budget" style={{ fontWeight: 600, fontSize: 15 }}>
                  Daily budget
                </label>
                <select
                  id="daily-budget"
                  className="answer-input"
                  style={{ width: 110, minHeight: 0 }}
                  value={dailyBudget}
                  onChange={(e) => setDailyBudget(Number(e.target.value))}
                >
                  {DAILY_PLAN_BUDGETS.map((b) => (
                    <option key={b} value={b}>{b} min</option>
                  ))}
                </select>
              </div>

              <div className="row-between">
                <span className="muted">{dailyPlan.date}</span>
                <span className="muted" style={{ fontSize: 13 }}>
                  {dailyPlan.used_minutes} min scheduled · {dailyPlan.remaining_minutes} min free practice
                </span>
              </div>

              {dailyPlan.eligible_skills.length === 0 && (
                <div className="notice warn">
                  No skills are eligible right now — nothing playable to learn or correct. The plan
                  is still shown with the full budget; no stage can be started until a skill becomes eligible.
                </div>
              )}
              <ul className="stack" style={{ listStyle: 'none', padding: 0, margin: 0, gap: 8 }}>
                  {dailyPlan.stages.map((stage) => (
                    <li key={stage.stage} className="row-between" style={{ gap: 10, alignItems: 'center' }}>
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 15, fontWeight: 600 }}>
                          {stage.label}
                          <span className="muted" style={{ fontWeight: 400, fontSize: 13 }}>
                            {'  ·  '}{stage.skill_title ?? 'closing'} · {stage.minutes} min
                          </span>
                        </div>
                        <div className="muted" style={{ fontSize: 13 }}>{stage.note}</div>
                      </div>
                      {stage.action === 'lesson' && stage.skill_id && (
                        <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void startLesson(stage.skill_id!)}>
                          Read lesson
                        </button>
                      )}
                      {stage.action === 'practice' && stage.skill_id && (
                        <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void beginPractice(stage.skill_id!)}>
                          Start practice
                        </button>
                      )}
                    </li>
                  ))}
                </ul>

              <div className="section-title" style={{ marginTop: 0, fontSize: 13, color: 'var(--muted, #9aa4b2)' }}>
                Due reviews — inside the practice block
              </div>
              {dailyPlan.reviews.length === 0 ? (
                <div className="notice">No reviews are due today. Reviews are scheduled after a passing checkpoint and surface here when due.</div>
              ) : (
                <ul className="stack" style={{ listStyle: 'none', padding: 0, margin: 0, gap: 8 }}>
                  {dailyPlan.reviews.map((r) => (
                    <li key={r.skill_id} className="row-between" style={{ gap: 10, alignItems: 'center' }}>
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 15, fontWeight: 600 }}>{r.skill_title}</div>
                        <div className="muted" style={{ fontSize: 13 }}>
                          due {r.due_date} · {r.minutes} min
                          {r.mastered ? ' · mastered' : ''}
                          {r.deferred && r.reason === 'over_budget' ? ' · over budget' : ''}
                          {r.deferred && r.reason === 'not_eligible' ? ` · not available${r.lock_reason ? ` (${r.lock_reason})` : ''}` : ''}
                        </div>
                      </div>
                      {!r.deferred ? (
                        <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void startReview(r.skill_id)}>
                          Review now
                        </button>
                      ) : (
                        <span className="muted" style={{ fontSize: 13 }}>
                          {r.reason === 'over_budget' ? `Deferred — cap is ${dailyPlan.review_cap} slots` : 'Not available'}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              <div className="muted" style={{ fontSize: 12 }}>
                Practice block absorbs reviews ({dailyPlan.review_cap} slot{dailyPlan.review_cap === 1 ? '' : 's'} of {dailyPlan.review_slot_minutes} min); the wrap-up stage is never pushed out past the hour.
              </div>
            </div>
          ) : (
            <div className="notice">Daily plan unavailable — will retry on the next refresh.</div>
          )}

          <div className="section-title">Study session</div>
          <StudySessionCard
            budget={dailyBudget}
            titleFor={(id) => skillTitle(state, id)}
            onLaunchLesson={(skillId) => void startLesson(skillId)}
            onLaunchPractice={(skillId) => void beginPractice(skillId)}
          />

          <div className="section-title">Continue learning</div>
          <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {continueTarget ? (
              <>
                <div className="row-between">
                  <div>
                    <div style={{ fontSize: 18, fontWeight: 600 }}>{continueTarget.title}</div>
                    <div className="muted" style={{ fontSize: 13 }}>{continueTarget.strand}</div>
                  </div>
                  <span className={`tag ${continueTarget.mastered ? 'mastered' : 'playable'}`}>{continueTarget.mastered ? 'mastered' : 'eligible'}</span>
                </div>
                <div className="skill-actions">
                  <button className="btn btn-primary" onClick={() => void startLesson(continueTarget.id)}>
                    Continue Learning →
                  </button>
                  <a className="btn btn-ghost" href="/exams" style={{ minHeight: 44, fontSize: 14 }}>
                    Timed practice →
                  </a>
                </div>
              </>
            ) : (
              <div className="muted">Nothing is eligible right now. Complete the lessons below or check prerequisites.</div>
            )}
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 12 }}>
            <a
              className="btn btn-ghost btn-sm"
              href="/scholarships"
              style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44 }}
            >
              Scholarship deadlines
            </a>
            <a
              className="btn btn-ghost btn-sm"
              href="/notebook"
              style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44 }}
            >
              Notebook
            </a>
          </div>

          <div className="section-title">All skills</div>
          <div className="grid skills">
            {state.skills.map((s) => (
              <SkillCard key={s.id} skill={s} />
            ))}
          </div>
        </>
      )}
    </div>
  );

  const SkillCard = ({ skill }: { skill: SkillView }) => {
    const locked = skill.lock_reason === 'locked';
    const pending = skill.lock_reason === 'pending';
    const tag = skill.mastered ? 'mastered' : locked ? 'locked' : pending ? 'pending' : 'playable';
    const lockText = pending
      ? 'Not playable yet — content pending'
      : locked
        ? `Locked — needs: ${skill.prerequisites.join(', ')}`
        : null;
    return (
      <div className="card skill-card">
        <div className="skill-head">
          <div>
            <h3 className="skill-title">{skill.title}</h3>
            <div className="skill-meta">{skill.strand} · {skill.exercise_family ?? 'no practice yet'}</div>
          </div>
          <span className={`tag ${tag}`}>{tag}</span>
        </div>
        {lockText && <div className="notice warn">{lockText}</div>}
        <div className="muted" style={{ fontSize: 13 }}>
          {skill.verified} verified · {skill.attempts.submitted}/{skill.attempts.started} submitted
          {skill.checkpoint ? ` · checkpoint ${skill.checkpoint.min_correct}/${skill.checkpoint.total}` : ''}
        </div>
        <div className="skill-actions">
          {!locked && !pending ? (
            <button className="btn btn-ghost btn-sm" onClick={() => void startLesson(skill.id)}>Open lesson</button>
          ) : (
            <span className="muted" style={{ fontSize: 13 }}>{pending ? 'Coming soon' : 'Complete prerequisites first'}</span>
          )}
          {!locked && !pending && PYTHON_LABS[skill.id] ? (
            <a
              className="btn btn-ghost btn-sm"
              href={`/api/labs/python/${skill.id}`}
              title={`Open the Python lab for ${skill.title} (not standard Python — a bounded teaching subset)`}
            >
              Python lab →
            </a>
          ) : null}
        </div>
      </div>
    );
  };

  const LessonView = () => {
    if (view.name !== 'lesson') return null;
    const sk = view.skill;
    const lesson = sk.lesson;
    const worked = sk.worked_example;
    const numberLine = lesson && isBoundValidNumberLine(lesson.number_line) ? lesson.number_line : null;
    const decimalGrid = lesson && isBoundValidDecimalGrid(lesson.decimal_grid) ? lesson.decimal_grid : null;
    const matrixTable = lesson && isBoundValidMatrixEntryTable(lesson.matrix_table) ? lesson.matrix_table : null;
    const transposeVisual = lesson && isBoundValidTransposeVisual(lesson.transpose_visual) ? lesson.transpose_visual : null;
    return (
      <div className="lesson">
        <button className="btn btn-ghost btn-sm" onClick={() => setView({ name: 'today' })}>← Today</button>
        <h2 className="h2" style={{ marginTop: 14 }}>{sk.title}</h2>
        <p className="sub">{lesson?.why ?? ''}</p>

        {lesson ? (
          <div className="card">
            <div className="section-title">Visual</div>
            {isBoundValidFractionStrip(lesson.fraction_strip) ? (
              <div style={{ width: '100%', maxWidth: 520 }}>
                <FractionStrip numerator={lesson.fraction_strip.numerator} denominator={lesson.fraction_strip.denominator} />
              </div>
            ) : numberLine ? (
              <div style={{ width: '100%', maxWidth: 520 }}>
                <SignedNumberLine
                  minimum={numberLine.minimum}
                  maximum={numberLine.maximum}
                  points={numberLine.points}
                />
              </div>
            ) : decimalGrid ? (
              <div style={{ width: '100%', maxWidth: 300 }}>
                <DecimalGrid numerator={decimalGrid.numerator} denominator={decimalGrid.denominator} />
              </div>
            ) : matrixTable ? (
              <div style={{ width: '100%', maxWidth: 340, minWidth: 0 }}>
                <MatrixEntryTable
                  entries={matrixTable.entries}
                  targetRow={matrixTable.target_row}
                  targetColumn={matrixTable.target_column}
                />
              </div>
            ) : transposeVisual ? (
              <div style={{ width: '100%', maxWidth: 680, minWidth: 0 }}>
                <MatrixTransposeVisual
                  original={transposeVisual.original}
                  transposed={transposeVisual.transposed}
                />
              </div>
            ) : (
              <span className="visual">{lesson.visual}</span>
            )}
            {isBoundValidPlaceValueTable(lesson.place_value_table) ? (
              <div style={{ width: '100%', maxWidth: 520 }}>
                <PlaceValueTable
                  number={lesson.place_value_table.number}
                  highlightPlace={lesson.place_value_table.highlight_place}
                />
              </div>
            ) : null}
            <div className="section-title">Steps</div>
            <ol className="steps">{lesson.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
          </div>
        ) : (
          <div className="notice">No lesson content is available for this skill yet.</div>
        )}

        {worked && (
          <div className="example">
            <div className="section-title" style={{ marginTop: 0 }}>Worked example</div>
            <div style={{ fontSize: 17, fontWeight: 600 }}>{worked.prompt}</div>
            <ol className="steps" style={{ marginTop: 8 }}>{worked.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
            <div className="muted" style={{ marginTop: 8, fontSize: 14 }}>Answer: <span className="mono">{worked.answer}</span></div>
          </div>
        )}

        {actionError && <div className="error-note" role="alert">{actionError}</div>}

        <div className="skill-actions" style={{ marginTop: 18 }}>
          {PYTHON_LABS[sk.id] ? (
            <a
              className="btn btn-ghost btn-sm"
              href={`/api/labs/python/${sk.id}`}
              title={`Open the Python lab for ${sk.title} (not standard Python — a bounded teaching subset)`}
            >
              Python lab →
            </a>
          ) : null}
          <button className="btn btn-primary" disabled={working} onClick={() => void beginPractice(sk.id)}>
            Begin practice →
          </button>
          {sk.checkpoint ? (
            <>
              <button className="btn btn-ghost" disabled={working} onClick={() => void startCheckpoint(sk.id, 'checkpoint')}>
                Start checkpoint
              </button>
              <button className="btn btn-ghost" disabled={working} onClick={() => void startCheckpoint(sk.id, 'confirmation')}>
                Start confirmation
              </button>
            </>
          ) : null}
        </div>
        <div className="notice" style={{ marginTop: 8 }}>
          Checkpoint: 10 fresh questions, {sk.checkpoint?.min_correct ?? 8}/{sk.checkpoint?.total ?? 10} correct. Confirmation must start on a strictly later UTC date than the passing checkpoint.
        </div>
      </div>
    );
  };

  const PracticeView = () => {
    if (view.name !== 'practice') return null;
    const a = view.attempt;
    const skill = view.skill;
    if (!skill) {
      return (
        <div className="card">
          <p>Practice is unavailable — could not load the skill. <button className="btn btn-ghost btn-sm" onClick={() => setView({ name: 'today' })}>Back to Today</button></p>
        </div>
      );
    }
    const lesson = view.detail?.lesson;
    return (
      <div className="practice-layout">
        <div className="stack">
          <button className="btn btn-ghost btn-sm" onClick={() => { setView({ name: 'lesson', skill: view.detail ?? ({ ...skill, lesson: null, worked_example: null } as SkillDetail) }); setHint(null); setResult(null); }}>← Lesson</button>

          <div className="card">
            <div className="section-title" style={{ marginTop: 0 }}>{skill.title}</div>
            <div className="prompt-box">{a.prompt}</div>
          </div>

          {hint && (
            <div className="hint-box">
              <div className="lvl">Hint · level {hint.level} of {hint.max_level}</div>
              <div>{hint.hint}</div>
            </div>
          )}

          {actionError && <div className="error-note" role="alert">{actionError}</div>}

          {!result ? (
            <div className="stack">
              <div className="answer-row">
                <input
                  className="answer-input"
                  type="text"
                  inputMode={answerInputMode(skill.exercise_family)}
                  aria-label="Your answer"
                  autoFocus
                  value={answer}
                  onChange={(e) => setAnswer(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') void submitAnswer(); }}
                  placeholder={answerPlaceholder(skill.exercise_family)}
                />
                <button className="btn btn-primary" disabled={working} onClick={() => void submitAnswer()}>Submit</button>
              </div>
              <div className="row-between">
                <button className="btn btn-ghost" disabled={working} onClick={() => void revealHint()}>
                  {hint ? 'Show next hint' : 'Show hint'}
                </button>
                <span className="muted mono" style={{ fontSize: 11 }}>{a.attempt_id.slice(0, 16)}…</span>
              </div>
            </div>
          ) : (
            <div className={`card feedback ${result.correct ? 'good' : 'bad'}`}>
              <div className="row-between">
                <strong style={{ fontSize: 19 }}>{result.correct ? 'Correct ✓' : result.graded ? 'Not quite' : 'Unverified'}</strong>
                <span className={`tag ${result.verified ? 'mastered' : 'pending'}`}>{result.verified ? 'verified' : result.graded ? 'graded' : 'unverified'}</span>
              </div>
              <div className="muted">{result.message ?? '—'}</div>
              {result.parsed && <div className="muted mono">parsed: {result.parsed}</div>}
              <div className="notice">
                {result.mastered
                  ? 'Mastered through checkpoint evidence.'
                  : 'Practice does not count as mastery — pass a checkpoint to be mastered.'}
              </div>
              <div className="skill-actions">
                <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void beginPractice(skill.id)}>Practice again</button>
                <button className="btn btn-ghost btn-sm" onClick={() => void refreshAndReturnToToday()}>Back to Today</button>
              </div>
            </div>
          )}
        </div>

        <aside className="stack">
          <div className="card">
            <div className="section-title" style={{ marginTop: 0 }}>Scratchpad</div>
            <textarea
              className="scratchpad"
              aria-label="Scratchpad (saved locally)"
              placeholder="Work it out here — saved on this device only…"
              value={scratch}
              onChange={(e) => setScratch(e.target.value)}
            />
            <div className="muted" style={{ fontSize: 11, marginTop: 8 }}>Local to this browser · never sent to the backend.</div>
          </div>
          {lesson && (
            <div className="card">
              <div className="section-title" style={{ marginTop: 0 }}>Lesson recap</div>
              <div className="visual" style={{ fontSize: 14 }}>{lesson.visual}</div>
              <ol className="steps" style={{ fontSize: 13 }}>{lesson.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
            </div>
          )}
        </aside>
      </div>
    );
  };

  const CheckpointView = () => {
    if (view.name !== 'checkpoint') return null;
    const ck = view.checkpoint;
    const sk = view.skill;
    const title = ck.kind === 'confirmation' ? 'Confirmation checkpoint' : 'Checkpoint';
    return (
      <div className="lesson">
        <button className="btn btn-ghost btn-sm" onClick={() => setView({ name: 'lesson', skill: sk })}>← Lesson</button>
        <h2 className="h2" style={{ marginTop: 14 }}>{title} — {sk.title}</h2>
        <p className="sub">
          {ck.min_correct} of {ck.total} correct needed{ck.kind === 'confirmation' ? ' (confirmation — must start on a later UTC date than the passing checkpoint)' : ''}.
        </p>

        {chkResult ? (
          <div className={`card feedback ${chkResult.passed ? 'good' : 'bad'}`}>
            <div className="row-between">
              <strong style={{ fontSize: 19 }}>
                {chkResult.passed ? 'Checkpoint passed ✓' : 'Not quite yet'}
              </strong>
              <span className={`tag ${chkResult.passed ? 'mastered' : 'pending'}`}>
                {chkResult.passed ? 'passed' : 'not passed'}
              </span>
            </div>
            <div className="muted">
              Score {chkResult.score}/{chkResult.total} · min {chkResult.min_correct}
              {chkResult.application_correct ? ' · application questions correct' : ''}
            </div>
            <div className="stack" style={{ gap: 6 }}>
              {chkResult.per_question.map((p, i) => {
                const q = ck.questions.find((qq) => qq.position === p.position);
                return (
                  <div key={i} className="kv">
                    <span className="k">Question {p.position + 1}{q ? ` — ${q.prompt}` : ''}</span>
                    <span>{p.correct ? '✓' : '✗'}</span>
                  </div>
                );
              })}
            </div>
            <div className="notice">
              {chkResult.mastered
                ? 'Mastered through checkpoint evidence.'
                : chkResult.passed
                  ? 'Passed. A review is scheduled for tomorrow (UTC). Confirmation must start on a later UTC date — see the lesson for the confirmation button.'
                  : 'Practice a little more, then try the checkpoint again. Practice alone never marks a skill mastered.'}
            </div>
            <div className="skill-actions">
              <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void startCheckpoint(sk.id, ck.kind as 'checkpoint' | 'confirmation')}>
                Start again
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => void refreshAndReturnToToday()}>Back to Today</button>
            </div>
          </div>
        ) : (
          <>
            {actionError && <div className="error-note" role="alert">{actionError}</div>}
            <div className="stack">
              {ck.questions.map((q, i) => (
                <div className="card" key={q.position} style={{ gap: 8, display: 'flex', flexDirection: 'column' }}>
                  <div className="muted" style={{ fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>
                    Question {q.position + 1} of {ck.total}{q.application ? ' · application' : ''}
                  </div>
                  <div className="prompt-box" style={{ fontSize: 17, padding: 12 }}>{q.prompt}</div>
                  <input
                    className="answer-input"
                    type="text"
                    inputMode={answerInputMode(sk.exercise_family)}
                    aria-label={`Answer to question ${q.position + 1}`}
                    value={chkAnswers[i] ?? ''}
                    placeholder={answerPlaceholder(sk.exercise_family)}
                    onChange={(e) => setChkAnswers((prev) => { const next = [...prev]; next[i] = e.target.value; return next; })}
                    onKeyDown={(e) => { if (e.key === 'Enter') void submitCheckpoint(); }}
                  />
                </div>
              ))}
              <button className="btn btn-primary" disabled={working} onClick={() => void submitCheckpoint()}>
                {working ? 'Submitting…' : `Submit checkpoint (${chkAnswers.filter((a) => a.trim()).length}/${ck.total} answered)`}
              </button>
            </div>
          </>
        )}
      </div>
    );
  };

  const ReviewView = () => {
    if (view.name !== 'review') return null;
    const a = view.attempt;
    const skill = view.skill;
    const sched = reviewResult?.schedule ?? a.schedule;
    return (
      <div className="practice-layout">
        <div className="stack">
          <button className="btn btn-ghost btn-sm" onClick={() => void refreshAndReturnToToday()}>← Today</button>

          <div className="card">
            <div className="section-title" style={{ marginTop: 0 }}>Scheduled review — {skill.title}</div>
            <div className="prompt-box">{a.prompt}</div>
            {sched && (
              <div className="muted" style={{ marginTop: 8, fontSize: 13 }}>
                Due {sched.due_date} · interval {sched.interval_index}
              </div>
            )}
          </div>

          {reviewHint && (
            <div className="hint-box">
              <div className="lvl">Hint · level {reviewHint.level} of {reviewHint.max_level}</div>
              <div>{reviewHint.hint}</div>
            </div>
          )}

          {actionError && <div className="error-note" role="alert">{actionError}</div>}

          {!reviewResult ? (
            <div className="stack">
              <div className="answer-row">
                <input
                  className="answer-input"
                  type="text"
                  inputMode={answerInputMode(skill.exercise_family)}
                  aria-label="Your answer"
                  autoFocus
                  value={reviewAnswer}
                  onChange={(e) => setReviewAnswer(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') void submitReview(); }}
                  placeholder={answerPlaceholder(skill.exercise_family)}
                />
                <button className="btn btn-primary" disabled={working} onClick={() => void submitReview()}>Submit review</button>
              </div>
              <div className="row-between">
                <button className="btn btn-ghost" disabled={working} onClick={() => void revealReviewHint()}>
                  {reviewHint ? 'Show next hint' : 'Show hint'}
                </button>
                <span className="muted mono" style={{ fontSize: 11 }}>{a.attempt_id.slice(0, 16)}…</span>
              </div>
              <div className="muted mono" style={{ fontSize: 11 }}>
                Hints are one progressive level — a hinted answer does not advance the schedule.
              </div>
            </div>
          ) : (
            <div className={`card feedback ${reviewResult.correct ? 'good' : 'bad'}`}>
              <div className="row-between">
                <strong style={{ fontSize: 19 }}>{reviewResult.correct ? 'Correct ✓' : reviewResult.graded ? 'Not quite' : 'Unverified'}</strong>
                <span className={`tag ${reviewResult.verified ? 'mastered' : 'pending'}`}>{reviewResult.verified ? 'verified' : reviewResult.graded ? 'graded' : 'unverified'}</span>
              </div>
              <div className="muted">{reviewResult.message ?? '—'}</div>
              {reviewResult.schedule && (
                <div className="notice">
                  Next review due {reviewResult.schedule.due_date} · interval {reviewResult.schedule.interval_index}
                  {reviewResult.schedule.last_kind ? ` (evidence: ${reviewResult.schedule.last_kind})` : ''}
                </div>
              )}
              <div className="notice">
                {reviewResult.mastered
                  ? 'Mastered through checkpoint evidence.'
                  : 'Mastery still comes from a passing checkpoint (and a later-day confirmation) — practice/review never issues mastery.'}
              </div>
              <div className="skill-actions">
                <button className="btn btn-primary btn-sm" disabled={working} onClick={() => void startReview(skill.id)}>Review again</button>
                <button className="btn btn-ghost btn-sm" onClick={() => void refreshAndReturnToToday()}>Back to Today</button>
              </div>
            </div>
          )}
        </div>
        <aside className="stack">
          <div className="card">
            <div className="section-title" style={{ marginTop: 0 }}>Scratchpad</div>
            <textarea
              className="scratchpad"
              aria-label="Scratchpad (saved locally)"
              placeholder="Work it out here — saved on this device only…"
              value={scratch}
              onChange={(e) => setScratch(e.target.value)}
            />
            <div className="muted" style={{ fontSize: 11, marginTop: 8 }}>Local to this browser · never sent to the backend.</div>
          </div>
        </aside>
      </div>
    );
  };

  return (
    <div className="shell">
      <Header />
      {view.name === 'today' && TodayView()}
      {view.name === 'lesson' && LessonView()}
      {view.name === 'practice' && PracticeView()}
      {view.name === 'checkpoint' && CheckpointView()}
      {view.name === 'review' && ReviewView()}
    </div>
  );
}
