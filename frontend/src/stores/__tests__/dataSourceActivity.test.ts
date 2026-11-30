import { describe, it, expect, beforeEach } from 'vitest';
import { handleDataSourceMessage, MAX_RECENT_CALLS, useDataSourceActivityStore } from '../dataSourceActivity';

const start = (callId: string, params: string | null = null) =>
  handleDataSourceMessage({ type: 'data-source-call', phase: 'start', dataSourceId: '12', callId, params });
const end = (callId: string, result: string) =>
  handleDataSourceMessage({ type: 'data-source-call', phase: 'end', dataSourceId: '12', callId, result });
const activity = () => useDataSourceActivityStore.getState().byId['12'];

describe('data source activity', () => {
  beforeEach(() => useDataSourceActivityStore.getState().reset());

  it('stays running until every overlapping call ends', () => {
    start('a', '{"cube":{}}');
    start('b');
    end('a', 'error');

    expect(activity()).toMatchObject({ count: 2, running: ['b'], lastResult: 'error' });
    expect(activity().recent.map((c) => [c.id, c.result, c.params])).toEqual([
      ['b', 'running', null],
      ['a', 'error', '{"cube":{}}'],
    ]);
  });

  it('keeps only the newest calls while counting all of them', () => {
    for (let i = 0; i <= MAX_RECENT_CALLS; i++) start(`call-${i}`);

    expect(activity().count).toBe(MAX_RECENT_CALLS + 1);
    expect(activity().recent).toHaveLength(MAX_RECENT_CALLS);
    expect(activity().recent[0].id).toBe(`call-${MAX_RECENT_CALLS}`);
  });

  it('remembers that a body arrived cut short', () => {
    handleDataSourceMessage({
      type: 'data-source-call', phase: 'start', dataSourceId: '12', callId: 'a', params: '{…', paramsCut: true,
    });
    start('b', '{}');

    expect(activity().recent.map((c) => c.paramsCut)).toEqual([false, true]);
  });

  it('adds what came back to its run, keeping only query names and row counts', () => {
    start('a');
    handleDataSourceMessage({ type: 'data-source-call', phase: 'end', dataSourceId: '12', callId: 'a', result: 'ok', status: 200 });
    handleDataSourceMessage({
      type: 'data-source-call', phase: 'details', dataSourceId: '12', callId: 'a',
      rows: [
        { query: 'Sales', rows: 2, data: ['secret'] },
        { query: 'Users', rows: 0, error: '{"errorType":"MissedQueryError"}' },
        { query: 'Orders', rows: 0, error: '{}' },
      ],
    });

    expect(activity().recent[0]).toMatchObject({ status: 200, error: null });
    expect(activity().recent[0].rows).toStrictEqual([
      { query: 'Sales', rows: 2 },
      { query: 'Users', rows: 0, error: '{"errorType":"MissedQueryError"}', skipped: true },
      { query: 'Orders', rows: 0, error: '{}', skipped: false },
    ]);
  });

  it('ignores details that are malformed or belong to no run', () => {
    start('a');
    const details = { type: 'data-source-call', phase: 'details', dataSourceId: '12', callId: 'a' };
    handleDataSourceMessage({ ...details, rows: [{ query: 'Sales', rows: '2' }] });
    handleDataSourceMessage({ ...details, rows: [null] });
    handleDataSourceMessage({ ...details, rows: [{ query: 'Sales', rows: 0, error: { stack: 'x' } }] });
    handleDataSourceMessage({ ...details, callId: 'gone', error: 'boom' });

    expect(activity().recent).toHaveLength(1);
    expect(activity().recent[0]).toMatchObject({ rows: null, error: null });
  });

  it('marks a successful call with a failed query as partial, unless a later call has ended since', () => {
    const failedQuery = (callId: string) =>
      handleDataSourceMessage({
        type: 'data-source-call', phase: 'details', dataSourceId: '12', callId,
        rows: [{ query: 'Sales', rows: 0, error: '{}' }],
      });
    start('a');
    end('a', 'ok');
    failedQuery('a');
    expect(activity().lastResult).toBe('partial');

    start('b');
    start('c');
    end('b', 'ok');
    end('c', 'ok');
    failedQuery('b');
    expect(activity().lastResult).toBe('ok');
  });

  it('keeps the previous result when a call is cancelled', () => {
    start('a');
    end('a', 'ok');
    start('b');
    end('b', 'aborted');

    expect(activity()).toMatchObject({ running: [], lastResult: 'ok' });
  });

  it('stops waiting for calls once the preview is gone', () => {
    start('a');
    useDataSourceActivityStore.getState().clearRunning();
    end('a', 'ok');

    expect(activity()).toMatchObject({ count: 1, running: [], lastResult: null });
    expect(activity().recent[0].result).toBe('aborted');
  });

  it('starts over when the preview loads a new document', () => {
    start('a');
    expect(handleDataSourceMessage({ type: 'data-source-reset' })).toBe(true);
    end('a', 'ok');

    expect(useDataSourceActivityStore.getState().byId).toEqual({});
  });

  it('leaves other toolbar messages to the bridge', () => {
    expect(handleDataSourceMessage({ type: 'hello' })).toBe(false);
  });
});
