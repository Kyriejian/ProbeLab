import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  BookOpen,
  Calendar,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  Download,
  Eye,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Layers,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  Shield,
  ShieldAlert,
  Trash2,
  Upload,
  X,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import { useDialog } from '../components/ui';
import type {
  BibVerificationEntry,
  PaperBibSearchHit,
  PaperCompileResult,
  PaperFigure,
  PaperProject,
  PaperSubfigure,
  PublicConfig,
  VenueItem,
} from '../types';

interface Props {
  projectId: string;
  config: PublicConfig | null;
  busy: boolean;
  initialTopic?: string;
  onConsumeInitialTopic?: () => void;
  initialPaperId?: string;
  initialTab?: StudioTab;
  initialFigureId?: string;
  onConsumeInitialTarget?: () => void;
  onShowToast: (msg: string) => void;
  onLaunchPaperTask: (payload: {
    venue: VenueItem;
    action: 'draft' | 'adapt';
    topic: string;
    files: File[];
  }) => void;
  onOpenHandoffConversation?: (payload: {
    conversationId: string;
    prompt: string;
    copiedFiles: string[];
  }) => void;
}

type StudioTab = 'setup' | 'figures' | 'write' | 'audit';

/** Brace-balanced BibTeX entry replacer (immune to nested {{...}}, indentation, or single-line blocks). */
function replaceBibEntry(bibText: string, key: string, replacement: string): string {
  const esc = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const headerRe = new RegExp(`@[A-Za-z]+\\s*([{(])\\s*${esc}\\s*,`, 'g');
  const m = headerRe.exec(bibText);
  if (!m) {
    return `${bibText.trim() ? `${bibText.trim()}\n\n` : ''}${replacement.trim()}\n`;
  }
  const openCh = m[1];
  const closeCh = openCh === '{' ? '}' : ')';
  const start = m.index;
  const openIdx = bibText.indexOf(openCh, start);
  let depth = 0;
  let end = bibText.length;
  for (let i = openIdx; i < bibText.length; i++) {
    const ch = bibText[i];
    if (ch === openCh) depth += 1;
    else if (ch === closeCh) {
      depth -= 1;
      if (depth === 0) {
        end = i + 1;
        break;
      }
    }
  }
  return bibText.slice(0, start) + replacement.trim() + bibText.slice(end);
}

