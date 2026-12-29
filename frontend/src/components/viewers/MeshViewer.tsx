import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { OBJLoader } from 'three/examples/jsm/loaders/OBJLoader.js';
import { PLYLoader } from 'three/examples/jsm/loaders/PLYLoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { Box, Camera, Grid, Loader2, RotateCw } from 'lucide-react';
import { Badge, IconButton, SegmentedControl } from '../ui';

type ShadingMode = 'solid' | 'wireframe' | 'normals' | 'xray';

interface Props {
  url: string;
  filename: string;
}

export const MeshViewer: React.FC<Props> = ({ url, filename }) => {
  const mountRef = useRef<HTMLDivElement>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const meshGroupRef = useRef<THREE.Group | null>(null);
  const gridRef = useRef<THREE.GridHelper | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [shading, setShading] = useState<ShadingMode>('solid');
  const [autoRotate, setAutoRotate] = useState(true);
  const [showGrid, setShowGrid] = useState(true);
  const [stats, setStats] = useState<{ vertices: number; triangles: number; dims: string } | null>(null);

  const applyShading = (group: THREE.Group, mode: ShadingMode) => {
    group.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      if (mode === 'wireframe') {
        obj.material = new THREE.MeshBasicMaterial({ color: 0x38bdf8, wireframe: true });
      } else if (mode === 'normals') {
        obj.material = new THREE.MeshNormalMaterial({ flatShading: false });
      } else if (mode === 'xray') {
        obj.material = new THREE.MeshPhongMaterial({
          color: 0x38bdf8,
          transparent: true,
          opacity: 0.35,
          depthWrite: false,
          side: THREE.DoubleSide,
        });
      } else {
        obj.material = new THREE.MeshStandardMaterial({
          color: 0x60a5fa,
          metalness: 0.22,
          roughness: 0.38,
          side: THREE.DoubleSide,
        });
      }
    });
  };

  useEffect(() => {
    if (meshGroupRef.current) applyShading(meshGroupRef.current, shading);
  }, [shading]);

  useEffect(() => {
    if (controlsRef.current) controlsRef.current.autoRotate = autoRotate;
  }, [autoRotate]);

  useEffect(() => {
    if (gridRef.current) gridRef.current.visible = showGrid;
  }, [showGrid]);

  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;
    let disposed = false;
    let rafId = 0;
    setLoading(true);
    setError('');
    setStats(null);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0b1220);

    const w = el.clientWidth || 640;
    const h = el.clientHeight || 480;
    const camera = new THREE.PerspectiveCamera(45, w / h, 0.01, 10000);
    camera.position.set(3, 2.4, 3.6);
    cameraRef.current = camera;

    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(w, h);
    el.innerHTML = '';
    el.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.autoRotate = autoRotate;
    controls.autoRotateSpeed = 1.6;
    controlsRef.current = controls;

    // Studio scientific 3-point lighting
    scene.add(new THREE.AmbientLight(0xdbeafe, 0.65));
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.35);
    keyLight.position.set(6, 10, 8);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0x38bdf8, 0.65);
    rimLight.position.set(-8, -4, -6);
    scene.add(rimLight);

    const grid = new THREE.GridHelper(6, 18, 0x334155, 0x1e293b);
    grid.position.y = -1.2;
    grid.visible = showGrid;
    scene.add(grid);
    gridRef.current = grid;

    const group = new THREE.Group();
    scene.add(group);
    meshGroupRef.current = group;

    const finalizeObject = (obj: THREE.Object3D) => {
      if (disposed) return;
      group.add(obj);
      applyShading(group, shading);

      const box = new THREE.Box3().setFromObject(group);
      const size = new THREE.Vector3();
      const center = new THREE.Vector3();
      box.getSize(size);
      box.getCenter(center);

      const maxDim = Math.max(size.x, size.y, size.z) || 1;
      const scale = 2.4 / maxDim;
      group.position.sub(center.multiplyScalar(scale));
      group.scale.setScalar(scale);

      let verts = 0;
      let tris = 0;
      group.traverse((node) => {
        if (node instanceof THREE.Mesh) {
          const geo = node.geometry as THREE.BufferGeometry;
          if (!geo.attributes.normal) geo.computeVertexNormals();
          const pos = geo.attributes.position;
          if (pos) verts += pos.count;
          tris += geo.index ? Math.round(geo.index.count / 3) : Math.round((pos?.count || 0) / 3);
        }
      });
      setStats({
        vertices: verts,
        triangles: tris,
        dims: `${size.x.toFixed(2)} × ${size.y.toFixed(2)} × ${size.z.toFixed(2)}`,
      });
      setLoading(false);
    };

    const low = filename.toLowerCase();
    const onErr = (e: unknown) => {
      if (!disposed) {
        setError(`3D 网格加载失败：${e instanceof Error ? e.message : String(e)}`);
        setLoading(false);
      }
    };

    if (low.endsWith('.stl')) {
      new STLLoader().load(
        url,
        (geo) => finalizeObject(new THREE.Mesh(geo)),
        undefined,
        onErr,
      );
    } else if (low.endsWith('.ply')) {
      new PLYLoader().load(
        url,
        (geo) => finalizeObject(new THREE.Mesh(geo)),
        undefined,
        onErr,
      );
    } else if (low.endsWith('.obj')) {
      new OBJLoader().load(url, (obj) => finalizeObject(obj), undefined, onErr);
    } else if (low.endsWith('.glb') || low.endsWith('.gltf')) {
      new GLTFLoader().load(url, (gltf) => finalizeObject(gltf.scene), undefined, onErr);
    } else {
      onErr(new Error('Unsupported 3D mesh extension.'));
    }

    const ro = new ResizeObserver(() => {
      if (!el || disposed) return;
      const nw = el.clientWidth || 640;
      const nh = el.clientHeight || 480;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    });
    ro.observe(el);

    const animate = () => {
      if (disposed) return;
      rafId = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      ro.disconnect();
      controls.dispose();
      renderer.dispose();
    };
  }, [url, filename]);

  const setCameraPreset = (preset: 'iso' | 'front' | 'top') => {
    const cam = cameraRef.current;
    const ctrl = controlsRef.current;
    if (!cam || !ctrl) return;
    if (preset === 'iso') cam.position.set(3, 2.4, 3.6);
    if (preset === 'front') cam.position.set(0, 0.2, 4.5);
    if (preset === 'top') cam.position.set(0, 4.8, 0.01);
    ctrl.target.set(0, 0, 0);
    ctrl.update();
  };

  const handleSnapshot = () => {
    const r = rendererRef.current;
    if (!r) return;
    const a = document.createElement('a');
    a.href = r.domElement.toDataURL('image/png');
    a.download = `${filename.replace(/\.[^.]+$/, '')}_render.png`;
    a.click();
  };

  return (
    <div className="flex flex-col h-full min-h-[520px] space-y-2.5 text-[12.5px]">
      <div
        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2"
        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
      >
        <div className="flex items-center gap-2 flex-wrap">
          <Badge mono size="sm" icon={<Box className="h-3 w-3" />}>
            3D Mesh
          </Badge>
          {stats && (
            <span className="font-mono text-[12px] dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
              {stats.triangles.toLocaleString()} 面 · {stats.vertices.toLocaleString()} 顶点 · {stats.dims}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <SegmentedControl
            size="sm"
            appearance="quiet"
            ariaLabel="网格着色模式"
            value={shading}
            onChange={(v) => setShading(v as ShadingMode)}
            options={[
              { value: 'solid', label: 'Solid' },
              { value: 'wireframe', label: 'Wire' },
              { value: 'normals', label: 'Normals' },
              { value: 'xray', label: 'X-Ray' },
            ]}
          />
          <button
            type="button"
            onClick={() => setCameraPreset('iso')}
            className="dl-btn dl-btn-sm dl-btn-outline"
          >
            Iso
          </button>
          <button
            type="button"
            onClick={() => setCameraPreset('top')}
            className="dl-btn dl-btn-sm dl-btn-outline"
          >
            Top
          </button>
          <IconButton
            size="sm"
            variant="outline"
            active={autoRotate}
            label="自动旋转"
            icon={<RotateCw className="h-3.5 w-3.5" />}
            onClick={() => setAutoRotate((v) => !v)}
          />
          <IconButton
            size="sm"
            variant="outline"
            active={showGrid}
            label="切换网格"
            icon={<Grid className="h-3.5 w-3.5" />}
            onClick={() => setShowGrid((v) => !v)}
          />
          <IconButton
            size="sm"
            variant="outline"
            label="导出 PNG 渲染图"
            icon={<Camera className="h-3.5 w-3.5" />}
            onClick={handleSnapshot}
          />
        </div>
      </div>

      <div
        className="relative flex-1 min-h-[460px] rounded-xl overflow-hidden border bg-[#0b1220]"
        style={{ borderColor: 'var(--dl-border)' }}
      >
        {loading && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-[#0b1220]/90 text-zinc-200 gap-2">
            <Loader2 className="h-5 w-5 animate-spin" />
            <span>正在加载 3D 几何网格…</span>
          </div>
        )}
        {error && (
          <div
            className="absolute inset-0 z-10 flex items-center justify-center p-4 text-[13px]"
            style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-status-err)' }}
          >
            {error}
          </div>
        )}
        <div ref={mountRef} className="w-full h-full min-h-[460px]" />
      </div>
    </div>
  );
};
