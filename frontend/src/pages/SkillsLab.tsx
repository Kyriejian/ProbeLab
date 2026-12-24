import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  FolderPlus,
  Github,
  Loader2,
  Search,
  Sparkles,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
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
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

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
    <div className="max-w-5xl mx-auto px-6 py-10 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="space-y-1.5">
          <h1 className="text-[28px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
            技能中心
          </h1>
          <p className="text-[15px]" style={{ color: 'var(--dl-text-secondary)' }}>
            已载入 {skills.length} 个标准 SKILL.md 科研技能。在对话中键入 <code className="font-mono">@</code> 或点击即可装载。
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {(
            [
              ['mount', '挂载本地目录', FolderPlus],
              ['github', 'GitHub 导入', Github],
              ['zip', '上传 ZIP', Upload],
            ] as const
          ).map(([id, label, Icon]) => {
            const active = importTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => {
                  setImportTab(active ? 'none' : id);
                  setPreview(null);
                }}
                className="inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-[13.5px] font-medium transition hover:bg-[var(--dl-hover)]"
                style={{
                  background: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                  borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                  color: 'var(--dl-text)',
                }}
              >
                <Icon className="h-4 w-4" />
                {label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Expandable Drawers */}
      {importTab === 'mount' && (
        <div className="dl-card dl-fade-up rounded-3xl p-5 space-y-4">
          <div className="text-[15px] font-semibold">挂载本机 SKILL.md 技能目录</div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {suggestedDirs.map((d) => {
              const isMounted = mountedDirs.some((m) => m.toLowerCase() === d.path.toLowerCase());
              const isBuiltin = d.label.includes('Project Built-in');
              return (
                <div
                  key={d.path}
                  className="rounded-2xl border p-3.5 flex items-center justify-between gap-3"
                  style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
                >
                  <div className="min-w-0">
                    <div className="text-[14px] font-medium truncate">
                      {d.label} <span style={{ color: 'var(--dl-text-muted)' }}>({d.skill_count})</span>
                    </div>
                    <div className="text-[12.5px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                      {d.path}
                    </div>
                  </div>
                  {isBuiltin ? (
                    <span className="text-[13px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                      默认内置
                    </span>
                  ) : isMounted ? (
                    <button
                      type="button"
                      onClick={async () => {
                        await api.unmountSkillDir(d.path);
                        loadSkills();
                      }}
                      className="rounded-xl border border-rose-500/40 px-3 py-1.5 text-[13px] text-rose-600 dark:text-rose-300 shrink-0"
                    >
                      卸载
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleMount(d.path)}
                      className="rounded-xl px-3.5 py-1.5 text-[13px] font-medium shrink-0"
                      style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                    >
                      一键挂载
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
              className="flex-1 rounded-xl border px-3.5 py-2 text-[14px] font-mono outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <button
              type="button"
              onClick={() => customDir.trim() && handleMount(customDir.trim())}
              className="rounded-xl px-4 py-2 text-[14px] font-medium"
              style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
            >
              挂载
            </button>
          </div>
        </div>
      )}

      {importTab === 'github' && (
        <div className="dl-card dl-fade-up rounded-3xl p-5 space-y-3">
          <div className="text-[15px] font-semibold">从公开 GitHub 仓库拉取技能</div>
          <div className="flex gap-2">
            <input
              value={githubUrl}
              onChange={(e) => setGithubUrl(e.target.value)}
              placeholder="https://github.com/owner/repo"
              className="flex-1 rounded-xl border px-3.5 py-2 text-[14px] font-mono outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <button
              type="button"
              disabled={busy}
              onClick={handleGithubPull}
              className="inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[14px] font-medium"
              style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
            >
              {busy && <Loader2 className="h-4 w-4 animate-spin" />}
              拉取预览
            </button>
          </div>
        </div>
      )}

      {importTab === 'zip' && (
        <div className="dl-card dl-fade-up rounded-3xl p-5 space-y-3">
          <div className="text-[15px] font-semibold">上传技能 ZIP 压缩包（≤ 16 MiB）</div>
          <label
            className="flex items-center justify-center gap-2 rounded-2xl border border-dashed py-7 text-[14px] cursor-pointer transition hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-secondary)' }}
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
            点击选择 .zip 文件并预览清单
            <input type="file" accept=".zip" className="hidden" onChange={handleZipUpload} />
          </label>
        </div>
      )}

      {preview && (
        <div className="dl-card rounded-3xl p-5 space-y-3.5">
          <div className="flex items-center justify-between flex-wrap gap-2 text-[14px]">
            <div>
              识别 <strong>{preview.total}</strong> 个，可安装 <strong>{preview.installable}</strong> 个，跳过 {preview.skipped} 个
            </div>
            {preview.installable > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => handleInstallPreview()}
                className="rounded-xl px-4 py-1.5 text-[13.5px] font-medium"
                style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
              >
                全部安装 ({preview.installable})
              </button>
            )}
          </div>
          <div className="max-h-60 overflow-y-auto divide-y" style={{ borderColor: 'var(--dl-border)' }}>
            {preview.skills.map((s, idx) => (
              <div key={idx} className="py-2.5 flex items-center justify-between gap-3 text-[13.5px]">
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
                    className="rounded-lg border px-3 py-1 text-[13px] shrink-0"
                    style={{ borderColor: 'var(--dl-border-strong)' }}
                  >
                    安装
                  </button>
                ) : (
                  <span className="text-[13px] shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                    {s.reason || s.status}
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {message && (
        <div
          className={`rounded-2xl border px-4 py-3 text-[14px] flex items-center gap-2 ${
            message.ok
              ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
              : 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300'
          }`}
        >
          {message.ok && <CheckCircle2 className="h-4 w-4 shrink-0" />}
          <span>{message.text}</span>
        </div>
      )}

      {/* Search */}
      <div className="relative max-w-md">
        <Search className="h-4 w-4 absolute left-3.5 top-3" style={{ color: 'var(--dl-text-muted)' }} />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="搜索技能名称或学科关键词（如 rdkit / scanpy / slides）…"
          className="w-full rounded-2xl border pl-10 pr-4 py-2.5 text-[14px] outline-none"
          style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
        />
      </div>

      {/* Skills Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        {skills.map((sk) => (
          <div
            key={sk.slug}
            className={`dl-card rounded-2xl p-4 flex flex-col justify-between gap-3.5 transition ${
              sk.enabled ? 'hover:border-[var(--dl-border-strong)]' : 'opacity-55'
            }`}
          >
            <div className="space-y-2">
              <div className="flex items-start justify-between gap-2">
                <button
                  type="button"
                  onClick={async () => {
                    const res = await api.getSkillDetail(sk.slug);
                    setDetail(res.skill);
                  }}
                  className="text-left group min-w-0"
                >
                  <div className="font-mono text-[14px] font-semibold group-hover:underline truncate" style={{ color: 'var(--dl-text)' }}>
                    /{sk.slug}
                  </div>
                  <div className="text-[12.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                    {sk.source === 'builtin' ? '内置科研技能' : '本地挂载'} · {sk.files.length} 文件
                  </div>
                </button>
                <input
                  type="checkbox"
                  checked={sk.enabled}
                  onChange={() => handleToggle(sk)}
                  className="h-4 w-4 cursor-pointer mt-0.5 shrink-0"
                  style={{ accentColor: 'var(--dl-accent)' }}
                />
              </div>
              <p className="text-[13.5px] line-clamp-3 leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                {sk.description}
              </p>
            </div>
            <div
              className="flex items-center justify-between pt-2.5 border-t text-[13px]"
              style={{ borderColor: 'var(--dl-border)' }}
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
                <Sparkles className="h-3.5 w-3.5" /> 使用技能
              </button>
            </div>
          </div>
        ))}
      </div>

      {/* Skill Detail Modal */}
      {detail && (
        <div
          className="fixed inset-0 z-50 bg-black/35 backdrop-blur-[2px] flex items-center justify-center p-4"
          onClick={() => setDetail(null)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="dl-popover dl-pop-in w-full max-w-3xl max-h-[84vh] rounded-3xl flex flex-col overflow-hidden"
          >
            <div
              className="flex items-center justify-between px-6 py-4 border-b"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div>
                <div className="font-mono font-semibold text-[16px]">/{detail.slug}</div>
                <div className="text-[12.5px] font-mono mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                  {detail.directory}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDetail(null)}
                className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              <div className="flex flex-wrap gap-1.5">
                {detail.files.map((f) => (
                  <span
                    key={f}
                    className="rounded-lg px-2.5 py-1 font-mono text-[12px]"
                    style={{ background: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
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
