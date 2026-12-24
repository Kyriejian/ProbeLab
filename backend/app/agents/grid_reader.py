"""Second look at malformed numerals and detection of ruled tables. OCR environment only."""
from collections import Counter
import re


def retry_numbers(api,ocr,image,words,number):
    from PIL import ImageOps
    budget=16
    try:
        api.SetPageSegMode(ocr.PSM.SINGLE_WORD)
        api.SetVariable("tessedit_char_whitelist","0123456789.-+")
        for word in words:
            raw=word["raw"].strip(" :|;")
            if (not budget or number.fullmatch(raw) or len(raw)>18 or len(re.findall(r"\d",raw))<2
                    or not re.fullmatch(r"[\d.,+\-]+",raw)):
                continue
            x,y,r,b=word["box"]
            if b-y<7 or r-x>420:
                continue
            budget-=1
            pad=max(2,round((b-y)*.16))
            img=image.crop((x,max(y-pad,0),r,min(b+pad,image.height))).convert("L")
            choices=[]
            for threshold in (0,110,145,175,205):
                view=img.point(lambda v:255 if v>threshold else 0) if threshold else img
                view=view.resize((view.width*2,view.height*2))
                api.SetImage(ImageOps.expand(view,border=8,fill=255))
                v=api.GetUTF8Text().strip()
                conf=api.MeanTextConf()
                if number.fullmatch(v) and conf>=60 and v.startswith("-")==raw.startswith("-"):
                    choices.append((v,conf))
            word["alternatives"]=choices
            if choices:
                best,n=Counter(v for v,c in choices).most_common(1)[0]
                if n>=3 and n>len(choices)/2:
                    word.update(original=word["raw"],raw=best,review=True,votes=n,
                                score=min(c for v,c in choices if v==best)/100)
    finally:
        api.SetVariable("tessedit_char_whitelist","")
        api.SetPageSegMode(ocr.PSM.AUTO)


def grid(image,api,ocr):
    """Use border coverage, not numeric content, to infer spans in a selected rectangular table."""
    import numpy as np
    import cv2
    gray=np.asarray(image.convert("L"))
    h,w=gray.shape
    if min(h,w)<50:
        return
    bw=cv2.adaptiveThreshold(gray,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,25,10)
    def strokes(length,vertical):
        kernel=(1,length) if vertical else (length,1)
        return cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,kernel))
    hor,ver=strokes(max(w//10,25),False),strokes(max(h//10,20),True)
    def centers(a):
        ids=np.where(a>.42)[0]
        if not len(ids):
            return []
        return [int(np.median(g)) for g in np.split(ids,np.where(np.diff(ids)>4)[0]+1)]
    xs=centers(np.mean(ver>0,axis=0))
    ys=centers(np.mean(hor>0,axis=1))
    cols,rows=len(xs)-1,len(ys)-1
    if not (2<=cols<=20 and 2<=rows<=80 and cols*rows<=180):
        return
    if min(np.diff(xs))<12 or min(np.diff(ys))<12:
        return
    def edge(i,j,vertical):
        x,y=xs[j],ys[i]
        line=(ver[y+3:ys[i+1]-3,max(x-3,0):x+4] if vertical else
              hor[max(y-3,0):y+4,x+3:xs[j+1]-3].T)
        return np.any(line>0,axis=1).mean()>.55
    cells=[[None]*cols for _ in range(rows)]
    spans=[]
    taken=set()
    api.SetPageSegMode(ocr.PSM.SINGLE_LINE)
    for i in range(rows):
        for j in range(cols):
            if (i,j) in taken:
                continue
            right=j+1
            while right<cols and not edge(i,right,True):
                right+=1
            down=i+1
            while down<rows and not any(edge(down,k,False) for k in range(j,right)):
                down+=1
            ids={(y,x) for y in range(i,down) for x in range(j,right)}
            if taken.intersection(ids):
                return
            taken.update(ids)
            box=[xs[j]+3,ys[i]+3,xs[right]-3,ys[down]-3]
            tile=image.crop(box)
            api.SetImage(tile)
            v=" ".join(api.GetUTF8Text().split())[:140]
            if v:
                cells[i][j]=dict(raw=v,value=v,score=api.MeanTextConf()/100,box=box,review=True)
            if right-j>1 or down-i>1:
                spans.append(dict(row=i+1,column=j+1,rowspan=down-i,colspan=right-j))
    if sum(c is not None for row in cells for c in row)<2:
        return
    return {"cells":cells,"spans":spans,"grid_x":xs,"grid_y":ys,"review":True,"kind":"ruled"}
