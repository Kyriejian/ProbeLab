import { GitBranch, Plus, X } from 'lucide-react';
import type { MessagePart } from '../types';

export type Work = {id:string; name:string; scope:string; depends_on:string[]};
export type Policy = {parallel:boolean; parallelism:number; fail_fast:boolean; task_graph?:Work[]};
export const defaultPolicy:Policy = {parallel:false,parallelism:2,fail_fast:false};

const field='border border-slate-700 bg-slate-950 rounded-lg p-2 text-slate-200 focus:border-sky-500 outline-none';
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
  return <div className="space-y-3 border-t border-slate-800 pt-3">
    <div className="flex items-center gap-3 flex-wrap">
      <label className="flex gap-2 items-center text-sky-200"><input type="checkbox" checked={master||value.parallel}
        disabled={master} className="accent-sky-400" onChange={e=>change({parallel:e.target.checked})}/>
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
        <span className="text-slate-400">就绪任务并发执行，前置失败的任务自动跳过。并行阶段禁用终端。</span>
      </div>
      {rows.map((r,i)=><div key={r.id} className="rounded-lg border border-slate-800 p-2 space-y-2">
        <div className="flex gap-2 items-center flex-wrap">
          <b className="font-mono text-sky-400">{r.id}</b>
          <input className={field+' w-28'} aria-label={r.id+' 角色'} maxLength={100} value={r.name} onChange={e=>edit(r.id,{name:e.target.value})}/>
          <input className={field+' min-w-40 flex-1'} aria-label={r.id+' 任务'} placeholder="描述本任务的目标和产出" maxLength={1600} value={r.scope} onChange={e=>edit(r.id,{scope:e.target.value})}/>
          {rows.length>1&&<button type="button" aria-label={'移除 '+r.id} onClick={()=>remove(r.id)}><X size={14}/></button>}
        </div>
        {i>0&&<div className="flex gap-3 text-slate-400 flex-wrap"><span>等待前置任务</span>
          {rows.slice(0,i).map(p=><label key={p.id} className="flex items-center gap-1"><input type="checkbox" checked={r.depends_on.includes(p.id)}
            onChange={e=>edit(r.id,{depends_on:e.target.checked?[...r.depends_on,p.id]:r.depends_on.filter(x=>x!==p.id)})}/>{p.id} {p.name}</label>)}
        </div>}
      </div>)}
      {rows.length>0&&rows.length<8&&<button className="text-sky-300 flex gap-2 items-center" type="button" onClick={add}><Plus size={14}/>增加子任务</button>}
    </>}
  </div>;
}

type Task = MessagePart & {task_id:string;round:number;depends_on:string[];scope:string;activity?:string;started?:number;
  attempt?:number;request?:number; reason?:string; files?:string[]};
const states:Record<string,string> = {waiting:'等待前置',running:'运行中',done:'完成',stopped:'已停止',skipped:'跳过',failed:'失败',interrupted:'中断',error:'错误'};
export function TaskTimeline({parts,now,round,count,graph}:{parts:MessagePart[];now:number;round:number;count:number;graph:({task_id:string}&Omit<Work,'id'>)[]}) {
  const tasks=parts.filter(p=>p.type==='parallel_task') as Task[];
  if(!graph.length)return null;
  return <div className="space-y-2 pt-2 border-t border-slate-800">
    <div className="flex gap-2 items-center text-sky-300"><GitBranch size={14}/>任务依赖 · 并发上限 {count}
      <span className="ml-auto text-slate-400">{tasks.filter(t=>t.round===round&&t.status==='done').length} / {graph.length} 完成</span>
    </div>
    {Array.from({length:round},(_,i)=>i+1).reverse().map(n=><details key={n} open={n===round}>
      <summary className="cursor-pointer text-slate-400">第 {n} 轮</summary>
      {graph.map(g=>{
        const t=tasks.find(x=>x.round===n&&x.task_id===g.task_id);
        const status=t?.status||'';
        const result:unknown=t?.result;
        const elapsed=t?.seconds??(status==='running'&&t?.started?Math.max(0,Math.floor(now/1000-t.started)):undefined);
        return <details key={g.task_id} className="mt-2 rounded-lg border border-slate-800 bg-slate-900/70 p-2">
          <summary className="cursor-pointer flex items-center gap-2 flex-wrap">
            <span className="font-mono text-teal-300">{g.task_id}</span>
            <b>{g.name}</b>
            <span className="text-slate-400">{g.depends_on.length?'依赖 '+g.depends_on.join('、'):'独立'}</span>
            <span className={'ml-auto '+(status==='done'?'text-emerald-300':status==='running'?'text-sky-300':'text-amber-300')}>
              {status==='running'?t?.activity:states[status]||'待派发'}{t?.attempt&&t.attempt>1?' · 第 '+t.attempt+' 次尝试':''}
            </span>
            {elapsed!==undefined&&<span className="text-slate-500">{elapsed} 秒</span>}
          </summary>
          <p className="text-slate-300 pt-2">{g.scope}</p>
          {t?.reason&&<p className="pt-2 text-amber-300">{t.reason}</p>}
          {typeof result==='string'&&<p className="pt-2 whitespace-pre-wrap text-slate-400">{result}</p>}
          {t?.files?.map(f=><p className="text-sky-400" key={f}>{f}</p>)}
        </details>})}
    </details>)}
  </div>;
}
