import { MockPackage, buildMetadata } from '../package-base.js';

const data = {
  open_orders: [{ order_id: 1001, status: 'Open' }],
  returns: [{ order_id: 998, reason: 'Damaged' }],
  forecast: [{ month: '2026-12', amount: 125000 }],
  revenue_by_region: [{ region: 'North', amount: 84000 }],
};

// A placeholder shape for a failed query, returned in place of its rows.
function queryError(error: string, message: string, userFriendlyError: string, frames: number) {
  const trace = Array.from(
    { length: frames },
    (_, i) => `    at QueryExecutor.step${i} (/srv/flapi/execution/pipeline/query-executor.js:${120 + i}:17)`,
  );
  return { error, message, userFriendlyError, stack: [`${error}: ${message}`, ...trace].join('\n') };
}

export default new MockPackage({
  metadata: buildMetadata(28, 'Partial Failure', data, {
    description: 'Some queries return results, one is empty and two fail with a stack trace.',
  }),
  getResults() {
    return {
      ...data,
      returns: [],
      forecast: queryError(
        'QueryTimeoutError',
        'Query exceeded the 30000ms timeout while waiting for the warehouse',
        'The forecast took too long to load. Try a shorter date range.',
        40,
      ),
      revenue_by_region: queryError(
        'SqlCompilationError',
        "invalid identifier 'REGION_NAME'",
        "The revenue query refers to a column that doesn't exist.",
        12,
      ),
    };
  },
});
