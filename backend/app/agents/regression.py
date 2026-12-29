"""Bind printed linear equations to compatible tables without running paper-supplied code."""
import asyncio
import csv
import html
import io
import json
from pathlib import Path
import re

from ..config import read_bundled_agent_script
from . import fulltext, parallel, pair_regression as stats
from .research import artifact_events,checkpoint

EQUATION=re.compile(
    r"(?i)(?:equation of (?:the )?(?:linear )?regression line|regression equation|linear fit|(?:线性)?回归方程)"
    r"\s*[:：为]?\s*[yŷ]\s*=\s*([+\-−]?\d{1,9}(?:\.\d{1,8})?)\s*([+\-−])\s*(\d{1,9}(?:\.\d{1,8})?)\s*[*×·]?\s*x(?![\w²^])")


def claims(pages):
    result=[]
    for page in pages:
        for match in EQUATION.finditer(page["text"]):
            if re.match(r"\s*[+\-−*/]",page["text"][match.end():]):
                continue
            result.append(dict(page=page["page"],phrase=match[0],intercept=match[1].replace("−","-"),
                               slope=("-" if match[2]!="+" else "")+match[3],ocr=page.get("source")=="ocr"))
            if len(result)>=20:
                return result
    return result


def bind(req,report,raw):
    if not raw or report["claims"]:
        return None
    choices=[c for c in report.get("equations",[]) if (not req.page or c["page"]==req.page)
             and req.query.strip().casefold() in c["phrase"].casefold()]
    if len(choices)!=1:
        return None
    delim="\t" if req.data.lower().endswith(".tsv") else ","
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=delim,strict=True)
    names=[n.strip() for n in next(reader,[])]
    if not names or len(names)>256 or len(set(n.casefold() for n in names))!=len(names):
        return None
    if req.columns:
        if len(req.columns)%2 or set(req.columns)-set(names):
            return None
        pairs=[req.columns[i:i+2] for i in range(0,len(req.columns),2)]
    else:
        by_axis={"x":{},"y":{}}
        for name in names:
            hit=re.fullmatch(r"([xy])[_-]?(\d{0,3})",name.casefold())
            if hit:
                axis,key=hit.groups()
                if key in by_axis[axis]:
                    return None
                by_axis[axis][key]=name
        xs,ys=by_axis["x"],by_axis["y"]
        if not xs or xs.keys()!=ys.keys() or len(xs)>16:
            return None
        pairs=[[xs[k],ys[k]] for k in sorted(xs,key=lambda k:int(k or -1))]
    return dict(claim=choices[0],pairs=pairs,delimiter=delim,data_sha256=fulltext.checksum(raw))


def graph(phase):
    first=phase==1
    a,b,c=("A","B","C") if first else ("D","E","F")
    return parallel.validate([
        dict(id=a,name="中心化回归" if first else "逐行剔除",scope="计算各组的统计量"),
        dict(id=b,name="独立回归" if first else "杠杆值复核",scope="采用第二种实现交叉检查"),
        dict(id=c,name="核对原文方程" if first else "检查不稳定样本",scope="检查两路结果是否一致",depends_on=[a,b])])


