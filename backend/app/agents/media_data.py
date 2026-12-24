"""Versioned, local-only public fixtures. Neither article trains on these fixtures."""
import csv
import io
from pathlib import Path
import zipfile

from ..config import APP_ROOT
from .fulltext import checksum

CASES={
    "imagecnn":(
        "vision.pdf","51b5de45eb0b558b19c3affe49503cff50cb170a32de602983d6e2ec286942a7",
        "digits.zip","0d7b054fea010270e9b3f06411c654c5e59547732ad626381980baffe0a23fb0",
        "https://openaccess.thecvf.com/content_cvpr_2016/papers/He_Deep_Residual_Learning_CVPR_2016_paper.pdf",
        "https://archive.ics.uci.edu/dataset/80/optical+recognition+of+handwritten+digits"),
    "textcnn":(
        "text.pdf","a996da85e0abf6bb1a16cebbb82137af5ca8c16cadc81bc41358829a3687a6cf",
        "sentiment.zip","afc26626d710899948693e1a61405dce197f57ffa719fa1130d346b4cc095343",
        "https://aclanthology.org/D14-1181.pdf",
        "https://archive.ics.uci.edu/dataset/331/sentiment+labelled+sentences"),
}


def fixture(name):
    paper,h1,archive,h2,url,source=CASES[name]
    folder=APP_ROOT/"runtime/round9-public"
    def checked(filename,sha):
        path=folder/filename
        if not path.is_file() or path.stat().st_size>2_000_000:
            raise ValueError("缺少样本，请先下载第九轮固定版本。")
        raw=path.read_bytes()
        if checksum(raw)!=sha:
            raise ValueError("文件与固定版本不匹配。")
        return raw
    pdf=checked(paper,h1)
    buf=io.StringIO()
    writer=csv.writer(buf)
    with zipfile.ZipFile(io.BytesIO(checked(archive,h2))) as z:
        if name=="imagecnn":
            writer.writerow([f"p{i}" for i in range(64)]+["label","split"])
            for file,part in (("optdigits.tra","train"),("optdigits.tes","test")):
                for row in csv.reader(io.StringIO(z.read(file).decode("ascii"))):
                    writer.writerow(row+[part])
        else:
            writer.writerow(["text","label"])
            for source_name in ["amazon_cells","imdb","yelp"]:
                for line in z.read("sentiment labelled sentences/"+source_name+"_labelled.txt").decode("utf-8-sig").split("\n"):
                    line=line.rstrip("\r")
                    if line.strip():
                        writer.writerow(line.rsplit("\t",1))
    return pdf,buf.getvalue().encode(),url,source
