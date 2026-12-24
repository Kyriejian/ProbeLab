"""Conservative, evidence-linked extraction. A mention alone cannot start a job."""
from __future__ import annotations

import csv
import io
import re
from . import replicate_stats

SECTIONS={
    "method":r"\b(?:methods?|methodology|experimental setup|materials and methods|implementation details|model architecture)\b|研究方法|实验方法|实验设计",
    "data":r"\b(?:dataset[s]?|data availability|training data|data collection|participants|sample size)\b|样本量|数据集|实验数据",
    "metrics":r"\b(?:accuracy|precision|recall|F1(?:[- ]score)?|RMSE|MSE|MAE|AUC|R[²2]|R[- ]squared|Pearson|PCA|principal component[s]?|variance explained)\b|准确率|相关系数|主成分|均方误差|均方根误差|平均绝对误差|宏平均F1",
    "results":r"\b(?:results?|evaluation|ablation study|sensitivity analysis|discussion)\b|主要结果|实验结果|消融实验",
    "parameters":r"\b(?:learning rate|epochs?|batch size|optimizer|random seed|train[- ]test split)\b|学习率|批大小|随机种子",
    "resources":r"(?:https?://)?(?:github\.com|zenodo\.org|doi\.org|huggingface\.co)/[A-Za-z0-9_./-]+",
}
NAMES={"method":"方法","data":"数据","metrics":"指标","results":"结果","parameters":"训练参数","resources":"代码或数据线索"}
PEARSON=r"(?i)(?:Pearson(?:'s|’s)?(?:\s+correlation(?:\s+coefficient)?)?|皮尔[逊森]相关系数)[^.!?;\n。]{0,65}?(?:\br\s*)?(?:=|:|为)\s*([+\-−]?(?:0|1)\.\d{1,8})(?![\d%])"
PCA=r"(?i)(?:first two (?:principal components|PCs)|PC1\s*(?:and|\+)\s*PC2|前两(?:个|项)主成分)[^.!?;\n。]{0,60}?(?:explain(?:ed|s)?|account(?:ed|s)? for|累计解释率(?:为)?|解释了)\s+(\d{1,3}\.\d{1,8})\s*%"


PREDICTION=r"(?i)(?<![\w-])(RMSE|MAE|MSE|accuracy|macro[- ]F1|R[²2]|均方根误差|平均绝对误差|准确率|宏平均F1)(?![a-zA-Z])\s*(?:was|is|of|=|:|：|为|达到)\s*([+\-−]?\d{1,9}(?:\.\d{1,8})?)(\s*%)?(?![\d%]|\.\d|[eE][+-]?\d)"
METRIC={"准确率":"accuracy","均方根误差":"rmse","平均绝对误差":"mae","r²":"r2","宏平均f1":"macro_f1"}


def prediction_claims(page):
    for m in re.finditer(PREDICTION,page["text"]):
        name=m[1].lower().replace(" ","_").replace("-","_")
        method=METRIC.get(name,name)
        target=m[2].replace("−","-").lstrip("+")
        if m[3]:
            if method not in {"accuracy","macro_f1"}:
                continue
            method+="_pct"
        limit=100 if m[3] else 1
        if ((method not in {"mae","mse","rmse"} and float(target)>limit)
                or (method!="r2" and float(target)<0)):
            continue
        yield dict(method=method,page=page["page"],target=target,query=m[0][:m.start(2)-m.start()].strip(),
                   phrase=m[0],ocr=page.get("source")=="ocr")


