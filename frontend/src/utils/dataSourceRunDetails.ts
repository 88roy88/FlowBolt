import type { QueryRows } from '../stores/dataSourceActivity';

// Errors are read leniently: any field may be missing, null, empty or of another type, and is then just left out.

type Json = Record<string, unknown>;

const object = (value: unknown): Json =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Json) : {};

/** The first of the values that is a string with something in it. */
const text = (...values: unknown[]) =>
  values.find((value): value is string => typeof value === 'string' && value.trim() !== '') ?? null;

function parseJson(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return undefined;
  }
}

export interface QueryError {
  type: string | null;
  message: string | null;
  friendlyMessage: string | null;
  exception: string | null;
}

function toQueryError(value: unknown): QueryError {
  const error = object(value);
  const enrichment = object(error.errorEnrichment);
  const friendly = object(enrichment.userFriendlyError);
  return {
    type: text(error.errorType),
    message: text(error.message, enrichment.error),
    friendlyMessage: text(friendly.FriendlyErrorMessage),
    exception: text(friendly.ExceptionString),
  };
}

export const readQueryError = (raw: string): QueryError => toQueryError(parseJson(raw));

export const queryErrorSummary = (error: QueryError) => error.friendlyMessage ?? error.message ?? error.type;

export type RunErrorKind =
  | 'blacklisted'
  | 'unauthorized'
  | 'forbidden'
  | 'rateLimited'
  | 'quickParameters'
  | 'parameters'
  | 'load'
  | 'timeout';

const STATUS_KINDS: Partial<Record<number, RunErrorKind>> = {
  401: 'unauthorized',
  403: 'forbidden',
  429: 'rateLimited',
};

function runErrorKind(body: Json, status: number | null): RunErrorKind | null {
  const enrichment = object(body.errorEnrichment);
  const message = (text(body.message) ?? '').toLowerCase();
  const detail = (text(enrichment.error) ?? '').toLowerCase();
  // First, as being blacklisted may also come with one of the statuses below.
  if (message.includes('blacklisted')) return 'blacklisted';
  const byStatus = status === null ? undefined : STATUS_KINDS[status];
  if (byStatus) return byStatus;
  if (detail.includes('invalid quick parameters')) return 'quickParameters';
  if (detail.includes('invalid parameters')) return 'parameters';
  if (enrichment.loadingErrors || detail.includes('old queries') || message.includes('failed to load')) return 'load';
  if (message.includes('time limit')) return 'timeout';
  return null;
}

export interface RunErrorInfo {
  kind: RunErrorKind | null;
  /** The status in the error itself, else the response's: our backend reports most FLAPI failures as 502. */
  status: number | null;
  type: string | null;
  message: string | null;
  /** `errorEnrichment.error`, when it says more than the message does. */
  details: string | null;
  exception: string | null;
  traceId: string | null;
  queries: { name: string | null; error: QueryError }[];
}

/** Reads a whole run's failure: FLAPI's error body, our backend's `{ detail }`, or plain text. */
export function readRunError(raw: string, responseStatus: number | null = null): RunErrorInfo {
  const parsed = parseJson(raw);
  const body = object(parsed);
  const enrichment = object(body.errorEnrichment);
  const nested = object(body.error);
  const detail = object(body.detail);
  const status = typeof body.status === 'number' ? body.status : responseStatus;
  const message =
    parsed === undefined
      ? text(raw.trim())
      : text(body.message, nested.message, detail.message, enrichment.error, body.error, body.detail);
  const queries = Array.isArray(enrichment.queriesErrors) ? enrichment.queriesErrors : [];

  return {
    kind: runErrorKind(body, status),
    status,
    type: text(body.errorType, nested.code, detail.code),
    message,
    details: text(enrichment.error) === message ? null : text(enrichment.error),
    exception: text(enrichment.ExceptionMessage),
    traceId: text(body.traceId),
    queries: queries.map((query) => {
      const info = object(object(query).errorEnrichment);
      const name = text(info.displayName, info.uniqueName, object(info.userFriendlyError).QueryUniqueName);
      return { name, error: toQueryError(query) };
    }),
  };
}

/** A query that never ran, because one before it failed. It comes with an error object, like a failed one. */
export const isSkippedError = (error: QueryError) => error.type === 'MissedQueryError';

export function queryStatus(query: QueryRows) {
  if (query.skipped) return 'skipped';
  if (query.error !== undefined) return 'failed';
  return query.rows === 0 ? 'empty' : 'returned';
}

/** The likely problems first: failed, then skipped, then empty queries. Otherwise in the response's order. */
export function problemsFirst(queries: QueryRows[]): QueryRows[] {
  return ['failed', 'skipped', 'empty', 'returned'].flatMap((status) => queries.filter((q) => queryStatus(q) === status));
}
