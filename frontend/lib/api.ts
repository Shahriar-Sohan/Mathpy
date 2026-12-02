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
  lesson: { title: string; visual: string; steps: string[]; why: string } | null;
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
