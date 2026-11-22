"""判定：列車の集まりに、決まりを破るところ（競合）がないかを見る。

src/sched.py の conflicts_full・ops.py の link／turn_occ／cross_conf・morning.py の link_nl と同じ決まりを、
駅名で分けずに設定ファイルの値（[rules]・[station.*]）で書いたもの。競合は (種類, 時刻, 場所, [列車…]) の形で返す。
  seg    複線の駅間の続行の間隔
  occ    駅のホームの線の数
  single 単線区間に2本
  cross  2面4線の駅で下り側から上りへ折り返す出発と、本線の列車の交差
"""


class Checker:
    def __init__(self, cfg):
        self.cfg = cfg; r = cfg.rules
        self.h_dep = r["headway_dep"]; self.h_arr = r["headway_arr"]; self.h_diff = r.get("headway_diff", 0)
        self.h_pass = r["after_overtake"]; self.pad = r["platform_pad"]; self.pre = r["pass_before"]
        self.spad = r["single_gap"]; self.long = r["long_turn"]; self.xwin = r["cross_window"]
        self.blocks = cfg.single_blocks()
        self.single_edges = {e for _, _, es in self.blocks for e in es} | {(b, a) for _, _, es in self.blocks for a, b in es}

    # ---- 続行の間隔
    def same_speed(self, A, B, a, b):
        return A.stopped(a) == B.stopped(a) and A.stopped(b) == B.stopped(b) and abs((A.arr(b) - A.dep(a)) - (B.arr(b) - B.dep(a))) < 1

    def need_dep(self, A, B, a, b):
        if a != B.o and a != A.o and B.stopped(a) and B.arr(a) < A.arr(a): return self.h_pass      # B が a で A に抜かれた直後
        if self.h_diff and not self.same_speed(A, B, a, b): return min(self.h_diff, self.h_dep)
        return self.h_dep

    def need_arr(self, A, B, a, b):
        return self.h_diff if self.h_diff and not self.same_speed(A, B, a, b) else self.h_arr

    # ---- 駅の線のまとまり
    def key(self, x, dir, t):
        s = self.cfg.st(x)
        if "platforms_total" in s: return (x, "*")
        if "groups" in s:
            for g in s["groups"]:
                only = self.cfg.line_only(g["line"])
                if t.o in only or t.d in only: return (x, dir, g["name"])
            return (x, dir, s["groups"][-1]["name"])
        return (x, dir)

    def turn_key(self, x, dir):
        s = self.cfg.st(x)
        if "platforms_total" in s: return (x, "*")
        g = s["turn"].get("group")
        return (x, dir, g) if g else (x, dir)

    # ---- 折返しの対応づけ（着いた編成を、そのあと min_turn 以上たって出る列車へ、着いた順に）
    def link(self, trains):
        keep = [t for t in trains if not t.nolink]
        links = {}
        for X in sorted({t.o for t in keep} | {t.d for t in keep}):
            mt = self.cfg.st(X)["min_turn"]
            arrs = sorted([t for t in keep if t.d == X], key=lambda t: t.arr(X))
            deps = sorted([t for t in keep if t.o == X], key=lambda t: t.dep(X))
            pool = []; ai = 0
            for D in deps:
                while ai < len(arrs) and arrs[ai].arr(X) + mt <= D.dep(X): pool.append(arrs[ai]); ai += 1
                links[D] = pool.pop(0) if pool else None
        for t in trains:
            if t.src is not None: links[t] = t.src
        return links

    # ---- 折返し・滞泊の在線
    def turn_occ(self, trains, links, stored=None):
        stored = stored or {}; occ = {}
        def add(key, s, e, t): occ.setdefault(key, []).append((s, e, t))
        used = set(); pend = {}
        for D, A in links.items():
            X = D.o; s = self.cfg.st(X); tn = s["turn"]
            if A is not None: used.add(A)
            stay = tn.get("stay_max", self.long)
            if A is None: add(self.turn_key(X, D.dir), D.dep(X) - tn["first_before"], D.dep(X) + self.pad, D)
            elif not tn.get("always_out") and D.dep(X) - A.arr(X) <= stay: add(self.turn_key(X, A.dir), A.arr(X), D.dep(X) + self.pad, D)
            else: pend.setdefault(X, []).append((A.arr(X) + tn["out_after"], D.dep(X) - tn["back_before"], A, D))
        for X, L in pend.items():
            s = self.cfg.st(X); tn = s["turn"]; free = []
            for b, e, A, D in sorted(L, key=lambda z: z[0]):
                if e <= b: out = True
                else:
                    free = [f for f in free if f > b]
                    out = len(free) < s.get("sidings", 0) - sum(n for t, n in stored.get(X, []) if t <= b)
                    if out: free.append(e)
                if out:
                    add(self.turn_key(X, A.dir), A.arr(X), A.arr(X) + tn["out_after"], A)
                    add(self.turn_key(X, D.dir), D.dep(X) - tn["back_before"], D.dep(X) + self.pad, D)
                else:
                    side = D.dir if tn.get("stay_side") == "dep" else A.dir
                    add(self.turn_key(X, side), A.arr(X), D.dep(X) + self.pad, D)
        for A in trains:
            if A in used: continue
            X = A.d; add(self.turn_key(X, A.dir), A.arr(X), A.arr(X) + self.cfg.st(X)["turn"]["out_after"], A)
        return occ

    # ---- 判定
    def conflicts(self, trains, stored=None):
        links = self.link(trains); out = []
        # 1 複線の駅間の続行
        segs = {}
        for t in trains:
            for a, b in zip(t.route, t.route[1:]):
                if (a, b) in self.single_edges: continue
                segs.setdefault((a, b), []).append(t)
        for (a, b), L in segs.items():
            L = sorted(L, key=lambda t: t.dep(a))
            for A, B in zip(L, L[1:]):
                gd = B.dep(a) - A.dep(a); ga = B.arr(b) - A.arr(b); nd = self.need_dep(A, B, a, b); na = self.need_arr(A, B, a, b)
                if gd < nd or ga < na: out.append(("seg", max(A.dep(a), B.dep(a)), (a, b), [A, B]))
        # 2 駅の在線
        occ = {}
        for t in trains:
            for x, (ar, dp, stp) in t.times.items():
                if x == t.o or x == t.d: continue
                iv = (ar, dp + self.pad) if stp else (ar - self.pre, ar + self.pad)
                occ.setdefault(self.key(x, t.dir, t), []).append((iv[0], iv[1], t))
        for k, ivs in self.turn_occ(trains, links, stored).items(): occ.setdefault(k, []).extend(ivs)
        done = set()
        for k in list(occ):                 # 線を分けて使う駅（学院前）：ほかの線へあふれられる線の列車は、空いていればそちらを使う
            if len(k) != 3 or k in done: continue
            X, dr, _ = k; s = self.cfg.st(X); gs = s["groups"]
            prim = [g for g in gs if "overflow" not in g]; ovf = [g for g in gs if "overflow" in g]
            for g in prim:
                H = sorted(occ.pop((X, dr, g["name"]), []), key=lambda z: z[0]); done.add((X, dr, g["name"]))
                for P, Q in zip(H, H[1:]):
                    if Q[0] < P[1]: out.append(("occ", Q[0], X, [P[2], Q[2]]))
                for o in ovf:
                    if o["overflow"] != g["name"]: continue
                    M = sorted(occ.pop((X, dr, o["name"]), []), key=lambda z: z[0]); done.add((X, dr, o["name"]))
                    free_at = -1e18; inner = [(a, b) for a, b, _ in H]; extra = []
                    for a, b, t in M:
                        if a >= free_at: free_at = b; continue
                        if not any(not (b <= x or a >= y) for x, y in inner + extra): extra.append((a, b)); continue
                        out.append(("occ", a, X, [z[2] for z in M if z[0] < b and z[1] > a] + [z[2] for z in H if z[0] < b and z[1] > a]))
        for k, L in occ.items():
            X = k[0]; s = self.cfg.st(X); cap = s.get("platforms_total", s.get("platforms", 1))
            ev = sorted([(a, 1, t) for a, b, t in L] + [(b, -1, t) for a, b, t in L], key=lambda z: (z[0], z[1]))
            cur = []
            for tm, kk, t in ev:
                if kk == 1:
                    cur.append(t)
                    if len(cur) > cap: out.append(("occ", tm, X, list(cur)))
                elif t in cur: cur.remove(t)
        # 3 単線区間
        for x, y, _ in self.blocks:
            L = []
            for t in trains:
                if x in t._i and y in t._i:
                    ent, ex = (x, y) if t.index(x) < t.index(y) else (y, x)
                    L.append((t.dep(ent), t.arr(ex), t))
            L.sort(key=lambda z: z[0])
            for i in range(len(L)):
                for j in range(i + 1, len(L)):
                    s1, e1, t1 = L[i]; s2, e2, t2 = L[j]
                    if s2 < e1 + self.spad and s1 < e2 + self.spad: out.append(("single", max(s1, s2), (x, y), [t1, t2]))
        # 4 2面4線の駅で下り側から上りへ折り返す出発と、本線の列車
        for D, A in links.items():
            X = D.o
            if not self.cfg.st(X)["turn"].get("cross_up"): continue
            if A is None or D.dep(X) - A.arr(X) > self.long or D.dir != "U": continue
            t0 = D.dep(X)
            for T in trains:
                if T is D or T is A or X not in T._i or T.o == X or T.d == X: continue
                tt = T.arr(X) if T.dir == "D" else T.dep(X)
                if abs(tt - t0) < self.xwin: out.append(("cross", t0, X, [D, T]))
        out.sort(key=lambda c: c[1])
        return out
