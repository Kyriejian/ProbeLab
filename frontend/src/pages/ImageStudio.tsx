import DOMPurify from 'dompurify';
import React, { useEffect, useState } from 'react';
import {
  Code2,
  Download,
  Loader2,
  Save,
  Send,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { ImageJob, ImageTemplate, PublicConfig } from '../types';

interface Props {
  config: PublicConfig | null;
  initialPrompt?: string;
  onConsumeInitialPrompt?: () => void;
  onOpenSettings: () => void;
}

export const ImageStudio: React.FC<Props> = ({
  config,
  initialPrompt,
  onConsumeInitialPrompt,
  onOpenSettings,
}) => {
  const [jobs, setJobs] = useState<ImageJob[]>([]);
  const [templates, setTemplates] = useState<ImageTemplate[]>([]);
  const [prompt, setPrompt] = useState('');

  useEffect(() => {
    if (initialPrompt && initialPrompt.trim()) {
      setPrompt(initialPrompt.trim());
      onConsumeInitialPrompt?.();
    }
  }, [initialPrompt, onConsumeInitialPrompt]);
  const [size, setSize] = useState(config?.image.default_size || '1024x1024');
  const [count, setCount] = useState(1);
  const [model, setModel] = useState(config?.image.model || 'gpt-image-1');
  const [referenceFile, setReferenceFile] = useState<File | null>(null);
  const [vecColors, setVecColors] = useState(10);
  const [submitting, setSubmitting] = useState(false);
  const [vectorizing, setVectorizing] = useState(false);
  const [error, setError] = useState('');
  const [svgEditor, setSvgEditor] = useState<{ jobId: string; svg: string } | null>(null);

  const loadGallery = async () => {
    const res = await api.listImages();
    setJobs(res.jobs);
    setTemplates(res.templates);
  };

  useEffect(() => {
    loadGallery().catch(() => {});
  }, []);

  useEffect(() => {
    if (config?.image.model) setModel(config.image.model);
    if (config?.image.default_size) setSize(config.image.default_size);
  }, [config]);

  useEffect(() => {
    const hasPending = jobs.some((j) => j.status === 'pending' || j.status === 'running');
    if (!hasPending) return;
    const id = setInterval(() => {
      loadGallery().catch(() => {});
    }, 3000);
    return () => clearInterval(id);
  }, [jobs]);

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() && !referenceFile) return;
    setSubmitting(true);
    setError('');
    try {
      await api.generateImage({ prompt, size, count, model, reference: referenceFile });
      setPrompt('');
      setReferenceFile(null);
      await loadGallery();
    } catch (err: any) {
      setError(err.message || '提交生图任务失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleVectorizeUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setVectorizing(true);
    setError('');
    try {
      await api.vectorizeImage(f, vecColors, `本地矢量化：${f.name}`);
      await loadGallery();
    } catch (err: any) {
      setError(err.message || '本地矢量化失败');
    } finally {
      setVectorizing(false);
      e.target.value = '';
    }
  };

  const openSvgEditor = async (job: ImageJob) => {
    const fn = job.result_files[0];
    if (!fn) return;
    const resp = await fetch(api.imageAssetUrl(fn));
    const txt = await resp.text();
    setSvgEditor({ jobId: job.id, svg: txt });
  };

  return (
    <div className="max-w-5xl mx-auto px-6 py-10 space-y-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="space-y-1.5">
          <h1 className="text-[28px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
            科研绘图与矢量化
          </h1>
          <p className="text-[15px]" style={{ color: 'var(--dl-text-secondary)' }}>
            独立生图模型队列、科研配图模板，以及免 API Key 的离线光栅图转可编辑 SVG。
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenSettings}
          className="rounded-xl border px-4 py-2 text-[14px] transition hover:bg-[var(--dl-hover)] shrink-0"
          style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-secondary)' }}
        >
          生图模型：<span className="font-mono font-medium" style={{ color: 'var(--dl-text)' }}>{model}</span>
        </button>
      </div>

      {/* Dual Composer: AI Image Gen + Offline SVG Vectorizer */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <form onSubmit={handleGenerate} className="lg:col-span-2 dl-card rounded-3xl p-5 space-y-4">
          <div className="text-[15px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
            <Sparkles className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
            AI 科研机制图与参考图重绘
          </div>
          <textarea
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="描述你需要生成的机制图、模型架构图、Graphical Abstract 或参考图修改要求…"
            className="w-full rounded-2xl border px-4 py-3 text-[15px] leading-relaxed outline-none resize-none"
            style={{
              background: 'var(--dl-subtle)',
              borderColor: 'var(--dl-border)',
              color: 'var(--dl-text)',
            }}
          />
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2 text-[13.5px]">
              <label
                className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 cursor-pointer transition hover:bg-[var(--dl-hover)]"
                style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-secondary)' }}
              >
                <Upload className="h-4 w-4" />
                <span className="max-w-[140px] truncate">{referenceFile ? referenceFile.name : '参考图'}</span>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="hidden"
                  onChange={(e) => setReferenceFile(e.target.files?.[0] || null)}
                />
              </label>
              <select
                value={size}
                onChange={(e) => setSize(e.target.value)}
                className="rounded-xl border px-3 py-2 outline-none"
                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                <option value="1024x1024">1:1 (1024×1024)</option>
                <option value="1536x1024">3:2 (1536×1024)</option>
                <option value="1024x1536">2:3 (1024×1536)</option>
                <option value="1792x1024">16:9 (1792×1024)</option>
              </select>
              <select
                value={count}
                onChange={(e) => setCount(Number(e.target.value))}
                className="rounded-xl border px-3 py-2 outline-none"
                style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
              >
                {[1, 2, 3, 4].map((n) => (
                  <option key={n} value={n}>
                    {n} 张
                  </option>
                ))}
              </select>
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-full px-5 py-2 text-[14px] font-medium transition hover:opacity-90 disabled:opacity-45"
              style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              生成图像
            </button>
          </div>
        </form>

        {/* Offline Vectorizer Box */}
        <div className="dl-card rounded-3xl p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-2">
            <div className="text-[15px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
              <Wand2 className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              离线转 SVG 矢量图
            </div>
            <p className="text-[13.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
              无需外部密钥，将 PNG / JPG 示意图在本机直接量化追踪为可编辑的无损 SVG 矢量路径。
            </p>
          </div>
          <div className="space-y-3">
            <div className="flex items-center justify-between text-[13.5px]">
              <span style={{ color: 'var(--dl-text-secondary)' }}>矢量色层</span>
              <span className="font-mono font-medium" style={{ color: 'var(--dl-text)' }}>
                {vecColors} 色
              </span>
            </div>
            <input
              type="range"
              min={4}
              max={20}
              value={vecColors}
              onChange={(e) => setVecColors(Number(e.target.value))}
              className="w-full"
              style={{ accentColor: 'var(--dl-accent)' }}
            />
            <label
              className="w-full inline-flex items-center justify-center gap-2 rounded-full border py-2.5 text-[14px] font-medium cursor-pointer transition hover:bg-[var(--dl-hover)]"
              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            >
              {vectorizing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
              {vectorizing ? '本地矢量化追踪中…' : '上传图片转为 SVG'}
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={handleVectorizeUpload}
                disabled={vectorizing}
              />
            </label>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-500/35 bg-rose-500/10 px-4 py-3 text-[14px] text-rose-700 dark:text-rose-300">
          {error}
        </div>
      )}

      {/* Templates */}
      {templates.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            常用科研配图模板
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {templates.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setPrompt(t.prompt)}
                className="dl-card text-left rounded-2xl p-4 transition hover:border-[var(--dl-border-strong)] space-y-1.5"
              >
                <div className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  {t.category}
                </div>
                <div className="text-[14.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                  {t.title}
                </div>
                <div className="text-[13px] line-clamp-2 leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                  {t.prompt}
                </div>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Gallery */}
      <section className="space-y-3">
        <h2 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
          本机图像与矢量画廊（{jobs.length}）
        </h2>
        {jobs.length === 0 ? (
          <div
            className="rounded-3xl border border-dashed p-12 text-center text-[14px]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text-muted)' }}
          >
            暂无图像记录。可使用上方模板生图，或直接上传本地 PNG 体验离线 SVG 矢量化。
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {jobs.map((job) => (
              <div key={job.id} className="dl-card rounded-2xl overflow-hidden flex flex-col">
                <div
                  className="aspect-video flex items-center justify-center relative overflow-hidden"
                  style={{ background: 'var(--dl-subtle)' }}
                >
                  {job.status === 'pending' || job.status === 'running' ? (
                    <div className="flex flex-col items-center gap-2 text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      <Loader2 className="h-6 w-6 animate-spin" />
                      <span>后台生成中…</span>
                    </div>
                  ) : job.status === 'error' ? (
                    <div className="p-4 text-[13.5px] text-rose-600 dark:text-rose-300 text-center">
                      {job.error || '生成失败'}
                    </div>
                  ) : job.result_files[0] ? (
                    <img
                      src={api.imageAssetUrl(job.result_files[0])}
                      alt={job.prompt}
                      className="w-full h-full object-contain bg-white"
                    />
                  ) : null}
                  <span
                    className="absolute top-2.5 left-2.5 rounded-full px-2.5 py-0.5 text-[12px] font-mono border"
                    style={{
                      background: 'var(--dl-card)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  >
                    {job.kind === 'vector' ? 'SVG 矢量' : job.model}
                  </span>
                </div>
                <div className="p-4 space-y-3 flex-1 flex flex-col justify-between">
                  <div className="text-[13.5px] line-clamp-2 leading-relaxed" style={{ color: 'var(--dl-text)' }}>
                    {job.prompt}
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <span className="text-[12.5px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                      {job.size}
                    </span>
                    <div className="flex items-center gap-1.5">
                      {job.kind === 'vector' && job.result_files[0] && (
                        <button
                          type="button"
                          onClick={() => openSvgEditor(job)}
                          className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[13px] hover:bg-[var(--dl-hover)]"
                          style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                        >
                          <Code2 className="h-3.5 w-3.5" /> 编辑
                        </button>
                      )}
                      {job.result_files[0] && (
                        <a
                          href={api.imageAssetUrl(job.result_files[0])}
                          download={job.result_files[0]}
                          className="p-1.5 rounded-lg border hover:bg-[var(--dl-hover)]"
                          style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                          title="下载"
                        >
                          <Download className="h-4 w-4" />
                        </a>
                      )}
                      <button
                        type="button"
                        onClick={async () => {
                          await api.deleteImageJob(job.id);
                          loadGallery();
                        }}
                        className="p-1.5 rounded-lg border hover:text-rose-500"
                        style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}
                        title="删除"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Interactive SVG Editor Modal */}
      {svgEditor && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px] flex items-center justify-center p-4">
          <div className="dl-popover w-full max-w-5xl h-[82vh] rounded-3xl flex flex-col overflow-hidden">
            <div
              className="flex items-center justify-between px-6 py-4 border-b"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <span className="font-semibold text-[16px]">交互式 SVG 矢量编辑器</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await api.updateGallerySvg(svgEditor.jobId, svgEditor.svg);
                      setSvgEditor(null);
                      loadGallery();
                    } catch (err: any) {
                      setError(err.message);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-[14px] font-medium"
                  style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                >
                  <Save className="h-4 w-4" /> 保存 SVG
                </button>
                <button
                  type="button"
                  onClick={() => setSvgEditor(null)}
                  className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
            </div>
            <div className="flex-1 grid grid-cols-1 md:grid-cols-2 min-h-0">
              <div className="p-5 bg-white overflow-auto flex items-center justify-center [&>svg]:max-w-full [&>svg]:h-auto">
                <div
                  dangerouslySetInnerHTML={{
                    __html: DOMPurify.sanitize(svgEditor.svg, { USE_PROFILES: { svg: true, svgFilters: true } }),
                  }}
                />
              </div>
              <textarea
                value={svgEditor.svg}
                onChange={(e) => setSvgEditor({ ...svgEditor, svg: e.target.value })}
                className="w-full h-full font-mono text-[13px] p-5 outline-none border-l"
                style={{
                  background: 'var(--dl-subtle)',
                  color: 'var(--dl-text)',
                  borderColor: 'var(--dl-border)',
                }}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
