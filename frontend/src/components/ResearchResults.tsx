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
          <BookOpen size={15} className="text-sky-400"/>
          <strong>文献记录 · {result.papers.length}</strong>
          <span className="text-slate-400">{result.from_year ? result.from_year + ' 年起 · ' : ''}{new Date(result.retrieved).toLocaleString()}</span>
          {result.folder && <a className="ml-auto inline-flex items-center gap-1 text-sky-300 hover:underline"
            href={api.rawFileUrl(cid, result.folder + '/references.bib', true)} download><Download size={13}/>BibTeX</a>}
        </div>
        <div className="break-words text-slate-300">{result.query}</div>
        <div className="flex flex-wrap gap-3">
          {Object.entries(result.counts).map(([name, n]) => <span key={name} className="text-emerald-300">{name} · {n}</span>)}
          {Object.entries(result.errors).map(([name, err]) => <span key={name} className="text-amber-300">{name} · {err}</span>)}
        </div>
        {result.papers.length > 0 && <input placeholder="筛选标题、作者、年份、来源或 DOI" value={filter}
          onChange={e => setFilter(e.target.value)} className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2"/>}
      </header>
      <div className="max-h-96 overflow-auto">
        {entries.slice(0, expanded ? undefined : 5).map(p => (
          <article key={p.number} className="border-t border-slate-800 p-3 flex gap-2">
            <input type="checkbox" aria-label={'选择文献 ' + p.number} checked={chosen.includes(p.number)}
              onChange={e => setChosen(e.target.checked ? [...chosen, p.number] : chosen.filter(n => n !== p.number))}
              className="mt-1 self-start accent-sky-500" />
            <div className="min-w-0 space-y-1 break-words">
              <div className="font-medium leading-5">[{p.number}] {p.url && /^https?:\/\//i.test(p.url)
                ? <a href={p.url} target="_blank" rel="noreferrer" className="hover:underline text-sky-200">{p.title} <ExternalLink size={12} className="inline"/></a>
                : p.title}</div>
              <div className="text-slate-400">{[p.year, p.venue, p.authors.slice(0,3).join(', '), p.sources.join(' / ')].filter(Boolean).join(' · ')}</div>
              {p.doi && <div className="text-slate-400">{p.doi}</div>}
              {onRead&&(p.doi||/^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(p.url||''))&&
                <button type="button" className="text-teal-300 hover:underline"
                  onClick={()=>onRead(/^https:\/\/arxiv\.org\/(abs|pdf)\//i.test(p.url||'')?p.url!:p.doi!)}>
                  读取全文或复现实验
                </button>}
              {p.abstract && <details><summary className="cursor-pointer text-sky-400">摘要节选</summary><p className="mt-1 text-slate-300 leading-5">{p.abstract}</p></details>}
            </div>
          </article>
        ))}
      </div>
      {!!result.papers.length && <footer className="flex flex-wrap items-center gap-3 border-t border-slate-800 p-3">
        {entries.length > 5 && <button className="text-sky-300" onClick={() => setExpanded(!expanded)}>{expanded ? '收起' : '显示全部 ' + entries.length + ' 条'}</button>}
        {!entries.length && <span>无匹配记录</span>}
        <button disabled={!selection.length} className="ml-auto rounded-xl font-medium px-3.5 py-1.5 disabled:opacity-40"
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
    <section className="rounded-lg border border-amber-500/40 p-3 space-y-2 text-xs">
      <strong className="text-amber-300 flex items-center gap-2"><ShieldAlert size={16}/>等待确认 · {part.name} {String(part.input?.script_path || '')}</strong>
      <p>代码将以当前系统用户权限运行，可访问本机文件和网络。请检查内容，10 分钟内未确认将跳过。</p>
      <pre className="max-h-60 overflow-auto bg-slate-950 p-3 whitespace-pre-wrap break-all">{part.preview}</pre>
      <div className="flex gap-2">
        <button disabled={busy} className="border border-slate-600 rounded px-3 py-1.5" onClick={() => decide(false)}>拒绝</button>
        <button disabled={busy} className="bg-amber-300 text-slate-950 rounded px-3 py-1.5 font-semibold" onClick={() => decide(true)}>仅运行这一次</button>
        {error && <span>{error}</span>}
      </div>
    </section>
  );
}
