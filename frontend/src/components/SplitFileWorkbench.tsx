import DOMPurify from 'dompurify';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Atom,
  Box,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Code2,
  Download,
  Eye,
  FileCode2,
  FilePlus,
  FileSpreadsheet,
  FileText,
  Folder,
  FolderArchive,
  FolderOpen,
  GitCompare,
  Image as ImageIcon,
  Layers,
  Loader2,
  MoreHorizontal,
  PanelLeft,
  Presentation,
  RefreshCw,
  Save,
  SlidersHorizontal,
  Terminal as TerminalIcon,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import { getWorkspacePdfPreviewUrl, probeR8Capabilities } from '../apiR8Platform';
import type { PptxPreviewData, WorkspaceChangesResponse, WorkspaceFileContent, WorkspaceFileItem } from '../types';
import { MarkdownRenderer } from './MarkdownRenderer';
import { LazyBoundary } from './LazyBoundary';
import { Badge, EmptyState, IconButton, SegmentedControl, useDialog } from './ui';

const MeshViewer = React.lazy(() => import('./viewers/MeshViewer').then((m) => ({ default: m.MeshViewer })));
const MoleculeViewer = React.lazy(() => import('./viewers/MoleculeViewer').then((m) => ({ default: m.MoleculeViewer })));
const VolumeViewer = React.lazy(() => import('./viewers/VolumeViewer').then((m) => ({ default: m.VolumeViewer })));
const WorkspaceTerminal = React.lazy(() =>
  import('./viewers/WorkspaceTerminal').then((m) => ({ default: m.WorkspaceTerminal })),
);

interface Props {
  conversationId: string;
  selectedPath: string | null;
  onSelectPath: (path: string | null) => void;
  onClose: () => void;
  refreshSignal: number;
  initialTab?: 'preview' | 'changes' | 'terminal';
}

