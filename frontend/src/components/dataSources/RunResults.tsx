import { useRef, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronRight, CircleX, TriangleAlert } from 'lucide-react';
import type { QueryRows } from '../../stores/dataSourceActivity';
import { describeError, problemsFirst, queryStatus } from '../../utils/dataSourceRunDetails';
import { cn } from '@/lib/utils';
import { Input } from '../ui/input';
import type { ExploredErrors } from './ErrorExplorer';

/** With this few queries or fewer, they're all visible at once, so searching and filtering add nothing. */
const MAX_QUERIES_WITHOUT_SEARCH = 6;

const FILTERS = [
  { id: 'all', label: 'dataSources.results.all' },
  { id: 'failed', label: 'dataSources.results.failedOnly' },
  { id: 'empty', label: 'dataSources.results.emptyOnly' },
] as const;

function ResultsTable({ queries, onExplore }: { queries: QueryRows[]; onExplore: (query: string) => void }) {
  const { t, i18n } = useTranslation();
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<(typeof FILTERS)[number]['id']>('all');
  const matching = (id: typeof filter) => queries.filter((q) => id === 'all' || queryStatus(q) === id);
  const needle = search.trim().toLowerCase();
  const shown = problemsFirst(matching(filter)).filter((q) => q.query.toLowerCase().includes(needle));

  return (
    <>
      {queries.length > MAX_QUERIES_WITHOUT_SEARCH && (
        <div className="space-y-1.5 border-b border-border px-2.5 py-2">
          <Input
            autoFocus
            dir="auto"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('dataSources.results.search')}
            aria-label={t('dataSources.results.search')}
            className="h-7 text-[12px]"
          />
          <div className="flex gap-1">
            {FILTERS.map(({ id, label }) => (
              <button
                key={id}
                onClick={() => setFilter(id)}
                disabled={id !== 'all' && matching(id).length === 0}
                aria-pressed={filter === id}
                className={cn(
                  'rounded-md px-2 py-0.5 text-[11px] disabled:opacity-40',
                  filter === id ? 'bg-primary/10 text-primary' : 'text-muted-foreground enabled:hover:bg-muted/50',
                )}
              >
                {t(label, { count: matching(id).length })}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="max-h-[min(16rem,40vh)] overflow-auto">
        {shown.length === 0 ? (
          <p className="px-3 py-2 text-muted-foreground">{t('dataSources.results.noMatch')}</p>
        ) : (
          <table className="w-full table-fixed">
            <thead className="sticky top-0 bg-popover text-muted-foreground">
              <tr>
                <th className="px-3 py-1 text-start font-normal">{t('dataSources.results.query')}</th>
                <th className="w-24 px-3 py-1 text-end font-normal">{t('dataSources.results.count')}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map(({ query, rows, error }) => error !== undefined ? (
                // The whole row is clickable; the button is there for the keyboard.
                <tr key={query} onClick={() => onExplore(query)} className="cursor-pointer border-t border-border/50 hover:bg-muted/50">
                  <td className="px-3 py-1">
                    <button className="block w-full text-start" title={query}>
                      <span dir="auto" className="block truncate">{query}</span>
                      <span dir="auto" className="block truncate text-[11px] text-muted-foreground">
                        {describeError(error).message}
                      </span>
                    </button>
                  </td>
                  <td className="px-3 py-1 text-end align-top font-medium text-destructive">
                    <span className="inline-flex items-center gap-1">
                      <CircleX size={11} aria-hidden />
                      {t('dataSources.results.failedRow')}
                      <ChevronRight size={11} aria-hidden className="rtl:rotate-180" />
                    </span>
                  </td>
                </tr>
              ) : (
                <tr key={query} className="border-t border-border/50">
                  <td className="truncate px-3 py-1" dir="auto" title={query}>{query}</td>
                  <td className={cn('px-3 py-1 text-end tabular-nums', rows === 0 && 'font-medium text-warning')}>
                    <span className="inline-flex items-center gap-1">
                      {rows === 0 && <TriangleAlert size={11} aria-hidden />}
                      {rows.toLocaleString(i18n.language)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}

interface RunResultsProps {
  callId: string;
  startedAt: string;
  queries: QueryRows[];
  onExplore: (errors: ExploredErrors['errors'], index: number) => void;
}

/** One line for a run's results, however many queries there are, opening a window that lists them. */
export function RunResults({ callId, startedAt, queries, onExplore }: RunResultsProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const popover = useRef<HTMLDivElement>(null);
  const failed = queries.filter((q) => queryStatus(q) === 'failed');
  const emptyCount = queries.filter((q) => queryStatus(q) === 'empty').length;

  const explore = (query: string) => {
    // A popover sits above everything, the dialog included.
    popover.current?.hidePopover();
    onExplore(
      failed.map((q) => ({ name: q.query, error: q.error! })),
      failed.findIndex((q) => q.query === query),
    );
  };
  const id = `run-results-${callId.replace(/[^\w-]/g, '_')}`;

  if (queries.length === 0) return <div className="text-muted-foreground">{t('dataSources.results.none')}</div>;

  return (
    <>
      <button
        popoverTarget={id}
        style={{ anchorName: `--${id}` } as CSSProperties}
        data-testid="data-source-results-summary"
        className="-mx-1 inline-flex items-center gap-1 rounded px-1 text-muted-foreground hover:bg-muted/50 hover:text-foreground"
      >
        <span>{t('dataSources.results.queries', { count: queries.length })}</span>
        {failed.length > 0 && (
          <>
            <span aria-hidden>·</span>
            <span className="font-medium text-destructive">
              {t('dataSources.results.failedCount', { count: failed.length })}
            </span>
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
        {failed.length + emptyCount === 0 && (
          <>
            <span aria-hidden>·</span>
            <span>{t('dataSources.results.allReturned', { count: queries.length })}</span>
          </>
        )}
        <ChevronRight size={11} className="rtl:rotate-180" />
      </button>
      {/* A native popover, so the short drawer doesn't clip it. */}
      <div
        id={id}
        ref={popover}
        popover="auto"
        onToggle={(e) => setOpen((e as unknown as ToggleEvent).newState === 'open')}
        style={{ positionAnchor: `--${id}` } as CSSProperties}
        role="dialog"
        aria-label={t('dataSources.results.title', { time: startedAt })}
        className="anchored-menu w-96 max-w-[90vw] rounded-lg border border-border bg-popover text-[12px] text-foreground shadow-[var(--shadow-lg)]"
      >
        {/* Only while open: 20 runs of 100 queries would be a lot of hidden rows. */}
        {open && (
          <>
            <h4 className="border-b border-border px-3 py-1.5 font-medium">
              {t('dataSources.results.title', { time: startedAt })}
            </h4>
            <ResultsTable queries={queries} onExplore={explore} />
          </>
        )}
      </div>
    </>
  );
}
