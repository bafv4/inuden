"""設定ファイル（TOML）を読んで、路線網・車両・決まりを使える形にする。

駅名で分ける処理は書かない。路線どうしは同じ名前の駅でつながり、経路は網の上で探す。
"""
import tomllib
from collections import deque
from dataclasses import dataclass, field


def hms(s):
    """'8:06' や '8:06:30' を秒に"""
    p = [int(v) for v in str(s).split(":")]
    return p[0] * 3600 + p[1] * 60 + (p[2] if len(p) > 2 else 0)


@dataclass
class Edge:
    a: str
    b: str
    length: float        # km
    limit: float         # km/h
    line: str
    single: bool


@dataclass
class Config:
    raw: dict
    path: str = ""
    edges: dict = field(default_factory=dict)       # (a, b) → Edge（両向き）
    adj: dict = field(default_factory=dict)         # 駅 → となりの駅
    order: dict = field(default_factory=dict)       # 駅 → (路線, 路線の中の並び) の一覧

    # ---- 読み込み
    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            raw = tomllib.load(f)
        c = cls(raw=raw, path=str(path))
        c._build()
        return c

    def _build(self):
        for ln in self.raw["line"]:
            st = ln["stations"]
            singles = [tuple(x) for x in ln.get("single", [])]
            names = [s for s, _ in st]
            for i, (s, _) in enumerate(st):
                self.order.setdefault(s, []).append((ln["name"], i))
            for (a, ka), (b, kb) in zip(st, st[1:]):
                single = any(names.index(x) <= names.index(a) and names.index(b) <= names.index(y) for x, y in singles)
                lim = ln.get("single_speed", ln["max_speed"]) if single else ln["max_speed"]
                e = Edge(a, b, abs(kb - ka), lim, ln["name"], single)
                self.edges[(a, b)] = e
                self.edges[(b, a)] = Edge(b, a, e.length, lim, ln["name"], single)
                self.adj.setdefault(a, []).append(b)
                self.adj.setdefault(b, []).append(a)

    # ---- 路線網
    def route(self, o, d):
        """o から d までの駅の並び（網の上のいちばん短い経路）"""
        prev = {o: None}; q = deque([o])
        while q:
            x = q.popleft()
            if x == d: break
            for y in self.adj.get(x, []):
                if y not in prev: prev[y] = x; q.append(y)
        if d not in prev: raise ValueError(f"経路がない：{o} → {d}")
        r = [d]
        while r[-1] != o: r.append(prev[r[-1]])
        return r[::-1]

    def edge(self, a, b): return self.edges[(a, b)]

    def is_down(self, a, b):
        """a → b が下り（路線の並びが進む向き）か"""
        e = self.edges[(a, b)]
        ia = dict(self.order[a])[e.line]; ib = dict(self.order[b])[e.line]
        return ib > ia

    # ---- 停車
    def dwell(self, s, kind=None):
        k = self.raw.get("dwell_kind", {})
        if kind in k: return k[kind]
        d = self.raw["dwell"]
        return d.get(s, d["default"])

    def stops(self, kind):
        """種別の停車駅の集合。全駅に止まるなら None"""
        v = self.raw["kinds"]["stops"][kind]
        return None if v == "all" else set(v)

    def stop_pattern(self, kind, route):
        """その種別が route のうちどの駅に止まるか（始発・終着は必ず止まる）"""
        st = self.stops(kind)
        return [i in (0, len(route) - 1) or st is None or x in st for i, x in enumerate(route)]

    # ---- 駅の設備
    def st(self, name):
        """駅の設備（station_default に駅ごとの値を重ねたもの）"""
        if not hasattr(self, "_st"): self._st = {}
        if name not in self._st:
            d = dict(self.raw.get("station_default", {})); s = self.raw.get("station", {}).get(name, {})
            turn = dict(d.get("turn", {})); turn.update(s.get("turn", {}))
            d.update(s); d["turn"] = turn; self._st[name] = d
        return self._st[name]

    def line_only(self, line):
        """その路線だけにある駅（ほかの路線と共有する駅を除く）"""
        for ln in self.raw["line"]:
            if ln["name"] == line: return {s for s, _ in ln["stations"] if len(self.order[s]) == 1}
        raise KeyError(line)

    def single_blocks(self):
        """単線の区間を、行き違いのできる駅（線が2本以上）で区切ったもの：[(端の駅, 端の駅, (駅間の組…))]"""
        out = []
        for ln in self.raw["line"]:
            names = [s for s, _ in ln["stations"]]; cur = None
            for a, b in zip(names, names[1:]):
                if not self.edges[(a, b)].single: cur = None; continue
                if cur is None: cur = [a, []]
                cur[1].append((a, b))
                s = self.st(b)
                if s.get("platforms_total", s.get("platforms", 1)) >= 2 or b == names[-1]:
                    out.append((cur[0], b, tuple(cur[1]))); cur = None
        return out

    @property
    def rules(self): return self.raw["rules"]

    # ---- その他
    @property
    def vehicle(self): return self.raw["vehicle"]

    @property
    def runtime(self): return self.raw["runtime"]

    @property
    def policy(self): return self.raw.get("policy", {})

    def exceptions(self):
        """例外の待ち（[[exception]]）。時刻は秒にしておく"""
        out = []
        for e in self.raw.get("exception", []):
            e = dict(e)
            for k in ("from", "to"):
                if k in e: e[k] = hms(e[k])
            out.append(e)
        return out
