"""Bounded, cancellable jobs for the two installed lab programs."""
import asyncio
import json
import os
import sys
import shutil
from pathlib import Path
from weakref import WeakKeyDictionary

from .. import config as app_config
from ..config import APP_ROOT, IS_FROZEN, resolve_external_python

_pools=WeakKeyDictionary()


def math_python():
    override = os.environ.get("PROBELAB_MATH_PYTHON", "").strip()
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path)
    for candidate in ("python3.12", "python3.11", "python3"):
        found = shutil.which(candidate)
        if found:
            return found
    return resolve_external_python()


def installed(kind):
    if kind=="math":
        return bool(math_python()) and (APP_ROOT/"runtime/math-py/rapid_latex_ocr/models/decoder.onnx").is_file()
    if IS_FROZEN and not resolve_external_python():
        return False
    return (APP_ROOT/"runtime"/("ocr-py/rapidocr_onnxruntime" if kind=="ocr" else "cuda-py/torch")).is_dir()


async def execute(kind,params,raw,timeout,on_event=None):
    filename={"ocr":"ocr_pages.py","training":"train_table.py","math":"math_recognition.py"}[kind]
    if kind=="training" and params.get("architecture") in ("imagecnn","textcnn"):
        filename="train_media.py"
    if not installed(kind):
        if IS_FROZEN:
            raise ValueError(
                "当前为便携版独立环境，未安装本机外部 Python 或可选 OCR / PyTorch(CUDA) 扩展，不能启动该计算组件。"
            )
        raise ValueError("未安装本地 OCR 组件。" if kind=="ocr" else "未安装 PyTorch 训练环境。")
    worker_py = math_python() if kind=="math" else resolve_external_python()
    if not worker_py:
        raise ValueError("未检测到可用的外部 Python 解释器（便携版已禁止递归启动主程序）。")
    lock=_pools.setdefault(asyncio.get_running_loop(),{}).setdefault(kind,asyncio.Lock())
    async with lock:
        root=app_config.RUNTIME_DIR/"lab-temp"
        root.mkdir(parents=True,exist_ok=True)
        env={k:os.environ[k] for k in ("SystemRoot","WINDIR","PATH","PROGRAMFILES","SystemDrive") if k in os.environ}
        env.update(TMP=str(root),TEMP=str(root),CUDA_CACHE_PATH=str(root/"cuda"),OMP_NUM_THREADS="3",
                   TORCHINDUCTOR_CACHE_DIR=str(root/"inductor"),TORCH_HOME=str(root/"torch"),USERNAME="deeplab")
        proc=await asyncio.create_subprocess_exec(worker_py,"-I","-B",str(Path(__file__).with_name(filename)),
            *(["--worker"] if kind=="training" else []),
            json.dumps(params,ensure_ascii=True,separators=(",",":")),cwd=root,env=env,
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,
            limit=8*1024*1024)
        try:
            rows=[]
            size=0
            async with asyncio.timeout(timeout):
                proc.stdin.write(raw)
                await proc.stdin.drain()
                proc.stdin.close()
                async for line in proc.stdout:
                    size+=len(line)
                    if size>32*1024*1024:
                        raise ValueError("任务结果超过 32 MiB，请分批运行。")
                    row=json.loads(line)
                    if row.get("failure"):
                        raise ValueError(str(row["failure"])[:250])
                    if on_event:
                        on_event(row)
                    if not row.get("progress"):
                        rows.append(row)
                if await proc.wait() or not rows:
                    raise ValueError("本机运行组件未成功返回，请检查依赖或设备状态。")
                return rows
        except TimeoutError as exc:
            raise ValueError("本机任务超时，请减少页数或样本量。") from exc
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
