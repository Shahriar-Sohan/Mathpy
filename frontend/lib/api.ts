// Same-origin API calls through the Next rewrite to the loopback FastAPI backend.
// Never call the backend directly from the browser.

export async function apiFetch<T = unknown>(
  path: string,
  options?: RequestInit,
): Promise<{ ok: boolean; status: number; data: T | null; error: string | null }> {
  try {
    const res = await fetch(path, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(options?.headers ?? {}),
      },
      cache: 'no-store',
    });
    let data: unknown = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      const detail = (data as { detail?: string } | null)?.detail ?? res.statusText;
      return { ok: false, status: res.status, data: null, error: String(detail ?? `Request failed (${res.status})`) };
    }
    return { ok: true, status: res.status, data: (data as T) ?? null, error: null };
  } catch (err) {
    return { ok: false, status: 0, data: null, error: err instanceof Error ? err.message : 'Network error' };
  }
}

export interface SkillView {
  id: string;
  title: string;
  strand: string;
  status: string;
  prerequisites: string[];
  eligible: boolean;
  lock_reason: string | null;
  mastered: boolean;
  verified: number;
  attempts: { started: number; submitted: number; graded: number; verified: number; in_progress: number };
  checkpoint: { id: string; min_correct: number; total: number } | null;
  exercise_family: string | null;
}

export interface SkillDetail extends SkillView {
  lesson: { title: string; visual: string; steps: string[]; why: string; fraction_strip?: { numerator: number; denominator: number }; number_line?: { minimum: number; maximum: number; points: number[] }; place_value_table?: { number: number; highlight_place: 'ones' | 'tens' | 'hundreds' | 'thousands' }; decimal_grid?: { numerator: number; denominator: number }; matrix_table?: { entries: number[][]; target_row: number; target_column: number }; transpose_visual?: { original: number[][]; transposed: number[][] } } | null;
  worked_example: { title: string; prompt: string; steps: string[]; answer: string } | null;
}

export interface DueReviewEntry {
  skill_id: string;
  due_date: string;
  interval_index: number;
  mastered: boolean;
  eligible: boolean;
  lock_reason: string | null;
  last_kind: string | null;
  reason: string;
}

export interface StateResponse {
  service: string;
  version: string;
  graph: { version: number; profile_id: string };
  skills: SkillView[];
  eligible: string[];
  due_reviews: DueReviewEntry[];
  summary: {
    total_skills: number;
    playable_skills: number;
    pending_skills: number;
    mastered_skills: number;
    eligible_skills: number;
  };
}

export interface Attempt {
  attempt_id: string;
  skill_id: string;
  kind: string;
  prompt: string;
  status: string;
  hint_level: number;
  assistance: string;
  created_at: string | null;
  submitted_at: string | null;
}

export interface SubmitResponse {
  attempt_id: string;
  skill_id: string;
  status: string;
  correct: boolean;
  parsed: string | null;
  verified: boolean;
  graded: boolean;
  message: string | null;
  assistance: string;
  hint_level: number;
  submitted_at: string | null;
  mastered: boolean;
  checkpoint: { id: string; min_correct: number; total: number } | null;
}

export interface HintResponse extends Attempt {
  level: number;
  max_level: number;
  hint: string;
  assistance: string;
}

// --- checkpoints (F2e) ────────────────────────────────────────────────────────

export interface CheckpointQuestion {
  position: number;
  kind: string;
  prompt: string;
  application: boolean;
}

export interface CheckpointStartResponse {
  checkpoint_id: string;
  kind: string;
  skill_id: string;
  status: string;
  min_correct: number;
  total: number;
  created_at: string | null;
  questions: CheckpointQuestion[];
}

export interface CheckpointResultResponse {
  checkpoint_id: string;
  kind: string;
  skill_id: string;
  status: string;
  min_correct: number;
  total: number;
  score: number;
  passed: boolean;
  application_correct: boolean;
  submitted_at: string | null;
  submitted_date: string | null;
  per_question: Array<{ position: number; correct: boolean }>;
  mastered: boolean;
}

