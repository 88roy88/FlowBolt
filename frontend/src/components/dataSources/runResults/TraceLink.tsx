import { useTranslation } from 'react-i18next';
import { ArrowUpRight } from 'lucide-react';
import { useClientConfig } from '../../../hooks/useClientConfig';
import { buildAppContextUrl } from '../../../utils/links';

export function TraceLink({ traceId }: { traceId: string | null }) {
  const { t } = useTranslation();
  const url = buildAppContextUrl(useClientConfig()?.data_source_trace_url, traceId);
  if (!url) return null;

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex shrink-0 items-center gap-0.5 text-[12px] font-normal text-primary hover:underline"
    >
      {t('dataSources.traceLog')}
      <ArrowUpRight size={12} aria-hidden className="rtl:-scale-x-100" />
    </a>
  );
}
