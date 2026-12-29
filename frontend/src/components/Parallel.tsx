import { GitBranch, Plus, X } from 'lucide-react';
import type { MessagePart } from '../types';

export type Work = {id:string; name:string; scope:string; depends_on:string[]};
export type Policy = {parallel:boolean; parallelism:number; fail_fast:boolean; task_graph?:Work[]};
export const defaultPolicy:Policy = {parallel:false,parallelism:2,fail_fast:false};

const field='border border-[var(--dl-border-strong)] bg-[var(--dl-subtle)] rounded-lg p-2 text-[var(--dl-text)] focus:border-[var(--dl-accent)] outline-none';
const preset:Work[]=[
  {id:'T1',name:'证据核对',scope:'读取现有材料，核实原始观测与数据来源。',depends_on:[]},
  {id:'T2',name:'独立分析',scope:'独立计算或查找关键指标，标明方法与局限。',depends_on:[]},
  {id:'T3',name:'交叉验证',scope:'对照上游证据和分析结果，列出一致与冲突之处。',depends_on:['T1','T2']},
];
export function Scheduling({value,change,master}:{value:Policy;change:(v:Partial<Policy>)=>void;master:boolean}){
  const rows=value.task_graph || [];
  const edit=(id:string,delta:Partial<Work>)=>change({task_graph:rows.map(t=>t.id===id?{...t,...delta}:t)});
  function add(){
    let n=1;
    while(rows.some(t=>t.id==='T'+n)) n++;
    change({task_graph:[...rows,{id:'T'+n,name:'任务 '+n,scope:'',depends_on:[]}]});
  }
  function remove(id:string){
    change({task_graph:rows.filter(r=>r.id!==id).map(r=>({...r,depends_on:r.depends_on.filter(k=>k!==id)}))});
  }
  return <div className="space-y-3 border-t pt-3" style={{ borderColor: 'var(--dl-border)' }}>
    <div className="flex items-center gap-3 flex-wrap">
      <label className="flex gap-2 items-center font-medium" style={{ color: 'var(--dl-text)' }}><input type="checkbox" checked={master||value.parallel}
        disabled={master} style={{ accentColor: 'var(--dl-accent)' }} onChange={e=>change({parallel:e.target.checked})}/>
        多智能体并行调度</label>
      {(master||value.parallel)&&<>
        <label>同时运行 <select className={field} value={value.parallelism} onChange={e=>change({parallelism:+e.target.value})}>
          {[1,2,3,4].map(n=><option key={n} value={n}>{n} 个任务</option>)}</select></label>
        <label className="flex gap-1.5"><input type="checkbox" checked={value.fail_fast} onChange={e=>change({fail_fast:e.target.checked})}/>失败时停止全部分支</label>
      </>}
    </div>
    {(master||value.parallel)&&<>
      <div className="flex gap-3 flex-wrap items-center">
        <label>任务依赖 <select className={field} value={rows.length?'custom':'auto'}
          onChange={e=>change({task_graph:e.target.value==='custom'?preset:undefined})}>
          <option value="auto">由模型规划</option><option value="custom">手动编排</option>
        </select></label>
        <span style={{ color: 'var(--dl-text-muted)' }}>就绪任务并发执行，前置失败的任务自动跳过。并行阶段禁用终端。</span>
      </div>
      {rows.map((r,i)=><div key={r.id} className="rounded-lg border p-2 space-y-2" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
        <div className="flex gap-2 items-center flex-wrap">
          <b className="font-mono" style={{ color: 'var(--dl-accent)' }}>{r.id}</b>
          <input className={field+' w-28'} aria-label={r.id+' 角色'} maxLength={100} value={r.name} onChange={e=>edit(r.id,{name:e.target.value})}/>
          <input className={field+' min-w-40 flex-1'} aria-label={r.id+' 任务'} placeholder="描述本任务的目标和产出" maxLength={1600} value={r.scope} onChange={e=>edit(r.id,{scope:e.target.value})}/>
          {rows.length>1&&<button type="button" aria-label={'移除 '+r.id} onClick={()=>remove(r.id)}><X size={14}/></button>}
        </div>
        {i>0&&<div className="flex gap-3 flex-wrap" style={{ color: 'var(--dl-text-muted)' }}><span>等待前置任务</span>
          {rows.slice(0,i).map(p=><label key={p.id} className="flex items-center gap-1"><input type="checkbox" checked={r.depends_on.includes(p.id)}
            onChange={e=>edit(r.id,{depends_on:e.target.checked?[...r.depends_on,p.id]:r.depends_on.filter(x=>x!==p.id)})}/>{p.id} {p.name}</label>)}
        </div>}
      </div>)}
      {rows.length>0&&rows.length<8&&<button className="flex gap-1.5 items-center hover:underline" style={{ color: 'var(--dl-status-info)' }} type="button" onClick={add}><Plus size={14}/>增加子任务</button>}
    </>}
  </div>;
}

