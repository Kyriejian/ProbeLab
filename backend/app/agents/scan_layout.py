"""Find aligned numeric regions independently of prose reading order. Local OCR worker only."""
import base64
import io
import re
import statistics

NUM=re.compile(r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?%?")


def bounds(block):
    xs,ys=zip(*block["box"])
    return min(xs),min(ys),max(xs),max(ys)


def regions(blocks,width):
    rows=[]
    for block in sorted(blocks,key=lambda b:bounds(b)[1]):
        left,top,right,bottom=bounds(block)
        text=block["text"]
        if len(NUM.findall(text))<2 or len(re.findall(r"[a-zA-Z]",text))>8 or "=" in text:
            continue
        height=max(1,bottom-top)
        for group in rows:
            a,b,c,d=group[-1]
            if 0<=top-d<=height*1.8 and min(c,right)-max(a,left)>0.35*min(c-a,right-left):
                group.append((left,top,right,bottom))
                break
        else:
            rows.append([(left,top,right,bottom)])
    for group in sorted(rows,key=len,reverse=True):
        if len(group)<3:
            continue
        left=min(r[0] for r in group)
        right=max(r[2] for r in group)
        # Column text on a scanned page often stops before the rightmost numeric cells.
        if left<width*.28 and right<width*.49:
            right=width*.49
        yield left-6,group[0][1]-6,right+6,group[-1][3]+6


def tokens(api,image,ocr):
    api.SetPageSegMode(ocr.PSM.SINGLE_BLOCK)
    api.SetImage(image)
    api.Recognize()
    it=api.GetIterator()
    level=ocr.RIL.WORD
    result=[]
    while it:
        box=it.BoundingBox(level)
        text=(it.GetUTF8Text(level) or "").strip()
        if box and text:
            result.append(dict(raw=text,score=round(it.Confidence(level)/100,3),box=list(box)))
        if not it.Next(level):
            break
    return result


def matrix(words):
    """Cluster by baseline, then by recurring x position. Never shift a missing cell left."""
    rows=[]
    for cell in sorted(words,key=lambda w:sum(w["box"][1::2])):
        v=cell["raw"].strip(" :|;").replace("−","-")
        if not NUM.fullmatch(v) or (cell["raw"].endswith(":") and "." not in v):
            continue
        l,t,r,b=cell["box"]
        cy=(t+b)/2
        if not rows or cy-rows[-1][0]>max(4,(b-t)*.65):
            rows.append((cy,[]))
        rows[-1][1].append(dict(**cell,value=v,x=(l+r)/2))
    rows=[row for _,row in rows if len(row)>=2]
    if not 3<=len(rows)<=200:
        return
    anchors=[]
    for w in sorted((w for row in rows for w in row),key=lambda w:w["x"]):
        if not anchors or w["x"]-statistics.median(anchors[-1])>max(10,(w["box"][3]-w["box"][1])*1.25):
            anchors.append([])
        anchors[-1].append(w["x"])
    centers=[statistics.median(xs) for xs in anchors if len(xs)>=max(3,.65*len(rows))]
    if not 2<=len(centers)<=24:
        return
    grid=[]
    for row in rows:
        cells=[None]*len(centers)
        for w in row:
            pos=min(range(len(centers)),key=lambda i:abs(centers[i]-w["x"]))
            if abs(centers[pos]-w["x"])<=max(10,(w["box"][3]-w["box"][1])*1.5):
                if cells[pos]:
                    return
                cells[pos]=w
        if sum(bool(c) for c in cells)>=len(centers)/2:
            grid.append(cells)
    if len(grid)>=3 and len(grid)*len(centers)<=1500:
        return grid


def extract(image,blocks,api,ocr,width,height,region=None):
    if __package__:
        from . import grid_reader
    else:
        import grid_reader
    sx,sy=image.width/width,image.height/height
    def crop(rect):
        l,t,r,b=rect
        coords=[max(0,int(l*sx)),max(0,int(t*sy)),min(image.width,int(r*sx)),min(image.height,int(b*sy))]
        return image.crop(coords),coords
    out={"render_size":list(image.size),"tables":[],"formulas":[]}
    boxes=list(regions(blocks,width))[:3] if api else []
    if region and region["kind"]=="table" and not api:
        raise ValueError("Numeric table OCR unavailable")
    if region and region["kind"]=="table" and api:
        boxes=[region["rect"]]
    for box in boxes:
        cropped,coords=crop(box)
        if region and region["kind"]=="table":
            table=grid_reader.grid(cropped,api,ocr)
            if table:
                out["tables"].append(dict(box=coords,**table))
                continue
        words=tokens(api,cropped,ocr)
        grid_reader.retry_numbers(api,ocr,cropped,words,NUM)
        cells=matrix(words)
        if cells:
            out["tables"].append(dict(box=coords,cells=cells,review=True))
    candidates=[]
    for block in blocks:
        text=block["text"]
        tail=re.split(r"[:：]",text)[-1].strip()
        if len(tail)<=110 and re.match(r"^[a-zA-ZΑ-ω][\w^_() .,*/+-]{0,15}\s*(?:=|≈|≤|≥)",tail):
            candidates.append((bounds(block),text,tail))
    if region and region["kind"]=="formula":
        candidates=[(region["rect"],"","")]
    for box,text,tail in candidates[:3]:
        l,t,r,b=box
        cropped,coords=crop((l-3,t-3,r+3,b+3))
        if tail!=text.strip() and api:
            cuts=[w["box"][2] for w in tokens(api,cropped,ocr) if w["raw"].endswith((":", "："))]
            if cuts and cuts[-1]<cropped.width-20:
                coords[0]+=cuts[-1]+2
                cropped=image.crop(coords)
        buff=io.BytesIO()
        cropped.save(buff,format="PNG")
        if buff.tell()<=196608:
            out["formulas"].append(dict(box=coords,text=tail,review=True,
                png=base64.b64encode(buff.getvalue()).decode("ascii")))
    return out
