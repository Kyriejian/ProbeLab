"""Offline OCR worker. PDF bytes enter via stdin and never become executable input."""
import json
import re
from pathlib import Path
import sys


def english_lines(api,image,level):
    api.SetImage(image)
    text=api.GetUTF8Text()
    if not text.strip() or api.MeanTextConf()<65:
        return []
    it=api.GetIterator()
    rows=[]
    while it:
        box=it.BoundingBox(level)
        line=(it.GetUTF8Text(level) or "").strip()
        if box and line:
            x,y,x2,y2=box
            rows.append({"text":line,"score":round(it.Confidence(level)/100,4),
                         "box":[[x,y],[x2,y],[x2,y2],[x,y2]]})
        if not it.Next(level):
            break
    return rows


if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"runtime"/"ocr-py"))
    import pypdfium2 as pdfium
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import scan_layout
    from rapidocr_onnxruntime import RapidOCR
    engine=RapidOCR(intra_op_num_threads=3,inter_op_num_threads=1)
    tess=Path(__file__).resolve().parents[3]/"runtime"/"tess-py"
    english=None
    if (tess/"eng.traineddata").is_file():
        try:
            sys.path.insert(0,str(tess))
            import tesserocr
            english=tesserocr.PyTessBaseAPI(path=str(tess),lang="eng")
        except (ImportError,RuntimeError,OSError):
            pass
    doc=pdfium.PdfDocument(sys.stdin.buffer.read())
    spec=json.loads(sys.argv[1])
    options=spec if isinstance(spec,dict) else {}
    for n in options.get("pages",spec):
        page=doc[n-1]
        try:
            w,h=page.get_size()
            if min(w,h)<1 or max(w,h)>100000:
                raise ValueError("页面尺寸超出 OCR 支持范围。")
            bitmap=page.render(scale=min(3,1920/max(w,h)))
            try:
                width,height=bitmap.width,bitmap.height
                image=bitmap.to_pil().convert("RGB")
                result,_=engine(image)
            finally:
                bitmap.close()
            blocks=[{"text":str(t),"score":round(float(score),4),
                     "box":[[int(x),int(y)] for x,y in box]} for box,t,score in (result or [])]
            name="RapidOCR"
            content=" ".join(b["text"] for b in blocks)
            if english and len(re.findall("[一-鿿]",content))<max(5,len(content)//90):
                try:
                    english.SetPageSegMode(tesserocr.PSM.AUTO)
                    alt=english_lines(english,image,tesserocr.RIL.TEXTLINE)
                    if alt and sum(len(b["text"]) for b in alt)>=len(content)*0.85:
                        blocks,name=alt,"Tesseract English"
                except (RuntimeError,ValueError,TypeError):
                    pass
            row={"page":n,"blocks":blocks,"width":width,"height":height,"engine":name}
            region=None
            if options.get("page")==n:
                region=dict(kind=options["kind"],rect=[round(d*v/100) for d,v in
                    zip([width,height,width,height],options["rect"])])
            if region or any("=" in b["text"] or "≈" in b["text"] for b in blocks) or next(scan_layout.regions(blocks,width),None):
                try:
                    bitmap=page.render(scale=min(9,4070/max(w,h)))
                    try:
                        high=bitmap.to_pil().convert("RGB")
                    finally:
                        bitmap.close()
                    row["layout"]=scan_layout.extract(high,blocks,english,tesserocr if english else None,width,height,region)
                except Exception:
                    row["layout_error"]=True
            if len(blocks)>2500 or sum(len(r["text"]) for r in blocks)>70000:
                raise ValueError("页面文本量超出 OCR 处理上限。")
        except Exception:
            row={"page":n,"blocks":[],"error":True}
        finally:
            page.close()
        print(json.dumps(row,ensure_ascii=True),flush=True)
    doc.close()
    if english:
        english.End()
