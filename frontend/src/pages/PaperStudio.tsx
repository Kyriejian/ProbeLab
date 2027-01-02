import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  BookMarked,
  BookOpen,
  Calendar,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  Gem,
  Image as ImageIcon,
  Layers,
  Loader2,
  Maximize2,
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
import { api, ApiError } from '../api';
import { dispatchOpenCrystalsEvent, fetchVerifiedCrystals } from '../apiMatrixR7';
import { probeR9Capabilities } from '../apiR9Science';
import { ClaimEntailmentPanel } from '../components/ClaimEntailmentPanel';
import { SubmissionGatePanel } from '../components/SubmissionGatePanel';
import { EmptyState, SegmentedControl, StatusBanner, WorkspaceHeaderSlot, useDialog } from '../components/ui';
import type { EvidencePeekTarget } from '../types/r8Integrity';
import type { R9Capabilities } from '../types/r9Science';
import type { CrystalItem } from '../types/r7Matrix';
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
  onDirtyChange?: (dirty: boolean) => void;
  onOpenEvidencePeek?: (target: EvidencePeekTarget) => void;
}

type StudioTab = 'setup' | 'figures' | 'write' | 'audit';
type FigureInspectorTab = 'caption' | 'vision_csv' | 'latex';

const PEER_SCORE_LABELS: Record<string, string> = {
  novelty: '创新性',
  originality: '创新性',
  rigor: '严谨性',
  soundness: '严谨性',
  methodology: '严谨性',
  evidence: '证据充分度',
  evidence_sufficiency: '证据充分度',
  experiments: '证据充分度',
  clarity: '表达清晰度',
  presentation: '表达清晰度',
  writing: '表达清晰度',
  impact: '学术影响力',
  significance: '学术影响力',
  overall: '综合评分',
};

function formatScoreLabel(key: string): string {
  const k = String(key || '').trim().toLowerCase();
  return PEER_SCORE_LABELS[k] || key;
}

function formatScoreValue(val: unknown): string {
  const n = Number(val);
  return Number.isFinite(n) ? n.toFixed(1) : '—';
}

function findLineForToken(text: string, token: string): number {
  if (!text || !token) return 1;
  const lines = text.split('\n');
  const idx = lines.findIndex((ln) => ln.includes(token));
  return idx >= 0 ? idx + 1 : 1;
}

const EDITOR_LINE_HEIGHT = 22;

interface LineNumberedEditorProps {
  value: string;
  onChange: (next: string) => void;
  textareaRef?: React.MutableRefObject<HTMLTextAreaElement | null>;
  placeholder?: string;
  highlightedLine?: number | null;
  onClearHighlight?: () => void;
  ariaLabel: string;
  testId?: string;
}

