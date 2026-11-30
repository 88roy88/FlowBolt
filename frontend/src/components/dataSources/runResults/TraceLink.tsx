import { useTranslation } from 'react-i18next';
import { ArrowUpRight } from 'lucide-react';
import { useClientConfig } from '../../../hooks/useClientConfig';
import { logger } from '../../../services/logger';
import { buildAppContextUrl, onLinkOpen } from '../../../utils/links';

export function TraceLink({ dataSourceId, traceId }: { dataSourceId: string; traceId: string | null }) {
  const { t } = useTranslation();
  const url = buildAppContextUrl(useClientConfig()?.data_source_trace_url, traceId);
  if (!url) return null;

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      {...onLinkOpen(() =>
        logger.info('data_source_trace_link_clicked', { data_source_id: dataSourceId, flow_trace_id: traceId }),
      )}
      className="inline-flex shrink-0 items-center gap-0.5 text-[12px] font-normal text-primary hover:underline"
    >
      {t('dataSources.traceLog')}
      <ArrowUpRight size={12} aria-hidden className="rtl:-scale-x-100" />
    </a>
  );
}
