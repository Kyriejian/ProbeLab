import DOMPurify from 'dompurify';
import React, { useEffect, useMemo, useState } from 'react';
import {
  Atom,
  Box,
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
  Image as ImageIcon,
  Layers,
  Loader2,
  PanelLeft,
  Presentation,
  RefreshCw,
  Save,
  Sparkles,
  Terminal as TerminalIcon,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { PptxPreviewData, WorkspaceFileContent, WorkspaceFileItem } from '../types';
import { MarkdownRenderer } from './MarkdownRenderer';
import { MeshViewer } from './viewers/MeshViewer';
import { MoleculeViewer } from './viewers/MoleculeViewer';
import { VolumeViewer } from './viewers/VolumeViewer';
import { WorkspaceTerminal } from './viewers/WorkspaceTerminal';

interface Props {
  conversationId: string;
  selectedPath: string | null;
  onSelectPath: (path: string | null) => void;
  onClose: () => void;
  refreshSignal: number;
  initialTab?: 'preview' | 'terminal';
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
        <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
          {rows.length} 行 × {headers.length} 列
        </span>
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="筛选表格内容…"
          className="rounded-xl border px-3 py-1.5 text-[13.5px] w-48 outline-none"
          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
        />
      </div>

      {numericChart && (
        <div className="dl-card rounded-2xl p-4 space-y-2.5">
          <div className="text-[13.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
            分布概览：{numericChart.valCol}（按 {numericChart.labelCol}）
          </div>
          <div className="space-y-2">
            {numericChart.points.map((pt, i) => (
              <div key={i} className="flex items-center gap-2.5 text-[13px]">
                <span className="w-24 truncate font-mono" style={{ color: 'var(--dl-text-secondary)' }}>
                  {pt.label}
                </span>
                <div className="flex-1 h-3 rounded-full overflow-hidden" style={{ background: 'var(--dl-subtle)' }}>
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${Math.max(4, (Math.abs(pt.value) / maxVal) * 100)}%`,
                      background: 'var(--dl-accent)',
                    }}
                  />
                </div>
                <span className="w-16 text-right font-mono" style={{ color: 'var(--dl-text)' }}>
                  {pt.value}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="overflow-auto max-h-[55vh] rounded-2xl border" style={{ borderColor: 'var(--dl-border)' }}>
        <table className="w-full text-[13.5px] border-collapse">
          <thead className="sticky top-0" style={{ background: 'var(--dl-subtle)', color: 'var(--dl-text)' }}>
            <tr>
              {headers.map((h, i) => (
                <th
                  key={i}
                  className="border-b px-3.5 py-2.5 text-left font-semibold whitespace-nowrap"
                  style={{ borderColor: 'var(--dl-border)' }}
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((r, ri) => (
              <tr key={ri} className="hover:bg-[var(--dl-hover)]">
                {headers.map((_, ci) => (
                  <td
                    key={ci}
                    className="border-b px-3.5 py-2 font-mono whitespace-nowrap"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                  >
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
    <div className="space-y-4">
      {entries.map((e, i) => (
        <div key={i} className="dl-card rounded-2xl p-4 space-y-2">
          <div className="flex items-center justify-between gap-2 text-[13.5px]">
            <span className="font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
              &gt;{e.header}
            </span>
            <span className="font-mono shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
              {e.length} bp/aa · GC {e.gc}%
            </span>
          </div>
          <div className="font-mono text-[13px] leading-relaxed break-all max-h-64 overflow-auto">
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

export const SplitFileWorkbench: React.FC<Props> = ({
  conversationId,
  selectedPath,
  onSelectPath,
  onClose,
  refreshSignal,
  initialTab = 'preview',
}) => {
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
  const [showTree, setShowTree] = useState(true);
  const [activeTab, setActiveTab] = useState<'preview' | 'terminal'>(initialTab);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);

  const loadTree = async () => {
    try {
      const res = await api.listFiles(conversationId);
      setFiles(res.items);
      setCwd(res.cwd);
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
    const name = window.prompt('输入新建文件路径（如 notes/summary.md 或 scripts/exp.py）：');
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
    if (item.is_dir) return <Folder className="h-4 w-4 text-amber-500 shrink-0" />;
    if (item.preview_kind === 'molecule') return <Atom className="h-4 w-4 text-emerald-500 shrink-0" />;
    if (item.preview_kind === 'volume') return <Layers className="h-4 w-4 text-sky-500 shrink-0" />;
    if (item.preview_kind === 'mesh') return <Box className="h-4 w-4 text-indigo-500 shrink-0" />;
    if (item.preview_kind === 'pptx') return <Presentation className="h-4 w-4 text-amber-500 shrink-0" />;
    if (item.preview_kind === 'svg' || item.preview_kind === 'image') return <ImageIcon className="h-4 w-4 text-emerald-500 shrink-0" />;
    if (item.preview_kind === 'table' || item.preview_kind === 'array') return <FileSpreadsheet className="h-4 w-4 text-cyan-500 shrink-0" />;
    if (item.preview_kind === 'code' || item.preview_kind === 'latex') return <FileCode2 className="h-4 w-4 text-violet-500 shrink-0" />;
    return <FileText className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />;
  };

  return (
    <div className="h-full flex flex-col" style={{ background: 'var(--dl-bg)' }}>
      {/* Clean Minimal Header Bar */}
      <div
        className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 border-b"
        style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-sidebar)' }}
      >
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={() => setShowTree((v) => !v)}
            className="h-8 w-8 rounded-lg flex items-center justify-center transition hover:bg-[var(--dl-hover)] shrink-0"
            style={{ color: showTree ? 'var(--dl-text)' : 'var(--dl-text-muted)' }}
            title={showTree ? '隐藏文件目录' : '显示文件目录'}
          >
            <PanelLeft className="h-4 w-4" />
          </button>

          <div
            className="inline-flex rounded-xl p-0.5 text-[13px] shrink-0 border"
            style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
          >
            <button
              type="button"
              onClick={() => setActiveTab('preview')}
              className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1 whitespace-nowrap transition"
              style={{
                background: activeTab === 'preview' ? 'var(--dl-card)' : 'transparent',
                color: activeTab === 'preview' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                fontWeight: activeTab === 'preview' ? 500 : 400,
              }}
            >
              <Eye className="h-3.5 w-3.5 shrink-0" /> 科学预览
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('terminal')}
              className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1 whitespace-nowrap transition"
              style={{
                background: activeTab === 'terminal' ? 'var(--dl-card)' : 'transparent',
                color: activeTab === 'terminal' ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                fontWeight: activeTab === 'terminal' ? 500 : 400,
              }}
            >
              <TerminalIcon className="h-3.5 w-3.5 shrink-0" /> 终端
            </button>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={handleSeedSamples}
            disabled={seeding}
            className="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[13px] whitespace-nowrap transition hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            title="生成 PDB 分子 + NIfTI 医学体数据 + STL 3D 网格样例"
          >
            {seeding ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Atom className="h-3.5 w-3.5" />}
            3D 样例
          </button>
          <button
            type="button"
            onClick={handleCreateFile}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
            title="新建文件"
          >
            <FilePlus className="h-4 w-4" />
          </button>
          <label
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)] cursor-pointer"
            style={{ color: 'var(--dl-text-secondary)' }}
            title="上传文件"
          >
            <Upload className="h-4 w-4" />
            <input type="file" className="hidden" onChange={handleUpload} />
          </label>
          <a
            href={api.downloadZipUrl(conversationId)}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
            title="下载工作区 ZIP"
          >
            <FolderArchive className="h-4 w-4" />
          </a>
          <button
            type="button"
            onClick={loadTree}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
            title="刷新"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
            title="关闭分屏"
          >
            <X className="h-4 w-4" />
          </button>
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
              className="px-3 py-2 text-[12px] font-mono truncate border-b"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
              title={cwd}
            >
              工作区文件
            </div>
            <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
              {files.length === 0 ? (
                <div className="text-[13px] p-3 text-center" style={{ color: 'var(--dl-text-muted)' }}>
                  暂无文件
                </div>
              ) : (
                files.map((item) => (
                  <div
                    key={item.path}
                    className="group flex items-center justify-between rounded-xl px-2.5 py-2 text-[13.5px] cursor-pointer transition hover:bg-[var(--dl-hover)]"
                    style={{
                      background: selectedPath === item.path ? 'var(--dl-accent-soft)' : undefined,
                      color: selectedPath === item.path ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                      fontWeight: selectedPath === item.path ? 500 : 400,
                    }}
                    onClick={() => !item.is_dir && onSelectPath(item.path)}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {iconFor(item)}
                      <span className="truncate">{item.path}</span>
                    </div>
                    {!item.is_dir && (
                      <button
                        type="button"
                        onClick={async (e) => {
                          e.stopPropagation();
                          if (!window.confirm(`确认删除 ${item.path}？`)) return;
                          await api.deleteFile(conversationId, item.path);
                          if (selectedPath === item.path) onSelectPath(null);
                          loadTree();
                        }}
                        className="opacity-0 group-hover:opacity-100 p-0.5 hover:text-rose-500"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* Viewer Body */}
        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          {fileData && activeTab === 'preview' && (
            <div
              className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-b text-[13px]"
              style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-card)' }}
            >
              <div className="flex items-center gap-2 min-w-0">
                <span
                  className="rounded-md px-2 py-0.5 font-mono text-[12px] uppercase"
                  style={{ background: 'var(--dl-subtle)', color: 'var(--dl-text)' }}
                >
                  {fileData.preview_kind}
                </span>
                <span className="truncate font-medium" style={{ color: 'var(--dl-text)' }}>
                  {fileData.name}
                </span>
                <span style={{ color: 'var(--dl-text-muted)' }}>{(fileData.size / 1024).toFixed(1)} KB</span>
                {statusMsg && <span className="text-emerald-600 dark:text-emerald-400">{statusMsg}</span>}
              </div>
              <div className="flex items-center gap-1.5">
                {fileData.content !== undefined && (
                  <button
                    type="button"
                    onClick={() => setEditMode((v) => !v)}
                    className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)' }}
                  >
                    {editMode ? <Eye className="h-3.5 w-3.5" /> : <Code2 className="h-3.5 w-3.5" />}
                    {editMode ? '预览' : '源码'}
                  </button>
                )}
                {editMode && (
                  <button
                    type="button"
                    onClick={handleSave}
                    disabled={saving}
                    className="inline-flex items-center gap-1 rounded-lg px-3 py-1 font-medium"
                    style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? '保存中' : '保存'}
                  </button>
                )}
                {fileData.preview_kind === 'markdown' && fileData.content && (
                  <button
                    type="button"
                    onClick={() =>
                      api.exportMarkdown(fileData.content || '', 'docx', fileData.name.replace(/\.[^.]+$/, ''))
                    }
                    className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)' }}
                  >
                    <Download className="h-3.5 w-3.5" /> Word
                  </button>
                )}
                {fileData.preview_kind === 'image' && (
                  <button
                    type="button"
                    onClick={handleVectorizeCurrent}
                    className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)' }}
                  >
                    <Sparkles className="h-3.5 w-3.5" /> 转 SVG
                  </button>
                )}
                <a
                  href={api.rawFileUrl(conversationId, fileData.path, true)}
                  className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border-strong)' }}
                >
                  <Download className="h-3.5 w-3.5" /> 下载
                </a>
              </div>
            </div>
          )}

          <div className="flex-1 overflow-auto p-5">
            {activeTab === 'terminal' ? (
              <WorkspaceTerminal conversationId={conversationId} onCommandComplete={() => loadTree()} />
            ) : loading ? (
              <div className="h-full flex items-center justify-center text-[14px] gap-2" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-4 w-4 animate-spin" /> 正在加载文件…
              </div>
            ) : !fileData ? (
              <div className="h-full flex flex-col items-center justify-center text-center gap-4 p-6">
                <Atom className="h-10 w-10 opacity-30" style={{ color: 'var(--dl-text)' }} />
                <div className="space-y-1.5 max-w-md">
                  <div className="text-[16px] font-medium" style={{ color: 'var(--dl-text)' }}>
                    科学文件与 3D 可视化工作台
                  </div>
                  <div className="text-[13.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                    支持 Mol* 3D 分子结构、医学体数据 MPR 切面、Three.js 3D 网格、Markdown 公式图表、PPTX 幻灯片、SVG 矢量、表格与内置 xterm 终端。
                  </div>
                </div>
                <button
                  type="button"
                  onClick={handleSeedSamples}
                  disabled={seeding}
                  className="inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-[14px] font-medium transition hover:opacity-90"
                  style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  {seeding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                  生成 3D 分子 / 医学体数据 / 网格示例
                </button>
              </div>
            ) : editMode ? (
              <textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                className="w-full h-full min-h-[60vh] font-mono text-[13.5px] leading-relaxed rounded-2xl border p-4 outline-none"
                style={{
                  background: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border-strong)',
                  color: 'var(--dl-text)',
                }}
              />
            ) : fileData.preview_kind === 'molecule' ? (
              <MoleculeViewer url={api.rawFileUrl(conversationId, fileData.path)} filename={fileData.name} />
            ) : fileData.preview_kind === 'volume' ? (
              <VolumeViewer conversationId={conversationId} path={fileData.path} />
            ) : fileData.preview_kind === 'mesh' ? (
              <MeshViewer url={api.rawFileUrl(conversationId, fileData.path)} filename={fileData.name} />
            ) : fileData.preview_kind === 'array' && arrayData ? (
              <pre
                className="font-mono text-[13px] leading-relaxed whitespace-pre-wrap rounded-2xl border p-4"
                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                {JSON.stringify(arrayData, null, 2)}
              </pre>
            ) : fileData.preview_kind === 'markdown' ? (
              <MarkdownRenderer content={fileData.content || ''} />
            ) : fileData.preview_kind === 'pptx' && pptxData ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between text-[13.5px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>
                    第 {slideIdx + 1} / {pptxData.slide_count} 页
                  </span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={slideIdx <= 0}
                      onClick={() => setSlideIdx((i) => Math.max(0, i - 1))}
                      className="rounded-lg border p-1.5 disabled:opacity-40"
                      style={{ borderColor: 'var(--dl-border-strong)' }}
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      disabled={slideIdx >= pptxData.slide_count - 1}
                      onClick={() => setSlideIdx((i) => Math.min(pptxData.slide_count - 1, i + 1))}
                      className="rounded-lg border p-1.5 disabled:opacity-40"
                      style={{ borderColor: 'var(--dl-border-strong)' }}
                    >
                      <ChevronRight className="h-4 w-4" />
                    </button>
                  </div>
                </div>
                {pptxData.slides[slideIdx] && (
                  <>
                    <div
                      className="w-full rounded-2xl overflow-hidden border shadow-sm bg-white [&>svg]:w-full [&>svg]:h-auto"
                      style={{ borderColor: 'var(--dl-border-strong)' }}
                      dangerouslySetInnerHTML={{
                        __html: DOMPurify.sanitize(pptxData.slides[slideIdx].svg, { USE_PROFILES: { svg: true, svgFilters: true } }),
                      }}
                    />
                    {pptxData.slides[slideIdx].notes && (
                      <div className="dl-card rounded-2xl p-4 text-[13.5px]">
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
                          className="w-28 shrink-0 rounded-xl overflow-hidden border-2 transition"
                          style={{
                            borderColor: idx === slideIdx ? 'var(--dl-accent)' : 'var(--dl-border)',
                            opacity: idx === slideIdx ? 1 : 0.7,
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
                  className="rounded-2xl border bg-white p-5 overflow-auto flex items-center justify-center [&>svg]:max-w-full [&>svg]:h-auto"
                  style={{ borderColor: 'var(--dl-border-strong)' }}
                  dangerouslySetInnerHTML={{
                    __html: DOMPurify.sanitize(fileData.content || '', { USE_PROFILES: { svg: true, svgFilters: true } }),
                  }}
                />
                <div className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                  点击顶部「源码」即可直接编辑 SVG 路径与样式并实时保存。
                </div>
              </div>
            ) : fileData.preview_kind === 'image' ? (
              <div className="dl-card rounded-2xl p-4 flex justify-center">
                <img
                  src={api.rawFileUrl(conversationId, fileData.path)}
                  alt={fileData.name}
                  className="max-w-full max-h-[70vh] rounded-xl object-contain"
                />
              </div>
            ) : fileData.preview_kind === 'pdf' ? (
              <iframe
                src={api.rawFileUrl(conversationId, fileData.path)}
                title={fileData.name}
                className="w-full h-[75vh] rounded-2xl border bg-white"
                style={{ borderColor: 'var(--dl-border)' }}
              />
            ) : fileData.preview_kind === 'table' ? (
              <TablePreview content={fileData.content || ''} isTsv={fileData.name.toLowerCase().endsWith('.tsv')} />
            ) : fileData.preview_kind === 'sequence' ? (
              <SequencePreview content={fileData.content || ''} />
            ) : (
              <pre
                className="font-mono text-[13px] leading-relaxed whitespace-pre-wrap break-words rounded-2xl border p-4"
                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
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
