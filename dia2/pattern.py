"""日中パターン（1時間周期）を CP-SAT（OR-Tools）で解く。src/pesp.py の周期のモデルを、設定ファイルの値で書き直したもの。

・変数の単位は15秒。周期は1時間（15分の枠×行先の並び）。
・必ず守る条件：判定（rules.py と同じ決まり：続行・待避のあとの発車・速さの違う列車どうし・駅の線の数・学院前の内外の線・
  単線区間・折返し・2面4線の駅で折り返して出るときの交差・終点の入口・始発と終着の最小間隔）と、本人の方針（[policy]・[[exception]]）。
・評価（[score]）：途中駅の停車延長・始発駅の発車の繰り下げ・待避（乗り換えのできる待避は軽く）・主要駅の同じ種別の間隔のずれ・支線の乗り換え待ち。
・まだ入っていないもの：留置線などの線の数（折返しで外へ出る編成の数の上限）。判定（rules.py）では見ているので、解いたあと確かめる。
"""
import math
from ortools.sat.python import cp_model

U = 15; EPS = 1e-6


class L:
    """秒 = 15×(整数変数の一次式) + 定数（秒、小数あり）"""
    __slots__ = ("t", "c")
    def __init__(s, t=None, c=0.0): s.t = t or {}; s.c = c
    def __add__(s, o):
        if isinstance(o, L):
            t = dict(s.t)
            for v, k in o.t.items(): t[v] = t.get(v, 0) + k
            return L(t, s.c + o.c)
        return L(dict(s.t), s.c + o)
    def __sub__(s, o):
        if isinstance(o, L):
            t = dict(s.t)
            for v, k in o.t.items(): t[v] = t.get(v, 0) - k
            return L(t, s.c - o.c)
        return L(dict(s.t), s.c - o)


class Cls:
    """1時間に1本ある列車の型。時刻は始発駅の発車を0とした標準の時刻（runtime）＋変数"""
    def __init__(s, cfg, rt, dir, kind, o, d, frame, note="", parent=None, add=()):
        s.dir, s.kind, s.o, s.d, s.frame, s.note, s.parent = dir, kind, o, d, frame, note, parent
        s.key = (dir, note or kind, o, d, frame)
        s.route = cfg.route(o, d); s.idx = {x: i for i, x in enumerate(s.route)}
        T = rt.run(kind, s.route, add=add); s.add = tuple(add)
        s.ca = {x: (a if a is not None else dp) for x, (a, dp, _) in zip(s.route, T)}
        s.cd = {x: (dp if dp is not None else a) for x, (a, dp, _) in zip(s.route, T)}
        s.stop = {x: st for x, (_, _, st) in zip(s.route, T)}
        s.D = None; s.hold = {}; s.shift = None; s.fix = None; s.fixed_holds = {}
    def _h(s, x, incl):
        t = {s.D: 1}; i = s.idx[x]
        for h, v in s.hold.items():
            j = s.idx[h]
            if j < i or (incl and j == i): t[v] = t.get(v, 0) + 1
        return t
    def arr(s, x): return L(s._h(x, False), s.ca[x])
    def dep(s, x): return L(s._h(x, True), s.cd[x])
    def iv(s, x, pad, pre):
        if s.stop[x]: return s.arr(x), s.dep(x) + pad
        return s.arr(x) - pre, s.arr(x) + pad
    def through(s, x): return x in s.idx and x != s.o and x != s.d
    def name(s): return f"{s.dir}{s.note or s.kind}{s.o}→{s.d}#{s.frame}"


