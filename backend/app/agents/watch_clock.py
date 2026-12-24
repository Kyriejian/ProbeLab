"""Observe sleep without changing power policy or counting suspended time as work."""
import os
import time


def awake_clock():
    if os.name!="nt":
        return time.monotonic
    import ctypes
    query=ctypes.WinDLL("kernel32",use_last_error=True).QueryUnbiasedInterruptTime
    query.argtypes=[ctypes.POINTER(ctypes.c_ulonglong)]
    query.restype=ctypes.c_int
    def read():
        stamp=ctypes.c_ulonglong()
        if not query(ctypes.byref(stamp)):
            raise ctypes.WinError(ctypes.get_last_error())
        return stamp.value/10_000_000
    return read


class WatchClock:
    def __init__(self):
        self.last=None
        self.event=None
        try:
            self.awake=awake_clock()
        except (AttributeError,OSError):
            self.awake=None

    def poll(self):
        wall=time.monotonic()
        try:
            active=self.awake() if self.awake else None
        except OSError:
            active=None
        return self.observe(wall,active,time.time())

    def observe(self,wall,active,utc):
        previous=self.last
        self.last=(wall,active)
        if previous is None:
            return False
        interval=wall-previous[0]
        if interval<0:
            return False
        awake=None if active is None or previous[1] is None else active-previous[1]
        seconds=interval-awake if awake is not None and 0<=awake<=interval+1 else 0
        if seconds>=3:
            kind="sleep"
        elif interval>150:
            kind="delay"
        else:
            return False
        self.event=dict(kind=kind,utc=utc,interval=round(interval,3),suspended=round(max(seconds,0),3),
                        checked=False)
        return True
