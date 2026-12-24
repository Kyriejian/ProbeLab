"""Replay the actual seed-73 predictions against a clearly labelled internal PDF fixture."""
import io
import json
import os
from pathlib import Path
import sys
import uuid

import live_lab7 as lab


def sheet(value):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    writer=PdfWriter()
    page=writer.add_blank_page(width=612,height=792)
    font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),
                           NameObject("/BaseFont"):NameObject("/Helvetica")})
    page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):font})})
    stream=DecodedStreamObject()
    text=("BT /F1 13 Tf 40 735 Td (Internal validation fixture - no publication) Tj "
          "0 -30 Td (Results on the seed 73 held-out data. Tabular Transformer.) Tj "
          f"0 -24 Td (Accuracy = {value:.5f}%) Tj ET")
    stream.set_data(text.encode())
    page[NameObject("/Contents")]=writer._add_object(stream)
    buffer=io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


if __name__=="__main__":
    base=lab.ROOT/"runtime/live-tests"
    out=base/("r8-metrics-"+uuid.uuid4().hex[:8])
    out.mkdir()
    lab.out=out
    print(out,flush=True)
    os.environ.update(DEEPLAB_DATA_DIR=str(out),TMP=str(out),TEMP=str(out))
    sys.path.insert(0,str(lab.ROOT/"runtime/cuda-py"))
    from app import config
    if (config.DATA_ROOT!=out or not config.CONFIG_PATH.resolve().is_relative_to(out) or config.CONFIG_PATH.exists()
            or not Path(config.AppConfig().default_workspace).resolve().is_relative_to(out)):
        raise RuntimeError("Isolated project required")
    import torch
    from app.main import app
    from app.agents import train_table
    from fastapi.testclient import TestClient
    torch.set_num_threads(2)
    source=max(base.glob("r8-transformer-*/verification.json"),key=lambda p:p.stat().st_mtime)
    root=(source.parent/json.loads(source.read_bytes())["artifacts"]).resolve()
    assert root.is_relative_to(source.parent)
    plan=json.loads((root/"experiment.json").read_bytes())
    x,y,info=train_table.parse((root/"data.csv").read_bytes(),plan)
    trial=json.loads((root/"trial-73.json").read_bytes())["trials"][0]
    weights=json.loads((root/"models-73.json").read_bytes())
    with torch.no_grad():
        model=train_table.restore(weights,"transformer")
        ids=trial["test_indices"]
        inputs=(torch.tensor([x[j] for j in ids])-torch.tensor(weights["mean"]))/torch.tensor(weights["std"])
        labels=model(inputs).argmax(1).tolist()
    raw="y_true,y_pred\n"+"".join(f"{y[j]},{k}\n" for j,k in zip(ids,labels,strict=True))
    expected=trial["scores"][1]["value"]
    with TestClient(app) as client:
        entry,p,cwd=lab.launch(client,dict(method="auto",paper="internal.pdf",data="holdout.csv"),False,
                                {"internal.pdf":sheet(expected),"holdout.csv":raw.encode()})
        assert p["experiment"]["method"]=="accuracy_pct" and p["comparison"]["accepted"]
        assert abs(p["comparison"]["observed"]-expected)<1e-10
        entry.update(internal_fixture=True,source=source.parent.name,seed=73,n=len(ids),comparison=p["comparison"])
        lab.save(out/"verification.json",entry)
        print(entry)
