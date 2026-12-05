import { create } from 'zustand';
import { isSkippedError, readQueryError } from '../utils/dataSourceRunDetails';

type CallResult = 'ok' | 'error' | 'aborted';

export interface QueryRows {
  query: string;
  rows: number;
  error?: string;
  skipped?: boolean;
}

export interface DataSourceCall {
  id: string;
  startedAt: number;
  params: string | null;
  paramsCut: boolean;
  result: CallResult | 'running';
  status: number | null;
  rows: QueryRows[] | null;
  error: string | null;
  /** Of a successful run; a failed one has it in its error. */
  traceId: string | null;
}

interface DataSourceActivity {
  count: number;
  running: string[];
  lastResult: 'ok' | 'partial' | 'error' | null;
  lastCallId: string | null;
  /** Newest first. */
  recent: DataSourceCall[];
}

interface DataSourceActivityState {
  byId: Record<string, DataSourceActivity>;
  startCall: (dataSourceId: string, callId: string, params: string | null, paramsCut?: boolean) => void;
  endCall: (dataSourceId: string, callId: string, result: CallResult, status?: number | null) => void;
  addDetails: (dataSourceId: string, callId: string, details: Partial<Pick<DataSourceCall, 'rows' | 'error' | 'traceId'>>) => void;
  clearRunning: () => void;
  reset: () => void;
}

export const MAX_RECENT_CALLS = 20;

const IDLE: DataSourceActivity = { count: 0, running: [], lastResult: null, lastCallId: null, recent: [] };

export const useDataSourceActivityStore = create<DataSourceActivityState>((set) => ({
  byId: {},

  startCall(dataSourceId, callId, params, paramsCut = false) {
    set((state) => {
      const activity = state.byId[dataSourceId] ?? IDLE;
      const call: DataSourceCall = {
        id: callId, startedAt: Date.now(), params, paramsCut, result: 'running', status: null, rows: null, error: null,
        traceId: null,
      };
      return {
        byId: {
          ...state.byId,
          [dataSourceId]: {
            ...activity,
            count: activity.count + 1,
            running: [...activity.running, callId],
            recent: [call, ...activity.recent].slice(0, MAX_RECENT_CALLS),
          },
        },
      };
    });
  },

  endCall(dataSourceId, callId, result, status = null) {
    set((state) => {
      const activity = state.byId[dataSourceId];
      if (!activity?.running.includes(callId)) return state;
      return {
        byId: {
          ...state.byId,
          [dataSourceId]: {
            ...activity,
            running: activity.running.filter((id) => id !== callId),
            // A cancelled call says nothing about whether the data source works.
            ...(result !== 'aborted' && { lastResult: result, lastCallId: callId }),
            recent: activity.recent.map((call) => (call.id === callId ? { ...call, result, status } : call)),
          },
        },
      };
    });
  },

  addDetails(dataSourceId, callId, details) {
    set((state) => {
      const activity = state.byId[dataSourceId];
      if (!activity?.recent.some((call) => call.id === callId)) return state;
      const recent = activity.recent.map((call) => (call.id === callId ? { ...call, ...details } : call));
      const partial = callId === activity.lastCallId && details.rows?.some((q) => q.error !== undefined);
      const lastResult = partial ? 'partial' : activity.lastResult;
      return { byId: { ...state.byId, [dataSourceId]: { ...activity, lastResult, recent } } };
    });
  },

  clearRunning() {
    set((state) => ({
      byId: Object.fromEntries(
        Object.entries(state.byId).map(([id, activity]) => [
          id,
          {
            ...activity,
            running: [],
            recent: activity.recent.map((call): DataSourceCall =>
              call.result === 'running' ? { ...call, result: 'aborted' } : call,
            ),
          },
        ]),
      ),
    }));
  },

  reset() {
    set({ byId: {} });
  },
}));

const RESULTS: ReadonlySet<unknown> = new Set<CallResult>(['ok', 'error', 'aborted']);

const isQueryRows = (value: unknown): value is QueryRows => {
  const { query, rows, error } = (value ?? {}) as Partial<QueryRows>;
  return typeof query === 'string' && typeof rows === 'number' && (error === undefined || typeof error === 'string');
};

export function handleDataSourceMessage(data: Record<string, unknown>): boolean {
  const store = useDataSourceActivityStore.getState();
  if (data.type === 'data-source-reset') {
    store.reset();
    return true;
  }
  if (data.type !== 'data-source-call') return false;
  const { dataSourceId, callId, phase, params, paramsCut, result, status, rows, error, traceId } = data;
  if (typeof dataSourceId !== 'string' || typeof callId !== 'string') return true;
  if (phase === 'start') {
    store.startCall(dataSourceId, callId, typeof params === 'string' ? params : null, paramsCut === true);
  } else if (phase === 'end' && RESULTS.has(result)) {
    store.endCall(dataSourceId, callId, result as CallResult, typeof status === 'number' ? status : null);
  } else if (phase === 'details' && Array.isArray(rows) && rows.every(isQueryRows)) {
    store.addDetails(dataSourceId, callId, {
      traceId: typeof traceId === 'string' ? traceId : null,
      rows: rows.map(({ query, rows: count, error: queryError }) => ({
        query,
        rows: count,
        ...(queryError !== undefined && { error: queryError, skipped: isSkippedError(readQueryError(queryError)) }),
      })),
    });
  } else if (phase === 'details' && typeof error === 'string') {
    store.addDetails(dataSourceId, callId, { error });
  }
  return true;
}
