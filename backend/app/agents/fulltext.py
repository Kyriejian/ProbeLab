"""Page-preserving PDF ingestion. Remote documents are requested only from fixed public origins."""
from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from urllib.parse import quote

import httpx
from pypdf import PdfReader

from ..files.workspace_fs import resolve_safe_path
from .literature import _doi

PAPER = "https://journal.r-project.org/articles/RJ-2022-020/RJ-2022-020.pdf"
DATA = "https://raw.githubusercontent.com/allisonhorst/palmerpenguins/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv"
PDF_HASH = "ee079287d02c2222e73c71badd311beaa3f73bb0caaab3780aa8beb54e3d693c"
CSV_HASH = "f204db2c753b0937caac3cb35258562c14f073e4bbc76be24b4c51ce22767a93"
MAX_PDF=32*1024*1024
MAX_PAGES=250


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def load_input(executor, path, maximum=MAX_PDF):
    file=resolve_safe_path(executor.workspace_root,path)
    if not file.is_file() or file.stat().st_size>maximum:
        raise ValueError("找不到文件或文件过大。PDF 最大 32 MiB，表格最大 16 MiB。")
    with file.open("rb") as f:
        raw=f.read(maximum+1)
    if not raw or len(raw)>maximum:
        raise ValueError("文件为空或超过大小限制。")
    return raw


def normalize(value):
    text=unicodedata.normalize("NFKC",value).replace("\x00","").replace("\u00ad","")
    return " ".join(re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])","",text).split())


def extract(raw,allow_scans=False):
    if b"%PDF-" not in raw[:1024] or len(raw)>MAX_PDF:
        raise ValueError("没有取得有效的 PDF，请上传可阅读的全文文件。")
    try:
        reader=PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF 已加密，请使用你有权阅读的解锁版本。")
        if not 1<=len(reader.pages)<=MAX_PAGES:
            raise ValueError(f"当前支持 1 到 {MAX_PAGES} 页全文，请按章节拆分。")
        pages=[]
        length=0
        for idx,page in enumerate(reader.pages,1):
            text=normalize(page.extract_text() or "")
            length+=len(text)
            if length>2_500_000:
                raise ValueError("全文超过 250 万字符，请拆分。")
            pages.append({"page":idx,"text":text,"chars":len(text)})
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF 解析失败，请检查文件完整性。") from exc
    if length<60 and not allow_scans:
        raise ValueError("PDF 缺少可提取的正文，扫描件请先进行 OCR。")
    return pages


async def read_pages(raw,mode="auto",on_event=None,region=None):
    import asyncio
    from . import lab_workers
    if mode=="off":
        return await asyncio.to_thread(extract,raw)
    pages=await asyncio.to_thread(extract,raw,True)
    if region and region["page"]>len(pages):
        raise ValueError("指定识别区域的页码超过 PDF 总页数。")
    todo=[r["page"] for r in pages if mode=="all" or r["chars"]<60 or (region and r["page"]==region["page"])]
    if todo and (lab_workers.installed("ocr") or mode=="all" or region):
        if len(todo)>80:
            raise ValueError("每次最多识别 80 个扫描页，请拆分后导入。")
        results=await lab_workers.execute("ocr",dict(pages=todo,**region) if region else todo,raw,90+45*len(todo),on_event)
        if [x["page"] for x in results]!=todo:
            raise ValueError("OCR 返回页码不完整。")
        from . import scan_export
        await scan_export.recognize(results,region)
        for row in results:
            item=pages[row["page"]-1]
            text=normalize(" ".join(b["text"] for b in row["blocks"]))
            item["ocr"]=row
            if text and (mode=="all" or len(text)>item["chars"]):
                item.update(source="ocr",text=text,chars=len(text),native_text=item["text"])
    if sum(r["chars"] for r in pages)>2500000:
        raise ValueError("识别全文超过 250 万字符，请拆分。")
    if not any(r["text"] for r in pages):
        raise ValueError("未取得文字，请检查扫描清晰度和 OCR 组件。")
    return pages


