"""走行時分の計算。停車駅から次の停車駅までの所要（秒）と、途中の通過駅の時刻を出す。

加速は起動加速度で一定 → 定出力（a∝1/v）→ 特性域（a∝1/v²）、走行抵抗を差し引く。減速は一定。
速度の制限は駅間（Edge）ごと。計算値に余裕（margin）を足して round_to 秒に切り上げる。
"""
import math
from functools import lru_cache


class Runtime:
    def __init__(self, cfg):
        self.cfg = cfg
        v = cfg.vehicle; r = cfg.runtime
        self.a0 = v["start_accel"]; self.v1 = v["const_power_from"]; self.v2 = v["characteristic_from"]
        self.brk = v["brake"]; self.vmax = v["max_speed"]; self.res = v["resistance"]
        self.margin = r["margin"]; self.rnd = r["round_to"]; self.dx = r["step_km"]
        self.seg = lru_cache(maxsize=None)(self._seg)

    def resistance(self, v):
        a, b, c = self.res
        return (a + b * v + c * v * v) / 1000 / 1.1 * 3.6

    def accel(self, v):
        a = self.a0 if v <= self.v1 else (self.a0 * self.v1 / v if v <= self.v2 else self.a0 * self.v1 * self.v2 / v / v)
        return max(a - self.resistance(v), 0)

    def _profile(self, lengths, limits):
        """駅間をつないだ道のりを走る：(刻みの長さ km, 各刻みまでの経過秒)"""
        L = sum(lengths); n = max(1, int(round(L / self.dx))); d = L / n
        bounds = []; s = 0.0
        for ln in lengths: s += ln; bounds.append(s)
        def lim(x):
            for b, l in zip(bounds, limits):
                if x <= b: return min(l, self.vmax)
            return min(limits[-1], self.vmax)
        lims = [lim((i + 0.5) * d) for i in range(n)]
        f = [0.0] * (n + 1)
        for i in range(n):
            v = min(f[i], lims[i]); a = self.accel(v)
            f[i + 1] = min(math.sqrt((v / 3.6) ** 2 + 2 * (a / 3.6) * d * 1000) * 3.6, lims[i], lims[i + 1] if i + 1 < n else lims[i])
        b = [0.0] * (n + 1)
        for i in range(n, 0, -1):
            b[i - 1] = min(math.sqrt((b[i] / 3.6) ** 2 + 2 * (self.brk / 3.6) * d * 1000) * 3.6, lims[i - 1], lims[i - 2] if i >= 2 else lims[i - 1])
        v = [min(f[i], b[i]) for i in range(n + 1)]
        t = [0.0] * (n + 1)
        for i in range(n): t[i + 1] = t[i] + d * 1000 / max((v[i] + v[i + 1]) / 2 / 3.6, 0.05)
        return d, t

    def _seg(self, names):
        """names＝停車駅 …通過駅… 停車駅（進む順のタプル）。戻り値 (所要秒, [通過駅の経過秒])"""
        es = [self.cfg.edge(a, b) for a, b in zip(names, names[1:])]
        d, t = self._profile([e.length for e in es], [e.limit for e in es])
        raw = t[-1]; tot = int(math.ceil(raw * (1 + self.margin) / self.rnd - 1e-9)) * self.rnd
        ps = []; s = 0.0
        for e in es[:-1]:
            s += e.length; j = int(round(s / d)); ps.append(tot * t[j] / raw)
        return tot, ps

    def run(self, kind, route, holds=None, add=()):
        """種別 kind が route を走るときの (着, 発, 停車) を始発0秒からの秒で。holds＝{駅: 停車延長}、add＝その列車だけ足す停車駅（2026-11-23 快速を秋田台まで各停に）"""
        holds = holds or {}
        stop = self.cfg.stop_pattern(kind, route)
        if add: stop = [s or x in add for s, x in zip(stop, route)]
        T = [None] * len(route)
        t = holds.get(route[0], 0); T[0] = (None, t, True)
        si = [i for i, s in enumerate(stop) if s]
        for i, j in zip(si, si[1:]):
            tot, ps = self.seg(tuple(route[i:j + 1]))
            dep = T[i][1]
            for k, p in zip(range(i + 1, j), ps): T[k] = (dep + p, dep + p, False)
            arr = dep + tot
            if j == len(route) - 1: T[j] = (arr, None, True)
            else: T[j] = (arr, arr + self.cfg.dwell(route[j], kind) + holds.get(route[j], 0), True)
        return T
