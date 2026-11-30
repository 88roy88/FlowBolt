import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CircleSlash, CircleX, TriangleAlert } from 'lucide-react';
import type { QueryRows } from '../../stores/dataSourceActivity';
import { problemsFirst, queryErrorSummary, queryStatus, readQueryError } from '../../utils/dataSourceRunDetails';
import { cn } from '@/lib/utils';
import { Input } from '../ui/input';

/** With this few queries or fewer, they're all visible at once, so searching and filtering add nothing. */
const MAX_QUERIES_WITHOUT_SEARCH = 6;

const FILTERS = [
  { id: 'all', label: 'dataSources.results.all' },
  { id: 'failed', label: 'dataSources.results.failedOnly' },
  { id: 'skipped', label: 'dataSources.results.skippedOnly' },
  { id: 'empty', label: 'dataSources.results.emptyOnly' },
] as const;

interface QueryListProps {
  queries: QueryRows[];
  /** The failed query whose error is shown. */
  selected?: string;
  onSelect?: (query: string) => void;
  /** In the small window, which has its own background and opens ready for typing. */
  inPopover?: boolean;
}

export function QueryList({ queries, selected, onSelect, inPopover = false }: QueryListProps) {
  const { t, i18n } = useTranslation();
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<(typeof FILTERS)[number]['id']>('all');
  const matching = (id: typeof filter) => queries.filter((q) => id === 'all' || queryStatus(q) === id);
  const needle = search.trim().toLowerCase();
  const shown = problemsFirst(matching(filter)).filter((q) => q.query.toLowerCase().includes(needle));

  return (
    <>
      {queries.length > MAX_QUERIES_WITHOUT_SEARCH && (
        <div className="shrink-0 space-y-1.5 border-b border-border px-3 py-2">
          <Input
            autoFocus={inPopover}
            dir="auto"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('dataSources.results.search')}
            aria-label={t('dataSources.results.search')}
            className="h-7 text-[12px]"
          />
          <div className="flex gap-1">
            {FILTERS.filter(({ id }) => id === 'all' || id === 'empty' || matching(id).length > 0).map(({ id, label }) => (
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
      <div className="min-h-0 flex-1 overflow-auto">
        {shown.length === 0 ? (
          <p className="px-3 py-2 text-muted-foreground">{t('dataSources.results.noMatch')}</p>
        ) : (
          <table className="w-full table-fixed">
            <thead className={cn('sticky top-0 text-muted-foreground', inPopover ? 'bg-popover' : 'bg-card')}>
              <tr>
                <th className="px-3 py-1 text-start font-normal">{t('dataSources.results.query')}</th>
                <th className="w-24 px-3 py-1 text-end font-normal">{t('dataSources.results.count')}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map(({ query, rows, error, skipped }) => error !== undefined ? (
                // The whole row is clickable; the button is there for the keyboard.
                <tr
                  key={query}
                  onClick={() => onSelect?.(query)}
                  className={cn(
                    'cursor-pointer border-t border-border/50',
                    query === selected ? 'bg-primary/10' : 'hover:bg-muted/50',
                  )}
                >
                  <td className="px-3 py-1.5">
                    <button aria-current={query === selected} className="block w-full text-start" title={query}>
                      <span dir="auto" className="block truncate">{query}</span>
                      <span dir="auto" className="block truncate text-[11px] text-muted-foreground">
                        {queryErrorSummary(readQueryError(error)) ?? t('dataSources.errorUnknown')}
                      </span>
                    </button>
                  </td>
                  <td
                    className={cn(
                      'px-3 py-1.5 text-end align-top',
                      skipped ? 'text-muted-foreground' : 'font-medium text-destructive',
                    )}
                  >
                    <span className="inline-flex items-center gap-1">
                      {skipped ? <CircleSlash size={11} aria-hidden /> : <CircleX size={11} aria-hidden />}
                      {t(skipped ? 'dataSources.results.skippedRow' : 'dataSources.results.failedRow')}
                    </span>
                  </td>
                </tr>
              ) : (
                <tr key={query} className="border-t border-border/50">
                  <td className="truncate px-3 py-1.5" dir="auto" title={query}>{query}</td>
                  <td className={cn('px-3 py-1.5 text-end tabular-nums', rows === 0 && 'font-medium text-warning')}>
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
