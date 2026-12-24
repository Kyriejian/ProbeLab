import React, { useEffect, useState } from 'react';
import { Calendar, Check, ExternalLink, FileEdit, FileText, Plus, RefreshCw, Search, Sparkles, X } from 'lucide-react';
import { api } from '../api';
import type { VenueItem } from '../types';

interface Props {
  busy: boolean;
  initialTopic?: string;
  onConsumeInitialTopic?: () => void;
  onLaunchPaperTask: (payload: {
    venue: VenueItem;
    action: 'draft' | 'adapt';
    topic: string;
    files: File[];
  }) => void;
}

export const PaperStudio: React.FC<Props> = ({
  onLaunchPaperTask,
  busy,
  initialTopic,
  onConsumeInitialTopic,
}) => {
  const [files, setFiles] = useState<File[]>([]);
  const [disciplines, setDisciplines] = useState<string[]>(['All disciplines']);
  const [selectedDiscipline, setSelectedDiscipline] = useState('All disciplines');
  const [query, setQuery] = useState('');
  const [venues, setVenues] = useState<VenueItem[]>([]);
  const [selectedVenue, setSelectedVenue] = useState<VenueItem | null>(null);
  const [action, setAction] = useState<'draft' | 'adapt'>('draft');
  const [topic, setTopic] = useState('');

  useEffect(() => {
    if (initialTopic && initialTopic.trim()) {
      setTopic(initialTopic.trim());
      onConsumeInitialTopic?.();
    }
  }, [initialTopic, onConsumeInitialTopic]);
  const [showSuggest, setShowSuggest] = useState(false);
  const [newVenue, setNewVenue] = useState({
    short_name: '',
    name: '',
    discipline: 'Computer Science',
    deadline_iso: '',
    deadline_label: 'TBA',
    notes: '',
  });

  const loadVenues = async () => {
    const res = await api.listVenues(selectedDiscipline, query);
    setDisciplines(res.disciplines);
    setVenues(res.venues);
    setSelectedVenue((prev) => res.venues.find((v) => v.id === prev?.id) || res.venues[0] || null);
  };

  useEffect(() => {
    loadVenues().catch(() => {});
  }, [selectedDiscipline, query]);

  const handleAddVenue = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newVenue.short_name.trim() || !newVenue.name.trim()) return;
    const res = await api.addVenue(newVenue);
    setShowSuggest(false);
    setNewVenue({ short_name: '', name: '', discipline: 'Computer Science', deadline_iso: '', deadline_label: 'TBA', notes: '' });
    await loadVenues();
    setSelectedVenue(res.venue);
  };

  return (
    <div className="max-w-5xl mx-auto px-6 py-10 space-y-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="space-y-1.5">
          <h1 className="text-[28px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
            论文工坊
          </h1>
          <p className="text-[15px]" style={{ color: 'var(--dl-text-secondary)' }}>
            选择目标学术会议或期刊，自动生成 LaTeX 论文骨架并完成起草、核验与跨会议改排。
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowSuggest(true)}
          className="inline-flex items-center gap-1.5 rounded-xl border px-4 py-2 text-[14px] font-medium transition hover:bg-[var(--dl-hover)] shrink-0"
          style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
        >
          <Plus className="h-4 w-4" />
          添加会议或期刊
        </button>
      </div>

      {/* Step 1: Venue Selection */}
      <section className="space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <h2 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
            1. 选择目标会议 / 期刊
          </h2>
          <div className="relative w-64">
            <Search className="h-4 w-4 absolute left-3 top-2.5" style={{ color: 'var(--dl-text-muted)' }} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索 ACL / NeurIPS / Nature…"
              className="w-full rounded-xl border pl-9 pr-3 py-2 text-[14px] outline-none"
              style={{
                background: 'var(--dl-subtle)',
                borderColor: 'var(--dl-border)',
                color: 'var(--dl-text)',
              }}
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          {disciplines.map((d) => {
            const active = selectedDiscipline === d;
            return (
              <button
                key={d}
                type="button"
                onClick={() => setSelectedDiscipline(d)}
                className="rounded-full px-3.5 py-1.5 text-[13.5px] border transition"
                style={{
                  background: active ? 'var(--dl-accent)' : 'var(--dl-card)',
                  color: active ? 'var(--dl-accent-fg)' : 'var(--dl-text-secondary)',
                  borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                  fontWeight: active ? 500 : 400,
                }}
              >
                {d === 'All disciplines' ? '全部学科' : d}
              </button>
            );
          })}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          {venues.map((v) => {
            const active = selectedVenue?.id === v.id;
            return (
              <button
                key={v.id}
                type="button"
                onClick={() => setSelectedVenue(v)}
                className="text-left rounded-2xl border p-4 transition space-y-2.5 hover:border-[var(--dl-border-strong)]"
                style={{
                  background: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                  borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                }}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-semibold text-[15px] flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                      <span className="truncate">{v.short_name}</span>
                      {active && <Check className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                    </div>
                    <div className="text-[13px] mt-0.5 line-clamp-1" style={{ color: 'var(--dl-text-secondary)' }}>
                      {v.name}
                    </div>
                  </div>
                  <span
                    className="rounded-full px-2.5 py-0.5 text-[12px] font-medium shrink-0"
                    style={{
                      background: 'var(--dl-subtle)',
                      color: v.days_left !== null && v.days_left !== undefined ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    }}
                  >
                    {v.days_left !== null && v.days_left !== undefined ? `${v.days_left} 天` : '常年'}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                  <Calendar className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{v.deadline_label}</span>
                </div>
                <div className="text-[13px] line-clamp-2 leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                  {v.notes}
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Step 2: Mode & Topic */}
      <section className="dl-card rounded-3xl p-6 space-y-5">
        <h2 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
          2. 准备方式与研究内容
        </h2>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <button
            type="button"
            onClick={() => setAction('draft')}
            className="text-left rounded-2xl border p-4 transition space-y-1.5"
            style={{
              background: action === 'draft' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
              borderColor: action === 'draft' ? 'var(--dl-accent)' : 'var(--dl-border)',
            }}
          >
            <div className="flex items-center gap-2 font-medium text-[15px]" style={{ color: 'var(--dl-text)' }}>
              <FileEdit className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              起草论文初稿
            </div>
            <p className="text-[13.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
              按 {selectedVenue?.short_name || '目标顶会'} 规范生成 LaTeX 源码、摘要、方法与实验表格。
            </p>
          </button>

          <button
            type="button"
            onClick={() => setAction('adapt')}
            className="text-left rounded-2xl border p-4 transition space-y-1.5"
            style={{
              background: action === 'adapt' ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
              borderColor: action === 'adapt' ? 'var(--dl-accent)' : 'var(--dl-border)',
            }}
          >
            <div className="flex items-center gap-2 font-medium text-[15px]" style={{ color: 'var(--dl-text)' }}>
              <RefreshCw className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              跨会议模板改排与润色
            </div>
            <p className="text-[13.5px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
              将已有手稿或 arXiv 论文重构为 {selectedVenue?.short_name || '目标会议'} 页数与格式要求。
            </p>
          </button>
        </div>

        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <label
              className="inline-flex items-center gap-1.5 cursor-pointer rounded-xl border px-3.5 py-2 text-[13.5px] transition hover:bg-[var(--dl-hover)]"
              style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
            >
              <Plus className="h-4 w-4" /> 添加原稿或研究材料
              <input
                type="file"
                multiple
                disabled={busy}
                className="hidden"
                accept=".pdf,.docx,.md,.tex,.bib,.txt,.csv,.tsv"
                onChange={(e) => {
                  const next = Array.from(e.currentTarget.files || []);
                  setFiles((prev) => [...prev, ...next]);
                  e.currentTarget.value = '';
                }}
              />
            </label>
            <span className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
              支持 PDF、Word、LaTeX、BibTeX、Markdown 与数据表
            </span>
          </div>
          {files.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {files.map((file, index) => (
                <span
                  key={index}
                  className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[13px]"
                  style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                >
                  {file.name}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setFiles(files.filter((_, i) => index !== i))}
                    className="opacity-60 hover:opacity-100"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        <textarea
          rows={4}
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
          placeholder={
            action === 'draft'
              ? '输入论文题目、核心方法、关键实验结果或研究亮点…'
              : '说明待改排手稿的内容要点与目标会议调整要求…'
          }
          className="w-full rounded-2xl border px-4 py-3 text-[15px] leading-relaxed outline-none resize-none"
          style={{
            background: 'var(--dl-subtle)',
            borderColor: 'var(--dl-border)',
            color: 'var(--dl-text)',
          }}
        />

        <div className="flex items-center justify-between flex-wrap gap-3 pt-1">
          {selectedVenue && (
            <div className="text-[13.5px] flex items-center gap-2" style={{ color: 'var(--dl-text-secondary)' }}>
              <FileText className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
              <span>
                已选 <strong style={{ color: 'var(--dl-text)' }}>{selectedVenue.short_name}</strong> ({selectedVenue.template_format})
              </span>
              {selectedVenue.url && (
                <a
                  href={selectedVenue.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-0.5 hover:underline"
                  style={{ color: 'var(--dl-accent)' }}
                >
                  官网 <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
            </div>
          )}
          <button
            type="button"
            disabled={busy || !selectedVenue || (!topic.trim() && !files.length)}
            onClick={() =>
              selectedVenue &&
              onLaunchPaperTask({
                venue: selectedVenue,
                files,
                action,
                topic:
                  topic.trim() ||
                  (action === 'draft'
                    ? `请围绕我的研究主题，按 ${selectedVenue.short_name} 要求起草完整学术论文与 LaTeX 模板。`
                    : `请协助将我的手稿按 ${selectedVenue.short_name} 规范进行跨会议适配、结构精简与合规自查。`),
              })
            }
            className="inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-[14.5px] font-medium transition hover:opacity-90 disabled:opacity-45"
            style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
          >
            <Sparkles className="h-4 w-4" />
            启动论文智能体
          </button>
        </div>
      </section>

      {/* Suggest Venue Modal */}
      {showSuggest && (
        <div
          className="fixed inset-0 z-50 bg-black/35 backdrop-blur-[2px] flex items-center justify-center p-4"
          onClick={() => setShowSuggest(false)}
        >
          <form
            onSubmit={handleAddVenue}
            onClick={(e) => e.stopPropagation()}
            className="dl-popover dl-pop-in w-full max-w-md rounded-3xl p-6 space-y-3.5"
          >
            <h3 className="text-[17px] font-semibold">添加自定义会议或期刊</h3>
            <input
              required
              placeholder="简称（如 CVPR 2027 / Cell）"
              value={newVenue.short_name}
              onChange={(e) => setNewVenue({ ...newVenue, short_name: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <input
              required
              placeholder="完整名称"
              value={newVenue.name}
              onChange={(e) => setNewVenue({ ...newVenue, name: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <select
              value={newVenue.discipline}
              onChange={(e) => setNewVenue({ ...newVenue, discipline: e.target.value })}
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
              placeholder="截稿说明（如 Nov 15, 2027 · AoE）"
              value={newVenue.deadline_label}
              onChange={(e) => setNewVenue({ ...newVenue, deadline_label: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <textarea
              rows={2}
              placeholder="格式要求或页数限制备注"
              value={newVenue.notes}
              onChange={(e) => setNewVenue({ ...newVenue, notes: e.target.value })}
              className="w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none"
              style={{ background: 'var(--dl-subtle)', borderColor: 'var(--dl-border-strong)' }}
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowSuggest(false)}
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
