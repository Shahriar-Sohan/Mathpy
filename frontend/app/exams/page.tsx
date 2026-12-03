'use client';

// Timed practice workbench — the learner-facing mock-exam journey.
// Discover (landing) → sit (single active sitting) → finish → result.
// All payloads come from the real /api/mock endpoints; no data is persisted
// client-side and no client-side grading or marking decisions happen here.

import { useCallback, useEffect, useRef, useState } from 'react';
import styles from './page.module.css';
import { apiFetch } from '../../lib/api';

// --- payload types (mirror the backend whitelist shapes) ───────────────────

interface DefinitionMetadata {
  definition_id: string;
  title: string;
  profile_id: string;
  profile_version: number;
  duration_seconds: number;
  item_count: number;
  partial_syllabus: boolean;
  syllabus_disclosure: string;
}
interface DefinitionsResponse {
  items: DefinitionMetadata[];
  enumerable: boolean;
}

interface RuleView {
  kind: string;
  penalty_marks?: string;
  criteria?: { criterion_id: string; marks: string; label: string }[];
}
interface ActiveItemView {
  item_id: string;
  topic: string;
  prompt: string;
  origin: string;
  source: string | null;
  marks: string;
  rule: RuleView;
  draft: string | null;
}
interface ActiveResponse {
  session_id: string;
  status: string;
  definition_id: string;
  definition: {
    id: string;
    title: string;
    profile: { id: string; version: number };
    duration_seconds: number;
    partial_syllabus: boolean;
    syllabus_disclosure: string;
  };
  started_at: string;
  deadline: string;
  hints: string;
  // Trusted server time, supplied on start/resume. Both are null when the
  // trusted clock cannot be read — the client must not derive remaining time
  // from the device clock in that case.
  server_now: string | null;
  remaining_seconds: number | null;
  items: ActiveItemView[];
  drafts: Record<string, string>;
}

interface HistoryItem {
  submission_id: string;
  profile_id: string;
  profile_version: number;
  finished_at: string;
  reason: string;
  elapsed_seconds: number;
  available_marks: string;
  awarded_marks: string;
  unverified_marks: string;
}
interface HistoryResponse {
  items: HistoryItem[];
  next_cursor: string | null;
}

interface ResultItemView {
  item_id: string;
  topic: string;
  status: string;
  available_marks: string;
  awarded_marks: string;
}
interface ResultResponse {
  submission_id: string;
  profile: { id: string; version: number };
  timing: {
    reason: string;
    started_at: string;
    deadline: string;
    finished_at: string;
    elapsed_seconds: number;
  };
  answers: Record<string, string>;
  score: {
    items: ResultItemView[];
    available_marks: string;
    awarded_marks: string;
    item_count: number;
    verified_count: number;
    partial_count: number;
    incorrect_count: number;
    unanswered_count: number;
    unverified_count: number;
    unverified_marks: string;
  };
}

// --- view types ─────────────────────────────────────────────────────────────

interface ItemEntry {
  item_id: string;
  prompt: string;
  marks: string;
  topic: string;
}

interface ActiveSessionState {
  session_id: string;
  definition_id: string;
  definition_title: string;
  definition_disclosure: string;
  partial_syllabus: boolean;
  started_at: string;
  deadline: string;
  hints: string;
  items: ItemEntry[];
  drafts: Record<string, string>;
}

// A trusted timer anchor built from the server's own timeline: the remaining
// time the server reported at the last start/resume/save. The monotonic
// elapsed time since the anchor is measured with performance.now(), never
// the device clock — the device clock may be skewed in either direction.
interface TimerAnchor {
  baseMs: number;
  atPerf: number;
}

// Build the anchor from a server start/resume/save view. Returns null when
// the trusted server time cannot be read — the client must then show no
// countdown and must not auto-fire an expiry finalisation.
function timerAnchorFromView(view: ActiveResponse): TimerAnchor | null {
  const deadlineMs = Date.parse(view.deadline);
  if (typeof view.server_now === 'string' && view.server_now) {
    const serverNowMs = Date.parse(view.server_now);
    if (!Number.isNaN(deadlineMs) && !Number.isNaN(serverNowMs)) {
      return { baseMs: Math.max(0, deadlineMs - serverNowMs), atPerf: performance.now() };
    }
  }
  if (typeof view.remaining_seconds === 'number' && Number.isFinite(view.remaining_seconds)) {
    return { baseMs: Math.max(0, view.remaining_seconds) * 1000, atPerf: performance.now() };
  }
  return null;
}

type Phase = 'loading' | 'landing' | 'active' | 'result';
type ItemStatus = 'idle' | 'saving' | 'saved' | 'error';

const HISTORY_PAGE_SIZE = 5;
// A manual finish waits only this long for answer PUTs that were already in
// flight when the learner confirmed, or that the confirmation itself starts
// for dirty answers. A stalled PUT has an unknown outcome, so the sitting
// must stay open — never graded early, never cancelled, never retried blind.
const PENDING_SAVE_CONFIRM_TIMEOUT_MS = 5_000;
// Confirmation-only notice for a save whose outcome is still unknown. It is
// rendered inside the dialog and never next to the inline Retry-finish
// button, so a plain doFinish can never bypass the pending-save wait.
const PENDING_SAVE_NOTICE = 'A save is still pending. Wait for it to finish, then try again.';

type SaveWaitResult = { timedOut: boolean; ok: boolean };

// Bounded wait shared by both finish-confirmation save waits (PUTs already in
// flight, and PUTs the confirmation starts for dirty answers). `timedOut`
// means the bound elapsed first: the PUT's outcome is unknown, so the caller
// must leave it tracked, keep the typed text and stay in the dialog. `ok` is
// true only when every PUT settled inside the bound and reported success.
async function waitForSavesBounded(pending: Promise<boolean>[]): Promise<SaveWaitResult> {
  if (pending.length === 0) return { timedOut: false, ok: true };
  let timeoutId: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      Promise.all(pending.map((p) => p.catch(() => false)))
        .then((results) => ({ timedOut: false, ok: results.every((r) => r) })),
      new Promise<SaveWaitResult>((resolve) => {
        timeoutId = setTimeout(() => resolve({ timedOut: true, ok: false }), PENDING_SAVE_CONFIRM_TIMEOUT_MS);
      }),
    ]);
  } finally {
    if (timeoutId !== undefined) clearTimeout(timeoutId);
  }
}