type Task = MessagePart & {task_id:string;round:number;depends_on:string[];scope:string;activity?:string;started?:number;
  attempt?:number;request?:number; reason?:string; files?:string[]};
const states:Record<string,string> = {waiting:'等待前置',running:'运行中',done:'完成',stopped:'已停止',skipped:'跳过',failed:'失败',interrupted:'中断',error:'错误'};
export function TaskTimeline({parts,now,round,count,graph}:{parts:MessagePart[];now:number;round:number;count:number;graph:({task_id:string}&Omit<Work,'id'>)[]}) {
  const tasks=parts.filter(p=>p.type==='parallel_task') as Task[];
  if(!graph.length)return null;
  return <div className="space-y-2 pt-2 border-t" style={{ borderColor: 'var(--dl-border)' }}>
    <div className="flex gap-2 items-center font-medium" style={{ color: 'var(--dl-status-info)' }}><GitBranch size={14}/>任务依赖 · 并发上限 {count}
      <span className="ml-auto font-normal" style={{ color: 'var(--dl-text-muted)' }}>{tasks.filter(t=>t.round===round&&t.status==='done').length} / {graph.length} 完成</span>
    </div>
    {Array.from({length:round},(_,i)=>i+1).reverse().map(n=><details key={n} open={n===round}>
      <summary className="cursor-pointer" style={{ color: 'var(--dl-text-muted)' }}>第 {n} 轮</summary>
      {graph.map(g=>{
        const t=tasks.find(x=>x.round===n&&x.task_id===g.task_id);
        const status=t?.status||'';
        const result:unknown=t?.result;
        const elapsed=t?.seconds??(status==='running'&&t?.started?Math.max(0,Math.floor(now/1000-t.started)):undefined);
        return <details key={g.task_id} className="mt-2 rounded-lg border p-2" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}>
          <summary className="cursor-pointer flex items-center gap-2 flex-wrap">
            <span className="font-mono font-medium" style={{ color: 'var(--dl-accent)' }}>{g.task_id}</span>
            <b>{g.name}</b>
            <span style={{ color: 'var(--dl-text-muted)' }}>{g.depends_on.length?'依赖 '+g.depends_on.join('、'):'独立'}</span>
            <span className="ml-auto font-medium" style={{ color: status==='done' ? 'var(--dl-status-ok)' : status==='running' ? 'var(--dl-status-info)' : 'var(--dl-status-warn)' }}>
              {status==='running'?t?.activity:states[status]||'待派发'}{t?.attempt&&t.attempt>1?' · 第 '+t.attempt+' 次尝试':''}
            </span>
            {elapsed!==undefined&&<span style={{ color: 'var(--dl-text-muted)' }}>{elapsed} 秒</span>}
          </summary>
          <p className="pt-2" style={{ color: 'var(--dl-text-secondary)' }}>{g.scope}</p>
          {t?.reason&&<p className="pt-2" style={{ color: 'var(--dl-status-warn)' }}>{t.reason}</p>}
          {typeof result==='string'&&<p className="pt-2 whitespace-pre-wrap" style={{ color: 'var(--dl-text-muted)' }}>{result}</p>}
          {t?.files?.map(f=><p key={f} style={{ color: 'var(--dl-status-info)' }}>{f}</p>)}
        </details>})}
    </details>)}
  </div>;
}
