import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Loader2, Layers } from 'lucide-react';
import { api } from '../../api';
import type { VolumeMetadata } from '../../types';

type ColormapName = 'grayscale' | 'viridis' | 'bone' | 'hot' | 'jet';

function applyColormap(t: number, cmap: ColormapName): [number, number, number] {
  const c = Math.max(0, Math.min(1, t));
  if (cmap === 'grayscale') {
    const v = Math.round(c * 255);
    return [v, v, v];
  }
  if (cmap === 'bone') {
    const r = c < 0.75 ? (7 / 8) * c : (11 / 8) * c - 3 / 8;
    const g = c < 0.375 ? (7 / 8) * c : c < 0.75 ? (29 / 24) * c - 1 / 8 : (7 / 8) * c + 1 / 8;
    const b = c < 0.375 ? (29 / 24) * c : (7 / 8) * c + 1 / 8;
    return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
  }
  if (cmap === 'hot') {
    const r = Math.min(1, c * 2.7);
    const g = Math.max(0, Math.min(1, (c - 0.37) * 2.7));
    const b = Math.max(0, Math.min(1, (c - 0.74) * 3.8));
    return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
  }
  if (cmap === 'jet') {
    const r = Math.max(0, Math.min(1, 1.5 - Math.abs(4 * c - 3)));
    const g = Math.max(0, Math.min(1, 1.5 - Math.abs(4 * c - 2)));
    const b = Math.max(0, Math.min(1, 1.5 - Math.abs(4 * c - 1)));
    return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
  }
  // viridis approximation
  const r = Math.max(0, Math.min(1, 0.267 + c * (0.004 + c * (2.5 - c * 1.78))));
  const g = Math.max(0, Math.min(1, 0.005 + c * (1.15 - c * 0.24)));
  const b = Math.max(0, Math.min(1, 0.329 + c * (0.92 - c * 1.1)));
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

const WL_PRESETS = [
  { label: '自动 (P1-P99)', w: 0, l: 0 },
  { label: '脑窗 (Brain)', w: 120, l: 40 },
  { label: '骨窗 (Bone)', w: 1800, l: 400 },
  { label: '软组织 (Soft)', w: 400, l: 40 },
  { label: '肺窗 (Lung)', w: 1500, l: -600 },
];

interface Props {
  conversationId: string;
  path: string;
}

export const VolumeViewer: React.FC<Props> = ({ conversationId, path }) => {
  const [meta, setMeta] = useState<VolumeMetadata | null>(null);
  const [voxels, setVoxels] = useState<Uint16Array | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [sliceX, setSliceX] = useState(0);
  const [sliceY, setSliceY] = useState(0);
  const [sliceZ, setSliceZ] = useState(0);
  const [winWidth, setWinWidth] = useState(400);
  const [winLevel, setWinLevel] = useState(40);
  const [colormap, setColormap] = useState<ColormapName>('grayscale');
  const [mipMode, setMipMode] = useState(false);
  const [hoverInfo, setHoverInfo] = useState<{ x: number; y: number; z: number; value: number } | null>(null);

  const axialRef = useRef<HTMLCanvasElement>(null);
  const coronalRef = useRef<HTMLCanvasElement>(null);
  const sagittalRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    api
      .volumeData(conversationId, path)
      .then((res) => {
        if (cancelled) return;
        const bin = atob(res.data_b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const u16 = new Uint16Array(bytes.buffer);
        setMeta(res.metadata);
        setVoxels(u16);
        const [nx, ny, nz] = res.metadata.shape;
        setSliceX(Math.floor(nx / 2));
        setSliceY(Math.floor(ny / 2));
        setSliceZ(Math.floor(nz / 2));
        setWinWidth(Math.round(res.metadata.default_window));
        setWinLevel(Math.round(res.metadata.default_level));
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || '解析医学体数据失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [conversationId, path]);

  const physAt = useMemo(() => {
    if (!meta || !voxels) return null;
    const [nx, ny, nz] = meta.shape;
    const span = meta.max > meta.min ? meta.max - meta.min : 1;
    return (x: number, y: number, z: number) => {
      const cx = Math.max(0, Math.min(nx - 1, x));
      const cy = Math.max(0, Math.min(ny - 1, y));
      const cz = Math.max(0, Math.min(nz - 1, z));
      const q = voxels[(cx * ny + cy) * nz + cz];
      return meta.min + (q / 65535) * span;
    };
  }, [meta, voxels]);

  // Render all 3 orthogonal MPR planes
  useEffect(() => {
    if (!meta || !physAt) return;
    const [nx, ny, nz] = meta.shape;
    const low = winLevel - winWidth / 2;
    const invW = 1 / Math.max(1e-3, winWidth);

    const drawPlane = (
      canvas: HTMLCanvasElement | null,
      w: number,
      h: number,
      sample: (u: number, v: number) => number,
      crossU: number,
      crossV: number,
    ) => {
      if (!canvas || w <= 0 || h <= 0) return;
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      const imgData = ctx.createImageData(w, h);
      const out = imgData.data;
      for (let v = 0; v < h; v++) {
        for (let u = 0; u < w; u++) {
          const val = sample(u, v);
          const norm = (val - low) * invW;
          const [r, g, b] = applyColormap(norm, colormap);
          const idx = (v * w + u) * 4;
          out[idx] = r;
          out[idx + 1] = g;
          out[idx + 2] = b;
          out[idx + 3] = 255;
        }
      }
      ctx.putImageData(imgData, 0, 0);
      // Crosshair overlay
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.75)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(crossU + 0.5, 0);
      ctx.lineTo(crossU + 0.5, h);
      ctx.moveTo(0, crossV + 0.5);
      ctx.lineTo(w, crossV + 0.5);
      ctx.stroke();
    };

    // Axial: (x, y) at sliceZ
    drawPlane(
      axialRef.current,
      nx,
      ny,
      (x, y) => {
        if (!mipMode) return physAt(x, ny - 1 - y, sliceZ);
        let m = -Infinity;
        for (let z = 0; z < nz; z++) {
          const val = physAt(x, ny - 1 - y, z);
          if (val > m) m = val;
        }
        return m;
      },
      sliceX,
      ny - 1 - sliceY,
    );

    // Coronal: (x, z) at sliceY
    drawPlane(
      coronalRef.current,
      nx,
      nz,
      (x, zInv) => {
        const z = nz - 1 - zInv;
        if (!mipMode) return physAt(x, sliceY, z);
        let m = -Infinity;
        for (let y = 0; y < ny; y++) {
          const val = physAt(x, y, z);
          if (val > m) m = val;
        }
        return m;
      },
      sliceX,
      nz - 1 - sliceZ,
    );

    // Sagittal: (y, z) at sliceX
    drawPlane(
      sagittalRef.current,
      ny,
      nz,
      (y, zInv) => {
        const z = nz - 1 - zInv;
        if (!mipMode) return physAt(sliceX, y, z);
        let m = -Infinity;
        for (let x = 0; x < nx; x++) {
          const val = physAt(x, y, z);
          if (val > m) m = val;
        }
        return m;
      },
      sliceY,
      nz - 1 - sliceZ,
    );
  }, [meta, physAt, sliceX, sliceY, sliceZ, winWidth, winLevel, colormap, mipMode]);

  if (loading) {
    return (
      <div className="h-[460px] flex flex-col items-center justify-center text-xs text-sky-300 gap-2">
        <Loader2 className="h-5 w-5 animate-spin" />
        <span>正在解析 3D 医学体数据 (DICOM / NIfTI)…</span>
      </div>
    );
  }

  if (error || !meta || !physAt) {
    return (
      <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-4 text-xs text-rose-300">
        {error || '体数据加载失败'}
      </div>
    );
  }

  const [nx, ny, nz] = meta.shape;
  const currentVal = hoverInfo ? hoverInfo.value : physAt(sliceX, sliceY, sliceZ);

  const handlePlaneInteract = (
    plane: 'axial' | 'coronal' | 'sagittal',
    e: React.MouseEvent<HTMLCanvasElement>,
    commitCrosshair: boolean,
  ) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const uRatio = Math.max(0, Math.min(0.999, (e.clientX - rect.left) / rect.width));
    const vRatio = Math.max(0, Math.min(0.999, (e.clientY - rect.top) / rect.height));
    let x = sliceX;
    let y = sliceY;
    let z = sliceZ;
    if (plane === 'axial') {
      x = Math.floor(uRatio * nx);
      y = ny - 1 - Math.floor(vRatio * ny);
    } else if (plane === 'coronal') {
      x = Math.floor(uRatio * nx);
      z = nz - 1 - Math.floor(vRatio * nz);
    } else {
      y = Math.floor(uRatio * ny);
      z = nz - 1 - Math.floor(vRatio * nz);
    }
    setHoverInfo({ x, y, z, value: physAt(x, y, z) });
    if (commitCrosshair) {
      setSliceX(x);
      setSliceY(y);
      setSliceZ(z);
    }
  };

  return (
    <div className="space-y-3.5 text-[13px]">
      {/* Top Metadata & W/L Controls */}
      <div className="dl-card rounded-2xl p-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="rounded-lg px-2 py-0.5 font-mono text-[12px] font-medium"
              style={{ backgroundColor: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
            >
              {meta.format} MPR
            </span>
            <span className="font-mono" style={{ color: 'var(--dl-text)' }}>
              {meta.shape.join(' × ')}
            </span>
            <span style={{ color: 'var(--dl-text-muted)' }}>
              体素 {meta.voxel_spacing.map((v) => v.toFixed(2)).join('×')} mm
            </span>
            <span className="font-mono font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
              ({hoverInfo?.x ?? sliceX}, {hoverInfo?.y ?? sliceY}, {hoverInfo?.z ?? sliceZ}) ={' '}
              {currentVal.toFixed(1)} {meta.units}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={colormap}
              onChange={(e) => setColormap(e.target.value as ColormapName)}
              className="rounded-lg border px-2.5 py-1 text-[13px] outline-none"
              style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            >
              <option value="grayscale">Grayscale</option>
              <option value="bone">Bone</option>
              <option value="viridis">Viridis</option>
              <option value="hot">Hot</option>
              <option value="jet">Jet</option>
            </select>
            <button
              type="button"
              onClick={() => setMipMode((m) => !m)}
              className="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[13px]"
              style={{
                borderColor: mipMode ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                backgroundColor: mipMode ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                color: 'var(--dl-text)',
              }}
            >
              <Layers className="h-3.5 w-3.5" /> {mipMode ? 'MIP 开启' : 'MIP'}
            </button>
          </div>
        </div>

        {/* Window / Level sliders + Clinical Presets */}
        <div className="grid grid-cols-[repeat(auto-fit,minmax(220px,1fr))] gap-3 pt-1">
          <label className="flex items-center gap-2.5 min-w-0">
            <span className="w-16 shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
              窗宽 (W)
            </span>
            <input
              type="range"
              min={10}
              max={Math.max(2500, Math.round(meta.max - meta.min))}
              value={winWidth}
              onChange={(e) => setWinWidth(Number(e.target.value))}
              className="flex-1 min-w-0"
              style={{ accentColor: 'var(--dl-accent)' }}
            />
            <span className="w-12 shrink-0 text-right font-mono" style={{ color: 'var(--dl-text)' }}>
              {winWidth}
            </span>
          </label>
          <label className="flex items-center gap-2.5 min-w-0">
            <span className="w-16 shrink-0" style={{ color: 'var(--dl-text-secondary)' }}>
              窗位 (L)
            </span>
            <input
              type="range"
              min={Math.round(meta.min)}
              max={Math.round(meta.max)}
              value={winLevel}
              onChange={(e) => setWinLevel(Number(e.target.value))}
              className="flex-1 min-w-0"
              style={{ accentColor: 'var(--dl-accent)' }}
            />
            <span className="w-12 shrink-0 text-right font-mono" style={{ color: 'var(--dl-text)' }}>
              {winLevel}
            </span>
          </label>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {WL_PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => {
                if (p.w === 0) {
                  setWinWidth(Math.round(meta.default_window));
                  setWinLevel(Math.round(meta.default_level));
                } else {
                  setWinWidth(p.w);
                  setWinLevel(p.l);
                }
              }}
              className="rounded-lg border px-2.5 py-1 text-[12.5px] hover:bg-[var(--dl-hover)]"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* 3-Plane Orthogonal MPR Grid */}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(175px,1fr))] gap-3">
        {[
          {
            key: 'axial' as const,
            label: 'Axial (Z 轴位)',
            ref: axialRef,
            val: sliceZ,
            max: nz - 1,
            setter: setSliceZ,
          },
          {
            key: 'coronal' as const,
            label: 'Coronal (Y 冠状位)',
            ref: coronalRef,
            val: sliceY,
            max: ny - 1,
            setter: setSliceY,
          },
          {
            key: 'sagittal' as const,
            label: 'Sagittal (X 矢状位)',
            ref: sagittalRef,
            val: sliceX,
            max: nx - 1,
            setter: setSliceX,
          },
        ].map((plane) => (
          <div
            key={plane.key}
            className="rounded-2xl border overflow-hidden flex flex-col"
            style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: '#000000' }}
          >
            <div
              className="px-3 py-2 border-b flex items-center justify-between text-[12.5px]"
              style={{
                backgroundColor: 'var(--dl-card)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              <span className="font-medium">{plane.label}</span>
              <span className="font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                {plane.val + 1} / {plane.max + 1}
              </span>
            </div>
            <div className="aspect-square flex items-center justify-center p-1 bg-black">
              <canvas
                ref={plane.ref}
                onMouseMove={(e) => handlePlaneInteract(plane.key, e, e.buttons === 1)}
                onMouseDown={(e) => handlePlaneInteract(plane.key, e, true)}
                onWheel={(e) => {
                  e.preventDefault();
                  const delta = e.deltaY > 0 ? 1 : -1;
                  plane.setter((cur) => Math.max(0, Math.min(plane.max, cur + delta)));
                }}
                className="w-full h-full object-contain cursor-crosshair"
                style={{ imageRendering: 'pixelated' }}
              />
            </div>
            <div
              className="px-3 py-2 border-t"
              style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
            >
              <input
                type="range"
                min={0}
                max={Math.max(0, plane.max)}
                value={plane.val}
                onChange={(e) => plane.setter(Number(e.target.value))}
                className="w-full"
                style={{ accentColor: 'var(--dl-accent)' }}
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