const TablePreview: React.FC<{ content: string; isTsv: boolean }> = ({ content, isTsv }) => {
  const [filter, setFilter] = useState('');
  const { headers, rows, numericChart } = useMemo(() => {
    const sep = isTsv ? '\t' : ',';
    const lines = content.replace(/\r\n/g, '\n').split('\n').filter((l) => l.trim());
    if (!lines.length) return { headers: [] as string[], rows: [] as string[][], numericChart: null };
    const splitLine = (line: string) => line.split(sep).map((c) => c.trim().replace(/^"|"$/g, ''));
    const hdr = splitLine(lines[0]);
    const body = lines.slice(1, 301).map(splitLine);
    let chart: { labelCol: string; valCol: string; points: { label: string; value: number }[] } | null = null;
    for (let ci = 1; ci < hdr.length; ci++) {
      const pts = body
        .slice(0, 12)
        .map((r, ri) => ({ label: r[0] || `#${ri + 1}`, value: Number(r[ci]) }))
        .filter((p) => Number.isFinite(p.value));
      if (pts.length >= 2) {
        chart = { labelCol: hdr[0], valCol: hdr[ci], points: pts };
        break;
      }
    }
    return { headers: hdr, rows: body, numericChart: chart };
  }, [content, isTsv]);

  const filtered = rows.filter((r) => !filter.trim() || r.join(' ').toLowerCase().includes(filter.toLowerCase()));
  const maxVal = numericChart ? Math.max(...numericChart.points.map((p) => Math.abs(p.value)), 1) : 1;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[12.5px] dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
          {rows.length} 行 × {headers.length} 列
        </span>
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="筛选表格内容…"
          className="h-[30px] rounded-lg border px-2.5 text-[12.5px] w-48 outline-none dl-interactive focus:border-[var(--dl-border-strong)]"
          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
        />
      </div>

      {numericChart && (
        <div className="rounded-xl border p-3.5 space-y-2" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
          <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
            分布概览：{numericChart.valCol}（按 {numericChart.labelCol}）
          </div>
          <div className="space-y-1.5">
            {numericChart.points.map((pt, i) => (
              <div key={i} className="flex items-center gap-2.5 text-[12px]">
                <span className="w-24 truncate font-mono" style={{ color: 'var(--dl-text-secondary)' }}>
                  {pt.label}
                </span>
                <div className="flex-1 h-2 rounded-full overflow-hidden" style={{ background: 'var(--dl-subtle)' }}>
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${Math.max(4, (Math.abs(pt.value) / maxVal) * 100)}%`,
                      background: 'var(--dl-accent)',
                    }}
                  />
                </div>
                <span className="w-16 text-right font-mono dl-tabular" style={{ color: 'var(--dl-text)' }}>
                  {pt.value}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="overflow-auto max-h-[55vh] rounded-xl border" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
        <table className="dl-table">
          <thead className="sticky top-0" style={{ background: 'var(--dl-subtle)' }}>
            <tr>
              {headers.map((h, i) => (
                <th key={i}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((r, ri) => (
              <tr key={ri}>
                {headers.map((_, ci) => (
                  <td key={ci} className="font-mono whitespace-nowrap text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    {r[ci] ?? ''}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

const SequencePreview: React.FC<{ content: string }> = ({ content }) => {
  const entries = useMemo(() => {
    const blocks = content.split(/^>/m).filter((b) => b.trim());
    return blocks.map((b) => {
      const [header, ...rest] = b.split('\n');
      const seq = rest.join('').replace(/\s+/g, '').toUpperCase();
      const gc = seq.length ? (((seq.match(/[GC]/g) || []).length / seq.length) * 100).toFixed(1) : '0.0';
      return { header: header.trim(), seq, length: seq.length, gc };
    });
  }, [content]);

  const colorMap: Record<string, string> = {
    A: 'text-emerald-600 dark:text-emerald-400',
    T: 'text-rose-600 dark:text-rose-400',
    U: 'text-rose-600 dark:text-rose-400',
    G: 'text-amber-600 dark:text-amber-400',
    C: 'text-sky-600 dark:text-sky-400',
  };

  return (
    <div className="space-y-3">
      {entries.map((e, i) => (
        <div
          key={i}
          className="rounded-xl border p-3.5 space-y-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
        >
          <div className="flex items-center justify-between gap-2 text-[12.5px]">
            <span className="font-medium truncate" style={{ color: 'var(--dl-text)' }}>
              &gt;{e.header}
            </span>
            <span className="font-mono dl-tabular shrink-0 text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
              {e.length} bp/aa · GC {e.gc}%
            </span>
          </div>
          <div className="font-mono text-[12.5px] leading-relaxed break-all max-h-64 overflow-auto">
            {e.seq
              .slice(0, 4000)
              .split('')
              .map((ch, idx) => (
                <span key={idx} className={colorMap[ch] || ''}>
                  {ch}
                </span>
              ))}
          </div>
        </div>
      ))}
    </div>
  );
};

interface FileTreeNode {
  name: string;
  path: string;
  isDir: boolean;
  item?: WorkspaceFileItem;
  children: FileTreeNode[];
}

function buildWorkspaceFileTree(items: WorkspaceFileItem[]): FileTreeNode[] {
  const root: FileTreeNode[] = [];
  const dirMap = new Map<string, FileTreeNode>();

  const ensureDir = (dirPath: string): FileTreeNode => {
    const existing = dirMap.get(dirPath);
    if (existing) return existing;
    const parts = dirPath.split('/');
    const name = parts[parts.length - 1] || dirPath;
    const node: FileTreeNode = { name, path: dirPath, isDir: true, children: [] };
    dirMap.set(dirPath, node);
    if (parts.length > 1) {
      const parent = ensureDir(parts.slice(0, -1).join('/'));
      if (!parent.children.some((c) => c.path === node.path)) {
        parent.children.push(node);
      }
    } else if (!root.some((c) => c.path === node.path)) {
      root.push(node);
    }
    return node;
  };

  for (const item of items) {
    const norm = item.path.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
    if (!norm) continue;
    const parts = norm.split('/');
    const baseName = parts[parts.length - 1] || item.name || norm;
    if (item.is_dir) {
      const dirNode = ensureDir(norm);
      dirNode.item = item;
      continue;
    }
    const fileNode: FileTreeNode = {
      name: baseName,
      path: item.path,
      isDir: false,
      item,
      children: [],
    };
    if (parts.length > 1) {
      const parent = ensureDir(parts.slice(0, -1).join('/'));
      if (!parent.children.some((c) => c.path === fileNode.path)) {
        parent.children.push(fileNode);
      }
    } else if (!root.some((c) => c.path === fileNode.path)) {
      root.push(fileNode);
    }
  }

  const sortNodes = (nodes: FileTreeNode[]) => {
    nodes.sort((a, b) => {
      if (a.isDir !== b.isDir) return a.isDir ? -1 : 1;
      return a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
    });
    for (const n of nodes) {
      if (n.children.length > 0) sortNodes(n.children);
    }
  };
  sortNodes(root);
  return root;
}

export const SplitFileWorkbench: React.FC<Props> = ({
  conversationId,
  selectedPath,
  onSelectPath,
  onClose,
  refreshSignal,
  initialTab = 'preview',
}) => {
  const { confirm, prompt } = useDialog();
  const [files, setFiles] = useState<WorkspaceFileItem[]>([]);
  const [cwd, setCwd] = useState('');
  const [fileData, setFileData] = useState<WorkspaceFileContent | null>(null);
  const [pptxData, setPptxData] = useState<PptxPreviewData | null>(null);
  const [arrayData, setArrayData] = useState<Record<string, any> | null>(null);
  const [slideIdx, setSlideIdx] = useState(0);
  const [editMode, setEditMode] = useState(false);
  const [draft, setDraft] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  // Default collapse file tree when opening a specific file so wide CSVs/reports aren't squeezed
  const [showTree, setShowTree] = useState(!selectedPath);
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});
  const treePrefRef = useRef<'auto' | 'open' | 'closed'>('auto');
  const [activeTab, setActiveTab] = useState<'preview' | 'changes' | 'terminal'>(initialTab);
  const [changes, setChanges] = useState<WorkspaceChangesResponse | null>(null);
  const [changesLoading, setChangesLoading] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [pdfSafeReady, setPdfSafeReady] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const uploadInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let disposed = false;
    void probeR8Capabilities().then((caps) => {
      if (!disposed) setPdfSafeReady(caps.pdfSafe);
    });
    return () => {
      disposed = true;
    };
  }, []);

  const fileTree = useMemo(() => buildWorkspaceFileTree(files), [files]);

  // Auto-collapse file tree when opening a specific file from chat (unless user explicitly pinned it)
  useEffect(() => {
    if (selectedPath) {
      if (treePrefRef.current === 'auto') {
        setShowTree(false);
      }
      const parts = selectedPath.replace(/\\/g, '/').split('/');
      if (parts.length > 1) {
        setCollapsedDirs((prev) => {
          const next = { ...prev };
          for (let i = 1; i < parts.length; i++) {
            const ancestor = parts.slice(0, i).join('/');
            if (next[ancestor]) delete next[ancestor];
          }
          return next;
        });
      }
    }
  }, [selectedPath]);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  const loadChanges = async () => {
    setChangesLoading(true);
    try {
      const data = await api.getWorkspaceChanges(conversationId);
      setChanges(data);
    } catch {
      setChanges(null);
    } finally {
      setChangesLoading(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'changes') {
      void loadChanges();
    }
  }, [activeTab, conversationId, refreshSignal]);

  const loadTree = async () => {
    try {
      const res = await api.listFiles(conversationId);
      setFiles(res.items);
      setCwd(res.cwd);
      if (treePrefRef.current === 'auto') {
        setShowTree(!selectedPath && res.items.length > 0);
      }
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadTree();
  }, [conversationId, refreshSignal]);

  useEffect(() => {
    if (!selectedPath) {
      setFileData(null);
      setPptxData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setEditMode(false);
    setStatusMsg('');
    setPptxData(null);
    setArrayData(null);
    api
      .readFile(conversationId, selectedPath)
      .then(async (data) => {
        if (cancelled) return;
        setFileData(data);
        setDraft(data.content || '');
        setActiveTab('preview');
        if (data.preview_kind === 'pptx') {
          const prev = await api.pptxPreview(conversationId, selectedPath);
          if (!cancelled) {
            setPptxData(prev);
            setSlideIdx(0);
          }
        } else if (data.preview_kind === 'array') {
          const info = await api.arrayInfo(conversationId, selectedPath);
          if (!cancelled) setArrayData(info);
        }
      })
      .catch((e: any) => {
        if (!cancelled) setStatusMsg(e.message || '读取文件失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [conversationId, selectedPath, refreshSignal]);

  const handleSave = async () => {
    if (!selectedPath) return;
    setSaving(true);
    try {
      const updated = await api.writeFile(conversationId, selectedPath, draft);
      setFileData(updated);
      setStatusMsg('已保存');
      loadTree();
    } catch (e: any) {
      setStatusMsg(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleCreateFile = async () => {
    const name = await prompt({
      title: '新建工作区文件',
      description: '输入相对文件路径，如 notes/summary.md 或 scripts/exp.py',
      placeholder: 'notes/summary.md',
      confirmLabel: '创建',
    });
    if (!name?.trim()) return;
    await api.writeFile(conversationId, name.trim(), '');
    await loadTree();
    onSelectPath(name.trim());
    setEditMode(true);
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const saved = await api.uploadFile(conversationId, f);
    await loadTree();
    onSelectPath(saved.path);
    e.target.value = '';
  };

  const handleVectorizeCurrent = async () => {
    if (!selectedPath) return;
    setStatusMsg('正在本地转为 SVG…');
    try {
      const resp = await fetch(api.rawFileUrl(conversationId, selectedPath));
      const blob = await resp.blob();
      const file = new File([blob], fileData?.name || 'image.png');
      const res = await api.vectorizeImage(file, 10, selectedPath);
      if (res.job.result_files[0]) {
        const svgResp = await fetch(api.imageAssetUrl(res.job.result_files[0]));
        const svgText = await svgResp.text();
        const outPath = selectedPath.replace(/\.[^.]+$/, '') + '_vector.svg';
        await api.writeFile(conversationId, outPath, svgText);
        await loadTree();
        onSelectPath(outPath);
        setStatusMsg(`已生成：${outPath}`);
      }
    } catch (e: any) {
      setStatusMsg(`矢量化失败：${e.message}`);
    }
  };

  const handleSeedSamples = async () => {
    setSeeding(true);
    setMenuOpen(false);
    setStatusMsg('');
    try {
      const res = await api.seedSamples(conversationId);
      await loadTree();
      if (res.created.length > 0) {
        onSelectPath(res.created[0].path);
        setActiveTab('preview');
        setStatusMsg(`已生成 ${res.created.length} 个 3D 科学样例`);
      }
    } catch (e: any) {
      setStatusMsg(e.message || '生成样例失败');
    } finally {
      setSeeding(false);
    }
  };

  const iconFor = (item: WorkspaceFileItem) => {
    if (item.is_dir) return <Folder className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-warn)' }} />;
    if (item.preview_kind === 'molecule') return <Atom className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />;
    if (item.preview_kind === 'volume') return <Layers className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-info)' }} />;
    if (item.preview_kind === 'mesh') return <Box className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />;
    if (item.preview_kind === 'pptx') return <Presentation className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-warn)' }} />;
    if (item.preview_kind === 'svg' || item.preview_kind === 'image')
      return <ImageIcon className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-ok)' }} />;
    if (item.preview_kind === 'table' || item.preview_kind === 'array')
      return <FileSpreadsheet className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-info)' }} />;
    if (item.preview_kind === 'code' || item.preview_kind === 'latex')
      return <FileCode2 className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />;
    return <FileText className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />;
  };

  const renderTreeNodes = (nodes: FileTreeNode[], depth = 0): React.ReactNode =>
    nodes.map((node) => {
      if (node.isDir) {
        const isCollapsed = Boolean(collapsedDirs[node.path]);
        return (
          <div key={`dir:${node.path}`}>
            <button
              type="button"
              onClick={() =>
                setCollapsedDirs((prev) => ({ ...prev, [node.path]: !prev[node.path] }))
              }
              title={node.path}
              aria-expanded={!isCollapsed}
              style={{
                paddingLeft: `${6 + depth * 12}px`,
                color: 'var(--dl-text-secondary)',
              }}
              className="w-full flex items-center gap-1 pr-2 h-[27px] rounded-md text-[12.5px] text-left dl-interactive hover:bg-[var(--dl-hover)]"
            >
              {isCollapsed ? (
                <ChevronRight className="h-3 w-3 shrink-0 opacity-70" />
              ) : (
                <ChevronDown className="h-3 w-3 shrink-0 opacity-70" />
              )}
              {isCollapsed ? (
                <Folder className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-warn)' }} />
              ) : (
                <FolderOpen className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-status-warn)' }} />
              )}
              <span className="truncate font-medium">{node.name}</span>
            </button>
            {!isCollapsed && node.children.length > 0 && (
              <div className="space-y-px">{renderTreeNodes(node.children, depth + 1)}</div>
            )}
          </div>
        );
      }
      const item = node.item;
      const isSelected = selectedPath === node.path;
      return (
        <div
          key={`file:${node.path}`}
          title={node.path}
          className="group flex items-center justify-between rounded-md h-[27px] pr-1.5 text-[12.5px] cursor-pointer dl-interactive hover:bg-[var(--dl-hover)]"
          style={{
            paddingLeft: `${18 + depth * 12}px`,
            background: isSelected ? 'var(--dl-sel)' : undefined,
            color: isSelected ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
            fontWeight: isSelected ? 500 : 400,
          }}
          onClick={() => onSelectPath(node.path)}
        >
          <div className="flex items-center gap-1.5 min-w-0">
            {item ? iconFor(item) : <FileText className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />}
            <span className="truncate">{node.name}</span>
          </div>
          <IconButton
            size="xs"
            danger
            label={`删除 ${node.path}`}
            className="dl-hover-reveal"
            icon={<Trash2 className="h-3 w-3" />}
            onClick={async (e) => {
              e.stopPropagation();
              const ok = await confirm({
                title: `删除文件 ${node.path}？`,
                description: '删除后无法从工作区直接恢复。',
                confirmLabel: '确认删除',
                danger: true,
              });
              if (!ok) return;
              await api.deleteFile(conversationId, node.path);
              if (selectedPath === node.path) onSelectPath(null);
              loadTree();
            }}
          />
        </div>
      );
    });

  return (
    <div className="h-full flex flex-col" style={{ background: 'var(--dl-bg)' }}>
      <input ref={uploadInputRef} type="file" className="hidden" onChange={handleUpload} />

      {/* Minimal Dock Header (locked to 42px to align with global stage top bar) */}
      <div
        className="flex items-center justify-between gap-2 px-2.5 h-[42px] border-b shrink-0"
        style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-sidebar)' }}
      >
        <div className="flex items-center gap-1.5 min-w-0">
          <IconButton
            size="sm"
            active={showTree}
            label={showTree ? '隐藏文件目录' : '显示文件目录'}
            icon={<PanelLeft className="h-4 w-4" />}
            onClick={() => {
              const next = !showTree;
              treePrefRef.current = next ? 'open' : 'closed';
              setShowTree(next);
            }}
          />
          <SegmentedControl
            appearance="quiet"
            size="sm"
            ariaLabel="工作台标签页"
            value={activeTab}
            onChange={(v) => setActiveTab(v as 'preview' | 'changes' | 'terminal')}
            options={[
              { value: 'preview', label: '预览', icon: <Eye className="h-3.5 w-3.5" /> },
              {
                value: 'changes',
                label: '变更',
                icon: <GitCompare className="h-3.5 w-3.5" />,
                title: '查看工作区文件变更与 Git Diff (Ctrl+D)',
              },
              {
                value: 'terminal',
                label: '终端',
                icon: <TerminalIcon className="h-3.5 w-3.5" />,
                title: '内置科研终端 (Ctrl+J)',
              },
            ]}
          />
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <IconButton
            size="sm"
            label="新建文件"
            icon={<FilePlus className="h-4 w-4" />}
            onClick={handleCreateFile}
          />
          <IconButton
            size="sm"
            label="刷新工作区"
            icon={<RefreshCw className="h-3.5 w-3.5" />}
            onClick={loadTree}
          />
          <div ref={menuRef} className="relative">
            <IconButton
              size="sm"
              label="更多操作"
              active={menuOpen}
              icon={<MoreHorizontal className="h-4 w-4" />}
              onClick={() => setMenuOpen((v) => !v)}
            />
            {menuOpen && (
              <div
                role="menu"
                className="dl-popover absolute right-0 top-full mt-1.5 w-44 p-1 z-30 dl-hairline-list"
              >
                <button
                  type="button"
                  role="menuitem"
                  disabled={seeding}
                  onClick={handleSeedSamples}
                  className="w-full h-[30px] px-2.5 rounded-md flex items-center gap-2 text-[12.5px] text-left disabled:opacity-50"
                  style={{ color: 'var(--dl-text)' }}
                >
                  {seeding ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Atom className="h-3.5 w-3.5" />}
                  <span>生成 3D 科学样例</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    uploadInputRef.current?.click();
                  }}
                  className="w-full h-[30px] px-2.5 rounded-md flex items-center gap-2 text-[12.5px] text-left"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <Upload className="h-3.5 w-3.5" />
                  <span>上传本地文件</span>
                </button>
                <a
                  role="menuitem"
                  href={api.downloadZipUrl(conversationId)}
                  onClick={() => setMenuOpen(false)}
                  className="w-full h-[30px] px-2.5 rounded-md flex items-center gap-2 text-[12.5px] text-left"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <FolderArchive className="h-3.5 w-3.5" />
                  <span>下载工作区 ZIP</span>
                </a>
              </div>
            )}
          </div>
          <IconButton
            size="sm"
            label="关闭分屏"
            icon={<X className="h-4 w-4" />}
            onClick={onClose}
          />
        </div>
      </div>

      {/* Main Split Content */}
      <div className="flex-1 min-h-0 flex">
        {showTree && (
          <div
            className="w-48 border-r flex flex-col shrink-0"
            style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-sidebar)' }}
          >
            <div
              className="px-3 h-[34px] flex items-center text-[11.5px] font-medium truncate border-b"
              style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
              title={cwd}
            >
              工作区文件
            </div>
            <div
              className="flex-1 overflow-y-auto p-1.5 space-y-px"
              data-testid="workbench-file-tree"
            >
              {fileTree.length === 0 ? (
                <div className="text-[12px] py-6 px-2 text-center" style={{ color: 'var(--dl-text-muted)' }}>
                  暂无文件
                </div>
              ) : (
                renderTreeNodes(fileTree)
              )}
            </div>
          </div>
        )}

        {/* Viewer Body */}
        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          {fileData && activeTab === 'preview' && (
            <div
              className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 border-b text-[12.5px]"
              style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-card)' }}
            >
              <div className="flex items-center gap-2 min-w-0">
                <Badge mono size="sm">
                  {fileData.preview_kind}
                </Badge>
                <span className="truncate font-medium" style={{ color: 'var(--dl-text)' }}>
                  {fileData.name}
                </span>
                <span className="dl-tabular text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {(fileData.size / 1024).toFixed(1)} KB
                </span>
                {statusMsg && (
                  <span className="text-[12px]" style={{ color: 'var(--dl-status-ok)' }}>
                    {statusMsg}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                {fileData.content !== undefined && (
                  <button
                    type="button"
                    onClick={() => setEditMode((v) => !v)}
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    {editMode ? <Eye className="h-3.5 w-3.5" /> : <Code2 className="h-3.5 w-3.5" />}
                    <span>{editMode ? '预览' : '源码'}</span>
                  </button>
                )}
                {editMode && (
                  <button
                    type="button"
                    onClick={handleSave}
                    disabled={saving}
                    className="dl-btn dl-btn-sm dl-btn-primary"
                  >
                    <Save className="h-3.5 w-3.5" />
                    <span>{saving ? '保存中' : '保存'}</span>
                  </button>
                )}
                {fileData.preview_kind === 'markdown' && fileData.content && (
                  <button
                    type="button"
                    onClick={() =>
                      api.exportMarkdown(fileData.content || '', 'docx', fileData.name.replace(/\.[^.]+$/, ''))
                    }
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>Word</span>
                  </button>
                )}
                {fileData.preview_kind === 'image' && (
                  <button
                    type="button"
                    onClick={handleVectorizeCurrent}
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <SlidersHorizontal className="h-3.5 w-3.5" />
                    <span>转 SVG</span>
                  </button>
                )}
                <a
                  href={api.rawFileUrl(conversationId, fileData.path, true)}
                  className="dl-btn dl-btn-sm dl-btn-outline"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>下载</span>
                </a>
              </div>
            </div>
          )}

          <div className={activeTab === 'terminal' ? 'flex-1 min-h-0 flex flex-col' : 'flex-1 overflow-auto p-4'}>
            {activeTab === 'terminal' ? (
              <LazyBoundary label="工作区终端">
                <WorkspaceTerminal conversationId={conversationId} onCommandComplete={() => loadTree()} />
              </LazyBoundary>
            ) : activeTab === 'changes' ? (
              <div className="space-y-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-[13px]">
                    <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                      {changes?.mode === 'git' ? `Git 变更 (${changes.branch || 'HEAD'})` : '工作区文件变更'}
                    </span>
                    <span className="text-[12px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                      {changes?.files.length || 0} 个文件
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void loadChanges()}
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <RefreshCw className={`h-3 w-3 ${changesLoading ? 'animate-spin' : ''}`} />
                    <span>刷新</span>
                  </button>
                </div>

                {changesLoading && !changes ? (
                  <div className="py-12 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                    <Loader2 className="h-4 w-4 animate-spin" /> 正在扫描工作区变更…
                  </div>
                ) : !changes || changes.files.length === 0 ? (
                  <EmptyState
                    compact
                    icon={<GitCompare className="h-6 w-6" />}
                    title="当前工作区尚无改动文件"
                    description="运行代码、生成科研图表或修改 LaTeX 后将自动在此追踪。"
                  />
                ) : (
                  <>
                    <div
                      className="rounded-xl border overflow-hidden dl-hairline-list"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      {changes.files.map((f) => {
                        const variant = f.status.includes('D')
                          ? 'err'
                          : f.status.includes('A') || f.status.includes('?')
                            ? 'ok'
                            : 'warn';
                        return (
                          <button
                            key={f.path}
                            type="button"
                            onClick={() => {
                              onSelectPath(f.path);
                              setActiveTab('preview');
                            }}
                            className="w-full flex items-center justify-between gap-2 px-3 py-2 text-left"
                          >
                            <span className="flex items-center gap-2 min-w-0">
                              <Badge variant={variant} mono size="sm">
                                {f.status}
                              </Badge>
                              <span className="text-[12.5px] font-mono truncate" style={{ color: 'var(--dl-text)' }}>
                                {f.path}
                              </span>
                            </span>
                            {f.size > 0 && (
                              <span className="text-[11.5px] font-mono dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                                {(f.size / 1024).toFixed(1)} KB
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    {changes.diff && (
                      <div
                        className="rounded-xl border overflow-hidden"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div
                          className="px-3.5 py-2 border-b text-[11.5px] font-mono"
                          style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
                        >
                          Unified Diff
                        </div>
                        <pre
                          className="p-3.5 text-[12px] leading-relaxed font-mono overflow-x-auto max-h-[52vh]"
                          style={{ backgroundColor: 'var(--dl-code-bg)' }}
                        >
                          {changes.diff.split('\n').map((line, i) => {
                            const cls =
                              line.startsWith('+') && !line.startsWith('+++')
                                ? 'text-emerald-700 dark:text-emerald-300 bg-emerald-500/10 block'
                                : line.startsWith('-') && !line.startsWith('---')
                                  ? 'text-rose-700 dark:text-rose-300 bg-rose-500/10 block'
                                  : line.startsWith('@@')
                                    ? 'text-sky-600 dark:text-sky-400 block'
                                    : 'block';
                            return (
                              <span key={i} className={cls}>
                                {line || ' '}
                              </span>
                            );
                          })}
                        </pre>
                      </div>
                    )}
                  </>
                )}
              </div>
            ) : loading ? (
              <div className="h-full flex items-center justify-center text-[13px] gap-2" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-4 w-4 animate-spin" /> 正在加载文件…
              </div>
            ) : !fileData ? (
              <div className="h-full flex items-center justify-center">
                <EmptyState
                  icon={<Atom className="h-8 w-8" />}
                  title="科学文件与 3D 可视化工作台"
                  description="支持 Mol* 分子结构、医学体数据 MPR 切面、Three.js 网格、Markdown 公式图表、PPTX 幻灯片、SVG 矢量与表格。"
                  action={
                    <button
                      type="button"
                      onClick={handleSeedSamples}
                      disabled={seeding}
                      className="dl-btn dl-btn-outline h-[32px] px-3.5"
                    >
                      {seeding ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Box className="h-3.5 w-3.5" />}
                      <span>生成 3D 科学样例</span>
                    </button>
                  }
                />
              </div>
            ) : editMode ? (
              <textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                className="w-full h-full min-h-[60vh] font-mono text-[13px] leading-relaxed rounded-xl border p-3.5 outline-none focus:border-[var(--dl-border-strong)]"
                style={{
                  background: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border)',
                  color: 'var(--dl-text)',
                }}
              />
            ) : fileData.preview_kind === 'molecule' ? (
              <LazyBoundary label="分子三维视图">
                <MoleculeViewer url={api.rawFileUrl(conversationId, fileData.path)} filename={fileData.name} />
              </LazyBoundary>
            ) : fileData.preview_kind === 'volume' ? (
              <LazyBoundary label="体数据三维视图">
                <VolumeViewer conversationId={conversationId} path={fileData.path} />
              </LazyBoundary>
            ) : fileData.preview_kind === 'mesh' ? (
              <LazyBoundary label="网格三维视图">
                <MeshViewer url={api.rawFileUrl(conversationId, fileData.path)} filename={fileData.name} />
              </LazyBoundary>
            ) : fileData.preview_kind === 'array' && arrayData ? (
              <pre
                className="font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap rounded-xl border p-3.5"
                style={{ background: 'var(--dl-code-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                {JSON.stringify(arrayData, null, 2)}
              </pre>
            ) : fileData.preview_kind === 'markdown' ? (
              <MarkdownRenderer content={fileData.content || ''} />
            ) : fileData.preview_kind === 'pptx' && pptxData ? (
              <div className="space-y-3.5">
                <div className="flex items-center justify-between text-[12.5px]">
                  <span className="dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                    第 {slideIdx + 1} / {pptxData.slide_count} 页
                  </span>
                  <div className="flex items-center gap-1">
                    <IconButton
                      size="sm"
                      variant="outline"
                      label="上一页"
                      disabled={slideIdx <= 0}
                      icon={<ChevronLeft className="h-4 w-4" />}
                      onClick={() => setSlideIdx((i) => Math.max(0, i - 1))}
                    />
                    <IconButton
                      size="sm"
                      variant="outline"
                      label="下一页"
                      disabled={slideIdx >= pptxData.slide_count - 1}
                      icon={<ChevronRight className="h-4 w-4" />}
                      onClick={() => setSlideIdx((i) => Math.min(pptxData.slide_count - 1, i + 1))}
                    />
                  </div>
                </div>
                {pptxData.slides[slideIdx] && (
                  <>
                    <div
                      className="w-full rounded-xl overflow-hidden border bg-white [&>svg]:w-full [&>svg]:h-auto"
                      style={{ borderColor: 'var(--dl-border)' }}
                      dangerouslySetInnerHTML={{
                        __html: DOMPurify.sanitize(pptxData.slides[slideIdx].svg, {
                          USE_PROFILES: { svg: true, svgFilters: true },
                        }),
                      }}
                    />
                    {pptxData.slides[slideIdx].notes && (
                      <div
                        className="rounded-xl border p-3.5 text-[13px]"
                        style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div className="font-medium mb-1">演讲备注</div>
                        <div style={{ color: 'var(--dl-text-secondary)' }}>{pptxData.slides[slideIdx].notes}</div>
                      </div>
                    )}
                    <div className="flex gap-2 overflow-x-auto pb-2">
                      {pptxData.slides.map((s, idx) => (
                        <button
                          key={s.index}
                          type="button"
                          onClick={() => setSlideIdx(idx)}
                          className="w-28 shrink-0 rounded-lg overflow-hidden border-2 dl-interactive"
                          style={{
                            borderColor: idx === slideIdx ? 'var(--dl-accent)' : 'var(--dl-border)',
                            opacity: idx === slideIdx ? 1 : 0.72,
                          }}
                        >
                          <div
                            className="bg-white [&>svg]:w-full [&>svg]:h-auto pointer-events-none"
                            dangerouslySetInnerHTML={{
                              __html: DOMPurify.sanitize(s.svg, { USE_PROFILES: { svg: true, svgFilters: true } }),
                            }}
                          />
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </div>
            ) : fileData.preview_kind === 'svg' ? (
              <div className="space-y-3">
                <div
                  className="rounded-xl border bg-white p-5 overflow-auto flex items-center justify-center [&>svg]:max-w-full [&>svg]:h-auto"
                  style={{ borderColor: 'var(--dl-border)' }}
                  dangerouslySetInnerHTML={{
                    __html: DOMPurify.sanitize(fileData.content || '', { USE_PROFILES: { svg: true, svgFilters: true } }),
                  }}
                />
                <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  点击顶部「源码」即可直接编辑 SVG 路径与样式并实时保存。
                </div>
              </div>
            ) : fileData.preview_kind === 'image' ? (
              <div
                className="rounded-xl border p-4 flex justify-center"
                style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
              >
                <img
                  src={api.rawFileUrl(conversationId, fileData.path)}
                  alt={fileData.name}
                  className="max-w-full max-h-[70vh] rounded-lg object-contain"
                />
              </div>
            ) : fileData.preview_kind === 'pdf' ? (
              (() => {
                const pdfPreviewUrl = pdfSafeReady
                  ? getWorkspacePdfPreviewUrl(fileData.path, conversationId)
                  : api.rawFileUrl(conversationId, fileData.path);
                return (
                  <div
                    className="rounded-xl border overflow-hidden flex flex-col"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                  >
                    <div
                      className="px-3 py-1.5 border-b flex flex-wrap items-center justify-between gap-2 text-[12px]"
                      style={{
                        borderColor: 'var(--dl-border-soft)',
                        backgroundColor: 'var(--dl-card)',
                        color: 'var(--dl-text-secondary)',
                      }}
                    >
                      <span>
                        {pdfSafeReady
                          ? 'PDF 安全预览模式（避免沙盒策略阻断）。'
                          : '若浏览器拦截内嵌 PDF 预览，可使用右侧按钮在新标签页打开或下载。'}
                      </span>
                      <a
                        href={pdfPreviewUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        <span>新标签页打开</span>
                      </a>
                    </div>
                    <iframe
                      src={pdfPreviewUrl}
                      title={fileData.name}
                      className="w-full h-[72vh] border-0"
                      style={{ backgroundColor: 'var(--dl-subtle)' }}
                    />
                  </div>
                );
              })()
            ) : fileData.preview_kind === 'table' ? (
              <TablePreview content={fileData.content || ''} isTsv={fileData.name.toLowerCase().endsWith('.tsv')} />
            ) : fileData.preview_kind === 'sequence' ? (
              <SequencePreview content={fileData.content || ''} />
            ) : (
              <pre
                className="font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap break-words rounded-xl border p-3.5"
                style={{ background: 'var(--dl-code-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                {fileData.content || '(二进制文件，请点击右上角下载)'}
              </pre>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
