import type { QueryRows } from '../stores/dataSourceActivity';

const text = (value: unknown) => (typeof value === 'string' && value.trim() ? value : null);

/** The error as fields to explore, or null when it's plain text. */
export function errorFields(error: string): Record<string, unknown> | null {
  try {
    const body: unknown = JSON.parse(error);
    return typeof body === 'object' && body !== null && !Array.isArray(body) ? (body as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/** The fields that say what went wrong come first. */
const LEADING_FIELDS = ['userFriendlyError', 'message', 'error'];

export function orderedFields(fields: object): [string, unknown][] {
  const rank = (name: string) => LEADING_FIELDS.indexOf(name) + 1 || LEADING_FIELDS.length + 1;
  return Object.entries(fields).sort(([a], [b]) => rank(a) - rank(b));
}

/** The code and message that sum up an error: from its fields if it has them, else the text itself. */
export function describeError(error: string): { code: string | null; message: string } {
  const body = errorFields(error);
  if (body) {
    const summary = text(body.userFriendlyError) ?? text(body.message);
    if (summary) return { code: text(body.error), message: summary };
    for (const part of [body?.error, body?.detail]) {
      if (text(part)) return { code: null, message: part as string };
      const { code, message } = (part ?? {}) as { code?: unknown; message?: unknown };
      if (text(message)) return { code: text(code), message: message as string };
    }
  }
  return { code: null, message: error.trim() };
}

export const queryStatus = (query: QueryRows) =>
  query.error !== undefined ? 'failed' : query.rows === 0 ? 'empty' : 'returned';

/** Failed and then empty queries first, since they're the likely problem; otherwise in the response's order. */
export function problemsFirst(queries: QueryRows[]): QueryRows[] {
  return ['failed', 'empty', 'returned'].flatMap((status) => queries.filter((q) => queryStatus(q) === status));
}
