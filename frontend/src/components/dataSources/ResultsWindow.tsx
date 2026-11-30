import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { QueryRows } from '../../stores/dataSourceActivity';
import { problemsFirst } from '../../utils/dataSourceRunDetails';
import { cn } from '@/lib/utils';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '../ui/dialog';
import { ErrorDetails } from './ErrorDetails';
import { QueryList } from './QueryList';

/** A run with something to explore: failed queries, or the error that failed the whole run. */
export type OpenedRun = { startedAt: string } & ({ queries: QueryRows[] } | { error: string });

function QueryResults({ queries }: { queries: QueryRows[] }) {
  const [selected, setSelected] = useState(() => problemsFirst(queries)[0].query);
  const error = queries.find((q) => q.query === selected)!.error!;

  return (
    <>
      <div className="flex w-80 max-w-[40%] shrink-0 flex-col border-e border-border">
        <QueryList queries={queries} selected={selected} onSelect={setSelected} />
      </div>
      {/* Keyed, so each error opens on its fields, scrolled to the top. */}
      <ErrorDetails key={selected} name={selected} error={error} />
    </>
  );
}

export function ResultsWindow({ run, onClose }: { run: OpenedRun; onClose: () => void }) {
  const { t } = useTranslation();
  const title = t('error' in run ? 'dataSources.results.errorTitle' : 'dataSources.results.title', {
    time: run.startedAt,
  });

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent
        aria-label={title}
        data-testid="data-source-error-window"
        className={cn(
          'flex max-w-[92vw] flex-col overflow-hidden p-0 text-start text-[12px]',
          // A run's own error is often just a few fields, so its window is only as tall as it needs to be.
          'error' in run ? 'w-[760px]' : 'h-[80vh] w-[1040px]',
        )}
      >
        <DialogClose onClose={onClose} />
        <DialogTitle className="shrink-0 border-b border-border px-4 py-3 pe-12 text-sm">{title}</DialogTitle>
        <div className="flex min-h-0 flex-1">
          {'queries' in run ? <QueryResults queries={run.queries} /> : <ErrorDetails name={null} error={run.error} />}
        </div>
      </DialogContent>
    </Dialog>
  );
}
