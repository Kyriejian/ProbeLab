"""Install the optional local DOI matcher under runtime/optional-model (Windows x64)."""
import hashlib
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from app.agents import doi_review as local

REV = "9217f5db79a29953eb74d5343926648285ec7e67"
MODEL_URL = f"https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/{REV}/{local.MODEL.name}"
CPU_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13544/llama-b13544-bin-win-cpu-x64.zip"
CPU_SHA = "84ea40c234c8692b62bbb7d61db882b27820c6f43b32529416836f78645dbde8"


def obtain(url, path, size, digest):
    if path.exists():
        if local.digest(path).hex() != digest:
            raise ValueError(f"校验失败，保留现有文件 {path.name}")
        return
    with TemporaryDirectory(dir=local.ROOT) as tmp:
        stage = Path(tmp) / path.name
        checksum = hashlib.sha256()
        with urlopen(url, timeout=90) as response, stage.open("xb") as output:
            while data := response.read(1024 * 1024):
                checksum.update(data)
                output.write(data)
                if output.tell() > size:
                    raise ValueError("下载文件过大。")
        if stage.stat().st_size != size or checksum.hexdigest() != digest:
            raise ValueError("下载文件校验未通过。")
        stage.rename(path)


def main():
    if os.name != "nt" or os.environ.get("PROCESSOR_ARCHITECTURE","").upper() != "AMD64":
        raise SystemExit("可选组件仅支持 Windows x64。")
    local.ROOT.mkdir(exist_ok=True,parents=True)
    archive = local.ROOT / "llama-b13544.zip"
    if not local.CPU.exists():
        obtain(CPU_URL,archive,27730936,CPU_SHA)
        with TemporaryDirectory(dir=local.ROOT) as tmp, ZipFile(archive) as bundle:
            folder = Path(tmp)/"cpu"
            folder.mkdir()
            for name in bundle.namelist():
                if Path(name).name != name:
                    continue
                if name in {"llama-completion.exe","llama-completion-impl.dll","LICENSE-LLVM-OpenMP"} or (
                        name.endswith(".dll") and not name.endswith("-impl.dll") and name!="ggml-rpc.dll"):
                    with bundle.open(name) as source, (folder/name).open("xb") as out:
                        shutil.copyfileobj(source,out)
            folder.rename(local.CPU)
    obtain(MODEL_URL,local.MODEL,491400032,local.WEIGHTS)
    local.verify_installation()
    print("本机题录核验组件校验通过。")


if __name__ == "__main__":
    main()
