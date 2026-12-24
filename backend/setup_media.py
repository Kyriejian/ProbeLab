"""Install the four pinned public PDF and data files used by the two optional demos."""
from pathlib import Path
from urllib.request import urlopen
import hashlib

from app.agents.media_data import CASES

SOURCES={
    "imagecnn":"https://archive.ics.uci.edu/static/public/80/optical+recognition+of+handwritten+digits.zip",
    "textcnn":"https://archive.ics.uci.edu/static/public/331/sentiment+labelled+sentences.zip",
}


def fetch(destination,url,digest):
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest()!=digest:
            raise ValueError("Existing file differs from the reference. Inspect "+destination.name)
        return
    with urlopen(url,timeout=100) as stream:
        data=stream.read(2_000_001)
    if len(data)>2_000_000 or hashlib.sha256(data).hexdigest()!=digest:
        raise ValueError("Public version changed. Inspect "+destination.name)
    with destination.open("xb") as f:
        f.write(data)


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]/"runtime/round9-public"
    root.mkdir(parents=True,exist_ok=True)
    for key,(paper,h1,archive,h2,url,source) in CASES.items():
        fetch(root/paper,url,h1)
        fetch(root/archive,SOURCES[key],h2)
        print(key,"verified")
