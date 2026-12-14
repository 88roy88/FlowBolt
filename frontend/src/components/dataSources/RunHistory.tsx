import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CornerDownRight, History } from 'lucide-react';
import { cn } from '@/lib/utils';
import { logger } from '../../services/logger';
import { useDataSourceActivityStore, type DataSourceCall } from '../../stores/dataSourceActivity';
import type { ParamLabel, ProjectDataSource } from '../../types';
import { describeParams, formatBody } from '../../utils/dataSourceParamsFormatting';
import { readRunError } from '../../utils/dataSourceRunDetails';
import { CopyButton } from '../ui/copy-button';
import { PackageInfo } from './PackageInfo';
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
  labels: Pick<ParamLabel, 'cube_id' | 'name' | 'label'>[];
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
              <RunResultsSummary queries={rows!} onOpen={() => onOpen({ dataSourceId, startedAt, traceId, queries: rows! })} />
            )}
          </div>
        </div>
      )}
    </li>
  );
}

type Tab = 'package' | 'runs';

interface RunHistoryProps {
  dataSource: ProjectDataSource | null;
  /** The package's date when it's newer than the data source's module, otherwise null. */
  updatedDate: string | null;
}

export function RunHistory({ dataSource, updatedDate }: RunHistoryProps) {
  const { t } = useTranslation();
  const [opened, setOpened] = useState<OpenedRun | null>(null);
  const calls = useDataSourceActivityStore((s) => (dataSource ? s.byId[dataSource.data_source_id]?.recent : undefined));
  // Until one is picked, show the runs once there are any and what's known about the package before that.
  const [picked, setPicked] = useState<{ id: string; tab: Tab } | null>(null);
  // A new run switches to the runs, wherever the tab was left.
  const latestId = calls?.[0]?.id ?? null;
  const [seen, setSeen] = useState({ sourceId: dataSource?.data_source_id, latestId });
  if (seen.sourceId !== dataSource?.data_source_id) {
    setSeen({ sourceId: dataSource?.data_source_id, latestId });
  } else if (seen.latestId !== latestId) {
    setSeen({ sourceId: seen.sourceId, latestId });
    if (dataSource && latestId !== null) setPicked({ id: dataSource.data_source_id, tab: 'runs' });
  }
  const tab: Tab = picked && picked.id === dataSource?.data_source_id ? picked.tab : calls?.length ? 'runs' : 'package';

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
      <div role="tablist" aria-label={t('dataSources.tabs.label')} className="flex shrink-0 items-center gap-1 border-b border-border px-2 py-1">
        {(['package', 'runs'] as const).map((id) => (
          <button
            key={id}
            role="tab"
            aria-selected={tab === id}
            data-testid={`data-source-tab-${id}`}
            onClick={() => setPicked({ id: dataSource.data_source_id, tab: id })}
            className={cn(
              'rounded-md px-2 py-0.5 text-[11px]',
              tab === id ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted/50',
            )}
          >
            {t(`dataSources.tabs.${id}`)}
            {id === 'runs' && !!calls?.length && <span className="ms-1 text-muted-foreground">{calls.length}</span>}
          </button>
        ))}
      </div>
      {tab === 'package' ? (
        <PackageInfo dataSource={dataSource} updatedDate={updatedDate} />
      ) : calls?.length ? (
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
