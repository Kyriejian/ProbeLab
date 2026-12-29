"""Two controlled trials. Fit transforms on training data only and preserve both holdouts."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from ..config import read_bundled_agent_script
from . import discovery, fulltext, lab_workers, parallel, train_table, train_media
from .research import artifact_events, checkpoint


def configure(p,req,columns):
    p.update(training=True,criteria="同一数据指纹，两个随机种子分别比较线性模型和神经网络，独立留出评估。",
             experiment=dict(device=req.device,task=req.task,label=req.label,columns=columns,
                delimiter="\t" if req.data.lower().endswith(".tsv") else ",",seeds=[17,73],
                architecture=req.architecture,depth=req.depth,batch_size=req.batch_size,
                epochs=req.epochs,data_sha256=p["document"]["data_sha256"]))
    if req.architecture in {"imagecnn","textcnn"}:
        mode="sentences" if req.architecture=="textcnn" else "digits" if req.method=="demo" else "zip"
        p["experiment"]["input"]=mode
        p["criteria"]="验证样本、数据划分、训练设备及 CPU 复载结果，比较分类准确率和宏平均 F1。"
        return (f"在 {req.device} 训练线性基线和 {req.architecture}，每个种子 {req.epochs} 轮。"
                +("保持原始训练与测试集，仅改变训练随机种子。" if mode=="digits" else "去重后分层划分，单独核对留出集。")
                +"本次是架构验证，不能视为复现论文全部设定。")
    return (f"训练 {req.task}，目标 {req.label}，特征 {len(columns)} 列。CPU 核对输入，"
            f"{req.device} 训练线性模型和 {req.architecture}，各 {req.epochs} 轮。用两个固定种子独立切分并保留结果。"
            "只做基线实验，未对齐论文全部训练配置。")


async def work(state,executor):
    from .replication import record,save
    p=state.progress
    current=p["round"]
    plan=p["experiment"]
    media=bool(plan.get("input"))
    doc=p["document"]
    raw=fulltext.load_input(executor,doc["data"],16*1024*1024)
    seed=plan["seeds"][current-1]
    batch=p.setdefault("training_runs",{}).setdefault(str(current),{})
    p["graph"]=parallel.validate([
        dict(id="A",name="独立数据检查",scope="验证列、样本、类别与摘要"),
        dict(id="B",name=f"训练与测试 · 种子 {seed}",scope="固定划分并训练两种模型"),
        dict(id="C",name="评估复核",scope="核查划分、设备及测试指标",depends_on=["A","B"])])
    def notify(event):
        if event.get("progress"):
            discovery.publish(state,activity=f"{plan['device']} · {event['model']} · {event['epoch']}/{plan['epochs']} · loss {event['loss']:.4f}")
    async def run(prefix,message,tools):
        key=next(t["task_id"] for t in parallel.task_parts(state,current) if t["prefix"]==prefix)
        if key=="A":
            if media:
                _,info=await asyncio.to_thread(train_media.samples,raw,plan)
            else:
                _,_,info=await asyncio.to_thread(train_table.parse,raw,plan)
            batch["profile"]=info
            checkpoint(state)
            return f"有效 {info['n']} 行，排除 {info['dropped']} 行 [E2]"
        if key=="B":
            discovery.publish(state,activity="等待本机训练设备 · "+plan["device"])
            rows=await lab_workers.execute("training",{**plan,"seeds":[seed]},raw,300,notify)
            batch["result"]=result=rows[0]
            bundle=result.pop("bundles")[0]
            payload=json.dumps(bundle,ensure_ascii=False,allow_nan=False,indent=None if media else 2).encode()
            index=len(executor.created_artifacts)
            path=save(executor,doc["folder"],f"models-{seed}.json",payload)
            batch["model_file"]=path
            batch["model_sha256"]=fulltext.checksum(payload)
            artifact_events(state,executor.created_artifacts[index:])
            checkpoint(state)
            return f"{result['device']} · {result['metric']} · 种子 {seed} [E2]"
        result=batch["result"]
        trial=result["trials"][0]
        ok=(batch["profile"]==result["profile"] and trial["seed"]==seed and len(trial["scores"])==2
            and [s["model"] for s in trial["scores"]]==["linear",plan.get("architecture","mlp")]
            and result["device"].split(":")[0]==plan["device"]
            and len(set(trial["test_indices"]))==trial["n_test"]
            and trial["n_train"]+trial["n_test"]==result["profile"]["n"]
            and (current==1 or (trial["split_hash"]==p["training_runs"]["1"]["result"]["trials"][0]["split_hash"])==(plan.get("input")=="digits")))
        if media:
            import hashlib
            indices=trial["test_indices"]
            ok=ok and trial["split_hash"]==hashlib.sha256(json.dumps(indices).encode()).hexdigest()
            for s in trial["scores"]:
                actual,pred=s["actual"],s["predicted"]
                recomputed=train_table.extra_metric(actual,pred,result["profile"]["classes"])
                ok=ok and (len(indices)==len(actual)==len(pred) and len(indices)>0
                    and abs(sum(x==y for x,y in zip(actual,pred))*100/len(actual)-s["value"])<1e-7
                    and abs(recomputed["macro_f1"]-s["macro_f1"])<1e-6)
        if not ok:
            raise ValueError("训练评估划分或设备未通过一致性检查。")
        return f"留出 {trial['n_test']} 条，"+", ".join(f"{s['model']} {s['value']:.4g}" for s in trial["scores"])
    summary=await parallel.dispatch(state,executor,run)
    before=len(executor.created_artifacts)
    folder=doc["folder"]
    if current==1:
        train_mod = train_media if media else train_table
        train_src = read_bundled_agent_script(
            "train_media.py" if media else "train_table.py",
            getattr(train_mod, "__file__", None),
        )
        for name,value in [("experiment.json",json.dumps(plan,ensure_ascii=False,indent=2).encode()),
                           ("train.py",train_src),
                           ("data.zip" if plan.get("input")=="zip" else "data.csv",raw)]:
            save(executor,folder,name,value)
    if media:
        trial=batch["result"]["trials"][0]
        latest=trial["scores"][1]
        csv_data="y_true,y_pred\n"+"".join(f"{x},{y}\n" for x,y in zip(latest["actual"],latest["predicted"],strict=True))
        save(executor,folder,f"predictions-{seed}.csv",csv_data.encode())
    packed=json.dumps(batch["result"],ensure_ascii=False,indent=2,allow_nan=False).encode()
    filename=save(executor,folder,f"trial-{seed}.json",packed)
    batch["sha256"]=fulltext.checksum(packed)
    record(state,executor,"training_trial",filename,summary)
    artifact_events(state,executor.created_artifacts[before:])
    return summary


def verify(p,executor):
    for i,trial in p.get("training_runs",{}).items():
        seed=p["experiment"]["seeds"][int(i)-1]
        if "model_file" in trial and fulltext.checksum(fulltext.load_input(executor,trial["model_file"]))!=trial["model_sha256"]:
            raise ValueError("模型权重已变动，不能沿用旧验证。")
        if "sha256" in trial:
            raw=fulltext.load_input(executor,p["document"]["folder"]+f"/trial-{seed}.json")
            if fulltext.checksum(raw)!=trial["sha256"]:
                raise ValueError("训练结果文件已变动，请重新核实。")


def report(p):
    plan=p["experiment"]
    runs=[p["training_runs"][str(i)]["result"] for i in (1,2)]
    first=runs[0]
    arch=plan.get("architecture","mlp")
    network={"mlp":"单隐层 MLP","resnet":"残差网络","transformer":"表格 Transformer","imagecnn":"残差卷积网络","textcnn":"TextCNN"}[arch]
    rows=["## 本机监督训练 [E2] [E3] [E4]",
          f"设备 {first['device']} {first['gpu']} · PyTorch {first['torch']} · 每个模型 {plan['epochs']} 轮。",
          f"有效样本 {first['profile']['n']}，剔除 {first['profile']['dropped']}。"+("仅用训练集估计标准化参数。" if not plan.get("input") else ""),
          "本次为扩展基线。未确认论文的模型、超参数及数据划分完全一致，不能据此宣布整篇论文复现成功。",
          f"| 种子 | 训练 / 测试 | 指标 | 线性 | {network} |","|---|---:|---|---:|---:|"]
    for result in runs:
        t=result["trials"][0]
        rows.append(f"| {t['seed']} | {t['n_train']} / {t['n_test']} | {result['metric']} | {t['scores'][0]['value']:.5f} | {t['scores'][1]['value']:.5f} |")
        key="macro_f1" if result["metric"]=="accuracy_pct" else "mae"
        if all(key in item for item in t["scores"]):
            rows.append(f"| {t['seed']} | {t['n_train']} / {t['n_test']} | {'Macro F1' if key=='macro_f1' else 'MAE'} | {t['scores'][0][key]:.5f} | {t['scores'][1][key]:.5f} |")
    if plan.get("input"):
        mode=plan["input"]
        file="data.zip" if mode=="zip" else "data.csv"
        description={"digits":"UCI 光学数字原始 8×8 灰度图，两轮保持原作者的训练集和测试集，仅改变训练随机性。",
                     "zip":"按文件夹获得标签，图像等比填充为 32×32 RGB，按像素去重后做分层划分。",
                     "sentences":"按分词结果去重，每轮仅用训练样本拟合词表。句子最长 80 个词元，卷积窗口 2、3、4，掩盖补齐位置。"}[mode]
        rows.extend(["",description,"深层网络与线性对照共用留出集，按逐条预测独立复核准确率与宏平均 F1。"])
        if p["replication"]["method"]=="demo":
            rows.append("数据来源 "+p["document"]["data_source"]+"。方法论文和数据集来自不同研究。")
        if all(r["trials"][0]["scores"][1]["value"]<r["trials"][0]["scores"][0]["value"] for r in runs):
            rows.append("**两轮深层模型准确率均低于线性基线。** 已保留全部结果。建议另设验证集选择超参数，勿根据本次测试集反复调参。")
        for r in runs:
            t=r["trials"][0]
            score=t["scores"][1]
            rows.append(f"种子 {t['seed']} · {score['parameters']:,} 个参数 · CPU 输出最大差 {score['cpu_reload_max_abs']:.3g} · 峰值显存分配 {r['peak_bytes']/1048576:.2f} MiB。")
        rows.append(f"在安装 PyTorch 和 Pillow 的环境运行 `python train.py experiment.json {file}`。"
                    f"推理使用 `python train.py --predict models-73.json {arch}`，末尾附加图片路径或一条带引号的文本。数字样本请使用黑底白字。"
                    "每次留出预测表可在 predictions-17.csv 和 predictions-73.csv 中核对，类别映射保存在模型的 classes。")
        return "\n".join(rows)
    if arch!="mlp":
        scores=[r["trials"][0]["scores"][1] for r in runs]
        details="每列单独编码，4 头自注意力与分类标记池化。" if arch=="transformer" else "32 维投影，逐块残差相加。"
        rows.append(f"\n{network} 使用 {plan['depth']} 个残差块，{scores[0]['parameters']:,} 个参数。{details}"
                    f"每批 {plan['batch_size']} 条，Adam 学习率 0.002，梯度范数上限 1。"
                    f"峰值显存分配 {max(r['peak_bytes'] for r in runs)/1048576:.2f} MiB。"
                    f"权重在 CPU 复载，留出集网络输出最大绝对差 {max(s['cpu_reload_max_abs'] for s in scores):.3g}。")
    rows.append("\n损失采样、留出索引与设备记录见 trial-17.json 和 trial-73.json。"
                "在安装对应 PyTorch 的环境运行 \x60python train.py experiment.json data.csv\x60 可重跑两个种子。")
    rows.append("模型权重及标准化参数保存在 models-17.json、models-73.json。"
                f"运行 \x60python train.py --predict models-17.json {arch}\x60 并按 columns 顺序在末尾追加各特征值，即可在 CPU 上预测。"
                "深层网络的 CPU 推理需要 PyTorch。"
                "使用 linear 可切换到线性模型。")
    return "\n".join(rows)
