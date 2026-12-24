"""Export untrusted OCR as inert values and compare to provided columns without imputation."""
import csv
import io
import json
import re
from . import lab_workers


async def recognize(results,region=None):
    formulas=[]
    for row in sorted(results,key=lambda r:r["page"]!=(region or {}).get("page")):
        for f in row.get("layout",{}).get("formulas",[]):
            png=f.pop("png",None)
            if png and len(formulas)<12:
                formulas.append((f,png))
            else:
                f["status"]="limit"
    if not formulas:
        return
    outputs=[]
    if lab_workers.installed("math"):
        try:
            outputs=await lab_workers.execute("math",{},json.dumps([b for _,b in formulas]).encode(),180)
        except (OSError, ValueError):
            pass
    for i,(f,_) in enumerate(formulas):
        result=outputs[i] if i<len(outputs) else {}
        f["latex"]=result.get("latex","")
        readings=f["readings"]=result.get("readings",[])
        f["structure"]=list(dict.fromkeys(re.findall(r"\\(?:frac|sqrt|sum|int|prod|begin|lim|hat|bar)\b|[_^]",f["latex"])))
        f["balanced"]=balanced(f["latex"])
        f["consistent_views"]=len(readings)==2 and re.sub(r"\\?\s","",readings[0])==re.sub(r"\\?\s","",readings[1])
        clean=lambda s:re.sub(r"[{}\\\s]","",s).replace("−","-")
        f["status"]=("unavailable" if not f["latex"] else "region" if not f["text"] else
                     "same" if clean(f["latex"])==clean(f["text"]) else "disagree")
        if f["latex"] and (not f["balanced"] or (len(readings)==2 and not f["consistent_views"])):
            f["status"]="disagree"


def balanced(text):
    level=0
    for ch in re.sub(r"\\[{}]","",text):
        level+=int(ch=="{")-int(ch=="}")
        if level<0:
            return False
    return bool(text) and level==0 and len(text)<1024


def crosscheck(grid,raw,filename):
    if not raw or len(grid)<3:
        return []
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter="\t" if filename.lower().endswith(".tsv") else ",")
    header=next(reader,[])
    if not 1<=len(header)<=256:
        return []
    rows=[next(reader,[]) for _ in grid]
    if next(reader,None) is not None or any(len(r)!=len(header) for r in rows):
        return []
    checks=[]
    for i,col in enumerate(zip(*grid),1):
        candidates=[]
        for j,name in enumerate(header):
            try:
                delta=[k for k,(v,r) in enumerate(zip(col,rows),1) if not v or float(v)!=float(r[j])]
            except ValueError:
                continue
            if len(delta)<=len(rows)*.25:
                candidates.append({"name":name[:100],"mismatches":delta})
        if candidates:
            best=min(len(c["mismatches"]) for c in candidates)
            checks.append(dict(column=i,candidates=[c for c in candidates if len(c["mismatches"])==best][:8]))
    return checks


def preview(pages):
    """Keep event and checkpoint payloads bounded even for long scanned papers."""
    tables=[]
    formulas=[]
    for page in pages:
        layout=page.get("ocr",{}).get("layout",{})
        for t in layout.get("tables",[]):
            if len(tables)<3:
                tables.append(dict(page=page["page"],csv=t["csv"],rows=len(t["cells"]),cols=len(t["cells"][0]),
                    cells=[[c["value"][:24] if c else "" for c in row[:12]] for row in t["cells"][:15]]))
        for f in layout.get("formulas",[]):
            if len(formulas)<12:
                formulas.append(dict(page=page["page"],text=f["text"],latex=f.get("latex","")[:512],status=f.get("status"),
                    alternative=next((s[:512] for s in f.get("readings",[]) if s!=f.get("latex")),""),
                    balanced=f.get("balanced"),consistent=f.get("consistent_views")))
    return dict(tables=tables,formulas=formulas)


def export(pages,raw,filename,save):
    detail=[]
    notes=[]
    for page in pages:
        row=page.get("ocr",{})
        n=page["page"]
        if row.get("layout_error"):
            notes.append(f"第 {n} 页版面解析失败，保留文字层。")
        layout=row.get("layout",{})
        if not layout.get("formulas") and not layout.get("tables"):
            continue
        detail.append({"page":n,**layout})
        for i,t in enumerate(layout.get("tables",[]),1):
            name=f"table-p{n}-{i}.csv"
            grid=[[c["value"] if c else "" for c in r] for r in t["cells"]]
            buf=io.StringIO()
            writer=csv.writer(buf)
            writer.writerow([f"c{j+1}" for j in range(len(grid[0]))])
            # Keep formula-like OCR strings inert in spreadsheets.
            def safe(value):
                if value.lstrip().startswith(("=","+","-","@")) and not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?%?",value):
                    return "'"+value
                return value
            writer.writerows([safe(value) for value in line] for line in grid)
            save(name,buf.getvalue().encode())
            t["csv"]=name
            check=t["comparison"]=crosscheck(grid,raw,filename)
            blanks=sum(r.count("") for r in grid)
            note=f"第 {n} 页 {name} · {len(grid)} 行 × {len(grid[0])} 列，{blanks} 个空位。"
            if t.get("kind")=="ruled":
                note+=f"检测到 {len(t['spans'])} 处合并区域，CSV 使用左上角单元格保存值。"
            rescued=sum(bool(c and c.get("votes")) for line in t["cells"] for c in line)
            if rescued:
                note+=f"其中 {rescued} 个数值由多次局部识别取得，需核实。"
            if check:
                diffs=[f"c{c['column']} 第 {k} 行" for c in check for k in c["candidates"][0]["mismatches"]]
                note+=f"与所附数据按行比较，{len(check)} 列有候选对应列。"
                if diffs:
                    note+="请核对 "+ "、".join(diffs[:8])+"。"
            notes.append(note)
        for f in layout.get("formulas",[]):
            status={"same":"两路文本一致","disagree":"两路读数有差异","unavailable":"公式模型未返回结果",
                    "region":"指定区域","limit":"超出公式识别预算"}.get(f.get("status"),"未验证")
            notes.append(f"第 {n} 页公式 · {status}。")
    if detail:
        save("layout.json",json.dumps(detail,ensure_ascii=False,indent=2).encode())
    if not notes:
        return ""
    return "\n\n".join(["## 扫描版面核对",*notes[:24],
        "公式候选、表格与图像坐标见 layout.json。单元格坐标相对于表格裁剪框。识别结果需人工核实，未自动填补或替换原始数据。"
        if detail else "请核实扫描页。"])
