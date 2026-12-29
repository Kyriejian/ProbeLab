import React, { useEffect, useRef, useState } from 'react';
import {
  Blocks,
  ChevronDown,
  FolderPlus,
  Github,
  Loader2,
  Search,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
import { PageHeader, StatusBanner } from '../components/ui';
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

  const loadSkills = async () => {
    const res = await api.listSkills(search);
    setSkills(res.skills);
    setMountedDirs(res.mounted_dirs);
    setSuggestedDirs(res.suggested_dirs);
  };

  useEffect(() => {
    loadSkills().catch(() => {});
  }, [search]);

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
      <PageHeader
        size="compact"
        icon={<Blocks className="h-4 w-4" />}
        title="技能中心"
        subtitle={`已载入 ${skills.length} 个 SKILL.md 技能 · 对话中输入 @ 即可装载`}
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
              挂载本地目录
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

      <div className="flex-1 overflow-y-auto">
        <div className="max-w-5xl mx-auto px-5 py-6 space-y-5">
          {/* Expandable Drawers */}
          {importTab === 'mount' && (
            <div className="dl-card dl-fade-up rounded-lg p-4 space-y-3.5">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[14px] font-semibold">挂载本机 SKILL.md 技能目录</div>
                <button
                  type="button"
                  onClick={() => setImportTab('none')}
                  className="p-1 rounded hover:bg-[var(--dl-hover)]"
                  aria-label="收起面板"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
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
                        <div className="text-[13.5px] font-medium truncate">
                          {d.label} <span style={{ color: 'var(--dl-text-muted)' }}>({d.skill_count})</span>
                        </div>
                        <div className="text-[12px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                          {d.path}
                        </div>
                      </div>
                      {isBuiltin ? (
                        <span className="text-[12px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          默认内置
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
                  className="flex-1 rounded-md border px-3 py-1.5 text-[13px] font-mono outline-none"
                  style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)' }}
                />
                <button
                  type="button"
                  onClick={() => customDir.trim() && handleMount(customDir.trim())}
                  className="dl-btn dl-btn-primary dl-btn-sm"
                >
                  挂载
                </button>
              </div>
            </div>
          )}

          {importTab === 'github' && (
            <div className="dl-card dl-fade-up rounded-lg p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[14px] font-semibold">从公开 GitHub 仓库拉取技能</div>
                <button
                  type="button"
                  onClick={() => setImportTab('none')}
                  className="p-1 rounded hover:bg-[var(--dl-hover)]"
                  aria-label="收起面板"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="flex gap-2">
                <input
                  value={githubUrl}
                  onChange={(e) => setGithubUrl(e.target.value)}
                  placeholder="https://github.com/owner/repo"
                  className="flex-1 rounded-md border px-3 py-1.5 text-[13px] font-mono outline-none"
                  style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)' }}
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleGithubPull}
                  className="dl-btn dl-btn-primary dl-btn-sm"
                >
                  {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  拉取预览
                </button>
              </div>
            </div>
          )}

          {importTab === 'zip' && (
            <div className="dl-card dl-fade-up rounded-lg p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[14px] font-semibold">上传技能 ZIP 压缩包（≤ 16 MiB）</div>
                <button
                  type="button"
                  onClick={() => setImportTab('none')}
                  className="p-1 rounded hover:bg-[var(--dl-hover)]"
                  aria-label="收起面板"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <label
                className="flex items-center justify-center gap-2 rounded-lg py-6 text-[13px] cursor-pointer transition hover:bg-[var(--dl-hover)]"
                style={{ backgroundColor: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
              >
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                点击选择 .zip 文件并预览清单
                <input type="file" accept=".zip" className="hidden" onChange={handleZipUpload} />
              </label>
            </div>
          )}

          {preview && (
            <div className="dl-card rounded-lg p-4 space-y-3">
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
            <StatusBanner variant={message.ok ? 'success' : 'error'} onDismiss={() => setMessage(null)}>
              {message.text}
            </StatusBanner>
          )}

          {/* Search */}
          <div className="relative max-w-md">
            <Search className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2" style={{ color: 'var(--dl-text-muted)' }} />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索技能名称或学科关键词（如 rdkit / scanpy / slides）…"
              className="w-full h-[32px] rounded-lg border pl-9 pr-3 text-[13px] outline-none"
              style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
            />
          </div>

          {/* Skills List (2-col clean hairline/wash grid) */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {skills.map((sk) => (
              <div
                key={sk.slug}
                className={`rounded-lg p-3.5 flex flex-col justify-between gap-2.5 transition ${
                  sk.enabled ? '' : 'opacity-55'
                }`}
                style={{ backgroundColor: 'var(--dl-wash-bg)' }}
              >
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={async () => {
                        const res = await api.getSkillDetail(sk.slug);
                        setDetail(res.skill);
                      }}
                      className="text-left group min-w-0 flex-1"
                    >
                      <div
                        className="font-mono text-[13.5px] font-semibold group-hover:underline break-words"
                        style={{ color: 'var(--dl-text)' }}
                      >
                        /{sk.slug}
                      </div>
                      <div className="text-[12px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                        {sk.source === 'builtin' ? '内置科研技能' : '本地挂载'} · {sk.files.length} 文件
                      </div>
                    </button>
                    <input
                      type="checkbox"
                      aria-label={`启用技能 ${sk.slug}`}
                      checked={sk.enabled}
                      onChange={() => handleToggle(sk)}
                      className="h-4 w-4 cursor-pointer mt-0.5 shrink-0"
                      style={{ accentColor: 'var(--dl-accent)' }}
                    />
                  </div>
                  <p className="text-[12.5px] line-clamp-2 break-words leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                    {sk.description}
                  </p>
                </div>
                <div
                  className="flex items-center justify-between pt-2 border-t text-[12.5px]"
                  style={{ borderColor: 'var(--dl-border-soft)' }}
                >
                  <button
                    type="button"
                    onClick={async () => {
                      const res = await api.getSkillDetail(sk.slug);
                      setDetail(res.skill);
                    }}
                    className="hover:underline"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    查看文档
                  </button>
                  <button
                    type="button"
                    onClick={() => onUseSkillInChat(sk.slug)}
                    className="inline-flex items-center gap-1 font-medium hover:underline"
                    style={{ color: 'var(--dl-accent)' }}
                  >
                    <Blocks className="h-3.5 w-3.5" /> 使用技能
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Skill Detail Modal */}
      {detail && (
        <div
          className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4 dl-overlay-in"
          onClick={() => setDetail(null)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="dl-popover dl-pop-in w-full max-w-3xl max-h-[84vh] rounded-xl flex flex-col overflow-hidden"
          >
            <div
              className="flex items-center justify-between px-5 py-3.5 border-b"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div>
                <div className="font-mono font-semibold text-[15px]">/{detail.slug}</div>
                <div className="text-[12px] font-mono mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                  {detail.directory}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDetail(null)}
                className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              <div className="flex flex-wrap gap-1.5">
                {detail.files.map((f) => (
                  <span
                    key={f}
                    className="rounded-[5px] px-2 py-0.5 font-mono text-[12px]"
                    style={{ background: 'var(--dl-wash-bg)', color: 'var(--dl-text-secondary)' }}
                  >
                    {f}
                  </span>
                ))}
              </div>
              <MarkdownRenderer content={detail.body || detail.description} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
