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
      <path d="M6.97 6.73H17.03L18.41 9.11H5.59Z" fill="#a9e5ed" stroke="#a9e5ed" />
      <path d="M4.77 10.53H19.23L20.68 13.04H3.32Z" fill="#36bbce" stroke="#36bbce" />
      <path d="M2.5 14.42H21.5L23.17 17.31H0.83Z" fill="#197b9c" stroke="#197b9c" />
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