class M:
    """CP-SAT のモデルと、変数番号→変数の表"""
    def __init__(s, P):
        s.m = cp_model.CpModel(); s.vars = {}; s.cum = {}; s.bad = []; s.n = 0; s.P = P
        s.soft = False; s.overs = []         # soft：線の数を超えてよい（超えた数を評価で重く数える。unyo.py で原因を見るため）
    def iv(s, lo, hi, nm="v"):
        s.n += 1; v = s.m.new_int_var(lo, hi, f"{nm}{s.n}"); s.vars[v.index] = v; return v.index
    def bv(s, nm="b"):
        s.n += 1; v = s.m.new_bool_var(f"{nm}{s.n}"); s.vars[v.index] = v; return v.index
    def e(s, x): return sum(k * s.vars[v] for v, k in x.t.items() if k)
    def lits(s, enf): return [s.vars[i] if i >= 0 else s.vars[-i].negated() for i in enf]
    def _add(s, x, lo, hi, enf, why):
        lo_u = None if lo is None else math.ceil((lo - x.c) / U - EPS)
        hi_u = None if hi is None else math.floor((hi - x.c) / U + EPS)
        if not any(x.t.values()):
            if not ((lo_u is None or lo_u <= 0) and (hi_u is None or 0 <= hi_u)):
                if enf: s.m.add_bool_or([l.negated() for l in s.lits(enf)])
                else: s.bad.append(why)
            return
        ex = s.e(x)
        for c in ([ex >= lo_u] if lo_u is not None else []) + ([ex <= hi_u] if hi_u is not None else []):
            ct = s.m.add(c)
            if enf: ct.only_enforce_if(s.lits(enf))
    def ge(s, x, lo, enf=None, why=""): s._add(x, lo, None, enf, why)
    def rng(s, x, lo, hi, enf=None, why=""): s._add(x, lo, hi, enf, why)
    def eq_units(s, x, rhs_var):
        r = x.c / U; assert abs(r - round(r)) < 1e-6, x.c
        s.m.add(s.e(x) + int(round(r)) == s.vars[rhs_var])
    def k(s): return s.iv(-8, 8, "k")
    def per(s, k): return L({k: s.P})
    def cum_add(s, key, start, end, pres=None): s.cum.setdefault(key, []).append((start, end, pres))
    def cum_build(s, cap_of):
        H = s.P * U
        for key, ivs in s.cum.items():
            cap = cap_of(key)
            if len(ivs) <= cap: continue
            I = []
            for start, end, pres in ivs:
                c0 = math.floor(start.c + EPS); c1 = math.ceil(end.c - EPS)
                st = U * s.e(start) + c0; size = U * s.e(end - start) + (c1 - c0)
                q = s.vars[s.iv(-8, 8, "q")]; sm = s.vars[s.iv(0, H - 1, "sm")]
                s.m.add(sm == st - H * q)
                fixed = isinstance(size, int)
                if fixed and size < 0: continue
                if not fixed:
                    sz = s.vars[s.iv(0, 2 * H, "sz")]; ct = s.m.add(sz == size)
                    if pres is not None: ct.only_enforce_if(s.vars[pres])          # 使わないときは長さを決めない（負になることがある）
                for off in (0, H):
                    nm = f"i{key[0]}{len(I)}"
                    if fixed:
                        I.append(s.m.new_fixed_size_interval_var(sm + off, size, nm) if pres is None else
                                 s.m.new_optional_fixed_size_interval_var(sm + off, size, s.vars[pres], nm))
                    else:
                        en = s.vars[s.iv(0, 5 * H, "en")]; s.m.add(en == sm + off + sz)
                        I.append(s.m.new_interval_var(sm + off, sz, en, nm) if pres is None else
                                 s.m.new_optional_interval_var(sm + off, sz, en, s.vars[pres], nm))
            if s.soft:
                ov = s.iv(0, 8, "over"); s.overs.append((key, ov)); s.m.add_cumulative(I, [1] * len(I), cap + s.vars[ov])
            else: s.m.add_cumulative(I, [1] * len(I), cap)


