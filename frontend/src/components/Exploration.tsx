import { useEffect, useState, type ChangeEvent } from 'react';
import { AlertTriangle, ArrowRight, ChevronLeft, ChevronRight, GitFork, Orbit, Plus, RefreshCw, Upload, X } from 'lucide-react';
import { api } from '../api';
import { EmptyState } from './ui';
import type { ExplorationBranch, ExplorationChangePayload, ExplorationProfile, ExplorationSpace } from '../types';
import BackgroundWatch from './BackgroundWatch';

type Profile = ExplorationProfile;
export type Branch = ExplorationBranch;
type Space = ExplorationSpace;
type View = 'queue' | 'tree' | '背景' | '记录';
const base = 'rounded-lg border border-[var(--dl-border-strong)] bg-[var(--dl-subtle)] px-3 py-1.5 text-[var(--dl-text)] hover:bg-[var(--dl-hover)] disabled:opacity-40 transition-colors';
const primary = 'rounded-lg bg-[var(--dl-accent)] text-[var(--dl-accent-fg)] font-medium px-3 py-1.5 hover:opacity-90 disabled:opacity-40 transition-opacity';
const field = 'block w-full rounded-lg bg-[var(--dl-subtle)] border border-[var(--dl-border-strong)] text-[var(--dl-text)] p-2.5 outline-none focus:border-[var(--dl-accent)]';
const statusLabel: Record<string,string> = { completed:'已交付', partial:'部分交付', running:'研究中', paused:'暂停', error:'异常', stopped:'已停止', interrupted:'已中断' };
const label = (node:Branch) => node.run ? statusLabel[node.run.status] || '已发起' : node.dismissed ? '已搁置' : '待审批';
const MODEL_REQUIRED_TEXT = '当前操作需要可用的对话模型，未生成本地替代候选。请先在设置中配置模型后重试。';
function isModelRelatedError(err: unknown) {
  const text = err instanceof Error ? err.message : String(err || '');
  return /requires_model|model_error|请先配置模型|配置模型|api[\s_-]?key|密钥|对话模型|模型接口|模型返回/i.test(text);
}

function Tree({ nodes, select, selected }: {nodes: Branch[]; select:(id:string)=>void; selected:string}) {
  type Point = { id:string; x:number; y:number; node?:Branch };
  const points: Point[] = [], edges: [Point,Point][] = [];
  let row = 0;
  function visit(node?:Branch, depth=0):Point {
    const id = node?.id || '';
    const children = nodes.filter(n=>n.parent === id).map(n=>visit(n,depth+1));
    const y = children.length ? (children[0].y + children[children.length-1].y)/2 : 42+row++*76;
    const point = {id, x: 14+depth*235, y, node};
    points.push(point);
    children.forEach(c=>edges.push([point,c]));
    return point;
  }
  visit();
  return <div className="overflow-auto max-h-[46vh] rounded-xl border" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}>
    <div className="relative" style={{width: Math.max(...points.map(p=>p.x))+214, height: row*76+10}}>
      <svg className="absolute inset-0 w-full h-full pointer-events-none" aria-hidden="true">
        {edges.map(([a,b])=><path key={b.id} d={`M ${a.x+196} ${a.y} C ${a.x+222} ${a.y}, ${b.x-25} ${b.y}, ${b.x} ${b.y}`}
          stroke="var(--dl-border-strong)" strokeWidth="1.5" fill="none"/>)}
      </svg>
      {points.map(({id,node,x,y})=><button key={id} onClick={()=>select(id)} style={{
        left: x,
        top: y - 28,
        width: 196,
        backgroundColor: id === selected ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
        borderColor: id === selected ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
        color: 'var(--dl-text)',
      }}
        className="absolute h-14 border text-left rounded-lg px-3 transition-colors">
        <span className="block truncate font-semibold">{node?.title || '研究背景'}</span>
        <span className="block text-[11.5px] mt-1" style={{ color: 'var(--dl-text-secondary)' }}>{node ? label(node) : '根节点 · 编辑背景'}</span>
      </button>)}
    </div>
  </div>;
}

