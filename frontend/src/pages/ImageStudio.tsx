import DOMPurify from 'dompurify';
import React, { useEffect, useState } from 'react';
import {
  Code2,
  Download,
  Image as ImageIcon,
  Loader2,
  Save,
  Send,
  Settings,
  SlidersHorizontal,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';
import {
  Badge,
  EmptyState,
  IconButton,
  SegmentedControl,
  StatusBanner,
  WorkspaceHeaderSlot,
} from '../components/ui';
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
  const [mode, setMode] = useState<'generate' | 'vectorize'>('generate');
  const [prompt, setPrompt] = useState('');

  useEffect(() => {
    if (initialPrompt && initialPrompt.trim()) {
      setPrompt(initialPrompt.trim());
      setMode('generate');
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
  const [lightboxJob, setLightboxJob] = useState<ImageJob | null>(null);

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

  useEffect(() => {
    if (!lightboxJob && !svgEditor) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (svgEditor) setSvgEditor(null);
        else setLightboxJob(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lightboxJob, svgEditor]);

  const handleGenerate = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if ((!prompt.trim() && !referenceFile) || submitting) return;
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
      <WorkspaceHeaderSlot
        leading={<ImageIcon className="h-4 w-4" style={{ color: 'var(--dl-text-secondary)' }} />}
        title="科研绘图与矢量化"
        badge={
          <Badge mono size="sm" className="hidden sm:inline-flex">
            {model}
          </Badge>
        }
        actions={
          <button
            type="button"
            onClick={onOpenSettings}
            className="dl-btn dl-btn-outline dl-btn-sm shrink-0"
            title="配置生图模型与参数"
          >
            <Settings className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">模型配置</span>
          </button>
        }
      />

      {/* Full-Height 2-Column Studio (360px control rail + flex-1 gallery canvas) */}
      <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
        {/* Left Control Rail */}
        <aside
          className="w-full lg:w-[360px] shrink-0 lg:h-full border-b lg:border-b-0 lg:border-r flex flex-col overflow-hidden"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <div className="p-3.5 border-b shrink-0" style={{ borderColor: 'var(--dl-border-soft)' }}>
            <SegmentedControl
              fullWidth
              size="sm"
              mode="tablist"
              ariaLabel="创作模式"
              value={mode}
              onChange={(v) => setMode(v as 'generate' | 'vectorize')}
              options={[
                { value: 'generate', label: '科研机制图', icon: <ImageIcon className="h-3.5 w-3.5" /> },
                { value: 'vectorize', label: '离线转 SVG', icon: <SlidersHorizontal className="h-3.5 w-3.5" /> },
              ]}
            />
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {error && (
              <StatusBanner appearance="inline" variant="error" onDismiss={() => setError('')}>
                {error}
              </StatusBanner>
            )}

            {mode === 'generate' ? (
              <form id="image-studio-gen-form" onSubmit={handleGenerate} className="space-y-4">
                <div className="space-y-1.5">
                  <label className="text-[12px] font-medium block" style={{ color: 'var(--dl-text-muted)' }}>
                    画面描述
                  </label>
                  <textarea
                    rows={5}
                    value={prompt}
                    onChange={(e) => setPrompt(e.target.value)}
                    placeholder="描述机制图、模型架构图、摘要图或参考图重绘要求…"
                    className="w-full rounded-xl border px-3 py-2.5 text-[13px] leading-relaxed outline-none resize-none dl-interactive focus:border-[var(--dl-border-strong)]"
                    style={{
                      backgroundColor: 'var(--dl-card)',
                      borderColor: 'var(--dl-border)',
                      color: 'var(--dl-text)',
                    }}
                  />
                </div>

                <div className="space-y-1.5">
                  <span className="text-[12px] font-medium block" style={{ color: 'var(--dl-text-muted)' }}>
                    参考图（可选）
                  </span>
                  <div className="flex items-center gap-2">
                    <label className="dl-btn dl-btn-outline dl-btn-sm flex-1 justify-start cursor-pointer min-w-0">
                      <Upload className="h-3.5 w-3.5 shrink-0" />
                      <span className="truncate">{referenceFile ? referenceFile.name : '上传 PNG / JPG / WebP'}</span>
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        className="hidden"
                        onChange={(e) => setReferenceFile(e.target.files?.[0] || null)}
                      />
                    </label>
                    {referenceFile && (
                      <IconButton
                        size="sm"
                        label="移除参考图"
                        icon={<X className="h-3.5 w-3.5" />}
                        onClick={() => setReferenceFile(null)}
                      />
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <label className="space-y-1 block">
                    <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                      出图比例
                    </span>
                    <select
                      aria-label="图像尺寸"
                      value={size}
                      onChange={(e) => setSize(e.target.value)}
                      className="w-full h-[32px] rounded-lg border px-2 text-[12.5px] outline-none dl-tabular"
                      style={{
                        backgroundColor: 'var(--dl-card)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    >
                      <option value="1024x1024">1:1 (1024)</option>
                      <option value="1536x1024">3:2 横版</option>
                      <option value="1024x1536">2:3 竖版</option>
                      <option value="1792x1024">16:9 宽屏</option>
                    </select>
                  </label>
                  <label className="space-y-1 block">
                    <span className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                      生成数量
                    </span>
                    <select
                      aria-label="生成数量"
                      value={count}
                      onChange={(e) => setCount(Number(e.target.value))}
                      className="w-full h-[32px] rounded-lg border px-2 text-[12.5px] outline-none dl-tabular"
                      style={{
                        backgroundColor: 'var(--dl-card)',
                        borderColor: 'var(--dl-border)',
                        color: 'var(--dl-text)',
                      }}
                    >
                      {[1, 2, 3, 4].map((n) => (
                        <option key={n} value={n}>
                          {n} 张
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                {templates.length > 0 && (
                  <div className="space-y-1.5 pt-2 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                    <div className="text-[12px] font-medium" style={{ color: 'var(--dl-text-muted)' }}>
                      常用科研配图模板
                    </div>
                    <div
                      className="dl-hairline-list rounded-xl border overflow-hidden"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                    >
                      {templates.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setPrompt(t.prompt)}
                          className="w-full px-3 py-2 flex items-center justify-between gap-2 text-left"
                        >
                          <span className="text-[12.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                            {t.title}
                          </span>
                          <span className="dl-pill-quiet rounded-[5px] px-1.5 py-0.5 text-[11.5px] shrink-0">
                            {t.category}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </form>
            ) : (
              <div className="space-y-4">
                <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                  无需 API 密钥，将本地 PNG / JPG / WebP 示意图直接量化追踪为可编辑 SVG 矢量图。
                </p>

                <div
                  className="rounded-xl border p-3.5 space-y-2.5"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                >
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
                  <div className="flex justify-between text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    <span>极简色块 (4)</span>
                    <span>细腻渐变 (20)</span>
                  </div>
                </div>

                <label
                  className="flex flex-col items-center justify-center gap-2 rounded-xl border py-8 px-4 text-center cursor-pointer dl-interactive hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                >
                  {vectorizing ? (
                    <Loader2 className="h-5 w-5 animate-spin" style={{ color: 'var(--dl-text-secondary)' }} />
                  ) : (
                    <Upload className="h-5 w-5" style={{ color: 'var(--dl-text-muted)' }} />
                  )}
                  <span className="text-[13px] font-medium" style={{ color: 'var(--dl-text)' }}>
                    {vectorizing ? '本地矢量化追踪中…' : '拖拽或点击选择图片'}
                  </span>
                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    支持 PNG / JPG / WebP，完全离线处理
                  </span>
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="hidden"
                    onChange={handleVectorizeUpload}
                    disabled={vectorizing}
                  />
                </label>
              </div>
            )}
          </div>

          {/* Pinned Bottom Primary CTA */}
          <div className="p-3.5 border-t shrink-0" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}>
            {mode === 'generate' ? (
              <button
                type="submit"
                form="image-studio-gen-form"
                disabled={submitting || (!prompt.trim() && !referenceFile)}
                className="dl-btn dl-btn-primary w-full h-[34px]"
              >
                {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                <span>{submitting ? '正在提交…' : '生成图像'}</span>
              </button>
            ) : (
              <label
                className={`dl-btn dl-btn-primary w-full h-[34px] cursor-pointer ${
                  vectorizing ? 'opacity-55 pointer-events-none' : ''
                }`}
              >
                {vectorizing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                <span>{vectorizing ? '本地追踪中…' : '上传图片转为 SVG'}</span>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="hidden"
                  onChange={handleVectorizeUpload}
                  disabled={vectorizing}
                />
              </label>
            )}
          </div>
        </aside>

        {/* Right Full-Height Gallery & Viewer Canvas */}
        <section className="flex-1 min-w-0 flex flex-col overflow-hidden" style={{ backgroundColor: 'var(--dl-bg)' }}>
          <div
            className="h-[38px] px-5 border-b flex items-center justify-between gap-2 shrink-0 text-[12px]"
            style={{ borderColor: 'var(--dl-border-soft)', color: 'var(--dl-text-muted)' }}
          >
            <span className="dl-tabular font-medium">画廊 · {jobs.length} 项记录</span>
            <span>点击图片可放大检视，矢量图支持源码编辑</span>
          </div>

          <div className="flex-1 overflow-y-auto p-5">
            {jobs.length === 0 ? (
              <div className="h-full flex items-center justify-center">
                <EmptyState
                  variant="stage"
                  icon={<ImageIcon className="h-8 w-8 opacity-40" />}
                  title="暂无图像记录"
                  description="在左侧输入描述生成科研配图，或切换「离线转 SVG」将本地图片转为可编辑矢量。"
                />
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4 max-w-6xl">
                {jobs.map((job) => (
                  <div
                    key={job.id}
                    className="rounded-xl border overflow-hidden flex flex-col dl-interactive hover:border-[var(--dl-border-strong)]"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                  >
                    <button
                      type="button"
                      disabled={!job.result_files[0]}
                      onClick={() => job.result_files[0] && setLightboxJob(job)}
                      className="aspect-video w-full flex items-center justify-center relative overflow-hidden cursor-pointer disabled:cursor-default"
                      style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                    >
                      {job.status === 'pending' || job.status === 'running' ? (
                        <div className="flex flex-col items-center gap-2 text-[12.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                          <Loader2 className="h-5 w-5 animate-spin" />
                          <span>后台生成中…</span>
                        </div>
                      ) : job.status === 'error' ? (
                        <div className="p-4 text-[12.5px] text-center" style={{ color: 'var(--dl-status-err)' }}>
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
                        className="absolute top-2 left-2 rounded-[5px] px-1.5 py-0.5 text-[11.5px] font-mono border"
                        style={{
                          background: 'var(--dl-card)',
                          borderColor: 'var(--dl-border)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        {job.kind === 'vector' ? 'SVG 矢量' : job.model}
                      </span>
                    </button>
                    <div className="p-3 space-y-2 flex-1 flex flex-col justify-between">
                      <div className="text-[12.5px] line-clamp-2 leading-relaxed" style={{ color: 'var(--dl-text)' }}>
                        {job.prompt}
                      </div>
                      <div className="flex items-center justify-between pt-1 border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
                        <span className="text-[11.5px] font-mono dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
                          {job.size}
                        </span>
                        <div className="flex items-center gap-1">
                          {job.kind === 'vector' && job.result_files[0] && (
                            <button
                              type="button"
                              onClick={() => openSvgEditor(job)}
                              className="dl-btn dl-btn-outline dl-btn-sm h-[24px] px-2 text-[11.5px]"
                            >
                              <Code2 className="h-3 w-3" />
                              <span>编辑</span>
                            </button>
                          )}
                          {job.result_files[0] && (
                            <a
                              href={api.imageAssetUrl(job.result_files[0])}
                              download={job.result_files[0]}
                              className="dl-btn dl-btn-ghost dl-btn-sm h-[24px] px-1.5"
                              title="下载"
                            >
                              <Download className="h-3.5 w-3.5" />
                            </a>
                          )}
                          <IconButton
                            size="xs"
                            danger
                            label="删除图像记录"
                            icon={<Trash2 className="h-3.5 w-3.5" />}
                            onClick={async () => {
                              await api.deleteImageJob(job.id);
                              if (lightboxJob?.id === job.id) setLightboxJob(null);
                              loadGallery();
                            }}
                          />
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Raster / Vector Lightbox Inspector */}
      {lightboxJob && lightboxJob.result_files[0] && (
        <div
          className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 dl-overlay-in"
          onClick={() => setLightboxJob(null)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-label="图像检视"
            className="dl-popover w-full max-w-4xl max-h-[88vh] rounded-xl flex flex-col overflow-hidden"
          >
            <div
              className="px-4 h-[44px] border-b flex items-center justify-between gap-3 shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="flex items-center gap-2 min-w-0">
                <Badge mono size="sm">
                  {lightboxJob.kind === 'vector' ? 'SVG' : lightboxJob.model}
                </Badge>
                <span className="text-[13px] truncate" style={{ color: 'var(--dl-text)' }}>
                  {lightboxJob.prompt}
                </span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {lightboxJob.kind === 'vector' && (
                  <button
                    type="button"
                    onClick={() => {
                      const target = lightboxJob;
                      setLightboxJob(null);
                      void openSvgEditor(target);
                    }}
                    className="dl-btn dl-btn-outline dl-btn-sm"
                  >
                    <Code2 className="h-3.5 w-3.5" />
                    <span>编辑 SVG</span>
                  </button>
                )}
                <a
                  href={api.imageAssetUrl(lightboxJob.result_files[0])}
                  download={lightboxJob.result_files[0]}
                  className="dl-btn dl-btn-primary dl-btn-sm"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>下载</span>
                </a>
                <IconButton
                  size="sm"
                  label="关闭检视"
                  icon={<X className="h-4 w-4" />}
                  onClick={() => setLightboxJob(null)}
                />
              </div>
            </div>
            <div className="flex-1 min-h-0 p-6 flex items-center justify-center overflow-auto bg-white">
              <img
                src={api.imageAssetUrl(lightboxJob.result_files[0])}
                alt={lightboxJob.prompt}
                className="max-w-full max-h-[70vh] object-contain"
              />
            </div>
          </div>
        </div>
      )}

      {/* Interactive SVG Editor Modal */}
      {svgEditor && (
        <div
          className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4 dl-overlay-in"
          onClick={() => setSvgEditor(null)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="dl-popover w-full max-w-5xl h-[82vh] rounded-xl flex flex-col overflow-hidden"
          >
            <div
              className="flex items-center justify-between px-4 h-[44px] border-b shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <span className="font-semibold text-[14px]">交互式 SVG 矢量编辑器</span>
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
                <IconButton
                  size="sm"
                  label="关闭 SVG 编辑器"
                  icon={<X className="h-4 w-4" />}
                  onClick={() => setSvgEditor(null)}
                />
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
