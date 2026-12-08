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
      <path d="M4.13 5.5H19.87L20.64 8.37H3.36Z" fill="#a8e4e0" stroke="#a8e4e0" />
      <path d="M2.77 10.57H21.23L21.99 13.43H2.01Z" fill="#2bbcc4" stroke="#2bbcc4" />
      <path d="M1.42 15.63H22.58L23.35 18.5H0.65Z" fill="#2a9fdb" stroke="#2a9fdb" />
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
