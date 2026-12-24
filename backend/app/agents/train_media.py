"""Reproducible image and sentence classification. No dataset or downloaded code is executed."""
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import random
import re
import sys
import zipfile
from collections import Counter


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def tokens(text):
    return re.findall(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+(?:'[a-z]+)?|[!?]",text.casefold())[:80]


def read_image(data):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data),formats=["JPEG","PNG"]) as image:
        if image.width*image.height>4_000_000 or getattr(image,"n_frames",1)!=1:
            raise ValueError("每张图像限 400 万像素且只能为单帧。")
        image=ImageOps.exif_transpose(image).convert("RGB")
        return ImageOps.pad(image,(32,32)).tobytes()


def samples(raw,plan):
    if digest(raw)!=plan["data_sha256"]:
        raise ValueError("数据指纹已变化。")
    mode=plan["input"]
    rows=[]
    seen={}
    removed=0
    def add(value,label,split=""):
        nonlocal removed
        label=label.strip()
        if not label or len(label)>80 or any(ord(c)<32 for c in label):
            raise ValueError("标签为空、过长或包含控制字符。")
        key=digest(value if isinstance(value,bytes) else json.dumps(value).encode())
        if key in seen:
            if seen[key]!=label:
                raise ValueError("相同输入出现不同标签，请先核对样本。")
            if split:
                raise ValueError("固定划分含重复图像。")
            removed+=1
            return
        seen[key]=label
        rows.append((value,label,split))
    if mode=="zip":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=z.infolist()
            if len(entries)>5500 or sum(f.file_size for f in entries)>80*1024*1024:
                raise ValueError("图片压缩包最多 5500 项，展开后不超过 80 MiB。")
            for f in entries:
                if f.is_dir() or f.filename.startswith("__MACOSX/"):
                    continue
                name=f.filename.replace("\\","/")
                parts=name.split("/")
                if len(parts)!=2 or any(p in ("",".","..") or ":" in p for p in parts):
                    raise ValueError("图像包使用 类别/文件名 的两级结构。")
                if not name.lower().endswith((".png",".jpg",".jpeg")) or f.file_size>4*1024*1024:
                    raise ValueError("每张图限 PNG 或 JPEG，最多 4 MiB。")
                add(read_image(z.read(f)),parts[0])
    else:
        reader=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=plan["delimiter"],strict=True)
        header=[x.strip() for x in next(reader,[])]
        if not header or len(set(header))!=len(header) or len(header)>256:
            raise ValueError("数据表表头无效或重名。")
        if mode=="sentences":
            field=header.index(plan["columns"][0])
            target=header.index(plan["label"])
            if field==target:
                raise ValueError("文本和标签不能是同一列。")
        for i,row in enumerate(reader):
            if len(row)!=len(header) or i>=10000 or (i+1)*len(header)>1_000_000:
                raise ValueError("表格每行列数须一致，最多 10000 行及 100 万格。")
            if mode=="digits":
                if len(row)!=66 or row[-1] not in ("train","test"):
                    raise ValueError("公开数字样本结构异常。")
                pix=[int(s) for s in row[:64]]
                if min(pix)<0 or max(pix)>16:
                    raise ValueError("灰度越界。")
                add(bytes(pix),row[-2],row[-1])
            else:
                words=tokens(row[field])
                if not words:
                    removed+=1
                    continue
                add(words,row[target])
    counts=Counter(r[1] for r in rows)
    if len(rows)<20 or not 2<=len(counts)<=32 or min(counts.values())<5:
        raise ValueError("需要至少 20 个有效样本和 2 到 32 类，每类至少 5 个不同样本。")
    return rows,dict(n=len(rows),classes=len(counts),dropped=removed,features=80 if mode=="sentences" else 64 if mode=="digits" else 3072)


