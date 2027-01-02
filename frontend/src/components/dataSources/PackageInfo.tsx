import { useTranslation } from 'react-i18next';
import type { ProjectDataSource } from '../../types';

function formatWhen(value: string | null, unknown: string) {
  if (!value) return unknown;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

interface PackageInfoProps {
  dataSource: ProjectDataSource;
  /** The package's date when it's newer than the data source's module, otherwise null. */
  updatedDate: string | null;
}

export function PackageInfo({ dataSource, updatedDate }: PackageInfoProps) {
  const { t } = useTranslation();
  const unknown = t('dataSources.info.unknown');

  return (
    <div data-testid="data-source-package-info" className="min-h-0 flex-1 overflow-auto px-3 py-2 text-[11px]">
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5">
        <dt className="text-muted-foreground">{t('dataSources.info.lastSynced')}</dt>
        <dd className="text-foreground">{formatWhen(dataSource.package_updated_date, unknown)}</dd>
        <dt className="text-muted-foreground">{t('dataSources.info.packageUpdated')}</dt>
        <dd className="text-foreground">
          {formatWhen(updatedDate ?? dataSource.package_updated_date, unknown)}
          {updatedDate && <span className="ms-2 text-primary">{t('dataSources.info.updateAvailable')}</span>}
        </dd>
      </dl>

      <h4 className="mt-3 mb-1 font-medium text-foreground">{t('dataSources.info.params')}</h4>
      {dataSource.params.length === 0 ? (
        <p className="text-muted-foreground">{t('dataSources.info.noParams')}</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {dataSource.params.map((param) => (
            <li key={`${param.cube_id}/${param.name}`} data-testid="data-source-param">
              <div className="flex flex-wrap items-baseline gap-x-1.5">
                <bdi className="text-foreground">{param.label}</bdi>
                <span dir="ltr" className="font-mono text-muted-foreground">{param.name}</span>
                {param.type && <span dir="ltr" className="text-muted-foreground">· {param.type}</span>}
                {param.required && <span className="text-warning">· {t('dataSources.info.required')}</span>}
              </div>
              {param.description && <p dir="auto" className="text-muted-foreground">{param.description}</p>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
