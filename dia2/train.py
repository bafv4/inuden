"""列車：種別・経路・各駅の (着, 発, 停車)。時刻は秒（その日の0時から。25時なら 90000）。"""


class Train:
    __slots__ = ("kind", "route", "times", "dir", "no", "src", "nolink", "tag", "cars", "note", "holds", "shift", "add", "_i")

    def __init__(self, kind, route, times, dir, no=None, src=None, nolink=False, tag=None, cars=None, note="", holds=None, shift=0, add=()):
        self.kind = kind; self.route = list(route); self.times = times      # times：駅 → (着, 発, 停車)。始発の着・終着の発は None
        self.dir = dir; self.no = no; self.src = src; self.nolink = nolink; self.tag = tag; self.cars = cars; self.note = note
        self.holds = dict(holds or {}); self.shift = shift; self.add = tuple(add or ())      # add：その列車だけ足す停車駅      # 途中駅の停車延長（駅 → 秒）と、始発駅の発車の繰り下げ（秒）
        self._i = {x: i for i, x in enumerate(self.route)}

    @property
    def o(self): return self.route[0]

    @property
    def d(self): return self.route[-1]

    def arr(self, x):
        a, d, _ = self.times[x]; return a if a is not None else d

    def dep(self, x):
        a, d, _ = self.times[x]; return d if d is not None else a

    def stopped(self, x): return self.times[x][2]

    def index(self, x): return self._i[x]

    def __repr__(self):
        return f"<{self.kind} {self.o}{fmt(self.dep(self.o))}→{self.d}>"

    @classmethod
    def from_run(cls, cfg, kind, route, T, start, **kw):
        """runtime.Runtime.run の結果（始発0秒からの時刻）を、start 秒に始発駅を出る列車にする"""
        sh = lambda v: None if v is None else v + start
        times = {x: (sh(a), sh(d), s) for x, (a, d, s) in zip(route, T)}
        return cls(kind, route, times, "D" if cfg.is_down(route[0], route[1]) else "U", **kw)


def fmt(t):
    if t is None: return ""
    t = int(round(t)); h, m, s = t // 3600, t % 3600 // 60, t % 60
    return f"{h}:{m:02d}" + ("" if s == 0 else f"'{s:02d}")
