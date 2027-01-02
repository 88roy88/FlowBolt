import type { MouseEvent } from 'react';

export function projectHref(projectId: string): string {
  return `#/project/${projectId}`;
}

export function buildAppContextUrl(baseUrl: string | null | undefined, id: string | null): string | null {
  const base = baseUrl?.trim().replace(/\/+$/, '');
  return base && id?.trim() ? `${base}/${encodeURIComponent(id)}?context=buildapp` : null;
}

export function onLinkOpen(report: () => void) {
  return {
    onClick: report,
    onAuxClick: (e: MouseEvent) => {
      if (e.button === 1) report();
    },
  };
}

export function appHref(): string {
  return window.location.pathname + window.location.search;
}

export function isPlainClick(e: MouseEvent): boolean {
  return e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;
}
