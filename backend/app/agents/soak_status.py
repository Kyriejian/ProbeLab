"""Read-only progress of the current isolated day test. Never expose user paths or data."""
from datetime import datetime
import json
import re
import time

from ..config import APP_ROOT


def clean_stop(data):
    return (data.get("reason")=="stop_requested" and data.get("disabled") is True
            and not any(r.get("error") for r in data["cycles"]))


def latest(base=None,now=None):
    root=base or APP_ROOT/"runtime/live-tests"
    now=time.time() if now is None else now
    try:
        files=[p for p in root.glob("r9-day-*/verification.json")
               if re.fullmatch("r9-day-[a-f0-9]{8}",p.parent.name)
               and p.resolve().is_relative_to(root.resolve()) and p.stat().st_size<200000]
        if not files:
            return None
        data=json.loads(max(files,key=lambda p:p.stat().st_mtime).read_bytes())
        if data.get("accelerated") is not False:
            return None
        at=datetime.fromisoformat(data["utc"]).timestamp()
        elapsed=float(data["seconds"])
        records=data["cycles"]
        status=data["status"]
        if status not in ("running","failed","passed","stopped"):
            return None
        if status=="stopped" or data.get("reason")=="stop_requested":
            status="stopped" if clean_stop(data) else "failed"
        if status=="running" and now-at>150:
            status="stale"
        if status=="passed" and (elapsed<86400 or data.get("awake_seconds",elapsed)<86400 or len(records)!=25
                                 or not data.get("disabled") or data["max_gap"]>150):
            status="failed"
        return dict(status=status,elapsed=elapsed,updated=at,max_gap=float(data["max_gap"]),cycles=len(records),
            stopped=bool(data.get("disabled")),awake=data.get("awake_seconds"),
            errors=sum(bool(r.get("error")) for r in records),
            offline=sum(r.get("source")=="verified_local" for r in records),
            online=sum(r.get("source")=="online" for r in records),
            audit=sum(r.get("audit",{}).get("valid",0) for r in records),
            earliest_end=datetime.fromisoformat(data["earliest_end"]).timestamp())
    except (OSError,ValueError,KeyError,AttributeError,TypeError,OverflowError):
        return None