def split(rows,seed):
    if rows[0][2]:
        return tuple([i for i,r in enumerate(rows) if r[2]==part] for part in ("train","test"))
    train,test=[],[]
    rng=random.Random(seed)
    for name in sorted(set(r[1] for r in rows)):
        ids=[i for i,r in enumerate(rows) if r[1]==name]
        rng.shuffle(ids)
        cut=max(1,len(ids)//5)
        train+=ids[cut:]
        test+=ids[:cut]
    return train,test


def encode(items,mode,vocab):
    import torch
    if mode=="sentences":
        return torch.tensor([[vocab.get(t,1) for t in w]+[0]*(80-len(w)) for w in items],dtype=torch.long)
    x=torch.frombuffer(bytearray(b"".join(items)),dtype=torch.uint8).float()
    return x.reshape(-1,1,8,8)/16 if mode=="digits" else x.reshape(-1,32,32,3).permute(0,3,1,2).contiguous()/255


def model_for(name,mode,nclass,ntoken):
    import torch
    from torch import nn
    channels=1 if mode=="digits" else 3
    if name=="linear":
        if mode!="sentences":
            return nn.Sequential(nn.Flatten(),nn.Linear(64 if mode=="digits" else 3072,nclass))
        class Bag(nn.Module):
            def __init__(self):
                super().__init__()
                self.proj=nn.Embedding(ntoken,nclass,padding_idx=0)
                nn.init.zeros_(self.proj.weight)
            def forward(self,x):
                return self.proj(x).sum(1)
        return Bag()
    if name=="textcnn":
        class Sentences(nn.Module):
            def __init__(self):
                super().__init__()
                self.embed=nn.Embedding(ntoken,16,padding_idx=0)
                self.filters=nn.ModuleList(nn.Conv1d(16,32,k) for k in (2,3,4))
                self.output=nn.Sequential(nn.Dropout(.2),nn.Linear(96,nclass))
            def forward(self,x):
                z=self.embed(x).transpose(1,2)
                length=x.ne(0).sum(1,keepdim=True)
                pooled=[]
                for layer in self.filters:
                    h=layer(z).relu()
                    keep=torch.arange(h.size(2),device=x.device)<(length-layer.kernel_size[0]+1).clamp(min=1)
                    pooled.append(h.masked_fill(~keep[:,None,:],0).amax(2))
                return self.output(torch.cat(pooled,dim=1))
        return Sentences()
    if name!="imagecnn":
        raise ValueError("未知的图像模型。")
    class Block(nn.Module):
        def __init__(self):
            super().__init__()
            self.net=nn.Sequential(nn.Conv2d(24,24,3,padding=1),nn.GroupNorm(4,24),nn.ReLU(),
                                   nn.Conv2d(24,24,3,padding=1),nn.GroupNorm(4,24))
        def forward(self,x):
            return (x+self.net(x)).relu()
    return nn.Sequential(nn.Conv2d(channels,24,3,padding=1),nn.ReLU(),Block(),nn.MaxPool2d(2),Block(),
                         nn.AdaptiveAvgPool2d((2,2)),nn.Flatten(),nn.Linear(96,nclass))


def predict(bundle,name,value):
    import torch
    mode=bundle["input"]
    item=tokens(value) if mode=="sentences" else read_image(Path(value).read_bytes())
    if mode=="digits":
        from PIL import Image
        with Image.open(value,formats=["JPEG","PNG"]) as im:
            item=bytes(round(v*16/255) for v in im.convert("L").resize((8,8)).tobytes())
    if not item:
        raise ValueError("输入无有效内容。")
    module=restore(bundle,name)
    with torch.no_grad():
        return bundle["classes"][module(encode([item],mode,bundle["vocab"])).argmax(1).item()]


def restore(bundle,name):
    import torch
    module=model_for(name,bundle["input"],len(bundle["classes"]),len(bundle["vocab"])+2)
    module.load_state_dict({k:torch.tensor(v) for k,v in bundle["models"][name].items()},strict=True)
    return module.eval()


def run(raw,plan,emit):
    import torch
    from torch import nn
    torch.set_num_threads(3)
    torch.backends.cudnn.benchmark=False
    torch.backends.cudnn.deterministic=True
    torch.backends.cudnn.allow_tf32=False
    torch.backends.cuda.matmul.allow_tf32=False
    gpu=plan["device"]=="cuda"
    if gpu and not torch.cuda.is_available():
        raise ValueError("CUDA 不可用，训练已停止。")
    device=torch.device("cuda:0" if gpu else "cpu")
    if gpu:
        torch.cuda.reset_peak_memory_stats()
    rows,profile=samples(raw,plan)
    mode=plan["input"]
    classes=sorted(set(r[1] for r in rows))
    y=torch.tensor([classes.index(r[1]) for r in rows])
    trials=[]
    bundles=[]
    size=plan["batch_size"]
    if len(rows)*plan["epochs"]>300000:
        raise ValueError("图像和句子实验每个种子最多 30 万样本次，请降低训练轮数。")
    for seed in plan["seeds"]:
        train,test=split(rows,seed)
        vocab={}
        if mode=="sentences":
            counts=Counter(tok for j in train for tok in rows[j][0])
            vocab={w:i+2 for i,(w,_) in enumerate(counts.most_common(2048))}
        x=encode([r[0] for r in rows],mode,vocab)
        bundle=dict(seed=seed,input=mode,classes=classes,vocab=vocab,models={})
        scores=[]
        for name in ("linear",plan["architecture"]):
            torch.manual_seed(seed)
            model=model_for(name,mode,len(classes),len(vocab)+2).to(device)
            opt=torch.optim.Adam(model.parameters(),lr=.01 if name=="linear" else .003)
            rng=random.Random(seed)
            order=train[:]
            curve=[]
            for epoch in range(1,plan["epochs"]+1):
                rng.shuffle(order)
                total=torch.zeros((),device=device)
                for k in range(0,len(order),size):
                    ids=order[k:k+size]
                    opt.zero_grad(set_to_none=True)
                    loss=nn.functional.cross_entropy(model(x[ids].to(device)),y[ids].to(device))
                    loss.backward()
                    nn.utils.clip_grad_norm_(model.parameters(),1.0)
                    opt.step()
                    total+=loss.detach()*len(ids)
                val=float(total.item())/len(train)
                if not math.isfinite(val):
                    raise ValueError("损失无效。")
                curve.append([epoch,val])
                emit(dict(progress=True,seed=seed,model=name,epoch=epoch,loss=val))
            model.eval()
            bundle["models"][name]={key:t.detach().cpu().tolist() for key,t in model.state_dict().items()}
            cpu_model=restore(bundle,name)
            with torch.no_grad():
                blocks=x[test].split(128)
                pred=torch.cat([model(b.to(device)).cpu() for b in blocks])
                reloaded=torch.cat([cpu_model(b) for b in blocks])
                err=float((pred-reloaded).abs().max())
                if (not torch.allclose(pred,reloaded,atol=.0005,rtol=.0002)
                        or not torch.equal(pred.argmax(1),reloaded.argmax(1))):
                    changed=int((pred.argmax(1)!=reloaded.argmax(1)).sum().item())
                    raise ValueError(f"{name} 权重回读后的 CPU 结果不一致，输出最大差 {err:.5g}，{changed} 条分类有差异。")
            actual=y[test]
            result=pred.argmax(1)
            cm=torch.bincount(actual*len(classes)+result,minlength=len(classes)**2).reshape(len(classes),-1)
            f1=(2.*cm.diagonal()/(cm.sum(0)+cm.sum(1)).clamp(min=1)).mean().item()
            scores.append(dict(model=name,value=(actual==result).double().mean().item()*100,
                parameters=sum(p.numel() for p in model.parameters()),macro_f1=f1,loss=curve,confusion=cm.tolist(),
                cpu_reload_max_abs=err,actual=actual.tolist(),predicted=result.tolist()))
        trials.append(dict(seed=seed,n_train=len(train),n_test=len(test),test_indices=test,
            split_hash=digest(json.dumps(test).encode()),vocab_size=len(vocab),scores=scores))
        bundles.append(bundle)
    return dict(profile=profile,device=str(device),gpu=torch.cuda.get_device_name(0) if gpu else "",
        peak_bytes=torch.cuda.max_memory_allocated() if gpu else 0,torch=str(torch.__version__),
        metric="accuracy_pct",trials=trials,bundles=bundles)


if __name__=="__main__":
    worker=sys.argv[1]=="--worker"
    def send(data):
        print(json.dumps(data,ensure_ascii=True,allow_nan=False,separators=(",",":")),flush=True)
    try:
        if worker:
            sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"runtime/cuda-py"))
            send(run(sys.stdin.buffer.read(),json.loads(sys.argv[2]),send))
        elif sys.argv[1]=="--predict":
            send({"prediction":predict(json.loads(Path(sys.argv[2]).read_bytes()),sys.argv[3],sys.argv[4])})
        else:
            result=run(Path(sys.argv[2]).read_bytes(),json.loads(Path(sys.argv[1]).read_bytes()),lambda _:None)
            result.pop("bundles")
            send(result)
    except Exception as exc:
        if not worker:
            raise
        send({"failure":str(exc)[:200] if isinstance(exc,ValueError) else "本机媒体训练失败 "+type(exc).__name__})
        sys.exit(1)
