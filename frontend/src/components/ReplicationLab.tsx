import React, { useEffect, useState } from 'react';
import { FileSearch, FlaskConical, Layers, ShieldAlert, ShieldCheck, Sigma, X, Cpu, ScanSearch, ChartNetwork } from 'lucide-react';
import { api } from '../api';
import type { ReplicationCacheStatus } from '../types';

const methods=[
  {id:'example',label:'真实案例',icon:FlaskConical},
  {id:'read',label:'全文阅读',icon:FileSearch},
  {id:'pearson',label:'相关分析',icon:Sigma},
  {id:'pca',label:'主成分分析',icon:Layers},
  {id:'auto',label:'自动复现',icon:ScanSearch},
  {id:'train',label:'监督训练',icon:ChartNetwork},
  {id:'demo',label:'训练示例',icon:Cpu},
] as const;
type Method=typeof methods[number]['id'];
export type LabPlan={method:Method;paper:string;identifier:string;data:string;query:string;page:number;
  architecture:'mlp'|'resnet'|'transformer'|'imagecnn'|'textcnn'; depth:number; batch_size:number;
  region_kind:'formula'|'table';region:number[];
  media_probe:boolean;
  ocr:'auto'|'off'|'all'; device:'cpu'|'cuda'; task:'classification'|'regression'; epochs:number;label:string;
  columns:string[];group:string;target:string;cloud:boolean;sensitivity:boolean;offline_cache?:boolean};