def inspect(pages):
    sections={}
    claims=[]
    for page in pages:
        text=page["text"]
        for key,pattern in SECTIONS.items():
            if len(sections.get(key,[]))>=4:
                continue
            hit=re.search(pattern,text,re.I)
            if hit:
                sections.setdefault(key,[]).append(dict(page=page["page"],term=hit[0][:110],
                    context=text[max(0,hit.start()-50):hit.start()+200]))
        for method,pattern in (("pearson",PEARSON),("pca",PCA)):
            for hit in re.finditer(pattern,text):
                if len(claims)>=20:
                    break
                target=hit[1].replace("−","-").lstrip("+")
                if not ((-1<=float(target)<=1) if method=="pearson" else (0<=float(target)<=100)):
                    continue
                claims.append(dict(method=method,page=page["page"],target=target,query=hit[0].split(hit[1])[0].strip()[:48],
                                   phrase=hit[0],ocr=page.get("source")=="ocr"))
    evaluations=[]
    for page in pages:
        for claim in prediction_claims(page):
            if len(evaluations)>=100:
                break
            evaluations.append(claim)
    return dict(sections=sections,claims=claims,evaluations=evaluations,missing=[NAMES[k] for k in SECTIONS if k not in sections],
                decision="先核对数据来源、样本筛选、指标定义及表头。文中提及的代码链接仅作线索。")


def numeric_columns(raw,delimiter):
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=delimiter,strict=True)
    names=[n.strip() for n in next(reader,[])]
    if not names or len(names)>256 or any(not n or len(n)>100 for n in names) or len(names)!=len(set(names)):
        raise ValueError("表头无效或重名。")
    skip={i for i,n in enumerate(names) if re.fullmatch(r"(?:id|index|row|rownames|row_id|编号|序号|unnamed: 0)",n,re.I)}
    seen=set()
    for n,row in enumerate(reader,1):
        if not row:
            continue
        if len(row)!=len(names) or n*len(names)>1000000:
            raise ValueError("表格列数或数据规模不符。")
        for i,t in enumerate(row):
            if i in skip or t.strip().casefold() in replicate_stats.MISSING:
                continue
            try:
                float(t)
                seen.add(i)
            except ValueError:
                skip.add(i)
    return [col for i,col in enumerate(names) if i in seen-skip]


def resolve(req,report,raw):
    candidates=[c for c in report["claims"] if not req.page or c["page"]==req.page]
    if req.query.strip():
        candidates=[c for c in candidates if req.query.strip().casefold() in c["phrase"].casefold()]
    predictions=[c for c in report.get("evaluations",[]) if (not req.page or req.page==c["page"])
                 and req.query.strip().casefold() in c["phrase"].casefold()]
    if predictions and raw:
        delimiter="\t" if req.data.lower().endswith(".tsv") else ","
        numeric=numeric_columns(raw,delimiter)
        lookup={k.casefold():k for k in numeric}
        pairs=[[lookup[a],lookup[b]] for a,b in (("y_true","y_pred"),("actual","predicted"),("真实值","预测值"))
               if a in lookup and b in lookup]
        cols=req.columns or (pairs[0] if len(pairs)==1 else [])
        if not candidates and len(predictions)==1 and not predictions[0]["ocr"] and len(cols)==2 and set(cols)<=set(numeric):
            c=predictions[0]
            report["decision"]="核对已有逐样本预测，按真实值、预测值的顺序复算指标。未重训原论文模型。"
            return req.model_copy(update={**{k:c[k] for k in ("method","target","query","page")},"columns":cols})
        if not candidates or pairs:
            report["decision"]="请用页码和短语选择唯一非扫描指标，并提供真实值、预测值两列。"
            return req.model_copy(update=dict(method="read",data="",cloud=False))
    if raw and len(candidates)==1:
        claim=candidates[0]
        columns=req.columns or numeric_columns(raw,"\t" if req.data.lower().endswith(".tsv") else ",")
        ok=(len(columns)==2 if claim["method"]=="pearson" else 3<=len(columns)<=32)
        if ok and not claim["ocr"]:
            report["decision"]="唯一可匹配的原文数值，按"+("已选列" if req.columns else "自动筛选的数值列")+"复算。需复核样本和变量对应关系。"
            return req.model_copy(update={**{k:claim[k] for k in ("method","target","query","page")},"columns":columns})
        report["decision"]="扫描数值需人工确认，或候选列数不符。请在相应统计面板指定原文和数据列。"
    elif not raw:
        report["decision"]="缺少数据表，已整理原文实验线索。请上传对应的 CSV 或 TSV。"
    elif not candidates:
        report["decision"]="未识别到可直接运行的数值声明。可手动指定指标，或选择监督训练验证基线。"
    else:
        report["decision"]="识别到多个数值声明，请指定页码或更精确的原文短语。"
    return req.model_copy(update=dict(method="read",data="",cloud=False))