export function Exploration({ project, cid, files, attach, choose, openConversation, hasModel, model, disabled, active, scheduling, onOpenSettings }: {
  scheduling:boolean;
  project:string; cid?:string; files:string[]; attach:(e:ChangeEvent<HTMLInputElement>)=>void;
  choose:(branch:Branch, revision:number)=>void; openConversation:(cid:string)=>void;
  hasModel:boolean; model:string; disabled:boolean; active?:string;
  onOpenSettings?:() => void;
}) {
  const [space,setSpace] = useState<Space>();
  const [profile,setProfile] = useState<Profile>({topics:[],links:[],notes:''});
  const [view,setView] = useState<View>('queue');
  const [open,setOpen] = useState(false);
  const [selected,setSelected] = useState('');
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [modelNotice,setModelNotice] = useState('');
  const [topics,setTopics] = useState('');
  const [links,setLinks] = useState('');
  // Local template branches (origin "grow") from earlier versions are never rendered.
  const nodes = (space?.nodes || []).filter(n=>n.origin!=='grow');
  const pending = nodes.filter(n=>!n.dismissed && !n.run);
  const launched=nodes.filter(n=>n.run).reverse();
  const refs=new Set([...(space?.profile.links||[]),...nodes.map(n=>n.reference).filter(Boolean)]);
  const [filter,setFilter]=useState('all');
  const node = nodes.find(n=>n.id===selected) || pending[0] || nodes.at(-1);
  const index = node ? pending.indexOf(node) : -1;
  async function change(action?: ExplorationChangePayload['action'], id='') {
    if(busy) return;
    setBusy(true);
    setError('');
    try {
      const values = {...profile,topics:topics.split(/[,，、;；\n]/).map(s=>s.trim()).filter(Boolean),
        links:links.split('\n').map(s=>s.trim()).filter(Boolean)};
      if(action && (values.topics.length>30 || values.links.length>5)) throw Error('最多 30 个主题和 5 个链接。');
      if(action==='model' && files.length>6) throw Error('生成候选时最多选取 6 份附件。');
      const result = await api.exploration(project, action ? {
        action, node_id:id, revision:space?.revision||0, profile:values, cid:cid||'', model,
        files:action==='model' ? files:[],
      } : undefined);
      // Honest state: never render local template candidates when the backend asks for a model.
      if(result.requires_model || result.model_error) {
        setModelNotice(result.model_error || MODEL_REQUIRED_TEXT);
        return;
      }
      if(action==='model' && result.nodes.length>nodes.length && result.nodes.slice(nodes.length).every(n=>n.origin==='grow')) {
        setModelNotice(MODEL_REQUIRED_TEXT);
        return;
      }
      setModelNotice('');
      setSpace(result);
      setProfile(result.profile);
      setTopics(result.profile.topics.join('，'));
      setLinks(result.profile.links.join('\n'));
      const next = action==='model' ? result.nodes[nodes.length] :
        [...result.nodes].reverse().find(n=>n.origin==='review'&&!n.run&&!n.dismissed) ||
        result.nodes.find(n=>!n.run && !n.dismissed) || result.nodes.at(-1);
      setSelected(next?.id || '');
      setView(next ? 'queue' : '背景');
    } catch(e) {
      const text = e instanceof Error ? e.message : String(e);
      if(action==='model' && isModelRelatedError(e)) { setModelNotice(MODEL_REQUIRED_TEXT); }
      else { setError(String(e)); }
    } finally {setBusy(false);}
  }
  useEffect(()=>{ void change(); },[project]);
  useEffect(()=>{
    if(!open||view!=='记录')return;
    let disposed=false,waiting=false;
    const fetchStatus=async()=>{
      if(waiting||document.hidden)return;
      waiting=true;
      try{
        const fresh=await api.exploration(project);
        if(!disposed){
          if(fresh.requires_model || fresh.model_error) setModelNotice(fresh.model_error || MODEL_REQUIRED_TEXT);
          setSpace(fresh);
        }
      }catch(err){if(!disposed)setError(String(err));}
      finally{waiting=false;}
    };
    const timer=window.setInterval(fetchStatus,12000);
    return ()=>{disposed=true;window.clearInterval(timer);};
  },[project,open,view]);
  const activeNotice = modelNotice || (space?.requires_model ? space.model_error || MODEL_REQUIRED_TEXT : '') || (!hasModel ? MODEL_REQUIRED_TEXT : '');
  const generate = (parent='') => <div className="space-y-2">
    <div className="flex gap-2 flex-wrap">
      <button className={primary} disabled={busy||disabled||!hasModel} title={hasModel?'使用当前模型生成':'请先配置模型'}
        onClick={()=>change('model',parent)}>{parent?'模型扩展分支':'模型生成候选'}</button>
    </div>
    <p className="leading-5 text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>模型生成将发送研究背景、所选附件摘录及父任务概要，单独调用一次；需要先在设置中配置可用的对话模型。候选需审批后再发送执行。</p>
  </div>;
  return <div className="text-sm">
    <button disabled={disabled} className="dl-card flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left hover:border-[var(--dl-border-strong)] transition"
      onClick={()=>{setOpen(true);if(!space||space.nodes.length)void change();}}>
      <Orbit size={18} style={{ color: 'var(--dl-accent)' }}/>
      <strong style={{ color: 'var(--dl-text)' }}>研究探索空间</strong>
      <span className="hidden sm:inline text-[13px]" style={{ color: 'var(--dl-text-secondary)' }}>{active?'候选已填入，请核对后发送':activeNotice ? '需要先配置对话模型' : nodes.length ? pending.length+' 个待审批 · '+nodes.length+' 个分支':'设置研究背景，发现候选任务'}</span>
      <span className="ml-auto text-[13px] font-medium" style={{ color: 'var(--dl-accent)' }}>{activeNotice?'查看提示':nodes.length?'查看探索树':'开始探索'}</span><ArrowRight size={14} style={{ color: 'var(--dl-accent)' }}/>
    </button>
    {scheduling && <div className="mt-2.5"><BackgroundWatch project={project} hasModel={hasModel} go={openConversation} refreshTree={()=>change()}/></div>}
    {open && <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4 dl-overlay-in" onClick={()=>setOpen(false)}>
      <section role="dialog" aria-modal="true" aria-label="研究探索空间" onClick={e=>e.stopPropagation()} className="dl-popover dl-sheet-in w-full max-w-4xl max-h-[88vh] overflow-y-auto rounded-xl p-5 space-y-4 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <GitFork style={{ color: 'var(--dl-accent)' }} size={19}/><strong className="text-base" style={{ color: 'var(--dl-text)' }}>研究探索空间</strong>
          <span style={{ color: 'var(--dl-text-muted)' }}>{nodes.length+1} 个节点 · {nodes.length} 条连接 · {refs.size} 个来源 · {launched.reduce((a,n)=>a+(n.run?.evidence_count||0),0)} 条工具证据</span>
          <button aria-label="刷新探索树" className="ml-auto p-1 rounded-md hover:bg-[var(--dl-hover)]" disabled={busy} onClick={()=>change()}><RefreshCw size={15}/></button>
          <button aria-label="关闭探索空间" className="p-1 rounded-md hover:bg-[var(--dl-hover)]" onClick={()=>setOpen(false)}><X size={18}/></button>
        </div>
        {activeNotice && <div data-testid="exploration-requires-model" role="status" className="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] dl-status-warn">
          <span className="flex items-start gap-2"><AlertTriangle size={15} className="mt-0.5 shrink-0"/><span>{activeNotice}</span></span>
          {onOpenSettings && <button className={base} onClick={()=>{setOpen(false);onOpenSettings();}}>前往设置配置模型</button>}
        </div>}
        <div className="flex items-center gap-2 flex-wrap">
          {(['queue','tree','记录','背景'] as View[]).map(v=><button key={v} className={view===v?primary:base} onClick={()=>setView(v)}>
            {v==='背景'?'研究背景':v==='记录'?'任务记录':v==='queue'?'待审批队列':'探索树'}</button>)}
          <span className="ml-auto" style={{ color: 'var(--dl-text-muted)' }}>{pending.length} 待审批 · {nodes.filter(n=>n.run).length} 已发起</span>
        </div>
        {view==='记录'?<div className="space-y-3">
          <div className="flex flex-wrap gap-2 items-center">
            <select aria-label="筛选任务状态" className={base} value={filter} onChange={e=>setFilter(e.target.value)}>
              <option value="all">全部任务</option>
              {Object.entries(statusLabel).map(([k,v])=><option key={k} value={k}>{v} · {launched.filter(n=>n.run?.status===k).length}</option>)}
            </select>
            <span style={{ color: 'var(--dl-text-muted)' }}>每 12 秒更新 · 关闭面板后停止刷新记录</span>
          </div>
          {!launched.some(n=>filter==='all'||n.run?.status===filter)&&<EmptyState compact title="暂无符合条件的任务" />}
          {launched.filter(n=>filter==='all'||n.run?.status===filter).map(n=>
            <article key={n.id} className="p-3 rounded-lg space-y-1.5" style={{ backgroundColor: 'var(--dl-wash-bg)' }}>
              <div className="flex items-center gap-3"><span className="font-medium" style={{ color: 'var(--dl-status-ok)' }}>{label(n)}</span>
                <strong className="flex-1 truncate" style={{ color: 'var(--dl-text)' }}>{n.title}</strong>
                <button className="hover:underline" style={{ color: 'var(--dl-status-info)' }} onClick={()=>{setSelected(n.id);setView('tree')}}>树中定位</button>
                <button className={base} onClick={()=>{setOpen(false);openConversation(n.run!.cid)}}>打开记录</button></div>
              <div className="break-all" style={{ color: 'var(--dl-text-muted)' }}>第 {n.run?.rounds||1} 轮 · {n.run?.evidence_count||0} 条工具证据　{n.reference}</div>
            </article>)}
        </div>:view==='背景' ? <fieldset className="space-y-4" disabled={busy}>
          <label className="block space-y-2"><span>研究主题 · 最多 30 个，用逗号分隔</span>
            <input className={field} value={topics} onChange={e=>setTopics(e.target.value)} placeholder="如，时序预测，开放数据，误差分析"/></label>
          <label className="block space-y-2"><span>想法、目标与研究限制 · {profile.notes.length} / 4000</span>
            <textarea className={field} rows={4} maxLength={4000} value={profile.notes} onChange={e=>setProfile({...profile,notes:e.target.value})} placeholder="希望解决的问题、现有材料和可用资源"/></label>
          <label className="block space-y-2"><span>公开学术主页与项目链接 · 每行一个，最多 5 个，不自动访问</span>
            <textarea className={field} rows={2} value={links} onChange={e=>setLinks(e.target.value)} placeholder="Google Scholar、GitHub、实验室主页等"/></label>
          <div className="flex gap-2 items-center flex-wrap">
            <label className={base+' flex gap-1 items-center cursor-pointer'}><Upload size={14}/>添加会话附件
              <input type="file" hidden multiple onChange={attach} disabled={disabled} accept=".pdf,.docx,.md,.txt,.csv,.tsv"/></label>
            <span style={{ color: 'var(--dl-text-muted)' }}>本次最多 6 份，每份 16 MiB。{files.join('、')}</span>
          </div>
          <label className="flex items-center gap-2"><input type="checkbox" style={{ accentColor: 'var(--dl-accent)' }}
            checked={profile.auto_followup!==false} onChange={e=>setProfile({...profile,auto_followup:e.target.checked})}/>
            交付后根据复核意见生成一个待审批分支，不自动执行或额外调用模型</label>
          <div className="flex gap-3 items-start"><button className={base+' shrink-0'} onClick={()=>change('save')}>保存背景</button>{generate()}</div>
        </fieldset> : <>
          {view==='tree' && <Tree nodes={nodes} selected={node?.id||''} select={id=>id?setSelected(id):setView('背景')}/>}
          {node && <article className="rounded-lg p-4 space-y-3" style={{ backgroundColor: 'var(--dl-wash-bg)' }} key={node.id}>
            <div className="flex items-center gap-2 font-medium" style={{ color: 'var(--dl-status-info)' }}>
              {label(node)} · {node.origin.startsWith('watch_')?'后台探索':node.origin==='model'?'模型建议':node.origin==='review'?'上轮复核建议':'候选建议'}
              {index>=0 && <div className="ml-auto flex items-center gap-2" style={{ color: 'var(--dl-text-secondary)' }}>
                <button aria-label="上一个候选" disabled={index<=0} className="disabled:opacity-30" onClick={()=>setSelected(pending[index-1].id)}><ChevronLeft size={16}/></button>
                {index+1} / {pending.length}
                <button aria-label="下一个候选" disabled={index===pending.length-1} className="disabled:opacity-30" onClick={()=>setSelected(pending[index+1].id)}><ChevronRight size={16}/></button>
              </div>}
            </div>
            <h3 className="text-base font-semibold" style={{ color: 'var(--dl-text)' }}>{node.title}</h3>
            <p className="text-sm leading-6 whitespace-pre-wrap" style={{ color: 'var(--dl-text-secondary)' }}>{node.task}</p>
            <p style={{ color: 'var(--dl-text-muted)' }}>验收标准　{node.criteria}</p>
            {node.files.length>0 && <p style={{ color: 'var(--dl-status-warn)' }}>关联材料　{node.files.join('、')}。执行前请确认当前会话中已附上相应文件。</p>}
            {node.run && <p className="max-h-28 overflow-auto whitespace-pre-wrap" style={{ color: 'var(--dl-text-muted)' }}>{node.run.summary}</p>}
            <div className="flex gap-2">
              {node.run ? <button className={primary} onClick={()=>{setOpen(false);openConversation(node.run!.cid)}}>打开研究记录</button> :
                <><button className={base} disabled={busy} onClick={()=>change(node.dismissed?'restore':'dismiss',node.id)}>{node.dismissed?'恢复候选':'暂时搁置'}</button>
                  {!node.dismissed && <button className={primary} disabled={busy||disabled} onClick={()=>{choose(node,space!.revision);setOpen(false)}}>采用并编辑</button>}</>}
            </div>
          </article>}
          {!node && <EmptyState compact title="还没有候选任务" description="请先设置研究背景后生成候选。" />}
          {node && generate(node.id)}
          <button className="flex items-center gap-1 hover:underline" style={{ color: 'var(--dl-status-info)' }} onClick={()=>setView('背景')}><Plus size={14}/>从研究背景生成新分支</button>
        </>}
        {busy && <p role="status" style={{ color: 'var(--dl-status-info)' }}>正在更新探索空间…</p>}
        {error && <p role="alert" style={{ color: 'var(--dl-status-err)' }}>{error}</p>}
      </section>
    </div>}
  </div>;
}
