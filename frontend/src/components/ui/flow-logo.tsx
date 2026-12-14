import { useSessionStore } from '../../stores/session';
import { useFilesStore } from '../../stores/files';
import type { MouseEvent } from 'react';
import { appHref, isPlainClick } from '../../utils/links';

function goHome(e: MouseEvent) {
  if (!isPlainClick(e)) return;
  e.preventDefault();
  if (!useSessionStore.getState().currentProject) return;
  useSessionStore.getState().goHome();
  useFilesStore.getState().reset();
}

interface FlowLogoProps {
  size?: number;
  className?: string;
}

export function FlowLogo({ size = 20, className }: FlowLogoProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      strokeWidth={1}
      strokeLinejoin="round"
      className={className}
    >
      {/* Three stacked stripes forming a trapezoid, light to dark */}
      <path d="M6.04 6.1H17.96L18.93 8.4H5.07Z" fill="#a9e5ed" stroke="#a9e5ed" />
      <path d="M4.15 10.6H19.85L20.86 13H3.14Z" fill="#36bbce" stroke="#36bbce" />
      <path d="M2.22 15.2H21.78L22.92 17.9H1.08Z" fill="#197b9c" stroke="#197b9c" />
    </svg>
  );
}

/** The rounded play triangle that stands for a flow package (e.g. in the Data Sources panel); takes the text color. */
export function FlowIcon({ size = 20, className }: FlowLogoProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" className={className}>
      <path d="M6.5 3.8C5.3 3.05 3.75 3.92 3.75 5.33v13.34c0 1.41 1.55 2.28 2.75 1.53l11.25-6.67c1.15-.72 1.15-2.34 0-3.06L6.5 3.8z" />
    </svg>
  );
}

interface FlowBrandProps {
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

export function FlowBrand({ size = 'md', className }: FlowBrandProps) {
  const config = {
    sm: { icon: 22, text: 'text-[15px]', gap: 'gap-1' },
    md: { icon: 28, text: 'text-[18px]', gap: 'gap-1.5' },
    lg: { icon: 40, text: 'text-[28px]', gap: 'gap-2' },
  }[size];

  return (
    <a href={appHref()} onClick={goHome} className={`flex items-center ${config.gap} ${className ?? ''}`}>
      <FlowLogo size={config.icon} className="text-brand" />
      <span className={`font-bold tracking-tight ${config.text}`}>
        <span className="text-brand">Build</span>
        <span className="text-foreground">App</span>
      </span>
    </a>
  );
}
