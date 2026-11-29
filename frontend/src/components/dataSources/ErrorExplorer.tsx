import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { describeError, errorFields, orderedFields } from '../../utils/dataSourceRunDetails';
import { formatBody } from '../../utils/dataSourceParamsFormatting';
import { cn } from '@/lib/utils';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '../ui/dialog';
import { CopyButton } from './CopyButton';

/** Longer strings get their own scrolling block. */
const MAX_INLINE_CHARS = 100;

const isNested = (value: unknown): value is object => typeof value === 'object' && value !== null;
const isLongText = (value: unknown): value is string =>
  typeof value === 'string' && (value.length > MAX_INLINE_CHARS || value.includes('\n'));

const BLOCK_CLASS = 'rounded-md border border-border bg-background px-2.5 py-2 font-mono text-[11px] text-start';
const toggleClass = (on: boolean) =>
  cn('rounded-md px-2 py-0.5 text-[11px]', on ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted/50');

function TextField({ name, value }: { name: string; value: string }) {
  const { t } = useTranslation();
  const multiline = value.includes('\n');
  // A stack trace is easier to read unwrapped; one long sentence isn't.
  const [wrap, setWrap] = useState(!multiline);

  return (
    <div data-testid="error-field">
      <div className="mb-1 flex items-center gap-2">
        <bdi className="text-muted-foreground">{name}</bdi>
        <span className="ms-auto flex items-center gap-1">
          <button onClick={() => setWrap((v) => !v)} aria-pressed={wrap} className={toggleClass(wrap)}>
            {t('dataSources.explorer.wrap')}
          </button>
          <CopyButton
            label={t('dataSources.explorer.copyField', { field: name, interpolation: { escapeValue: false } })}
            text={() => value}
          />
        </span>
      </div>
      <pre
        dir={multiline ? 'ltr' : 'auto'}
        className={cn(BLOCK_CLASS, 'max-h-[55vh] overflow-auto', wrap && 'whitespace-pre-wrap break-words')}
      >
        {value}
      </pre>
    </div>
  );
}

/** Every field, whatever its name: short values in a list, then long texts, then nested objects. */
function Fields({ value, open }: { value: object; open: boolean }) {
  const fields = orderedFields(value);
  const short = fields.filter(([, field]) => !isNested(field) && !isLongText(field));

  return (
    <div className="space-y-3">
      {short.length > 0 && (
        <dl className="grid grid-cols-[minmax(0,max-content)_minmax(0,1fr)] gap-x-4 gap-y-1">
          {short.map(([name, field]) => (
            <div key={name} data-testid="error-field" className="contents">
              <dt className="max-w-56 break-words text-muted-foreground"><bdi>{name}</bdi></dt>
              <dd dir="auto" className="text-start break-words">{String(field)}</dd>
            </div>
          ))}
        </dl>
      )}
      {fields.map(([name, field]) => isLongText(field) && <TextField key={name} name={name} value={field} />)}
      {fields.map(([name, field]) => isNested(field) && (
        <details key={name} open={open}>
          <summary className="cursor-pointer text-muted-foreground">
            <bdi>{name}</bdi> <span className="opacity-70">({Object.keys(field).length})</span>
          </summary>
          <div className="mt-1.5 border-s border-border ps-3">
            <Fields value={field} open={false} />
          </div>
        </details>
      ))}
    </div>
  );
}

function ErrorDetails({ name, error }: { name: string | null; error: string }) {
  const { t } = useTranslation();
  const [raw, setRaw] = useState(false);
  const fields = errorFields(error);

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-1.5">
        <h4 dir="auto" className="min-w-0 flex-1 truncate text-start font-medium" title={name ?? undefined}>{name}</h4>
        {fields && (
          <div className="flex gap-1">
            {[false, true].map((value) => (
              <button key={String(value)} onClick={() => setRaw(value)} aria-pressed={raw === value} className={toggleClass(raw === value)}>
                {t(value ? 'dataSources.explorer.raw' : 'dataSources.explorer.fields')}
              </button>
            ))}
          </div>
        )}
        <CopyButton label={t('dataSources.copyError')} text={() => formatBody(error)} />
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
        {fields && !raw ? (
          <Fields value={fields} open />
        ) : (
          <pre dir="ltr" className={cn(BLOCK_CLASS, 'whitespace-pre-wrap break-words')}>{formatBody(error)}</pre>
        )}
      </div>
    </div>
  );
}

export interface ExploredErrors {
  title: string;
  /** A failed run has one error without a name; failed queries have one each. */
  errors: { name: string | null; error: string }[];
  index: number;
}

export function ErrorExplorer({ explored, onClose }: { explored: ExploredErrors; onClose: () => void }) {
  const { t } = useTranslation();
  const { title, errors } = explored;
  const [index, setIndex] = useState(explored.index);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="flex h-[80vh] w-[960px] max-w-[92vw] flex-col overflow-hidden p-0 text-start text-[12px]">
        <DialogClose onClose={onClose} />
        <DialogTitle className="shrink-0 border-b border-border px-4 py-3 pe-12 text-sm">{title}</DialogTitle>
        <div className="flex min-h-0 flex-1">
          {errors.length > 1 && (
            <nav className="flex w-56 shrink-0 flex-col border-e border-border">
              <p className="px-3 py-1.5 text-muted-foreground">
                {t('dataSources.explorer.failedList', { count: errors.length })}
              </p>
              <ul className="min-h-0 flex-1 overflow-auto">
                {errors.map(({ name, error }, i) => (
                  <li key={name}>
                    <button
                      onClick={() => setIndex(i)}
                      aria-current={i === index}
                      title={name ?? undefined}
                      className={cn('block w-full px-3 py-1.5 text-start', i === index ? 'bg-primary/10' : 'hover:bg-muted/50')}
                    >
                      <span dir="auto" className="block truncate">{name}</span>
                      <span dir="auto" className="block truncate text-[11px] text-muted-foreground">
                        {describeError(error).message}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </nav>
          )}
          {/* Keyed, so each error opens on its fields, scrolled to the top. */}
          <ErrorDetails key={index} {...errors[index]} />
        </div>
      </DialogContent>
    </Dialog>
  );
}
