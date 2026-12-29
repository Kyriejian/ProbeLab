import React, { useEffect, useState } from 'react';

interface SplashIntroProps {
  visible: boolean;
  brandName?: string;
  subtitle?: string;
  onExited?: () => void;
}

export const SplashIntro: React.FC<SplashIntroProps> = ({
  visible,
  brandName = 'ProbeLab',
  subtitle,
  onExited,
}) => {
  const [rendered, setRendered] = useState(visible);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (visible) {
      setRendered(true);
      setLeaving(false);
    } else if (rendered) {
      setLeaving(true);
      const timer = window.setTimeout(() => {
        setRendered(false);
        setLeaving(false);
        onExited?.();
      }, 140);
      return () => window.clearTimeout(timer);
    }
  }, [visible, rendered, onExited]);

  if (!rendered) return null;

  return (
    <div
      aria-label="ProbeLab 启动过渡"
      className="fixed inset-0 z-[100] flex items-center justify-center select-none pointer-events-auto"
      style={{
        backgroundColor: 'var(--dl-bg)',
        opacity: leaving ? 0 : 1,
        transition: 'opacity 140ms ease-out',
      }}
    >
      <div className="flex flex-col items-center gap-2 text-center px-6">
        <span
          className="text-[28px] font-semibold tracking-[-0.025em] leading-none"
          style={{ color: 'var(--dl-text)' }}
        >
          {brandName || 'ProbeLab'}
        </span>
        {subtitle && (
          <span
            className="text-[13px]"
            style={{ color: 'var(--dl-text-muted)' }}
          >
            {subtitle}
          </span>
        )}
      </div>
    </div>
  );
};
