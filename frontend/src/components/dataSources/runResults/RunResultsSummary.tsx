import { useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronRight } from 'lucide-react';
import type { QueryRows } from '../../../stores/dataSourceActivity';
import { queryStatus } from '../../../utils/dataSourceRunDetails';
import { QueryList } from './QueryList';
import { TraceLink } from './TraceLink';

interface RunResultsSummaryProps {
  dataSourceId: string;
  callId: string;
  startedAt: string;
  traceId: string | null;
  queries: QueryRows[];
  onExplore: () => void;
}

export function RunResultsSummary({ dataSourceId, callId, startedAt, traceId, queries, onExplore }: RunResultsSummaryProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const hasErrors = queries.some((q) => q.error !== undefined);
  const failedCount = queries.filter((q) => queryStatus(q) === 'failed').length;
  const skippedCount = queries.filter((q) => queryStatus(q) === 'skipped').length;
  const emptyCount = queries.filter((q) => queryStatus(q) === 'empty').length;
  const id = `run-results-${callId.replace(/[^\w-]/g, '_')}`;

  if (queries.length === 0) return <div className="text-muted-foreground">{t('dataSources.results.none')}</div>;

  const summary = (
    <button
      {...(hasErrors
        ? { onClick: onExplore, 'aria-haspopup': 'dialog' as const }
        : { popoverTarget: id, style: { anchorName: `--${id}` } as CSSProperties })}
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

  if (hasErrors) return summary;

  return (
    <>
      {summary}
      <div
        id={id}
        popover="auto"
        onToggle={(e) => setOpen((e as unknown as ToggleEvent).newState === 'open')}
        style={{ positionAnchor: `--${id}` } as CSSProperties}
        role="dialog"
        aria-label={t('dataSources.results.title', { time: startedAt })}
        className="anchored-menu w-96 max-w-[90vw] rounded-lg border border-border bg-popover text-[12px] text-foreground shadow-[var(--shadow-lg)]"
      >
        {open && (
          <div className="flex max-h-[min(22rem,60vh)] flex-col">
            <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border px-3 py-1.5">
              <h4 className="font-medium">{t('dataSources.results.title', { time: startedAt })}</h4>
              <TraceLink dataSourceId={dataSourceId} traceId={traceId} />
            </div>
            <QueryList queries={queries} inPopover />
          </div>
        )}
      </div>
    </>
  );
}
