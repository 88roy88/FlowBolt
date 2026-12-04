import { useEffect, useRef, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronDown, Check, Search } from 'lucide-react';
import { useChatStore } from '../../stores/chat';
import { useClickOutside } from '../../hooks/useClickOutside';
import type { AIModel } from '../../types';

export function ModelSelector() {
  const { t } = useTranslation();
  const { models, selectedModel, setSelectedModel, loadModels } = useChatStore();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const dropdownRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => { loadModels(); }, [loadModels]);
  useEffect(() => { if (!open) setQuery(''); }, [open]);

  const grouped = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const groups: Record<string, AIModel[]> = {};
    // Groups keep the store's order, so the "default" group stays first; models sort within each group.
    for (const model of models) {
      if (needle && !model.name.toLowerCase().includes(needle) && !model.id.toLowerCase().includes(needle)) continue;
      if (!groups[model.provider]) groups[model.provider] = [];
      groups[model.provider].push(model);
    }
    for (const group of Object.values(groups)) group.sort((a, b) => a.name.localeCompare(b.name));
    return groups;
  }, [models, query]);

  const current = models.find((m) => m.id === selectedModel) ?? models[0];

  // If the selected model is no longer available, sync the store to the fallback
  useEffect(() => {
    if (models.length === 0) return;
    if (!models.find((m) => m.id === selectedModel)) {
      setSelectedModel(models[0].id);
    }
  }, [models, selectedModel, setSelectedModel]);

  useClickOutside(dropdownRef, setOpen, open);

  return (
    <div ref={dropdownRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 h-7 px-2 rounded-full text-xs text-muted-foreground cursor-pointer hover:text-foreground hover:bg-muted/50 transition-colors"
        title={current?.name ?? current?.id ?? 'Loading models…'}
      >
        <span>{t('chat.model')}</span>
        <ChevronDown size={13} className="shrink-0 opacity-60" />
      </button>

      {open && (
        <div className="absolute bottom-full end-0 mb-1.5 w-[280px] max-w-[calc(100vw-2rem)] max-h-80 flex flex-col bg-popover border border-border rounded-lg shadow-[var(--shadow-lg)] z-40">
          <div className="flex items-center gap-2 px-2.5 py-1.5 border-b border-dropdown-divider shrink-0">
            <Search size={13} className="shrink-0 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false); }}
              placeholder={t('chat.modelSearch')}
              className="flex-1 min-w-0 bg-transparent text-xs outline-none placeholder:text-muted-foreground"
            />
          </div>
          <div className="overflow-auto">
            {Object.keys(grouped).length === 0 && (
              <div className="px-2.5 py-3 text-xs text-muted-foreground">{t('chat.modelSearchEmpty')}</div>
            )}
            {Object.entries(grouped).map(([provider, providerModels]) => (
              <div key={provider}>
                <div className="px-2.5 py-1.5 text-[11px] uppercase tracking-wider text-muted-foreground border-b border-dropdown-divider bg-dropdown-header-bg">
                  {provider}
                </div>
                {providerModels.map((m) => {
                  const isActive = (selectedModel ?? current.id) === m.id;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => { setSelectedModel(m.id); setOpen(false); }}
                      className={`w-full flex items-center gap-2 px-2.5 py-1.5 text-xs text-left cursor-pointer border-b border-dropdown-divider ${
                        isActive ? 'bg-accent-bg-strong' : 'hover:bg-muted/50'
                      }`}
                    >
                      <Check size={14} className={`shrink-0 text-primary ${isActive ? 'opacity-100' : 'opacity-0'}`} />
                      <span className="flex-1 truncate">{m.name}</span>
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
