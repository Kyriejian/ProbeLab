import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Maximize2, Minimize2, RotateCcw } from 'lucide-react';

declare global {
  interface Window {
    molstar?: {
      Viewer: {
        create: (element: HTMLElement, options?: Record<string, unknown>) => Promise<any>;
      };
    };
  }
}

let molstarLoadPromise: Promise<void> | null = null;

function loadMolstarAssets(): Promise<void> {
  if (window.molstar) return Promise.resolve();
  if (molstarLoadPromise) return molstarLoadPromise;
  molstarLoadPromise = new Promise((resolve, reject) => {
    if (!document.getElementById('deeplab-molstar-css')) {
      const link = document.createElement('link');
      link.id = 'deeplab-molstar-css';
      link.rel = 'stylesheet';
      link.href = '/vendor/molstar/molstar.css';
      document.head.appendChild(link);
    }
    const script = document.createElement('script');
    script.src = '/vendor/molstar/molstar.js';
    script.async = true;
    script.onload = () => {
      if (window.molstar) resolve();
      else reject(new Error('Mol* bundle loaded but window.molstar was unavailable.'));
    };
    script.onerror = () => reject(new Error('Failed to load Mol* viewer assets (/vendor/molstar/molstar.js).'));
    document.head.appendChild(script);
  });
  return molstarLoadPromise;
}

function detectMolstarFormat(filename: string): string {
  const low = filename.toLowerCase();
  if (low.endsWith('.cif') || low.endsWith('.mmcif')) return 'mmcif';
  if (low.endsWith('.sdf') || low.endsWith('.mol')) return 'sdf';
  if (low.endsWith('.mol2')) return 'mol2';
  if (low.endsWith('.xyz')) return 'xyz';
  return 'pdb';
}

interface Props {
  url: string;
  filename: string;
}

export const MoleculeViewer: React.FC<Props> = ({ url, filename }) => {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [expandedUi, setExpandedUi] = useState(false);
  const [preset, setPreset] = useState<'default' | 'all-models' | 'unitcell'>('default');

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');

    async function mount() {
      try {
        await loadMolstarAssets();
        if (cancelled || !hostRef.current) return;
        hostRef.current.innerHTML = '';
        const viewer = await window.molstar!.Viewer.create(hostRef.current, {
          layoutIsExpanded: false,
          layoutShowControls: expandedUi,
          layoutShowRemoteState: false,
          layoutShowSequence: true,
          layoutShowLog: false,
          layoutShowLeftPanel: expandedUi,
          viewportShowExpand: false,
          viewportShowSelectionMode: true,
          viewportShowAnimation: false,
          collapseLeftPanel: !expandedUi,
        });
        if (cancelled) {
          viewer.dispose?.();
          return;
        }
        viewerRef.current = viewer;
        const format = detectMolstarFormat(filename);
        await viewer.loadStructureFromUrl(url, format, false, {
          representationParams: { theme: { globalName: 'element-symbol' } },
        });
        // Set sleek deep slate canvas background
        try {
          const plugin = viewer.plugin;
          if (plugin?.canvas3d) {
            plugin.canvas3d.setProps({
              renderer: { backgroundColor: 0x0b1220 },
            });
          }
        } catch {
          // ignore background styling failure
        }
      } catch (err: any) {
        if (!cancelled) setError(err?.message || '无法加载 Mol* 3D 分子查看器');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    mount();
    return () => {
      cancelled = true;
      try {
        viewerRef.current?.dispose?.();
      } catch {
        // ignore
      }
      viewerRef.current = null;
    };
  }, [url, filename, expandedUi]);

  const applyRepresentation = async (style: 'cartoon' | 'ball-and-stick' | 'molecular-surface') => {
    const plugin = viewerRef.current?.plugin;
    if (!plugin) return;
    try {
      const structures = plugin.managers.structure.hierarchy.current.structures;
      if (!structures?.length) return;
      await plugin.managers.structure.component.updateRepresentationsTheme(
        structures[0].components,
        { color: style === 'cartoon' ? 'chain-id' : 'element-symbol' },
      );
      if (style === 'molecular-surface') {
        await plugin.builders.structure.representation.addRepresentation(structures[0].cell, {
          type: 'molecular-surface',
          color: 'chain-id',
          typeParams: { alpha: 0.72 },
        });
      } else if (style === 'ball-and-stick') {
        await plugin.builders.structure.representation.addRepresentation(structures[0].cell, {
          type: 'ball-and-stick',
          color: 'element-symbol',
        });
      } else {
        await plugin.builders.structure.representation.addRepresentation(structures[0].cell, {
          type: 'cartoon',
          color: 'secondary-structure',
        });
      }
      setPreset(style === 'cartoon' ? 'default' : 'all-models');
    } catch {
      // fallback silently
    }
  };

  const resetCamera = () => {
    try {
      viewerRef.current?.plugin?.canvas3d?.requestCameraReset();
    } catch {
      // ignore
    }
  };

  return (
    <div className="flex flex-col h-full min-h-[540px] space-y-3">
      <div className="dl-card flex flex-wrap items-center justify-between gap-2 rounded-2xl px-3.5 py-2.5 text-[13px]">
        <div className="flex items-center gap-2">
          <span
            className="rounded-lg px-2 py-0.5 font-mono text-[12px] font-medium"
            style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
          >
            Mol* 3D
          </span>
          <span className="font-mono truncate max-w-[200px]" style={{ color: 'var(--dl-text)' }}>
            {filename}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              ['cartoon', 'Cartoon 飘带'],
              ['ball-and-stick', '球棍模型'],
              ['molecular-surface', '分子表面'],
            ] as const
          ).map(([mode, label]) => (
            <button
              key={mode}
              type="button"
              onClick={() => applyRepresentation(mode)}
              className="rounded-lg border px-2.5 py-1 text-[12.5px] hover:bg-[var(--dl-hover)]"
              style={{
                borderColor: 'var(--dl-border-strong)',
                backgroundColor: 'var(--dl-subtle)',
                color: 'var(--dl-text)',
              }}
            >
              {label}
            </button>
          ))}
          <button
            type="button"
            onClick={resetCamera}
            className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-secondary)' }}
            title="重置视角"
          >
            <RotateCcw className="h-3.5 w-3.5" /> 重置
          </button>
          <button
            type="button"
            onClick={() => setExpandedUi((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12.5px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-accent)' }}
          >
            {expandedUi ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            {expandedUi ? '精简模式' : '完整面板'}
          </button>
        </div>
      </div>

      <div
        className="relative flex-1 min-h-[480px] rounded-2xl overflow-hidden border bg-[#0b1220]"
        style={{ borderColor: 'var(--dl-border-strong)' }}
      >
        {loading && (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center bg-[#0b1220]/90 text-[13.5px] text-sky-300 gap-2">
            <Loader2 className="h-5 w-5 animate-spin" />
            <span>正在初始化 Mol* 3D 分子渲染引擎…</span>
          </div>
        )}
        {error && (
          <div className="absolute inset-0 z-20 flex items-center justify-center p-6 text-[13.5px] text-rose-300 bg-[#0b1220]/95">
            {error}
          </div>
        )}
        <div ref={hostRef} className="w-full h-full min-h-[480px]" data-preset={preset} />
      </div>
    </div>
  );
};
