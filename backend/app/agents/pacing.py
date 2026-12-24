"""Share a request start clock and provider cooldown across runs on one server."""
from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from ..config import normalize_base_url
from .. import storage

# Per event loop: check and reserve without yielding. A sleeping task never owns a slot.
_pools = WeakKeyDictionary()


@dataclass
class Gate:
    last: float = 0
    until: float = 0
    limited_until: float = 0
    pool_id: str = ""

    def defer(self, delay: float, limited: bool = False) -> float:
        end = time.time() + delay
        self.until = max(self.until, end)
        if limited:
            self.limited_until = max(self.limited_until, end + 300)
            if self.pool_id:
                with storage.get_conn() as db:
                    db.execute("DELETE FROM model_cooldowns WHERE until_at<?",(time.time()-300,))
                    db.execute("""INSERT INTO model_cooldowns VALUES(?,?) ON CONFLICT(pool_id)
                              DO UPDATE SET until_at=MAX(until_at,excluded.until_at)""",(self.pool_id,self.until))
        return self.until

    async def wait(self, spacing=0, notify=None, *, resume_at=0, max_wait=120):
        while True:
            now = time.time()
            # Spread concurrent wakeups after a 429 even without configured spacing.
            gap = max(spacing, 2 if now < self.limited_until else 0)
            due = max(resume_at, self.until, self.last + gap)
            if due <= now:
                self.last = now
                return
            if notify:
                notify(due)
            if due - now > max_wait:
                raise ValueError("模型接口等待时间过长，已保留进度，请在提示时间后恢复。")
            await asyncio.sleep(due - now)


def provider(cfg) -> Gate:
    key = (str(storage.DB_PATH),cfg.provider_type, normalize_base_url(cfg.base_url).rstrip("/"), cfg.model)
    pool = _pools.setdefault(asyncio.get_running_loop(), {})
    if key not in pool:
        uid=hashlib.sha256(repr(key[1:]).encode()).hexdigest()
        gate=Gate(pool_id=uid)
        with storage.get_conn() as db:
            row=db.execute("SELECT until_at FROM model_cooldowns WHERE pool_id=?",(uid,)).fetchone()
        if row:
            gate.until=row[0]
            gate.limited_until=row[0]+300
        pool[key]=gate
    return pool[key]
