import {useEffect,useState} from 'react';
import {Clock3, RefreshCw, X} from 'lucide-react';
import {api} from '../api';
import type { DayTestStatus as DayTest, WatchScheduleConfig as Config, WatchStatus as Watch } from '../types';
const names={local:'本地研究模板',literature:'监测文献',model:'模型探索'};
const labels:Record<string,string>={running:'运行中', completed:'已通过', partial:'部分交付', error:'执行异常', paused:'已暂停',
  interrupted:'已中断', stopped:'已停止', removed:'记录已移除', needs_api_key:'待配置模型'};
const timestamp=(value:number)=>value?new Date(value*1000).toLocaleString('zh-CN',{hour12:false}):'—';
const control='border rounded-lg px-2.5 py-2 bg-[var(--dl-subtle)] border-[var(--dl-border-strong)] text-[var(--dl-text)] focus:border-[var(--dl-accent)] outline-none';
const button=control+' hover:border-[var(--dl-accent)] disabled:opacity-40';

export default function BackgroundWatch({project,hasModel,go,refreshTree,externalOpen,onExternalClose,hideTrigger}:{
  project:string;hasModel:boolean;go:(cid:string)=>void;refreshTree:()=>void;
  externalOpen?:boolean;onExternalClose?:()=>void;hideTrigger?:boolean;
}){
  const [innerOpen,setInnerOpen]=useState(false);
  const open = Boolean(externalOpen || innerOpen);
  const closeModal = () => {
    setInnerOpen(false);
    onExternalClose?.();
  };
  const [status,setStatus]=useState<Watch>();
  const [draft,setDraft]=useState<Config>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [dayTest,setDayTest]=useState<DayTest|null>(null);
  useEffect(()=>{
    if(!open)return;
    let live=true;
    const read=()=>api.dayTest().then(r=>{if(live)setDayTest(r.test)}).catch(()=>{if(live)setDayTest(null)});
    void read();
    const id=setInterval(read,30000);
    return ()=>{live=false;clearInterval(id)};
  },[open]);
  const enabled=status?.config.enabled;
  useEffect(()=>{
    let closed=false;
    let ticket=0;
    const load=async()=>{
      const seq=++ticket;
      try{
        const next=await api.watch(project);
        if(!closed && ticket===seq){
          setStatus(next);
          setDraft(old=>old||next.config);
        if(!draft)setError('');
        }
      }catch(e){if(!closed)setError(String(e));}
    };
    if (!busy) void load();
    const interval=window.setInterval(()=>{if(!busy&&!document.hidden)void load()},open?8000:60000);
    return ()=>{closed=true;window.clearInterval(interval)};
  },[project,open,busy]);
  const update=(fields:Partial<Config>)=>{if(draft)setDraft({...draft,...fields});setNotice('');setError('')};
  async function submit(action:'enable'|'disable'|'refresh'){
    if(!status||!draft||busy)return;
    setBusy(true);setError('');setNotice('');
    try{
      const cfg=action==='disable'?{...status.config,enabled:false}:{...draft,enabled:true};
      const next=await api.watch(project,action==='refresh'?'refresh':'save',action==='refresh'?undefined:cfg);
      setStatus(next);setDraft(next.config);
      if(action==='refresh'){
        refreshTree();
        setNotice(next.history[0]?.error||'本轮新增 '+(next.history[0]?.added||0)+' 个候选，已自动去重。');
      } else setNotice(next.config.enabled?'计划已保存。下次刷新 '+timestamp(next.next_at):'后台探索已关闭。');
    } catch(e){setError(String(e));}finally{setBusy(false)}
  }
  const dirty=!!status&&!!draft&&JSON.stringify({...draft,enabled:status.config.enabled})!==JSON.stringify(status.config);
  const cost=draft?(draft.mode==='model'?1:0)+(draft.autostart&&!draft.compact_doi&&!draft.auto_fulltext?draft.calls:0):0;
  return <div className="text-sm">
    {!hideTrigger && (
      <button type="button" onClick={()=>{setInnerOpen(true);setNotice('');setDraft(status?.config)}}
        className="dl-card w-full rounded-xl px-3.5 py-2.5 flex items-center gap-2.5 text-left hover:border-[var(--dl-border-strong)] transition">
        <Clock3 size={15} style={{ color: enabled ? 'var(--dl-accent)' : 'var(--dl-text-muted)' }}/>
        <span className="font-medium">定时任务与持续探索</span>
        <span className="text-xs" style={{ color: 'var(--dl-text-secondary)' }}>{enabled?status?.active_cid?'研究中':status?.busy?'正在刷新':'已启用':'未启用'}</span>
        {enabled&&status&&<span className="hidden sm:inline text-xs" style={{ color: 'var(--dl-text-muted)' }}>下次 {timestamp(status.next_at)} · 今日 {status.runs}/{status.config.daily}</span>}
        <span className="ml-auto text-xs font-medium" style={{ color: 'var(--dl-accent)' }}>配置计划</span>
      </button>
    )}
    {open&&<div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 dl-overlay-in" onClick={closeModal}>
      <section role="dialog" aria-modal="true" aria-label="定时任务与后台持续探索" onClick={e=>e.stopPropagation()} className="dl-popover dl-sheet-in rounded-2xl w-full max-w-2xl max-h-[88vh] overflow-y-auto p-6 space-y-4 text-sm">
        <header className="flex items-center gap-2.5"><Clock3 style={{ color: 'var(--dl-accent)' }} size={19}/>
          <h2 className="text-[17px] font-semibold" style={{ color: 'var(--dl-text)' }}>定时任务 · 后台持续探索</h2><button className="ml-auto p-1 rounded-lg hover:bg-[var(--dl-hover)]" aria-label="关闭计划设置" onClick={closeModal}><X size={18}/></button></header>
        <p style={{ color: 'var(--dl-text-secondary)' }} className="leading-6">按当前项目定时运行。关闭页面后本机服务仍会按时刷新文献或候选课题；关机期间自动暂停。</p>
        {status?.wake&&<p role="status" className="text-xs leading-5 rounded-lg border px-3 py-2 dl-status-warn">
          {timestamp(status.wake.utc)} · {status.wake.kind==='sleep'?'系统已唤醒，休眠约 '+Math.round(status.wake.suspended)+' 秒':'调度检查间隔 '+Math.round(status.wake.interval)+' 秒，原因未确认'}。
          {status.wake.checked?'已检查到期计划。':'正在核对此次间隔内的到期计划。'}同一项目不重复补跑错过的周期。
        </p>}
        {dayTest&&dayTest.status!=='stopped'&&<section aria-label="独立测试状态" className="rounded-xl border p-3 space-y-2" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}>
          <div className="flex flex-wrap gap-2"><b>24 小时独立测试</b>
            <span style={{ color: ['stale','failed'].includes(dayTest.status) ? 'var(--dl-status-warn)' : 'var(--dl-status-ok)' }}>
              {({running:'运行中',stale:'心跳已中断',failed:'未通过',passed:'已通过'})[dayTest.status]}</span>
            <span className="ml-auto tabular-nums">{Math.floor(dayTest.elapsed/3600)} 小时 {Math.floor(dayTest.elapsed/60)%60} 分 · {dayTest.cycles}/25 次刷新</span></div>
          <progress aria-label="测试进度" className="block h-1.5 w-full" style={{ accentColor: 'var(--dl-accent)' }} max={86400} value={Math.min(dayTest.elapsed,86400)}/>
          <p>在线 {dayTest.online} · 本地恢复 {dayTest.offline} · 异常 {dayTest.errors} · 有效重采样 {dayTest.audit}</p>
          <p style={{ color: 'var(--dl-text-muted)' }}>上次心跳 {timestamp(dayTest.updated)} · 最长间隔 {Math.round(dayTest.max_gap)} 秒</p>
          {dayTest.status==='running'&&<p style={{ color: 'var(--dl-text-muted)' }}>最早验收时间 {timestamp(dayTest.earliest_end)}。关闭网页不影响测试，睡眠会中断心跳。</p>}
          <p style={{ color: 'var(--dl-text-muted)' }}>此项只展示隔离测试结果，下方设置仅控制当前项目。</p>
        </section>}
        {draft && status && <>
          <fieldset disabled={busy} className="space-y-4">
            <div className="flex gap-3 flex-wrap">
              <label>探索方式 <select className={control} value={draft.mode}
                  onChange={e=>update({mode:e.target.value as Config['mode'],autostart:false,parallel:false,compact_doi:false,auto_fulltext:false,audit_next:false,recover:false})}>
                <option value="local">本地研究模板</option><option value="literature">监测文献</option><option value="model">模型探索</option></select></label>
              <label>间隔 <select className={control} value={draft.minutes} onChange={e=>update({minutes:+e.target.value})}>
                {[15,30,60,180,360,720,1440,4320,10080].map(m=><option key={m} value={m}>{m<60?m+' 分钟':m<1440?m/60+' 小时':m/1440+' 天'}</option>)}</select></label>
              <label>每日上限 <input type="number" className={control+' w-16'} value={draft.daily} min={1} max={24}
                onChange={e=>update({daily:Math.max(1,Math.min(24,Math.floor(+e.target.value)))})}/></label>
            </div>
            {draft.mode==='literature'?<label className="block space-y-2">
              <span>只向下方勾选的数据库发送公开查询。每次最多新增 3 个候选。</span>
              <input className={control+' w-full'} value={draft.query} maxLength={300} placeholder="例如，time series forecasting uncertainty"
                onChange={e=>update({query:e.target.value})}/></label>:
              <p style={{ color: 'var(--dl-text-muted)' }}>{draft.mode==='model'?'每次将已保存的研究背景发送给全局模型，不附加会话文件。':'从保存的研究主题生成候选，已有同名任务会跳过，不调用模型。'}请先在研究探索空间保存背景。</p>}
            {draft.mode!=='local'&&<div className="space-y-3">
              <div className="flex gap-3 flex-wrap">文献源 {['OpenAlex','arXiv','PubMed','Crossref'].map(s=>
                <label key={s} className="flex gap-1 items-center"><input type="checkbox" checked={draft.sources.includes(s)}
                  onChange={e=>update({sources:e.target.checked?[...draft.sources,s]:draft.sources.filter(x=>x!==s)})}/>{s}</label>)}</div>
              {draft.mode==='literature'&&status.local_doi&&<label className="flex gap-2 items-start leading-5" style={{ color: 'var(--dl-status-ok)' }}>
                <input type="checkbox" className="mt-1" checked={draft.compact_doi}
                  onChange={e=>update({compact_doi:e.target.checked,auto_fulltext:false,audit_next:false,parallel:false,recover:false,autostart:false,
                    sources:e.target.checked?[...new Set([...draft.sources,'Crossref'])]:draft.sources})}/>
                本机 Qwen 核验 DOI 题录 · 按题名和作者匹配，再核对八个字段。需要联网查询 Crossref，无云端模型请求。无 DOI 时只保留候选。
              </label>}
              {draft.mode==='literature'&&draft.auto_fulltext!==undefined&&<label className="flex gap-2 leading-5" style={{ color: 'var(--dl-status-info)' }}>
                <input type="checkbox" checked={draft.auto_fulltext} onChange={e=>update({auto_fulltext:e.target.checked,audit_next:false,
                  compact_doi:false,autostart:false,parallel:false,recover:false})}/>
                每次分析一篇新全文 · 下载开放 PDF，本机 OCR，提取实验方案。匹配内置案例时下载固定数据并复算，无云端调用。
              </label>}
              {draft.auto_fulltext&&draft.audit_next!==undefined&&<label className="flex gap-2 pl-5 leading-5" style={{ color: 'var(--dl-status-info)' }}>
                <input type="checkbox" checked={draft.audit_next} onChange={e=>update({audit_next:e.target.checked})}/>
                下次刷新复核上轮结果 · 对通过的 PCA 或 Pearson 实验在本机按行重采样 200 次，检查指标稳定性。仅适用于独立样本。
              </label>}
              <label className="flex gap-2" style={{ color: 'var(--dl-status-warn)' }}><input type="checkbox" checked={draft.autostart} disabled={!hasModel&&!draft.compact_doi&&!draft.auto_fulltext}
                onChange={e=>update({autostart:e.target.checked,recover:false})}/>授权每次自动执行首个新候选，允许检索所选数据库</label>
              {draft.autostart&&!draft.compact_doi&&!draft.auto_fulltext&&<div className="flex items-center gap-4 flex-wrap">
                <label>单任务调用上限 <input type="number" className={control+' w-16'} min={5} max={40} value={draft.calls}
                  onChange={e=>update({calls:Math.min(40,Math.max(5,Math.floor(+e.target.value)))})}/></label>
                {status.resume_at!==undefined&&<label>请求间隔 <select className={control} value={draft.min_interval||0}
                  onChange={e=>update({min_interval:+e.target.value})}>
                  {[0,5,15,30,65,90,120,180,300].map(n=><option key={n} value={n}>{n?n+' 秒':'自动退避'}</option>)}
                </select></label>}
                <label className="flex gap-1"><input type="checkbox" checked={draft.parallel} onChange={e=>update({parallel:e.target.checked,recover:false})}/>双路并行</label>
                {status.resume_at!==undefined&&!draft.parallel&&<label className="flex gap-1"><input type="checkbox" checked={draft.recover}
                  onChange={e=>update({recover:e.target.checked})}/>限流冷却后自动恢复一次，沿用原调用上限</label>}
              </div>}
            </div>}
            <div className="border rounded-xl p-3 leading-5 dl-status-info">
              {draft.autostart?'仅用公开文献工具，禁止终端、读取已有工作区文件和自动装载技能。':'新增候选等待审批，不自动开始研究。'}
              {draft.autostart&&!draft.compact_doi&&!draft.auto_fulltext&&status.resume_at!==undefined&&<p>频繁收到 429 时可先选 65 秒。服务商要求更久时会继续等待。</p>}
              {' '}每天新计划最多 {cost*draft.daily} 次云端模型请求。手动刷新也计入上限，每天按 UTC 重置。连续 3 次刷新失败将暂停。
              {draft.compact_doi&&(!draft.autostart||!draft.sources.includes('Crossref'))&&<p style={{ color: 'var(--dl-status-warn)' }}>本机核验需勾选 Crossref 和授权自动执行。</p>}
              {!!cost&&!hasModel&&<p style={{ color: 'var(--dl-status-warn)' }}>请先配置全局模型。</p>}
            </div>
          </fieldset>
          <div className="flex items-center flex-wrap gap-2">
            <button disabled={busy||!!cost&&!hasModel||!!status.busy||!!draft.auto_fulltext&&!draft.autostart||draft.compact_doi&&(!draft.autostart||!draft.sources.includes('Crossref'))} className="rounded-lg px-4 py-2 font-medium disabled:opacity-40" style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }} onClick={()=>submit('enable')}>
              {enabled?'保存计划':'启用计划'}</button>
            {enabled&&<>
              <button className={button+' flex gap-1 items-center'} disabled={busy||dirty||status.busy||!!status.active_cid||!!status.resume_at||status.runs>=status.config.daily} onClick={()=>submit('refresh')}><RefreshCw size={13}/>立即刷新</button>
              <button className={button+' ml-auto'} style={{ color: 'var(--dl-status-err)' }} disabled={busy} onClick={()=>submit('disable')}>关闭并停止后台任务</button></>}
          </div>
          <p style={{ color: 'var(--dl-text-muted)' }}>今日刷新 {status.runs} / {status.config.daily}　下次 {timestamp(status.next_at)}　连续失败 {status.failures} 次</p>
          {!!status.resume_at&&<p style={{ color: 'var(--dl-status-warn)' }}>限流后预计于 {timestamp(status.resume_at)} 恢复。重新保存或关闭计划会取消自动恢复。</p>}
          {status.history.length>0&&<div className="space-y-2 border-t pt-3" style={{ borderColor: 'var(--dl-border)' }}>
            <strong>最近刷新</strong>
            {status.history.map(item=><div key={item.time} className="flex gap-3 flex-wrap" style={{ color: 'var(--dl-text-muted)' }}>
              <span>{timestamp(item.time)}</span><span>{names[item.mode]}</span>
              <span style={{ color: item.error ? 'var(--dl-status-warn)' : 'var(--dl-status-ok)' }}>{item.error||'新增 '+item.added+' 项'}</span>
              {item.status&&<span>{labels[item.status]||item.status}</span>}
              {item.notice&&<span>{item.notice}</span>}
              {!!item.resumed_at&&<span>恢复时间 {timestamp(item.resumed_at)}</span>}
              {item.cid&&item.status!=='removed'&&<button className="ml-auto font-medium hover:underline" style={{ color: 'var(--dl-accent)' }} onClick={()=>{closeModal();go(item.cid)}}>查看任务</button>}
            </div>)}
          </div>}
        </>}
        {busy&&<p role="status">处理中…</p>}
        {notice&&<p role="status" style={{ color: 'var(--dl-status-ok)' }}>{notice}</p>}
        {error&&<p role="alert" style={{ color: 'var(--dl-status-err)' }}>{error}</p>}
      </section>
    </div>}
  </div>;
}
