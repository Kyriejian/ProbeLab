"""OCR of a deterministic test card with a merged header. No external files."""
import json
from pathlib import Path
import sys
import uuid

ROOT=Path(__file__).resolve().parents[2]
if __name__=="__main__":
    sys.path[:0]=[str(ROOT/"runtime"/"ocr-py"),str(ROOT/"runtime"/"tess-py"),str(ROOT/"backend")]
    import tesserocr
    from PIL import Image,ImageDraw,ImageFont
    from app.agents import grid_reader,scan_export
    out=ROOT/"runtime/live-tests"/("r9-table-"+uuid.uuid4().hex[:8])
    out.mkdir()
    print(out,flush=True)
    img=Image.new("L",(960,520),255)
    draw=ImageDraw.Draw(img)
    font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",40)
    for i in range(6):
        draw.line((30,35+90*i,930,35+90*i),fill=0,width=4)
    for i in range(4):
        draw.line((30+300*i,125 if i==2 else 35,30+300*i,485),fill=0,width=4)
    rows=[["Group","Scores",None],["Model","Trial 1","Trial 2"],["Linear","81.35","82.90"],
          ["CNN","93.25","94.78"],["Hybrid","92.40","95.80"]]
    for i,row in enumerate(rows):
        for j,v in enumerate(row):
            if v:
                draw.text((630 if (i,j)==(0,1) else 180+300*j,80+90*i),v,font=font,fill=0,anchor="mm")
    img.save(out/"test-card.png")
    with tesserocr.PyTessBaseAPI(path=str(ROOT/"runtime/tess-py"),lang="eng") as api:
        t=grid_reader.grid(img,api,tesserocr)
    assert t and t["spans"]==[dict(row=1,column=2,rowspan=1,colspan=2)]
    scan_export.export([dict(page=1,ocr=dict(layout=dict(tables=[t])))],None,"",lambda n,b:(out/n).write_bytes(b))
    predicted=[[c and c["value"] for c in r] for r in t["cells"]]
    hits=sum(a==b for actual,read in zip(rows,predicted) for a,b in zip(actual,read) if a)
    result=dict(artificial=True,matches=hits,nonempty=14,spans=t["spans"],recognized=predicted)
    print(result)
    (out/"verification.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    assert hits>=11
