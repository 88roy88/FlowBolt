import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { isSkippedError, readQueryError, readRunError, type QueryError, type RunErrorInfo } from '../../utils/dataSourceRunDetails';
import { formatBody } from '../../utils/dataSourceParamsFormatting';
import { cn } from '@/lib/utils';
import { CopyButton } from './CopyButton';

const BLOCK_CLASS = 'rounded-md border border-border bg-background px-2.5 py-2 font-mono text-[11px] text-start';
const toggleClass = (on: boolean) =>
  cn('rounded-md px-2 py-0.5 text-[11px]', on ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted/50');

/** An exception, which is often a long stack trace. */
function ExceptionBlock({ value }: { value: string }) {
  const { t } = useTranslation();
  const label = t('dataSources.errorFields.exception');
  // A stack trace is easier to read unwrapped; one long sentence isn't.
  const [wrap, setWrap] = useState(!value.includes('\n'));

  return (
    <div>
      <div className="mb-1 flex items-center gap-2">
        <span className="text-muted-foreground">{label}</span>
        <span className="ms-auto flex items-center gap-1">
          <button onClick={() => setWrap((v) => !v)} aria-pressed={wrap} className={toggleClass(wrap)}>
            {t('dataSources.explorer.wrap')}
          </button>
          <CopyButton label={t('dataSources.explorer.copyException')} text={() => value} />
        </span>
      </div>
      <pre dir="ltr" className={cn(BLOCK_CLASS, 'max-h-[55vh] overflow-auto', wrap && 'whitespace-pre-wrap break-words')}>
        {value}
      </pre>
    </div>
  );
}

/** Leaves out whatever the error doesn't have. */
function FieldList({ fields }: { fields: [string, string | number | null][] }) {
  const { t } = useTranslation();

  return (
    <dl className="grid grid-cols-[minmax(0,max-content)_minmax(0,1fr)] gap-x-4 gap-y-1">
      {fields.map(([field, value]) => value !== null && (
        <div key={field} className="contents">
          <dt className="text-muted-foreground">{t(`dataSources.errorFields.${field}`)}</dt>
          <dd dir="auto" className="text-start whitespace-pre-wrap break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function QueryErrorSummary({ error }: { error: QueryError }) {
  return (
    <div className="space-y-3">
      {error.friendlyMessage && (
        <p dir="auto" className="text-start text-[13px] font-medium whitespace-pre-wrap break-words">
          {error.friendlyMessage}
        </p>
      )}
      <FieldList fields={[['type', error.type], ['message', error.message]]} />
      {error.exception && <ExceptionBlock value={error.exception} />}
    </div>
  );
}

function RunErrorSummary({ info }: { info: RunErrorInfo }) {
  const { t } = useTranslation();

  return (
    <div className="space-y-3">
      {info.kind && <p className="text-[13px] font-medium">{t(`dataSources.errorKinds.${info.kind}`)}</p>}
      <FieldList
        fields={[
          ['type', info.type],
          ['message', info.message],
          ['details', info.details],
          ['status', info.status],
          ['traceId', info.traceId],
        ]}
      />
      {info.exception && <ExceptionBlock value={info.exception} />}
      {info.queries.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-muted-foreground">
            {t('dataSources.errorFields.queryErrors', { count: info.queries.length })}
          </p>
          {info.queries.map((query, i) => (
            <details key={i} open={i === 0} className="rounded-md border border-border px-2.5 py-1.5">
              <summary dir="auto" className="cursor-pointer text-start">
                {query.name ?? t('dataSources.errorFields.unnamedQuery', { number: i + 1 })}
                {isSkippedError(query.error) && (
                  <span className="text-muted-foreground"> · {t('dataSources.results.skippedRow')}</span>
                )}
              </summary>
              <div className="mt-2">
                <QueryErrorSummary error={query.error} />
              </div>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}

/** The parts worth reading, or nothing when none of them could be read. */
function summaryOf(name: string | null, error: string) {
  if (name !== null) {
    const query = readQueryError(error);
    return Object.values(query).some(Boolean) ? <QueryErrorSummary error={query} /> : null;
  }
  const info = readRunError(error);
  return info.type || info.message || info.exception || info.queries.length ? <RunErrorSummary info={info} /> : null;
}

/** One error: a failed query's when it has a name, else the whole run's. */
export function ErrorDetails({ name, error }: { name: string | null; error: string }) {
  const { t } = useTranslation();
  const [raw, setRaw] = useState(false);
  const summary = summaryOf(name, error);

  const actions = (
    <div className="flex shrink-0 items-center gap-1">
      {summary &&
        [false, true].map((value) => (
          <button key={String(value)} onClick={() => setRaw(value)} aria-pressed={raw === value} className={toggleClass(raw === value)}>
            {t(value ? 'dataSources.explorer.raw' : 'dataSources.explorer.summary')}
          </button>
        ))}
      <CopyButton label={t('dataSources.copyError')} text={() => formatBody(error)} />
    </div>
  );

  return (
    <div className="relative flex min-w-0 flex-1 flex-col">
      {name !== null ? (
        <div className="flex shrink-0 items-center gap-2 px-4 pt-3">
          <h4 dir="auto" className="min-w-0 flex-1 truncate text-start text-[13px] font-medium" title={name}>{name}</h4>
          {actions}
        </div>
      ) : (
        // With no name to sit beside, they take the corner, over the content.
        <div className="absolute end-4 top-2 z-10 rounded-md bg-card">{actions}</div>
      )}
      <div
        className={cn(
          'min-h-0 flex-1 overflow-auto px-4 py-3',
          // Keeps the first line clear of the buttons in the corner.
          name === null && (summary && !raw ? '[&>div>:first-child]:pe-40' : 'pt-9'),
        )}
      >
        {summary && !raw ? (
          summary
        ) : (
          <pre dir="ltr" className={cn(BLOCK_CLASS, 'whitespace-pre-wrap break-words')}>{formatBody(error)}</pre>
        )}
      </div>
    </div>
  );
}
