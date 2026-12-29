import DOMPurify from 'dompurify';
import React, { useEffect, useState } from 'react';
import {
  Code2,
  Download,
  Image as ImageIcon,
  Loader2,
  Save,
  Send,
  SlidersHorizontal,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import { EmptyState, PageHeader, StatusBanner } from '../components/ui';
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
    <div className="h-full flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--dl-bg)' }}>
      <PageHeader
        size="compact"
        icon={<ImageIcon className="h-4 w-4" />}
        title="科研绘图与矢量化"
        subtitle="生图队列、配图模板与离线 SVG 矢量化"
        actions={
          <button
            type="button"
            onClick={onOpenSettings}
            className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
          >
            生图模型：<span className="font-mono">{model}</span>
          </button>
        }
      />

      <div className="flex-1 overflow-y-auto">
        <div className="max-w-5xl mx-auto px-5 py-6 space-y-6">
          {/* Dual Composer: AI Image Gen + Offline SVG Vectorizer */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-stretch">
            <form onSubmit={handleGenerate} className="lg:col-span-2 rounded-lg p-4 space-y-3 border flex flex-col justify-between" style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}>
              <div className="text-[13.5px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                <ImageIcon className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />
                科研机制图与参考图重绘
              </div>
              <textarea
                rows={3}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="描述机制图、模型架构图、摘要图或参考图修改要求…"
                className="w-full rounded-md px-3 py-2.5 text-[13.5px] leading-relaxed outline-none resize-none"
                style={{
                  background: 'var(--dl-wash-bg)',
                  color: 'var(--dl-text)',
                }}
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                  <label
                    className="dl-btn dl-btn-outline dl-btn-sm cursor-pointer"
                  >
                    <Upload className="h-3.5 w-3.5" />
                    <span className="max-w-[140px] truncate">{referenceFile ? referenceFile.name : '参考图'}</span>
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      className="hidden"
                      onChange={(e) => setReferenceFile(e.target.files?.[0] || null)}
                    />
                  </label>
                  <select
                    aria-label="图像尺寸"
                    value={size}
                    onChange={(e) => setSize(e.target.value)}
                    className="h-[28px] rounded-md border px-2.5 text-[12px] outline-none"
                    style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
                  >
                    <option value="1024x1024">1:1 (1024×1024)</option>
                    <option value="1536x1024">3:2 (1536×1024)</option>
                    <option value="1024x1536">2:3 (1024×1536)</option>
                    <option value="1792x1024">16:9 (1792×1024)</option>
                  </select>
                  <select
                    aria-label="生成数量"
                    value={count}
                    onChange={(e) => setCount(Number(e.target.value))}
                    className="h-[28px] rounded-md border px-2.5 text-[12px] outline-none"
                    style={{ background: 'var(--dl-wash-bg)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}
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
                  className="dl-btn dl-btn-primary dl-btn-sm"
                >
                  {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                  生成图像
                </button>
              </div>
            </form>

            {/* Offline Vectorizer Box */}
            <div className="rounded-lg p-4 flex flex-col justify-between space-y-3 border" style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}>
              <div className="space-y-1.5">
                <div className="text-[13.5px] font-semibold flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                  <SlidersHorizontal className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />
                  离线转 SVG 矢量图
                </div>
                <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                  无需密钥，将 PNG / JPG 示意图在本机直接量化追踪为可编辑 SVG。
                </p>
              </div>
              <div className="space-y-2.5">
                <div className="flex items-center justify-between text-[12.5px]">
                  <span style={{ color: 'var(--dl-text-secondary)' }}>矢量色层</span>
                  <span className="font-mono dl-tabular font-medium" style={{ color: 'var(--dl-text)' }}>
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
                <label className="dl-btn dl-btn-outline w-full justify-center cursor-pointer">
                  {vectorizing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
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
            <StatusBanner variant="error" onDismiss={() => setError('')}>
              {error}
            </StatusBanner>
          )}

          {/* Templates */}
          {templates.length > 0 && (
            <section className="space-y-2">
              <h2 className="dl-section-title">常用科研配图模板</h2>
              <div className="dl-hairline-list rounded-lg overflow-hidden" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
                {templates.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setPrompt(t.prompt)}
                    className="w-full px-3.5 py-2.5 flex items-center justify-between gap-3 text-left transition hover:bg-[var(--dl-hover)]"
                  >
                    <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                      {t.title}
                    </span>
                    <span className="dl-pill-quiet rounded-[5px] px-2 py-0.5 text-[11.5px] shrink-0">
                      {t.category}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {/* Gallery */}
          <section className="space-y-2.5">
            <h2 className="dl-section-title">
              本机图像与矢量画廊（{jobs.length}）
            </h2>
            {jobs.length === 0 ? (
              <div className="rounded-lg" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
                <EmptyState
                  icon={<ImageIcon className="h-7 w-7 opacity-40" />}
                  title="暂无图像记录"
                  description="选择上方模板生图，或上传本地 PNG/JPG 体验离线 SVG 矢量化。"
                />
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {jobs.map((job) => (
                  <div key={job.id} className="dl-card rounded-lg overflow-hidden flex flex-col">
                    <div
                      className="aspect-video flex items-center justify-center relative overflow-hidden"
                      style={{ background: 'var(--dl-wash-bg)' }}
                    >
                      {job.status === 'pending' || job.status === 'running' ? (
                        <div className="flex flex-col items-center gap-2 text-[13px]" style={{ color: 'var(--dl-text-secondary)' }}>
                          <Loader2 className="h-5 w-5 animate-spin" />
                          <span>后台生成中…</span>
                        </div>
                      ) : job.status === 'error' ? (
                        <div className="p-4 text-[13px] text-center" style={{ color: 'var(--dl-status-err)' }}>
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
                        className="absolute top-2 left-2 rounded-[5px] px-2 py-0.5 text-[11.5px] font-mono border"
                        style={{
                          background: 'var(--dl-card)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        {job.kind === 'vector' ? 'SVG 矢量' : job.model}
                      </span>
                    </div>
                    <div className="p-3.5 space-y-2.5 flex-1 flex flex-col justify-between">
                      <div className="text-[13px] line-clamp-2 leading-relaxed" style={{ color: 'var(--dl-text)' }}>
                        {job.prompt}
                      </div>
                      <div className="flex items-center justify-between pt-1">
                        <span className="text-[12px] font-mono dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                          {job.size}
                        </span>
                        <div className="flex items-center gap-1">
                          {job.kind === 'vector' && job.result_files[0] && (
                            <button
                              type="button"
                              onClick={() => openSvgEditor(job)}
                              className="dl-btn dl-btn-outline dl-btn-sm"
                            >
                              <Code2 className="h-3.5 w-3.5" /> 编辑
                            </button>
                          )}
                          {job.result_files[0] && (
                            <a
                              href={api.imageAssetUrl(job.result_files[0])}
                              download={job.result_files[0]}
                              className="dl-btn dl-btn-ghost dl-btn-sm"
                              title="下载"
                            >
                              <Download className="h-3.5 w-3.5" />
                            </a>
                          )}
                          <button
                            type="button"
                            onClick={async () => {
                              await api.deleteImageJob(job.id);
                              loadGallery();
                            }}
                            className="dl-btn dl-btn-danger-ghost dl-btn-sm"
                            title="删除"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Interactive SVG Editor Modal */}
      {svgEditor && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4 dl-overlay-in">
          <div className="dl-popover w-full max-w-5xl h-[82vh] rounded-xl flex flex-col overflow-hidden">
            <div
              className="flex items-center justify-between px-5 py-3.5 border-b"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <span className="font-semibold text-[15px]">交互式 SVG 矢量编辑器</span>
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
                  className="dl-btn dl-btn-primary dl-btn-sm"
                >
                  <Save className="h-3.5 w-3.5" /> 保存 SVG
                </button>
                <button
                  type="button"
                  onClick={() => setSvgEditor(null)}
                  className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <X className="h-4 w-4" />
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