async def remote_url(identifier):
    key=identifier.strip()
    match=re.fullmatch(r"(?:https://arxiv\.org/(?:abs|pdf)/|arxiv:)?(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?",key,re.I)
    if match:
        return f"https://arxiv.org/pdf/{match[1]}"
    doi=_doi(key)
    rj=re.fullmatch(r"10\.32614/(rj-\d{4}-\d{3})",doi,re.I) or re.fullmatch(
        r"https://journal\.r-project\.org/articles/(RJ-\d{4}-\d{3})/(?:\1\.pdf)?",key,re.I)
    if rj:
        ref=rj[1].upper()
        return f"https://journal.r-project.org/articles/{ref}/{ref}.pdf"
    if not doi or not re.fullmatch(r"10\.\d{4,9}/[A-Za-z0-9._()/;:+-]+",doi):
        raise ValueError("请输入 DOI、arXiv 编号或对应链接，也可直接上传 PDF。")
    async with httpx.AsyncClient(timeout=18) as client:
        res=await client.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query":'DOI:"'+doi+'" AND OPEN_ACCESS:Y',"format":"json","pageSize":3})
        res.raise_for_status()
        for item in res.json().get("resultList",{}).get("result",[]):
            pmc=item.get("pmcid") or ""
            if (_doi(item.get("doi"))==doi and re.fullmatch(r"PMC\d+",pmc)
                    and item.get("isOpenAccess")=="Y" and item.get("hasPDF")=="Y"):
                return "https://europepmc.org/articles/"+quote(pmc)+"?pdf=render"
    raise ValueError("公开索引未提供可读取的开放 PDF，请上传你有权使用的全文。")


async def download(url, limit=MAX_PDF):
    permitted={"journal.r-project.org","arxiv.org","europepmc.org","www.ebi.ac.uk","raw.githubusercontent.com"}
    async with httpx.AsyncClient(timeout=30,follow_redirects=False) as client:
        for _ in range(4):
            address=httpx.URL(url)
            if (address.scheme!="https" or address.host not in permitted or address.port not in (None,443)
                    or address.username or address.password):
                raise ValueError("全文链接跳转到了未支持的站点，请直接上传 PDF。")
            async with client.stream("GET",address) as response:
                if response.is_redirect and response.headers.get("location"):
                    url=str(address.join(response.headers["location"]))
                    continue
                response.raise_for_status()
                chunks=bytearray()
                async for piece in response.aiter_bytes(65536):
                    if len(chunks)+len(piece)>limit:
                        raise ValueError("下载文件过大。")
                    chunks.extend(piece)
                return bytes(chunks)
    raise ValueError("全文跳转次数过多。")


def locate(pages, query, focus=0):
    """Score physical pages, then retain an anchored window, not a generated citation."""
    if focus>len(pages):
        raise ValueError("指定页码超出 PDF 范围。")
    words=list(dict.fromkeys(re.findall(r"[\w]{2,}(?:\.\d+)?",normalize(query).casefold())))[:20]
    windows=[]
    for page in pages:
        if focus and page["page"]!=focus:
            continue
        text=page["text"]
        if not text:
            continue
        lower=text.casefold()
        hits=[(lower.find(word),min(lower.count(word),5)) for word in words if word in lower]
        score=sum(5+n for pos,n in hits)
        offset=lower.find(normalize(query).casefold()) if query else 0
        if offset>=0 and query:
            score+=1000
        if offset<0:
            offset=min((pos for pos,n in hits),default=0)
        begin=max(0,offset-100)
        if score or not query or focus:
            windows.append({"page":page["page"],"offset":begin,"score":score,"text":text[begin:begin+330]})
    return sorted(windows,key=lambda x:(-x["score"],x["page"]))[:6]
