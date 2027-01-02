import { useTranslation } from 'react-i18next';
import { ChevronRight } from 'lucide-react';
import type { QueryRows } from '../../../stores/dataSourceActivity';
import { queryStatus } from '../../../utils/dataSourceRunDetails';

interface RunResultsSummaryProps {
  queries: QueryRows[];
  onOpen: () => void;
}

export function RunResultsSummary({ queries, onOpen }: RunResultsSummaryProps) {
  const { t } = useTranslation();
  const hasErrors = queries.some((q) => q.error !== undefined);
  const failedCount = queries.filter((q) => queryStatus(q) === 'failed').length;
  const skippedCount = queries.filter((q) => queryStatus(q) === 'skipped').length;
  const emptyCount = queries.filter((q) => queryStatus(q) === 'empty').length;

  if (queries.length === 0) return <div className="text-muted-foreground">{t('dataSources.results.none')}</div>;

  return (
    <button
      onClick={onOpen}
      aria-haspopup="dialog"
      data-testid="data-source-results-summary"
      className="-mx-1 inline-flex items-center gap-1 rounded px-1 text-muted-foreground hover:bg-muted/50 hover:text-foreground"
    >
      <span>{t('dataSources.results.queries', { count: queries.length })}</span>
      {failedCount > 0 && (
        <>
          <span aria-hidden>·</span>
          <span className="font-medium text-destructive">
            {t('dataSources.results.failedCount', { count: failedCount })}
          </span>
        </>
      )}
      {skippedCount > 0 && (
        <>
          <span aria-hidden>·</span>
          <span>{t('dataSources.results.skippedCount', { count: skippedCount })}</span>
        </>
      )}
      {emptyCount > 0 && (
        <>
          <span aria-hidden>·</span>
          <span className="font-medium text-warning">
            {t('dataSources.results.emptyCount', { count: emptyCount })}
          </span>
        </>
      )}
      {!hasErrors && emptyCount === 0 && (
        <>
          <span aria-hidden>·</span>
          <span>{t('dataSources.results.allReturned', { count: queries.length })}</span>
        </>
      )}
      <ChevronRight size={11} className="rtl:rotate-180" />
    </button>
  );
}
