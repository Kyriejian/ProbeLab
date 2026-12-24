"""Install selected local components into this checkout; never alter global Python."""
from pathlib import Path
import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/"runtime"
ENG="7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"


def install(folder,*requirements,cuda=False,python=None):
    target=RUNTIME/folder
    cmd=[shutil.which("uv") or "uv","pip","install","--python",python or sys.executable,"--system-certs",
         "--target",str(target),"--cache-dir",str(RUNTIME/"uvcache7"),"--link-mode","hardlink",
         "--only-binary",":all:","--default-index","https://pypi.org/simple"]
    if cuda:
        cmd+=["--index","https://download.pytorch.org/whl/cu130"]
    subprocess.run([*cmd,*requirements],cwd=ROOT,check=True)


def ocr():
    install("ocr-py","pypdfium2==5.15.2","rapidocr-onnxruntime==1.4.4","onnxruntime==1.32.0")
    install("tess-py","tesserocr==2.13.0")
    destination=RUNTIME/"tess-py"/"eng.traineddata"
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest()!=ENG:
            raise RuntimeError("Existing English language model differs; inspect it before updating.")
        return
    with urllib.request.urlopen("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata",timeout=90) as stream:
        data=stream.read(8*1024*1024)
    if hashlib.sha256(data).hexdigest()!=ENG:
        raise RuntimeError("Unexpected OCR language model digest.")
    with destination.open("xb") as writer:
        writer.write(data)


def math_ocr():
    from app.agents.lab_workers import math_python
    python=math_python()
    if not python:
        raise RuntimeError("Set up Python 3.12 with uv or place python3.12 on PATH first.")
    install("math-py","rapid-latex-ocr==0.0.9","tokenizers==0.21.4","requests==2.34.2",
            "chardet==5.2.0","onnxruntime==1.32.0",python=python)
    files={"decoder.onnx":"bd695497bf1b22279b7626f5916c79226e1e244c84355f8da7edfd2d921d0072",
           "encoder.onnx":"01bf5dc25539ca0cd5b1bd29296ea495977a6ba5f629dc4178277809d26e5e7d",
           "image_resizer.onnx":"e0b075c39700f64d50400f39c8fc186bbb3b5d84d31864008313f376603aca9d",
           "tokenizer.json":"1dc27b18d6a518d0d5ff3f4bb7bd98521fe80ad39e5b2a246d4109f1bb9d5019"}
    base=RUNTIME/"math-py/rapid_latex_ocr/models"
    base.mkdir(exist_ok=True)
    for name,digest in files.items():
        path=base/name
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise RuntimeError("Unexpected local model digest for "+name)
            continue
        url="https://github.com/RapidAI/RapidLaTeXOCR/releases/download/v0.0.0/"+name
        with urllib.request.urlopen(url,timeout=120) as response:
            data=response.read(100*1024*1024)
        if hashlib.sha256(data).hexdigest()!=digest:
            raise RuntimeError("Unexpected model digest for "+name)
        with path.open("xb") as f:
            f.write(data)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("component",choices=["ocr","cuda","math","all"])
    args=parser.parse_args()
    if args.component in ("ocr","all"):
        ocr()
    if args.component in ("cuda","all"):
        install("cuda-py","torch==2.10.0+cu130",cuda=True)
    if args.component in ("math","all"):
        math_ocr()
