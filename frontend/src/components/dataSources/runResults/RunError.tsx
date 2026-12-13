import { useTranslation } from 'react-i18next';
import { readRunError } from '../../../utils/dataSourceRunDetails';
import { formatBody } from '../../../utils/dataSourceParamsFormatting';
import { CopyButton } from '../../ui/copy-button';

export function RunError({ error, onOpen }: { error: string; onOpen: () => void }) {
  const { t } = useTranslation();
  const { kind, type, message } = readRunError(error);
  const title = kind ? t(`dataSources.errorKinds.${kind}`) : type;

  return (
    <div data-testid="data-source-error" className="rounded-md border border-destructive/30 bg-destructive/10 px-2 py-1">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          {title && <div dir="auto" className="truncate text-start font-medium text-destructive">{title}</div>}
          <div dir="auto" className="line-clamp-2 whitespace-pre-wrap break-words text-foreground">
            {message ?? error}
          </div>
        </div>
        <CopyButton label={t('dataSources.copyError')} text={() => formatBody(error)} />
      </div>
      <button onClick={onOpen} aria-haspopup="dialog" className="text-primary hover:underline">
        {t('dataSources.viewDetails')}
      </button>
    </div>
  );
}
