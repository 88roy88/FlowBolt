import { MockPackage, buildMetadata } from '../package-base.js';

const data = {
  open_orders: [{ order_id: 1001, status: 'Open' }],
  returns: [{ order_id: 998, reason: 'Damaged' }],
  forecast: [{ month: '2026-12', amount: 125000 }],
  revenue_by_region: [{ region: 'North', amount: 84000 }],
};

// What FLAPI returns in place of a failed query's rows.
function queryError(name: string, errorType: string, message: string, friendlyMessage: string, frames: number) {
  const trace = Array.from(
    { length: frames },
    (_, i) => `   at QueryExecutor.Step${i}() in /src/Execution/QueryExecutor.cs:line ${120 + i}`,
  );
  return {
    errorType,
    message,
    errorEnrichment: {
      displayName: name,
      uniqueName: `query-${name}-28`,
      error: message,
      userFriendlyError: {
        ExceptionString: frames ? [`${errorType}: ${message}`, ...trace].join('\n') : '',
        OriginalError: message,
        FriendlyErrorMessage: friendlyMessage,
        QueryUniqueName: `query-${name}-28`,
      },
    },
  };
}

export default new MockPackage({
  metadata: buildMetadata(28, 'Partial Failure', data, {
    description: 'Some queries return results, one is empty, one fails and one is skipped.',
  }),
  getResults() {
    return {
      ...data,
      returns: [],
      forecast: queryError(
        'forecast',
        'QueryExecutionError',
        'Query exceeded the 30000ms timeout while waiting for the warehouse',
        'The forecast took too long to load. Try a shorter date range.',
        40,
      ),
      // No friendly message or exception, as not every error has them.
      revenue_by_region: queryError('revenue_by_region', 'MissedQueryError', 'A query it depends on failed', '', 0),
    };
  },
});