// --- scheduled reviews (F2e) ───────────────────────────────────────────────────

export interface ReviewScheduleView {
  skill_id: string;
  interval_index: number;
  due_date: string;
  last_evidence_utc: string | null;
  last_kind: string | null;
}

export interface ReviewStartResponse extends Attempt {
  attempt_kind: string;
  mastered: boolean;
  schedule: ReviewScheduleView | null;
  eligible: boolean;
}

export interface ReviewSubmitResponse {
  attempt_id: string;
  skill_id: string;
  attempt_kind: string;
  status: string;
  correct: boolean;
  verified: boolean;
  graded: boolean;
  message: string | null;
  assistance: string;
  hint_level: number;
  submitted_at: string | null;
  mastered: boolean;
  schedule: ReviewScheduleView | null;
  checkpoint: { id: string; min_correct: number; total: number } | null;
}

export interface PlanSlotEntry {
  skill_id: string;
  due_date: string;
  minutes: number;
  mastered: boolean;
}

export interface PlanResponse {
  date: string;
  capacity_minutes: number;
  slots: PlanSlotEntry[];
  deferred: PlanSlotEntry[];
  learning_slots: string[];
  used_minutes: number;
  remaining_minutes: number;
}

// --- daily plan (time-budgeted) ──────────────────────────────────────────────

export interface DailyPlanStage {
  stage: 'theory' | 'practice' | 'corrections' | 'exit';
  label: string;
  skill_id: string | null;
  skill_title: string | null;
  minutes: number;
  action: 'lesson' | 'practice' | null;
  note: string;
}

export interface DailyPlanReview {
  skill_id: string;
  skill_title: string;
  due_date: string;
  minutes: number;
  mastered: boolean;
  eligible: boolean;
  lock_reason: string | null;
  deferred: boolean;
  reason: string | null;
}

export interface DailyPlanResponse {
  date: string;
  capacity_minutes: number;
  learning_skill_id: string | null;
  learning_skill_title: string | null;
  eligible_skills: string[];
  stages: DailyPlanStage[];
  reviews: DailyPlanReview[];
  review_cap: number;
  review_slot_minutes: number;
  review_accepted: number;
  review_deferred_over_budget: number;
  review_blocked: number;
  used_minutes: number;
  remaining_minutes: number;
}

// --- beginner placement diagnostic (F2g) ─────────────────────────────────────

export interface DiagnosticQuestion {
  position: number;
  skill_id: string;
  title: string;
  tier: number;
  tier_name: string;
  family: string;
  prompt: string;
}

export interface DiagnosticSubmittedQuestion {
  position: number;
  skill_id: string;
  tier: number;
  tier_name: string;
  prompt: string;
  correct: boolean;
  graded: boolean;
  verified: boolean;
  submitted_at: string | null;
}

export interface DiagnosticSkillResult {
  skill_id: string;
  title: string;
  outcome: 'strength' | 'gap' | 'partial' | 'not_assessed';
  passed_tiers: number;
  total_tiers: number;
  correct_count: number;
  failed_tier: number | null;
  failed_tier_name: string | null;
  reason: 'wrong' | 'unverified' | null;
}

export interface DiagnosticResults {
  strengths: DiagnosticSkillResult[];
  gaps: DiagnosticSkillResult[];
  partial: DiagnosticSkillResult[];
  not_assessed: DiagnosticSkillResult[];
  per_skill: DiagnosticSkillResult[];
  strength_count: number;
  gap_count: number;
  not_assessed_count: number;
  partial_count: number;
}

export interface DiagnosticRun {
  id: string;
  kind: 'start' | 'reassess';
  status: 'in_progress' | 'completed';
  created_at: string;
  started_at: string;
  completed_at: string | null;
}

export interface DiagnosticView {
  run: DiagnosticRun | null;
  current: DiagnosticQuestion | null;
  submitted: DiagnosticSubmittedQuestion[];
  results: DiagnosticResults | null;
}

// --- timed study sessions (DAILY-02A) ───────────────────────────────────────

