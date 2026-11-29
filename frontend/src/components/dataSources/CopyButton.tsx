import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Copy, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Button } from '../ui/button';

const FEEDBACK_MS = 2000;

interface CopyButtonProps {
  /** What the button copies, e.g. "Copy parameters". */
  label: string;
  text: () => string;
  /** Why copying is unavailable, or null when it is available. */
  blockedReason?: string | null;
  onCopied?: () => void;
}

export function CopyButton({ label, text, blockedReason = null, onCopied }: CopyButtonProps) {
  const { t } = useTranslation();
  const [outcome, setOutcome] = useState<'copied' | 'copyFailed' | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const copy = async () => {
    let next: 'copied' | 'copyFailed' = 'copied';
    try {
      // Throws on a page without HTTPS, where there is no clipboard.
      await navigator.clipboard.writeText(text());
      onCopied?.();
    } catch {
      next = 'copyFailed';
    }
    setOutcome(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setOutcome(null), FEEDBACK_MS);
  };

  const shown = outcome ? t(`dataSources.${outcome}`) : label;
  const Icon = outcome === 'copied' ? Check : outcome === 'copyFailed' ? X : Copy;

  return (
    <span title={blockedReason ?? shown} className="inline-flex shrink-0">
      <Button
        variant="ghost"
        size="icon-sm"
        onClick={copy}
        disabled={blockedReason !== null}
        aria-label={shown}
        className={cn(
          'h-5 w-5 text-muted-foreground hover:text-foreground',
          outcome === 'copyFailed' && 'text-destructive',
        )}
      >
        <Icon size={12} />
      </Button>
      <span aria-live="polite" className="sr-only">{outcome && shown}</span>
    </span>
  );
}
