import { describe, it, expect } from 'vitest';
import { queryErrorSummary, readQueryError, readRunError } from '../dataSourceRunDetails';

describe('readQueryError', () => {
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
