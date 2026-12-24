"""Portable paired regression and single-deletion diagnostics. Only the standard library is required."""
from __future__ import annotations

import csv
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
import io
import json
import math
from pathlib import Path
import statistics
import sys


def samples(raw,plan):
    if hashlib.sha256(raw).hexdigest()!=plan["data_sha256"]:
        raise ValueError("复算数据与计划的 SHA-256 不一致。")
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=plan["delimiter"],strict=True)
    header=[key.strip() for key in next(reader,[])]
    if len(set(header))!=len(header) or len(header)>256:
        raise ValueError("表头不唯一或超过 256 列。")
    ix=[(header.index(x),header.index(y)) for x,y in plan["pairs"]]
    groups=[[] for _ in ix]
    for pos,row in enumerate(reader,1):
        if not row:
            continue
        if pos*len(header)>1000000 or len(row)!=len(header):
            raise ValueError("输入行的列数不一致，或超过 100 万单元格。")
        for group,(i,j) in zip(groups,ix):
            if any(row[k].strip().lower() in ("","na","n/a","null","nan",".") for k in (i,j)):
                continue
            x,y=float(row[i]),float(row[j])
            if not all(math.isfinite(v) and abs(v)<=1e12 for v in (x,y)):
                raise ValueError("测量值无效或超过计算上限。")
            group.append((pos,x,y))
    return groups


def fit(rows,independent=False):
    if len(rows)<4:
        raise ValueError("每组至少需要四对完整观测。")
    _,x,y=zip(*rows)
    if min(x)==max(x) or min(y)==max(y):
        raise ValueError("回归变量为常数。")
    if independent:
        b,a=statistics.linear_regression(x,y)
        r=statistics.correlation(x,y)
    else:
        u,v=statistics.fmean(x),statistics.fmean(y)
        xx=math.fsum((t-u)**2 for t in x)
        yy=math.fsum((t-v)**2 for t in y)
        xy=math.fsum((s-u)*(t-v) for s,t in zip(x,y))
        b=xy/xx
        a=v-b*u
        r=xy/math.sqrt(xx*yy)
    return dict(n=len(x),slope=b,intercept=a,r=r,r2=r*r)


def influence(rows,independent=False):
    """Compare deletion via centered cross-products and the leverage identity."""
    fit0=fit(rows,independent)
    n=fit0["n"]
    _,x,y=zip(*rows)
    u,v=statistics.fmean(x),statistics.fmean(y)
    xx=math.fsum((t-u)**2 for t in x)
    xy=math.fsum((s-u)*(t-v) for s,t in zip(x,y))
    b=fit0["slope"]
    points=[]
    singular=[]
    for pos,xi,yi in rows:
        dx,dy=xi-u,yi-v
        denom=xx-n*dx*dx/(n-1)
        if denom<=xx*1e-12:
            singular.append(pos)
            continue
        if independent:
            leverage=1/n+dx**2/xx
            slope=b-dx*(dy-b*dx)/(xx*(1-leverage))
        else:
            slope=(xy-n*dx*dy/(n-1))/denom
        points.append((pos,slope))
    if not points:
        raise ValueError("删点后没有可估计的斜率。")
    distance=max(abs(s-b) for _,s in points)
    return dict(singular=singular,minimum=min(s for _,s in points),maximum=max(s for _,s in points),
                max_change=distance,most_influential=next(p for p,s in points if math.isclose(abs(s-b),distance,abs_tol=1e-10)))


def compare(primary,check):
    if len(primary)!=len(check) or not primary:
        return False
    for a,b in zip(primary,check):
        if a.keys()!=b.keys():
            return False
        for k,v in a.items():
            if isinstance(v,float):
                if not math.isfinite(v) or not math.isclose(v,b[k],abs_tol=1e-8,rel_tol=1e-8):
                    return False
            elif v!=b[k]:
                return False
    return True


def printed(fits,claim):
    def matches(value,source):
        target=Decimal(source)
        return Decimal(str(value)).quantize(target,rounding=ROUND_HALF_EVEN)==target
    return [all(matches(row[k],claim[k]) for k in ("intercept","slope")) for row in fits]


def calculate(raw,plan,second=False,independent=False):
    fn=influence if second else fit
    return [fn(group,independent) for group in samples(raw,plan)]


def review(main,check,plan,second):
    result=dict(primary=main,check=check,agree=compare(main,check))
    if not second:
        result["matches"]=printed(main,plan["claim"])
    return result


if __name__=="__main__":
    raw=Path(sys.argv[2]).read_bytes()
    plan=json.loads(Path(sys.argv[1]).read_bytes())
    outputs=[]
    for second in (False,True):
        paths=[calculate(raw,plan,second,ind) for ind in (False,True)]
        outputs.append(review(*paths,plan,second))
    print(json.dumps(outputs,ensure_ascii=False,allow_nan=False,indent=2))
    sys.exit(0 if all(x["agree"] for x in outputs) and all(outputs[0]["matches"]) else 1)