def scatter(raw,plan,results,audit):
    groups=stats.samples(raw,plan)
    h=70+((len(groups)+1)//2)*288
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{h}" viewBox="0 0 920 {h}">',
         '<rect width="100%" height="100%" fill="#f4f7fa"/>',
         '<g font-family="Segoe UI, Arial, sans-serif" fill="#142e48">',
         '<text x="26" y="38" font-size="23" font-weight="600">Paired measurements and least-squares fits</text>']
    xall=[x for g in groups for _,x,_ in g]
    yall=[y for g in groups for _,_,y in g]
    lo,hi=min(xall),max(xall)
    bottom,top=min(yall),max(yall)
    for i,(g,r,d) in enumerate(zip(groups,results,audit)):
        px,py=20+(i%2)*450,58+(i//2)*288
        title=html.escape(" / ".join(k[:12] for k in plan["pairs"][i]))
        out.append(f'<g transform="translate({px} {py})"><rect rx="10" width="430" height="270" fill="white"/>')
        out.append(f'<text x="18" y="27" font-size="17" font-weight="600">{title}</text><text x="324" y="27" font-size="14">R² {r["r2"]:.4f}</text>')
        def X(x): return 70+328*(x-lo)/(hi-lo)
        def Y(y): return 218-164*(y-bottom)/(top-bottom)
        out.append(f'<clipPath id="p{i}"><rect x="52" y="40" width="365" height="194"/></clipPath>')
        for j in range(5):
            x,y=lo+(hi-lo)*j/4,bottom+(top-bottom)*j/4
            out.append(f'<path d="M52 {Y(y)}h362" stroke="#dbe5ec"/><text x="46" y="{Y(y)+4}" text-anchor="end" font-size="12">{y:.3g}</text><text x="{X(x)}" y="251" text-anchor="middle" font-size="12">{x:.3g}</text>')
        out.append(f'<g clip-path="url(#p{i})"><path d="M{X(lo)} {Y(r["intercept"]+r["slope"]*lo)} L{X(hi)} {Y(r["intercept"]+r["slope"]*hi)}" stroke="#3078ac" stroke-width="2"/>')
        for n,x,y in g[::max(1,(len(g)+999)//1000)]:
            color="#ce592e" if n in d["singular"] or n==d["most_influential"] else "#138376"
            out.append(f'<circle cx="{X(x)}" cy="{Y(y)}" r="4.7" fill="{color}" opacity=".88"/>')
        out.append('</g></g>')
    return ''.join(out+['</g></svg>'])


async def work(state,executor):
    from .replication import record,save
    p=state.progress
    doc=p["document"]
    raw=fulltext.load_input(executor,doc["data"],16*1024*1024)
    plan=p["equation_plan"]
    second=p["round"]==2
    key="deletion" if second else "fit"
    p["graph"]=graph(p["round"])
    part=p.setdefault("regression_runs",{}).setdefault(key,{})
    async def run(prefix,message,tools):
        task=next(x for x in parallel.task_parts(state,p["round"]) if x["prefix"]==prefix)
        name=task["task_id"]
        if name in ("C","F"):
            verdict=stats.review(part["primary"],part["check"],plan,second)
            part.update(verdict)
            return "两路结果一致。" if verdict["agree"] else "两路结果存在差异，请检查原始数据。"
        independent=name in ("B","E")
        values=await asyncio.to_thread(stats.calculate,raw,plan,second,independent)
        part["check" if independent else "primary"]=values
        checkpoint(state)
        return f"已计算 {len(values)} 组。原始输入 [E2]"
    summary=await parallel.dispatch(state,executor,run)
    before=len(executor.created_artifacts)
    folder=doc["folder"]
    outputs={}
    if second:
        svg=await asyncio.to_thread(scatter,raw,plan,p["regression_runs"]["fit"]["primary"],part["primary"])
        outputs["regression.svg"]=svg.encode()
    else:
        outputs.update({"data.csv":raw,"regression.py":read_bundled_agent_script("pair_regression.py", getattr(stats, "__file__", None)),
                        "experiment.json":json.dumps(plan,ensure_ascii=False,indent=2).encode()})
    outputs[key+".json"]=json.dumps(part,ensure_ascii=False,indent=2,allow_nan=False).encode()
    for path,data in outputs.items():
        ref=save(executor,folder,path,data)
        p.setdefault("regression_hashes",{})[ref]=fulltext.checksum(data)
    record(state,executor,"regression_"+key,folder+"/"+key+".json",summary)
    artifact_events(state,executor.created_artifacts[before:])
    return summary


async def step(state,executor):
    p=state.progress
    for name,sha in p.get("regression_hashes",{}).items():
        if fulltext.checksum(fulltext.load_input(executor,name))!=sha:
            raise ValueError("回归数据或结果文件已变化，须重新运行。")
    if p["phase"]=="work":
        return await work(state,executor)
    runs=p["regression_runs"]
    if p["round"]==1:
        return "已完成双路回归 [E1] [E2] [E3]。\nVERDICT: REVISE\nNEXT: 逐一剔除观测验证斜率是否依赖个别样本。"
    fit=runs["fit"]
    consistent=p["document"]["anchored"] and fit["agree"] and runs["deletion"]["agree"] and all(fit["matches"])
    critical=[str(i) for i,r in enumerate(runs["deletion"]["primary"],1) if r["singular"]]
    suggestion="复核第 "+"、".join(critical)+" 组的关键样本，删去后斜率不可估。" if critical else "对照独立样本评估斜率稳定性。"
    if p["equation_plan"]["claim"]["ocr"]:
        suggestion="对照扫描图核实回归方程的符号和精度。"+suggestion
    return "回归与删点诊断 [E1] [E2] [E3] [E4]。\nVERDICT: "+("PASS" if consistent else "BLOCKED")+"\nNEXT: "+suggestion


def report(p):
    runs=p["regression_runs"]
    plan=p["equation_plan"]
    src=plan["claim"]
    output=["## 多组线性回归与删点诊断 [E1] [E2] [E3] [E4]",
        f"PDF 第 {src['page']} 页的候选方程为 y = {src['intercept']} + ({src['slope']})x。按原文的小数位分别比较截距、斜率。",
        "采用中心化公式和标准库分别计算。依次删去每条记录，比较剩余样本的回归斜率，另用杠杆值公式复核。"]
    if src["ocr"]:
        output.append("方程由 OCR 识别，待对照扫描图确认。计算通过只代表与识别值相符。")
    output+=["","| 列对 | n | 截距 | 斜率 | Pearson r | R² | 可估的删点斜率范围 | 匹配 |",
             "|---|---:|---:|---:|---:|---:|---:|---|"]
    messages=[]
    for i,(pair,r,d) in enumerate(zip(plan["pairs"],runs["fit"]["primary"],runs["deletion"]["primary"])):
        name=html.escape(" / ".join(pair)).replace("|","\\|").replace("\n"," ")
        mark="相符" if runs["fit"]["matches"][i] else "差异"
        output.append(f"| {name} | {r['n']} | {r['intercept']:.5f} | {r['slope']:.6f} | {r['r']:.6f} | {r['r2']:.6f} | {d['minimum']:.5f} 至 {d['maximum']:.5f} | {mark} |")
        if d["singular"]:
            messages.append(f"- 第 {i+1} 组剔除数据行 {d['singular']} 后，斜率不可估。")
        if d["max_change"]>1e-10:
            messages.append(f"- 第 {i+1} 组删去第 {d['most_influential']} 条记录时，斜率变化最大，绝对变化 {d['max_change']:.5f}。")
    output+=["",*messages,"","行号不含标题行。regression.svg 用橙色标出影响最大的点和删除后斜率不可估的点，每组最多显示 1000 个点。",
             "运行 \x60python regression.py experiment.json data.csv\x60 可用 Python 标准库复跑。"]
    return "\n".join(output)