export const PaperStudio: React.FC<Props> = ({
  projectId,
  config,
  busy,
  initialTopic,
  onConsumeInitialTopic,
  initialPaperId,
  initialTab,
  initialFigureId,
  onConsumeInitialTarget,
  onShowToast,
  onLaunchPaperTask,
  onOpenHandoffConversation,
}) => {
  const { confirm } = useDialog();
  // ---- Catalog & Projects ----
  const [disciplines, setDisciplines] = useState<string[]>(['All disciplines']);
  const [selectedDiscipline, setSelectedDiscipline] = useState('All disciplines');
  const [venueQuery, setVenueQuery] = useState('');
  const [venues, setVenues] = useState<VenueItem[]>([]);
  const [papers, setPapers] = useState<PaperProject[]>([]);
  const [activePaper, setActivePaper] = useState<PaperProject | null>(null);
  const [tab, setTab] = useState<StudioTab>('setup');
  const [loadingPapers, setLoadingPapers] = useState(false);

  // ---- Create New Manuscript Form ----
  const [creatingMode, setCreatingMode] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newVenueId, setNewVenueId] = useState('acl-2027-arr');
  const [newAuthors, setNewAuthors] = useState('Anonymous Submission');
  const [newNotes, setNewNotes] = useState('');
  const [newAction, setNewAction] = useState<'draft' | 'adapt'>('draft');
  const [creating, setCreating] = useState(false);

  // ---- Add Custom Venue Modal ----
  const [showAddVenue, setShowAddVenue] = useState(false);
  const [customVenue, setCustomVenue] = useState({
    short_name: '',
    name: '',
    discipline: 'Computer Science',
    deadline_iso: '',
    deadline_label: 'TBA',
    notes: '',
  });

  // ---- Figure Manager State ----
  const [selectedFigId, setSelectedFigId] = useState<string>('');
  const [uploadingFig, setUploadingFig] = useState(false);
  const [uploadingData, setUploadingData] = useState(false);
  const [analyzingFigId, setAnalyzingFigId] = useState<string | null>(null);
  const [visionPrompt, setVisionPrompt] = useState('');
  const [visionModelId, setVisionModelId] = useState('primary');
  const [figDraft, setFigDraft] = useState<{
    label: string;
    title: string;
    layout_span: 'single' | 'double';
    width_spec: string;
    caption: string;
    key_findings_text: string;
    subfigures: PaperSubfigure[];
  } | null>(null);
  const [savingFig, setSavingFig] = useState(false);
  const [dragOverFig, setDragOverFig] = useState(false);

  // ---- Joint LaTeX Writer State ----
  const [editorDoc, setEditorDoc] = useState<'tex' | 'bib'>('tex');
  const [texDraft, setTexDraft] = useState('');
  const [bibDraft, setBibDraft] = useState('');
  const [writerModelId, setWriterModelId] = useState('primary');
  const [writerInstr, setWriterInstr] = useState('');
  const [drafting, setDrafting] = useState<string | null>(null);
  const [savingPaper, setSavingPaper] = useState(false);
  const [compiling, setCompiling] = useState(false);
  const [compileResult, setCompileResult] = useState<PaperCompileResult | null>(null);
  const [bibSearchQ, setBibSearchQ] = useState('');
  const [bibSearching, setBibSearching] = useState(false);
  const [bibHits, setBibHits] = useState<PaperBibSearchHit[]>([]);
  const texAreaRef = useRef<HTMLTextAreaElement | null>(null);

  // ---- Independent Audit & BibTeX Verification State ----
  const [reviewerModelId, setReviewerModelId] = useState('primary');
  const [reviewing, setReviewing] = useState(false);
  const [verifyingBib, setVerifyingBib] = useState(false);
  const [handingOff, setHandingOff] = useState(false);
  const [draftNotice, setDraftNotice] = useState('');

  // ---- Metadata Edit State (Setup Tab) ----
  const [metaTitle, setMetaTitle] = useState('');
  const [metaAuthors, setMetaAuthors] = useState('');
  const [metaNotes, setMetaNotes] = useState('');
  const [metaTwoCol, setMetaTwoCol] = useState(true);

  const modelChoices = useMemo(() => {
    const list: { id: string; label: string }[] = [
      { id: 'primary', label: `默认主模型 (${config?.chat.model || '未配置'})` },
    ];
    for (const m of config?.model_pool || []) {
      if (m.enabled) {
        list.push({ id: m.id, label: `${m.name} (${m.model})` });
      }
    }
    return list;
  }, [config]);

  const privacyBadge = useMemo(() => {
    const mode = config?.privacy?.mode || 'shield';
    if (mode === 'local_only') return { label: '纯本地硬隔离', color: '#059669' };
    if (mode === 'shield') return { label: '隐私护盾脱敏', color: 'var(--dl-accent)' };
    return { label: '隐私直连模式', color: '#d97706' };
  }, [config]);

  const loadVenues = useCallback(async () => {
    try {
      const res = await api.listVenues(selectedDiscipline, venueQuery);
      setDisciplines(res.disciplines);
      setVenues(res.venues);
    } catch {
      // ignore
    }
  }, [selectedDiscipline, venueQuery]);

  const syncLocalPaperFields = useCallback((p: PaperProject | null) => {
    if (!p) return;
    setMetaTitle(p.title || '');
    setMetaAuthors(p.authors || 'Anonymous Submission');
    setMetaNotes(p.abstract_notes || '');
    setMetaTwoCol(Boolean(p.two_column));
    setTexDraft(p.manuscript_tex || '');
    setBibDraft(p.references_bib || '');
    const figs = p.figures || [];
    setSelectedFigId((prev) => (figs.some((f) => f.id === prev) ? prev : figs[0]?.id || ''));
  }, []);

  const openPaper = useCallback(
    async (paperId: string) => {
      try {
        const res = await api.getPaper(paperId);
        setActivePaper(res.paper);
        setCreatingMode(false);
        setCompileResult(null);
        syncLocalPaperFields(res.paper);
      } catch (err: any) {
        onShowToast(err.message || '加载论文项目失败');
      }
    },
    [onShowToast, syncLocalPaperFields],
  );

  const loadPapers = useCallback(
    async (selectId?: string) => {
      setLoadingPapers(true);
      try {
        const res = await api.listPapers(projectId);
        setPapers(res.papers);
        const targetId = selectId || (activePaper && res.papers.some((x) => x.id === activePaper.id) ? activePaper.id : res.papers[0]?.id);
        if (targetId) {
          await openPaper(targetId);
        } else {
          setActivePaper(null);
          setCreatingMode(true);
        }
      } catch {
        // ignore
      } finally {
        setLoadingPapers(false);
      }
    },
    [projectId, activePaper?.id, openPaper],
  );

  useEffect(() => {
    void loadVenues();
  }, [loadVenues]);

  useEffect(() => {
    void loadPapers();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  useEffect(() => {
    if (initialTopic && initialTopic.trim()) {
      setCreatingMode(true);
      setNewTitle(initialTopic.trim().slice(0, 120));
      setNewNotes(initialTopic.trim());
      setTab('setup');
      onConsumeInitialTopic?.();
    }
  }, [initialTopic, onConsumeInitialTopic]);

  // Accept deep-link paper / figure / tab target from ProjectHub
  useEffect(() => {
    if (!initialPaperId && !initialTab) return;
    let cancelled = false;
    const apply = async () => {
      if (initialPaperId) {
        await openPaper(initialPaperId);
      }
      if (cancelled) return;
      if (initialFigureId) setSelectedFigId(initialFigureId);
      if (initialTab) setTab(initialTab);
      onConsumeInitialTarget?.();
    };
    void apply();
    return () => {
      cancelled = true;
    };
  }, [initialPaperId, initialTab, initialFigureId, openPaper, onConsumeInitialTarget]);

  const activeFigures = activePaper?.figures || [];
  const selectedFigure: PaperFigure | null = useMemo(
    () => activeFigures.find((f) => f.id === selectedFigId) || activeFigures[0] || null,
    [activeFigures, selectedFigId],
  );

  useEffect(() => {
    if (!selectedFigure) {
      setFigDraft(null);
      return;
    }
    setFigDraft({
      label: selectedFigure.label,
      title: selectedFigure.title,
      layout_span: selectedFigure.layout_span,
      width_spec: selectedFigure.width_spec,
      caption: selectedFigure.caption,
      key_findings_text: (selectedFigure.key_findings || []).join('\n'),
      subfigures: (selectedFigure.subfigures || []).map((s) => ({ ...s })),
    });
  }, [selectedFigure?.id, selectedFigure?.updated_at]);

  const activeVenueObj = useMemo(
    () => venues.find((v) => v.id === (creatingMode ? newVenueId : activePaper?.venue_id)) || venues[0] || null,
    [venues, creatingMode, newVenueId, activePaper?.venue_id],
  );

  // ---- Handlers ----
  const handleCreatePaper = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim()) {
      onShowToast('请输入论文标题或研究主题');
      return;
    }
    setCreating(true);
    try {
      const res = await api.createPaper({
        project_id: projectId === 'all' ? 'default' : projectId,
        title: newTitle.trim(),
        venue_id: newVenueId,
        authors: newAuthors.trim() || 'Anonymous Submission',
        abstract_notes: newNotes.trim(),
        action: newAction,
      });
      setActivePaper(res.paper);
      setCreatingMode(false);
      syncLocalPaperFields(res.paper);
      setPapers((prev) => [res.paper, ...prev.filter((x) => x.id !== res.paper.id)]);
      setTab('figures');
      onShowToast('已创建发表级论文项目，可直接批量上传实验数据图');
    } catch (err: any) {
      onShowToast(err.message || '创建失败');
    } finally {
      setCreating(false);
    }
  };

  const handleSaveMeta = async (venueOverride?: string) => {
    if (!activePaper) return;
    setSavingPaper(true);
    try {
      const res = await api.updatePaper(activePaper.id, {
        title: metaTitle.trim() || activePaper.title,
        authors: metaAuthors.trim() || 'Anonymous Submission',
        abstract_notes: metaNotes,
        two_column: metaTwoCol,
        ...(venueOverride ? { venue_id: venueOverride } : {}),
      });
      setActivePaper(res.paper);
      syncLocalPaperFields(res.paper);
      setPapers((prev) => prev.map((p) => (p.id === res.paper.id ? { ...p, ...res.paper } : p)));
      onShowToast('论文项目配置已保存并同步至工作区');
    } catch (err: any) {
      onShowToast(err.message || '保存失败');
    } finally {
      setSavingPaper(false);
    }
  };

  const handleDeletePaper = async (paperId: string) => {
    const ok = await confirm({
      title: '删除该论文项目？',
      description: '将删除该项目及本地图件索引，无法直接撤销。',
      confirmLabel: '确认删除',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deletePaper(paperId);
      const rest = papers.filter((p) => p.id !== paperId);
      setPapers(rest);
      if (activePaper?.id === paperId) {
        if (rest[0]) await openPaper(rest[0].id);
        else {
          setActivePaper(null);
          setCreatingMode(true);
        }
      }
      onShowToast('已删除论文项目');
    } catch (err: any) {
      onShowToast(err.message || '删除失败');
    }
  };

  const handleUploadFigures = async (fileList: FileList | File[]) => {
    if (!activePaper) return;
    const files = Array.from(fileList);
    if (!files.length) return;
    setUploadingFig(true);
    let lastPaper = activePaper;
    let lastFigId = selectedFigId;
    let okCount = 0;
    try {
      for (const f of files) {
        const res = await api.uploadPaperFigure(activePaper.id, f);
        lastPaper = res.paper;
        lastFigId = res.figure.id;
        okCount += 1;
      }
      setActivePaper(lastPaper);
      setSelectedFigId(lastFigId);
      setPapers((prev) => prev.map((p) => (p.id === lastPaper.id ? { ...p, figure_count: lastPaper.figure_count } : p)));
      onShowToast(`已入库 ${okCount} 张科研数据图并自动编号`);
    } catch (err: any) {
      onShowToast(err.message || '图件上传失败');
    } finally {
      setUploadingFig(false);
    }
  };

  const handleAttachCsv = async (file: File) => {
    if (!activePaper || !selectedFigure) return;
    setUploadingData(true);
    try {
      const res = await api.attachPaperFigureData(activePaper.id, selectedFigure.id, file);
      setActivePaper(res.paper);
      onShowToast(`已绑定原始数据表 ${file.name}，自动提取 ${res.figure.data_summary?.ground_truth_numbers?.length || 0} 项数值真相`);
    } catch (err: any) {
      onShowToast(err.message || 'CSV 绑定失败');
    } finally {
      setUploadingData(false);
    }
  };

  const handleSaveFigure = async () => {
    if (!activePaper || !selectedFigure || !figDraft) return;
    setSavingFig(true);
    try {
      const findings = figDraft.key_findings_text
        .split('\n')
        .map((x) => x.trim())
        .filter(Boolean);
      const res = await api.updatePaperFigure(activePaper.id, selectedFigure.id, {
        label: figDraft.label.trim(),
        title: figDraft.title.trim(),
        layout_span: figDraft.layout_span,
        width_spec: figDraft.width_spec.trim() || (figDraft.layout_span === 'double' ? '0.92\\textwidth' : '0.96\\linewidth'),
        caption: figDraft.caption,
        key_findings: findings,
        subfigures: figDraft.subfigures.filter((s) => s.panel.trim() || s.title.trim() || s.finding.trim()),
      });
      setActivePaper(res.paper);
      onShowToast(`Fig. ${res.figure.order_index} 元数据与 LaTeX 标注已保存`);
    } catch (err: any) {
      onShowToast(err.message || '保存图件失败');
    } finally {
      setSavingFig(false);
    }
  };

  const handleReorderFigure = async (index: number, delta: -1 | 1) => {
    if (!activePaper) return;
    const nextIdx = index + delta;
    if (nextIdx < 0 || nextIdx >= activeFigures.length) return;
    const ids = activeFigures.map((f) => f.id);
    [ids[index], ids[nextIdx]] = [ids[nextIdx], ids[index]];
    try {
      const res = await api.reorderPaperFigures(activePaper.id, ids);
      setActivePaper(res.paper);
    } catch (err: any) {
      onShowToast(err.message || '重排失败');
    }
  };

  const handleDeleteFigure = async (figId: string) => {
    if (!activePaper) return;
    try {
      const res = await api.deletePaperFigure(activePaper.id, figId);
      if (res.paper) {
        setActivePaper(res.paper);
        setPapers((prev) => prev.map((p) => (p.id === res.paper!.id ? { ...p, figure_count: res.paper!.figure_count } : p)));
        if (selectedFigId === figId) setSelectedFigId(res.paper.figures?.[0]?.id || '');
      }
      onShowToast('已移除图件并自动顺延 Fig 编号');
    } catch (err: any) {
      onShowToast(err.message || '删除图件失败');
    }
  };

  const handleAnalyzeFigure = async (fig: PaperFigure) => {
    if (!activePaper) return;
    setAnalyzingFigId(fig.id);
    try {
      const res = await api.analyzePaperFigure(activePaper.id, fig.id, {
        model_profile_id: visionModelId,
        custom_prompt: visionPrompt,
        apply_suggestions: true,
      });
      setActivePaper(res.paper);
      onShowToast(
        res.analysis.mode === 'vision_multimodal'
          ? `视觉读图完成（${res.analysis.model}），已提取子图、趋势与 LaTeX 图注`
          : res.analysis.note || '已基于本地元数据与 CSV 统计生成结构化图件描述（FDV）',
      );
    } catch (err: any) {
      onShowToast(err.message || '视觉读图失败');
    } finally {
      setAnalyzingFigId(null);
    }
  };

  const applyVisionToDraft = () => {
    if (!selectedFigure?.vision_analysis || !figDraft) return;
    const va = selectedFigure.vision_analysis;
    setFigDraft({
      ...figDraft,
      caption: va.suggested_caption || figDraft.caption,
      subfigures: va.panels && va.panels.length > 0 ? va.panels.map((p) => ({ ...p })) : figDraft.subfigures,
      key_findings_text:
        va.quantitative_findings && va.quantitative_findings.length > 0
          ? va.quantitative_findings.join('\n')
          : figDraft.key_findings_text,
    });
    onShowToast('已将 FDV 提取结果填入表单，点击「保存图件标注」即可落盘');
  };

  const handleSaveTexAndBib = async () => {
    if (!activePaper) return;
    setSavingPaper(true);
    try {
      const res = await api.updatePaper(activePaper.id, {
        manuscript_tex: texDraft,
        references_bib: bibDraft,
      });
      setActivePaper(res.paper);
      onShowToast('main.tex 与 references.bib 已保存至本地工作区');
    } catch (err: any) {
      onShowToast(err.message || '保存失败');
    } finally {
      setSavingPaper(false);
    }
  };

  const handleDraft = async (mode: 'results_discussion' | 'full' | 'adapt') => {
    if (!activePaper) return;
    setDrafting(mode);
    try {
      // Save any local manual edits first
      await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
      const res = await api.draftPaper(activePaper.id, {
        mode,
        instructions: writerInstr,
        model_profile_id: writerModelId,
      });
      setActivePaper(res.paper);
      setTexDraft(res.manuscript_tex);
      setEditorDoc('tex');
      setDraftNotice(res.note || '');
      onShowToast(
        res.note
          ? res.note
          : mode === 'results_discussion'
            ? `已完成图文联合起草 Results & Discussion（${res.model}）`
            : mode === 'adapt'
              ? `已按目标会场规范改排手稿（${res.model}）`
              : `已起草完整论文 LaTeX 初稿（${res.model}）`,
      );
    } catch (err: any) {
      onShowToast(err.message || '图文起草失败');
    } finally {
      setDrafting(null);
    }
  };

  const insertAtTexCursor = (snippet: string) => {
    setEditorDoc('tex');
    const el = texAreaRef.current;
    let start = el?.selectionStart ?? 0;
    let end = el?.selectionEnd ?? start;
    // Smart fallback: if cursor hasn't been placed inside the document body yet (pos 0 before \documentclass),
    // insert cleanly inside Results & Discussion or right before \end{document} instead of corrupting preamble!
    const docIdx = texDraft.indexOf('\\begin{document}');
    if (docIdx >= 0 && start <= docIdx) {
      const resultsMatch = /\\section\{Results[^}]*\}\r?\n/.exec(texDraft);
      const endDocIdx = texDraft.lastIndexOf('\\end{document}');
      start = resultsMatch ? resultsMatch.index + resultsMatch[0].length : endDocIdx >= 0 ? endDocIdx : texDraft.length;
      end = start;
    }
    const next = texDraft.slice(0, start) + snippet + texDraft.slice(end);
    setTexDraft(next);
    window.requestAnimationFrame(() => {
      if (texAreaRef.current) {
        texAreaRef.current.focus();
        texAreaRef.current.setSelectionRange(start + snippet.length, start + snippet.length);
      }
    });
    onShowToast('已智能插入至 main.tex 正文');
  };

  const handleCompileCheck = async () => {
    if (!activePaper) return;
    setCompiling(true);
    try {
      await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
      const res = await api.compilePaperLatex(activePaper.id);
      setCompileResult(res);
      onShowToast(res.compiled ? '本机 LaTeX 编译通过！' : res.message);
    } catch (err: any) {
      onShowToast(err.message || '编译检查失败');
    } finally {
      setCompiling(false);
    }
  };

  const handleSearchBib = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePaper || !bibSearchQ.trim()) return;
    setBibSearching(true);
    try {
      const res = await api.searchPaperBib(activePaper.id, bibSearchQ.trim(), 6);
      setBibHits(res.papers);
      if (!res.papers.length) onShowToast('未检索到匹配文献，请尝试英文关键词或 DOI');
    } catch (err: any) {
      onShowToast(err.message || '文献检索失败');
    } finally {
      setBibSearching(false);
    }
  };

  const appendBibEntry = (bibtex: string, key: string) => {
    if (bibDraft.includes(`{${key},`)) {
      onShowToast(`引文键 ${key} 已存在于 references.bib`);
      return;
    }
    const next = (bibDraft.trim() ? `${bibDraft.trim()}\n\n` : '') + bibtex.trim() + '\n';
    setBibDraft(next);
    onShowToast(`已加入 ${key} 至 references.bib（记得保存或校验）`);
  };

  const handleRunReview = async () => {
    if (!activePaper) return;
    setReviewing(true);
    try {
      await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
      const res = await api.reviewPaper(activePaper.id, { reviewer_model_id: reviewerModelId });
      setActivePaper(res.paper);
      onShowToast(`独立审稿核验完成：就绪度 ${res.report.deterministic?.readiness_score ?? '--'}/100`);
    } catch (err: any) {
      onShowToast(err.message || '审稿核验失败');
    } finally {
      setReviewing(false);
    }
  };

  const handleVerifyBib = async () => {
    if (!activePaper) return;
    setVerifyingBib(true);
    try {
      await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
      const res = await api.verifyPaperBib(activePaper.id, { references_bib: bibDraft });
      setActivePaper(res.paper);
      const c = res.report.counts;
      onShowToast(
        c && c.total > 0
          ? `BibTeX 校验完成：${c.verified} 核实 · ${c.mismatch} 冲突 · ${c.retracted} 撤稿 · ${c.fabricated} 疑似伪造`
          : 'references.bib 暂无待校验条目',
      );
    } catch (err: any) {
      onShowToast(err.message || 'BibTeX 校验失败');
    } finally {
      setVerifyingBib(false);
    }
  };

  const handleApplyBibFix = async (entry: BibVerificationEntry) => {
    if (!activePaper || !entry.fixed_bibtex) return;
    const nextBib = replaceBibEntry(bibDraft, entry.key, entry.fixed_bibtex);
    setBibDraft(nextBib);
    try {
      const res = await api.updatePaper(activePaper.id, { references_bib: nextBib });
      setActivePaper(res.paper);
      onShowToast(`已用 CrossRef/OpenAlex 官方题录修复 ${entry.key}`);
    } catch (err: any) {
      onShowToast(err.message || '应用修复失败');
    }
  };

  const handleHandoffToConversation = async () => {
    if (!activePaper || !activeVenueObj) return;
    setHandingOff(true);
    try {
      // Save any pending edits before syncing into sandbox
      await api.updatePaper(activePaper.id, {
        title: metaTitle.trim() || activePaper.title,
        authors: metaAuthors.trim() || 'Anonymous Submission',
        abstract_notes: metaNotes,
        two_column: metaTwoCol,
        manuscript_tex: texDraft,
        references_bib: bibDraft,
      });
      const res = await api.handoffPaperConversation(activePaper.id);
      setActivePaper(res.paper);
      const prompt = `已将论文项目《${res.paper.title}》（${activeVenueObj.short_name}）的 main.tex、references.bib 与全部 ${activeFigures.length} 张科研图件同步至工作区 \`paper/\` 目录（共 ${res.copied_files.length} 个文件）。请先阅读 \`paper/main.tex\` 与 \`paper/paper_manifest.json\`，按顶刊发表标准深入打磨正文逻辑与论证严谨性。`;
      if (onOpenHandoffConversation) {
        onOpenHandoffConversation({
          conversationId: res.conversation.id,
          prompt,
          copiedFiles: res.copied_files,
        });
      } else {
        onLaunchPaperTask({
          venue: activeVenueObj,
          action: activePaper.action,
          files: [],
          topic: prompt,
        });
      }
    } catch (err: any) {
      onShowToast(err.message || '同步至论文对话工作区失败');
    } finally {
      setHandingOff(false);
    }
  };

  const texDirty = Boolean(
    activePaper && (texDraft !== (activePaper.manuscript_tex || '') || bibDraft !== (activePaper.references_bib || '')),
  );

  // Ctrl+S / Cmd+S keyboard save shortcut inside Paper Studio
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        if (!activePaper || creatingMode) return;
        e.preventDefault();
        if (tab === 'write') void handleSaveTexAndBib();
        else if (tab === 'figures' && selectedFigure && figDraft) void handleSaveFigure();
        else if (tab === 'setup') void handleSaveMeta();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  });

  const switchTabSafe = async (next: StudioTab) => {
    if (tab === 'write' && next !== 'write' && texDirty && activePaper) {
      try {
        const res = await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
        setActivePaper(res.paper);
      } catch {
        // non-blocking auto-save
      }
    }
    setTab(next);
  };

  const handleAddCustomVenue = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customVenue.short_name.trim() || !customVenue.name.trim()) return;
    try {
      const res = await api.addVenue(customVenue);
      setShowAddVenue(false);
      setCustomVenue({ short_name: '', name: '', discipline: 'Computer Science', deadline_iso: '', deadline_label: 'TBA', notes: '' });
      await loadVenues();
      if (creatingMode) setNewVenueId(res.venue.id);
      else await handleSaveMeta(res.venue.id);
      onShowToast(`已添加自定义会场 ${res.venue.short_name}`);
    } catch (err: any) {
      onShowToast(err.message || '添加失败');
    }
  };

  const reviewDet = activePaper?.review_report?.deterministic;
  const peerReview = activePaper?.review_report?.peer_review;
  const bibReport = activePaper?.bib_report;
  const bibKeysInDraft = useMemo(() => {
    const out: string[] = [];
    const re = /@[A-Za-z]+\s*\{\s*([^,\s]+)\s*,/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(bibDraft)) !== null) {
      if (!out.includes(m[1])) out.push(m[1]);
    }
    return out;
  }, [bibDraft]);

  return (
    <div className="h-full flex flex-col overflow-hidden" style={{ background: 'var(--dl-bg)' }}>
      {/* Top Workbench Bar */}
      <div
        className="shrink-0 border-b px-5 py-3 flex flex-wrap items-center justify-between gap-3"
        style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-card)' }}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div
            className="h-8 w-8 rounded-xl flex items-center justify-center shrink-0"
            style={{ background: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
          >
            <BookOpen className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="dl-page-title truncate">
                论文工坊
              </h1>
              <span
                className="text-[11px] font-medium px-2 py-0.5 rounded-full border shrink-0"
                style={{ borderColor: 'var(--dl-border)', color: privacyBadge.color, background: 'var(--dl-subtle)' }}
              >
                {privacyBadge.label}
              </span>
            </div>
          </div>

          {/* Manuscript Selector */}
          <div className="flex items-center gap-1.5 ml-2">
            <select
              aria-label="切换论文项目"
              value={creatingMode ? '__new__' : activePaper?.id || '__new__'}
              onChange={(e) => {
                if (e.target.value === '__new__') {
                  setCreatingMode(true);
                  setTab('setup');
                } else {
                  void openPaper(e.target.value);
                }
              }}
              className="h-8 rounded-xl border px-3 text-[13px] max-w-[230px] truncate whitespace-nowrap outline-none"
              style={{
                background: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            >
              {papers.map((p) => {
                const shortTitle = p.title.length > 26 ? `${p.title.slice(0, 26)}…` : p.title;
                return (
                  <option key={p.id} value={p.id}>
                    {shortTitle} ({p.figure_count ?? p.figures?.length ?? 0} 图)
                  </option>
                );
              })}
              <option value="__new__">+ 新建发表级论文项目…</option>
            </select>

            <button
              type="button"
              onClick={() => {
                setCreatingMode(true);
                setNewTitle('');
                setNewNotes('');
                setTab('setup');
              }}
              className="inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-[12.5px] font-medium hover:bg-[var(--dl-hover)] transition shrink-0"
              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              title="新建论文项目"
            >
              <Plus className="h-3.5 w-3.5" />
              新建
            </button>
          </div>
        </div>

        {/* 4 Clean Workflow Tabs */}
        {!creatingMode && activePaper && (
          <div
            className="flex items-center gap-1 p-1 rounded-xl border"
            style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
          >
            {(
              [
                ['setup', '1. 立项与期刊', FileText],
                ['figures', `2. 科研图件库 (${activeFigures.length})`, ImageIcon],
                ['write', '3. 图文联合写作', FileCode2],
                ['audit', '4. 审稿与引文校验', Shield],
              ] as [StudioTab, string, React.ElementType][]
            ).map(([id, label, Icon]) => {
              const active = tab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => void switchTabSafe(id)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[13px] transition whitespace-nowrap"
                  style={{
                    background: active ? 'var(--dl-card)' : 'transparent',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    fontWeight: active ? 600 : 400,
                    boxShadow: active ? '0 1px 3px rgba(0,0,0,0.06)' : undefined,
                  }}
                >
                  <Icon className="h-3.5 w-3.5" style={{ color: active ? 'var(--dl-accent)' : undefined }} />
                  <span>{label}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Main Content Area */}
      <div className="flex-1 min-h-0 overflow-y-auto">
        {loadingPapers && !activePaper && !creatingMode ? (
          <div className="h-full flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 加载论文工坊…
          </div>
        ) : creatingMode || !activePaper ? (
          /* ===================== CREATE NEW MANUSCRIPT VIEW ===================== */
          <div className="max-w-5xl mx-auto px-6 py-8 space-y-7">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="space-y-1">
                <h2 className="text-[24px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
                  新建发表级论文项目
                </h2>
                <p className="text-[14.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  选择目标顶会 / 顶刊模板，建立持久化图件资产库，结合视觉读图、CSV 统计真相与独立审稿核验完成图文联合创作。
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowAddVenue(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-[13.5px] font-medium hover:bg-[var(--dl-hover)] transition"
                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
              >
                <Plus className="h-4 w-4" /> 添加自定义会议 / 期刊
              </button>
            </div>

            <form onSubmit={handleCreatePaper} className="dl-card rounded-3xl p-6 space-y-5">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="md:col-span-2 space-y-1.5">
                  <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    论文题目 / 研究主题 *
                  </label>
                  <input
                    required
                    value={newTitle}
                    onChange={(e) => setNewTitle(e.target.value)}
                    placeholder="例如：Physics-Informed Equivariant Graph Networks for Low-Overpotential Electrocatalysis"
                    className="w-full rounded-xl border px-3.5 py-2.5 text-[14.5px] outline-none"
                    style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  />
                </div>
                <div className="space-y-1.5">
                  <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    作者署名（匿名投稿保持默认）
                  </label>
                  <input
                    value={newAuthors}
                    onChange={(e) => setNewAuthors(e.target.value)}
                    className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
                    style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                  研究背景、核心方法与主要定量亮点（可选，供图文联合写作与核验参考）
                </label>
                <textarea
                  rows={3}
                  value={newNotes}
                  onChange={(e) => setNewNotes(e.target.value)}
                  placeholder="简要描述实验设计、基线方法或关键发现…"
                  className="w-full rounded-2xl border px-3.5 py-2.5 text-[14px] outline-none resize-none"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              {/* Venue Picker */}
              <div className="space-y-3 pt-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    目标学术会议 / 期刊（自动配置单栏/双栏 LaTeX 规范）
                  </div>
                  <div className="relative w-60">
                    <Search className="h-3.5 w-3.5 absolute left-3 top-2.5" style={{ color: 'var(--dl-text-muted)' }} />
                    <input
                      value={venueQuery}
                      onChange={(e) => setVenueQuery(e.target.value)}
                      placeholder="搜索 ACL / CVPR / Nature / JACS…"
                      className="w-full rounded-xl border pl-8 pr-3 py-1.5 text-[13px] outline-none"
                      style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {disciplines.map((d) => {
                    const active = selectedDiscipline === d;
                    return (
                      <button
                        key={d}
                        type="button"
                        onClick={() => setSelectedDiscipline(d)}
                        className="rounded-full px-3 py-1 text-[12.5px] border transition"
                        style={{
                          background: active ? 'var(--dl-accent)' : 'var(--dl-card)',
                          color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                          borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                        }}
                      >
                        {d === 'All disciplines' ? '全部学科' : d}
                      </button>
                    );
                  })}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 max-h-[300px] overflow-y-auto pr-1">
                  {venues.map((v) => {
                    const active = newVenueId === v.id;
                    return (
                      <button
                        key={v.id}
                        type="button"
                        onClick={() => setNewVenueId(v.id)}
                        className="text-left rounded-2xl border p-3.5 transition space-y-1.5 hover:border-[var(--dl-border-strong)]"
                        style={{
                          background: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                          borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                        }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-[14px] truncate" style={{ color: 'var(--dl-text)' }}>
                            {v.short_name}
                          </span>
                          <span
                            className="text-[11px] px-2 py-0.5 rounded-full shrink-0"
                            style={{ background: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                          >
                            {(v.columns ?? 2) >= 2 ? '双栏' : '单栏'}
                          </span>
                        </div>
                        <div className="text-[12px] line-clamp-1" style={{ color: 'var(--dl-text-secondary)' }}>
                          {v.name}
                        </div>
                        <div className="flex items-center justify-between text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          <span className="inline-flex items-center gap-1 truncate">
                            <Calendar className="h-3 w-3 shrink-0" />
                            {v.deadline_label}
                          </span>
                          {v.days_left !== null && v.days_left !== undefined && <span>{v.days_left} 天</span>}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex items-center justify-between pt-2 border-t" style={{ borderColor: 'var(--dl-border)' }}>
                <div className="flex items-center gap-2 text-[13px]">
                  <button
                    type="button"
                    onClick={() => setNewAction('draft')}
                    className="px-3 py-1.5 rounded-xl border transition"
                    style={{
                      background: newAction === 'draft' ? 'var(--dl-accent-soft)' : 'transparent',
                      borderColor: newAction === 'draft' ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    从零起草论文
                  </button>
                  <button
                    type="button"
                    onClick={() => setNewAction('adapt')}
                    className="px-3 py-1.5 rounded-xl border transition"
                    style={{
                      background: newAction === 'adapt' ? 'var(--dl-accent-soft)' : 'transparent',
                      borderColor: newAction === 'adapt' ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    跨会场改排
                  </button>
                </div>

                <div className="flex items-center gap-2">
                  {activePaper && (
                    <button
                      type="button"
                      onClick={() => setCreatingMode(false)}
                      className="rounded-full border px-4 py-2 text-[13.5px]"
                      style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-secondary)' }}
                    >
                      返回当前项目
                    </button>
                  )}
                  <button
                    type="submit"
                    disabled={creating || !newTitle.trim()}
                    className="inline-flex items-center gap-2 rounded-full px-5 py-2 text-[14px] font-medium transition hover:opacity-90 disabled:opacity-45"
                    style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
                    创建论文项目并上传图件
                  </button>
                </div>
              </div>
            </form>
          </div>
        ) : tab === 'setup' ? (
          /* ===================== TAB 1: SETUP & VENUE ===================== */
          <div className="max-w-5xl mx-auto px-6 py-7 space-y-6">
            <div className="dl-card rounded-3xl p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-[18px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    手稿基础信息与排版规范
                  </h2>
                  <p className="text-[13px] mt-0.5 font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                    工作区：{activePaper.cwd}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleSaveMeta()}
                    disabled={savingPaper}
                    className="inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13.5px] font-medium transition hover:opacity-90 disabled:opacity-50"
                    style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    {savingPaper ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                    保存配置
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeletePaper(activePaper.id)}
                    className="h-9 w-9 rounded-xl border flex items-center justify-center hover:bg-rose-500/10 hover:text-rose-600 transition"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                    title="删除论文项目"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="md:col-span-2 space-y-1.5">
                  <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    论文标题
                  </label>
                  <input
                    value={metaTitle}
                    onChange={(e) => setMetaTitle(e.target.value)}
                    className="w-full rounded-xl border px-3.5 py-2 text-[14.5px] outline-none"
                    style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  />
                </div>
                <div className="space-y-1.5">
                  <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    作者署名
                  </label>
                  <input
                    value={metaAuthors}
                    onChange={(e) => setMetaAuthors(e.target.value)}
                    className="w-full rounded-xl border px-3.5 py-2 text-[14px] outline-none"
                    style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                  研究摘要要点与核心贡献（用于图文联合起草与数值核验基线）
                </label>
                <textarea
                  rows={3}
                  value={metaNotes}
                  onChange={(e) => setMetaNotes(e.target.value)}
                  className="w-full rounded-2xl border px-3.5 py-2.5 text-[14px] outline-none resize-none"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t" style={{ borderColor: 'var(--dl-border)' }}>
                <div className="flex items-center gap-3 text-[13.5px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>LaTeX 版式：</span>
                  <button
                    type="button"
                    onClick={() => setMetaTwoCol(true)}
                    className="px-3 py-1 rounded-lg border text-[13px]"
                    style={{
                      background: metaTwoCol ? 'var(--dl-accent-soft)' : 'transparent',
                      borderColor: metaTwoCol ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    双栏 (Two-Column · figure / figure*)
                  </button>
                  <button
                    type="button"
                    onClick={() => setMetaTwoCol(false)}
                    className="px-3 py-1 rounded-lg border text-[13px]"
                    style={{
                      background: !metaTwoCol ? 'var(--dl-accent-soft)' : 'transparent',
                      borderColor: !metaTwoCol ? 'var(--dl-accent)' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    单栏 (Single-Column)
                  </button>
                </div>

                {activeVenueObj && (
                  <button
                    type="button"
                    disabled={busy || handingOff}
                    onClick={() => void handleHandoffToConversation()}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-1.5 text-[13px] font-medium hover:bg-[var(--dl-hover)] transition disabled:opacity-50"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {handingOff ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Send className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                    )}
                    同步图件并转入 5-Agent 深度打磨
                  </button>
                )}
              </div>
            </div>

            {/* Venue Switcher Grid */}
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  切换目标会议 / 期刊模板
                </h3>
                <div className="flex items-center gap-2">
                  <div className="relative w-56">
                    <Search className="h-3.5 w-3.5 absolute left-3 top-2.5" style={{ color: 'var(--dl-text-muted)' }} />
                    <input
                      value={venueQuery}
                      onChange={(e) => setVenueQuery(e.target.value)}
                      placeholder="筛选会场…"
                      className="w-full rounded-xl border pl-8 pr-3 py-1.5 text-[13px] outline-none"
                      style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowAddVenue(true)}
                    className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[13px] hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    <Plus className="h-3.5 w-3.5" /> 自定义会场
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {venues.map((v) => {
                  const active = activePaper.venue_id === v.id;
                  return (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => void handleSaveMeta(v.id)}
                      className="text-left rounded-2xl border p-3.5 transition space-y-1.5 hover:border-[var(--dl-border-strong)]"
                      style={{
                        background: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                        borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                      }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-[14px] flex items-center gap-1.5 truncate" style={{ color: 'var(--dl-text)' }}>
                          {v.short_name}
                          {active && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                        </span>
                        <span className="text-[11px] px-2 py-0.5 rounded-full" style={{ background: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}>
                          {(v.columns ?? 2) >= 2 ? '双栏' : '单栏'}
                        </span>
                      </div>
                      <div className="text-[12px] line-clamp-1" style={{ color: 'var(--dl-text-secondary)' }}>
                        {v.name}
                      </div>
                      <div className="text-[12px] line-clamp-2" style={{ color: 'var(--dl-text-muted)' }}>
                        {v.notes}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        ) : tab === 'figures' ? (
          /* ===================== TAB 2: FIGURE ASSET MANAGER ===================== */
          <div className="max-w-7xl mx-auto px-6 py-6 space-y-5">
            {/* Batch Dropzone */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragOverFig(true);
              }}
              onDragLeave={() => setDragOverFig(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOverFig(false);
                if (e.dataTransfer.files?.length) void handleUploadFigures(e.dataTransfer.files);
              }}
              className="rounded-2xl border-2 border-dashed px-5 py-4 flex flex-wrap items-center justify-between gap-4 transition"
              style={{
                borderColor: dragOverFig ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                background: dragOverFig ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
              }}
            >
              <div className="flex items-center gap-3">
                <div
                  className="h-10 w-10 rounded-xl flex items-center justify-center shrink-0"
                  style={{ background: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                >
                  {uploadingFig ? <Loader2 className="h-5 w-5 animate-spin" /> : <Upload className="h-5 w-5" />}
                </div>
                <div>
                  <div className="text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    批量上传科研数据图（拖拽或点击选择）
                  </div>
                  <div className="text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    支持 PNG / JPG / WEBP / SVG / PDF / TIFF（自动生成浏览器预览、DPI 检查与 Fig 1..N 编号）
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <label
                  className="inline-flex items-center gap-1.5 cursor-pointer rounded-xl px-4 py-2 text-[13.5px] font-medium transition hover:opacity-90"
                  style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  <Plus className="h-4 w-4" /> 选择科研图件
                  <input
                    type="file"
                    multiple
                    disabled={uploadingFig}
                    accept=".png,.jpg,.jpeg,.webp,.svg,.pdf,.tif,.tiff"
                    className="hidden"
                    onChange={(e) => {
                      if (e.currentTarget.files?.length) void handleUploadFigures(e.currentTarget.files);
                      e.currentTarget.value = '';
                    }}
                  />
                </label>
                {activeFigures.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setTab('write')}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-[13.5px] font-medium hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    <FileText className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                    前往图文联合起草 →
                  </button>
                )}
              </div>
            </div>

            {activeFigures.length === 0 ? (
              <div className="dl-card rounded-3xl py-16 px-6 text-center space-y-2.5">
                <ImageIcon className="h-10 w-10 mx-auto opacity-35" style={{ color: 'var(--dl-text-muted)' }} />
                <div className="text-[16px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  尚未上传实验数据图
                </div>
                <p className="text-[13.5px] max-w-md mx-auto" style={{ color: 'var(--dl-text-secondary)' }}>
                  上传实验结果图与原始 CSV 表格后，可自动管理 Fig 1..N 顺序、标注子图 (a/b/c)、执行视觉读图（FDV），并一键生成严谨对齐数据的 Results & Discussion。
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
                {/* Left Column: Ordered Fig 1..N List */}
                <div className="lg:col-span-4 space-y-2.5">
                  {activeFigures.map((fig, idx) => {
                    const active = selectedFigure?.id === fig.id;
                    const isPdf = fig.file_kind === 'pdf';
                    const lowRes =
                      ['png', 'jpg', 'jpeg', 'webp', 'tif', 'tiff'].includes(fig.file_kind) &&
                      fig.width_px > 0 &&
                      fig.width_px < 800;
                    return (
                      <div
                        key={fig.id}
                        onClick={() => setSelectedFigId(fig.id)}
                        className="rounded-2xl border p-3 cursor-pointer transition space-y-2"
                        style={{
                          background: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                          borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                        }}
                      >
                        <div className="flex items-start gap-3">
                          {/* Thumbnail */}
                          <div
                            className="h-16 w-20 rounded-xl border overflow-hidden shrink-0 flex items-center justify-center"
                            style={{ background: 'var(--dl-bg)', borderColor: 'var(--dl-border)' }}
                          >
                            {isPdf ? (
                              <div className="text-center">
                                <FileText className="h-5 w-5 mx-auto" style={{ color: 'var(--dl-accent)' }} />
                                <span className="text-[10px] font-mono">PDF</span>
                              </div>
                            ) : (
                              <img
                                src={api.paperFigureAssetUrl(activePaper.id, fig.id, true)}
                                alt={fig.title}
                                className="h-full w-full object-contain"
                              />
                            )}
                          </div>

                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex items-center justify-between gap-1">
                              <span
                                className="text-[12px] font-semibold px-2 py-0.5 rounded-md"
                                style={{ background: 'var(--dl-subtle)', color: 'var(--dl-accent)' }}
                              >
                                Fig. {fig.order_index}
                              </span>
                              <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                                <button
                                  type="button"
                                  disabled={idx === 0}
                                  onClick={() => void handleReorderFigure(idx, -1)}
                                  className="h-6 w-6 rounded-md flex items-center justify-center hover:bg-[var(--dl-hover)] disabled:opacity-30"
                                  title="上移编号"
                                >
                                  <ArrowUp className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  disabled={idx === activeFigures.length - 1}
                                  onClick={() => void handleReorderFigure(idx, 1)}
                                  className="h-6 w-6 rounded-md flex items-center justify-center hover:bg-[var(--dl-hover)] disabled:opacity-30"
                                  title="下移编号"
                                >
                                  <ArrowDown className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void handleDeleteFigure(fig.id)}
                                  className="h-6 w-6 rounded-md flex items-center justify-center hover:bg-rose-500/15 hover:text-rose-600"
                                  title="删除图件"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </div>
                            <div className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                              {fig.title}
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>
                              <span className="font-mono">{fig.label}</span>
                              <span>·</span>
                              <span>{fig.file_kind.toUpperCase()}</span>
                              {fig.width_px > 0 && (
                                <span>
                                  {fig.width_px}×{fig.height_px}
                                </span>
                              )}
                              {fig.data_file_path && (
                                <span className="text-emerald-600 dark:text-emerald-400 font-medium">CSV 已绑定</span>
                              )}
                              {lowRes && <span className="text-amber-600">低分辨率</span>}
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Right Column: Detailed Figure Inspector + Vision FDV + Subfigures + LaTeX */}
                {selectedFigure && figDraft && (
                  <div className="lg:col-span-8 dl-card rounded-3xl p-5 space-y-5">
                    {/* Preview & Vision Reading Bar */}
                    <div className="grid grid-cols-1 md:grid-cols-12 gap-4">
                      <div
                        className="md:col-span-5 rounded-2xl border p-3 flex flex-col items-center justify-center min-h-[210px] relative"
                        style={{ background: 'var(--dl-bg)', borderColor: 'var(--dl-border)' }}
                      >
                        {selectedFigure.file_kind === 'pdf' ? (
                          <div className="text-center space-y-2 py-8">
                            <FileText className="h-10 w-10 mx-auto" style={{ color: 'var(--dl-accent)' }} />
                            <div className="text-[13px] font-mono">{selectedFigure.file_path}</div>
                            <a
                              href={api.paperFigureAssetUrl(activePaper.id, selectedFigure.id, false)}
                              target="_blank"
                              rel="noreferrer"
                              className="text-[12px] underline"
                              style={{ color: 'var(--dl-accent)' }}
                            >
                              新窗口预览矢量 PDF
                            </a>
                          </div>
                        ) : (
                          <img
                            src={api.paperFigureAssetUrl(activePaper.id, selectedFigure.id, true)}
                            alt={selectedFigure.title}
                            className="max-h-[230px] w-full object-contain rounded-lg"
                          />
                        )}
                        <div className="mt-2 flex flex-wrap items-center justify-center gap-2 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          <span>{selectedFigure.file_kind.toUpperCase()}</span>
                          {selectedFigure.width_px > 0 && (
                            <span>
                              {selectedFigure.width_px}×{selectedFigure.height_px}px
                            </span>
                          )}
                          {selectedFigure.dpi > 0 && <span>{selectedFigure.dpi} DPI</span>}
                        </div>
                      </div>

                      {/* Vision Reading + Raw CSV Panel */}
                      <div className="md:col-span-7 space-y-3">
                        <div className="rounded-2xl border p-3.5 space-y-2.5" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                          <div className="flex items-center justify-between gap-2">
                            <div className="text-[13.5px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                              <Eye className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                              视觉读图与图注提取（FDV · 隐私护盾保护）
                            </div>
                          </div>
                          <div className="flex flex-wrap items-center gap-2">
                            <select
                              value={visionModelId}
                              onChange={(e) => setVisionModelId(e.target.value)}
                              className="flex-1 min-w-[160px] rounded-xl border px-2.5 py-1.5 text-[12.5px] outline-none"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                            >
                              {modelChoices.map((m) => (
                                <option key={m.id} value={m.id}>
                                  {m.label}
                                </option>
                              ))}
                            </select>
                            <button
                              type="button"
                              disabled={analyzingFigId === selectedFigure.id}
                              onClick={() => void handleAnalyzeFigure(selectedFigure)}
                              className="inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-[13px] font-medium transition hover:opacity-90 disabled:opacity-50"
                              style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                            >
                              {analyzingFigId === selectedFigure.id ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <FileText className="h-3.5 w-3.5" />
                              )}
                              视觉读图提取结论
                            </button>
                          </div>
                          <input
                            value={visionPrompt}
                            onChange={(e) => setVisionPrompt(e.target.value)}
                            placeholder="可选补充关注点（如：请对比红蓝曲线峰值与 p 值显著性）"
                            className="w-full rounded-xl border px-3 py-1.5 text-[12.5px] outline-none"
                            style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          />
                          {selectedFigure.vision_analysis?.chart_type && (
                            <div className="text-[12px] space-y-1.5 pt-1.5 border-t" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}>
                              <div className="flex items-center justify-between gap-2">
                                <div>
                                  <strong>识别类型：</strong>
                                  {selectedFigure.vision_analysis.chart_type} ·{' '}
                                  <span className="font-mono">{selectedFigure.vision_analysis.model}</span>
                                </div>
                                <button
                                  type="button"
                                  onClick={applyVisionToDraft}
                                  className="text-[11.5px] px-2 py-0.5 rounded-md border hover:bg-[var(--dl-hover)] shrink-0"
                                  style={{ borderColor: 'var(--dl-border-strong)', background: 'var(--dl-card)', color: 'var(--dl-accent)' }}
                                >
                                  应用 FDV 建议
                                </button>
                              </div>
                              {selectedFigure.vision_analysis.note && (
                                <div className="text-[11.5px] text-amber-700 dark:text-amber-300">
                                  {selectedFigure.vision_analysis.note}
                                </div>
                              )}
                              {(selectedFigure.vision_analysis.quality_warnings || []).length > 0 && (
                                <div className="text-amber-600 dark:text-amber-400">
                                  <strong>排版提醒：</strong>
                                  {selectedFigure.vision_analysis.quality_warnings?.join('；')}
                                </div>
                              )}
                            </div>
                          )}
                        </div>

                        {/* Raw CSV Attachment */}
                        <div className="rounded-2xl border p-3.5 space-y-2" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                          <div className="flex items-center justify-between gap-2">
                            <div className="text-[13px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                              <FileSpreadsheet className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                              绑定原始实验数据表（CSV / TSV 真相源）
                            </div>
                            <label
                              className="inline-flex items-center gap-1 cursor-pointer rounded-lg border px-2.5 py-1 text-[12px] font-medium hover:bg-[var(--dl-hover)]"
                              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)', background: 'var(--dl-card)' }}
                            >
                              {uploadingData ? <Loader2 className="h-3 w-3 animate-spin" /> : <Upload className="h-3 w-3" />}
                              {selectedFigure.data_file_path ? '替换 CSV' : '上传 CSV'}
                              <input
                                type="file"
                                accept=".csv,.tsv"
                                disabled={uploadingData}
                                className="hidden"
                                onChange={(e) => {
                                  const f = e.currentTarget.files?.[0];
                                  if (f) void handleAttachCsv(f);
                                  e.currentTarget.value = '';
                                }}
                              />
                            </label>
                          </div>
                          {selectedFigure.data_summary?.columns && selectedFigure.data_summary.columns.length > 0 ? (
                            <div className="space-y-1">
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                {selectedFigure.data_summary.file_name} · {selectedFigure.data_summary.row_count} 行 · 已提取{' '}
                                <strong>{selectedFigure.data_summary.ground_truth_numbers?.length || 0}</strong> 个核验数值
                              </div>
                              <div className="flex flex-wrap gap-1.5">
                                {selectedFigure.data_summary.columns.slice(0, 6).map((c) => (
                                  <span
                                    key={c.name}
                                    className="text-[11px] font-mono px-2 py-0.5 rounded-md border"
                                    style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                                  >
                                    {c.name}: {c.numeric ? `${c.mean}±${c.std} [${c.min}..${c.max}]` : `${c.categories?.length || 0} 类`}
                                  </span>
                                ))}
                              </div>
                            </div>
                          ) : (
                            <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              绑定原始实验表后，起草正文与独立审稿核验将严格比对真实均值、标准差与极值，杜绝数值幻觉。
                            </div>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Editable Metadata, Subfigures (a/b/c), Caption & Quantitative Findings */}
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                      <div className="space-y-1">
                        <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                          LaTeX 标签 (\label)
                        </label>
                        <input
                          value={figDraft.label}
                          onChange={(e) => setFigDraft({ ...figDraft, label: e.target.value })}
                          className="w-full rounded-xl border px-3 py-1.5 text-[13px] font-mono outline-none"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                          图件标题
                        </label>
                        <input
                          value={figDraft.title}
                          onChange={(e) => setFigDraft({ ...figDraft, title: e.target.value })}
                          className="w-full rounded-xl border px-3 py-1.5 text-[13px] outline-none"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                          双栏排版跨度
                        </label>
                        <div className="grid grid-cols-2 gap-1.5">
                          <button
                            type="button"
                            onClick={() => setFigDraft({ ...figDraft, layout_span: 'single', width_spec: '0.96\\linewidth' })}
                            className="py-1.5 rounded-xl border text-[12px] transition"
                            style={{
                              background: figDraft.layout_span === 'single' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                              borderColor: figDraft.layout_span === 'single' ? 'var(--dl-accent)' : 'var(--dl-border)',
                              color: 'var(--dl-text)',
                            }}
                          >
                            单栏 figure
                          </button>
                          <button
                            type="button"
                            onClick={() => setFigDraft({ ...figDraft, layout_span: 'double', width_spec: '0.92\\textwidth' })}
                            className="py-1.5 rounded-xl border text-[12px] transition"
                            style={{
                              background: figDraft.layout_span === 'double' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                              borderColor: figDraft.layout_span === 'double' ? 'var(--dl-accent)' : 'var(--dl-border)',
                              color: 'var(--dl-text)',
                            }}
                          >
                            跨双栏 figure*
                          </button>
                        </div>
                      </div>
                    </div>

                    {/* Subfigure Panels (a/b/c) */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <label className="text-[12.5px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                          <Layers className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                          子图面板标注（a / b / c）
                        </label>
                        <button
                          type="button"
                          onClick={() => {
                            const nextLetter = String.fromCharCode(97 + figDraft.subfigures.length);
                            setFigDraft({
                              ...figDraft,
                              subfigures: [...figDraft.subfigures, { panel: nextLetter, title: '', finding: '' }],
                            });
                          }}
                          className="inline-flex items-center gap-1 text-[12px] px-2.5 py-1 rounded-lg border hover:bg-[var(--dl-hover)]"
                          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        >
                          <Plus className="h-3 w-3" /> 添加子图
                        </button>
                      </div>
                      {figDraft.subfigures.length > 0 && (
                        <div className="space-y-1.5">
                          {figDraft.subfigures.map((sf, i) => (
                            <div key={i} className="grid grid-cols-12 gap-2 items-center">
                              <input
                                value={sf.panel}
                                onChange={(e) => {
                                  const next = [...figDraft.subfigures];
                                  next[i] = { ...next[i], panel: e.target.value };
                                  setFigDraft({ ...figDraft, subfigures: next });
                                }}
                                placeholder="a"
                                className="col-span-1 rounded-lg border px-2 py-1 text-[12.5px] font-mono text-center outline-none"
                                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                              />
                              <input
                                value={sf.title}
                                onChange={(e) => {
                                  const next = [...figDraft.subfigures];
                                  next[i] = { ...next[i], title: e.target.value };
                                  setFigDraft({ ...figDraft, subfigures: next });
                                }}
                                placeholder="子图标题（如 Accuracy vs. Epochs）"
                                className="col-span-4 rounded-lg border px-2.5 py-1 text-[12.5px] outline-none"
                                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                              />
                              <input
                                value={sf.finding}
                                onChange={(e) => {
                                  const next = [...figDraft.subfigures];
                                  next[i] = { ...next[i], finding: e.target.value };
                                  setFigDraft({ ...figDraft, subfigures: next });
                                }}
                                placeholder="核心定量结论（如 94.2% vs. Baseline 88.6%）"
                                className="col-span-6 rounded-lg border px-2.5 py-1 text-[12.5px] outline-none"
                                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                              />
                              <button
                                type="button"
                                onClick={() =>
                                  setFigDraft({
                                    ...figDraft,
                                    subfigures: figDraft.subfigures.filter((_, j) => j !== i),
                                  })
                                }
                                className="col-span-1 h-7 rounded-lg flex items-center justify-center hover:bg-rose-500/15 hover:text-rose-600"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <div className="space-y-1">
                        <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                          发表级图注（LaTeX \caption）
                        </label>
                        <textarea
                          rows={3}
                          value={figDraft.caption}
                          onChange={(e) => setFigDraft({ ...figDraft, caption: e.target.value })}
                          placeholder="撰写自包含英文或中文学术图注…"
                          className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none resize-none"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        />
                      </div>
                      <div className="space-y-1">
                        <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                          定量核心结论（每行一条，用于正文写作与审稿数值核验）
                        </label>
                        <textarea
                          rows={3}
                          value={figDraft.key_findings_text}
                          onChange={(e) => setFigDraft({ ...figDraft, key_findings_text: e.target.value })}
                          placeholder="例如：Our method reaches 94.2% F1 (+5.6% over baseline, p < 0.001)."
                          className="w-full rounded-xl border px-3 py-2 text-[13px] outline-none resize-none"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                        />
                      </div>
                    </div>

                    {/* Live LaTeX Preview + Save */}
                    <div className="rounded-2xl border p-3.5 space-y-2" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[12px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text-secondary)' }}>
                          <Code2 className="h-3.5 w-3.5" /> 自动生成 LaTeX 图件代码
                        </span>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard?.writeText(selectedFigure.latex_snippet || '');
                              onShowToast('已复制 LaTeX figure 代码');
                            }}
                            className="inline-flex items-center gap-1 text-[12px] px-2.5 py-1 rounded-lg border hover:bg-[var(--dl-hover)]"
                            style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-card)', color: 'var(--dl-text)' }}
                          >
                            <Copy className="h-3 w-3" /> 复制代码
                          </button>
                          <button
                            type="button"
                            disabled={savingFig}
                            onClick={() => void handleSaveFigure()}
                            className="inline-flex items-center gap-1 text-[12.5px] font-medium px-3.5 py-1 rounded-lg transition hover:opacity-90 disabled:opacity-50"
                            style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                          >
                            {savingFig ? <Loader2 className="h-3 w-3 animate-spin" /> : <Save className="h-3 w-3" />}
                            保存图件标注
                          </button>
                        </div>
                      </div>
                      <pre className="text-[11.5px] font-mono overflow-x-auto whitespace-pre-wrap leading-relaxed" style={{ color: 'var(--dl-text)' }}>
                        {selectedFigure.latex_snippet}
                      </pre>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        ) : tab === 'write' ? (
          /* ===================== TAB 3: JOINT LATEX WRITING STUDIO ===================== */
          <div className="max-w-7xl mx-auto px-6 py-5 space-y-4">
            {/* Generation & Export Action Bar */}
            <div className="dl-card rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={writerModelId}
                    onChange={(e) => setWriterModelId(e.target.value)}
                    className="rounded-xl border px-3 py-1.5 text-[13px] outline-none"
                    style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    {modelChoices.map((m) => (
                      <option key={m.id} value={m.id}>
                        写作模型：{m.label}
                      </option>
                    ))}
                  </select>

                  <button
                    type="button"
                    disabled={drafting !== null}
                    onClick={() => void handleDraft('results_discussion')}
                    className="inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[13px] font-medium transition hover:opacity-90 disabled:opacity-50"
                    style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                  >
                    {drafting === 'results_discussion' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <FileText className="h-3.5 w-3.5" />
                    )}
                    基于 Fig 1..{activeFigures.length || 'N'} 起草 Results & Discussion
                  </button>

                  <button
                    type="button"
                    disabled={drafting !== null}
                    onClick={() => void handleDraft('full')}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[13px] hover:bg-[var(--dl-hover)] disabled:opacity-50"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {drafting === 'full' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileText className="h-3.5 w-3.5" />}
                    起草全文 LaTeX
                  </button>

                  <button
                    type="button"
                    disabled={drafting !== null}
                    onClick={() => void handleDraft('adapt')}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[13px] hover:bg-[var(--dl-hover)] disabled:opacity-50"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {drafting === 'adapt' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                    跨会场改排
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={savingPaper}
                    onClick={() => void handleSaveTexAndBib()}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[12.5px] font-medium hover:bg-[var(--dl-hover)]"
                    style={{
                      borderColor: texDirty ? '#f59e0b' : 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                    title="保存手稿（支持 Ctrl+S）"
                  >
                    <Save className="h-3.5 w-3.5" />
                    <span>保存</span>
                    {texDirty && <span className="h-1.5 w-1.5 rounded-full bg-amber-500" title="有未保存更改" />}
                  </button>
                  <button
                    type="button"
                    disabled={compiling}
                    onClick={() => void handleCompileCheck()}
                    className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[12.5px] font-medium hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    {compiling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    编译检查
                  </button>
                  <a
                    href={api.paperExportZipUrl(activePaper.id)}
                    className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[12.5px] font-medium hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    <Download className="h-3.5 w-3.5" /> 投稿包 (ZIP)
                  </a>
                  <button
                    type="button"
                    onClick={() => void api.exportMarkdown(texDraft, 'docx', activePaper.title.slice(0, 40) || 'manuscript')}
                    className="inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-[12.5px] font-medium hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    <Download className="h-3.5 w-3.5" /> Word (.docx)
                  </button>
                </div>
              </div>

              <input
                value={writerInstr}
                onChange={(e) => setWriterInstr(e.target.value)}
                placeholder="可选补充写作指令（例如：英文顶刊风格，重点分析 Fig. 1 与 Fig. 2 的消融对比并讨论局限性…）"
                className="w-full rounded-xl border px-3.5 py-2 text-[13px] outline-none"
                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              />

              {draftNotice && (
                <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-3.5 py-2 text-[12px] text-amber-700 dark:text-amber-300 flex items-center justify-between gap-2">
                  <span>{draftNotice}</span>
                  <button type="button" onClick={() => setDraftNotice('')} className="opacity-70 hover:opacity-100">
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              {compileResult && (
                <div
                  className="rounded-xl border px-3.5 py-2.5 text-[12.5px] space-y-1"
                  style={{
                    borderColor: compileResult.compiled ? '#10b981' : '#f59e0b',
                    background: compileResult.compiled ? 'rgba(16,185,129,0.08)' : 'rgba(245,158,11,0.08)',
                    color: 'var(--dl-text)',
                  }}
                >
                  <div className="font-medium">{compileResult.message}</div>
                  {compileResult.errors.length > 0 && (
                    <pre className="text-[11.5px] font-mono whitespace-pre-wrap text-rose-600 dark:text-rose-400">
                      {compileResult.errors.join('\n')}
                    </pre>
                  )}
                </div>
              )}
            </div>

            {/* Editor + Quick Insert Sidebar */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
              <div className="lg:col-span-8 dl-card rounded-2xl overflow-hidden flex flex-col">
                <div
                  className="px-3 py-2 border-b flex items-center justify-between"
                  style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
                >
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setEditorDoc('tex')}
                      className="px-3 py-1 rounded-lg text-[12.5px] font-mono transition"
                      style={{
                        background: editorDoc === 'tex' ? 'var(--dl-card)' : 'transparent',
                        color: editorDoc === 'tex' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                        fontWeight: editorDoc === 'tex' ? 600 : 400,
                      }}
                    >
                      main.tex
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditorDoc('bib')}
                      className="px-3 py-1 rounded-lg text-[12.5px] font-mono transition"
                      style={{
                        background: editorDoc === 'bib' ? 'var(--dl-card)' : 'transparent',
                        color: editorDoc === 'bib' ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                        fontWeight: editorDoc === 'bib' ? 600 : 400,
                      }}
                    >
                      references.bib ({bibKeysInDraft.length})
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => setTab('audit')}
                    className="text-[12px] font-medium hover:underline"
                    style={{ color: 'var(--dl-accent)' }}
                  >
                    进入审稿与引文核验 →
                  </button>
                </div>

                {editorDoc === 'tex' ? (
                  <textarea
                    ref={texAreaRef}
                    value={texDraft}
                    onChange={(e) => setTexDraft(e.target.value)}
                    spellCheck={false}
                    className="w-full min-h-[540px] p-4 font-mono text-[12.5px] leading-relaxed outline-none resize-y"
                    style={{ background: 'var(--dl-bg)', color: 'var(--dl-text)' }}
                  />
                ) : (
                  <textarea
                    value={bibDraft}
                    onChange={(e) => setBibDraft(e.target.value)}
                    spellCheck={false}
                    placeholder="@article{vaswani2017attention,&#10;  title = {{Attention Is All You Need}},&#10;  author = {Ashish Vaswani and ...},&#10;  year = {2017},&#10;  doi = {10.48550/arXiv.1706.03762}&#10;}"
                    className="w-full min-h-[540px] p-4 font-mono text-[12.5px] leading-relaxed outline-none resize-y"
                    style={{ background: 'var(--dl-bg)', color: 'var(--dl-text)' }}
                  />
                )}
              </div>

              {/* Right Quick-Insert Panel */}
              <div className="lg:col-span-4 space-y-4">
                {/* Insert Figures */}
                <div className="dl-card rounded-2xl p-4 space-y-2.5">
                  <div className="text-[13.5px] font-semibold flex items-center justify-between" style={{ color: 'var(--dl-text)' }}>
                    <span>一键插入图件引用 / LaTeX 块</span>
                    <span className="text-[11.5px] font-normal" style={{ color: 'var(--dl-text-muted)' }}>
                      {activeFigures.length} 张图
                    </span>
                  </div>
                  {activeFigures.length === 0 ? (
                    <div className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      请先在「科研图件库」上传实验图件。
                    </div>
                  ) : (
                    <div className="space-y-2 max-h-[260px] overflow-y-auto pr-1">
                      {activeFigures.map((fig) => (
                        <div
                          key={fig.id}
                          className="rounded-xl border p-2.5 space-y-1.5"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[12.5px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                              Fig. {fig.order_index} · {fig.title}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => insertAtTexCursor(`Figure~\\ref{${fig.label}}`)}
                              className="flex-1 text-[11.5px] font-mono py-1 px-2 rounded-lg border hover:bg-[var(--dl-hover)] truncate"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-accent)' }}
                            >
                              + \ref&#123;{fig.label}&#125;
                            </button>
                            <button
                              type="button"
                              onClick={() => insertAtTexCursor(`\n${fig.latex_snippet || ''}\n`)}
                              className="text-[11.5px] py-1 px-2 rounded-lg border hover:bg-[var(--dl-hover)] shrink-0"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                            >
                              + figure 块
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Live Verified Literature Search -> Insert BibTeX */}
                <div className="dl-card rounded-2xl p-4 space-y-2.5">
                  <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    检索真实文献并导入 BibTeX
                  </div>
                  <form onSubmit={handleSearchBib} className="flex gap-1.5">
                    <input
                      value={bibSearchQ}
                      onChange={(e) => setBibSearchQ(e.target.value)}
                      placeholder="输入英文关键词或 DOI…"
                      className="flex-1 rounded-xl border px-3 py-1.5 text-[12.5px] outline-none"
                      style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />
                    <button
                      type="submit"
                      disabled={bibSearching || !bibSearchQ.trim()}
                      className="rounded-xl px-3 py-1.5 text-[12.5px] font-medium disabled:opacity-45"
                      style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                    >
                      {bibSearching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : '检索'}
                    </button>
                  </form>
                  {bibHits.length > 0 && (
                    <div className="space-y-2 max-h-[220px] overflow-y-auto pr-1">
                      {bibHits.map((hit) => (
                        <div
                          key={hit.cite_key + hit.title}
                          className="rounded-xl border p-2.5 space-y-1 text-[12px]"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                        >
                          <div className="font-medium line-clamp-2" style={{ color: 'var(--dl-text)' }}>
                            {hit.title}
                          </div>
                          <div className="text-[11px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                            {(hit.authors || []).slice(0, 2).join(', ')} · {hit.year || ''} · {hit.venue || ''}
                          </div>
                          <div className="flex items-center gap-1.5 pt-0.5">
                            <button
                              type="button"
                              onClick={() => appendBibEntry(hit.bibtex, hit.cite_key)}
                              className="text-[11px] px-2 py-0.5 rounded-md border hover:bg-[var(--dl-hover)]"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                            >
                              + 加入 .bib
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                appendBibEntry(hit.bibtex, hit.cite_key);
                                insertAtTexCursor(`\\cite{${hit.cite_key}}`);
                              }}
                              className="text-[11px] font-mono px-2 py-0.5 rounded-md border hover:bg-[var(--dl-hover)]"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-accent)' }}
                            >
                              + \cite&#123;{hit.cite_key}&#125;
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {bibKeysInDraft.length > 0 && (
                    <div className="pt-2 border-t space-y-1.5" style={{ borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        已登记引文键（点击插入正文）：
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {bibKeysInDraft.map((k) => (
                          <button
                            key={k}
                            type="button"
                            onClick={() => insertAtTexCursor(`\\cite{${k}}`)}
                            className="text-[11.5px] font-mono px-2 py-0.5 rounded-md border hover:bg-[var(--dl-hover)]"
                            style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                          >
                            \cite&#123;{k}&#125;
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        ) : (
          /* ===================== TAB 4: INDEPENDENT REVIEW & BIBTEX AUDIT ===================== */
          <div className="max-w-7xl mx-auto px-6 py-6 grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
            {/* Left Card: Independent Review Agent & Numerical Consistency Auditor */}
            <section className="dl-card rounded-3xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[16px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                    <Shield className="h-4.5 w-4.5" style={{ color: 'var(--dl-accent)' }} />
                    独立审稿核验与数值一致性拦截
                  </h2>
                  <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--dl-text-secondary)' }}>
                    逐条比对正文数值与图件 / 原始 CSV 真相池，拦截无依据数值、统计越界与悬空图引用。
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={reviewerModelId}
                  onChange={(e) => setReviewerModelId(e.target.value)}
                  className="flex-1 min-w-[180px] rounded-xl border px-3 py-2 text-[13px] outline-none"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                >
                  {modelChoices.map((m) => (
                    <option key={m.id} value={m.id}>
                      独立审稿模型：{m.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={reviewing}
                  onClick={() => void handleRunReview()}
                  className="inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13.5px] font-medium transition hover:opacity-90 disabled:opacity-50"
                  style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  {reviewing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Shield className="h-4 w-4" />}
                  启动独立审稿核验
                </button>
              </div>

              {reviewDet ? (
                <div className="space-y-4">
                  {/* Scorecard */}
                  <div className="grid grid-cols-3 gap-2.5">
                    <div className="rounded-2xl border p-3 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        投稿就绪度
                      </div>
                      <div
                        className="text-[24px] font-bold mt-0.5"
                        style={{
                          color:
                            reviewDet.readiness_score >= 85
                              ? '#10b981'
                              : reviewDet.readiness_score >= 65
                                ? '#f59e0b'
                                : '#ef4444',
                        }}
                      >
                        {reviewDet.readiness_score}
                        <span className="text-[12px] font-normal opacity-60">/100</span>
                      </div>
                    </div>
                    <div className="rounded-2xl border p-3 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        无依据数值拦截
                      </div>
                      <div
                        className="text-[24px] font-bold mt-0.5"
                        style={{ color: reviewDet.ungrounded_numbers.length > 0 ? '#ef4444' : '#10b981' }}
                      >
                        {reviewDet.ungrounded_numbers.length}
                      </div>
                    </div>
                    <div className="rounded-2xl border p-3 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        审稿评级
                      </div>
                      <div className="text-[13px] font-semibold mt-1.5 leading-snug" style={{ color: 'var(--dl-text)' }}>
                        {peerReview?.verdict === 'Ready for Submission'
                          ? '可投稿 (Ready)'
                          : peerReview?.verdict === 'Minor Revision'
                            ? '小修 (Minor)'
                            : peerReview?.verdict === 'Major Revision'
                              ? '大修 (Major)'
                              : peerReview?.verdict || '—'}
                      </div>
                    </div>
                  </div>

                  {/* Critical Stat Sanity Issues */}
                  {reviewDet.stat_sanity_issues.length > 0 && (
                    <div className="rounded-2xl border border-rose-500/40 bg-rose-500/10 p-3.5 space-y-1.5">
                      <div className="text-[13px] font-semibold text-rose-600 dark:text-rose-400 flex items-center gap-1.5">
                        <ShieldAlert className="h-4 w-4" /> 统计学数学越界错误（必须修复）
                      </div>
                      {reviewDet.stat_sanity_issues.map((it, idx) => (
                        <div key={idx} className="text-[12.5px] space-y-0.5">
                          <div className="font-medium text-rose-700 dark:text-rose-300">
                            L{it.line} · {it.message}
                          </div>
                          <div className="font-mono text-[11.5px] opacity-80 truncate">{it.excerpt}</div>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Ungrounded Numbers Interceptor */}
                  {reviewDet.ungrounded_numbers.length > 0 ? (
                    <div className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-3.5 space-y-2">
                      <div className="text-[13px] font-semibold text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
                        <AlertTriangle className="h-4 w-4" /> 拦截到无依据正文数值（共 {reviewDet.ungrounded_numbers.length} 处 · 已比对 {reviewDet.ground_truth_count} 项真相数值）
                      </div>
                      <div className="space-y-1.5 max-h-[200px] overflow-y-auto pr-1">
                        {reviewDet.ungrounded_numbers.map((item, idx) => (
                          <div
                            key={idx}
                            className="rounded-xl px-3 py-2 text-[12px]"
                            style={{ background: 'var(--dl-card)' }}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono font-semibold text-amber-700 dark:text-amber-300">
                                L{item.line} · 数值「{item.value}」
                              </span>
                            </div>
                            <div className="font-mono text-[11px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                              {item.excerpt}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-[12.5px] text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
                      <CheckCircle2 className="h-4 w-4 shrink-0" />
                      正文数值与已上传图表/CSV 真相池（{reviewDet.ground_truth_count} 项）一致，未发现明显无依据数值。
                    </div>
                  )}

                  {/* Figure Cross-Ref & Layout Checks */}
                  {(reviewDet.dangling_fig_refs.length > 0 ||
                    reviewDet.unreferenced_figs.length > 0 ||
                    reviewDet.dangling_cites.length > 0 ||
                    reviewDet.layout_issues.length > 0) && (
                    <div className="rounded-2xl border p-3.5 space-y-2 text-[12.5px]" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                        图表引用与排版合规核查
                      </div>
                      {reviewDet.dangling_fig_refs.length > 0 && (
                        <div className="text-rose-600 dark:text-rose-400">
                          • 悬空图引用（\ref 目标不存在）：{reviewDet.dangling_fig_refs.join(', ')}
                        </div>
                      )}
                      {reviewDet.unreferenced_figs.length > 0 && (
                        <div className="text-amber-700 dark:text-amber-300">
                          • 尚未在正文通过 \ref 讨论的图件：{reviewDet.unreferenced_figs.join(', ')}
                        </div>
                      )}
                      {reviewDet.dangling_cites.length > 0 && (
                        <div className="text-rose-600 dark:text-rose-400">
                          • 正文 \cite 缺失于 references.bib：{reviewDet.dangling_cites.join(', ')}
                        </div>
                      )}
                      {reviewDet.layout_issues.map((li, i) => (
                        <div key={i} style={{ color: 'var(--dl-text-secondary)' }}>
                          • [{li.figure}] {li.message}
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Independent Reviewer Summary & Issues */}
                  {peerReview && (
                    <div className="rounded-2xl border p-4 space-y-3" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="flex items-center justify-between text-[13px]">
                        <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                          独立审稿人意见
                        </span>
                        <span className="font-mono text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                          {peerReview.reviewer_model}
                        </span>
                      </div>
                      {Object.keys(peerReview.scores || {}).length > 0 && (
                        <div className="grid grid-cols-5 gap-1.5">
                          {Object.entries(peerReview.scores).map(([k, v]) => (
                            <div
                              key={k}
                              className="rounded-xl p-2 text-center border"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
                            >
                              <div className="text-[10.5px] uppercase truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                {k}
                              </div>
                              <div className="text-[15px] font-bold" style={{ color: 'var(--dl-accent)' }}>
                                {v}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                      {peerReview.summary && (
                        <p className="text-[13px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                          {peerReview.summary}
                        </p>
                      )}
                      {peerReview.major_issues.length > 0 && (
                        <div className="space-y-1">
                          <div className="text-[12px] font-semibold text-rose-600 dark:text-rose-400">Major Issues</div>
                          <ul className="list-disc pl-4 space-y-1 text-[12.5px]" style={{ color: 'var(--dl-text)' }}>
                            {peerReview.major_issues.map((m, i) => (
                              <li key={i}>{m}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {peerReview.minor_issues.length > 0 && (
                        <div className="space-y-1">
                          <div className="text-[12px] font-semibold text-amber-600 dark:text-amber-400">Minor Issues</div>
                          <ul className="list-disc pl-4 space-y-1 text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                            {peerReview.minor_issues.map((m, i) => (
                              <li key={i}>{m}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed py-12 text-center text-[13.5px]" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
                  点击上方「启动独立审稿核验」执行程序化数值比对 + 独立 Reviewer 模型评审。
                </div>
              )}
            </section>

            {/* Right Card: Live BibTeX Hallucination & Metadata Verifier */}
            <section className="dl-card rounded-3xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[16px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                    <CheckCircle2 className="h-4.5 w-4.5" style={{ color: 'var(--dl-accent)' }} />
                    BibTeX 参考文献真伪与撤稿校验
                  </h2>
                  <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--dl-text-secondary)' }}>
                    直连 CrossRef + OpenAlex 双源核查 DOI、题名、作者与年份，拦截大模型编造引文并支持一键修复。
                  </p>
                </div>
                <button
                  type="button"
                  disabled={verifyingBib}
                  onClick={() => void handleVerifyBib()}
                  className="inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[13.5px] font-medium transition hover:opacity-90 disabled:opacity-50"
                  style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  {verifyingBib ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                  校验全部 BibTeX
                </button>
              </div>

              {bibReport?.counts ? (
                <div className="space-y-3.5">
                  <div className="grid grid-cols-4 gap-2">
                    <div className="rounded-xl border p-2.5 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>已核实</div>
                      <div className="text-[20px] font-bold text-emerald-600 dark:text-emerald-400">{bibReport.counts.verified}</div>
                    </div>
                    <div className="rounded-xl border p-2.5 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>字段冲突</div>
                      <div className="text-[20px] font-bold text-amber-600 dark:text-amber-400">{bibReport.counts.mismatch}</div>
                    </div>
                    <div className="rounded-xl border p-2.5 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>已撤稿</div>
                      <div className="text-[20px] font-bold text-rose-600 dark:text-rose-400">{bibReport.counts.retracted}</div>
                    </div>
                    <div className="rounded-xl border p-2.5 text-center" style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}>
                      <div className="text-[11px]" style={{ color: 'var(--dl-text-muted)' }}>疑似伪造</div>
                      <div className="text-[20px] font-bold text-rose-600 dark:text-rose-400">{bibReport.counts.fabricated}</div>
                    </div>
                  </div>

                  {(bibReport.missing_in_bib || []).length > 0 && (
                    <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3.5 py-2 text-[12.5px] text-amber-700 dark:text-amber-300">
                      正文引用了但 references.bib 缺失的键：{bibReport.missing_in_bib?.join(', ')}
                    </div>
                  )}

                  <div className="space-y-2.5 max-h-[460px] overflow-y-auto pr-1">
                    {(bibReport.entries || []).map((entry) => {
                      const badge =
                        entry.status === 'verified'
                          ? { text: '已核实', cls: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300', Icon: CheckCircle2 }
                          : entry.status === 'mismatch'
                            ? { text: '字段冲突', cls: 'bg-amber-500/15 text-amber-700 dark:text-amber-300', Icon: AlertTriangle }
                            : entry.status === 'retracted'
                              ? { text: '已撤稿', cls: 'bg-rose-500/15 text-rose-700 dark:text-rose-300', Icon: ShieldAlert }
                              : { text: '疑似伪造', cls: 'bg-rose-500/15 text-rose-700 dark:text-rose-300', Icon: XCircle };
                      const Icon = badge.Icon;
                      return (
                        <div
                          key={entry.key}
                          className="rounded-2xl border p-3.5 space-y-2"
                          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                                  {entry.key}
                                </span>
                                <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${badge.cls}`}>
                                  <Icon className="h-3 w-3" /> {badge.text}
                                </span>
                              </div>
                              <div className="text-[13px] font-medium mt-1" style={{ color: 'var(--dl-text)' }}>
                                {entry.title || '（无题名）'}
                              </div>
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                {entry.year || '年份缺失'} · {entry.doi || '无 DOI'} · 核验源：{entry.source}
                              </div>
                            </div>
                            {entry.status === 'mismatch' && entry.fixed_bibtex && (
                              <button
                                type="button"
                                onClick={() => void handleApplyBibFix(entry)}
                                className="rounded-lg px-2.5 py-1 text-[11.5px] font-medium shrink-0"
                                style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                              >
                                应用官方修复
                              </button>
                            )}
                          </div>
                          {entry.issues.length > 0 && (
                            <ul className="list-disc pl-4 space-y-0.5 text-[12px] text-rose-600 dark:text-rose-400">
                              {entry.issues.map((iss, i) => (
                                <li key={i}>{iss}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      );
                    })}
                    {(bibReport.entries || []).length === 0 && (
                      <div className="text-center py-8 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                        当前 references.bib 为空。请在「图文联合写作 → references.bib」粘贴或检索真实文献后校验。
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed py-12 text-center text-[13.5px]" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
                  点击「校验全部 BibTeX」即可批量比对 CrossRef 与 OpenAlex 权威题录数据库。
                </div>
              )}
            </section>
          </div>
        )}
      </div>

      {/* Add Custom Venue Modal */}
      {showAddVenue && (
        <div
          className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4 dl-overlay-in"
          onClick={() => setShowAddVenue(false)}
        >
          <form
            onSubmit={handleAddCustomVenue}
            onClick={(e) => e.stopPropagation()}
            className="dl-popover dl-pop-in w-full max-w-md rounded-3xl p-6 space-y-3.5"
          >
            <h3 className="text-[17px] font-semibold">添加自定义会议或期刊</h3>
            <input
              required
              placeholder="简称（如 Cell / Science Robotics）"
              value={customVenue.short_name}
              onChange={(e) => setCustomVenue({ ...customVenue, short_name: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <input
              required
              placeholder="完整名称"
              value={customVenue.name}
              onChange={(e) => setCustomVenue({ ...customVenue, name: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <select
              value={customVenue.discipline}
              onChange={(e) => setCustomVenue({ ...customVenue, discipline: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            >
              {disciplines
                .filter((d) => d !== 'All disciplines')
                .map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
            </select>
            <input
              placeholder="截稿说明（如 Rolling Submission / AoE）"
              value={customVenue.deadline_label}
              onChange={(e) => setCustomVenue({ ...customVenue, deadline_label: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <textarea
              rows={2}
              placeholder="格式要求或单双栏备注（写 two-column 自动识别为双栏）"
              value={customVenue.notes}
              onChange={(e) => setCustomVenue({ ...customVenue, notes: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddVenue(false)}
                className="rounded-xl border px-4 py-2 text-[14px]"
                style={{ borderColor: 'var(--dl-border-strong)' }}
              >
                取消
              </button>
              <button
                type="submit"
                className="rounded-xl px-4 py-2 text-[14px] font-medium"
                style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
              >
                保存
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
