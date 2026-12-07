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
      <path d="M5.38 4.5H18.62L19.66 8H4.34Z" fill="#a8e4e0" stroke="#a8e4e0" />
      <path d="M3.67 10.25H20.33L21.37 13.75H2.63Z" fill="#5fcdd4" stroke="#5fcdd4" />
      <path d="M1.96 16H22.04L23.08 19.5H0.92Z" fill="#2a9fdb" stroke="#2a9fdb" />
    </svg>
  );
}

interface FlowBrandProps {
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

export function FlowBrand({ size = 'md', className }: FlowBrandProps) {
  const config = {
    sm: { icon: 16, text: 'text-[15px]', gap: 'gap-1' },
    md: { icon: 20, text: 'text-[18px]', gap: 'gap-1.5' },
    lg: { icon: 28, text: 'text-[28px]', gap: 'gap-2' },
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
