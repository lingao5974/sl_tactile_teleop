#!/usr/bin/env python3

import time


class Rate:
    """固定频率循环辅助器。"""

    def __init__(self, hz: float):
        self.period = 1.0 / max(1.0, float(hz))
        self.next_t = time.perf_counter()

    def sleep(self):
        now = time.perf_counter()
        dt = self.next_t - now
        if dt > 0:
            time.sleep(dt)
        self.next_t += self.period
        if self.next_t < time.perf_counter() - self.period:
            self.next_t = time.perf_counter() + self.period


def now_s() -> float:
    """返回单调递增时间戳，适合做同步索引。"""

    return time.perf_counter()
