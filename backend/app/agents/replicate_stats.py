"""Re-run a DeepLab CSV experiment: python reproduce.py experiment.json data.csv"""
from __future__ import annotations

import csv
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
import io
import json
import math
import statistics
import sys
from pathlib import Path

import numpy as np

MISSING = {"", "na", "n/a", "nan", "null", "none", "."}


def matrix(raw, plan):
    if len(raw) > 16*1024*1024:
        raise ValueError("复现数据上限为 16 MiB。")
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=plan["delimiter"], strict=True)
    header = [h.strip() for h in next(reader, [])]
    if not header or len(set(header)) != len(header) or len(header)>256:
        raise ValueError("表头为空、重名或列数超过 256。")
    columns = plan["columns"]
    group = plan.get("group")
    for name in columns + ([group] if group else []):
        if name not in header:
            raise ValueError(f"找不到数据列 {name}，请核对 CSV 表头。")
    indices = [header.index(k) for k in columns]
    gi = header.index(group) if group else None
    data, groups, complete = [], [], []
    total = missing = 0
    for n, row in enumerate(reader,2):
        if not row:
            continue
        if len(row)!=len(header) or n*len(header)>1_000_256:
            raise ValueError(f"第 {n} 行列数异常或数据超过 100 万单元格。")
        total+=1
        nulls = [v.strip().casefold() in MISSING for v in row]
        missing+=sum(nulls)
        if any(nulls[j] for j in indices) or (gi is not None and nulls[gi]):
            continue
        try:
            vals = [float(row[j]) for j in indices]
            if not all(math.isfinite(x) and abs(x)<1e100 for x in vals):
                raise ValueError
        except ValueError:
            raise ValueError(f"第 {n} 行含无效或超范围的数值。") from None
        data.append(vals)
        groups.append(row[gi].strip() if gi is not None else "")
        complete.append(not any(nulls))
    if len(data)<3:
        raise ValueError("有效数据不足 3 行。")
    return np.array(data), np.array(groups), np.array(complete), dict(
        rows=total, used=len(data), cells=total*len(header), missing=missing)


PREDICTION={"accuracy","accuracy_pct","macro_f1","macro_f1_pct","mae","mse","rmse","r2"}


def prediction(a,method,check):
    if len(a)<3 or a.shape[1]!=2:
        raise ValueError("预测核对需要至少三对真实值和预测值。")
    x,y=a.T
    kind=method.removesuffix("_pct")
    if kind in ("accuracy","macro_f1"):
        labels=np.unique(a)
        if not 2<=len(labels)<=128 or not np.all(labels==np.rint(labels)):
            raise ValueError("分类需提供 2 至 128 类的整数标签，不接受概率。")
        if check:
            from collections import Counter
            actual,guess=Counter(x),Counter(y)
            hits=Counter(i for i,j in zip(x,y) if i==j)
            value=(sum(hits.values())/len(a) if kind=="accuracy" else
                   statistics.fmean(2*hits[k]/(actual[k]+guess[k]) for k in labels))
        elif kind=="accuracy":
            value=float(np.mean(x==y))
        else:
            confusion=np.zeros((len(labels),len(labels)),dtype=np.int64)
            np.add.at(confusion,(np.searchsorted(labels,x),np.searchsorted(labels,y)),1)
            value=float(np.mean(2*confusion.diagonal()/(confusion.sum(1)+confusion.sum(0))))
        return {"value":value*(100 if method.endswith("_pct") else 1)}
    if check:
        x,y=x.tolist(),y.tolist()
        mean=statistics.fmean(x)
        mse=statistics.fmean((i-j)**2 for i,j in zip(x,y))
        var=statistics.fmean((i-mean)**2 for i in x)
        mae=statistics.fmean(abs(i-j) for i,j in zip(x,y))
    else:
        mse,var,mae=float(np.mean((x-y)**2)),float(x.var()),float(np.abs(x-y).mean())
    if kind=="r2" and (not var or min(x)==max(x)):
        raise ValueError("真实值为常数，R² 未定义。")
    value=1-mse/var if kind=="r2" else {"mae":mae,"mse":mse,"rmse":math.sqrt(mse)}[kind]
    if not math.isfinite(value):
        raise ValueError("指标超出有效范围。")
    return {"value":value}


def calculate(a, method, check):
    if method in PREDICTION:
        return prediction(a,method,check)
    if len(a)<3 or np.any(np.ptp(a,axis=0)==0):
        raise ValueError("样本少于 3 行或存在常数列，无法估计。")
    if method=="pearson":
        x,y=a[:,0],a[:,1]
        if check:
            r=statistics.correlation(x.tolist(),y.tolist())
        else:
            x,y=x-x.mean(),y-y.mean()
            r=float((x@y)/(np.linalg.norm(x)*np.linalg.norm(y)))
        if not math.isfinite(r):
            raise ValueError("相关系数不可计算。")
        return {"value":r}
    if check:
        variance=np.linalg.eigvalsh(np.corrcoef(a,rowvar=False))[::-1]
    else:
        z=(a-a.mean(axis=0))/a.std(axis=0,ddof=1)
        variance=np.linalg.svd(z,compute_uv=False)**2
    if len(variance)<a.shape[1]:
        variance=np.pad(variance,(0,a.shape[1]-len(variance)))
    shares=variance*100/variance.sum()
    if not np.all(np.isfinite(shares)):
        raise ValueError("主成分分解失败。")
    return {"value":float(shares[:2].sum()),"components":shares.tolist()}


