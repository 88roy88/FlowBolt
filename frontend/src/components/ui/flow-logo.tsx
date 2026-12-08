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
      <path d="M8.26 5.91H15.74L17.12 8.29H6.88Z" fill="#a9e5ed" stroke="#a9e5ed" />
      <path d="M5.61 10.49H18.39L19.85 13H4.15Z" fill="#36bbce" stroke="#36bbce" />
      <path d="M2.87 15.2H21.13L22.8 18.09H1.2Z" fill="#197b9c" stroke="#197b9c" />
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