function formatDuration(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}:${String(r).padStart(2, '0')}` : `0:${String(r).padStart(2, '0')}`;
}

function formatDurationHuman(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m === 0) return `${r}s`;
  if (r === 0) return `${m} min`;
  return `${m} min ${r}s`;
}

function formatFinishedAt(iso: string): string {
  // The wall-clock reading is derived from the server's canonical UTC string.
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function elapsedLabel(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m} min ${r}s` : `${r}s`;
}

function StatusChip({ label, tone }: { label: string; tone: 'accent' | 'warn' | 'danger' | 'muted' | 'info' }) {
  return <span className={`${styles.chip} ${styles[`chip-${tone}`]}`}>{label}</span>;
}

export default function ExamsPage() {
  const [phase, setPhase] = useState<Phase>('loading');
  const [mounted, setMounted] = useState(false);

  // shared status pill
  const [health, setHealth] = useState<'checking' | 'live' | 'down'>('checking');

  // landing
  const [definitions, setDefinitions] = useState<DefinitionMetadata[]>([]);
  const [definitionsLoading, setDefinitionsLoading] = useState(false);
  const [definitionsError, setDefinitionsError] = useState<string | null>(null);
  const [landingError, setLandingError] = useState<string | null>(null);
  const [landingNotice, setLandingNotice] = useState<string | null>(null);
  const [startBusy, setStartBusy] = useState(false);

  // history (landing, paginated by server cursor)
  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [historyCursor, setHistoryCursor] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyMoreLoading, setHistoryMoreLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  // sitting
  const [session, setSession] = useState<ActiveSessionState | null>(null);
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [itemStatus, setItemStatus] = useState<Record<string, ItemStatus>>({});
  const [itemErrors, setItemErrors] = useState<Record<string, string>>({});
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [finishBusy, setFinishBusy] = useState(false);
  // True while the whole save-then-finish sequence is running — editing,
  // cancel and Esc are locked for the duration (finishBusy only covers the
  // grading request itself).
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [finishError, setFinishError] = useState<string | null>(null);
  // Confirmation-only error. It is rendered inside the dialog and never next
  // to the inline Retry-finish button, so a plain doFinish can never bypass
  // the pending-save wait.
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [finishingReason, setFinishingReason] = useState<'submitted' | 'timed_out' | null>(null);
  // Ticking local observation clock — used ONLY to re-render the timer and
  // never for deadline/expiry decisions. All decisions anchor to the trusted
  // server start/resume payload plus a monotonic local reference.
  const [perfNow, setPerfNow] = useState(() => performance.now());
  // Trusted timer anchor: the remaining time the server reported at the last
  // start/resume/save, measured against a monotonic reference. The device
  // clock is never consulted for the deadline.
  const [timerAnchor, setTimerAnchor] = useState<TimerAnchor | null>(null);

  // result
  const [result, setResult] = useState<ResultResponse | null>(null);

  // synchronous refs — reads made inside awaited callbacks must see the
  // latest value, not a stale render closure
  const sessionRef = useRef<ActiveSessionState | null>(null);
  const textsRef = useRef<Record<string, string>>({});
  const timerAnchorRef = useRef<TimerAnchor | null>(null);
  const itemErrorsRef = useRef<Record<string, string>>({});
  // in-flight saves per item, joined by any later request for the same item
  const pendingSavesRef = useRef<Map<string, Promise<boolean>>>(new Map());
  const expiryFiredRef = useRef(false);

  // refs to guard once-only actions
  const finishingRef = useRef(false);
  const confirmInFlightRef = useRef(false);
  const h1Ref = useRef<HTMLHeadingElement | null>(null);

  // --- helpers --------------------------------------------------------------

  const loadDefinitions = useCallback(async () => {
    setDefinitionsLoading(true);
    setDefinitionsError(null);
    const res = await apiFetch<DefinitionsResponse>('/api/mock/definitions');
    setDefinitionsLoading(false);
    if (res.ok && res.data) {
      setDefinitions(res.data.items);
      setDefinitionsError(null);
    } else {
      setDefinitions([]);
      setDefinitionsError(res.error ?? 'Could not load the practice paper list.');
    }
  }, []);

  const loadHistory = useCallback(async (cursor: string | null): Promise<boolean> => {
    const isMore = cursor !== null;
    if (isMore) setHistoryMoreLoading(true);
    else { setHistoryLoading(true); setHistoryError(null); }
    const qs = new URLSearchParams({ limit: String(HISTORY_PAGE_SIZE) });
    if (cursor) qs.set('cursor', cursor);
    const res = await apiFetch<HistoryResponse>(`/api/mock/history?${qs.toString()}`);
    if (isMore) setHistoryMoreLoading(false);
    else setHistoryLoading(false);
    if (!res.ok || !res.data) {
      setHistoryError(res.error ?? 'Could not load past results.');
      return false;
    }
    setHistoryItems((prev) => (isMore ? [...prev, ...res.data!.items] : res.data!.items));
    setHistoryCursor(res.data.next_cursor);
    setHistoryError(null);
    return true;
  }, []);

  const loadHealth = useCallback(async () => {
    const res = await apiFetch<{ status?: string }>('/api/health');
    if (res.ok && res.data) {
      setHealth(res.data.status === 'ok' ? 'live' : 'down');
    } else {
      setHealth('down');
    }
  }, []);

  // synchronous setters keep the ref mirror in lockstep with state so the
  // awaited callbacks below always read the latest values, not stale closures
  const setTextsTracked = useCallback((next: Record<string, string>) => {
    textsRef.current = next;
    setTexts(next);
  }, []);

  const setSessionTracked = useCallback((next: ActiveSessionState | null) => {
    sessionRef.current = next;
    setSession(next);
  }, []);

  const setTimerAnchorTracked = useCallback((next: TimerAnchor | null) => {
    timerAnchorRef.current = next;
    setTimerAnchor(next);
  }, []);

  // errors fire many times per second through the save callbacks — the ref
  // mirror is updated synchronously so saveItem can read the latest set.
  const setItemErrorsTracked = useCallback((next: Record<string, string> | ((prev: Record<string, string>) => Record<string, string>)) => {
    const resolved = typeof next === 'function' ? next(itemErrorsRef.current) : next;
    itemErrorsRef.current = resolved;
    setItemErrors(resolved);
  }, []);

  const restoreFromActive = useCallback((view: ActiveResponse) => {
    const entries = view.items.map((i) => ({
      item_id: i.item_id,
      prompt: i.prompt,
      marks: i.marks,
      topic: i.topic,
    }));
    const drafts = { ...view.drafts };
    setSessionTracked({
      session_id: view.session_id,
      definition_id: view.definition_id,
      definition_title: view.definition.title,
      definition_disclosure: view.definition.syllabus_disclosure,
      partial_syllabus: view.definition.partial_syllabus,
      started_at: view.started_at,
      deadline: view.deadline,
      hints: view.hints,
      items: entries,
      drafts,
    });
    setTextsTracked(Object.fromEntries(entries.map((e) => [e.item_id, drafts[e.item_id] ?? ''])));
    setItemStatus(Object.fromEntries(entries.map((e) => [e.item_id, 'idle' as ItemStatus])));
    setItemErrorsTracked({});
    setConfirmOpen(false);
    setFinishError(null);
    setFinishingReason(null);
    setTimerAnchorTracked(timerAnchorFromView(view));
    expiryFiredRef.current = false;
    setResult(null);
    setPhase('active');
  }, [setSessionTracked, setTextsTracked, setTimerAnchorTracked, setItemErrorsTracked]);

  const mountFlow = useCallback(async () => {
    setPhase('loading');
    setLandingError(null);
    setLandingNotice(null);
    setResult(null);
    setSessionTracked(null);
    setTimerAnchorTracked(null);
    expiryFiredRef.current = false;
    setConfirmOpen(false);
    setFinishError(null);
    setFinishingReason(null);
    await loadHealth();

    // The active sitting is the singleton: a reload that finds one must restore it.
    const active = await apiFetch<ActiveResponse>('/api/mock/sessions/active');
    if (active.ok && active.data) {
      restoreFromActive(active.data);
      return;
    }
    if (active.status !== 404) {
      // Anything other than "no sitting" is a recoverable failure on the landing flow.
      setLandingNotice(active.error
        ? `Could not check for an active sitting (${active.error}). You can start a new one — the server will refuse if one is already running.`
        : 'Could not check for an active sitting. You can start a new one — the server will refuse if one is already running.');
    }
    await loadDefinitions();
    await loadHistory(null);
    setPhase('landing');
  }, [loadDefinitions, loadHistory, loadHealth, restoreFromActive, setSessionTracked, setTimerAnchorTracked]);

  useEffect(() => {
    setMounted(true);
    void mountFlow();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // --- timer ----------------------------------------------------------------

  useEffect(() => {
    if (phase !== 'active' || !session) return;
    setPerfNow(performance.now());
    const t = window.setInterval(() => setPerfNow(performance.now()), 1000);
    return () => window.clearInterval(t);
  }, [phase, session]);

  // --- focus + aria-live helpers ---------------------------------------------

  useEffect(() => {
    // Move focus onto the phase heading; keep the per-question statuses in
    // separate aria-live regions so we never announce the timer every second.
    if (mounted && phase !== 'loading') {
      h1Ref.current?.focus();
    }
  }, [mounted, phase]);

  const selectedDefinition = definitions[0] ?? null;
  // Remaining time is derived only from the trusted anchor minus monotonic
  // elapsed; the device clock is never consulted here. A null anchor means
  // the server did not supply a trusted remaining time (bad server clock) —
  // the timer shows no countdown and expiry never auto-fires.
  const remaining = timerAnchor !== null
    ? Math.max(0, timerAnchor.baseMs - (perfNow - timerAnchor.atPerf))
    : null;
  const expired = remaining !== null && remaining <= 0;

  const savedCount = session
    ? session.items.filter((i) => (session.drafts[i.item_id] ?? '').trim().length > 0).length
    : 0;
  const blankCount = session ? session.items.length - savedCount : 0;
  const dirtyCount = session
    ? session.items.filter((i) => (texts[i.item_id] ?? '') !== (session.drafts[i.item_id] ?? '')).length
    : 0;

  // --- save -----------------------------------------------------------------

  const doSave = useCallback(async (itemId: string, text: string): Promise<boolean> => {
    const currentSession = sessionRef.current;
    if (!currentSession) return false;
    setItemStatus((prev) => ({ ...prev, [itemId]: 'saving' }));
    setItemErrorsTracked((prev) => { const next = { ...prev }; delete next[itemId]; return next; });
    const res = await apiFetch<ActiveResponse>(
      `/api/mock/sessions/${encodeURIComponent(currentSession.session_id)}/answers/${encodeURIComponent(itemId)}`,
      { method: 'PUT', body: JSON.stringify({ text }) },
    );
    if (!res.ok || !res.data) {
      // Failure preserves the typed text untouched and keeps the item marked
      // with the error so the user can retry once the failure clears.
      setItemStatus((prev) => ({ ...prev, [itemId]: 'error' }));
      setItemErrorsTracked((prev) => ({ ...prev, [itemId]: res.error ?? 'Save failed.' }));
      return false;
    }
    const view = res.data;
    const acked = view.drafts[itemId] ?? text;
    // Re-anchor the timer to the freshly-trusted server time — never to the
    // device clock. The display cannot move past the server's deadline.
    setTimerAnchorTracked(timerAnchorFromView(view));
    // Ack only the submitted value for this item. Newer text typed while the
    // request was in flight is preserved; other items' drafts are never
    // overwritten by a stale snapshot of the server.
    const currentText = textsRef.current[itemId] ?? '';
    if (currentText === text) {
      setTextsTracked({ ...textsRef.current, [itemId]: acked });
    }
    setSessionTracked(sessionRef.current ? {
      ...sessionRef.current,
      drafts: { ...(sessionRef.current?.drafts ?? {}), [itemId]: acked },
      items: (sessionRef.current?.items ?? []).map((i) => {
        const fresh = view.items.find((f) => f.item_id === i.item_id);
        return fresh ? { ...i, prompt: fresh.prompt, marks: fresh.marks, topic: fresh.topic } : i;
      }),
    } : null);
    const latestText = textsRef.current[itemId] ?? '';
    setItemStatus((prev) => ({ ...prev, [itemId]: latestText === acked ? 'saved' : 'idle' }));
    return true;
  }, [setTextsTracked, setSessionTracked, setTimerAnchorTracked, setItemErrorsTracked]);

  const saveItem = useCallback(async (itemId: string): Promise<boolean> => {
    const currentSession = sessionRef.current;
    if (!currentSession) return false;
    // Join any in-flight save for this same item instead of sending a
    // duplicate request; a newer text typed meanwhile is saved afterwards.
    const pending = pendingSavesRef.current.get(itemId);
    if (pending) {
      try { await pending; } catch { /* surfaced through the retry path */ }
    }
    const text = textsRef.current[itemId] ?? '';
    const saved = sessionRef.current?.drafts[itemId] ?? '';
    if (text === saved && itemErrorsRef.current[itemId] == null) return true;
    const p = doSave(itemId, text);
    pendingSavesRef.current.set(itemId, p);
    try {
      return await p;
    } finally {
      pendingSavesRef.current.delete(itemId);
    }
  }, [doSave]);

  const refreshActiveTimer = useCallback(async () => {
    const res = await apiFetch<ActiveResponse>('/api/mock/sessions/active');
    if (!res.ok || !res.data) return;
    // Re-anchor the timer to the fresh trusted server time and merge the
    // server's drafts (server truth) without disturbing typed text or item
    // statuses — the inputs stay live and are never stranded.
    setTimerAnchorTracked(timerAnchorFromView(res.data));
    setSessionTracked(sessionRef.current ? {
      ...sessionRef.current,
      drafts: { ...(sessionRef.current?.drafts ?? {}), ...res.data.drafts },
    } : null);
  }, [setSessionTracked, setTimerAnchorTracked]);

  // --- finish ───────────────────────────────────────────────────────────────

  type FinishOutcome = { ok: boolean; status: number; error: string | null };

  const doFinish = useCallback(async (opts: { onlyIfExpired?: boolean } = {}): Promise<FinishOutcome> => {
    const currentSession = sessionRef.current;
    if (!currentSession || finishingRef.current) {
      return { ok: false, status: -1, error: 'finish already in flight' };
    }
    finishingRef.current = true;
    setFinishBusy(true);
    setFinishError(null);
    try {
      const res = await apiFetch<ResultResponse>(
        `/api/mock/sessions/${encodeURIComponent(currentSession.session_id)}/finish`,
        {
          method: 'POST',
          ...(opts.onlyIfExpired ? { body: JSON.stringify({ only_if_expired: true }) } : {}),
        },
      );
      if (res.ok && res.data) {
        setResult(res.data);
        setPhase('result');
        setConfirmOpen(false);
        return { ok: true, status: res.status, error: null };
      }
      // Deadline-conditional path rejected: the server says the sitting is
      // still open — re-anchor the timer from the fresh trusted server time
      // and keep every input live. No result, no grading happened on either
      // side; the unsaved typed text is preserved exactly as the user left it.
      if (opts.onlyIfExpired && res.status === 409) {
        setFinishingReason(null);
        expiryFiredRef.current = false;
        void refreshActiveTimer();
        return { ok: false, status: res.status, error: 'still open' };
      }
      // Non-409 failure: close the confirm dialog so the error note with the
      // inline Retry-finish button stays visible. Answers live on the server.
      setConfirmOpen(false);
      setFinishError(res.error ?? 'Could not finish the sitting. Your saved answers are kept on the server — retry finish.');
      return { ok: false, status: res.status, error: res.error };
    } finally {
      setFinishBusy(false);
      finishingRef.current = false;
    }
  }, [refreshActiveTimer]);

  useEffect(() => {
    if (phase !== 'active' || !session || !timerAnchor) return;
    if (remaining === null || remaining > 0) {
      expiryFiredRef.current = false;
      return;
    }
    if (expiryFiredRef.current) return;
    expiryFiredRef.current = true;
    setFinishingReason('timed_out');
    setConfirmOpen(false);
    setFinishError(null);
    // At expiry the server only grades saved drafts — never silently keep
    // unsaved edits, and never let a skewed device clock trigger an ordinary
    // submit: the conditional finish must be verified server-side first.
    // The doFinish callback handles the 409 — re-anchoring and live inputs
    // — itself.
    void doFinish({ onlyIfExpired: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, session, timerAnchor, remaining, doFinish]);

  const confirmFinish = useCallback(async () => {
    const currentSession = sessionRef.current;
    if (!currentSession || confirmInFlightRef.current || finishingRef.current) return;
    // Single-flight across the whole save + finish sequence, including
    // pending saves — a double confirm can never start parallel saves or a
    // second finish. While this runs the whole sitting is locked: editing,
    // cancel and Esc are disabled by the confirmBusy state.
    confirmInFlightRef.current = true;
    setConfirmBusy(true);
    setConfirmError(null);
    try {
      // Serialise the full finish. Nothing may be graded while a PUT is
      // in flight — wait for every pending save first, then recompute from
      // the latest acknowledged drafts and the final typed values (a pending
      // save may have acked a value the user typed over, so the stale
      // snapshot taken when the dialog opened is useless).
      const preflight = await waitForSavesBounded([...pendingSavesRef.current.values()]);
      if (preflight.timedOut) {
        // Leave the stalled PUT tracked (never cancel or retry an uncertain
        // request), keep the dialog and typed text, and release the lock
        // without sending the finish.
        setConfirmError(PENDING_SAVE_NOTICE);
        return;
      }
      const sessionNow = sessionRef.current;
      if (!sessionNow) return;
      const dirty = sessionNow.items.filter(
        (it) => (textsRef.current[it.item_id] ?? '') !== (sessionNow.drafts[it.item_id] ?? ''),
      );
      for (const it of dirty) {
        const save = await waitForSavesBounded([saveItem(it.item_id)]);
        if (save.timedOut) {
          // The confirmation-started PUT is still in flight with an unknown
          // outcome: leave it tracked and the typed text untouched, and
          // report the pending save inside the dialog only.
          setConfirmError(PENDING_SAVE_NOTICE);
          return;
        }
        if (!save.ok) {
          // A definite save failure keeps the typed text and the dialog
          // open; feedback is confirmation-only so the inline Retry-finish
          // path can never POST a finish over unsaved answers.
          setConfirmError('Could not save every answer before finishing. Fix the highlighted questions, then retry.');
          return;
        }
      }
      setFinishingReason('submitted');
      await doFinish();
    } finally {
      confirmInFlightRef.current = false;
      setConfirmBusy(false);
    }
  }, [saveItem, doFinish]);

  // Esc closes the finish confirmation (never during saving/finishing).
  useEffect(() => {
    if (!confirmOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !finishBusy && !confirmBusy) setConfirmOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [confirmOpen, finishBusy, confirmBusy]);

  // The pending-save notice belongs to an open confirmation only. Clear it
  // whenever the dialog closes so a stale warning never greets the next one.
  useEffect(() => {
    if (!confirmOpen) setConfirmError(null);
  }, [confirmOpen]);

  // --- landing actions --------------------------------------------------------

  const startSitting = useCallback(async (definitionId: string) => {
    setStartBusy(true);
    setLandingError(null);
    const res = await apiFetch<ActiveResponse>('/api/mock/sessions', {
      method: 'POST',
      body: JSON.stringify({ definition_id: definitionId }),
    });
    setStartBusy(false);
    if (res.ok && res.data) {
      restoreFromActive(res.data);
      return;
    }
    if (res.status === 409) {
      // A sitting is already running somewhere — resume it instead of restarting.
      const act = await apiFetch<ActiveResponse>('/api/mock/sessions/active');
      if (act.ok && act.data) {
        restoreFromActive(act.data);
        return;
      }
      setLandingError('A sitting is already active and could not be resumed. Return to this page in a moment.');
      return;
    }
    setLandingError(res.error ?? 'Could not start the timed practice.');
  }, [restoreFromActive]);

  const goToLanding = useCallback(() => {
    void mountFlow();
  }, [mountFlow]);

  // --- derived UI data ---------------------------------------------------------

  const headings = {
    h1: phase === 'result' ? 'Timed practice — result' : 'Timed practice',
  };

  // === render ===============================================================

  if (phase === 'loading' || !mounted) {
    return (
      <div className="shell">
        <div className="topbar">
          <BrandPill health={health} />
        </div>
        <p className={styles.loadingText} role="status">Loading the timed practice…</p>
      </div>
    );
  }

  return (
    <div className={`shell ${styles.pageShell}`}>
      <a className={styles.skipLink} href="#main">Skip to content</a>

      <div className="topbar">
        <BrandPill health={health} />
      </div>

      <main id="main" className={styles.main} tabIndex={-1}>
        <a className={styles.backLink} href="/">← Back to Today</a>

        <h1
          id="page-heading"
          className={styles.h1}
          ref={h1Ref}
          tabIndex={-1}
        >
          {headings.h1}
        </h1>

        {landingNotice && phase === 'landing' && (
          <div className={`notice warn ${styles.noticeRow}`} role="status">{landingNotice}</div>
        )}

        {phase === 'landing' && (
          <LandingSection
            definition={selectedDefinition}
            definitionsLoading={definitionsLoading}
            definitionsError={definitionsError}
            landingError={landingError}
            startBusy={startBusy}
            onRetryDefinitions={() => void loadDefinitions()}
            onStart={() => selectedDefinition && void startSitting(selectedDefinition.definition_id)}
          />
        )}

        {phase === 'landing' && (
          <HistorySection
            items={historyItems}
            nextCursor={historyCursor}
            loading={historyLoading}
            moreLoading={historyMoreLoading}
            error={historyError}
            onRetry={() => void loadHistory(null)}
            onLoadOlder={() => void loadHistory(historyCursor)}
          />
        )}

        {phase === 'active' && session && (
          <ActiveSitting
            session={session}
            texts={texts}
            itemStatus={itemStatus}
            itemErrors={itemErrors}
            remainingMs={remaining}
            expired={expired}
            savedCount={savedCount}
            blankCount={blankCount}
            dirtyCount={dirtyCount}
            busy={finishBusy || confirmBusy}
            finishError={finishError}
            confirmError={confirmError}
            confirmOpen={confirmOpen}
            setConfirmOpen={setConfirmOpen}
            confirmFinish={confirmFinish}
            doFinish={doFinish}
            onTextChange={(id, v) => {
              setTextsTracked({ ...textsRef.current, [id]: v });
              setItemStatus((prev) => { if (prev[id] === 'saved' || prev[id] === 'idle') return { ...prev, [id]: 'idle' }; return prev; });
            }}
            onSave={(id) => void saveItem(id)}
            onViewHistory={goToLanding}
          />
        )}

        {phase === 'result' && result && (
          <ResultSection
            result={result}
            definitionTitle={session?.definition_title ?? 'Timed practice'}
            onBackToLanding={goToLanding}
          />
        )}
      </main>

    </div>
  );
}

function BrandPill({ health }: { health: 'checking' | 'live' | 'down' }) {
  return (
    <>
      <div className="brand">
        <a className={`${styles.brandLink}`} href="/" aria-label="MathMentor home">
          <div className="brand-mark" aria-hidden="true">M</div>
          <div>
            <span className={styles.brandTitle}>MathMentor</span>
            <p>Timed practice</p>
          </div>
        </a>
      </div>
      <span className="pill">
        <span className={`dot ${health === 'live' ? 'ok' : health === 'down' ? 'err' : ''}`} />
        {health === 'checking' ? 'checking…' : health === 'live' ? 'live' : 'backend down'}
      </span>
    </>
  );
}

// --- landing ------------------------------------------------------------------

function LandingSection({
  definition,
  definitionsLoading,
  definitionsError,
  landingError,
  startBusy,
  onRetryDefinitions,
  onStart,
}: {
  definition: DefinitionMetadata | null;
  definitionsLoading: boolean;
  definitionsError: string | null;
  landingError: string | null;
  startBusy: boolean;
  onRetryDefinitions: () => void;
  onStart: () => void;
}) {
  return (
    <section className={styles.section} aria-labelledby="landing-heading">
      <div className="section-title" id="landing-heading">Practice paper</div>
      {definitionsError ? (
        <div className={`card ${styles.errorCard}`}>
          <div className="error-note" role="alert">{definitionsError}</div>
          <button type="button" className={`btn btn-ghost ${styles.btnLarge}`} onClick={onRetryDefinitions}>Retry</button>
        </div>
      ) : definitionsLoading ? (
        <div className={`notice ${styles.noticeRow}`} role="status">Loading the practice paper…</div>
      ) : null}

      {!definitionsError && !definitionsLoading && definition && (
        <div className={`card ${styles.definitionCard}`}>
          <div className={styles.kicker}>Discovered from the server</div>
          <h2 className={styles.definitionTitle}>{definition.title}</h2>
          <div className={styles.metaLine}>
            <span>{definition.item_count} question{definition.item_count === 1 ? '' : 's'}</span>
            <span aria-hidden="true">·</span>
            <span>{formatDurationHuman(definition.duration_seconds)}</span>
            <span aria-hidden="true">·</span>
            <span>{definition.partial_syllabus ? 'Partial syllabus' : 'Full syllabus'}</span>
          </div>
          {definition.partial_syllabus && <StatusChip label="Partial syllabus" tone="warn" />}
          <p className={styles.disclosure}>{definition.syllabus_disclosure}</p>
          <p className={styles.hintsOff}>Hints are off. Nothing is marked until the server finishes the sitting.</p>
          <div className={styles.actions}>
            <button
              type="button"
              className={`btn btn-primary ${styles.btnLarge}`}
              disabled={startBusy}
              onClick={onStart}
            >
              {startBusy ? 'Starting…' : 'Start'}
            </button>
          </div>
          {landingError && (
            <div className="error-note" role="alert">{landingError}</div>
          )}
        </div>
      )}

      {!definitionsError && !definitionsLoading && !definition && (
        <div className={`notice ${styles.noticeRow}`}>
          No practice papers are published yet. Check back later — the list is read live from the server.
        </div>
      )}
    </section>
  );
}

// --- history ------------------------------------------------------------------

function HistorySection({
  items,
  nextCursor,
  loading,
  moreLoading,
  error,
  onRetry,
  onLoadOlder,
}: {
  items: HistoryItem[];
  nextCursor: string | null;
  loading: boolean;
  moreLoading: boolean;
  error: string | null;
  onRetry: () => void;
  onLoadOlder: () => void;
}) {
  return (
    <section className={styles.section} aria-labelledby="history-heading">
      <div className="section-title" id="history-heading">Past results</div>
      {loading && <div className={`notice ${styles.noticeRow}`} role="status">Loading past results…</div>}
      {error && (
        <div className={`card ${styles.errorCard}`}>
          <div className="error-note" role="alert">{error}</div>
          <button type="button" className={`btn btn-ghost ${styles.btnLarge}`} onClick={onRetry}>Retry</button>
        </div>
      )}
      {!loading && !error && items.length === 0 && (
        <div className={`notice ${styles.noticeRow}`}>No past results yet. A finished sitting appears here with its marks.</div>
      )}
      {!loading && !error && items.length > 0 && (
        <ol className={styles.historyList}>
          {items.map((item) => (
            <li key={item.submission_id} className={styles.historyRow}>
              <div className={styles.historyDateCol}>
                <div className={styles.historyDate}>{formatFinishedAt(item.finished_at)}</div>
                <div className={styles.historyReason}>{item.reason === 'timed_out' ? 'timed out' : 'submitted'} · {elapsedLabel(item.elapsed_seconds)}</div>
              </div>
              <div className={styles.historyMarksCol}>
                <span className={styles.historyMarks}>{item.awarded_marks}/{item.available_marks}</span>
                {item.unverified_marks !== '0' && (
                  <span className={styles.historyUnverified}>unverified: {item.unverified_marks}</span>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
      {!error && nextCursor && (
        <button
          type="button"
          className={`btn btn-ghost ${styles.btnLarge} ${styles.loadOlder}`}
          disabled={moreLoading}
          onClick={onLoadOlder}
        >
          {moreLoading ? 'Loading older results…' : 'Load older'}
        </button>
      )}
      {error && (
        <p className={styles.historyLede}>Could not read past results from the server. Your saved sitting is unaffected.</p>
      )}
    </section>
  );
}

// --- active sitting --------------------------------------------------------------

function ActiveSitting({
  session,
  texts,
  itemStatus,
  itemErrors,
  remainingMs,
  expired,
  savedCount,
  blankCount,
  dirtyCount,
  busy,
  finishError,
  confirmError,
  confirmOpen,
  setConfirmOpen,
  confirmFinish,
  doFinish,
  onTextChange,
  onSave,
  onViewHistory,
}: {
  session: ActiveSessionState;
  texts: Record<string, string>;
  itemStatus: Record<string, ItemStatus>;
  itemErrors: Record<string, string>;
  remainingMs: number | null;
  expired: boolean;
  savedCount: number;
  blankCount: number;
  dirtyCount: number;
  busy: boolean;
  finishError: string | null;
  confirmError: string | null;
  confirmOpen: boolean;
  setConfirmOpen: (v: boolean) => void;
  confirmFinish: () => void;
  doFinish: (opts?: { onlyIfExpired?: boolean }) => Promise<{ ok: boolean; status: number; error: string | null }>;
  onTextChange: (id: string, v: string) => void;
  onSave: (id: string) => void;
  onViewHistory: () => void;
}) {
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (confirmOpen) cancelBtnRef.current?.focus();
  }, [confirmOpen]);

  const timerLabel = remainingMs === null
    ? '--:--'
    : formatDuration(Math.max(0, Math.floor(remainingMs / 1000)));

  const timerTone: 'muted' | 'warn' | 'danger' = expired ? 'danger' : remainingMs !== null && remainingMs < 60_000 ? 'warn' : 'muted';

  return (
    <section className={styles.section} aria-labelledby="sitting-heading">
      <div className={styles.sittingHead}>
        <div>
          <h2 id="sitting-heading" className={styles.sittingTitle}>{session.definition_title}</h2>
          <div className={styles.sittingMeta}>
            <span>{session.items.length} question{session.items.length === 1 ? '' : 's'}</span>
            <span aria-hidden="true">·</span>
            <span>hints off</span>
            {session.partial_syllabus && <><span aria-hidden="true">·</span><span>partial syllabus</span></>}
          </div>
        </div>
        <div className={styles.timerRow}>
          <div
            className={styles.timerChip}
            role="timer"
            aria-live="off"
            data-tone={timerTone}
          >
            {expired ? 'Time up' : timerLabel}
          </div>
        </div>
      </div>

      {expired && (
        <div className={`notice warn ${styles.noticeRow}`} role="status">
          Time expired — the server is asked to finish this sitting with the answers saved on the server. Anything you have not yet saved stays in the browser if the server says the sitting is still open.
        </div>
      )}

      <p className="sub">Answer every question, then save each answer before finishing. The server grades the sitting.</p>

      <ol className={styles.questionList}>
        {session.items.map((item, index) => {
          const text = texts[item.item_id] ?? '';
          const saved = session.drafts[item.item_id] ?? '';
          const isDirty = text !== saved;
          const status = itemStatus[item.item_id] ?? 'idle';
          const hasDraft = item.item_id in session.drafts;
          const error = itemErrors[item.item_id];
          let statusLabel = 'Not answered';
          let statusTone: 'muted' | 'warn' | 'accent' | 'danger' = 'muted';
          if (status === 'saving') {
            statusLabel = 'Saving…'; statusTone = 'muted';
          } else if (status === 'error') {
            statusLabel = 'Save failed'; statusTone = 'danger';
          } else if (isDirty) {
            statusLabel = 'Unsaved'; statusTone = 'warn';
          } else if (hasDraft) {
            statusLabel = 'Saved'; statusTone = 'accent';
          }
          const inputId = `q-${index + 1}`;
          return (
            <li key={item.item_id} className={styles.questionCard}>
              <div className={styles.qHead}>
                <div className={styles.qKicker}>Question {index + 1} of {session.items.length}</div>
                <div className={styles.qMarks}>{item.marks} mark{item.marks !== '1' && item.marks !== '1.00' ? 's' : ''} · {item.topic}</div>
              </div>
              <div className={styles.prompt}>{item.prompt}</div>
              <label htmlFor={inputId} className={styles.qLabel}>
                Answer to question {index + 1}
              </label>
              <input
                id={inputId}
                className={styles.qInput}
                type="text"
                inputMode="text"
                value={text}
                disabled={expired || busy}
                onChange={(e) => onTextChange(item.item_id, e.target.value)}
                placeholder="Type your answer…"
                aria-describedby={`${inputId}-status`}
                autoComplete="off"
                spellCheck={false}
              />
              <div className={styles.qFoot}>
                <button
                  type="button"
                  className={`btn btn-ghost ${styles.btnLarge} ${styles.qSave}`}
                  disabled={status === 'saving' || expired || busy}
                  onClick={() => onSave(item.item_id)}
                >
                  {status === 'saving' ? 'Saving…' : status === 'error' ? 'Retry save' : 'Save answer'}
                </button>
                <span
                  id={`${inputId}-status`}
                  className={`${styles.qStatus} ${styles[`q-status-${statusTone}`]}`}
                  role="status"
                  aria-live="polite"
                >
                  {error ? `${error}` : statusLabel}
                </span>
              </div>
            </li>
          );
        })}
      </ol>

      <div className={styles.finishRow}>
        <div className={styles.finishSummary} role="status">
          {savedCount} of {session.items.length} answered{dirtyCount > 0 ? ` · ${dirtyCount} unsaved` : ''}
          {savedCount > 0 ? ` · ${blankCount} blank` : ' · all blank'}
        </div>
        <div className={styles.actions}>
          {expired ? null : (
            <button
              type="button"
              className={`btn btn-primary ${styles.btnLarge}`}
              disabled={busy}
              onClick={() => setConfirmOpen(true)}
            >
              {busy ? 'Finishing…' : 'Finish exam'}
            </button>
          )}
        </div>
        {finishError && (
          <div className="error-note" role="alert">
            {finishError}{' '}
            <button type="button" className={styles.inlineRetry} onClick={() => void doFinish(expired ? { onlyIfExpired: true } : {})}>
              Retry finish
            </button>
          </div>
        )}
      </div>

      {confirmOpen && (
        <div className={styles.finishDialog} role="alertdialog" aria-modal="true" aria-labelledby="confirm-heading">
          <h2 id="confirm-heading" className={styles.confirmTitle}>Finish this timed practice?</h2>
          <div className={styles.confirmSummary} role="status" aria-live="polite">
            <div className={styles.kvLine}><span>Saved answers</span><strong>{savedCount}</strong></div>
            <div className={styles.kvLine}><span>Blank questions</span><strong>{blankCount}</strong></div>
            <div className={styles.kvLine}><span>Unsaved edits</span><strong>{dirtyCount}</strong></div>
            {dirtyCount > 0 && (
              <p className={styles.confirmNote}>Unsaved edits will be saved to the server before the exam is finished — nothing is lost silently.</p>
            )}
            {dirtyCount === 0 && (
              <p className={styles.confirmNote}>The exam is graded by the server from the saved answers only. Anything left blank is scored as unanswered.</p>
            )}
          </div>
          {confirmError && <div className="error-note" role="alert">{confirmError}</div>}
          {finishError && <div className="error-note" role="alert">{finishError}</div>}
          <div className={styles.actions}>
            <button type="button" ref={cancelBtnRef} className={`btn btn-ghost ${styles.btnLarge}`} disabled={busy} onClick={() => setConfirmOpen(false)}>
              Cancel
            </button>
            <button
              type="button"
              className={`btn btn-primary ${styles.btnLarge}`}
              disabled={busy}
              onClick={() => void confirmFinish()}
            >
              {busy ? 'Saving and finishing…' : 'Save & finish'}
            </button>
          </div>
        </div>
      )}

      {expired ? null : (
        <p className={styles.footNote}>
          Drafts are kept on the server — you can reload this page and your answers return. Past results wait below.
        </p>
      )}
      {expired && (
        <>
          <p className={styles.footNote}>
            Submitting with the answers saved on the server. A failed finish leaves the sitting open on the server — retry finish or reload this page.
          </p>
          {!busy && !finishError && (
            <button type="button" className={`btn btn-ghost ${styles.btnLarge}`} onClick={onViewHistory}>Back to timed practice</button>
          )}
        </>
      )}
    </section>
  );
}

// --- result -------------------------------------------------------------------

function ResultSection({
  result,
  definitionTitle,
  onBackToLanding,
}: {
  result: ResultResponse;
  definitionTitle: string;
  onBackToLanding: () => void;
}) {
  const { timing, score } = result;
  const unanswered = score.items.filter((i) => i.status === 'unanswered');
  const unverified = score.items.filter((i) => i.status === 'unverified');
  const incorrect = score.items.filter((i) => i.status === 'incorrect');
  const verified = score.items.filter((i) => i.status === 'verified');
  const partial = score.items.filter((i) => i.status === 'partial');

  const reasonLabel = timing.reason === 'timed_out' ? 'Timed out' : 'Submitted';
  const wonMarks = `${score.awarded_marks}/${score.available_marks}`;

  return (
    <section className={styles.section} aria-labelledby="result-heading">
      <h2 id="result-heading" className={styles.resultTitle}>{definitionTitle}</h2>

      <div className={styles.resultHeadline} role="status" aria-live="polite">
        <StatusChip label={reasonLabel} tone={timing.reason === 'timed_out' ? 'warn' : 'accent'} />
        <span className={styles.resultMarks}>{wonMarks} marks</span>
      </div>

      <dl className={styles.resultGrid}>
        <div className={styles.kvLine}><dt>Finished</dt><dd>{formatFinishedAt(timing.finished_at)}</dd></div>
        <div className={styles.kvLine}><dt>Time</dt><dd>{elapsedLabel(timing.elapsed_seconds)}</dd></div>
        <div className={styles.kvLine}><dt>Reason</dt><dd>{reasonLabel}</dd></div>
      </dl>

      <div className={styles.outcomeCard}>
        <h3 className={styles.outcomeHeading}>Outcome</h3>
        <div className={styles.outcomeGrid}>
          <div><span className={styles.outcomeNumber}>{verified.length}</span><span className={styles.outcomeLabel}>verified</span></div>
          <div><span className={styles.outcomeNumber}>{incorrect.length}</span><span className={styles.outcomeLabel}>incorrect</span></div>
          <div><span className={styles.outcomeNumber}>{partial.length}</span><span className={styles.outcomeLabel}>partial</span></div>
          <div><span className={styles.outcomeNumber}>{unanswered.length}</span><span className={styles.outcomeLabel}>unanswered</span></div>
          <div><span className={styles.outcomeNumber}>{unverified.length}</span><span className={styles.outcomeLabel}>unverified</span></div>
        </div>
      </div>

      <div className={styles.separatedCards}>
        <div className={styles.separatedCard}>
          <strong>Unanswered</strong>
          {unanswered.length === 0 ? (
            <span className="muted">No unanswered questions.</span>
          ) : (
            <span>{unanswered.length} question{unanswered.length === 1 ? '' : 's'} — question{unanswered.length === 1 ? '' : 's'} {unanswered.map((i) => itemNumber(result, i.item_id)).join(', ')}.</span>
          )}
        </div>
        <div className={styles.separatedCard}>
          <strong>Unverified</strong>
          {unverified.length === 0 ? (
            <span className="muted">No unverified answers — nothing in the sitting was unverifiable.</span>
          ) : (
            <span>{unverified.length} question{unverified.length === 1 ? '' : 's'} — question{unverified.length === 1 ? '' : 's'} {unverified.map((i) => itemNumber(result, i.item_id)).join(', ')} ({score.unverified_marks === '1' ? '1 mark' : `${score.unverified_marks} marks`} not counted).</span>
          )}
        </div>
      </div>

      <div className={styles.resultPerItem}>
        <h3 className={styles.outcomeHeading}>Per question</h3>
        <ol className={styles.perItemList}>
          {score.items.map((item, index) => (
            <li key={item.item_id} className={styles.perItemRow}>
              <span className={styles.perItemNum}>Q{index + 1}</span>
              <span className={styles[`status-${item.status}`]}>{item.status}</span>
              <span className={styles.perItemMarks}>{item.awarded_marks}/{item.available_marks}</span>
            </li>
          ))}
        </ol>
      </div>

      <p className={styles.resultLede}>
        Marks are the exact server results — unverified marks are not counted and nothing here counts as mastery.
      </p>

      <div className={styles.actions}>
        <a className={`btn btn-ghost ${styles.btnLarge}`} href="/">Back to Today</a>
        <button type="button" className={`btn btn-primary ${styles.btnLarge}`} onClick={onBackToLanding}>Back to timed practice</button>
      </div>
    </section>
  );
}

function itemNumber(result: ResultResponse, itemId: string): string {
  const idx = result.score.items.findIndex((i) => i.item_id === itemId);
  return idx >= 0 ? String(idx + 1) : itemId;
}
