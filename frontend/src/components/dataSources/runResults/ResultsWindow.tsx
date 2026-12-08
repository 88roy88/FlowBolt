import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { QueryRows } from '../../../stores/dataSourceActivity';
import { problemsFirst } from '../../../utils/dataSourceRunDetails';
import { cn } from '@/lib/utils';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '../../ui/dialog';
import { ErrorDetails } from './ErrorDetails';
import { QueryList } from './QueryList';
import { TraceLink } from './TraceLink';

export type OpenedRun = { dataSourceId: string; startedAt: string; traceId: string | null } &
  ({ queries: QueryRows[] } | { error: string });

function QueryResults({ queries }: { queries: QueryRows[] }) {
  const [selected, setSelected] = useState(() => problemsFirst(queries).find((q) => q.error !== undefined)?.query);
  const error = queries.find((q) => q.query === selected)?.error;

  if (error === undefined) {
    return (
      <div className="flex min-w-0 flex-1 flex-col">
        <QueryList queries={queries} />
      </div>
    );
  }

  return (
    <>
      <div className="flex w-80 max-w-[40%] shrink-0 flex-col border-e border-border">
        <QueryList queries={queries} selected={selected} onSelect={setSelected} />
      </div>
      <ErrorDetails key={selected} name={selected!} error={error} />
    </>
  );
}

export function ResultsWindow({ run, onClose }: { run: OpenedRun; onClose: () => void }) {
  const { t } = useTranslation();
  const title = t('error' in run ? 'dataSources.results.errorTitle' : 'dataSources.results.title', {
    time: run.startedAt,
  });
  const hasQueryErrors = 'queries' in run && run.queries.some((q) => q.error !== undefined);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent
        aria-label={title}
        data-testid="data-source-results-window"
        className={cn(
          'flex max-w-[92vw] flex-col overflow-hidden p-0 text-start text-[12px]',
          'error' in run ? 'w-[760px]' : hasQueryErrors ? 'h-[80vh] w-[1040px]' : 'w-[480px]',
        )}
      >
        <DialogClose onClose={onClose} />
        <div className="flex shrink-0 items-center gap-3 border-b border-border px-4 py-3 pe-12">
          <DialogTitle className="pe-0 text-sm">{title}</DialogTitle>
          <TraceLink dataSourceId={run.dataSourceId} traceId={run.traceId} />
        </div>
        <div className="flex min-h-0 flex-1">
          {'queries' in run ? <QueryResults queries={run.queries} /> : <ErrorDetails name={null} error={run.error} />}
        </div>
      </DialogContent>
    </Dialog>
  );
}
