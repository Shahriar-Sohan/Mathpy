// Typed same-origin client for the scholarship deadline endpoints that will
// be mounted at /api/scholarships/deadlines.
//
// These helpers only transport caller-supplied values. They make no
// availability, eligibility or award-selection decision, and they never
// parse, normalize or convert deadline text: an ISO date or instant is kept
// exactly as supplied, including an instant's UTC offset.

import { apiFetch } from './api';

export type ScholarshipDeadlinePrecision = 'unknown' | 'date' | 'instant';

export interface ScholarshipDeadlineSource {
  reference: string;
  version: string;
}

/** One stored deadline record, exactly as returned by the deadline store. */
export interface ScholarshipDeadlineRecord {
  award_id: string;
  display_name: string;
  precision: ScholarshipDeadlinePrecision;
  /**
   * Original ISO text, preserved verbatim: a plain `YYYY-MM-DD` date for
   * `date`, an offset-aware `YYYY-MM-DDTHH:MM:SS+HH:MM` instant for
   * `instant`, or `null` for `unknown`.
   */
  iso_value: string | null;
  source: ScholarshipDeadlineSource | null;
  /** Server-owned stored payload version. */
  payload_version: number;
}

/** One bounded, ascending `award_id` page. */
export interface ScholarshipDeadlinePage {
  items: ScholarshipDeadlineRecord[];
  /** Last returned `award_id` when another page exists, otherwise `null`. */
  next_after_award_id: string | null;
}

export interface ListScholarshipDeadlinesParams {
  /** Page size in 1..50; omitted leaves the server default of 20. */
  limit?: number;
  /** The previous page's last `award_id` (keyset cursor). */
  afterAwardId?: string;
}

/**
 * A deadline to save. The `precision` discriminant decides which fields are
 * valid: `unknown` carries no ISO value, while `date` and `instant` require
 * the original ISO string and a source reference. `unknown` may omit the
 * source or pass `null`.
 */
export type SaveScholarshipDeadlineInput =
  | {
      award_id: string;
      display_name: string;
      precision: 'unknown';
      iso_value?: never;
      source?: ScholarshipDeadlineSource | null;
    }
  | {
      award_id: string;
      display_name: string;
      precision: 'date';
      /** Original canonical plain ISO date, e.g. `2026-04-30`. */
      iso_value: string;
      source: ScholarshipDeadlineSource;
    }
  | {
      award_id: string;
      display_name: string;
      precision: 'instant';
      /**
       * Original canonical offset-aware ISO datetime, e.g.
       * `2026-04-30T17:00:00+05:30`; the offset is preserved.
       */
      iso_value: string;
      source: ScholarshipDeadlineSource;
    };

/** Result envelope returned by the shared `apiFetch` helper. */
export interface ScholarshipDeadlineResult<T> {
  ok: boolean;
  status: number;
  data: T | null;
  error: string | null;
}

const SCHOLARSHIP_DEADLINES_PATH = '/api/scholarships/deadlines';

/** Fetch one bounded page of stored scholarship deadlines. */
export async function listScholarshipDeadlines(
  params: ListScholarshipDeadlinesParams = {},
): Promise<ScholarshipDeadlineResult<ScholarshipDeadlinePage>> {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set('limit', String(params.limit));
  if (params.afterAwardId !== undefined) query.set('after_award_id', params.afterAwardId);
  const search = query.toString();
  return apiFetch<ScholarshipDeadlinePage>(
    search ? `${SCHOLARSHIP_DEADLINES_PATH}?${search}` : SCHOLARSHIP_DEADLINES_PATH,
  );
}

/** Save one scholarship deadline record with a JSON POST body. */
export async function saveScholarshipDeadline(
  input: SaveScholarshipDeadlineInput,
): Promise<ScholarshipDeadlineResult<ScholarshipDeadlineRecord>> {
  return apiFetch<ScholarshipDeadlineRecord>(SCHOLARSHIP_DEADLINES_PATH, {
    method: 'POST',
    body: JSON.stringify(input),
  });
}
