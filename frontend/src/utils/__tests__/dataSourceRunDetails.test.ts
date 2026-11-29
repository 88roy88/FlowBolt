import { describe, it, expect } from 'vitest';
import { describeError, orderedFields, problemsFirst } from '../dataSourceRunDetails';

describe('describeError', () => {
  it.each([
    ['{"error":{"code":"coin_lost","message":"The coin rolled away"}}', 'coin_lost', 'The coin rolled away'],
    ['{"error":"Package not found"}', null, 'Package not found'],
    ['{"detail":"Upstream timed out"}', null, 'Upstream timed out'],
    ['{"detail":{"code":"bad_param","message":"Region is unknown"}}', 'bad_param', 'Region is unknown'],
    ['{"detail":[{"loc":["body"],"msg":"Field required"}]}', null, '{"detail":[{"loc":["body"],"msg":"Field required"}]}'],
    ['<h1>Bad gateway</h1>\n', null, '<h1>Bad gateway</h1>'],
    ['null', null, 'null'],
    ['{"error":"Timeout","message":"Too slow","userFriendlyError":"Try again","stack":"at x"}', 'Timeout', 'Try again'],
    ['{"error":"Timeout","message":"Too slow","stack":"at x"}', 'Timeout', 'Too slow'],
  ])('reads %s', (body, code, message) => {
    expect(describeError(body)).toEqual({ code, message });
  });
});

describe('problemsFirst', () => {
  it('moves failed and then empty queries up, otherwise keeping the order', () => {
    const queries = [
      { query: 'b', rows: 2 }, { query: 'z', rows: 0 }, { query: 'x', rows: 0, error: '{}' },
      { query: 'a', rows: 1 }, { query: 'c', rows: 0 },
    ];

    expect(problemsFirst(queries).map((q) => q.query)).toEqual(['x', 'z', 'c', 'b', 'a']);
  });
});

describe('orderedFields', () => {
  it('puts the fields that say what went wrong first and keeps all the others', () => {
    const fields = { stack: 's', error: 'e', node: 'n', message: 'm', userFriendlyError: 'u' };

    expect(orderedFields(fields).map(([name]) => name)).toEqual(['userFriendlyError', 'message', 'error', 'stack', 'node']);
  });
});
