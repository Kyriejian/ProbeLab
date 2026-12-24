"""Portable, fixed tabular experiment. Run python train.py experiment.json data.csv"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import statistics
from pathlib import Path
import sys
import time

MISSING={"","na","nan","n/a","null","none","."}


def parse(raw,plan,*,with_labels=False):
    if hashlib.sha256(raw).hexdigest()!=plan["data_sha256"]:
        raise ValueError("表格指纹改变，取消训练。")
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=plan["delimiter"],strict=True)
    header=[h.strip() for h in next(reader,[])]
    label=plan["label"]
    columns=plan["columns"]
    if not header or len(set(header))!=len(header) or len(header)>256 or label not in header:
        raise ValueError("找不到目标列或表头无效。")
    if label in columns or not 1<=len(columns)<=32 or len(set(columns))!=len(columns) or set(columns)-set(header):
        raise ValueError("请给出 1 至 32 个不含目标列的数值特征。")
    indices=[header.index(k) for k in columns]
    pos=header.index(label)
    x,y=[],[]
    dropped=0
    for n,row in enumerate(reader,1):
        if not row:
            continue
        if len(row)!=len(header) or n>50000 or n*len(header)>1000000:
            raise ValueError("训练上限为 5 万行、100 万单元格，且各行列数须一致。")
        if any(row[j].strip().casefold() in MISSING for j in [*indices,pos]):
            dropped+=1
            continue
        try:
            values=[float(row[j]) for j in indices]
            target=row[pos].strip() if plan["task"]=="classification" else float(row[pos])
            if not all(math.isfinite(v) and abs(v)<=1e12 for v in values):
                raise ValueError
            if not isinstance(target,str) and (not math.isfinite(target) or abs(target)>1e12):
                raise ValueError
        except ValueError:
            raise ValueError(f"数据行 {n} 包含无效数值。") from None
        x.append(values)
        y.append(target)
    if len(x)<20 or len(set(y))<2:
        raise ValueError("有效样本至少 20 行，目标列不能为常数。")
    classes=[]
    if plan["task"]=="classification":
        classes=sorted(set(y))
        if not 2<=len(classes)<=32 or min(y.count(k) for k in classes)<5:
            raise ValueError("分类要求 2 至 32 类，每类至少 5 个样本。")
        y=[classes.index(k) for k in y]
    info=dict(n=len(y),dropped=dropped,features=len(columns),classes=len(classes))
    return (x,y,info,classes) if with_labels else (x,y,info)


def network(name, features, outputs, depth):
    """All tensor shapes are derived from the bounded experiment, never paper code."""
    import torch
    from torch import nn
    if name=="linear":
        return nn.Linear(features,outputs)
    if name=="mlp":
        return nn.Sequential(nn.Linear(features,32),nn.ReLU(),nn.Linear(32,outputs))
    if name not in ("transformer","resnet") or depth not in (2,3,4):
        raise ValueError("不支持的模型结构或深度。")

    class Residual(nn.Module):
        def __init__(self,attention):
            super().__init__()
            if attention:
                self.norm=nn.LayerNorm(32)
                self.qkv=nn.Linear(32,96)
                self.out=nn.Linear(32,32)
            self.ff=nn.Sequential(nn.LayerNorm(32),nn.Linear(32,64),nn.GELU(),nn.Linear(64,32))

        def forward(self,x):
            if hasattr(self,"qkv"):
                b,t,d=x.shape
                q,k,v=self.qkv(self.norm(x)).reshape(b,t,3,4,8).permute(2,0,3,1,4).unbind()
                attn=((q @ k.transpose(-1,-2))/math.sqrt(8)).softmax(dim=-1)
                x=x+self.out((attn @ v).transpose(1,2).reshape(b,t,d))
            return x+self.ff(x)

    class Tabular(nn.Module):
        def __init__(self):
            super().__init__()
            if name=="transformer":
                self.direction=nn.Parameter(torch.randn(features,32)*0.1)
                self.offset=nn.Parameter(torch.randn(features,32)*0.1)
                self.cls=nn.Parameter(torch.randn(1,1,32)*0.1)
            else:
                self.project=nn.Linear(features,32)
            self.blocks=nn.Sequential(*(Residual(name=="transformer") for _ in range(depth)))
            self.head=nn.Sequential(nn.LayerNorm(32),nn.Linear(32,outputs))

        def forward(self,x):
            if name=="transformer":
                tokens=x.unsqueeze(-1)*self.direction+self.offset
                tokens=torch.cat([self.cls.expand(x.size(0),-1,-1),tokens],dim=1)
                hidden=self.blocks(tokens)[:,0]
            else:
                hidden=self.blocks(self.project(x))
            return self.head(hidden)
    return Tabular()


def restore(bundle,name):
    """Read JSON tensors without pickle. Strictly check names and shapes on CPU."""
    import torch
    payload=bundle["models"][name]
    model=network(name,len(bundle["columns"]),len(bundle["classes"]) or 1,payload["depth"])
    model.load_state_dict({k:torch.tensor(v,dtype=torch.float32) for k,v in payload["state"].items()},strict=True)
    return model.eval()


def predict(bundle,model,values):
    """Legacy models use only the standard library. Deep models require CPU PyTorch."""
    if len(values)!=len(bundle["columns"]):
        raise ValueError("输入的测量值数量与特征列数不一致。")
    x=[(float(v)-m)/s for v,m,s in zip(values,bundle["mean"],bundle["std"])]
    if not all(math.isfinite(v) for v in x):
        raise ValueError("特征必须为有限数值。")
    if isinstance(bundle["models"][model],dict):
        import torch
        with torch.no_grad():
            x=restore(bundle,model)(torch.tensor([x],dtype=torch.float32))[0].tolist()
    else:
        for i,layer in enumerate(bundle["models"][model]):
            if i:
                x=[max(0,v) for v in x]
            x=[sum(a*b for a,b in zip(w,x))+bias for w,bias in zip(layer["weight"],layer["bias"])]
    if bundle["classes"]:
        return bundle["classes"][x.index(max(x))]
    return x[0]*bundle["target_std"]+bundle["target_mean"]


def extra_metric(actual,predicted,nclasses):
    if not nclasses:
        return {"mae":statistics.fmean(abs(a-b) for a,b in zip(actual,predicted,strict=True))}
    scores=[]
    for k in range(nclasses):
        tp=sum(a==k and b==k for a,b in zip(actual,predicted,strict=True))
        den=actual.count(k)+predicted.count(k)
        scores.append(2*tp/den if den else 0.)
    return {"macro_f1":statistics.fmean(scores)}


def run(raw,plan,emit):
    rows,targets,profile,classes=parse(raw,plan,with_labels=True)
    import torch
    from torch import nn
    torch.set_num_threads(3)
    use_gpu=plan["device"]=="cuda"
    if use_gpu and not torch.cuda.is_available():
        raise ValueError("CUDA 不可用，未切换到 CPU，请检查显卡和训练组件。")
    device=torch.device("cuda:0" if use_gpu else "cpu")
    if use_gpu:
        torch.cuda.reset_peak_memory_stats()
    X=torch.tensor(rows,dtype=torch.float32)
    classifier=plan["task"]=="classification"
    Y=torch.tensor(targets,dtype=torch.long if classifier else torch.float32)
    trials=[]
    bundles=[]
    architecture=plan.get("architecture","mlp")
    deep=architecture in ("transformer","resnet")
    depth=plan.get("depth",2)
    batch=plan.get("batch_size",128) if deep else None
    if architecture not in ("mlp","transformer","resnet") or (deep and batch not in (32,64,128,256)):
        raise ValueError("模型或批次大小超出范围。")
    if deep and len(rows)*plan["epochs"]>1_000_000:
        raise ValueError("深层网络每种子最多处理 100 万样本次，请降低轮数或缩小数据集。")
    for seed in plan["seeds"]:
        rng=torch.Generator().manual_seed(seed)
        train,test=[],[]
        for k in range(profile["classes"] or 1):
            ids=torch.where(Y==k)[0] if classifier else torch.arange(len(Y))
            order=ids[torch.randperm(len(ids),generator=rng)]
            cut=max(1,len(order)//5)
            test.extend(order[:cut].tolist())
            train.extend(order[cut:].tolist())
        x=X[train]
        mean,std=x.mean(0),x.std(0)
        if not (std>0).any():
            raise ValueError("训练集的特征均为常数。")
        std=torch.where(std>0,std,torch.ones_like(std))
        a,b=((X[idx]-mean)/std for idx in (train,test))
        y=Y[train]
        if not classifier:
            ymean,ystd=y.mean(),y.std()
            if ystd.item()==0:
                raise ValueError("训练集目标无变异。")
            y=((y-ymean)/ystd).unsqueeze(1)
        a,b,y=a.to(device),b.to(device),y.to(device)
        out=profile["classes"] or 1
        loss_fn=nn.CrossEntropyLoss() if classifier else nn.MSELoss()
        scores=[]
        bundle=dict(seed=seed,columns=plan["columns"],classes=classes,mean=mean.tolist(),std=std.tolist(),
                    target_mean=None if classifier else ymean.item(),target_std=None if classifier else ystd.item(),
                    models={})
        for name in ("linear",architecture):
            torch.manual_seed(seed)
            module=network(name,a.shape[1],out,depth)
            module.to(device)
            lr=0.002 if name in ("resnet","transformer") else 0.03
            optimizer=torch.optim.Adam(module.parameters(),lr=lr)
            shuffle=torch.Generator().manual_seed(seed+1009)
            curve=[]
            for epoch in range(1,plan["epochs"]+1):
                indices=torch.randperm(len(a),generator=shuffle).to(device).split(batch) if deep else [slice(None)]
                total=torch.zeros((),device=device)
                for idx in indices:
                    optimizer.zero_grad(set_to_none=True)
                    loss=loss_fn(module(a[idx]),y[idx])
                    loss.backward()
                    if deep:
                        nn.utils.clip_grad_norm_(module.parameters(),1.0)
                    optimizer.step()
                    total+=loss.detach()*len(y[idx])
                if epoch in (1,plan["epochs"]) or epoch%10==0:
                    value=float((total/len(y)).item())
                    if not math.isfinite(value):
                        raise ValueError("训练损失异常，已停止。")
                    curve.append([epoch,value])
                    emit(dict(progress=True,seed=seed,model=name,epoch=epoch,loss=value))
            module.eval()
            with torch.no_grad():
                prediction=torch.cat([module(chunk).cpu() for chunk in b.split(256)])
                if not torch.isfinite(prediction).all():
                    raise ValueError("模型输出非有限值。")
                if classifier:
                    score=float((prediction.argmax(1)==Y[test]).double().mean().item()*100)
                else:
                    estimate=prediction.squeeze(1)*ystd+ymean
                    score=float(((estimate-Y[test]).square().mean().sqrt()).item())
                if not math.isfinite(score):
                    raise ValueError("测试指标非有限值。")
            heldout=prediction.argmax(1) if classifier else estimate
            metrics=extra_metric(Y[test].tolist(),heldout.tolist(),profile["classes"])
            if name in ("transformer","resnet"):
                bundle["models"][name]=dict(depth=depth,state={k:v.detach().cpu().tolist() for k,v in module.state_dict().items()})
                with torch.no_grad():
                    check=restore(bundle,name)
                    reloaded=torch.cat([check(c) for c in b.cpu().split(256)])
                    error=float((prediction-reloaded).abs().max())
                    if not torch.allclose(prediction,reloaded,atol=2e-4,rtol=2e-4) or (
                            classifier and not torch.equal(prediction.argmax(1),reloaded.argmax(1))):
                        raise ValueError("CPU 权重复载与原始输出不一致。")
                    metrics.update(cpu_reload_max_abs=error)
            else:
                bundle["models"][name]=[dict(weight=m.weight.detach().cpu().tolist(),bias=m.bias.detach().cpu().tolist())
                                        for m in module.modules() if isinstance(m,nn.Linear)]
            scores.append(dict(model=name,value=score,loss=curve,lr=lr,parameters=sum(p.numel() for p in module.parameters()),**metrics))
        bundles.append(bundle)
        trials.append(dict(seed=seed,n_train=len(train),n_test=len(test),scores=scores,
            test_indices=test,split_hash=hashlib.sha256(json.dumps(test).encode()).hexdigest()))
    return dict(profile=profile,device=str(device),gpu=torch.cuda.get_device_name(0) if use_gpu else "",
        peak_bytes=torch.cuda.max_memory_allocated() if use_gpu else 0,torch=str(torch.__version__),
        metric="accuracy_pct" if classifier else "RMSE",trials=trials,bundles=bundles)


if __name__=="__main__":
    if sys.argv[1]=="--predict":
        saved=json.loads(Path(sys.argv[2]).read_bytes())
        print(json.dumps({"prediction":predict(saved,sys.argv[3],sys.argv[4:])},ensure_ascii=False))
        sys.exit(0)
    worker=sys.argv[1]=="--worker"
    def emit(row):
        print(json.dumps(row,ensure_ascii=True,allow_nan=False),flush=True)
    try:
        if worker:
            sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"runtime"/"cuda-py"))
            spec=json.loads(sys.argv[2])
            raw=sys.stdin.buffer.read()
        else:
            spec=json.loads(Path(sys.argv[1]).read_bytes())
            raw=Path(sys.argv[2]).read_bytes()
        emit(run(raw,spec,emit if worker else lambda row:None))
    except Exception as exc:
        if not worker:
            raise
        emit({"failure":str(exc) if isinstance(exc,ValueError) else "训练环境错误 "+type(exc).__name__})
        sys.exit(1)
