import React, { useEffect, useRef, useState } from 'react';
import {
  Blocks,
  ChevronDown,
  FileText,
  FolderPlus,
  Github,
  Loader2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
import {
  Badge,
  EmptyState,
  FilterBar,
  IconButton,
  StatusBanner,
  ToggleSwitch,
  WorkspaceHeaderSlot,
} from '../components/ui';
import type { SkillImportPreview, SkillItem, SuggestedSkillDir } from '../types';

interface Props {
  onUseSkillInChat: (slug: string) => void;
}

export const SkillsLab: React.FC<Props> = ({ onUseSkillInChat }) => {
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [search, setSearch] = useState('');
  const [mountedDirs, setMountedDirs] = useState<string[]>([]);
  const [suggestedDirs, setSuggestedDirs] = useState<SuggestedSkillDir[]>([]);
  const [detail, setDetail] = useState<SkillItem | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [importTab, setImportTab] = useState<'none' | 'github' | 'zip' | 'mount'>('none');
  const [githubUrl, setGithubUrl] = useState('');
  const [customDir, setCustomDir] = useState('');
  const [preview, setPreview] = useState<SkillImportPreview | null>(null);
  const [importMenuOpen, setImportMenuOpen] = useState(false);
  const importMenuRef = useRef<HTMLDivElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!importMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (importMenuRef.current && !importMenuRef.current.contains(e.target as Node)) {
        setImportMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setImportMenuOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [importMenuOpen]);

  useEffect(() => {
    if (!detail) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !importMenuOpen) {
        setDetail(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [detail, importMenuOpen]);

  const loadSkills = async () => {
    const res = await api.listSkills(search);
    setSkills(res.skills);
    setMountedDirs(res.mounted_dirs);
    setSuggestedDirs(res.suggested_dirs);
  };

  useEffect(() => {
    loadSkills().catch(() => {});
  }, [search]);

  const openSkillPreview = async (slug: string) => {
    setDetailLoading(true);
    try {
      const res = await api.getSkillDetail(slug);
      setDetail(res.skill);
    } catch (e: any) {
      setMessage({ ok: false, text: e.message || '读取技能文档失败' });
    } finally {
      setDetailLoading(false);
    }
  };

  const handleToggle = async (sk: SkillItem) => {
    await api.toggleSkill(sk.slug, !sk.enabled);
    await loadSkills();
  };

  const handleMount = async (path: string) => {
    setBusy(true);
    setMessage(null);
    try {
      const res = await api.mountSkillDir(path);
      setMessage({ ok: true, text: `已挂载本地技能库（识别 ${res.skill_count} 个 SKILL.md 技能）。` });
      await loadSkills();
    } catch (e: any) {
      setMessage({ ok: false, text: e.message || '挂载失败' });
    } finally {
      setBusy(false);
    }
  };

  const handleGithubPull = async () => {
    if (!githubUrl.trim()) return;
    setBusy(true);
    setMessage(null);
    setPreview(null);
    try {
      const res = await api.githubSkillPreview(githubUrl.trim());
      setPreview(res);
    } catch (e: any) {
      setMessage({ ok: false, text: e.message || '拉取 GitHub 仓库失败' });
    } finally {
      setBusy(false);
    }
  };

  const handleZipUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setBusy(true);
    setMessage(null);
    setPreview(null);
    try {
      const res = await api.zipSkillPreview(f);
      setPreview(res);
    } catch (err: any) {
      setMessage({ ok: false, text: err.message || '解析 ZIP 失败' });
    } finally {
      setBusy(false);
      e.target.value = '';
    }
  };

  const handleInstallPreview = async (slugs?: string[]) => {
    if (!preview) return;
    setBusy(true);
    try {
      const res = await api.installSkillPreview(preview.preview_id, slugs);
      setMessage({
        ok: true,
        text: `成功安装 ${res.installed.length} 个技能${res.skipped.length ? `（跳过 ${res.skipped.length} 个同名项）` : ''}。`,
      });
      setPreview(null);
      await loadSkills();
    } catch (e: any) {
      setMessage({ ok: false, text: e.message || '安装失败' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="h-full flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--dl-bg)' }}>
      <WorkspaceHeaderSlot
        leading={<Blocks className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
        title="技能中心"
        badge={
          <span className="hidden sm:inline-flex">
            <Badge size="sm" mono>
              已载入 {skills.length} 项
            </Badge>
          </span>
        }
        actions={
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => {
                setImportTab((t) => (t === 'mount' ? 'none' : 'mount'));
                setPreview(null);
              }}
              className="dl-btn dl-btn-primary dl-btn-sm"
            >
              <FolderPlus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">挂载本地目录</span>
              <span className="sm:hidden">挂载</span>
            </button>
            <div ref={importMenuRef} className="relative">
              <button
                type="button"
                aria-expanded={importMenuOpen}
                aria-haspopup="menu"
                onClick={() => setImportMenuOpen((v) => !v)}
                className="dl-btn dl-btn-outline dl-btn-sm"
              >
                <span>导入…</span>
                <ChevronDown className="h-3.5 w-3.5 opacity-70" />
              </button>
              {importMenuOpen && (
                <div
                  role="menu"
                  className="dl-popover absolute right-0 top-full mt-1.5 w-40 rounded-lg p-1 z-30"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setImportTab('github');
                      setPreview(null);
                      setImportMenuOpen(false);
                    }}
                    className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    <Github className="h-3.5 w-3.5 opacity-75" />
                    GitHub 导入
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setImportTab('zip');
                      setPreview(null);
                      setImportMenuOpen(false);
                    }}
                    className="w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-left hover:bg-[var(--dl-hover)]"
                    style={{ color: 'var(--dl-text)' }}
                  >
                    <Upload className="h-3.5 w-3.5 opacity-75" />
                    上传 ZIP
                  </button>
                </div>
              )}
            </div>
          </div>
        }
      />

      {/* Master-Detail Split: Left Catalog + Right Live SKILL.md Reader */}
      <div className="flex-1 min-h-0 flex overflow-hidden relative">
        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          <div className="px-5 py-3 border-b shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }}>
            <FilterBar
              search={search}
              onSearchChange={setSearch}
              searchPlaceholder="搜索技能名称或关键词…"
              searchAriaLabel="搜索技能"
              searchWidthClass="w-full sm:w-80"
              count={`共 ${skills.length} 项 · 对话中输入 @ 装载`}
            />
          </div>

          <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
            {/* Expandable Import Panels */}
            {importTab === 'mount' && (
              <div className="dl-card dl-fade-up rounded-xl p-4 space-y-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[13.5px] font-semibold">挂载本机 SKILL.md 技能目录</div>
                  <IconButton
                    size="sm"
                    label="收起面板"
                    icon={<X className="h-4 w-4" />}
                    onClick={() => setImportTab('none')}
                  />
                </div>
                <div className="grid grid-cols-1 xl:grid-cols-2 gap-2">
                  {suggestedDirs.map((d) => {
                    const isMounted = mountedDirs.some((m) => m.toLowerCase() === d.path.toLowerCase());
                    const isBuiltin = d.label.includes('Project Built-in');
                    return (
                      <div
                        key={d.path}
                        className="rounded-lg p-3 flex items-center justify-between gap-3"
                        style={{ background: 'var(--dl-wash-bg)' }}
                      >
                        <div className="min-w-0">
                          <div className="text-[13px] font-medium truncate">
                            {d.label} <span style={{ color: 'var(--dl-text-muted)' }}>({d.skill_count})</span>
                          </div>
                          <div className="text-[12px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                            {d.path}
                          </div>
                        </div>
                        {isBuiltin ? (
                          <span className="text-[12px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                            内置
                          </span>
                        ) : isMounted ? (
                          <button
                            type="button"
                            onClick={async () => {
                              await api.unmountSkillDir(d.path);
                              loadSkills();
                            }}
                            className="dl-btn dl-btn-danger-ghost dl-btn-sm border shrink-0"
                            style={{ borderColor: 'var(--dl-status-err-border)' }}
                          >
                            卸载
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleMount(d.path)}
                            className="dl-btn dl-btn-primary dl-btn-sm shrink-0"
                          >
                            挂载
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
                <div className="flex gap-2">
                  <input
                    value={customDir}
                    onChange={(e) => setCustomDir(e.target.value)}
                    placeholder="输入其他本地技能目录绝对路径…"
                    className="flex-1 h-[32px] rounded-lg border px-3 text-[12.5px] font-mono outline-none"
                    style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  />
                  <button
                    type="button"
                    onClick={() => customDir.trim() && handleMount(customDir.trim())}
                    className="dl-btn dl-btn-primary dl-btn-sm h-[32px]"
                  >
                    挂载
                  </button>
                </div>
              </div>
            )}

            {importTab === 'github' && (
              <div className="dl-card dl-fade-up rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[13.5px] font-semibold">从公开 GitHub 仓库拉取技能</div>
                  <IconButton
                    size="sm"
                    label="收起面板"
                    icon={<X className="h-4 w-4" />}
                    onClick={() => setImportTab('none')}
                  />
                </div>
                <div className="flex gap-2">
                  <input
                    value={githubUrl}
                    onChange={(e) => setGithubUrl(e.target.value)}
                    placeholder="https://github.com/owner/repo"
                    className="flex-1 h-[32px] rounded-lg border px-3 text-[12.5px] font-mono outline-none"
                    style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  />
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleGithubPull}
                    className="dl-btn dl-btn-primary dl-btn-sm h-[32px]"
                  >
                    {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    拉取预览
                  </button>
                </div>
              </div>
            )}

            {importTab === 'zip' && (
              <div className="dl-card dl-fade-up rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[13.5px] font-semibold">上传技能 ZIP 压缩包（≤ 16 MiB）</div>
                  <IconButton
                    size="sm"
                    label="收起面板"
                    icon={<X className="h-4 w-4" />}
                    onClick={() => setImportTab('none')}
                  />
                </div>
                <label
                  className="flex items-center justify-center gap-2 rounded-lg py-6 text-[13px] cursor-pointer dl-interactive hover:bg-[var(--dl-hover)]"
                  style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
                >
                  {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                  点击选择 .zip 文件并预览清单
                  <input type="file" accept=".zip" className="hidden" onChange={handleZipUpload} />
                </label>
              </div>
            )}

            {preview && (
              <div className="dl-card rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between flex-wrap gap-2 text-[13px]">
                  <div>
                    识别 <strong>{preview.total}</strong> 个，可安装 <strong>{preview.installable}</strong> 个，跳过 {preview.skipped} 个
                  </div>
                  {preview.installable > 0 && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleInstallPreview()}
                      className="dl-btn dl-btn-primary dl-btn-sm"
                    >
                      全部安装 ({preview.installable})
                    </button>
                  )}
                </div>
                <div className="max-h-60 overflow-y-auto dl-hairline-list">
                  {preview.skills.map((s, idx) => (
                    <div key={idx} className="py-2 flex items-center justify-between gap-3 text-[13px]">
                      <div className="min-w-0">
                        <div className="font-mono font-medium">{s.slug || s.name}</div>
                        <div className="truncate" style={{ color: 'var(--dl-text-secondary)' }}>
                          {s.description || s.reason}
                        </div>
                      </div>
                      {s.status === 'installable' ? (
                        <button
                          type="button"
                          onClick={() => handleInstallPreview([s.slug])}
                          className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
                        >
                          安装
                        </button>
                      ) : (
                        <span className="text-[12px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          {s.reason || s.status}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {message && (
              <StatusBanner appearance="inline" variant={message.ok ? 'success' : 'error'} onDismiss={() => setMessage(null)}>
                {message.text}
              </StatusBanner>
            )}

            {/* Skills Directory Grid */}
            {skills.length === 0 ? (
              <EmptyState
                variant="stage"
                icon={<Blocks className="h-8 w-8 opacity-40" />}
                title={search.trim() ? '未找到匹配的技能' : '暂无已载入技能'}
                description={search.trim() ? '请尝试更换学科关键词或清空筛选。' : '点击右上角「挂载本地目录」或导入技能包。'}
              />
            ) : (
              <div
                className={`grid grid-cols-1 gap-3 ${
                  detail ? 'xl:grid-cols-2' : 'md:grid-cols-2'
                }`}
              >
                {skills.map((sk) => {
                  const selected = detail?.slug === sk.slug;
                  return (
                    <div
                      key={sk.slug}
                      className={`rounded-xl border p-3.5 flex flex-col justify-between gap-2.5 dl-interactive ${
                        sk.enabled ? '' : 'opacity-60'
                      }`}
                      style={{
                        backgroundColor: selected ? 'var(--dl-sel)' : 'var(--dl-card)',
                        borderColor: selected ? 'var(--dl-border-strong)' : 'var(--dl-border)',
                      }}
                    >
                      <div className="space-y-1.5">
                        <div className="flex items-start justify-between gap-3">
                          <button
                            type="button"
                            onClick={() => void openSkillPreview(sk.slug)}
                            className="text-left group min-w-0 flex-1"
                          >
                            <div
                              className="font-mono text-[13.5px] font-semibold group-hover:underline break-words"
                              style={{ color: 'var(--dl-text)' }}
                            >
                              /{sk.slug}
                            </div>
                            <div className="text-[11.5px] mt-0.5 dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                              {sk.source === 'builtin' ? '内置科研技能' : '本地挂载'} · {sk.files.length} 文件
                            </div>
                          </button>
                          <ToggleSwitch
                            checked={sk.enabled}
                            onChange={() => void handleToggle(sk)}
                            ariaLabel={`启用技能 ${sk.slug}`}
                          />
                        </div>
                        <p className="text-[12.5px] line-clamp-2 break-words leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                          {sk.description}
                        </p>
                      </div>
                      <div
                        className="flex items-center justify-between pt-2 border-t text-[12px]"
                        style={{ borderColor: 'var(--dl-border-soft)' }}
                      >
                        <button
                          type="button"
                          onClick={() => void openSkillPreview(sk.slug)}
                          className="dl-btn dl-btn-sm dl-btn-ghost h-[26px] px-2 -ml-2"
                        >
                          <FileText className="h-3.5 w-3.5" />
                          <span>预览文档</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => onUseSkillInChat(sk.slug)}
                          className="dl-btn dl-btn-sm dl-btn-outline h-[26px] px-2.5"
                        >
                          在对话中使用
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right Live SKILL.md Preview Pane (400px docked on desktop, full-width drawer on mobile) */}
        {(detail || detailLoading) && (
          <aside
            aria-label="SKILL.md 文档预览"
            className="absolute inset-0 md:static md:w-[400px] lg:w-[420px] shrink-0 md:border-l flex flex-col dl-slide-right z-20"
            style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-bg)' }}
          >
            <div
              className="h-[42px] px-4 border-b flex items-center justify-between gap-2 shrink-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
            >
              <div className="flex items-center gap-2 min-w-0">
                <FileText className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
                <span className="font-mono text-[13px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {detail ? `/${detail.slug}` : '加载文档…'}
                </span>
              </div>
              <IconButton
                size="sm"
                label="关闭预览"
                icon={<X className="h-4 w-4" />}
                onClick={() => setDetail(null)}
              />
            </div>

            {detailLoading && !detail ? (
              <div className="flex-1 flex items-center justify-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>正在读取 SKILL.md…</span>
              </div>
            ) : detail ? (
              <>
                <div className="flex-1 overflow-y-auto p-4 space-y-4">
                  <div className="space-y-2">
                    <div
                      className="text-[11.5px] font-mono break-all leading-relaxed"
                      style={{ color: 'var(--dl-text-muted)' }}
                    >
                      {detail.directory}
                    </div>
                    {detail.files.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {detail.files.map((f) => (
                          <span
                            key={f}
                            className="dl-pill-quiet rounded-[5px] px-2 py-0.5 font-mono text-[11.5px]"
                          >
                            {f}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="pt-3 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                    <MarkdownRenderer content={detail.body || detail.description} />
                  </div>
                </div>

                <div
                  className="px-4 py-3 border-t flex items-center justify-between gap-3 shrink-0"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
                >
                  <ToggleSwitch
                    checked={detail.enabled}
                    onChange={async () => {
                      await handleToggle(detail);
                      setDetail((prev) => (prev ? { ...prev, enabled: !prev.enabled } : prev));
                    }}
                    label={detail.enabled ? '已启用' : '已停用'}
                  />
                  <button
                    type="button"
                    onClick={() => onUseSkillInChat(detail.slug)}
                    className="dl-btn dl-btn-primary dl-btn-sm"
                  >
                    <Blocks className="h-3.5 w-3.5" />
                    <span>立即使用</span>
                  </button>
                </div>
              </>
            ) : null}
          </aside>
        )}
      </div>
    </div>
  );
};
