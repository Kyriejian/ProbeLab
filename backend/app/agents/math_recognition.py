"""Isolated 3.12 worker for bounded image-to-LaTeX inference. No remote models."""
import base64
import json
import io
from pathlib import Path
import sys

if __name__=="__main__":
    base=Path(__file__).resolve().parents[3]/"runtime/math-py"
    sys.path.insert(0,str(base))
    from rapid_latex_ocr import LaTeXOCR
    from PIL import Image, ImageOps
    import numpy as np
    root=base/"rapid_latex_ocr/models"
    model=LaTeXOCR(image_resizer_path=root/"image_resizer.onnx",encoder_path=root/"encoder.onnx",
                   decoder_path=root/"decoder.onnx",tokenizer_json=root/"tokenizer.json")
    for png in json.load(sys.stdin.buffer):
        readings=[]
        try:
            raw=base64.b64decode(png,validate=True)
            with Image.open(io.BytesIO(raw)) as decoded:
                gray=ImageOps.autocontrast(decoded.convert("L"),cutoff=.2)
                ink=gray.point(lambda x:255 if x<190 else 0)
                bbox=ink.getbbox()
                if bbox:
                    gray=gray.crop(bbox)
                gray=ImageOps.expand(gray,10,255)
                alt=io.BytesIO()
                gray.convert("RGB").save(alt,format="PNG")
            for data in [raw,alt.getvalue()]:
                try:
                    np.random.seed(17)
                    result,_=model(data)
                    if result:
                        readings.append(result[:1024])
                except Exception:
                    continue
        except Exception:
            pass
        print(json.dumps({"latex":readings[0] if readings else "","readings":readings}),flush=True)