class Pattern:
    def __init__(self, cfg, rt):
        self.cfg = cfg; self.rt = rt; r = cfg.rules
        sv = cfg.raw["service"]
        self.frames = len(sv[0]["dest"]); self.H = cfg.raw["meta"]["cycle"] * self.frames; self.P = self.H // U
        self.pad = r["platform_pad"]; self.pre = r["pass_before"]; self.spad = r["single_gap"]; self.long = r["long_turn"]
        self.h_dep = r["headway_dep"]; self.h_arr = r["headway_arr"]; self.h_diff = r.get("headway_diff", 0); self.h_pass = r["after_overtake"]
        self.xwin = r["cross_window"]
        self.oc = {x for x in cfg.order if self._cap(x) >= 2}         # 順序が入れ替われる駅（線が2本以上）
        self.skip = None        # 組を見ない条件（rush.py：どちらも固定の列車・時刻が離れた列車）。パターンでは使わない

    def _cap(self, x):
        s = self.cfg.st(x); return s.get("platforms_total", s.get("platforms", 1))

    def cap_of(self, key):
        if len(key) == 4: return self.cfg.key_cap(key)           # 複々線の区間の中の駅（線ごと）
        s = self.cfg.st(key[0])
        return s.get("platforms_total", s.get("platforms", 1)) if len(key) == 2 else 1

    def can_pass(self, x, c):
        """x でその列車の順序が入れ替われるか（その列車の使う線が2本以上）。複々線の区間の中の駅は、その種別の線の数で見る"""
        trk = self.cfg.inner_track(x, c.kind)
        if trk is not None: return self.cfg.track_cap(x, trk) >= 2
        return x in self.oc

    def group_of(self, c, x):
        """線を分けて使う駅（groups）で、その列車が使う線のまとまり"""
        return self.cfg.group_of(x, c.kind, c.o, c.d)

    # ---- 型を組み立てる（設定ファイルの [[service]]）
    def canonical(self):
        C = []; cfg = self.cfg; mains = []
        for i, s in enumerate(cfg.raw["service"]):
            if "connect" in s: continue
            for k, d in enumerate(s["dest"]):
                if not d: continue
                C.append(Cls(cfg, self.rt, "D", s["kind"], s["origin"], d, k)); C[-1].svc = i
                C.append(Cls(cfg, self.rt, "U", s["kind"], d, s["origin"], k)); C[-1].svc = i
        for i, s in enumerate(cfg.raw["service"]):
            if "connect" not in s: continue
            for k, d in enumerate(s["dest"]):
                if not d: continue
                note = f"接続{i}"
                C.append(Cls(cfg, self.rt, "D", s["kind"], s["origin"], d, k, note)); C[-1].svc = i
                C.append(Cls(cfg, self.rt, "U", s["kind"], d, s["origin"], k, note)); C[-1].svc = i
        return C

    # ---- モデル
    def build(self, C, fixed=False, freeze=None, pin=None):
        """fixed：全部の型を c.fix に固定する（照合用）。freeze：{型の名前: (D, 停車延長, 繰り下げ)} の型だけ固定する（骨組みを決めてから差し込むとき）"""
        freeze = freeze or {}; self.pin = pin      # pin：{(系統の番号, 向き): オフセット（15秒単位）}。None なら最初の系統の下りを0にする
        cfg = self.cfg; pol = cfg.policy; m = M(self.P); mm = m.m; V = m.vars; info = {"C": C}
        exp = set(cfg.raw["kinds"]["order"][:-1])
        lim = lambda c: (pol.get("local_hold_max", 600) if c.kind == "各停" else pol.get("express_hold_max", 60)) // U
        for c in C:
            if fixed:
                d0, holds = c.fix
                c.D = m.iv(d0, d0, "D"); c.hold = {x: m.iv(v, v, "h") for x, v in holds.items()}; c.shift = m.iv(0, 0, "s")
            else:
                c.D = m.iv(-4000, 4000, "D")
                hm = lim(c)
                if c.kind == "急行" and pol.get({"U": "no_hold_express_up", "D": "no_hold_express_down"}[c.dir]): hm = 0
                c.hold = {}
                for x in c.route[1:-1]:
                    if not (c.stop[x] and self.can_pass(x, c)): continue
                    ex = self._exception(c, x)
                    if ex is not None: c.hold[x] = m.iv(ex // U, ex // U, "h"); continue
                    if hm: c.hold[x] = m.iv(0, hm, "h")
                c.shift = m.iv(0, pol.get("origin_shift_max", 885) // U, "s")
                if c.name() in freeze:
                    D0, h0, s0 = freeze[c.name()]
                    mm.add(V[c.D] == D0); mm.add(V[c.shift] == s0)
                    for x, v in c.hold.items(): mm.add(V[v] == h0.get(x, 0))
        self._structure(m, C, info, fixed)
        over = self._running(m, C)
        if pol.get("no_same_kind_overtake"):
            for ci, cj, a, k1, k2 in over:
                if ci.kind == cj.kind: mm.add(V[k1] == V[k2])
        gak = self._stations(m, C)
        self._turns(m, C, gak)
        self._groups(m, gak)
        m.cum_build(self.cap_of)
        self._terminals(m, C)
        self._even(m, C)
        self._spacing(m, C)
        parts = self._score(m, C, over)
        info["parts"] = parts; info["over"] = over
        return m, info

    def _self_turn(self, c):
        return bool(self.cfg.raw["service"][c.svc].get("turn_self"))

    def _even(self, m, C):
        """[[build.even]]：その駅・向きで出る（event="着" なら着く）列車どうしの間隔を gap 秒より詰めない（決まり。支線の列車は除く）。
        kinds を書くと、そのどれかの種別がかかわる組だけにする（例 kinds=["各停"]：各停と前後の列車の間だけ）。2026-11-22 退避ありの案・上りの軒屋着のために足した"""
        mm = m.m; V = m.vars
        for e in self.cfg.raw.get("build", {}).get("even", []):
            X = e["station"]; dr = {"上り": "U", "下り": "D"}.get(e["dir"], e["dir"]); gap = e["gap"]; arr = e.get("event", "発") == "着"
            ks = set(e.get("kinds", []))
            if arr: g = [c for c in C if X in c.idx and c.dir == dr and not c.note and (c.stop[X] or c.d == X)]
            else: g = [c for c in C if X in c.idx and c.dir == dr and not c.note and (c.stop[X] or c.o == X)]
            ev = (lambda c: c.arr(X)) if arr else (lambda c: c.dep(X))
            for i in range(len(g)):
                for j in range(i + 1, len(g)):
                    if ks and not ({g[i].kind, g[j].kind} & ks): continue
                    k = m.k(); d = m.iv(0, self.P - 1, "ev"); m.eq_units(ev(g[j]) - ev(g[i]) + m.per(k), d)
                    mm.add(U * V[d] >= gap); mm.add(U * (self.P - V[d]) >= gap)

    def _spacing(self, m, C):
        """[[build.spacing]]：その駅で、種別ごとの発車の間隔を均等割り（1時間÷本数）±tol 秒に収める（決まり。支線の系統は除く）。
        kinds・dirs を書くとその種別・向きだけ。2026-12-02 本人「新犬村で各種別の間隔がある程度一定になるようにして欲しい」（複々線の試作で、本線の各停と蓮木線の各停が続けて走っていた）。
        並びは枠の順（同じ枠は系統の順）。同じ種別の系統が2つあっても、どちらが先かはオフセットで決まるので、この並びで調べれば足りる"""
        for e in self.cfg.raw.get("build", {}).get("spacing", []):
            X = e["station"]; tol = e["tol"]
            drs = [{"上り": "U", "下り": "D"}.get(d, d) for d in e.get("dirs", ["下り", "上り"])]
            for dr in drs:
                for kind in e.get("kinds", self.cfg.raw["kinds"]["order"]):
                    g = sorted([c for c in C if X in c.idx and c.dir == dr and c.kind == kind and not c.note and (c.stop[X] or c.o == X)], key=lambda c: (c.frame, c.svc))
                    if len(g) < 2: continue
                    ideal = self.H / len(g)
                    for i in range(len(g)):
                        a, b = g[i], g[(i + 1) % len(g)]
                        k = m.k(); m.rng(b.dep(X) - a.dep(X) + m.per(k), ideal - tol, ideal + tol)

    def _exception(self, c, x):
        for e in self.cfg.exceptions():
            if e.get("station") != x: continue
            if "kind" in e and e["kind"] != c.kind: continue
            if "dir" in e and {"上り": "U", "下り": "D"}.get(e["dir"], e["dir"]) != c.dir: continue
            if "origin" in e and e["origin"] != c.o: continue
            if "dest" in e and e["dest"] != c.d: continue
            return e["hold"]
        return None

    def _structure(self, m, C, info, fixed):
        """始発時刻 = 枠の位置 + 系統のオフセット + 繰り下げ。接続する系統（支線）は親の系統の時刻から"""
        if fixed: return
        mm = m.m; V = m.vars; cyc = self.cfg.raw["meta"]["cycle"] // U
        mains = [i for i, s in enumerate(self.cfg.raw["service"]) if "connect" not in s]
        ref = self.cfg.raw["meta"].get("up_reference")          # 上りの枠の基準駅
        off = {(i, dr): m.iv(0, cyc - 1, "off") for i in mains for dr in ("D", "U")}
        info["off"] = off
        pin = getattr(self, "pin", None)
        if pin is None: mm.add(V[off[(mains[0], "D")]] == 0)
        else:
            for key, v in pin.items(): mm.add(V[off[key]] == v)
        mg = self.cfg.raw["meta"].get("kind_gap", 120)
        for dr in ("D", "U"):
            for a in range(len(mains)):
                for b in range(a + 1, len(mains)):
                    k = m.k(); m.rng(L({off[(mains[b], dr)]: 1, off[(mains[a], dr)]: -1, k: cyc}), mg, cyc * U - mg)
        for c in C:
            if c.note: continue
            if c.dir == "D": mm.add(V[c.D] == cyc * c.frame + V[off[(c.svc, "D")]] + V[c.shift])
            else:
                base = (-c.cd[ref]) / U; assert abs(base - round(base)) < 1e-6
                mm.add(V[c.D] == int(round(base)) + cyc * c.frame + V[off[(c.svc, "U")]] + V[c.shift])
        br = {}
        for c in C:
            if not c.note: continue
            s = self.cfg.raw["service"][c.svc]; st = s["origin"]
            key = (c.svc, c.dir)
            if key not in br: br[key] = m.iv(0, self.P - 1, "br")
            parents = [p for p in C if not p.note and p.dir == c.dir and p.kind in s["connect"][:1] and st in p.idx and p.stop[st] and p.frame == c.frame]
            if not parents:
                parents = [p for p in C if not p.note and p.dir == c.dir and p.kind in s["connect"][:1] and st in p.idx and p.stop[st]]
                parents = [min(parents, key=lambda p: abs(p.frame - 2))]
            p = parents[0]; c.parent = p
            if c.dir == "D": m.eq_units(p.arr(st) + L({br[key]: 1, c.shift: 1, c.D: -1}), m.iv(0, 0))
            else: m.eq_units(p.arr(st) + L({br[key]: -1, c.shift: 1, c.D: -1}, -c.ca[st]), m.iv(0, 0))
        info["br"] = br

    def _running(self, m, C):
        """単線区間・複線の駅間の続行・1線の駅の在線。戻り値は追い抜きのある組 (列車i, 列車j, 駅, 手前のk, 先のk)"""
        mm = m.m; V = m.vars; H = self.H
        blocks = self.cfg.single_blocks(); sk = {}; edge_block = {}
        for x, y, es in blocks:
            for a, b in es: edge_block[(a, b)] = edge_block[(b, a)] = (x, y)
            tr = []
            for c in C:
                if x in c.idx and y in c.idx:
                    ent, ex = (x, y) if c.idx[x] < c.idx[y] else (y, x)
                    tr.append((c.dep(ent), c.arr(ex) + self.spad, c))
            for i in range(len(tr)):
                for j in range(i + 1, len(tr)):
                    if self.skip and self.skip(tr[i][2], tr[j][2]): continue
                    k = m.k(); m.ge(tr[j][0] - tr[i][1] + m.per(k), 0); m.ge(tr[i][0] - tr[j][1] - m.per(k), -H)
                    sk[tr[i][2].key, tr[j][2].key, (x, y)] = k
        over = []
        cfg = self.cfg; bo = cfg.policy.get("branch_order") and cfg.policy.get("no_same_kind_overtake")
        merge = bool(cfg.raw.get("quad"))         # 複々線のある設定：別の駅間（線）から合流する駅でも、着いた順と出る順の入れ替わり（待避）を見る
        for dr in ("D", "U"):
            cl = [c for c in C if c.dir == dr]
            for a_i in range(len(cl)):
                for b_i in range(a_i + 1, len(cl)):
                    ci, cj = cl[a_i], cl[b_i]
                    if self.skip and self.skip(ci, cj): continue
                    sj = set(zip(cj.route, cj.route[1:])); k = None; prev = False; cur = None; kprev = None
                    same = bo and ci.kind == cj.kind
                    for a, b in zip(ci.route, ci.route[1:]):
                        sec = edge_block.get((a, b))
                        if (a, b) not in sj or (sec and (ci.key, cj.key, sec) not in sk) or cfg.edge_track(ci.kind, a, b) != cfg.edge_track(cj.kind, a, b):
                            # 駅間を共にしない（複々線の別の線もここ）。branch_order：同じ種別どうしが a で分かれるとき、a に着いた順のまま出る
                            if same and prev and k is not None and not sec and ci.through(a) and cj.through(a):
                                m.rng(cj.dep(a) - ci.dep(a) + m.per(k), 0, H)
                            prev = False; k = None; cur = None; continue
                        if sec:
                            if sec != cur:
                                k2 = sk[ci.key, cj.key, sec]
                                if k is not None and prev: over.append((ci, cj, a, k, k2))
                                k = k2; cur = sec
                            prev = True; continue
                        cur = None; changed = None
                        if k is None or self.can_pass(a, ci):
                            k2 = m.k()
                            if k is not None and prev: over.append((ci, cj, a, k, k2)); changed = (k, k2)
                            elif k is None and merge and ci.through(a) and cj.through(a):       # 別の駅間（複々線の別の線など）から a で合流する：a に着いた順を k1 で表し、出る順 k2 と比べる（待避・同じ種別の追い越し・待避のあとの発車）
                                k1 = m.k(); m.rng(cj.arr(a) - ci.arr(a) + m.per(k1), 0, H - U)
                                over.append((ci, cj, a, k1, k2)); changed = (k1, k2)
                            k = k2
                        elif ci.through(a) and cj.through(a):        # 線が1本の駅：止まる列車も通る列車も、在線が重ならない（rules.Checker の駅の在線と同じ）
                            (si, ei), (sj_, ej) = ci.iv(a, self.pad, self.pre), cj.iv(a, self.pad, self.pre)
                            m.ge(sj_ - ei + m.per(k), 0); m.ge(si - ej - m.per(k), -H)
                        hd, ha = self.h_dep, self.h_arr
                        if self.h_diff:
                            di = ci.arr(b) - ci.dep(a); dj = cj.arr(b) - cj.dep(a)
                            if not any(di.t.values()) and not any(dj.t.values()) and not (ci.stop[a] == cj.stop[a] and ci.stop[b] == cj.stop[b] and abs(di.c - dj.c) < 1):
                                hd = ha = min(self.h_diff, self.h_dep)
                        Δ = cj.dep(a) - ci.dep(a) + m.per(k)
                        # 待避のあとの発車：この駅で順序が入れ替わり（k が変わり）、抜かれた列車がこの駅に止まっていれば after_overtake
                        lo_p = lo = hd; hi_p = hi = hd
                        if changed and a != ci.o and a != cj.o:
                            k1, k2 = changed; dk = m.iv(-1, 1, "dk"); mm.add(V[dk] == V[k2] - V[k1])
                            if cj.stop[a]:           # i が j を抜いた（dk=-1）→ j は i の後に出る
                                bi = m.bv("pi"); mm.add(V[dk] == -1).only_enforce_if(V[bi]); mm.add(V[dk] != -1).only_enforce_if(V[bi].negated())
                                m.ge(Δ, min(self.h_pass, hd)); m.ge(Δ, hd, enf=[-bi]); lo = None
                            if ci.stop[a]:           # j が i を抜いた（dk=+1）→ i は j の後に出る
                                bj = m.bv("pj"); mm.add(V[dk] == 1).only_enforce_if(V[bj]); mm.add(V[dk] != 1).only_enforce_if(V[bj].negated())
                                m.rng(Δ, None, H - min(self.h_pass, hd)); m.rng(Δ, None, H - hd, enf=[-bj]); hi = None
                        if lo is not None: m.ge(Δ, lo)
                        if hi is not None: m.rng(Δ, None, H - hi)
                        m.rng(cj.arr(b) - ci.arr(b) + m.per(k), ha, H - ha)
                        prev = True
        return over

    def _stations(self, m, C):
        """2線以上の途中駅の在線（線を分けて使う駅は別に集める）"""
        gak = {}
        for c in C:
            for x in c.route[1:-1]:
                if not self.can_pass(x, c): continue
                s0, e0 = c.iv(x, self.pad, self.pre); st = self.cfg.st(x); trk = self.cfg.inner_track(x, c.kind)
                if trk is not None: m.cum_add((x, c.dir, "線", trk), s0, e0)        # 複々線の区間の中の駅：線ごと
                elif "groups" in st: gak.setdefault((x, c.dir, self.group_of(c, x)), []).append((c, s0, e0))
                else: m.cum_add((x, "*") if "platforms_total" in st else (x, c.dir), s0, e0)
        return gak

    def _turns(self, m, C, gak):
        """折返し（rules.Checker の link / turn_occ / 交差と同じ決まりを周期の形で）"""
        mm = m.m; V = m.vars; P = self.P; LG = self.long // U
        def add(X, dir, s, e, pres=None, c=None):        # c：その在線の列車（ホームを種別の線で分ける駅では、列車ごとのまとまり。rules.Checker.turn_key と同じ）
            st = self.cfg.st(X); g = self.cfg.turn_group(X, c)
            if g: gak.setdefault((X, dir, g), []).append((None, s, e) if pres is None else (None, s, e, pres))
            else: m.cum_add((X, "*") if "platforms_total" in st else (X, dir), s, e, pres)
        for X in sorted(set(c.o for c in C) | set(c.d for c in C)):
            st = self.cfg.st(X); tn = st["turn"]
            A = [c for c in C if c.d == X]; Dp = [c for c in C if c.o == X]
            assert len(A) == len(Dp), f"{X} の1時間の着発本数が合わない（着{len(A)}・発{len(Dp)}）"
            if tn.get("always_out"):
                for a in A: add(X, a.dir, a.arr(X), a.arr(X) + tn["out_after"], c=a)
                for d in Dp: add(X, d.dir, d.dep(X) - tn["back_before"], d.dep(X) + self.pad, c=d)
                continue
            n = len(A); mt = st["min_turn"] // U; x = {}; lay = {}; W = {}
            for a in A:
                W[a] = m.iv(0, P - 1, "W")
                for d in Dp:
                    k = m.k(); lay[a, d] = m.iv(0, P - 1, "lay"); m.eq_units(d.dep(X) - a.arr(X) + m.per(k), lay[a, d])
                    x[a, d] = m.bv("x"); mm.add(V[W[a]] == V[lay[a, d]]).only_enforce_if(V[x[a, d]])
                    if a.svc != d.svc and (self._self_turn(a) or self._self_turn(d)): mm.add(V[x[a, d]] == 0)    # turn_self の系統は同じ系統どうしで折り返す
                    if n >= 2: mm.add(V[lay[a, d]] >= mt).only_enforce_if(V[x[a, d]])
            for a in A: mm.add_exactly_one([V[x[a, d]] for d in Dp])
            for d in Dp: mm.add_exactly_one([V[x[a, d]] for a in A])
            if n >= 2:
                zs = []
                for a in A:
                    ds = []
                    for a2 in A:
                        if a2 is a: continue
                        k = m.k(); dl = m.iv(0, P - 1, "dl"); m.eq_units(a2.arr(X) - a.arr(X) + m.per(k), dl); ds.append(V[dl])
                        b = m.bv("fb")
                        mm.add(V[dl] < V[W[a]]).only_enforce_if(V[b]); mm.add(V[dl] >= V[W[a]]).only_enforce_if(V[b].negated())
                        mm.add(V[dl] + V[W[a2]] >= V[W[a]]).only_enforce_if(V[b])
                    nx = m.iv(0, P - 1, "nx"); mm.add_min_equality(V[nx], ds)
                    z = m.bv("z"); mm.add(V[W[a]] - V[nx] <= mt - 1).only_enforce_if(V[z]); zs.append(V[z])
                mm.add_bool_or(zs)
            sh = {}; lg = {}
            for a in A:
                for d in Dp:
                    sh[a, d] = m.bv("sh"); lg[a, d] = m.bv("lg")
                    mm.add(V[sh[a, d]] + V[lg[a, d]] == V[x[a, d]])
                    mm.add(V[lay[a, d]] <= LG).only_enforce_if(V[sh[a, d]])
                    mm.add(V[lay[a, d]] >= mt).only_enforce_if(V[sh[a, d]])
                    if n >= 2: mm.add(V[lay[a, d]] > LG).only_enforce_if(V[lg[a, d]])
                    else:
                        lo = m.bv("lo"); hi = m.bv("hi")
                        mm.add(V[lay[a, d]] < mt).only_enforce_if(V[lo]); mm.add(V[lay[a, d]] > LG).only_enforce_if(V[hi])
                        mm.add_bool_or([V[lg[a, d]].negated(), V[lo], V[hi]])
                    add(X, a.dir, a.arr(X), a.arr(X) + L({lay[a, d]: 1}, self.pad), sh[a, d], c=a)
            for a in A:
                la = m.bv("la"); mm.add(V[la] == sum(V[lg[a, d]] for d in Dp))
                add(X, a.dir, a.arr(X), a.arr(X) + tn["out_after"], la, c=a)
            for d in Dp:
                ld = m.bv("ld"); mm.add(V[ld] == sum(V[lg[a, d]] for a in A))
                add(X, d.dir, d.dep(X) - tn["back_before"], d.dep(X) + self.pad, ld, c=d)
                if tn.get("cross_up") and d.dir == "U":
                    sd = m.bv("sd"); mm.add(V[sd] == sum(V[sh[a, d]] for a in A))
                    for t in C:
                        if not t.through(X): continue
                        tt = t.arr(X) if t.dir == "D" else t.dep(X)
                        k = m.k(); m.rng(tt - d.dep(X) + m.per(k), self.xwin, self.H - self.xwin, enf=[sd])

    def _groups(self, m, gak):
        """線を分けて使う駅（学院前）：あふれられる線の列車は、着いた時にその線がふさがっていればほかの線へ"""
        mm = m.m; V = m.vars; H = self.H
        seen = set()
        for key in list(gak):
            X, dr, _ = key
            if (X, dr) in seen: continue
            seen.add((X, dr)); gs = self.cfg.st(X)["groups"]
            prim = [g for g in gs if "overflow" not in g]; ovf = [g for g in gs if "overflow" in g]
            for g in prim:
                Hs = gak.get((X, dr, g["name"]), [])
                def pres(z): return [z[3]] if len(z) > 3 else None
                for i in range(len(Hs)):
                    for j in range(i + 1, len(Hs)):
                        if self.skip and Hs[i][0] is not None and Hs[j][0] is not None and self.skip(Hs[i][0], Hs[j][0]): continue
                        enf = (pres(Hs[i]) or []) + (pres(Hs[j]) or [])
                        k = m.k(); m.ge(Hs[j][1] - Hs[i][2] + m.per(k), 0, enf=enf or None); m.ge(Hs[i][1] - Hs[j][2] - m.per(k), -H, enf=enf or None)
                for o in ovf:
                    if o["overflow"] != g["name"]: continue
                    Ms = gak.get((X, dr, o["name"]), [])
                    inn = {i: m.bv("in") for i in range(len(Ms))}
                    for i in range(len(Ms)):
                        for h in Hs:
                            enf = [inn[i]] + (pres(h) or [])
                            k = m.k(); m.ge(h[1] - Ms[i][2] + m.per(k), 0, enf=enf); m.ge(Ms[i][1] - h[2] - m.per(k), -H, enf=enf)
                        cov = []
                        for j in range(len(Ms)):
                            if i == j: continue
                            if i < j:
                                k = m.k()
                                for lits in ([inn[i], inn[j]], [-inn[i], -inn[j]]):
                                    m.ge(Ms[j][1] - Ms[i][2] + m.per(k), 0, enf=lits); m.ge(Ms[i][1] - Ms[j][2] - m.per(k), -H, enf=lits)
                            cv = m.bv("cv"); k = m.k(); cov.append(V[cv])
                            mm.add_implication(V[cv], V[inn[j]].negated())
                            m.ge(Ms[i][1] - Ms[j][1] + m.per(k), 0, enf=[cv]); m.ge(Ms[j][2] - Ms[i][1] - m.per(k), 0.01, enf=[cv])
                        mm.add_bool_or(cov + [V[inn[i]].negated()])

    def _terminals(self, m, C):
        """終点の入口・始発と終着の最小間隔（必ず守る）"""
        gaps = self.cfg.raw.get("terminal_gap", {}); H = self.H
        ev = {}
        for c in C:
            ev.setdefault((c.o, "発"), []).append((c, c.dep(c.o))); ev.setdefault((c.d, "着"), []).append((c, c.arr(c.d)))
        self.ev = ev
        for (X, kd), G in ev.items():
            g = gaps.get(X, gaps.get("default", 0))
            if not g: continue
            for i in range(len(G)):
                for j in range(i + 1, len(G)):
                    k = m.k(); m.rng(G[j][1] - G[i][1] + m.per(k), g, H - g)
        for X in sorted({c.d for c in C}):
            th = self.cfg.st(X).get("throat", 0)
            if not th: continue
            for ca, ta in ev.get((X, "着"), []):
                for cd, td in ev.get((X, "発"), []):
                    if ca is cd: continue
                    k = m.k(); m.rng(ta - td + m.per(k), th, H - 1)

    def _score(self, m, C, over):
        """評価（[score]）。0.25 などの重みがあるので4倍した整数で持つ"""
        mm = m.m; V = m.vars; sc = self.cfg.raw["score"]; H = self.H; Q = 4
        exp = set(self.cfg.raw["kinds"]["order"][:-1]); parts = {}
        wait = []
        for c in C:
            w = sc["hold_express"] if c.kind in exp else sc["hold_local"]
            wait.append(int(round(Q * w)) * U * sum(V[h] for h in c.hold.values()))
            wait.append(int(round(Q * sc["origin_shift"])) * U * V[c.shift])
        parts["待ち"] = sum(wait)
        y = {}; yn = {}
        for ci, cj, a, k1, k2 in over:
            dk = m.iv(-1, 1, "dk"); mm.add(V[dk] == V[k2] - V[k1])
            b1 = m.bv("ov"); b2 = m.bv("ov"); mm.add(V[dk] == V[b1] - V[b2]); mm.add(V[b1] + V[b2] <= 1)
            for c, b, other in ((ci, b1, cj), (cj, b2, ci)):      # b1：j が i を抜く（i が抜かれる）
                if (c, a) not in y: y[c, a] = m.bv("y"); yn[c, a] = m.bv("yn")
                mm.add_implication(V[b], V[y[c, a]])
                if not other.stop.get(a, False): mm.add_implication(V[b], V[yn[c, a]])     # 抜く列車が止まらない＝乗り換えできない
        for key in y: mm.add_implication(V[yn[key]], V[y[key]])
        conn = sc["overtake_connected"]; full = sc["overtake"]
        parts["待避"] = Q * (conn * sum(V[v] for v in y.values()) + (full - conn) * sum(V[v] for v in yn.values()))
        devs = []
        for X in sc.get("spacing_stations", []):
            for dr in ("D", "U"):
                sub = {}
                for c in C:
                    if X in c.idx and c.stop[X] and c.dir == dr and not c.note:
                        sub.setdefault(c.kind, []).append(c)
                for kind, g in sub.items():
                    if len(g) < 2: continue
                    g.sort(key=lambda c: c.frame); ideal = H // len(g); dv = m.iv(0, H, "dev"); devs.append(V[dv])
                    for i in range(len(g)):
                        a, b = g[i], g[(i + 1) % len(g)]
                        k = m.k(); gp = m.iv(1, self.P, "gp"); m.eq_units(b.dep(X) - a.dep(X) + m.per(k), gp)
                        mm.add(V[dv] >= ideal - U * V[gp])
        parts["間隔のずれ"] = int(round(Q * sc["same_kind_spacing"])) * sum(devs)
        pens = []           # 種別をまぜた発車の間隔：どの2本も均等割りの all_spacing_ratio 倍より詰まる秒
        for X in sc.get("all_spacing_stations", []):
            for dr in ("D", "U"):
                g = [c for c in C if X in c.idx and c.stop[X] and c.dir == dr and not c.note]
                if len(g) < 2: continue
                target = int(round(sc.get("all_spacing_ratio", 0.8) * H / len(g)))
                for i in range(len(g)):
                    for j in range(i + 1, len(g)):
                        k = m.k(); d = m.iv(0, self.P - 1, "gd"); m.eq_units(g[j].dep(X) - g[i].dep(X) + m.per(k), d)
                        p = m.iv(0, target, "pen"); mm.add(V[p] >= target - U * V[d]); mm.add(V[p] >= target - U * (self.P - V[d])); pens.append(V[p])
        parts["間隔の片寄り"] = int(round(Q * sc.get("all_spacing", 0))) * sum(pens)
        xf = []
        for c in C:
            if not c.note: continue
            s = self.cfg.raw["service"][c.svc]; st = s["origin"]; rs = []
            for x in C:
                if x.note or x.kind not in s["connect"] or x.dir != c.dir or st not in x.idx or not x.stop[st]: continue
                diff = (c.dep(st) - x.arr(st)) if c.o == st else (x.dep(st) - c.arr(st))
                k = m.k(); r = m.iv(0, self.P - 1, "xr"); m.eq_units(diff - 60 + m.per(k), r); rs.append(V[r])
            if not rs: continue
            w = m.iv(0, self.P - 1, "xw"); mm.add_min_equality(V[w], rs); xf.append(U * V[w] + 60)
        parts["乗り換え"] = int(round(Q * sc["transfer"])) * sum(xf)
        mm.minimize(sum(parts.values()))
        self.Q = Q
        return parts
