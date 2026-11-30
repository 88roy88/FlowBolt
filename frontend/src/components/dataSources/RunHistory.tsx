import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CornerDownRight, History } from 'lucide-react';
import { logger } from '../../services/logger';
import { useDataSourceActivityStore, type DataSourceCall } from '../../stores/dataSourceActivity';
import type { ParamLabel, ProjectDataSource } from '../../types';
import { describeParams, formatBody } from '../../utils/dataSourceParamsFormatting';
import { readRunError } from '../../utils/dataSourceRunDetails';
import { CopyButton } from '../ui/copy-button';
import { ResultsWindow, type OpenedRun } from './runResults/ResultsWindow';
import { RunError } from './runResults/RunError';
import { RunResultsSummary } from './runResults/RunResultsSummary';

const RESULT_TEXT: Record<DataSourceCall['result'] | 'partial', string> = {
  running: 'text-primary',
  ok: 'text-success',
  partial: 'text-warning',
  error: 'text-destructive',
  aborted: 'text-muted-foreground',
};

interface RunProps {
  dataSourceId: string;
  call: DataSourceCall;
  labels: ParamLabel[];
  onOpen: (run: OpenedRun) => void;
}

function Run({ dataSourceId, call, labels, onOpen }: RunProps) {
  const { t } = useTranslation();
  const params = describeParams(call.params, labels);
  const startedAt = new Date(call.startedAt).toLocaleTimeString([], { hour12: false });
  const { params: body, rows, error } = call;
  const status = error === null ? call.status : readRunError(error, call.status).status;
  const traceId = error === null ? call.traceId : readRunError(error).traceId;
  const result = call.result === 'ok' && rows?.some((q) => q.error !== undefined) ? 'partial' : call.result;

  return (
    <li data-testid="data-source-run" className="border-b border-border px-3 py-2 text-[11px]">
      <div className="flex items-center gap-2">
        <span className="text-muted-foreground">{startedAt}</span>
        <span className={RESULT_TEXT[result]}>
          {t(`dataSources.result.${result}`)}
          {call.result === 'error' && status !== null && ` · ${status}`}
        </span>
        <span className="ms-auto">
          {body && (
            <CopyButton
              label={t('dataSources.copy')}
              text={() => formatBody(body)}
              blockedReason={call.paramsCut ? t('dataSources.copyCut') : null}
              onCopied={() => logger.info('data_source_params_copied', { data_source_id: dataSourceId })}
            />
          )}
        </span>
      </div>
      {'raw' in params ? (
        <div dir="ltr" className="font-mono text-start break-all">{params.raw}</div>
      ) : params.entries.length === 0 ? (
        <div className="text-muted-foreground">{t('dataSources.noParams')}</div>
      ) : (
        <dl className="grid grid-cols-[minmax(0,max-content)_minmax(0,1fr)] gap-x-3">
          {params.entries.map((entry) => (
            <div key={entry.path} className="contents">
              <dt title={entry.path} className="max-w-40 break-words text-muted-foreground">
                <bdi>{entry.label}</bdi>
                {entry.ambiguous && <span dir="ltr" className="block text-[10px] opacity-70">{entry.path}</span>}
              </dt>
              <dd dir="ltr" className="font-mono text-start text-foreground break-all">{entry.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {(rows || error !== null) && (
        <div className="mt-1 flex items-start gap-1.5">
          <CornerDownRight size={12} aria-hidden className="mt-0.5 shrink-0 text-muted-foreground/70 rtl:-scale-x-100" />
          <div className="min-w-0 flex-1">
            {error !== null ? (
              <RunError error={error} onOpen={() => onOpen({ dataSourceId, startedAt, traceId, error })} />
            ) : (
              <RunResultsSummary
                dataSourceId={dataSourceId}
                callId={call.id}
                startedAt={startedAt}
                traceId={traceId}
                queries={rows!}
                onExplore={() => onOpen({ dataSourceId, startedAt, traceId, queries: rows! })}
              />
            )}
          </div>
        </div>
      )}
    </li>
  );
}

export function RunHistory({ dataSource }: { dataSource: ProjectDataSource | null }) {
  const { t } = useTranslation();
  const [opened, setOpened] = useState<OpenedRun | null>(null);
  const calls = useDataSourceActivityStore((s) => (dataSource ? s.byId[dataSource.data_source_id]?.recent : undefined));

  if (!dataSource) {
    return (
      <section
        data-testid="data-source-history"
        className="flex h-full flex-col items-center justify-center gap-1.5 px-3 text-center text-[12px] text-muted-foreground"
      >
        <History size={18} className="opacity-60" />
        <p>{t('dataSources.selectForRuns')}</p>
      </section>
    );
  }

  return (
    <section data-testid="data-source-history" className="flex h-full flex-col">
      <h3 className="shrink-0 truncate border-b border-border px-3 py-1 text-[11px] text-muted-foreground">
        <span className="font-medium text-foreground">{t('dataSources.recentRuns')}</span>
        {' · '}
        <bdi>{dataSource.name}</bdi>
      </h3>
      {calls?.length ? (
        <ul className="min-h-0 flex-1 overflow-auto">
          {calls.map((call) => (
            <Run
              key={call.id}
              dataSourceId={dataSource.data_source_id}
              call={call}
              labels={dataSource.params}
              onOpen={setOpened}
            />
          ))}
        </ul>
      ) : (
        <p className="flex flex-1 items-center justify-center px-3 text-center text-[12px] text-muted-foreground">
          {t('dataSources.noCalls')}
        </p>
      )}
      {opened && <ResultsWindow run={opened} onClose={() => setOpened(null)} />}
    </section>
  );
}