const LineNumberedEditor: React.FC<LineNumberedEditorProps> = ({
  value,
  onChange,
  textareaRef,
  placeholder,
  highlightedLine,
  onClearHighlight,
  ariaLabel,
  testId,
}) => {
  const internalRef = useRef<HTMLTextAreaElement | null>(null);
  const gutterRef = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [cursorLine, setCursorLine] = useState<number>(1);

  const setRefs = useCallback(
    (el: HTMLTextAreaElement | null) => {
      internalRef.current = el;
      if (textareaRef) textareaRef.current = el;
    },
    [textareaRef],
  );

  const lineCount = useMemo(() => Math.max(1, (value || '').split('\n').length), [value]);
  const linesArr = useMemo(() => Array.from({ length: lineCount }, (_, i) => i + 1), [lineCount]);

  const updateCursorLine = useCallback(() => {
    const el = internalRef.current;
    if (!el) return;
    const pos = el.selectionStart ?? 0;
    const ln = el.value.slice(0, pos).split('\n').length;
    setCursorLine(ln);
  }, []);

  useEffect(() => {
    if (!highlightedLine || highlightedLine < 1) return;
    const el = internalRef.current;
    if (!el) return;
    const lines = (value || '').split('\n');
    const clampedLine = Math.min(highlightedLine, Math.max(1, lines.length));
    let charStart = 0;
    for (let i = 0; i < clampedLine - 1; i++) {
      charStart += lines[i].length + 1;
    }
    const charEnd = charStart + (lines[clampedLine - 1]?.length || 0);
    const targetScroll = Math.max(0, (clampedLine - 6) * EDITOR_LINE_HEIGHT);
    el.focus();
    el.setSelectionRange(charStart, charEnd);
    el.scrollTop = targetScroll;
    if (gutterRef.current) gutterRef.current.scrollTop = targetScroll;
    setScrollTop(targetScroll);
    setCursorLine(clampedLine);
  }, [highlightedLine]);

  const handleScroll = (e: React.UIEvent<HTMLTextAreaElement>) => {
    const top = e.currentTarget.scrollTop;
    setScrollTop(top);
    if (gutterRef.current) gutterRef.current.scrollTop = top;
  };

  const activeHighlightLine = highlightedLine && highlightedLine >= 1 ? highlightedLine : null;
  const highlightTopPx = activeHighlightLine ? 16 + (activeHighlightLine - 1) * EDITOR_LINE_HEIGHT - scrollTop : -999;

  return (
    <div
      data-testid={testId}
      className="relative flex w-full h-[540px] min-h-[420px] overflow-hidden"
      style={{ background: 'var(--dl-bg)' }}
    >
      {/* Synced Line-Number Gutter */}
      <div
        ref={gutterRef}
        aria-hidden="true"
        className="w-[48px] shrink-0 overflow-hidden select-none border-r py-4 text-right font-mono text-[12px] dl-tabular"
        style={{
          background: 'var(--dl-wash-bg)',
          borderColor: 'var(--dl-border-soft)',
          color: 'var(--dl-text-muted)',
        }}
      >
        {linesArr.map((ln) => {
          const isTarget = activeHighlightLine === ln;
          const isCursor = cursorLine === ln;
          return (
            <div
              key={ln}
              className="pr-2.5"
              style={{
                height: `${EDITOR_LINE_HEIGHT}px`,
                lineHeight: `${EDITOR_LINE_HEIGHT}px`,
                backgroundColor: isTarget
                  ? 'var(--dl-status-warn-bg)'
                  : isCursor
                    ? 'var(--dl-hover)'
                    : 'transparent',
                color: isTarget
                  ? 'var(--dl-status-warn)'
                  : isCursor
                    ? 'var(--dl-text)'
                    : 'var(--dl-text-muted)',
                fontWeight: isTarget || isCursor ? 600 : 400,
              }}
            >
              {ln}
            </div>
          );
        })}
      </div>

      {/* Code Textarea with Synced Highlight Band */}
      <div className="relative flex-1 min-w-0 h-full overflow-hidden">
        {activeHighlightLine && highlightTopPx >= -EDITOR_LINE_HEIGHT && highlightTopPx <= 600 && (
          <div
            aria-hidden="true"
            data-testid="editor-highlighted-line-band"
            className="pointer-events-none absolute left-0 right-0 border-y"
            style={{
              top: `${highlightTopPx}px`,
              height: `${EDITOR_LINE_HEIGHT}px`,
              backgroundColor: 'var(--dl-status-warn-bg)',
              borderColor: 'var(--dl-status-warn-border)',
              opacity: 0.65,
            }}
          />
        )}
        <textarea
          ref={setRefs}
          aria-label={ariaLabel}
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            if (activeHighlightLine && onClearHighlight) onClearHighlight();
            updateCursorLine();
          }}
          onClick={updateCursorLine}
          onKeyUp={updateCursorLine}
          onScroll={handleScroll}
          spellCheck={false}
          wrap="off"
          placeholder={placeholder}
          className="dl-input-bare relative z-10 w-full h-full py-4 px-3.5 font-mono text-[12.5px] outline-none resize-none overflow-auto bg-transparent"
          style={{
            color: 'var(--dl-text)',
            lineHeight: `${EDITOR_LINE_HEIGHT}px`,
          }}
        />
      </div>
    </div>
  );
};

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
  onDirtyChange,
  onOpenEvidencePeek,
}) => {
  const { confirm } = useDialog();
  const [pendingPaperSwitch, setPendingPaperSwitch] = useState<string | null>(null);
  const [switchingPaperSave, setSwitchingPaperSave] = useState(false);
  const [tabSaveError, setTabSaveError] = useState('');
  // ---- Catalog & Projects ----
  const [disciplines, setDisciplines] = useState<string[]>(['All disciplines']);
  const [selectedDiscipline, setSelectedDiscipline] = useState('All disciplines');
  const [venueQuery, setVenueQuery] = useState('');
  const [venues, setVenues] = useState<VenueItem[]>([]);
  const [papers, setPapers] = useState<PaperProject[]>([]);
  const [activePaper, setActivePaper] = useState<PaperProject | null>(null);
  const [tab, setTab] = useState<StudioTab>('setup');
  const [loadingPapers, setLoadingPapers] = useState(false);
  const [isNarrow, setIsNarrow] = useState(() => (typeof window !== 'undefined' ? window.innerWidth < 768 : false));
  const [studioWidth, setStudioWidth] = useState<number>(() =>
    typeof window !== 'undefined' ? window.innerWidth : 1280,
  );
  const studioRootRef = useRef<HTMLDivElement | null>(null);
  const openPaperSeqRef = useRef(0);
  const openPaperAbortRef = useRef<AbortController | null>(null);
  const loadPapersSeqRef = useRef(0);
  const loadPapersAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const onResize = () => setIsNarrow(window.innerWidth < 768);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  useEffect(() => {
    const el = studioRootRef.current;
    if (!el) return;
    const updateWidth = () => {
      const w = el.getBoundingClientRect().width;
      if (w > 0) setStudioWidth(w);
    };
    updateWidth();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) setStudioWidth(entry.contentRect.width);
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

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
  const [figSubTab, setFigSubTab] = useState<FigureInspectorTab>('caption');
  const [lightboxFigure, setLightboxFigure] = useState<PaperFigure | null>(null);

  // ---- Joint LaTeX Writer State ----
  const [editorDoc, setEditorDoc] = useState<'tex' | 'bib'>('tex');
  const [texDraft, setTexDraft] = useState('');
  const [bibDraft, setBibDraft] = useState('');
  const [r9Caps, setR9Caps] = useState<R9Capabilities | null>(null);

  useEffect(() => {
    let cancelled = false;
    void probeR9Capabilities().then((caps) => {
      if (!cancelled) setR9Caps(caps);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  const [highlightedTexLine, setHighlightedTexLine] = useState<number | null>(null);
  const [jumpLineNote, setJumpLineNote] = useState('');
  const [writerModelId, setWriterModelId] = useState('primary');
  const [writerInstr, setWriterInstr] = useState('');
  const [drafting, setDrafting] = useState<string | null>(null);
  const [savingPaper, setSavingPaper] = useState(false);
  const [compiling, setCompiling] = useState(false);
  const [compileResult, setCompileResult] = useState<PaperCompileResult | null>(null);
  const [importingLibBib, setImportingLibBib] = useState(false);
  const [exportingDocx, setExportingDocx] = useState(false);
  const [bibSearchQ, setBibSearchQ] = useState('');
  const [bibSearching, setBibSearching] = useState(false);
  const [bibHits, setBibHits] = useState<PaperBibSearchHit[]>([]);
  const [crystalMenuOpen, setCrystalMenuOpen] = useState(false);
  const [crystalLoading, setCrystalLoading] = useState(false);
  const [crystalItems, setCrystalItems] = useState<CrystalItem[]>([]);
  const crystalMenuRef = useRef<HTMLDivElement | null>(null);
  const texAreaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (!crystalMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (crystalMenuRef.current && !crystalMenuRef.current.contains(e.target as Node)) {
        setCrystalMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setCrystalMenuOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [crystalMenuOpen]);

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
    if (mode === 'local_only') return { label: '纯本地硬隔离', cls: 'dl-status-ok' };
    if (mode === 'shield') return { label: '隐私护盾脱敏', cls: 'dl-pill-quiet' };
    return { label: '隐私直连模式', cls: 'dl-status-warn' };
  }, [config]);

  const formatVenueCountdown = useCallback((v: VenueItem): { label: string; expired: boolean } | null => {
    if (v.days_left === null || v.days_left === undefined) return null;
    if (v.days_left <= 0) return { label: '已截止', expired: true };
    if (v.deadline_iso) {
      const target = Date.parse(v.deadline_iso);
      if (!Number.isNaN(target) && target < Date.now()) {
        return { label: '已截止', expired: true };
      }
    }
    return { label: `${v.days_left} 天`, expired: false };
  }, []);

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
      openPaperAbortRef.current?.abort();
      const controller = new AbortController();
      openPaperAbortRef.current = controller;
      const seq = ++openPaperSeqRef.current;
      try {
        const res = await api.getPaper(paperId, controller.signal);
        if (controller.signal.aborted || openPaperSeqRef.current !== seq) return;
        setActivePaper(res.paper);
        setCreatingMode(false);
        setCompileResult(null);
        syncLocalPaperFields(res.paper);
      } catch (err: any) {
        if (controller.signal.aborted || openPaperSeqRef.current !== seq) return;
        onShowToast(err.message || '加载论文项目失败');
      }
    },
    [onShowToast, syncLocalPaperFields],
  );

  const loadPapers = useCallback(
    async (selectId?: string) => {
      loadPapersAbortRef.current?.abort();
      const controller = new AbortController();
      loadPapersAbortRef.current = controller;
      const seq = ++loadPapersSeqRef.current;
      setLoadingPapers(true);
      try {
        const res = await api.listPapers(projectId, controller.signal);
        if (controller.signal.aborted || loadPapersSeqRef.current !== seq) return;
        setPapers(res.papers);
        const targetId =
          selectId ||
          (activePaper && res.papers.some((x) => x.id === activePaper.id)
            ? activePaper.id
            : res.papers[0]?.id);
        if (targetId) {
          await openPaper(targetId);
          if (controller.signal.aborted || loadPapersSeqRef.current !== seq) return;
        } else {
          setActivePaper(null);
          setCreatingMode(true);
        }
      } catch {
        if (controller.signal.aborted || loadPapersSeqRef.current !== seq) return;
      } finally {
        if (!controller.signal.aborted && loadPapersSeqRef.current === seq) {
          setLoadingPapers(false);
        }
      }
    },
    [projectId, activePaper?.id, openPaper],
  );

  useEffect(() => {
    void loadVenues();
  }, [loadVenues]);

  useEffect(() => {
    void loadPapers();
    return () => {
      loadPapersAbortRef.current?.abort();
      loadPapersSeqRef.current += 1;
      openPaperAbortRef.current?.abort();
      openPaperSeqRef.current += 1;
      setLoadingPapers(false);
    };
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
      setFigDraft({
        label: res.figure.label,
        title: res.figure.title,
        layout_span: res.figure.layout_span,
        width_spec: res.figure.width_spec,
        caption: res.figure.caption,
        key_findings_text: (res.figure.key_findings || []).join('\n'),
        subfigures: (res.figure.subfigures || []).map((s) => ({ ...s })),
      });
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

  const handleToggleCrystalMenu = async () => {
    const nextOpen = !crystalMenuOpen;
    setCrystalMenuOpen(nextOpen);
    if (!nextOpen) return;
    setCrystalLoading(true);
    try {
      const res = await fetchVerifiedCrystals(projectId, '', { allowNetworkWhenUnadvertised: true });
      setCrystalItems(res.crystals);
    } catch {
      setCrystalItems([]);
    } finally {
      setCrystalLoading(false);
    }
  };

  const handleInsertCrystalNote = (crystal: CrystalItem) => {
    const cleanTitle = (crystal.title || '').replace(/[\r\n]+/g, ' ').trim();
    const cleanBody = (crystal.content || crystal.summary || '').trim().replace(/\r?\n/g, ' ');
    const citeKey = (crystal.citation_key || '').trim();
    const isLitWithKey =
      crystal.origin_type === 'literature' &&
      crystal.source_kind === 'literature_quote' &&
      Boolean(citeKey) &&
      bibKeysInDraft.includes(citeKey);
    const snippet = isLitWithKey
      ? `\n% [文献结晶] ${cleanTitle}${crystal.page_number ? ` (p.${crystal.page_number})` : ''}\n${cleanBody} \\cite{${citeKey}}\n`
      : `\n% [内部结晶] ${cleanTitle}（不含外部引文键，仅限内部论证参考）\n${cleanBody}\n`;
    insertAtTexCursor(snippet);
    setCrystalMenuOpen(false);
    onShowToast(
      isLitWithKey
        ? `已插入文献结晶并附带 \\cite{${citeKey}}`
        : '已插入内部结晶注释（未附加伪造引文键）',
    );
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

  const handleImportLibraryBib = async () => {
    if (!activePaper || importingLibBib) return;
    setImportingLibBib(true);
    try {
      const saved = await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
      const res = await api.importPaperBibFromLibrary(activePaper.id, {});
      setBibDraft(res.references_bib);
      setActivePaper(res.paper ?? { ...saved.paper, references_bib: res.references_bib });
      setEditorDoc('bib');
      onShowToast(
        res?.message ||
          `已从项目文献库导入 ${res?.imported ?? 0} 条 BibTeX（当前共 ${res?.total_entries ?? 0} 条）`,
      );
    } catch (err: any) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 405 || err.status === 501)) {
        onShowToast('当前后端版本尚未启用「从文献库导入 BibTeX」接口，可在文献库导出 .bib 后粘贴至 references.bib。');
      } else {
        onShowToast(err?.message || '从文献库导入 BibTeX 失败');
      }
    } finally {
      setImportingLibBib(false);
    }
  };

  const handleExportDocx = async () => {
    if (!activePaper || exportingDocx) return;
    setExportingDocx(true);
    try {
      const saved = await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
      setActivePaper(saved.paper);
      const res = await api.exportPaperDocx(activePaper.id, activePaper.title.slice(0, 40) || 'manuscript');
      onShowToast(`已导出 Word 文档：${res.filename}`);
    } catch (err: any) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 405 || err.status === 501)) {
        onShowToast('当前后端尚未启用 LaTeX 转 Word (.docx) 转换接口，暂不导出原始 LaTeX 源码；可先下载投稿包 (ZIP)。');
      } else {
        onShowToast(err?.message || 'Word (.docx) 导出失败');
      }
    } finally {
      setExportingDocx(false);
    }
  };

  const jumpToTexLine = useCallback((line: number, note?: string) => {
    const safeLine = Math.max(1, Math.floor(Number(line) || 1));
    setEditorDoc('tex');
    setTab('write');
    // Force re-trigger even when jumping to the same line twice
    setHighlightedTexLine(null);
    setJumpLineNote(note || `已定位至 main.tex 第 L${safeLine} 行`);
    window.requestAnimationFrame(() => {
      setHighlightedTexLine(safeLine);
    });
  }, []);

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
  const metaDirty = Boolean(
    activePaper &&
      !creatingMode &&
      (metaTitle !== (activePaper.title || '') ||
        metaAuthors !== (activePaper.authors || 'Anonymous Submission') ||
        metaNotes !== (activePaper.abstract_notes || '') ||
        metaTwoCol !== Boolean(activePaper.two_column)),
  );
  const figDirty = Boolean(
    activePaper &&
      !creatingMode &&
      selectedFigure &&
      figDraft &&
      (figDraft.label !== selectedFigure.label ||
        figDraft.title !== selectedFigure.title ||
        figDraft.layout_span !== selectedFigure.layout_span ||
        figDraft.width_spec !== selectedFigure.width_spec ||
        figDraft.caption !== selectedFigure.caption ||
        figDraft.key_findings_text !== (selectedFigure.key_findings || []).join('\n') ||
        JSON.stringify(figDraft.subfigures) !==
          JSON.stringify((selectedFigure.subfigures || []).map((s) => ({ ...s })))),
  );
  const paperDirty = texDirty || metaDirty || figDirty;

  useEffect(() => {
    onDirtyChange?.(paperDirty);
  }, [paperDirty, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
    };
  }, [onDirtyChange]);

  useEffect(() => {
    if (!paperDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [paperDirty]);

  useEffect(() => {
    if (!paperDirty && tabSaveError) setTabSaveError('');
  }, [paperDirty, tabSaveError]);

  const executePaperSwitch = useCallback(
    (target: string) => {
      setPendingPaperSwitch(null);
      setTabSaveError('');
      if (target === '__new__') {
        setCreatingMode(true);
        setNewTitle('');
        setNewNotes('');
        setTab('setup');
      } else {
        void openPaper(target);
      }
    },
    [openPaper],
  );

  const requestPaperSwitch = useCallback(
    (target: string) => {
      if (!activePaper || target === activePaper.id || !paperDirty) {
        executePaperSwitch(target);
        return;
      }
      setTabSaveError('');
      setPendingPaperSwitch(target);
    },
    [activePaper, paperDirty, executePaperSwitch],
  );

  const handleSaveAndSwitchPaper = async () => {
    if (!activePaper || !pendingPaperSwitch) return;
    setSwitchingPaperSave(true);
    setTabSaveError('');
    try {
      let latestPaper = activePaper;
      if (texDirty || metaDirty) {
        const res = await api.updatePaper(activePaper.id, {
          ...(metaDirty
            ? {
                title: metaTitle.trim() || activePaper.title,
                authors: metaAuthors.trim() || 'Anonymous Submission',
                abstract_notes: metaNotes,
                two_column: metaTwoCol,
              }
            : {}),
          ...(texDirty
            ? {
                manuscript_tex: texDraft,
                references_bib: bibDraft,
              }
            : {}),
        });
        latestPaper = res.paper;
      }
      if (figDirty && selectedFigure && figDraft) {
        const findings = figDraft.key_findings_text
          .split('\n')
          .map((x) => x.trim())
          .filter(Boolean);
        const figRes = await api.updatePaperFigure(activePaper.id, selectedFigure.id, {
          label: figDraft.label.trim(),
          title: figDraft.title.trim(),
          layout_span: figDraft.layout_span,
          width_spec:
            figDraft.width_spec.trim() ||
            (figDraft.layout_span === 'double' ? '0.92\\textwidth' : '0.96\\linewidth'),
          caption: figDraft.caption,
          key_findings: findings,
          subfigures: figDraft.subfigures.filter(
            (s) => s.panel.trim() || s.title.trim() || s.finding.trim(),
          ),
        });
        latestPaper = figRes.paper;
      }
      setActivePaper(latestPaper);
      onShowToast('已保存当前草稿并切换论文');
      executePaperSwitch(pendingPaperSwitch);
    } catch (err: any) {
      const msg = err?.message || '保存失败，已阻止切换以避免丢失改动';
      setTabSaveError(msg);
      onShowToast(msg);
    } finally {
      setSwitchingPaperSave(false);
    }
  };

  // Ctrl+S / Cmd+S keyboard save shortcut inside Paper Studio
  const saveShortcutRef = useRef<((e: KeyboardEvent) => void) | null>(null);
  saveShortcutRef.current = (e: KeyboardEvent) => {
    if (!activePaper || creatingMode) return;
    e.preventDefault();
    if (tab === 'write') void handleSaveTexAndBib();
    else if (tab === 'figures' && selectedFigure && figDraft) void handleSaveFigure();
    else if (tab === 'setup') void handleSaveMeta();
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        saveShortcutRef.current?.(e);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const switchTabSafe = async (next: StudioTab) => {
    if (next === tab) return;
    if (tab === 'write' && next !== 'write' && texDirty && activePaper) {
      setTabSaveError('');
      try {
        const res = await api.updatePaper(activePaper.id, { manuscript_tex: texDraft, references_bib: bibDraft });
        setActivePaper(res.paper);
      } catch (err: any) {
        const msg = err?.message || '草稿自动保存失败，已阻止切换页签，请先手动保存或检查后端连接。';
        setTabSaveError(msg);
        onShowToast(msg);
        return;
      }
    }
    setTabSaveError('');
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

  // Defensive P0 normalizers: partial/legacy review_report or bib_report must NEVER crash to white screen
  const detReadinessScore =
    typeof reviewDet?.readiness_score === 'number' && Number.isFinite(reviewDet.readiness_score)
      ? reviewDet.readiness_score
      : null;
  const detGroundTruthCount =
    typeof reviewDet?.ground_truth_count === 'number' && Number.isFinite(reviewDet.ground_truth_count)
      ? reviewDet.ground_truth_count
      : 0;
  const detStatIssues = Array.isArray(reviewDet?.stat_sanity_issues) ? reviewDet.stat_sanity_issues : [];
  const detUngroundedNums = useMemo(() => {
    if (Array.isArray(reviewDet?.ungrounded_numbers) && reviewDet.ungrounded_numbers.length > 0) {
      return reviewDet.ungrounded_numbers;
    }
    if (Array.isArray(reviewDet?.numeric_alerts) && reviewDet.numeric_alerts.length > 0) {
      return reviewDet.numeric_alerts.map((a) => ({
        line: typeof a.line === 'number' ? a.line : 1,
        value: String(a.value ?? ''),
        excerpt: String(a.excerpt ?? a.message ?? ''),
        reason: String(a.reason ?? a.message ?? ''),
      }));
    }
    return [];
  }, [reviewDet]);
  const detDanglingFigRefs = Array.isArray(reviewDet?.dangling_fig_refs) ? reviewDet.dangling_fig_refs : [];
  const detUnreferencedFigs = Array.isArray(reviewDet?.unreferenced_figs) ? reviewDet.unreferenced_figs : [];
  const detDanglingCites = Array.isArray(reviewDet?.dangling_cites) ? reviewDet.dangling_cites : [];
  const detLayoutIssues = Array.isArray(reviewDet?.layout_issues) ? reviewDet.layout_issues : [];
  const peerScoresEntries = useMemo(() => {
    if (!peerReview?.scores || typeof peerReview.scores !== 'object') return [];
    return Object.entries(peerReview.scores);
  }, [peerReview]);
  const peerMajorIssues = Array.isArray(peerReview?.major_issues) ? peerReview.major_issues : [];
  const peerMinorIssues = Array.isArray(peerReview?.minor_issues) ? peerReview.minor_issues : [];
  const bibEntries = Array.isArray(bibReport?.entries) ? bibReport.entries : [];
  const bibMissingInBib = Array.isArray(bibReport?.missing_in_bib) ? bibReport.missing_in_bib : [];
  const bibCounts = useMemo(() => {
    if (bibReport?.counts && typeof bibReport.counts === 'object') {
      return {
        verified: Number(bibReport.counts.verified ?? 0),
        mismatch: Number(bibReport.counts.mismatch ?? 0),
        retracted: Number(bibReport.counts.retracted ?? 0),
        fabricated: Number(bibReport.counts.fabricated ?? 0),
      };
    }
    if (bibEntries.length === 0 && bibMissingInBib.length === 0) return null;
    return {
      verified: bibEntries.filter((e) => e?.status === 'verified').length,
      mismatch: bibEntries.filter((e) => e?.status === 'mismatch').length,
      retracted: bibEntries.filter((e) => e?.status === 'retracted').length,
      fabricated: bibEntries.filter((e) => e?.status !== 'verified' && e?.status !== 'mismatch' && e?.status !== 'retracted').length,
    };
  }, [bibReport, bibEntries, bibMissingInBib.length]);
  const hasReviewReport = Boolean(reviewDet || peerReview);

  useEffect(() => {
    if (!lightboxFigure) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightboxFigure(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lightboxFigure]);
  const bibKeysInDraft = useMemo(() => {
    const out: string[] = [];
    const re = /@[A-Za-z]+\s*\{\s*([^,\s]+)\s*,/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(bibDraft)) !== null) {
      if (!out.includes(m[1])) out.push(m[1]);
    }
    return out;
  }, [bibDraft]);

  const isCreating = creatingMode || !activePaper;
  const isCompactTopbar = isNarrow || (studioWidth > 0 && studioWidth < 960);

  return (
    <div
      ref={studioRootRef}
      data-testid="paper-studio"
      className="h-full flex flex-col overflow-hidden min-w-0"
      style={{ background: 'var(--dl-bg)' }}
    >
      {/* Unified Global 42px Top Bar Slot (eliminates 3 stacked headers) */}
      <WorkspaceHeaderSlot
        leading={<BookOpen className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
        title={
          papers.length > 0 ? (
            <select
              aria-label="切换论文项目"
              value={isCreating ? '__new__' : activePaper?.id || '__new__'}
              onChange={(e) => {
                requestPaperSwitch(e.target.value);
              }}
              className="dl-interactive rounded-md px-1.5 py-0.5 text-[13.5px] font-medium bg-transparent hover:bg-[var(--dl-hover)] outline-none cursor-pointer max-w-[150px] sm:max-w-[210px] xl:max-w-[230px] truncate"
              style={{ color: 'var(--dl-text)' }}
            >
              {papers.map((p) => {
                const shortTitle = p.title.length > 26 ? `${p.title.slice(0, 26)}…` : p.title;
                return (
                  <option key={p.id} value={p.id} style={{ background: 'var(--dl-card)', color: 'var(--dl-text)' }}>
                    {shortTitle} ({p.figure_count ?? p.figures?.length ?? 0} 图)
                  </option>
                );
              })}
              <option value="__new__" style={{ background: 'var(--dl-card)', color: 'var(--dl-text)' }}>
                + 新建论文项目…
              </option>
            </select>
          ) : (
            '论文工坊'
          )
        }
        badge={
          !isCompactTopbar ? (
            <span
              className={`hidden xl:inline-flex text-[11.5px] font-medium px-2 py-0.5 rounded-[5px] border shrink-0 ${privacyBadge.cls}`}
            >
              {privacyBadge.label}
            </span>
          ) : undefined
        }
        center={
          !isCompactTopbar && !isCreating && activePaper ? (
            <SegmentedControl<StudioTab>
              size="sm"
              ariaLabel="论文工坊流程步骤"
              value={tab}
              onChange={(next) => void switchTabSafe(next)}
              options={[
                { value: 'setup', label: '1. 立项' },
                { value: 'figures', label: `2. 图件 (${activeFigures.length})` },
                { value: 'write', label: '3. 写作' },
                { value: 'audit', label: '4. 审稿' },
              ]}
            />
          ) : undefined
        }
        actions={
          !isNarrow ? (
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => requestPaperSwitch('__new__')}
                className={`dl-btn dl-btn-sm shrink-0 ${isCreating ? 'dl-btn-outline' : 'dl-btn-primary'}`}
                title="新建论文项目"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>新建论文</span>
              </button>
            </div>
          ) : undefined
        }
      />

      {/* Narrow & Compact Topbar Secondary Sub-Row (< 960px container width or drawer open) */}
      {isCompactTopbar && (isNarrow || (!isCreating && activePaper)) && (
        <div
          className="px-3.5 py-2 border-b space-y-2 shrink-0"
          style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-bg)' }}
        >
          {!isCreating && activePaper && (
            <div className="overflow-x-auto no-scrollbar">
              <SegmentedControl<StudioTab>
                size="sm"
                ariaLabel="论文工坊流程步骤"
                value={tab}
                onChange={(next) => void switchTabSafe(next)}
                options={[
                  { value: 'setup', label: '1. 立项' },
                  { value: 'figures', label: `2. 图件 (${activeFigures.length})` },
                  { value: 'write', label: '3. 写作' },
                  { value: 'audit', label: '4. 审稿' },
                ]}
              />
            </div>
          )}
          {isNarrow && (
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  requestPaperSwitch('__new__');
                }}
                className={`dl-btn dl-btn-sm ${isCreating ? 'dl-btn-outline' : 'dl-btn-primary'}`}
              >
                <Plus className="h-3.5 w-3.5" />
                <span>新建论文</span>
              </button>
            </div>
          )}
        </div>
      )}

      {/* Main Content Area */}
      {tabSaveError && (
        <div className="px-4 pt-2.5 shrink-0" data-testid="paper-save-error-banner">
          <StatusBanner
            variant="error"
            appearance="inline"
            onDismiss={() => setTabSaveError('')}
          >
            {tabSaveError}
          </StatusBanner>
        </div>
      )}

      {pendingPaperSwitch && activePaper && (
        <div
          role="alertdialog"
          aria-label="未保存草稿切换确认"
          data-testid="paper-dirty-switch-guard"
          className="mx-4 mt-2.5 rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] shrink-0"
          style={{
            backgroundColor: 'var(--dl-status-warn-bg)',
            borderColor: 'var(--dl-status-warn-border)',
            color: 'var(--dl-status-warn)',
          }}
        >
          <span>
            当前稿件《{activePaper.title}》存在未保存的修改（正文、立项配置或图件标注）。切换前请选择：
          </span>
          <div className="flex flex-wrap items-center gap-1.5 shrink-0">
            <button
              type="button"
              disabled={switchingPaperSave}
              onClick={() => void handleSaveAndSwitchPaper()}
              className="dl-btn dl-btn-sm dl-btn-primary"
            >
              {switchingPaperSave ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
              <span>保存并切换</span>
            </button>
            <button
              type="button"
              disabled={switchingPaperSave}
              onClick={() => executePaperSwitch(pendingPaperSwitch)}
              className="dl-btn dl-btn-sm dl-btn-outline"
            >
              放弃改动
            </button>
            <button
              type="button"
              disabled={switchingPaperSave}
              onClick={() => setPendingPaperSwitch(null)}
              className="dl-btn dl-btn-sm dl-btn-ghost"
            >
              取消
            </button>
          </div>
        </div>
      )}

      <div
        className={`flex-1 min-h-0 ${
          loadingPapers && !activePaper && !creatingMode
            ? 'flex items-center justify-center'
            : isCreating
              ? 'flex flex-col overflow-y-auto lg:overflow-hidden'
              : 'overflow-y-auto overflow-x-hidden'
        }`}
      >
        {loadingPapers && !activePaper && !creatingMode ? (
          <div className="flex items-center justify-center gap-2 text-[14px]" style={{ color: 'var(--dl-text-muted)' }}>
            <Loader2 className="h-4 w-4 animate-spin" /> 加载论文工坊…
          </div>
        ) : isCreating ? (
          /* ===================== FULL-HEIGHT 2-COLUMN SPLIT CREATE WORKSHOP ===================== */
          <form
            id="new-paper-form"
            onSubmit={handleCreatePaper}
            className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[420px_1fr] lg:overflow-hidden"
          >
            {/* Left Column: Manuscript Basics & CTA */}
            <div
              className="lg:h-full lg:overflow-y-auto lg:border-r p-5 sm:p-6 flex flex-col gap-4 border-b lg:border-b-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="space-y-1">
                <h2 className="text-[16px] font-semibold tracking-[-0.015em]" style={{ color: 'var(--dl-text)' }}>
                  新建发表级论文项目
                </h2>
                <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                  填写主题并在右侧选定目标顶会/期刊，自动配置单双栏 LaTeX 规范并建立持久化图件资产库。
                </p>
              </div>

              <div className="space-y-1.5">
                <label className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                  论文题目 / 研究主题 *
                </label>
                <input
                  required
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="例如：Physics-Informed Equivariant Graph Networks…"
                  className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none focus:border-[var(--dl-border-strong)]"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                  作者署名
                </label>
                <input
                  value={newAuthors}
                  onChange={(e) => setNewAuthors(e.target.value)}
                  placeholder="匿名投稿保持默认"
                  className="w-full rounded-lg border px-3 py-2 text-[13px] outline-none focus:border-[var(--dl-border-strong)]"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                  研究背景与核心亮点（可选）
                </label>
                <textarea
                  rows={4}
                  value={newNotes}
                  onChange={(e) => setNewNotes(e.target.value)}
                  placeholder="简要描述实验设计、基线方法或关键定量发现…"
                  className="w-full rounded-lg border px-3 py-2 text-[13px] outline-none resize-none focus:border-[var(--dl-border-strong)]"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="space-y-1.5">
                <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                  创作模式
                </div>
                <SegmentedControl<'draft' | 'adapt'>
                  size="sm"
                  mode="radiogroup"
                  ariaLabel="创建模式"
                  value={newAction}
                  onChange={setNewAction}
                  options={[
                    { value: 'draft', label: '从零起草论文' },
                    { value: 'adapt', label: '跨会场改排' },
                  ]}
                />
              </div>

              {activeVenueObj && (
                <div
                  className="rounded-lg border px-3 py-2.5 space-y-0.5 text-[12px]"
                  style={{ borderColor: 'var(--dl-border-soft)', background: 'var(--dl-wash-bg)' }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                      已选：{activeVenueObj.short_name}
                    </span>
                    <span className="dl-pill-quiet text-[11.5px] px-1.5 py-0.5 rounded-[5px] shrink-0">
                      {(activeVenueObj.columns ?? 2) >= 2 ? '双栏' : '单栏'}
                    </span>
                  </div>
                  <div className="truncate" style={{ color: 'var(--dl-text-muted)' }}>
                    {activeVenueObj.name}
                  </div>
                </div>
              )}

              <div className="pt-2 lg:mt-auto flex flex-col gap-2">
                <button
                  type="submit"
                  disabled={creating || !newTitle.trim()}
                  className="dl-btn dl-btn-primary w-full h-[34px] disabled:opacity-45"
                >
                  {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
                  <span>创建论文项目并上传图件</span>
                </button>
                {activePaper && (
                  <button
                    type="button"
                    onClick={() => setCreatingMode(false)}
                    className="dl-btn dl-btn-ghost w-full"
                  >
                    返回当前项目
                  </button>
                )}
              </div>
            </div>

            {/* Right Column: Full-Height Venue Directory */}
            <div className="flex-1 min-w-0 min-h-[360px] lg:min-h-0 flex flex-col overflow-hidden">
              <div
                className="px-4 sm:px-5 pt-4 pb-3 border-b space-y-2.5 shrink-0"
                style={{ borderColor: 'var(--dl-border-soft)' }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-baseline gap-2 min-w-0">
                    <span className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      目标学术会议 / 期刊目录
                    </span>
                    <span className="text-[11.5px] dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                      {venues.length} 个模板
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div
                      className="flex items-center gap-1.5 rounded-lg border px-2.5 h-[30px] w-full sm:w-56 focus-within:border-[var(--dl-border-strong)]"
                      style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                    >
                      <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                      <input
                        value={venueQuery}
                        onChange={(e) => setVenueQuery(e.target.value)}
                        placeholder="搜索 ACL / CVPR / Nature…"
                        className="dl-input-bare flex-1 bg-transparent text-[12.5px] outline-none min-w-0"
                        style={{ color: 'var(--dl-text)' }}
                      />
                      {venueQuery && (
                        <button
                          type="button"
                          aria-label="清空搜索"
                          onClick={() => setVenueQuery('')}
                          className="p-0.5 rounded hover:bg-[var(--dl-hover)]"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          <X className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowAddVenue(true)}
                      className="dl-btn dl-btn-sm dl-btn-outline h-[30px] shrink-0"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      <span>自定义会议/期刊</span>
                    </button>
                  </div>
                </div>

                {/* Single-row discipline filter strip with soft right fade */}
                <div className="relative">
                  <div className="flex flex-nowrap overflow-x-auto no-scrollbar gap-1.5 pr-10 pb-0.5">
                    {disciplines.map((d) => {
                      const active = selectedDiscipline === d;
                      return (
                        <button
                          key={d}
                          type="button"
                          onClick={() => setSelectedDiscipline(d)}
                          className="rounded-md px-2.5 h-[26px] text-[12px] whitespace-nowrap shrink-0 transition"
                          style={{
                            background: active ? 'var(--dl-sel)' : 'transparent',
                            color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          {d === 'All disciplines' ? '全部学科' : d}
                        </button>
                      );
                    })}
                  </div>
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute right-0 top-0 bottom-0 w-10"
                    style={{ background: 'linear-gradient(to left, var(--dl-bg), transparent)' }}
                  />
                </div>
              </div>

              <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-5 py-1">
                {venues.length === 0 ? (
                  <div className="py-12 flex items-center justify-center">
                    <EmptyState
                      compact
                      title="未找到匹配的会议或期刊"
                      description="请尝试更换关键词，或点击右上角「自定义会议/期刊」添加模板。"
                    />
                  </div>
                ) : (
                  <div className="dl-hairline-list">
                    {venues.map((v) => {
                      const active = newVenueId === v.id;
                      const countdown = formatVenueCountdown(v);
                      return (
                        <button
                          key={v.id}
                          type="button"
                          onClick={() => setNewVenueId(v.id)}
                          className="w-full text-left py-2.5 px-2.5 rounded-md transition flex items-center justify-between gap-3 hover:bg-[var(--dl-hover)]"
                          style={{
                            background: active ? 'var(--dl-sel)' : 'transparent',
                          }}
                        >
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <div className="flex items-center gap-2 min-w-0">
                              <span className="font-semibold text-[13px] truncate" style={{ color: 'var(--dl-text)' }}>
                                {v.short_name}
                              </span>
                              {active && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                              <span className="dl-pill-quiet text-[11.5px] px-1.5 py-0.5 rounded-[5px] shrink-0">
                                {(v.columns ?? 2) >= 2 ? '双栏' : '单栏'}
                              </span>
                            </div>
                            <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                              {v.name}
                            </div>
                          </div>
                          <div className="flex flex-col items-end gap-0.5 shrink-0 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                            <span className="inline-flex items-center gap-1 whitespace-nowrap">
                              <Calendar className="h-3 w-3 shrink-0" />
                              {v.deadline_label}
                            </span>
                            {countdown && (
                              <span className={countdown.expired ? 'dl-pill-quiet px-1.5 py-0.5 rounded-[5px] text-[11.5px]' : 'dl-tabular'}>
                                {countdown.label}
                              </span>
                            )}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          </form>
        ) : tab === 'setup' ? (
          /* ===================== TAB 1: SETUP & VENUE ===================== */
          <div className="max-w-5xl mx-auto px-4 sm:px-6 py-6 space-y-5">
            <div className="dl-card rounded-xl p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="text-[17px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    手稿基础信息与排版规范
                  </h2>
                  <p className="text-[12.5px] mt-0.5 font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                    工作区：{activePaper.cwd}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleSaveMeta()}
                    disabled={savingPaper}
                    className="dl-btn dl-btn-primary disabled:opacity-50"
                  >
                    {savingPaper ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                    保存配置
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeletePaper(activePaper.id)}
                    className="dl-btn dl-btn-outline px-2.5 hover:bg-[var(--dl-status-err-bg)] hover:text-[var(--dl-status-err)]"
                    title="删除论文项目"
                    aria-label="删除论文项目"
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
                    className="w-full rounded-lg border px-3 py-2 text-[14px] outline-none"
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
                    className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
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
                  className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none resize-none"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t" style={{ borderColor: 'var(--dl-border)' }}>
                <div className="flex flex-wrap items-center gap-2.5 text-[13px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>LaTeX 版式：</span>
                  <SegmentedControl<'double' | 'single'>
                    size="sm"
                    mode="radiogroup"
                    ariaLabel="LaTeX 版式"
                    value={metaTwoCol ? 'double' : 'single'}
                    onChange={(v) => setMetaTwoCol(v === 'double')}
                    options={[
                      { value: 'double', label: '双栏 (figure / figure*)' },
                      { value: 'single', label: '单栏' },
                    ]}
                  />
                </div>

                {activeVenueObj && (
                  <button
                    type="button"
                    disabled={busy || handingOff}
                    onClick={() => void handleHandoffToConversation()}
                    className="dl-btn dl-btn-sm dl-btn-outline disabled:opacity-50"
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

            {/* Venue Switcher Hairline List */}
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[14.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                  切换目标会议 / 期刊模板
                </h3>
                <div className="flex items-center gap-2">
                  <div className="relative w-48 sm:w-56">
                    <Search className="h-3.5 w-3.5 absolute left-3 top-2.5" style={{ color: 'var(--dl-text-muted)' }} />
                    <input
                      value={venueQuery}
                      onChange={(e) => setVenueQuery(e.target.value)}
                      placeholder="筛选会场…"
                      className="w-full rounded-lg border pl-8 pr-3 py-1.5 text-[13px] outline-none"
                      style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowAddVenue(true)}
                    className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
                  >
                    <Plus className="h-3.5 w-3.5" /> 自定义会议/期刊
                  </button>
                </div>
              </div>
              <div
                className="dl-hairline-list rounded-xl px-3"
                style={{ background: 'var(--dl-wash-bg)' }}
              >
                {venues.map((v) => {
                  const active = activePaper.venue_id === v.id;
                  const countdown = formatVenueCountdown(v);
                  return (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => void handleSaveMeta(v.id)}
                      className="w-full text-left py-2.5 px-2 -mx-2 rounded-md transition flex items-start justify-between gap-3 hover:bg-[var(--dl-hover)]"
                      style={{
                        background: active ? 'var(--dl-accent-soft)' : 'transparent',
                      }}
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-[13.5px] truncate" style={{ color: 'var(--dl-text)' }}>
                            {v.short_name}
                          </span>
                          {active && <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                          <span className="dl-pill-quiet text-[11.5px] px-1.5 py-0.5 rounded-[5px] shrink-0">
                            {(v.columns ?? 2) >= 2 ? '双栏' : '单栏'}
                          </span>
                        </div>
                        <div className="text-[12px] truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                          {v.name}
                        </div>
                        {v.notes && (
                          <div className="text-[11.5px] line-clamp-1" style={{ color: 'var(--dl-text-muted)' }}>
                            {v.notes}
                          </div>
                        )}
                      </div>
                      <div className="flex flex-col items-end gap-0.5 shrink-0 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        <span className="whitespace-nowrap">{v.deadline_label}</span>
                        {countdown && (
                          <span className={countdown.expired ? 'dl-pill-quiet px-1.5 py-0.5 rounded-[5px]' : 'dl-tabular'}>
                            {countdown.label}
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        ) : tab === 'figures' ? (
          /* ===================== TAB 2: FIGURE ASSET MANAGER ===================== */
          <div className="max-w-7xl mx-auto px-4 sm:px-6 py-5 space-y-4">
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
              className="rounded-xl border px-4 py-3.5 flex flex-wrap items-center justify-between gap-3 transition"
              style={{
                borderColor: dragOverFig ? 'var(--dl-accent-border)' : 'var(--dl-border)',
                background: dragOverFig ? 'var(--dl-accent-soft)' : 'var(--dl-wash-bg)',
              }}
            >
              <div className="flex items-center gap-3 min-w-0">
                <div
                  className="h-9 w-9 rounded-lg flex items-center justify-center shrink-0"
                  style={{ background: 'var(--dl-accent-soft)', color: 'var(--dl-accent)' }}
                >
                  {uploadingFig ? <Loader2 className="h-4.5 w-4.5 animate-spin" /> : <Upload className="h-4.5 w-4.5" />}
                </div>
                <div className="min-w-0">
                  <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    批量上传科研数据图（拖拽或点击选择）
                  </div>
                  <div className="text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    支持 PNG / JPG / WEBP / SVG / PDF / TIFF（自动生成浏览器预览、DPI 检查与 Fig 1..N 编号）
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <label className="dl-btn dl-btn-sm dl-btn-primary cursor-pointer">
                  <Plus className="h-3.5 w-3.5" /> 选择科研图件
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
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <FileText className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                    前往图文联合起草 →
                  </button>
                )}
              </div>
            </div>

            {activeFigures.length === 0 ? (
              <div className="rounded-xl px-4 py-8" style={{ background: 'var(--dl-wash-bg)' }}>
                <EmptyState
                  icon={<ImageIcon className="h-6 w-6" />}
                  title="尚未上传实验数据图"
                  description="上传实验结果图与原始 CSV 表格后，可自动管理 Fig 1..N 顺序、标注子图 (a/b/c)、执行视觉读图（FDV），并一键生成严谨对齐数据的 Results & Discussion。"
                />
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
                {/* Left Column: Ordered Fig 1..N Hairline List */}
                <div
                  className="lg:col-span-4 dl-hairline-list rounded-xl px-2.5 py-1"
                  style={{ background: 'var(--dl-wash-bg)' }}
                >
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
                        className="rounded-lg px-2 py-2.5 cursor-pointer transition hover:bg-[var(--dl-hover)]"
                        style={{
                          background: active ? 'var(--dl-accent-soft)' : 'transparent',
                        }}
                      >
                        <div className="flex items-start gap-3">
                          {/* Thumbnail */}
                          <div
                            className="h-14 w-18 rounded-lg overflow-hidden shrink-0 flex items-center justify-center"
                            style={{ background: 'var(--dl-card)' }}
                          >
                            {isPdf ? (
                              <div className="text-center">
                                <FileText className="h-4.5 w-4.5 mx-auto" style={{ color: 'var(--dl-accent)' }} />
                                <span className="text-[11.5px] font-mono">PDF</span>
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
                                className="text-[11.5px] font-semibold px-1.5 py-0.5 rounded-[5px]"
                                style={{ background: 'var(--dl-card)', color: 'var(--dl-accent)' }}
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
                                  className="h-6 w-6 rounded-md flex items-center justify-center hover:bg-[var(--dl-status-err-bg)] hover:text-[var(--dl-status-err)]"
                                  title="删除图件"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </div>
                            <div className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                              {fig.title}
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                              <span className="font-mono">{fig.label}</span>
                              <span>·</span>
                              <span>{fig.file_kind.toUpperCase()}</span>
                              {fig.width_px > 0 && (
                                <span>
                                  {fig.width_px}×{fig.height_px}
                                </span>
                              )}
                              {fig.data_file_path && (
                                <span className="font-medium" style={{ color: 'var(--dl-status-ok)' }}>CSV 已绑定</span>
                              )}
                              {lowRes && <span style={{ color: 'var(--dl-status-warn)' }}>低分辨率</span>}
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Right Column: Refactored Figure Inspector (Pinned Save Header + Lightbox + 3 Sub-Tabs) */}
                {selectedFigure && figDraft && (
                  <div className="lg:col-span-8 dl-card rounded-xl overflow-hidden flex flex-col">
                    {/* Pinned Right-Pane Header with Top-Right Save Button */}
                    <div
                      className="px-4 py-3 border-b flex flex-wrap items-center justify-between gap-2.5"
                      style={{ borderColor: 'var(--dl-border-soft)', backgroundColor: 'var(--dl-wash-bg)' }}
                    >
                      <div className="flex items-center gap-2 min-w-0 flex-1">
                        <span
                          className="text-[12px] font-semibold px-2 py-0.5 rounded-[5px] shrink-0"
                          style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-accent)', border: '1px solid var(--dl-border)' }}
                        >
                          Fig. {selectedFigure.order_index}
                        </span>
                        <span className="text-[13.5px] font-semibold truncate" style={{ color: 'var(--dl-text)' }}>
                          {figDraft.title || selectedFigure.title}
                        </span>
                        <span className="hidden sm:inline text-[11.5px] font-mono shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          {selectedFigure.file_kind.toUpperCase()}
                          {selectedFigure.width_px > 0 ? ` · ${selectedFigure.width_px}×${selectedFigure.height_px}` : ''}
                          {selectedFigure.dpi > 0 ? ` · ${selectedFigure.dpi} DPI` : ''}
                        </span>
                      </div>
                      <button
                        type="button"
                        data-testid="paper-save-figure-btn"
                        disabled={savingFig}
                        onClick={() => void handleSaveFigure()}
                        className="dl-btn dl-btn-primary dl-btn-sm shrink-0"
                      >
                        {savingFig ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                        <span>保存图件标注</span>
                      </button>
                    </div>

                    <div className="p-4 sm:p-5 space-y-4">
                      {/* Preview Strip with Click-to-Lightbox Zoom */}
                      <div
                        className="rounded-lg p-3 flex flex-col items-center justify-center min-h-[190px] relative border"
                        style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border-soft)' }}
                      >
                        {selectedFigure.file_kind === 'pdf' ? (
                          <div className="text-center space-y-2 py-6">
                            <FileText className="h-9 w-9 mx-auto" style={{ color: 'var(--dl-accent)' }} />
                            <div className="text-[12.5px] font-mono break-all">{selectedFigure.file_path}</div>
                            <a
                              href={api.paperFigureAssetUrl(activePaper.id, selectedFigure.id, false)}
                              target="_blank"
                              rel="noreferrer"
                              className="dl-btn dl-btn-outline dl-btn-sm inline-flex"
                            >
                              新窗口预览矢量 PDF
                            </a>
                          </div>
                        ) : (
                          <button
                            type="button"
                            data-testid="paper-figure-zoom-btn"
                            onClick={() => setLightboxFigure(selectedFigure)}
                            title="点击放大查看坐标轴与细节"
                            className="group relative w-full flex items-center justify-center cursor-zoom-in rounded-md"
                          >
                            <img
                              src={api.paperFigureAssetUrl(activePaper.id, selectedFigure.id, true)}
                              alt={selectedFigure.title}
                              className="max-h-[220px] w-full object-contain rounded-md"
                            />
                            <span
                              className="dl-hover-reveal absolute bottom-2 right-2 inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11.5px] font-medium"
                              style={{
                                backgroundColor: 'var(--dl-card)',
                                borderColor: 'var(--dl-border)',
                                color: 'var(--dl-text)',
                              }}
                            >
                              <Maximize2 className="h-3 w-3" /> 放大检查
                            </span>
                          </button>
                        )}
                      </div>

                      {/* Lightweight Secondary Sub-Tabs */}
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <SegmentedControl<FigureInspectorTab>
                          size="sm"
                          mode="tablist"
                          ariaLabel="图件编辑分区"
                          value={figSubTab}
                          onChange={setFigSubTab}
                          options={[
                            { value: 'caption', label: '图注与子图' },
                            { value: 'vision_csv', label: '读图与 CSV 真相' },
                            { value: 'latex', label: 'LaTeX 片段' },
                          ]}
                        />
                        {selectedFigure.data_file_path && (
                          <span className="dl-status-ok text-[11.5px] px-2 py-0.5 rounded-[5px] border">
                            CSV 真相源已绑定 ({selectedFigure.data_summary?.ground_truth_numbers?.length || 0} 项数值)
                          </span>
                        )}
                      </div>

                      {/* Sub-Tab 1: Caption, Full-Width Title, Label, Span & Subfigures */}
                      {figSubTab === 'caption' && (
                        <div className="space-y-3.5 dl-tab-swap">
                          {/* Full-width Figure Title */}
                          <div className="space-y-1">
                            <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                              图件标题
                            </label>
                            <input
                              value={figDraft.title}
                              onChange={(e) => setFigDraft({ ...figDraft, title: e.target.value })}
                              placeholder="填写完整学术图件标题…"
                              className="w-full rounded-lg border px-3 py-1.5 text-[13px] outline-none focus:border-[var(--dl-border-strong)]"
                              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                            />
                          </div>

                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            <div className="space-y-1">
                              <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                                LaTeX 标签 (\label)
                              </label>
                              <input
                                value={figDraft.label}
                                onChange={(e) => setFigDraft({ ...figDraft, label: e.target.value })}
                                className="w-full rounded-lg border px-3 py-1.5 text-[13px] font-mono outline-none focus:border-[var(--dl-border-strong)]"
                                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                              />
                            </div>
                            <div className="space-y-1">
                              <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                                双栏排版跨度
                              </label>
                              <SegmentedControl<'single' | 'double'>
                                size="sm"
                                fullWidth
                                mode="radiogroup"
                                ariaLabel="双栏排版跨度"
                                value={figDraft.layout_span}
                                onChange={(span) =>
                                  setFigDraft({
                                    ...figDraft,
                                    layout_span: span,
                                    width_spec: span === 'single' ? '0.96\\linewidth' : '0.92\\textwidth',
                                  })
                                }
                                options={[
                                  { value: 'single', label: '单栏 figure' },
                                  { value: 'double', label: '跨双栏 figure*' },
                                ]}
                              />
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
                                className="dl-btn dl-btn-sm dl-btn-outline"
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
                                      aria-label="删除子图"
                                      onClick={() =>
                                        setFigDraft({
                                          ...figDraft,
                                          subfigures: figDraft.subfigures.filter((_, j) => j !== i),
                                        })
                                      }
                                      className="col-span-1 h-7 rounded-lg flex items-center justify-center hover:bg-[var(--dl-status-err-bg)] hover:text-[var(--dl-status-err)]"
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
                                className="w-full rounded-lg border px-3 py-2 text-[13px] outline-none resize-none"
                                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                              />
                            </div>
                            <div className="space-y-1">
                              <label className="text-[12px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                                定量核心结论（每行一条，用于写作与审稿核验）
                              </label>
                              <textarea
                                rows={3}
                                value={figDraft.key_findings_text}
                                onChange={(e) => setFigDraft({ ...figDraft, key_findings_text: e.target.value })}
                                placeholder="例如：Our method reaches 94.2% F1 (+5.6% over baseline, p < 0.001)."
                                className="w-full rounded-lg border px-3 py-2 text-[13px] outline-none resize-none"
                                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                              />
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Sub-Tab 2: Vision FDV + Raw CSV Truth */}
                      {figSubTab === 'vision_csv' && (
                        <div className="space-y-3.5 dl-tab-swap">
                          <div className="rounded-lg p-3.5 space-y-2.5" style={{ background: 'var(--dl-wash-bg)' }}>
                            <div className="text-[13px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                              <Eye className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                              视觉读图与图注提取（FDV · 隐私护盾保护）
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                              <select
                                value={visionModelId}
                                onChange={(e) => setVisionModelId(e.target.value)}
                                className="flex-1 min-w-[160px] h-[28px] rounded-md border px-2.5 text-[12.5px] outline-none"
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
                                className="dl-btn dl-btn-sm dl-btn-primary"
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
                              className="w-full rounded-lg border px-3 py-1.5 text-[12.5px] outline-none"
                              style={{ background: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                            />
                            {selectedFigure.vision_analysis?.chart_type && (
                              <div
                                className="text-[12px] space-y-1.5 pt-2 border-t"
                                style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div>
                                    <strong>识别类型：</strong>
                                    {selectedFigure.vision_analysis.chart_type} ·{' '}
                                    <span className="font-mono">{selectedFigure.vision_analysis.model}</span>
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      applyVisionToDraft();
                                      setFigSubTab('caption');
                                    }}
                                    className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
                                  >
                                    应用 FDV 建议
                                  </button>
                                </div>
                                {selectedFigure.vision_analysis.note && (
                                  <div className="text-[11.5px]" style={{ color: 'var(--dl-status-warn)' }}>
                                    {selectedFigure.vision_analysis.note}
                                  </div>
                                )}
                                {(selectedFigure.vision_analysis.quality_warnings || []).length > 0 && (
                                  <div style={{ color: 'var(--dl-status-warn)' }}>
                                    <strong>排版提醒：</strong>
                                    {selectedFigure.vision_analysis.quality_warnings?.join('；')}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>

                          <div className="rounded-lg p-3.5 space-y-2" style={{ background: 'var(--dl-wash-bg)' }}>
                            <div className="flex items-center justify-between gap-2">
                              <div className="text-[13px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                                <FileSpreadsheet className="h-4 w-4" style={{ color: 'var(--dl-status-ok)' }} />
                                绑定原始实验数据表（CSV / TSV 真相源）
                              </div>
                              <label className="dl-btn dl-btn-sm dl-btn-outline cursor-pointer shrink-0">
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
                              <div className="space-y-1.5">
                                <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                                  {selectedFigure.data_summary.file_name} · {selectedFigure.data_summary.row_count} 行 · 已提取{' '}
                                  <strong>{selectedFigure.data_summary.ground_truth_numbers?.length || 0}</strong> 个核验数值
                                </div>
                                <div className="flex flex-wrap gap-1.5">
                                  {selectedFigure.data_summary.columns.slice(0, 8).map((c) => (
                                    <span
                                      key={c.name}
                                      className="dl-pill-quiet text-[11.5px] font-mono px-2 py-0.5 rounded-[5px]"
                                    >
                                      {c.name}:{' '}
                                      {c.numeric ? `${c.mean}±${c.std} [${c.min}..${c.max}]` : `${c.categories?.length || 0} 类`}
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
                      )}

                      {/* Sub-Tab 3: Generated LaTeX Snippet */}
                      {figSubTab === 'latex' && (
                        <div className="rounded-lg p-3.5 space-y-2.5 dl-tab-swap" style={{ background: 'var(--dl-wash-bg)' }}>
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span
                              className="text-[12.5px] font-semibold flex items-center gap-1.5"
                              style={{ color: 'var(--dl-text-secondary)' }}
                            >
                              <Code2 className="h-3.5 w-3.5" /> 自动生成 LaTeX 图件代码
                            </span>
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  navigator.clipboard?.writeText(selectedFigure.latex_snippet || '');
                                  onShowToast('已复制 LaTeX figure 代码');
                                }}
                                className="dl-btn dl-btn-sm dl-btn-outline"
                              >
                                <Copy className="h-3 w-3" /> 复制代码
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  insertAtTexCursor(`\n${selectedFigure.latex_snippet || ''}\n`);
                                  setTab('write');
                                }}
                                className="dl-btn dl-btn-sm dl-btn-primary"
                              >
                                插入正文并写作
                              </button>
                            </div>
                          </div>
                          <pre
                            className="text-[12px] font-mono overflow-x-auto whitespace-pre-wrap leading-relaxed rounded-md p-3 border"
                            style={{
                              color: 'var(--dl-text)',
                              backgroundColor: 'var(--dl-card)',
                              borderColor: 'var(--dl-border-soft)',
                            }}
                          >
                            {selectedFigure.latex_snippet || '% 保存图件标注后自动生成 LaTeX figure 块'}
                          </pre>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        ) : tab === 'write' ? (
          /* ===================== TAB 3: JOINT LATEX WRITING STUDIO ===================== */
          <div className="max-w-7xl mx-auto px-4 sm:px-6 py-4 space-y-3.5">
            {/* Unified Action Bar (consistent dl-btn dl-btn-sm geometry) */}
            <div className="dl-card rounded-xl p-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <select
                    aria-label="写作模型选择"
                    value={writerModelId}
                    onChange={(e) => setWriterModelId(e.target.value)}
                    className="h-[28px] rounded-md border px-2.5 text-[12px] outline-none"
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
                    className="dl-btn dl-btn-primary dl-btn-sm"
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
                    className="dl-btn dl-btn-outline dl-btn-sm"
                  >
                    {drafting === 'full' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileText className="h-3.5 w-3.5" />}
                    起草全文 LaTeX
                  </button>

                  <button
                    type="button"
                    disabled={drafting !== null}
                    onClick={() => void handleDraft('adapt')}
                    className="dl-btn dl-btn-outline dl-btn-sm"
                  >
                    {drafting === 'adapt' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                    跨会场改排
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={savingPaper}
                    onClick={() => void handleSaveTexAndBib()}
                    className="dl-btn dl-btn-sm dl-btn-outline"
                    style={{
                      borderColor: texDirty ? 'var(--dl-status-warn-border)' : 'var(--dl-border)',
                    }}
                    title="保存手稿（支持 Ctrl+S）"
                  >
                    <Save className="h-3.5 w-3.5" />
                    <span>保存</span>
                    {texDirty && (
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: 'var(--dl-status-warn)' }}
                        title="有未保存更改"
                      />
                    )}
                  </button>
                  <button
                    type="button"
                    disabled={compiling}
                    onClick={() => void handleCompileCheck()}
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    {compiling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    编译检查
                  </button>
                  <a
                    href={api.paperExportZipUrl(activePaper.id)}
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    <Download className="h-3.5 w-3.5" /> 投稿包 (ZIP)
                  </a>
                  <button
                    type="button"
                    data-testid="paper-export-docx-btn"
                    disabled={exportingDocx}
                    onClick={() => void handleExportDocx()}
                    title={
                      r9Caps?.r9_omml_docx
                        ? '导出 Word (.docx) — 已启用原生可编辑公式 (OMML)'
                        : '导出 Word (.docx)'
                    }
                    className="dl-btn dl-btn-sm dl-btn-outline"
                  >
                    {exportingDocx ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                    {r9Caps?.r9_omml_docx ? 'Word (.docx · OMML)' : 'Word (.docx)'}
                  </button>
                </div>
              </div>

              <input
                value={writerInstr}
                onChange={(e) => setWriterInstr(e.target.value)}
                placeholder="可选补充写作指令（例如：英文顶刊风格，重点分析 Fig. 1 与 Fig. 2 的消融对比并讨论局限性…）"
                className="w-full h-[32px] rounded-lg border px-3 text-[12.5px] outline-none focus:border-[var(--dl-border-strong)]"
                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              />

              {draftNotice && (
                <div className="dl-status-warn rounded-lg border px-3 py-2 text-[12px] flex items-center justify-between gap-2">
                  <span>{draftNotice}</span>
                  <button type="button" onClick={() => setDraftNotice('')} className="opacity-70 hover:opacity-100">
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              {compileResult && (
                <div
                  className={`rounded-lg border px-3 py-2 text-[12px] space-y-1 ${
                    compileResult.compiled ? 'dl-status-ok' : 'dl-status-warn'
                  }`}
                >
                  <div className="font-medium">{compileResult.message}</div>
                  {Array.isArray(compileResult.errors) && compileResult.errors.length > 0 && (
                    <pre className="text-[11.5px] font-mono whitespace-pre-wrap" style={{ color: 'var(--dl-status-err)' }}>
                      {compileResult.errors.join('\n')}
                    </pre>
                  )}
                </div>
              )}
            </div>

            {/* Line-Numbered Editor + Quick Insert Sidebar (warm-paper spacious rhythm) */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <div
                className="lg:col-span-8 dl-card rounded-xl overflow-visible flex flex-col"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border-soft)' }}
              >
                <div
                  className="px-3.5 py-2.5 border-b flex flex-wrap items-center justify-between gap-2 rounded-t-xl"
                  style={{ borderColor: 'var(--dl-border-soft)', background: 'var(--dl-wash-bg)' }}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <SegmentedControl<'tex' | 'bib'>
                      size="sm"
                      ariaLabel="编辑器文件"
                      value={editorDoc}
                      onChange={setEditorDoc}
                      options={[
                        { value: 'tex', label: 'main.tex' },
                        { value: 'bib', label: `references.bib (${bibKeysInDraft.length})` },
                      ]}
                    />
                    <div ref={crystalMenuRef} className="relative">
                      <button
                        type="button"
                        data-testid="paper-insert-crystal-btn"
                        onClick={() => void handleToggleCrystalMenu()}
                        className="dl-btn dl-btn-sm dl-btn-outline"
                      >
                        <Gem className="h-3.5 w-3.5" />
                        <span>插入结晶笔记</span>
                      </button>
                      {crystalMenuOpen && (
                        <div
                          data-testid="paper-crystal-dropdown"
                          className="dl-popover absolute left-0 top-full mt-1.5 z-40 w-[320px] max-w-[85vw] rounded-xl p-2 space-y-1.5"
                        >
                          <div
                            className="px-2 py-1 flex items-center justify-between text-[11.5px]"
                            style={{ color: 'var(--dl-text-muted)' }}
                          >
                            <span>已核验科研结晶</span>
                            <span>仅真实引文键附 \cite&#123;&#125;</span>
                          </div>
                          {crystalLoading ? (
                            <div
                              className="py-4 flex items-center justify-center gap-2 text-[12px]"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              <Loader2 className="h-3.5 w-3.5 animate-spin" /> 读取结晶…
                            </div>
                          ) : crystalItems.length === 0 ? (
                            <div className="px-2 py-3 text-[12px] space-y-2" style={{ color: 'var(--dl-text-muted)' }}>
                              <p className="leading-5">
                                当前项目暂无已核验结晶。可在文献对比矩阵单元格或项目知识卡中一键沉淀。
                              </p>
                              <button
                                type="button"
                                onClick={() => {
                                  dispatchOpenCrystalsEvent({
                                    title: '',
                                    content: '',
                                    origin_type: 'internal',
                                    project_id: projectId,
                                  });
                                  setCrystalMenuOpen(false);
                                }}
                                className="dl-btn dl-btn-sm dl-btn-outline w-full"
                              >
                                <Gem className="h-3.5 w-3.5" /> 打开结晶区
                              </button>
                            </div>
                          ) : (
                            <div className="max-h-60 overflow-y-auto space-y-1">
                              {crystalItems.map((cr) => {
                                const citeKey = (cr.citation_key || '').trim();
                                const isLitQuote =
                                  cr.origin_type === 'literature' && cr.source_kind === 'literature_quote';
                                const hasKey =
                                  isLitQuote && Boolean(citeKey) && bibKeysInDraft.includes(citeKey);
                                return (
                                  <button
                                    key={cr.id}
                                    type="button"
                                    onClick={() => handleInsertCrystalNote(cr)}
                                    className="w-full text-left rounded-lg px-2.5 py-2 hover:bg-[var(--dl-hover)] space-y-1 transition"
                                  >
                                    <div className="flex items-center justify-between gap-2">
                                      <span
                                        className="text-[12.5px] font-medium truncate"
                                        style={{ color: 'var(--dl-text)' }}
                                      >
                                        {cr.title}
                                      </span>
                                      <span
                                        className={`px-1.5 py-0.5 rounded-[5px] text-[11.5px] shrink-0 border ${
                                          hasKey ? 'dl-status-ok' : 'dl-pill-quiet border-[var(--dl-border)]'
                                        }`}
                                      >
                                        {hasKey ? `文献 · ${citeKey}` : isLitQuote ? '文献（未入 bib）' : '内部结晶'}
                                      </span>
                                    </div>
                                    {cr.content && (
                                      <div
                                        className="text-[11.5px] line-clamp-2 leading-snug"
                                        style={{ color: 'var(--dl-text-muted)' }}
                                      >
                                        {cr.content}
                                      </div>
                                    )}
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                    {editorDoc === 'tex' && highlightedTexLine && (
                      <span
                        data-testid="paper-jump-line-badge"
                        className="inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11.5px] dl-status-warn"
                      >
                        <span>{jumpLineNote || `已定位第 L${highlightedTexLine} 行`}</span>
                        <button
                          type="button"
                          aria-label="清除行定位高亮"
                          onClick={() => {
                            setHighlightedTexLine(null);
                            setJumpLineNote('');
                          }}
                          className="opacity-70 hover:opacity-100"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </span>
                    )}
                    {editorDoc === 'bib' && (
                      <button
                        type="button"
                        data-testid="paper-import-library-bib-header-btn"
                        disabled={importingLibBib}
                        onClick={() => void handleImportLibraryBib()}
                        className="dl-btn dl-btn-sm dl-btn-outline"
                      >
                        {importingLibBib ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BookMarked className="h-3.5 w-3.5" />}
                        从项目文献库导入 BibTeX
                      </button>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => void switchTabSafe('audit')}
                    className="dl-btn dl-btn-ghost dl-btn-sm shrink-0"
                  >
                    进入审稿与引文核验 <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>

                {editorDoc === 'tex' ? (
                  <LineNumberedEditor
                    testId="paper-tex-editor"
                    ariaLabel="main.tex 源码编辑器"
                    value={texDraft}
                    onChange={setTexDraft}
                    textareaRef={texAreaRef}
                    highlightedLine={highlightedTexLine}
                    onClearHighlight={() => {
                      setHighlightedTexLine(null);
                      setJumpLineNote('');
                    }}
                  />
                ) : (
                  <LineNumberedEditor
                    testId="paper-bib-editor"
                    ariaLabel="references.bib 源码编辑器"
                    value={bibDraft}
                    onChange={setBibDraft}
                    placeholder={'@article{vaswani2017attention,\n  title = {{Attention Is All You Need}},\n  author = {Ashish Vaswani and ...},\n  year = {2017},\n  doi = {10.48550/arXiv.1706.03762}\n}'}
                  />
                )}
              </div>

              {/* Right Quick-Insert Panel */}
              <div className="lg:col-span-4 space-y-3.5">
                {/* Insert Figures */}
                <div className="dl-card rounded-xl p-3.5 space-y-2.5">
                  <div className="text-[13px] font-semibold flex items-center justify-between" style={{ color: 'var(--dl-text)' }}>
                    <span>一键插入图件引用 / LaTeX 块</span>
                    <span className="text-[11.5px] font-normal" style={{ color: 'var(--dl-text-muted)' }}>
                      {activeFigures.length} 张图
                    </span>
                  </div>
                  {activeFigures.length === 0 ? (
                    <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                      请先在「2. 图件」上传实验图件。
                    </div>
                  ) : (
                    <div className="dl-hairline-list max-h-[240px] overflow-y-auto pr-1">
                      {activeFigures.map((fig) => (
                        <div key={fig.id} className="py-2 space-y-1.5">
                          <div className="text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                            Fig. {fig.order_index} · {fig.title}
                          </div>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => insertAtTexCursor(`Figure~\\ref{${fig.label}}`)}
                              className="dl-btn dl-btn-sm dl-btn-outline flex-1 justify-start font-mono truncate"
                            >
                              + \ref&#123;{fig.label}&#125;
                            </button>
                            <button
                              type="button"
                              onClick={() => insertAtTexCursor(`\n${fig.latex_snippet || ''}\n`)}
                              className="dl-btn dl-btn-sm dl-btn-secondary shrink-0"
                            >
                              + figure 块
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Live Verified Literature Search + One-Click Import From Project Library */}
                <div className="dl-card rounded-xl p-3.5 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[13px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      参考文献与 BibTeX 导入
                    </span>
                    <button
                      type="button"
                      data-testid="paper-import-library-bib-btn"
                      disabled={importingLibBib}
                      onClick={() => void handleImportLibraryBib()}
                      className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
                    >
                      {importingLibBib ? <Loader2 className="h-3 w-3 animate-spin" /> : <BookMarked className="h-3 w-3" />}
                      从文献库导入
                    </button>
                  </div>
                  <form onSubmit={handleSearchBib} className="flex gap-1.5">
                    <input
                      value={bibSearchQ}
                      onChange={(e) => setBibSearchQ(e.target.value)}
                      placeholder="输入英文关键词或 DOI 检索…"
                      className="flex-1 h-[28px] rounded-md border px-2.5 text-[12px] outline-none"
                      style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                    />
                    <button
                      type="submit"
                      disabled={bibSearching || !bibSearchQ.trim()}
                      className="dl-btn dl-btn-sm dl-btn-primary shrink-0"
                    >
                      {bibSearching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : '检索'}
                    </button>
                  </form>
                  {bibHits.length > 0 && (
                    <div className="dl-hairline-list max-h-[210px] overflow-y-auto pr-1">
                      {bibHits.map((hit) => (
                        <div key={hit.cite_key + hit.title} className="py-2 space-y-1 text-[12px]">
                          <div className="font-medium line-clamp-2" style={{ color: 'var(--dl-text)' }}>
                            {hit.title}
                          </div>
                          <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                            {(hit.authors || []).slice(0, 2).join(', ')} · {hit.year || ''} · {hit.venue || ''}
                          </div>
                          <div className="flex items-center gap-1.5 pt-0.5">
                            <button
                              type="button"
                              onClick={() => appendBibEntry(hit.bibtex, hit.cite_key)}
                              className="dl-btn dl-btn-sm dl-btn-secondary"
                            >
                              + 加入 .bib
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                appendBibEntry(hit.bibtex, hit.cite_key);
                                insertAtTexCursor(`\\cite{${hit.cite_key}}`);
                              }}
                              className="dl-btn dl-btn-sm dl-btn-outline font-mono"
                            >
                              + \cite&#123;{hit.cite_key}&#125;
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {bibKeysInDraft.length > 0 && (
                    <div className="pt-2 border-t space-y-1.5" style={{ borderColor: 'var(--dl-border-soft)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        已登记引文键（点击插入正文）：
                      </div>
                      <div className="flex flex-wrap gap-1">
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
          /* ===================== TAB 4: INDEPENDENT REVIEW & BIBTEX AUDIT (P0 CRASH-SAFE + JUMP-TO-LINE) ===================== */
          <div className="max-w-7xl mx-auto px-4 sm:px-6 py-6 grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
            {/* Left Card: Independent Review Agent & Numerical Consistency Auditor */}
            <section data-testid="paper-audit-review-card" className="dl-card rounded-xl p-5 space-y-4">
              <div className="space-y-1">
                <h2 className="text-[15.5px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                  <Shield className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                  独立审稿核验与数值一致性拦截
                </h2>
                <p className="text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                  逐条比对正文数值与图件 / 原始 CSV 真相池，拦截无依据数值、统计越界与悬空图引用。
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="独立审稿模型选择"
                  value={reviewerModelId}
                  onChange={(e) => setReviewerModelId(e.target.value)}
                  className="flex-1 min-w-[180px] h-[30px] rounded-md border px-2.5 text-[12.5px] outline-none"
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
                  className="dl-btn dl-btn-primary h-[30px] shrink-0 whitespace-nowrap"
                >
                  {reviewing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Shield className="h-3.5 w-3.5" />}
                  启动独立审稿核验
                </button>
              </div>

              {hasReviewReport ? (
                <div className="space-y-4">
                  {/* Scorecard */}
                  <div className="grid grid-cols-3 gap-2.5">
                    <div className="rounded-lg p-3 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        投稿就绪度
                      </div>
                      <div
                        className="text-[22px] font-bold mt-0.5 dl-tabular"
                        style={{
                          color:
                            detReadinessScore == null
                              ? 'var(--dl-text-muted)'
                              : detReadinessScore >= 85
                                ? 'var(--dl-status-ok)'
                                : detReadinessScore >= 65
                                  ? 'var(--dl-status-warn)'
                                  : 'var(--dl-status-err)',
                        }}
                      >
                        {detReadinessScore ?? '—'}
                        {detReadinessScore != null && <span className="text-[12px] font-normal opacity-60">/100</span>}
                      </div>
                    </div>
                    <div className="rounded-lg p-3 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        无依据数值拦截
                      </div>
                      <div
                        className="text-[22px] font-bold mt-0.5 dl-tabular"
                        style={{ color: detUngroundedNums.length > 0 ? 'var(--dl-status-err)' : 'var(--dl-status-ok)' }}
                      >
                        {detUngroundedNums.length}
                      </div>
                    </div>
                    <div className="rounded-lg p-3 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        审稿评级
                      </div>
                      <div className="text-[13px] font-semibold mt-1.5 leading-snug" style={{ color: 'var(--dl-text)' }}>
                        {(() => {
                          const raw = String(peerReview?.verdict || '').trim();
                          const norm = raw.toLowerCase().replace(/[\s-]+/g, '_');
                          if (norm === 'ready_for_submission' || norm === 'accept' || norm === 'accepted') return '可投稿 (Ready)';
                          if (norm === 'minor_revision' || norm === 'minor') return '小修 (Minor)';
                          if (norm === 'major_revision' || norm === 'major') return '大修 (Major)';
                          if (norm === 'reject' || norm === 'rejected') return '拒稿 (Reject)';
                          return raw || '—';
                        })()}
                      </div>
                    </div>
                  </div>

                  {/* Critical Stat Sanity Issues */}
                  {detStatIssues.length > 0 && (
                    <div className="dl-status-err rounded-lg border p-3.5 space-y-2">
                      <div className="text-[13px] font-semibold flex items-center gap-1.5">
                        <ShieldAlert className="h-4 w-4 shrink-0" /> 统计学数学越界错误（必须修复）
                      </div>
                      {detStatIssues.map((it, idx) => (
                        <div
                          key={idx}
                          className="rounded-md px-3 py-2 text-[12px] flex items-start justify-between gap-2"
                          style={{ background: 'var(--dl-card)' }}
                        >
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <div className="font-medium" style={{ color: 'var(--dl-status-err)' }}>
                              L{it.line ?? 1} · {it.message}
                            </div>
                            {it.excerpt && (
                              <div className="font-mono text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                {it.excerpt}
                              </div>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() => jumpToTexLine(it.line ?? 1, `定位统计异常 L${it.line ?? 1}：${it.message}`)}
                            className="dl-btn dl-btn-sm dl-btn-outline shrink-0 font-mono"
                          >
                            定位 L{it.line ?? 1} →
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Ungrounded Numbers Interceptor with Jump-to-Line */}
                  {reviewDet && (
                    detUngroundedNums.length > 0 ? (
                      <div className="dl-status-warn rounded-lg border p-3.5 space-y-2">
                        <div className="text-[13px] font-semibold flex items-center gap-1.5">
                          <AlertTriangle className="h-4 w-4 shrink-0" /> 拦截到无依据正文数值（共 {detUngroundedNums.length} 处 · 已比对 {detGroundTruthCount} 项真相数值）
                        </div>
                        <div className="space-y-1.5 max-h-[220px] overflow-y-auto pr-1">
                          {detUngroundedNums.map((item, idx) => {
                            const ln = typeof item.line === 'number' && item.line > 0 ? item.line : 1;
                            return (
                              <div
                                key={idx}
                                className="rounded-md px-3 py-2 text-[12px] flex items-start justify-between gap-2"
                                style={{ background: 'var(--dl-card)' }}
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="font-mono font-semibold" style={{ color: 'var(--dl-status-warn)' }}>
                                    L{ln} · 数值「{item.value || '—'}」
                                  </div>
                                  {item.excerpt && (
                                    <div className="font-mono text-[11.5px] truncate mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                                      {item.excerpt}
                                    </div>
                                  )}
                                </div>
                                <button
                                  type="button"
                                  data-testid={`audit-jump-line-${ln}`}
                                  onClick={() => jumpToTexLine(ln, `核查无依据数值 L${ln}：${item.value}`)}
                                  className="dl-btn dl-btn-sm dl-btn-outline shrink-0 font-mono"
                                >
                                  定位 L{ln} →
                                </button>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ) : (
                      <div className="dl-status-ok rounded-lg border px-3.5 py-2.5 text-[12.5px] flex items-center gap-2">
                        <CheckCircle2 className="h-4 w-4 shrink-0" />
                        正文数值与已上传图表/CSV 真相池（{detGroundTruthCount} 项）一致，未发现明显无依据数值。
                      </div>
                    )
                  )}

                  {/* Figure Cross-Ref & Layout Checks with Jump-to-Line */}
                  {(detDanglingFigRefs.length > 0 ||
                    detUnreferencedFigs.length > 0 ||
                    detDanglingCites.length > 0 ||
                    detLayoutIssues.length > 0) && (
                    <div className="rounded-lg p-3.5 space-y-2 text-[12.5px]" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                        图表引用与排版合规核查
                      </div>
                      {detDanglingFigRefs.length > 0 && (
                        <div className="space-y-1">
                          <div className="text-[12px] font-medium" style={{ color: 'var(--dl-status-err)' }}>
                            悬空图引用（\ref 目标不存在）：
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {detDanglingFigRefs.map((refKey) => {
                              const ln = findLineForToken(texDraft, `\\ref{${refKey}}`);
                              return (
                                <button
                                  key={refKey}
                                  type="button"
                                  onClick={() => jumpToTexLine(ln, `修复悬空图引用 \\ref{${refKey}} (L${ln})`)}
                                  className="dl-btn dl-btn-sm dl-btn-outline font-mono"
                                  style={{ color: 'var(--dl-status-err)' }}
                                >
                                  {refKey} · 定位 L{ln} →
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}
                      {detUnreferencedFigs.length > 0 && (
                        <div style={{ color: 'var(--dl-status-warn)' }}>
                          • 尚未在正文通过 \ref 讨论的图件：{detUnreferencedFigs.join(', ')}
                        </div>
                      )}
                      {detDanglingCites.length > 0 && (
                        <div className="space-y-1">
                          <div className="text-[12px] font-medium" style={{ color: 'var(--dl-status-err)' }}>
                            正文 \cite 缺失于 references.bib：
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {detDanglingCites.map((ck) => {
                              const ln = findLineForToken(texDraft, ck);
                              return (
                                <button
                                  key={ck}
                                  type="button"
                                  onClick={() => jumpToTexLine(ln, `修复缺失引文 \\cite{${ck}} (L${ln})`)}
                                  className="dl-btn dl-btn-sm dl-btn-outline font-mono"
                                  style={{ color: 'var(--dl-status-err)' }}
                                >
                                  {ck} · 定位 L{ln} →
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}
                      {detLayoutIssues.map((li, i) => (
                        <div key={i} style={{ color: 'var(--dl-text-secondary)' }}>
                          • [{li?.figure || 'Layout'}] {li?.message || ''}
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Independent Reviewer Summary, Localized 5-Dim Scores (.toFixed(1)) & Issues */}
                  {peerReview && (
                    <div className="rounded-lg p-4 space-y-3" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="flex items-center justify-between gap-2 text-[13px]">
                        <span className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                          独立审稿人意见
                        </span>
                        {peerReview.reviewer_model && (
                          <span className="font-mono text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                            {peerReview.reviewer_model}
                          </span>
                        )}
                      </div>
                      {peerScoresEntries.length > 0 && (
                        <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5">
                          {peerScoresEntries.map(([k, v]) => (
                            <div
                              key={k}
                              className="rounded-md p-2 text-center"
                              style={{ background: 'var(--dl-card)' }}
                            >
                              <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                {formatScoreLabel(k)}
                              </div>
                              <div className="text-[15px] font-bold dl-tabular" style={{ color: 'var(--dl-accent)' }}>
                                {formatScoreValue(v)}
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
                      {peerMajorIssues.length > 0 && (
                        <div className="space-y-1">
                          <div className="text-[12px] font-semibold" style={{ color: 'var(--dl-status-err)' }}>
                            主要问题（Major Issues）
                          </div>
                          <ul className="list-disc pl-4 space-y-1 text-[12.5px]" style={{ color: 'var(--dl-text)' }}>
                            {peerMajorIssues.map((m, i) => (
                              <li key={i}>{m}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {peerMinorIssues.length > 0 && (
                        <div className="space-y-1">
                          <div className="text-[12px] font-semibold" style={{ color: 'var(--dl-status-warn)' }}>
                            次要建议（Minor Issues）
                          </div>
                          <ul className="list-disc pl-4 space-y-1 text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                            {peerMinorIssues.map((m, i) => (
                              <li key={i}>{m}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <div className="rounded-lg px-4 py-6" style={{ background: 'var(--dl-wash-bg)' }}>
                  <EmptyState
                    compact
                    title="尚未执行独立审稿核验"
                    description="点击上方「启动独立审稿核验」执行程序化数值比对 + 独立 Reviewer 模型评审。"
                  />
                </div>
              )}
            </section>

            {/* Right Card: Live BibTeX Hallucination & Metadata Verifier (Non-wrapping Header CTA) */}
            <section data-testid="paper-audit-bib-card" className="dl-card rounded-xl p-5 space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <h2 className="text-[15.5px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                    <CheckCircle2 className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />
                    <span>BibTeX 参考文献真伪与撤稿校验</span>
                  </h2>
                  <p className="text-[12.5px] mt-1 leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                    直连 CrossRef + OpenAlex 双源核查 DOI、题名、作者与年份，拦截编造引文并支持一键修复。
                  </p>
                </div>
                <button
                  type="button"
                  disabled={verifyingBib}
                  onClick={() => void handleVerifyBib()}
                  className="dl-btn dl-btn-primary h-[30px] shrink-0 whitespace-nowrap"
                >
                  {verifyingBib ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                  校验全部 BibTeX
                </button>
              </div>

              {bibCounts ? (
                <div className="space-y-3.5">
                  <div className="grid grid-cols-4 gap-2">
                    <div className="rounded-lg p-2.5 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        已核实
                      </div>
                      <div className="text-[19px] font-bold dl-tabular" style={{ color: 'var(--dl-status-ok)' }}>
                        {bibCounts.verified}
                      </div>
                    </div>
                    <div className="rounded-lg p-2.5 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        字段冲突
                      </div>
                      <div className="text-[19px] font-bold dl-tabular" style={{ color: 'var(--dl-status-warn)' }}>
                        {bibCounts.mismatch}
                      </div>
                    </div>
                    <div className="rounded-lg p-2.5 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        已撤稿
                      </div>
                      <div className="text-[19px] font-bold dl-tabular" style={{ color: 'var(--dl-status-err)' }}>
                        {bibCounts.retracted}
                      </div>
                    </div>
                    <div className="rounded-lg p-2.5 text-center" style={{ background: 'var(--dl-wash-bg)' }}>
                      <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        疑似伪造
                      </div>
                      <div className="text-[19px] font-bold dl-tabular" style={{ color: 'var(--dl-status-err)' }}>
                        {bibCounts.fabricated}
                      </div>
                    </div>
                  </div>

                  {bibMissingInBib.length > 0 && (
                    <div className="dl-status-warn rounded-lg border px-3.5 py-2 text-[12.5px]">
                      正文引用了但 references.bib 缺失的键：{bibMissingInBib.join(', ')}
                    </div>
                  )}

                  <div
                    className="dl-hairline-list rounded-lg max-h-[460px] overflow-y-auto px-3"
                    style={{ background: 'var(--dl-wash-bg)' }}
                  >
                    {bibEntries.map((entry) => {
                      const entryIssues = Array.isArray(entry?.issues) ? entry.issues : [];
                      const badge =
                        entry.status === 'verified'
                          ? { text: '已核实', cls: 'dl-status-ok', Icon: CheckCircle2 }
                          : entry.status === 'mismatch'
                            ? { text: '字段冲突', cls: 'dl-status-warn', Icon: AlertTriangle }
                            : entry.status === 'retracted'
                              ? { text: '已撤稿', cls: 'dl-status-err', Icon: ShieldAlert }
                              : { text: '疑似伪造', cls: 'dl-status-err', Icon: XCircle };
                      const Icon = badge.Icon;
                      return (
                        <div key={entry.key} className="py-3 space-y-1.5">
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-[12.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                                  {entry.key}
                                </span>
                                <span
                                  className={`inline-flex items-center gap-1 rounded-[5px] border px-1.5 py-0.5 text-[11.5px] font-medium ${badge.cls}`}
                                >
                                  <Icon className="h-3 w-3" /> {badge.text}
                                </span>
                              </div>
                              <div className="text-[13px] font-medium mt-1" style={{ color: 'var(--dl-text)' }}>
                                {entry.title || '（无题名）'}
                              </div>
                              <div className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                {entry.year || '年份缺失'} · {entry.doi || '无 DOI'} · 核验源：{entry.source || '—'}
                              </div>
                            </div>
                            {entry.status === 'mismatch' && entry.fixed_bibtex && (
                              <button
                                type="button"
                                onClick={() => void handleApplyBibFix(entry)}
                                className="dl-btn dl-btn-sm dl-btn-primary shrink-0"
                              >
                                应用官方修复
                              </button>
                            )}
                          </div>
                          {entryIssues.length > 0 && (
                            <ul className="list-disc pl-4 space-y-0.5 text-[12px]" style={{ color: 'var(--dl-status-err)' }}>
                              {entryIssues.map((iss, i) => (
                                <li key={i}>{iss}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      );
                    })}
                    {bibEntries.length === 0 && (
                      <div className="text-center py-8 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                        当前 references.bib 为空。请在「3. 写作 → references.bib」一键从文献库导入或检索添加。
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div className="rounded-lg px-4 py-6" style={{ background: 'var(--dl-wash-bg)' }}>
                  <EmptyState
                    compact
                    title="尚未校验 BibTeX 文献"
                    description="点击「校验全部 BibTeX」即可批量比对 CrossRef 与 OpenAlex 权威题录数据库。"
                  />
                </div>
              )}
            </section>

            {/* Full-width Pre-Submission Multi-Dimensional Quality Gate (Round 8 Track 8C + Round 9 Export Gate) */}
            {activePaper && (
              <div className="lg:col-span-2" data-testid="paper-audit-quality-gate-section">
                <SubmissionGatePanel
                  paperId={activePaper.id}
                  projectId={activePaper.project_id || projectId}
                  onJumpToLine={(lineNo) => jumpToTexLine(lineNo, `已定位至质检提醒第 L${lineNo} 行`)}
                  onExportDocx={() => void handleExportDocx()}
                  exportZipUrl={api.paperExportZipUrl(activePaper.id)}
                  exportingDocx={exportingDocx}
                />
              </div>
            )}

            {/* Full-width Claim-Level Citation Entailment Audit (Round 5 Track 5C) */}
            {activePaper && (
              <div className="lg:col-span-2" data-testid="paper-audit-entailment-section">
                <ClaimEntailmentPanel
                  paperId={activePaper.id}
                  onJumpToLine={(lineNo) => jumpToTexLine(lineNo, `已定位至引文声明第 L${lineNo} 行`)}
                  onOpenPaperChunk={(targetPaperId, pageNumber, quote, chunkId) => {
                    if (onOpenEvidencePeek) {
                      onOpenEvidencePeek({
                        paperId: targetPaperId,
                        pageNumber,
                        quote,
                        chunkId,
                      });
                    } else {
                      onShowToast(
                        `已定位引文来源：${targetPaperId}${pageNumber ? ` (p.${pageNumber})` : ''}`,
                      );
                    }
                  }}
                />
              </div>
            )}
          </div>
        )}
      </div>

      {/* Restrained Figure Lightbox Zoom Modal (solid dark scrim) */}
      {lightboxFigure && activePaper && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`放大查看图件 ${lightboxFigure.title}`}
          data-testid="paper-figure-lightbox"
          className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4 sm:p-8 dl-overlay-in"
          onClick={() => setLightboxFigure(null)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="dl-popover max-w-[92vw] max-h-[90vh] rounded-xl overflow-hidden flex flex-col"
          >
            <div
              className="px-4 py-2.5 border-b flex items-center justify-between gap-3"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <div className="min-w-0 flex items-center gap-2">
                <span className="text-[12px] font-semibold" style={{ color: 'var(--dl-accent)' }}>
                  Fig. {lightboxFigure.order_index}
                </span>
                <span className="text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {lightboxFigure.title}
                </span>
                {lightboxFigure.width_px > 0 && (
                  <span className="text-[11.5px] font-mono shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                    {lightboxFigure.width_px}×{lightboxFigure.height_px}px
                  </span>
                )}
              </div>
              <button
                type="button"
                aria-label="关闭大图预览"
                onClick={() => setLightboxFigure(null)}
                className="p-1 rounded hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-4 overflow-auto flex items-center justify-center" style={{ backgroundColor: 'var(--dl-bg)' }}>
              <img
                src={api.paperFigureAssetUrl(activePaper.id, lightboxFigure.id, false)}
                alt={lightboxFigure.title}
                className="max-w-full max-h-[76vh] object-contain"
              />
            </div>
          </div>
        </div>
      )}

      {/* Add Custom Venue Modal */}
      {showAddVenue && (
        <div
          className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4 dl-overlay-in"
          onClick={() => setShowAddVenue(false)}
        >
          <form
            onSubmit={handleAddCustomVenue}
            onClick={(e) => e.stopPropagation()}
            className="dl-popover dl-pop-in w-full max-w-md rounded-xl p-5 space-y-3"
          >
            <h3 className="text-[16px] font-semibold">添加自定义会议或期刊</h3>
            <input
              required
              placeholder="简称（如 Cell / Science Robotics）"
              value={customVenue.short_name}
              onChange={(e) => setCustomVenue({ ...customVenue, short_name: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <input
              required
              placeholder="完整名称"
              value={customVenue.name}
              onChange={(e) => setCustomVenue({ ...customVenue, name: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <select
              value={customVenue.discipline}
              onChange={(e) => setCustomVenue({ ...customVenue, discipline: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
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
              className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <textarea
              rows={2}
              placeholder="格式要求或单双栏备注（写 two-column 自动识别为双栏）"
              value={customVenue.notes}
              onChange={(e) => setCustomVenue({ ...customVenue, notes: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddVenue(false)}
                className="dl-btn dl-btn-outline"
              >
                取消
              </button>
              <button
                type="submit"
                className="dl-btn dl-btn-primary"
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