type Props={
  files:string[]; initialURL:string; hasModel:boolean; busy:boolean; candidate?:string;
  close:()=>void; upload:(e:React.ChangeEvent<HTMLInputElement>)=>void;
  start:(plan:LabPlan,pause:boolean,associate:boolean)=>Promise<void>;
};
const field='block mt-1.5 w-full text-[14px] px-3.5 py-2.5 border border-[var(--dl-border-strong)] bg-[var(--dl-subtle)] rounded-xl text-[var(--dl-text)] outline-none focus:border-[var(--dl-accent)]';
export function ReplicationLab({files,initialURL,hasModel,busy,candidate,close,upload,start}:Props) {
  const pdfs=files.filter(f=>/\.pdf$/i.test(f));
  const tables=files.filter(f=>/\.(csv|tsv)$/i.test(f));
  const [method,setMethod]=useState<Method>(pdfs.length||initialURL?'read':'example');
  const [chosenPdf,setPdf]=useState<string|undefined>(initialURL?'':pdfs[0]);
  const [chosenData,setData]=useState(tables[0]||'');
  const [identifier,setId]=useState(initialURL);
  const [query,setQuery]=useState('');
  const [page,setPage]=useState('');
  const [region,setRegion]=useState('');
  const [regionKind,setRegionKind]=useState<LabPlan['region_kind']>('formula');
  const [columns,setColumns]=useState('');
  const [group,setGroup]=useState('');
  const [target,setTarget]=useState('');
  const [ocr,setOcr]=useState<LabPlan['ocr']>('auto');
  const [device,setDevice]=useState<LabPlan['device']>('cpu');
  const [task,setTask]=useState<LabPlan['task']>('classification');
  const [epochs,setEpochs]=useState(40);
  const [architecture,setArchitecture]=useState<LabPlan['architecture']>('mlp');
  const [depth,setDepth]=useState(2);
  const [batch,setBatch]=useState(128);
  const [label,setLabel]=useState('');
  const [sensitivity,setSensitivity]=useState(true);
  const [offlineCache,setOfflineCache]=useState(true);
  const [cacheStatus,setCacheStatus]=useState<ReplicationCacheStatus|null>(null);
  const [pause,setPause]=useState(false);
  const [cloud,setCloud]=useState(false);
  const [link,setLink]=useState(false);
  const [error,setError]=useState('');

  const [cacheError,setCacheError]=useState(false);

  useEffect(()=>{
    let active=true;
    api.getReplicationCacheStatus()
      .then(res=>{if(active){setCacheStatus(res);setCacheError(false)}})
      .catch(()=>{if(active)setCacheError(true)});
    return ()=>{active=false};
  },[]);
  const auto=method==='auto';
  const [probe,setProbe]=useState(false);
  const autoMedia=auto&&probe;
  const train=method==='train'||method==='demo';
  const vision=train&&architecture==='imagecnn';
  const sentences=train&&architecture==='textcnn';
  const media=vision||sentences;
  const datasets=autoMedia?files.filter(f=>/\.(zip|csv|tsv)$/i.test(f)):vision?files.filter(f=>/\.zip$/i.test(f)):tables;
  const model=method==='example'||method==='pca'||method==='pearson';
  const sample=method==='example'||method==='demo';
  const custom=method==='pca'||method==='pearson';
  const selected=columns.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean);
  const paper=sample?'':(chosenPdf&&pdfs.includes(chosenPdf)?chosenPdf:
    chosenPdf===''||identifier.trim()?'':pdfs[0]||'');
  const data=(custom||auto||method==='train')?(datasets.includes(chosenData)?chosenData:datasets[0]||''):'';
  useEffect(()=>{
    function key(e:KeyboardEvent){if(e.key==='Escape'&&!busy)close()}
    window.addEventListener('keydown',key);
    return ()=>window.removeEventListener('keydown',key);
  },[busy,close]);
  async function submit(){
    if(!sample&&!paper&&!identifier.trim()) return setError('请选择 PDF 或填写开放论文标识。');
    if(custom&&(!target.trim()||Number(page)<1||query.trim().length<3||!data))return setError('请选择数据表，填写原文定位词、PDF 页码和原始数值。');
    if(custom&&(method==='pearson'?selected.length!==2:selected.length<3))return setError(method==='pca'?'请填至少三个测量列。':'请填写两个数值列。');
    if(method==='train'&&vision&&!data)return setError('请上传按类别分目录的 ZIP。');
    if(method==='train'&&!vision&&(!data||!selected.length||!label.trim()||selected.includes(label.trim())))return setError('请选择数据表，填写输入列和独立的目标列。');
    if(method==='train'&&sentences&&selected.length!==1)return setError('请填写一个文本列名。');
    if(media&&epochs>30)return setError('图像和文本实验最多 30 轮。');
    if(autoMedia&&!data)return setError('请上传分类图片 ZIP 或带标签的文本表。');
    if(train&&(!Number.isInteger(epochs)||epochs<1||epochs>100))return setError('训练轮数须为 1 到 100 的整数。');
    const rect=ocr!=='off'&&(auto||method==='read')&&region.trim()?region.trim().split(/[,，\s]+/).map(Number):[];
    if(rect.length&&(!Number(page)||rect.length!==4||rect.some(x=>!Number.isFinite(x)||x<0||x>100)||Math.min(rect[2]-rect[0],rect[3]-rect[1])<0.5))
      return setError('请填写 PDF 页码和 4 个百分比坐标，右、下边界应分别大于左、上边界。');
    if(method==='example'&&offlineCache&&cacheStatus&&!cacheStatus.available)
      return setError(cacheStatus.reason);
    if(method==='example'&&offlineCache&&cloud)
      return setError('离线已验证缓存模式不连接外部云端模型，请取消勾选云端审阅。');
    setError('');
    try{await start({method,paper,data,identifier:paper||sample?'':identifier.trim(),query:sample?'':query.trim(),
      architecture:train?architecture:'mlp',depth,batch_size:batch,media_probe:autoMedia,
      region_kind:regionKind,region:rect,
      page:sample||train?0:Number(page),columns:!vision&&(custom||method==='train'||auto)?selected:[],group:method==='pearson'?group.trim():'',
      ocr:sample?'off':ocr,device:train||autoMedia?device:'cpu',epochs:autoMedia?10:train?epochs:40,task:method==='train'&&!media?task:'classification',label:method==='train'&&!vision?label.trim():'',
      target:custom?target.trim():'',sensitivity,cloud:model&&cloud&&hasModel&&!(method==='example'&&offlineCache),offline_cache:method==='example'&&offlineCache},pause,link&&!!candidate)}
    catch(e){setError(e instanceof Error?e.message:String(e))}
  }
  return <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50 dl-overlay-in" onClick={()=>{if(!busy)close()}}>
    <section role="dialog" aria-modal="true" aria-label="全文与实验复现" onClick={e=>e.stopPropagation()} className="dl-popover dl-sheet-in rounded-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto">
      <header className="flex items-center justify-between px-6 py-4 border-b" style={{ borderColor: 'var(--dl-border)' }}>
        <div><h2 className="font-semibold text-[18px]">全文与实验复现</h2>
          <p className="text-[13px] mt-0.5" style={{ color: 'var(--dl-text-secondary)' }}>逐页证据 · 本机 OCR · CPU / CUDA · 可复跑脚本</p></div>
        <button type="button" aria-label="关闭复现面板" disabled={busy} onClick={close} className="p-1.5 rounded-lg hover:bg-[var(--dl-hover)]"><X size={18}/></button>
      </header>
      <fieldset disabled={busy} className="p-6 space-y-4 text-[13.5px]">
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {methods.map(m=><button type="button" key={m.id} aria-pressed={m.id===method}
            onClick={()=>{setMethod(m.id);setError('')}} className="flex items-center gap-2 justify-center rounded-xl px-2.5 py-2.5 border" style={{
              borderColor: method===m.id ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
              backgroundColor: method===m.id ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
              color: 'var(--dl-text)',
              fontWeight: method===m.id ? 500 : 400,
            }}>
            <m.icon size={15}/>{m.label}</button>)}
        </div>
        {train&&<div className="grid grid-cols-3 gap-2" aria-label="数据类型">
          {([['mlp','表格'],['imagecnn','图像分类'],['textcnn','文本分类']] as const).map(([k,title])=>
            <button type="button" key={k} aria-pressed={k==='mlp'?!media:architecture===k}
              className="rounded-lg border p-2 transition-colors"
              style={{
                borderColor: (k==='mlp'?!media:architecture===k) ? 'var(--dl-accent)' : 'var(--dl-border-strong)',
                backgroundColor: (k==='mlp'?!media:architecture===k) ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                color: 'var(--dl-text)',
                fontWeight: (k==='mlp'?!media:architecture===k) ? 500 : 400,
              }}
              onClick={()=>{setArchitecture(k);setEpochs(k==='mlp'?40:k==='imagecnn'?10:12);setError('')}}>{title}</button>)}
        </div>}
        {sample&&media?<div className="p-4 rounded-xl border space-y-2 leading-5 dl-status-info">
          <p className="font-semibold">{vision?'UCI · 手写数字识别':'UCI · 英文评论情感分类'}</p>
          <p>{vision?'原始 8×8 灰度图 · 3,823 张训练，1,797 张独立测试。两个随机种子共用原始划分。':'Amazon、IMDb 与 Yelp 共 3,000 条标注句子。先按分词去重，每轮仅用训练语料构建词表。'}</p>
          <p style={{ color: 'var(--dl-text-muted)' }}>采用公开数据做架构验证。未对齐方法论文的全部数据和实验条件。</p>
        </div>:sample?<div className="p-4 rounded-xl border space-y-2.5 leading-5" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-semibold" style={{ color: 'var(--dl-text)' }}>The R Journal · 2022 · 企鹅测量数据 (Horst et al.)</p>
            {!train&&cacheStatus&&<span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11.5px] ${cacheStatus.available?'dl-status-ok':'dl-status-err'}`}>
              {cacheStatus.available?<ShieldCheck size={13}/>:<ShieldAlert size={13}/>}
              {cacheStatus.available?'已验 SHA-256 离线缓存就绪':cacheStatus.state==='missing'?'缓存缺失':'缓存已损坏'}
            </span>}
            {!train&&!cacheStatus&&cacheError&&<span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11.5px] dl-status-warn">缓存状态读取失败</span>}
          </div>
          {train?<p style={{ color: 'var(--dl-text-secondary)' }}>使用四列测量数据预测企鹅物种。该分类实验用于验证训练流程，属于扩展基线。</p>:<>
          <p className="text-sm" style={{ color: 'var(--dl-text-secondary)' }}>核对缺失值（19/2,752）、分组相关方向与前两主成分累计解释率（论文宣称 88.15%），并分别用 SVD 与特征值分解两路复算。</p>
          <label className="flex items-start gap-2 rounded-xl border p-2.5 cursor-pointer" style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}>
            <input type="checkbox" className="mt-0.5" checked={offlineCache} onChange={e=>{setOfflineCache(e.target.checked);if(e.target.checked)setCloud(false)}}/>
            <span className="text-[12.5px] leading-snug" style={{ color: 'var(--dl-text)' }}>
              <strong>仅离线使用已验证本机缓存（不联网）</strong>
              <span className="block text-[11.5px] mt-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                {cacheStatus?cacheStatus.reason:'仅使用通过 SHA-256 校验的本地公开固定样本；缓存缺失或损坏时明确停止，绝不悄悄联网或伪造输出。'}
              </span>
            </span>
          </label>
          </>}
          <div className="flex flex-wrap items-center gap-3 text-[12.5px]">
            <a className="inline-block hover:underline" style={{ color: 'var(--dl-accent)' }} target="_blank" rel="noreferrer" href={cacheStatus?.paper_official_url || 'https://journal.r-project.org/articles/RJ-2022-020/'}>Horst 等论文 ↗</a>
            <a className="inline-block hover:underline" style={{ color: 'var(--dl-accent)' }} target="_blank" rel="noreferrer" href={cacheStatus?.data_official_url || 'https://allisonhorst.github.io/palmerpenguins/'}>palmerpenguins 数据 ↗</a>
          </div>
        </div>:<>
          <div className="flex flex-wrap gap-3 items-center">
            <label className="cursor-pointer px-3 py-2 rounded-xl border font-medium hover:bg-[var(--dl-hover)]" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}>{auto?'上传 PDF、表格或 ZIP':vision?'上传 PDF 或 ZIP':'上传 PDF 或数据表'}
              <input type="file" multiple accept={auto?'.pdf,.csv,.tsv,.zip':vision?'.pdf,.zip':'.pdf,.csv,.tsv'} className="hidden" onChange={upload}/>
            </label>
            <span className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>文本 PDF ≤ 32 MiB、250 页 · CSV / TSV ≤ 16 MiB</span>
          </div>
          {pdfs.length>0&&<label className="block">论文 PDF
            <select value={paper} className={field} onChange={e=>setPdf(e.target.value)}>
              {pdfs.map(path=><option key={path}>{path}</option>)}
              <option value="">使用公开标识</option>
            </select></label>}
          {!paper&&<label className="block">开放全文 · R Journal、arXiv 或 Europe PMC
            <input value={identifier} onChange={e=>setId(e.target.value)} maxLength={400} className={field} placeholder="DOI、arXiv 编号或 arXiv 链接"/></label>}
          <label className="block">扫描件识别
            <select className={field} value={ocr} onChange={e=>setOcr(e.target.value as LabPlan['ocr'])}>
              <option value="auto">自动识别文字稀少页 · 中英文</option>
              <option value="all">强制识别全部页 · 最多 80 页</option>
              <option value="off">仅使用 PDF 文字层</option>
            </select></label>
          {auto&&<p className="leading-5" style={{ color: 'var(--dl-status-info)' }}>自动识别 Pearson、PCA、线性方程或预测指标。回归表可用 x1、y1 等列。核对准确率、宏平均 F1、RMSE、MSE、MAE、R² 时，提供 y_true、y_pred 两列，或按真实值、预测值的顺序填写数值列。多项指标请指定页码和短语。扫描结果需人工核实。</p>}
          {auto&&<div className="rounded-lg border p-3 space-y-2" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}>
            <label className="flex items-center gap-2"><input type="checkbox" checked={probe} onChange={e=>setProbe(e.target.checked)}/>根据论文与数据自动选择图像或文本分类实验</label>
            {probe&&<><p className="leading-5" style={{ color: 'var(--dl-text-secondary)' }}>仅对明确的卷积网络任务做迁移验证。上传按类别分目录的 ZIP 或含 text、label 两列的 CSV。每个模型训练 10 轮，两个随机种子。缺少匹配证据时只整理方案。</p>
              <label className="block">实验设备<select className={field} value={device} onChange={e=>setDevice(e.target.value as LabPlan['device'])}>
                <option value="cpu">CPU</option><option value="cuda">GPU · CUDA</option>
              </select></label></>}
          </div>}
          {(auto||method==='read')&&ocr!=='off'&&<details className="rounded-xl border p-3" style={{ borderColor: 'var(--dl-border-strong)' }}>
            <summary className="cursor-pointer font-medium" style={{ color: 'var(--dl-status-info)' }}>公式与表格 · 自动识别或指定区域</summary>
            <p className="my-2" style={{ color: 'var(--dl-text-muted)' }}>默认定位扫描页的公式和数值表。若有遗漏，填下方页码，再按页面宽高百分比指定区域，原点在左上角。</p>
            <div className="grid grid-cols-3 gap-3"><label>区域类型<select className={field} value={regionKind} onChange={e=>setRegionKind(e.target.value as LabPlan['region_kind'])}>
              <option value="formula">公式 → LaTeX</option><option value="table">数值表 → CSV</option></select></label>
              <label className="col-span-2">左、上、右、下（%）<input className={field} value={region} onChange={e=>setRegion(e.target.value)} placeholder="例如 10, 25, 85, 45"/></label></div>
          </details>}
          {!train&&<div className="grid grid-cols-3 gap-3">
            <label className="col-span-2">{custom?'原文定位词，至少 3 个字符':'关键词或原文短语（可选）'}
              <input value={query} onChange={e=>setQuery(e.target.value)} className={field} maxLength={400} placeholder="与目标数值相邻的原文"/></label>
            <label>PDF 页码{!custom&&'（可选）'}<input type="number" min={1} max={250} value={page} onChange={e=>setPage(e.target.value)} className={field}/></label>
          </div>}
          {(custom||auto||train)&&<>
            <label className="block">{autoMedia?'分类图片 ZIP 或文本表':vision?'图片 ZIP · 每个类别一个目录，如 cat/001.png · 最多 16 MiB':'输入数据表'}
              <select className={field} value={data} onChange={e=>setData(e.target.value)}>
                {!datasets.length&&<option value="">{vision?'请先上传 ZIP':'请先上传 CSV 或 TSV'}</option>}{datasets.map(path=><option key={path}>{path}</option>)}
              </select></label>
            {!vision&&!autoMedia&&<div className="grid grid-cols-3 gap-3">
              <label className={auto?'col-span-3':'col-span-2'}>{sentences?'文本列名（如 text）':train?'数值特征列名，用逗号分开':'数值列名，用逗号分开'}
                <input className={field} value={columns} onChange={e=>setColumns(e.target.value)} placeholder={auto?'留空自动选取数值列':method==='pca'?'至少三列，自动标准化':'例如 height, weight'}/></label>
              {train&&<label>目标列<input className={field} value={label} onChange={e=>setLabel(e.target.value)} placeholder="例如 species"/></label>}
              {custom&&<label>{method==='pca'?'PC1 + PC2（%）':'Pearson r'}<input className={field} value={target} onChange={e=>setTarget(e.target.value)} placeholder="保留原文精度"/></label>}
            </div>}
            {method==='pearson'&&<label className="block">分组列（可选）<input className={field} value={group} onChange={e=>setGroup(e.target.value)}/></label>}
          </>}
          <p className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>识别后请对照原图核实数字和公式。只核对所选指标。</p>
        </>}
        {train&&<div className="rounded-xl border p-4 space-y-3" style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-subtle)' }}>
          <div className="grid grid-cols-3 gap-3">
            <label>训练设备<select className={field} value={device} onChange={e=>setDevice(e.target.value as LabPlan['device'])}>
              <option value="cpu">CPU</option><option value="cuda">GPU · CUDA</option>
            </select></label>
            <label>任务<select className={field} disabled={sample||media} value={sample||media?'classification':task} onChange={e=>setTask(e.target.value as LabPlan['task'])}>
              <option value="classification">分类</option><option value="regression">回归</option>
            </select></label>
            <label>每模型训练轮数<input type="number" value={epochs} min={1} max={100} className={field} onChange={e=>setEpochs(+e.target.value)}/></label>
          </div>
          <div className="grid sm:grid-cols-4 gap-3">
            {media?<p className="sm:col-span-3 self-center" style={{ color: 'var(--dl-status-info)' }}>{vision?'残差卷积网络 · 两个卷积残差块':'TextCNN · 词嵌入与 2、3、4 词元窗口'}</p>:<label className="sm:col-span-2">网络架构<select className={field} value={architecture} onChange={e=>setArchitecture(e.target.value as LabPlan['architecture'])}>
              <option value="mlp">单隐层 MLP</option><option value="transformer">表格 Transformer · 4 头注意力</option>
              <option value="resnet">表格残差网络 · ResNet</option>
            </select></label>}
            {architecture!=='mlp'&&<>
              {!media&&<label>残差块数<select className={field} value={depth} onChange={e=>setDepth(+e.target.value)}>{[2,3,4].map(n=><option key={n}>{n}</option>)}</select></label>}
              <label>批大小<select className={field} value={batch} onChange={e=>setBatch(+e.target.value)}>{[32,64,128,256].map(n=><option key={n}>{n}</option>)}</select></label>
            </>}
          </div>
          <p className="leading-5" style={{ color: 'var(--dl-text-muted)' }}>{media?'与线性基线同划分 · 1 至 30 轮 · 导出逐样本预测和混淆矩阵。':'与线性模型使用相同的两组留出样本 · 最多 5 万行。'}{media||sample||task==='classification'?'报告准确率和宏平均 F1。':'报告 RMSE 和 MAE。'}{architecture!=='mlp'?'保存权重并用 CPU 复核预测。':'导出权重和标准化参数。'}</p>
        </div>}
        <div className="space-y-2.5 border-t pt-3" style={{ borderColor: 'var(--dl-border)' }}>
          {model&&<label className="flex items-center gap-2"><input type="checkbox" checked={sensitivity} onChange={e=>setSensitivity(e.target.checked)}/>比较不同缺失值处理策略</label>}
          <label className="flex items-center gap-2"><input type="checkbox" checked={pause} onChange={e=>setPause(e.target.checked)}/>制定计划后暂停，先查看原文位置</label>
          {model&&<label className="flex items-center gap-2"><input type="checkbox" disabled={!hasModel} checked={hasModel&&cloud} onChange={e=>setCloud(e.target.checked)}/>额外请求云端审阅一次，仅发送汇总数字和方法名，限流时保留本机结论</label>}
          {candidate&&<label className="flex gap-2"><input type="checkbox" checked={link} onChange={e=>setLink(e.target.checked)}/>将本次任务关联到候选并生成后续问题　{candidate}</label>}
        </div>
        {error&&<div role="alert" style={{ color: 'var(--dl-status-err)' }}>{error}</div>}
        <div className="flex items-center justify-end gap-3 pt-2"><button type="button" onClick={close} className="rounded-xl border px-4 py-2 text-[14px]" style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}>取消</button>
          <button type="button" className="rounded-xl py-2 px-5 text-[14px] font-medium disabled:opacity-40" style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }} onClick={submit}>{busy?'处理中…':train?'开始训练':model||auto?'开始复现':'建立全文索引'}</button></div>
      </fieldset>
    </section>
  </div>;
}