def compute(raw, plan, check=False):
    if hashlib.sha256(raw).hexdigest()!=plan["data_sha256"]:
        raise ValueError("数据与已登记的版本不符。")
    a,groups,complete,info=matrix(raw,plan)
    method=plan["method"]
    result={**info,**calculate(a,method,check),"groups":[]}
    if plan.get("group"):
        result["overall_r"]=calculate(a,"pearson",check)["value"]
        levels=sorted(set(groups.tolist()))
        if not 2<=len(levels)<=32:
            raise ValueError("分组列应含 2 至 32 个不同组别。")
        for key in levels:
            selected=a[groups==key]
            result["groups"].append({"name":key,"n":len(selected),
                **calculate(selected,"pearson",check)})
    if plan.get("sensitivity") and not complete.all():
        result["sensitivity"]={"n":int(complete.sum())}
        try:
            result["sensitivity"].update(calculate(a[complete],method,check))
        except ValueError:
            result["sensitivity"]["unavailable"]=True
    return result


def assess(plan, primary, check):
    def numbers(row):
        extra=row.get("sensitivity",{})
        return [row["value"],row.get("overall_r",0),*row.get("components",[]),*(g["value"] for g in row["groups"]),
                *([extra["value"]] if "value" in extra else [])]
    x,y=numbers(primary),numbers(check)
    same=(len(x)==len(y) and all(primary[k]==check[k] for k in ("rows","used","cells","missing"))
          and [(r["name"],r["n"]) for r in primary["groups"]]==[(r["name"],r["n"]) for r in check["groups"]])
    delta=max(abs(i-j) for i,j in zip(x,y))
    matches=same and delta<1e-8
    value=primary["value"]
    expected=float(plan["target"])
    digits=plan["digits"]
    rounded=round(value,digits)
    separate=None
    if plan["method"]=="pca":
        separate=round(sum(round(p,digits) for p in primary["components"][:2]),digits)
    exact=rounded==expected
    reversal=bool(primary["groups"]) and primary["overall_r"]<0 and all(row["value"]>0 for row in primary["groups"])
    # Only the published worked example has a second, explicitly labelled rounding convention.
    displayed=bool(plan.get("example") and separate==expected)
    valid=matches and (exact or displayed)
    if plan.get("example"):
        valid=valid and reversal and primary["missing"]==19 and primary["cells"]==2752 and primary["rows"]==344
    return dict(accepted=valid,methods_agree=matches,method_difference=delta,
                percent=plan["method"]=="pca" or plan["method"].endswith("_pct"),
                target=expected,observed=value,rounded=rounded,separate_rounding=separate,
                matches_printed=exact,delta=value-expected,sign_reversal=reversal)


def precision_audit(plan, primary, check):
    """Repeat the display step in decimal arithmetic at the preregistered precision."""
    unit=Decimal(1).scaleb(-plan["digits"])
    def display(value):
        return Decimal(str(value)).quantize(unit,rounding=ROUND_HALF_EVEN)
    direct=[display(r["value"]) for r in (primary,check)]
    by_parts=[]
    if plan["method"]=="pca":
        by_parts=[sum(display(v) for v in r["components"][:2]) for r in (primary,check)]
    target=Decimal(plan["target"])
    return dict(direct=list(map(str,direct)),by_parts=list(map(str,by_parts)),
                direct_match=all(v==target for v in direct),
                parts_match=bool(by_parts) and all(v==target for v in by_parts),
                stable=direct[0]==direct[1] and len(set(by_parts))<=1)


def row_audit(raw, plan, primary):
    """Independently select complete rows by scanning the original file a second time."""
    if hashlib.sha256(raw).hexdigest()!=plan["data_sha256"]:
        raise ValueError("复查数据与已登记的版本不符。")
    if not plan["sensitivity"] or not primary["missing"]:
        return {"checked":False,"consistent":True}
    rows=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")),delimiter=plan["delimiter"],strict=True)
    rows.fieldnames=[name.strip() for name in rows.fieldnames]
    subset=[[float(row[k]) for k in plan["columns"]] for row in rows
            if all(value.strip().casefold() not in MISSING for value in row.values())]
    ref=primary.get("sensitivity",{"n":primary["used"],"value":primary["value"]})
    out=dict(checked=True,n=len(subset),consistent=len(subset)==ref["n"])
    try:
        estimate=calculate(np.asarray(subset),plan["method"],True)["value"]
    except ValueError:
        out.update(unavailable=True,consistent=out["consistent"] and "value" not in ref)
    else:
        out.update(value=estimate,delta_from_primary=estimate-primary["value"],
                   consistent=out["consistent"] and "value" in ref and abs(estimate-ref["value"])<1e-8)
    return out


if __name__=="__main__":
    experiment=json.loads(Path(sys.argv[1]).read_bytes())
    data=Path(sys.argv[2]).read_bytes()
    a,b=compute(data,experiment),compute(data,experiment,True)
    comparison=assess(experiment,a,b)
    if "--diagnose" in sys.argv[3:]:
        output={"precision":precision_audit(experiment,a,b),"rows":row_audit(data,experiment,a)}
    else:
        output={"primary":a,"check":b,"comparison":comparison}
    print(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False))
    sys.exit(0 if comparison["accepted"] else 1)