def media_plan(req,pages,raw,report):
    """Opted-in transfer baseline only. The paper cannot supply code, file paths, or device settings."""
    image=req.data.lower().endswith(".zip")
    selected="imagecnn" if image else "textcnn"
    matchers={
        "imagecnn":r"image (?:classification|recognition)|visual recognition|图像分类|图像识别",
        "textcnn":r"sentence classification|sentiment (?:analysis|classification)|text classification|文本分类|情感分析|句子分类",
        "cnn":r"\bCNNs?\b|convolutional (?:neural )?networks?|\bResNet\b|residual (?:network|learning)|卷积网络|卷积神经网络|残差网络",
    }
    hits={}
    title_task=""
    for page in pages:
        if req.page and page["page"]!=req.page:
            continue
        if req.query.strip() and req.query.strip().casefold() not in page["text"].casefold():
            continue
        if page.get("source")=="ocr":
            continue
        text=re.split(r"(?i)\breferences\b|参考文献",page["text"])[0]
        if page["page"]==1:
            header=re.split(r"(?i)\babstract\b|摘要",text,maxsplit=1)
            if len(header)==2 and re.search(matchers["cnn"],header[0],re.I):
                tasks=[k for k in ("imagecnn","textcnn") if re.search(matchers[k],header[0],re.I)]
                if len(tasks)==1:
                    title_task=tasks[0]
        for name,pattern in matchers.items():
            hit=re.search(pattern,text,re.I)
            if hit and name not in hits:
                hits[name]=dict(page=page["page"],term=hit[0])
    report["media_evidence"]=hits
    report["title_task"]=title_task
    fields=[]
    label="folder"
    if not image:
        cols=next(csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter="\t" if req.data.lower().endswith(".tsv") else ","),[])
        fields=[c.strip() for c in cols if c.strip().casefold() in ("review","sentence","text","文本","句子","评论")]
        labels=[c.strip() for c in cols if c.strip().casefold() in ("class","sentiment","label","标签","类别","情感")]
        label=labels[0] if len(labels)==1 else ""
    if (selected not in hits or "cnn" not in hits or not label or not image and len(fields)!=1
            or (title_task and selected!=title_task)
            or ("imagecnn" in hits and "textcnn" in hits and not (title_task or req.query or req.page))):
        report["decision"]="未能确定卷积架构、匹配的任务和唯一标签列。请用页码缩小范围，或在监督训练中明确输入。未启动训练。"
        return req.model_copy(update=dict(method="read",data="",media_probe=False))
    match=hits[selected]
    report["decision"]=(f"第 {match['page']} 页的任务线索与第 {hits['cnn']['page']} 页的卷积架构匹配。"
                        f"按用户授权运行 {selected} 迁移验证，保留线性对照。原论文全部设置未确认。")
    return req.model_copy(update=dict(method="train",task="classification",architecture=selected,columns=fields,
                                     query=match["term"],page=match["page"],label=label,media_probe=False))


def summary(report):
    rows=["## 自动实验方案",report["decision"]]
    for key,hits in report["sections"].items():
        rows.append("- "+NAMES[key]+" · "+"、".join(str(h["page"])+" 页" for h in hits))
    for c in (report["claims"]+report.get("evaluations",[]))[:8]:
        rows.append(f"- 第 {c['page']} 页 · {c['method']} 目标 {c['target']}"+("，OCR 待核实" if c["ocr"] else ""))
    if report["missing"]:
        rows.append("未定位的内容包括 "+"、".join(report["missing"])+"。")
    rows.append("候选原文和定位信息见 protocol.json。")
    return "\n".join(rows)