export interface SessionStageView {
  stage: string;
  label: string;
  skill_id: string | null;
  minutes: number;
  action: string | null;
  note: string;
}

export interface SessionExitContract {
  stage: string;
  label: string;
  minutes: number;
  note: string;
  requires: string;
}

export interface SessionView {
  session_id: string;
  status: string;
  date: string;
  capacity_minutes: number;
  learning_skill_id: string | null;
  current_stage: string;
  current_stage_label: string;
  current_stage_minutes: number;
  current_stage_action: string | null;
  current_stage_note: string;
  revision: number;
  active_seconds: number;
  paused_at: string | null;
  created_at: string;
  last_event_at: string;
  completed_at: string | null;
  stages: SessionStageView[];
  exit: SessionExitContract | null;
}

export interface SessionExitView {
  id: string;
  session_id: string;
  skill_id: string;
  prompt: string;
  status: string;
  created_at: string;
  submitted_at: string | null;
  verified?: boolean;
  graded?: boolean;
  correct?: boolean | null;
  parsed?: string | null;
  message?: string | null;
}

export interface SessionResponse {
  session: SessionView | null;
}

export interface SessionStartResponse {
  session: SessionView;
  started: boolean;
}

export interface SessionExitResponse {
  session: SessionView | null;
  exit: SessionExitView | null;
}

export interface SessionConflictPayload {
  detail: string;
  session: SessionView | null;
  exit: SessionExitView | null;
}

export type SessionResult<T> =
  | { ok: true; status: number; data: T; conflict: null }
  | { ok: false; status: number; data: null; error: string; conflict: SessionConflictPayload | null };

/**
 * Fetch helper for the session endpoints. On a 409 the authoritative current
 * session/exit travels in the body — it is surfaced as `conflict` so the UI can
 * re-render the server's truth instead of guessing. Never retries a stale action.
 */
export async function sessionFetch<T>(
  path: string,
  options?: RequestInit,
): Promise<SessionResult<T>> {
  try {
    const res = await fetch(path, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options?.headers ?? {}) },
      cache: 'no-store',
    });
    let data: unknown = null;
    try { data = await res.json(); } catch { data = null; }
    if (!res.ok) {
      const body = (data as { detail?: unknown } | null) ?? null;
      const detail = body?.detail;
      const error = typeof detail === 'string' && detail
        ? detail
        : `Request failed (${res.status})`;
      if (res.status === 409 && data && typeof data === 'object') {
        const conflict = data as Partial<SessionConflictPayload>;
        return {
          ok: false,
          status: res.status,
          data: null,
          error,
          conflict: {
            detail: typeof conflict.detail === 'string' ? conflict.detail : error,
            session: (conflict.session as SessionView | null) ?? null,
            exit: (conflict.exit as SessionExitView | null) ?? null,
          },
        };
      }
      return { ok: false, status: res.status, data: null, error, conflict: null };
    }
    // The body is non-null on success — the caller inspects it in the ok branch.
    return { ok: true, status: res.status, data: data as T, conflict: null };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      data: null,
      error: err instanceof Error ? err.message : 'Network error',
      conflict: null,
    };
  }
}

// --- Mistake repair (REMEDY-01): bounded mistakes + fresh retries -----------

export interface WorkedExampleView {
  skill_id: string;
  source: 'skill' | 'prerequisite';
  label: string;
  title: string | null;
  prompt: string | null;
  steps: string[];
  answer: string | null;
}

export interface MistakeView {
  attempt_id: string;
  skill_id: string;
  skill_title: string;
  prompt: string;
  parsed: string | null;
  assistance: string;
  hint_level: number;
  message: string | null;
  created_at: string | null;
  submitted_at: string | null;
  why: string | null;
  worked_example: WorkedExampleView | null;
}

export interface MistakesResponse {
  mistakes: MistakeView[];
  total: number;
}

export interface RetryResponse {
  attempt_id: string;
  skill_id: string;
  kind: string;
  attempt_kind: string;
  prompt: string;
  status: string;
  hint_level: number;
  assistance: string;
  created_at: string | null;
  submitted_at: string | null;
  eligible: boolean;
}
