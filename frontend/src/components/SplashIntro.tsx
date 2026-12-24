import React, { useEffect, useMemo, useState } from 'react';

interface SplashIntroProps {
  visible: boolean;
  brandName?: string;
  subtitle?: string;
  onExited?: () => void;
}

interface DotSpec {
  id: number;
  cx: number;
  cy: number;
  r: number;
  opacity: number;
  blurred: boolean;
  layer: 0 | 1;
  delay: number;
  duration: number;
}

/**
 * Deterministic organic radial constellation around center (160, 160)
 * matching the Percho-style bokeh dot-halo splash screen.
 */
function buildConstellationDots(): DotSpec[] {
  const dots: DotSpec[] = [];
  // Golden-angle phyllotaxis + organic radial jitter for natural distribution
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const total = 62;

  const pseudo = (seed: number) => {
    const x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
    return x - Math.floor(x);
  };

  for (let i = 0; i < total; i++) {
    const t = (i + 0.5) / total;
    // Radii distributed between 32px and 136px
    const baseRadius = 30 + Math.pow(t, 0.78) * 106;
    const jitterR = (pseudo(i * 3 + 1) - 0.5) * 16;
    const radius = Math.max(24, baseRadius + jitterR);
    const angle = i * goldenAngle + (pseudo(i * 7 + 2) - 0.5) * 0.36;

    const cx = 160 + Math.cos(angle) * radius;
    const cy = 160 + Math.sin(angle) * radius;

    // Inner/mid dots slightly bolder; outer halo tapers softly
    const falloff = 1 - Math.min(1, Math.max(0, (radius - 28) / 114));
    const sizePick = pseudo(i * 11 + 5);
    const r = Number((1.2 + falloff * 2.5 + sizePick * 1.9 * (0.45 + falloff * 0.55)).toFixed(2));
    const opacity = Number(
      Math.min(0.82, Math.max(0.11, (0.14 + falloff * 0.52) * (0.55 + pseudo(i * 13 + 9) * 0.75))).toFixed(2),
    );

    dots.push({
      id: i,
      cx: Number(cx.toFixed(2)),
      cy: Number(cy.toFixed(2)),
      r,
      opacity,
      blurred: pseudo(i * 17 + 3) > 0.56,
      layer: (i % 2) as 0 | 1,
      delay: Number((pseudo(i * 19 + 4) * 2.2).toFixed(2)),
      duration: Number((2.2 + pseudo(i * 23 + 6) * 1.8).toFixed(2)),
    });
  }
  return dots;
}

export const SplashIntro: React.FC<SplashIntroProps> = ({
  visible,
  brandName = 'ProbeLab',
  subtitle,
  onExited,
}) => {
  const [rendered, setRendered] = useState(visible);
  const [leaving, setLeaving] = useState(false);
  const [entered, setEntered] = useState(false);
  const dots = useMemo(() => buildConstellationDots(), []);

  useEffect(() => {
    if (visible) {
      setRendered(true);
      setLeaving(false);
      const raf = requestAnimationFrame(() => setEntered(true));
      return () => cancelAnimationFrame(raf);
    } else if (rendered) {
      setLeaving(true);
      const timer = window.setTimeout(() => {
        setRendered(false);
        setEntered(false);
        setLeaving(false);
        onExited?.();
      }, 480);
      return () => window.clearTimeout(timer);
    }
  }, [visible, rendered, onExited]);

  if (!rendered) return null;

  const layerA = dots.filter((d) => d.layer === 0);
  const layerB = dots.filter((d) => d.layer === 1);

  return (
    <div
      aria-label="ProbeLab 启动过渡画面"
      className="fixed inset-0 z-[100] flex items-center justify-center select-none pointer-events-auto"
      style={{
        backgroundColor: 'var(--dl-bg)',
        opacity: leaving ? 0 : 1,
        transform: leaving ? 'scale(1.045)' : 'scale(1)',
        transition: 'opacity 460ms cubic-bezier(0.22, 1, 0.36, 1), transform 460ms cubic-bezier(0.22, 1, 0.36, 1)',
      }}
    >
      <div
        className="relative flex flex-col items-center justify-center"
        style={{
          width: 320,
          height: 320,
          opacity: 1,
          transform: entered ? 'scale(1)' : 'scale(0.94)',
          transition: 'transform 560ms cubic-bezier(0.16, 1, 0.3, 1)',
        }}
      >
        {/* Radial Bokeh Particle Constellation */}
        <svg
          viewBox="0 0 320 320"
          className="absolute inset-0 w-full h-full overflow-visible"
          aria-hidden="true"
        >
          <defs>
            <filter id="dl-splash-bokeh" x="-40%" y="-40%" width="180%" height="180%">
              <feGaussianBlur stdDeviation="1.25" />
            </filter>
          </defs>

          {/* Outer slow orbital group */}
          <g
            style={{
              transformOrigin: '160px 160px',
              animation: 'dlSplashOrbit 26s linear infinite',
            }}
          >
            {layerA.map((d) => (
              <circle
                key={d.id}
                cx={d.cx}
                cy={d.cy}
                r={d.r}
                fill="var(--dl-text)"
                fillOpacity={d.opacity}
                filter={d.blurred ? 'url(#dl-splash-bokeh)' : undefined}
                style={{
                  transformOrigin: `${d.cx}px ${d.cy}px`,
                  animation: `dlSplashPulse ${d.duration}s ease-in-out ${d.delay}s infinite`,
                }}
              />
            ))}
          </g>

          {/* Counter-orbital breathing group */}
          <g
            style={{
              transformOrigin: '160px 160px',
              animation: 'dlSplashOrbit 34s linear infinite reverse',
            }}
          >
            {layerB.map((d) => (
              <circle
                key={d.id}
                cx={d.cx}
                cy={d.cy}
                r={d.r}
                fill="var(--dl-text)"
                fillOpacity={d.opacity}
                filter={d.blurred ? 'url(#dl-splash-bokeh)' : undefined}
                style={{
                  transformOrigin: `${d.cx}px ${d.cy}px`,
                  animation: `dlSplashPulse ${d.duration}s ease-in-out ${d.delay}s infinite`,
                }}
              />
            ))}
          </g>
        </svg>

        {/* Soft center halo mask so brand typography stays ultra-crisp */}
        <div
          className="relative z-10 px-6 py-2.5 rounded-full flex flex-col items-center"
          style={{
            background:
              'radial-gradient(ellipse 74% 68% at 50% 50%, color-mix(in srgb, var(--dl-bg) 82%, transparent) 45%, transparent 100%)',
          }}
        >
          <span
            className="text-[38px] font-bold tracking-[-0.035em] leading-none"
            style={{ color: 'var(--dl-text)' }}
          >
            {brandName || 'ProbeLab'}
          </span>
          {subtitle && (
            <span
              className="mt-2.5 text-[13px] tracking-wide"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              {subtitle}
            </span>
          )}
        </div>
      </div>
    </div>
  );
};
