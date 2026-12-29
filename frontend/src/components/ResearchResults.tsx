import { useState } from 'react';
import { BookOpen, Download, ExternalLink, ShieldAlert } from 'lucide-react';
import { api } from '../api';
import type { LiteratureResult, MessagePart } from '../types';

export function Sources({ result, cid, onUse, onRead }: {
  result: LiteratureResult; cid: string; onUse: (text: string) => void;
  onRead?: (identifier:string)=>void;
}) {
  const [filter, setFilter] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [chosen, setChosen] = useState<number[]>([]);
  const entries = result.papers.filter((p) =>
    [p.title, p.venue, p.authors.join(' '), p.doi, p.year, ...p.sources].join(' ').toLowerCase().includes(filter.toLowerCase()));
  const selection = result.papers.filter(p => chosen.includes(p.number));
  return (
    <section className="dl-card rounded-2xl text-[13.5px] overflow-hidden">
      <header className="p-3 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <BookOpen size={15} style={{ color: 'var(--dl-accent)' }}/>
          <strong>文献记录 · {result.papers.length}</strong>
          <span style={{ color: 'var(--dl-text-muted)' }}>{result.from_year ? result.from_year + ' 年起 · ' : ''}{new Date(result.retrieved).toLocaleString()}</span>
          {result.folder && <a className="ml-auto inline-flex items-center gap-1 hover:underline" style={{ color: 'var(--dl-status-info)' }}
            href={api.rawFileUrl(cid, result.folder + '/references.bib', true)} download><Download size={13}/>BibTeX</a>}
        </div>
        <div className="break-words" style={{ color: 'var(--dl-text-secondary)' }}>{result.query}</div>
        <div className="flex flex-wrap gap-3">
          {Object.entries(result.counts).map(([name, n]) => <span key={name} style={{ color: 'var(--dl-status-ok)' }}>{name} · {n}</span>)}
          {Object.entries(result.errors).map(([name, err]) => <span key={name} style={{ color: 'var(--dl-status-warn)' }}>{name} · {err}</span>)}
        </div>
        {result.papers.length > 0 && <input placeholder="筛选标题、作者、年份、来源或 DOI" value={filter}
          onChange={e => setFilter(e.target.value)} className="w-full rounded-lg border px-3 py-2 outline-none" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}/>}
      </header>
      <div className="max-h-96 overflow-auto">
        {entries.slice(0, expanded ? undefined : 5).map(p => (
          <article key={p.number} className="border-t p-3 flex gap-2" style={{ borderColor: 'var(--dl-border)' }}>
            <input type="checkbox" aria-label={'选择文献 ' + p.number} checked={chosen.includes(p.number)}
              onChange={e => setChosen(e.target.checked ? [...chosen, p.number] : chosen.filter(n => n !== p.number))}
              className="mt-1 self-start" style={{ accentColor: 'var(--dl-accent)' }} />
            <div className="min-w-0 space-y-1 break-words">
              <div className="font-medium leading-5">[{p.number}] {p.url && /^https?:\/\//i.test(p.url)
                ? <a href={p.url} target="_blank" rel="noreferrer" className="hover:underline" style={{ color: 'var(--dl-status-info)' }}>{p.title} <ExternalLink size={12} className="inline"/></a>
                : p.title}</div>
              <div style={{ color: 'var(--dl-text-muted)' }}>{[p.year, p.venue, p.authors.slice(0,3).join(', '), p.sources.join(' / ')].filter(Boolean).join(' · ')}</div>
              {p.doi && <div style={{ color: 'var(--dl-text-muted)' }}>{p.doi}</div>}
              {onRead&&(p.doi||/^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(p.url||''))&&
                <button type="button" className="hover:underline font-medium" style={{ color: 'var(--dl-status-ok)' }}
                  onClick={()=>onRead(/^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(p.url||'')?p.url!:p.doi!)}>
                  读取全文或复现实验
                </button>}
              {p.abstract && <details><summary className="cursor-pointer" style={{ color: 'var(--dl-status-info)' }}>摘要节选</summary><p className="mt-1 leading-5" style={{ color: 'var(--dl-text-secondary)' }}>{p.abstract}</p></details>}
            </div>
          </article>
        ))}
      </div>
      {!!result.papers.length && <footer className="flex flex-wrap items-center gap-3 border-t p-3" style={{ borderColor: 'var(--dl-border)' }}>
        {entries.length > 5 && <button className="hover:underline" style={{ color: 'var(--dl-status-info)' }} onClick={() => setExpanded(!expanded)}>{expanded ? '收起' : '显示全部 ' + entries.length + ' 条'}</button>}
        {!entries.length && <span style={{ color: 'var(--dl-text-muted)' }}>无匹配记录</span>}
        <button disabled={!selection.length} className="ml-auto rounded-lg font-medium px-3.5 py-1.5 disabled:opacity-40"
          style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
          onClick={() => onUse('请读取工作区 ' + result.folder + '/records.json，对比以下文献的方法、证据和局限，区分摘要和已查阅全文的结论。\n' +
            selection.map(p => '[' + p.number + '] ' + p.title + ' ' + p.url).join('\n'))}>
          加入追问 · {selection.length}
        </button>
      </footer>}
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
      <strong className="flex items-center gap-2"><ShieldAlert size={16}/>等待确认 · {part.name} {String(part.input?.script_path || '')}</strong>
      <p style={{ color: 'var(--dl-text-secondary)' }}>代码将以当前系统用户权限运行，可访问本机文件和网络。请检查内容，10 分钟内未确认将跳过。</p>
      <pre className="max-h-60 overflow-auto rounded-lg border p-3 whitespace-pre-wrap break-all font-mono text-[12px]" style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)', color: 'var(--dl-text)' }}>{part.preview}</pre>
      <div className="flex gap-2 items-center">
        <button disabled={busy} className="border rounded-lg px-3 py-1.5 hover:bg-[var(--dl-hover)]" style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)', backgroundColor: 'var(--dl-card)' }} onClick={() => decide(false)}>拒绝</button>
        <button disabled={busy} className="rounded-lg px-3 py-1.5 font-medium dl-btn-primary" onClick={() => decide(true)}>仅运行这一次</button>
        {error && <span style={{ color: 'var(--dl-status-err)' }}>{error}</span>}
      </div>
    </section>
  );
}
