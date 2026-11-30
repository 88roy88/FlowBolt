import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Copy, X } from 'lucide-react';
import { logger } from '../../services/logger';
import { formatBody } from '../../utils/dataSourceParamsFormatting';
import { cn } from '@/lib/utils';
import { Button } from '../ui/button';

const FEEDBACK_MS = 2000;

export function CopyButton({ dataSourceId, body, cut }: { dataSourceId: string; body: string; cut: boolean }) {
  const { t } = useTranslation();
  const [outcome, setOutcome] = useState<'copied' | 'copyFailed' | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const copy = async () => {
    let next: 'copied' | 'copyFailed' = 'copied';
    try {
      await navigator.clipboard.writeText(formatBody(body));
      logger.info('data_source_params_copied', { data_source_id: dataSourceId });
    } catch {
      next = 'copyFailed';
    }
    setOutcome(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setOutcome(null), FEEDBACK_MS);
  };

  const label = t(`dataSources.${outcome ?? 'copy'}`);
  const Icon = outcome === 'copied' ? Check : outcome === 'copyFailed' ? X : Copy;

  return (
    <span title={cut ? t('dataSources.copyCut') : label} className="inline-flex shrink-0">
      <Button
        variant="ghost"
        size="icon-sm"
        onClick={copy}
        disabled={cut}
        aria-label={label}
        className={cn(
          'h-5 w-5 text-muted-foreground hover:text-foreground',
          outcome === 'copyFailed' && 'text-destructive',
        )}
      >
        <Icon size={12} />
      </Button>
      <span aria-live="polite" className="sr-only">{outcome && label}</span>
    </span>
  );
}
