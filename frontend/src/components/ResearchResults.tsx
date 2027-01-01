import { useEffect, useState } from 'react';
import { BookOpen, ChevronDown, ChevronRight, Download, ExternalLink, ShieldAlert } from 'lucide-react';
import { api } from '../api';
import type { LiteratureResult, MessagePart } from '../types';

export type LiteraturePaper = LiteratureResult['papers'][number];

export function Sources({
  result,
  cid,
  onUse,
  onRead,
  onInspectPaper,
  highlightedNumber,
}: {
  result: LiteratureResult;
  cid: string;
  onUse: (text: string) => void;
  onRead?: (identifier: string) => void;
  onInspectPaper?: (paper: LiteraturePaper, folder?: string) => void;
  highlightedNumber?: number | null;
}) {
  const [panelOpen, setPanelOpen] = useState(false);
  const [filter, setFilter] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [chosen, setChosen] = useState<number[]>([]);

  useEffect(() => {
    if (highlightedNumber != null) {
      setPanelOpen(true);
      setExpanded(true);
    }
  }, [highlightedNumber]);

  const entries = result.papers.filter((p) =>
    [p.title, p.venue, p.authors.join(' '), p.doi, p.year, ...p.sources]
      .join(' ')
      .toLowerCase()
      .includes(filter.toLowerCase()),
  );
  const selection = result.papers.filter((p) => chosen.includes(p.number));
  const previewPapers = result.papers.slice(0, 3);
  const remainingCount = Math.max(0, result.papers.length - previewPapers.length);

  return (
    <section
      data-testid="sources-compact-bar"
      className="rounded-xl border overflow-hidden text-[12.5px]"
      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
    >
      {/* Compact Bottom Reference Strip Header */}
      <div className="px-3 py-2 flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <button
          type="button"
          aria-expanded={panelOpen}
          onClick={() => setPanelOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 font-medium transition hover:opacity-85"
          style={{ color: 'var(--dl-text)' }}
        >
          <BookOpen className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-secondary)' }} />
          <span>引用与来源 ({result.papers.length})</span>
          {panelOpen ? (
            <ChevronDown className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-muted)' }} />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" style={{ color: 'var(--dl-text-muted)' }} />
          )}
        </button>

        {Object.keys(result.counts ?? {}).length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-[11.5px] dl-tabular" style={{ color: 'var(--dl-text-muted)' }}>
            {Object.entries(result.counts).map(([name, n]) => (
              <span key={name}>
                {name} {n}
              </span>
            ))}
          </div>
        )}

        <div className="ml-auto flex items-center gap-2 shrink-0">
          {result.folder && (
            <a
              className="inline-flex items-center gap-1 text-[11.5px] hover:underline"
              style={{ color: 'var(--dl-status-info)' }}
              href={api.rawFileUrl(cid, result.folder + '/references.bib', true)}
              download
            >
              <Download className="h-3 w-3" />
              <span>BibTeX</span>
            </a>
          )}
          <button
            type="button"
            onClick={() => setPanelOpen((v) => !v)}
            className="text-[11.5px] px-2 py-0.5 rounded-md transition hover:bg-[var(--dl-hover)]"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            {panelOpen ? '收起' : '展开详情'}
          </button>
        </div>
      </div>

      {/* Collapsed Preview: up to 3 restrained title capsules */}
      {!panelOpen && previewPapers.length > 0 && (
        <div
          className="px-3 pb-2.5 flex flex-wrap items-center gap-1.5"
        >
          {previewPapers.map((p) => (
            <button
              key={p.number}
              type="button"
              onClick={() => {
                if (onInspectPaper) {
                  onInspectPaper(p, result.folder);
                } else {
                  setPanelOpen(true);
                }
              }}
              title={`${p.title}${p.year ? ` (${p.year})` : ''}`}
              className="inline-flex items-center gap-1.5 max-w-[260px] rounded-lg border px-2 py-1 text-[11.5px] text-left transition hover:bg-[var(--dl-hover)] hover:border-[var(--dl-border-strong)]"
              style={{
                borderColor: 'var(--dl-border-soft)',
                backgroundColor: 'var(--dl-subtle)',
                color: 'var(--dl-text-secondary)',
              }}
            >
              <span className="font-mono font-medium shrink-0 dl-tabular" style={{ color: 'var(--dl-text)' }}>
                [{p.number}]
              </span>
              <span className="truncate">{p.title}</span>
              {p.year && (
                <span className="shrink-0 dl-tabular opacity-75" style={{ color: 'var(--dl-text-muted)' }}>
                  {p.year}
                </span>
              )}
            </button>
          ))}
          {remainingCount > 0 && (
            <button
              type="button"
              onClick={() => setPanelOpen(true)}
              className="inline-flex items-center rounded-lg border px-2 py-1 text-[11.5px] font-medium dl-tabular transition hover:bg-[var(--dl-hover)]"
              style={{
                borderColor: 'var(--dl-border-soft)',
                color: 'var(--dl-text-muted)',
              }}
            >
              +{remainingCount} 篇
            </button>
          )}
        </div>
      )}

      {/* Expanded Full Literature Detail Drawer */}
      {panelOpen && (
        <div className="border-t" style={{ borderColor: 'var(--dl-border-soft)' }}>
          <div className="px-3 py-2.5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]" style={{ color: 'var(--dl-text-secondary)' }}>
              <span className="break-words">检索式：{result.query}</span>
              <span className="text-[11.5px] dl-tabular shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                {result.from_year ? `${result.from_year} 年起 · ` : ''}
                {new Date(result.retrieved).toLocaleString()}
              </span>
            </div>
            {Object.keys(result.errors ?? {}).length > 0 && (
              <div className="flex flex-wrap gap-2 text-[11.5px]">
                {Object.entries(result.errors).map(([name, err]) => (
                  <span key={name} style={{ color: 'var(--dl-status-warn)' }}>
                    {name} · {err}
                  </span>
                ))}
              </div>
            )}
            {result.papers.length > 0 && (
              <input
                placeholder="筛选标题、作者、年份、来源或 DOI"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                className="w-full h-[32px] rounded-lg border px-2.5 text-[12.5px] outline-none focus:border-[var(--dl-border-strong)]"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                  color: 'var(--dl-text)',
                }}
              />
            )}
          </div>

          <div className="max-h-80 overflow-auto">
            {entries.slice(0, expanded ? undefined : 5).map((p) => {
              const isHighlighted = highlightedNumber === p.number;
              return (
                <article
                  key={p.number}
                  className="border-t px-3 py-2.5 flex gap-2.5 transition"
                  style={{
                    borderColor: 'var(--dl-border-soft)',
                    backgroundColor: isHighlighted ? 'var(--dl-status-info-bg)' : undefined,
                  }}
                >
                  <input
                    type="checkbox"
                    aria-label={'选择文献 ' + p.number}
                    checked={chosen.includes(p.number)}
                    onChange={(e) =>
                      setChosen(e.target.checked ? [...chosen, p.number] : chosen.filter((n) => n !== p.number))
                    }
                    className="mt-1 self-start"
                    style={{ accentColor: 'var(--dl-accent)' }}
                  />
                  <div className="min-w-0 space-y-1 break-words flex-1">
                    <div className="font-medium leading-5 text-[13px]" style={{ color: 'var(--dl-text)' }}>
                      <span className="font-mono mr-1">[{p.number}]</span>
                      {p.url && /^https?:\/\//i.test(p.url) ? (
                        <a
                          href={p.url}
                          target="_blank"
                          rel="noreferrer"
                          className="hover:underline"
                          style={{ color: 'var(--dl-status-info)' }}
                        >
                          {p.title} <ExternalLink size={12} className="inline ml-0.5" />
                        </a>
                      ) : (
                        p.title
                      )}
                    </div>
                    <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {[p.year, p.venue, p.authors.slice(0, 3).join(', '), p.sources.join(' / ')]
                        .filter(Boolean)
                        .join(' · ')}
                    </div>
                    {p.doi && (
                      <div className="text-[11.5px] font-mono" style={{ color: 'var(--dl-text-muted)' }}>
                        DOI: {p.doi}
                      </div>
                    )}
                    <div className="flex flex-wrap items-center gap-3 pt-0.5 text-[12px]">
                      {onRead && (p.doi || /^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(p.url || '')) && (
                        <button
                          type="button"
                          className="hover:underline font-medium"
                          style={{ color: 'var(--dl-status-ok)' }}
                          onClick={() =>
                            onRead(/^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(p.url || '') ? p.url! : p.doi!)
                          }
                        >
                          读取全文或复现实验
                        </button>
                      )}
                      {p.abstract && (
                        <details>
                          <summary className="cursor-pointer" style={{ color: 'var(--dl-status-info)' }}>
                            摘要节选
                          </summary>
                          <p className="mt-1 leading-5" style={{ color: 'var(--dl-text-secondary)' }}>
                            {p.abstract}
                          </p>
                        </details>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>

          {!!result.papers.length && (
            <footer
              className="flex flex-wrap items-center gap-3 border-t px-3 py-2"
              style={{ borderColor: 'var(--dl-border-soft)' }}
            >
              {entries.length > 5 && (
                <button
                  type="button"
                  className="text-[12px] hover:underline"
                  style={{ color: 'var(--dl-status-info)' }}
                  onClick={() => setExpanded(!expanded)}
                >
                  {expanded ? '收起列表' : '显示全部 ' + entries.length + ' 条'}
                </button>
              )}
              {!entries.length && (
                <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                  无匹配记录
                </span>
              )}
              <button
                type="button"
                disabled={!selection.length}
                className="ml-auto dl-btn dl-btn-sm dl-btn-primary disabled:opacity-40"
                onClick={() =>
                  onUse(
                    '请读取工作区 ' +
                      result.folder +
                      '/records.json，对比以下文献的方法、证据和局限，区分摘要和已查阅全文的结论。\n' +
                      selection.map((p) => '[' + p.number + '] ' + p.title + ' ' + p.url).join('\n'),
                  )
                }
              >
                加入追问 · {selection.length}
              </button>
            </footer>
          )}
        </div>
      )}
    </section>
  );
}

export function CommandDecision({ cid, part }: { cid: string; part: MessagePart }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function decide(allow: boolean) {
    setBusy(true);
    try {
      await api.decide(cid, part.id, allow);
    } catch (e) {
      setError(String(e));
      setBusy(false);
    }
  }
  return (
    <section className="rounded-xl border p-3.5 space-y-2 text-[12.5px] dl-status-warn">
      <strong className="flex items-center gap-2">
        <ShieldAlert size={16} />
        等待确认 · {part.name} {String(part.input?.script_path || '')}
      </strong>
      <p style={{ color: 'var(--dl-text-secondary)' }}>
        代码将以当前系统用户权限运行，可访问本机文件和网络。请检查内容，10 分钟内未确认将跳过。
      </p>
      <pre
        className="max-h-60 overflow-auto rounded-md p-3 whitespace-pre-wrap break-all font-mono text-[12px]"
        style={{ backgroundColor: 'var(--dl-card)', color: 'var(--dl-text)' }}
      >
        {part.preview}
      </pre>
      <div className="flex gap-2 items-center">
        <button
          disabled={busy}
          className="border rounded-lg px-3 py-1.5 hover:bg-[var(--dl-hover)]"
          style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)', backgroundColor: 'var(--dl-card)' }}
          onClick={() => decide(false)}
        >
          拒绝
        </button>
        <button disabled={busy} className="rounded-lg px-3 py-1.5 font-medium dl-btn-primary" onClick={() => decide(true)}>
          仅运行这一次
        </button>
        {error && <span style={{ color: 'var(--dl-status-err)' }}>{error}</span>}
      </div>
    </section>
  );
}
