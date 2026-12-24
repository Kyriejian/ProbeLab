"""Live isolated, public-data only. Validate both seeds and prediction files."""
import json
import os
import sys
import uuid

import live_lab7 as lab

if __name__=="__main__":
    arch=sys.argv[1]
    assert arch in ("imagecnn","textcnn")
    auto="--auto" in sys.argv
    out=lab.ROOT/"runtime/live-tests"/("r9-"+("auto-" if auto else "")+arch+"-"+uuid.uuid4().hex[:8])
    out.mkdir()
    lab.out=out
    os.environ.update(DEEPLAB_DATA_DIR=str(out),TMP=str(out),TEMP=str(out))
    print(out,flush=True)
    from app import config
    if (config.DATA_ROOT!=out or config.CONFIG_PATH.exists() or not config.CONFIG_PATH.resolve().is_relative_to(out)
            or not lab.Path(config.AppConfig().default_workspace).resolve().is_relative_to(out)):
        raise RuntimeError("Expected isolated workspace")
    from app.main import app
    from app.agents import replicate_stats,media_data,train_media
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        spec=dict(method="demo",device="cuda",architecture=arch,epochs=10 if arch=="imagecnn" else 12)
        uploads=None
        if auto:
            import io,zipfile
            from PIL import Image
            pdf,raw,*_=media_data.fixture(arch)
            name="reviews.csv"
            if arch=="imagecnn":
                name="digits.zip"
                # Re-encode a bounded subset of existing digit samples as labelled PNGs.
                subset=io.BytesIO()
                with zipfile.ZipFile(subset,"w") as package:
                    for i,row in enumerate(raw.decode().splitlines()[1:501]):
                        pix=row.split(",")
                        stream=io.BytesIO()
                        Image.frombytes("L",(8,8),bytes(round(int(x)*255/16) for x in pix[:64])).save(stream,format="PNG")
                        package.writestr(pix[64]+f"/{i}.png",stream.getvalue())
                raw=subset.getvalue()
            spec=dict(method="auto",device="cuda",epochs=10,media_probe=True,paper="study.pdf",data=name,ocr="off")
            uploads={"study.pdf":pdf,name:raw}
        entry,p,cwd=lab.launch(client,spec,True,uploads)
        assert entry["resumed"] and entry["review"]==["REVISE","PASS"] and len(entry["tasks"])==6
        folder=cwd/p["document"]["folder"]
        assert (folder/"train.py").read_bytes()==lab.Path(train_media.__file__).read_text(encoding="utf8").encode()
        assert p["experiment"]["architecture"]==arch
        if auto:
            entry["evidence_terms"]=json.loads((folder/"protocol.json").read_bytes())["media_evidence"]
        rows,profile=train_media.samples((folder/("data.zip" if p["experiment"]["input"]=="zip" else "data.csv")).read_bytes(),p["experiment"])
        entry.update(spec=spec,profile=profile,trials=[])
        for seed in (17,73):
            v=json.loads((folder/f"trial-{seed}.json").read_bytes())
            assert v["device"]=="cuda:0" and v["peak_bytes"]>0
            trial=v["trials"][0]
            main=trial["scores"][1]
            train,test=train_media.split(rows,seed)
            assert set(train).isdisjoint(test) and trial["test_indices"]==test
            weights=json.loads((folder/f"models-{seed}.json").read_bytes())
            assert weights["classes"]==sorted(set(r[1] for r in rows))
            if arch=="textcnn":
                assert set(weights["vocab"])<=set(w for j in train for w in rows[j][0])
            raw=(folder/f"predictions-{seed}.csv").read_bytes()
            for key in ("accuracy_pct","macro_f1"):
                plan=dict(columns=["y_true","y_pred"],delimiter=",",method=key,data_sha256=train_media.digest(raw))
                ref=main["value" if key=="accuracy_pct" else key]
                for check in (False,True):
                    assert abs(replicate_stats.compute(raw,plan,check)["value"]-ref)<1e-6
            entry["trials"].append(dict(seed=seed,gpu=v["gpu"],n_train=len(train),n_test=len(test),
                accuracy=main["value"],macro_f1=main["macro_f1"],linear=trial["scores"][0]["value"],
                cpu_difference=main["cpu_reload_max_abs"],parameters=main["parameters"],peak_bytes=v["peak_bytes"]))
        lab.save(out/"verification.json",entry)
        print(entry)
