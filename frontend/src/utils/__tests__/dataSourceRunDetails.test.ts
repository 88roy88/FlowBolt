import { describe, it, expect } from 'vitest';
import { problemsFirst, queryErrorSummary, readQueryError, readRunError } from '../dataSourceRunDetails';

describe('readQueryError', () => {
  it('reads the fields that are shown', () => {
    const error = {
      errorType: 'QueryExecutionError',
      message: 'Too slow',
      errorEnrichment: { error: 'Too slow', userFriendlyError: { FriendlyErrorMessage: 'Try again', ExceptionString: 'at x' } },
    };

    expect(readQueryError(JSON.stringify(error))).toEqual({
      type: 'QueryExecutionError', message: 'Too slow', friendlyMessage: 'Try again', exception: 'at x',
    });
  });

  it.each([
    '{}',
    'null',
    'not json',
    '{"errorType":null,"message":"","errorEnrichment":null}',
    '{"errorType":5,"message":{},"errorEnrichment":{"error":"  ","userFriendlyError":"text"}}',
    '{"errorEnrichment":{"userFriendlyError":{"FriendlyErrorMessage":null,"ExceptionString":""}}}',
  ])('leaves out what it cannot read in %s', (raw) => {
    const error = readQueryError(raw);

    expect(error).toEqual({ type: null, message: null, friendlyMessage: null, exception: null });
    expect(queryErrorSummary(error)).toBeNull();
  });

  it('falls back to the enrichment error for a missing message', () => {
    expect(readQueryError('{"message":"","errorEnrichment":{"error":"Boom"}}').message).toBe('Boom');
  });
});

describe('readRunError', () => {
  it.each([
    [{ message: 'The user is blacklisted', status: 403 }, 'blacklisted'],
    [{ status: 401 }, 'unauthorized'],
    [{ status: 403 }, 'forbidden'],
    [{ status: 429 }, 'rateLimited'],
    [{ errorEnrichment: { error: 'Invalid quick parameters: region' } }, 'quickParameters'],
    [{ errorEnrichment: { error: 'Invalid parameters: region' } }, 'parameters'],
    [{ errorEnrichment: { loadingErrors: ['x'] } }, 'load'],
    [{ errorEnrichment: { error: 'Old Queries' } }, 'load'],
    [{ message: 'Failed to load package' }, 'load'],
    [{ message: 'Exceeded the time limit' }, 'timeout'],
    [{ message: 'Something else', errorEnrichment: { loadingErrors: null } }, null],
  ])('names the kind of %o', (body, kind) => {
    expect(readRunError(JSON.stringify(body)).kind).toBe(kind);
  });

  it("prefers the status in the error over the response's", () => {
    expect(readRunError('{"status":429}', 502)).toMatchObject({ status: 429, kind: 'rateLimited' });
    expect(readRunError('{"status":null}', 502).status).toBe(502);
  });

  it('reads the query errors, whatever they are missing', () => {
    const body = {
      traceId: 't-1', errorType: 'PackageError', failureCauser: 'Query', message: 'Failed',
      errorEnrichment: {
        error: 'Failed', ExceptionMessage: 'at y',
        queriesErrors: [{ message: 'Boom', errorEnrichment: { displayName: 'Orders' } }, null],
      },
    };
    const info = readRunError(JSON.stringify(body));

    expect(info).toMatchObject({ traceId: 't-1', details: null, exception: 'at y' });
    expect(info.queries.map((q) => [q.name, q.error.message])).toEqual([['Orders', 'Boom'], [null, null]]);
  });

  it.each([
    ['{"error":{"code":"coin_lost","message":"The coin rolled away"}}', 'coin_lost', 'The coin rolled away'],
    ['{"detail":"Upstream timed out"}', null, 'Upstream timed out'],
    ['{"detail":{"code":"bad_param","message":"Region is unknown"}}', 'bad_param', 'Region is unknown'],
    ['<h1>Bad gateway</h1>\n', null, '<h1>Bad gateway</h1>'],
    ['{"detail":[{"msg":"Field required"}]}', null, null],
    ['null', null, null],
  ])('also reads %s', (raw, type, message) => {
    expect(readRunError(raw)).toMatchObject({ type, message, queries: [] });
  });
});

describe('problemsFirst', () => {
  it('moves failed, then skipped, then empty queries up, otherwise keeping the order', () => {
    const queries = [
      { query: 'b', rows: 2 }, { query: 'z', rows: 0 }, { query: 's', rows: 0, error: '{}', skipped: true },
      { query: 'x', rows: 0, error: '{}' },
      { query: 'a', rows: 1 }, { query: 'c', rows: 0 },
    ];

    expect(problemsFirst(queries).map((q) => q.query)).toEqual(['x', 's', 'z', 'c', 'b', 'a']);
  });
});
