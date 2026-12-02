"""判定：列車の集まりに、決まりを破るところ（競合）がないかを見る。

src/sched.py の conflicts_full・ops.py の link／turn_occ／cross_conf・morning.py の link_nl と同じ決まりを、
駅名で分けずに設定ファイルの値（[rules]・[station.*]）で書いたもの。競合は (種類, 時刻, 場所, [列車…]) の形で返す。
  seg    複線の駅間の続行の間隔
  occ    駅のホームの線の数
  single 単線区間に2本
  cross  2面4線の駅で下り側から上りへ折り返す出発と、本線の列車の交差
terminal_conflicts（2026-11-22 に足した。これまでの判定にはなかったもの）：
  throat 終点の入口：出発のあと throat 秒以内に別の列車が着く
  gap    始発駅の発車・終着駅の到着の間隔が [terminal_gap] より短い
policy_violations：本人の方針（[policy]）と例外の待ち（[[exception]]）を、列車の停車延長・繰り下げで確かめる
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
        trk = self.cfg.inner_track(x, t.kind)
        if trk is not None: return (x, dir, "線", trk)          # 複々線の区間の中の駅：線ごとに数える（cfg.key_cap）
        s = self.cfg.st(x)
        if "platforms_total" in s: return (x, "*")
        if "groups" in s: return (x, dir, self.cfg.group_of(x, t.kind, t.o, t.d))
        return (x, dir)

    def turn_key(self, x, dir, t=None):
        s = self.cfg.st(x)
        if "platforms_total" in s: return (x, "*")
        g = self.cfg.turn_group(x, t)          # t：その在線の列車（ホームを種別の線で分ける駅では、列車ごとのまとまりで数える）
        return (x, dir, g) if g else (x, dir)

    # ---- 折返しの対応づけ（着いた編成を、そのあと min_turn 以上たって出る列車へ、着いた順に）
    def turn_group(self, t):
        """折返しの相手を探す組。設定の系統に turn_self があれば、その系統（列車の note ＝「接続<系統の番号>」）だけで組む"""
        nt = t.note or ""
        if nt.startswith("接続"):
            i = int(nt[2:]); sv = self.cfg.raw["service"]
            if i < len(sv) and sv[i].get("turn_self"): return nt
        return ""

    def link(self, trains):
        keep = [t for t in trains if not t.nolink]
        excl = self.cfg.rules.get("named_links", "fifo") == "exclusive"     # exclusive：相手を名指しした列車・名指しされた到着は、着いた順の組み合わせに使わない（dia2 の運用）。fifo：これまでの判定と同じ
        named = {id(t.src) for t in trains if t.src is not None} if excl else set()
        links = {}
        for X in sorted({t.o for t in keep} | {t.d for t in keep}):
            mt = self.cfg.st(X)["min_turn"]
            for grp in {self.turn_group(t) for t in keep if X in (t.o, t.d)}:     # turn_self の系統は、同じ系統どうしだけで折り返す
                arrs = sorted([t for t in keep if t.d == X and self.turn_group(t) == grp and id(t) not in named], key=lambda t: t.arr(X))
                deps = sorted([t for t in keep if t.o == X and self.turn_group(t) == grp and (t.src is None or not excl)], key=lambda t: t.dep(X))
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
        for D, A in links.items():       # stay_notes：その note どうし（車両だけの回送）の折返しは、always_out の駅でもホームで待てる
            X = D.o; s = self.cfg.st(X); tn = s["turn"]
            if A is not None: used.add(A)
            stay = tn.get("stay_max", self.long)
            if A is None: add(self.turn_key(X, D.dir, D), D.dep(X) - tn["first_before"], D.dep(X) + self.pad, D)
            elif not (tn.get("always_out") and not (A is not None and D is not None and A.note in tn.get("stay_notes", []) and D.note in tn.get("stay_notes", []))) and D.dep(X) - A.arr(X) <= stay: add(self.turn_key(X, A.dir, A), A.arr(X), D.dep(X) + self.pad, D)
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
                    add(self.turn_key(X, A.dir, A), A.arr(X), A.arr(X) + tn["out_after"], A)
                    add(self.turn_key(X, D.dir, D), D.dep(X) - tn["back_before"], D.dep(X) + self.pad, D)
                else:
                    side = D.dir if tn.get("stay_side") == "dep" else A.dir
                    add(self.turn_key(X, side, D if tn.get("stay_side") == "dep" else A), A.arr(X), D.dep(X) + self.pad, D)
        for A in trains:
            if A in used: continue
            X = A.d; add(self.turn_key(X, A.dir, A), A.arr(X), A.arr(X) + self.cfg.st(X)["turn"]["out_after"], A)
        return occ

    # ---- 判定
    def conflicts(self, trains, stored=None):
        links = self.link(trains); out = []
        # 1 複線の駅間の続行
        segs = {}
        for t in trains:
            for a, b in zip(t.route, t.route[1:]):
                if (a, b) in self.single_edges: continue
                segs.setdefault((a, b, self.cfg.edge_track(t.kind, a, b)), []).append(t)      # 複々線の区間は線ごと（ほかは None）
        for (a, b, _), L in segs.items():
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
            X = k[0]; cap = self.cfg.key_cap(k)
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
            tn = self.cfg.st(X)["turn"]
            if not tn.get("cross_up") or D.dir != "U": continue
            short = A is not None and D.dep(X) - A.arr(X) <= self.long
            if not short and not tn.get("cross_siding"): continue      # cross_siding：留置線が下り側にある駅（秋田台）は、留置線・夜の置き場から出る上りも下り側から渡る
            t0 = D.dep(X)
            for T in trains:
                if T is D or T is A or X not in T._i or T.o == X or T.d == X: continue
                tt = T.arr(X) if T.dir == "D" else T.dep(X)
                if abs(tt - t0) < self.xwin: out.append(("cross", t0, X, [D, T]))
        out.sort(key=lambda c: c[1])
        return out

    # ---- 終点の入口・始発と終着の間隔（これまでの判定にはなかった。番線を見ない安全側の見方）
    def terminal_conflicts(self, trains):
        out = []; gaps = self.cfg.raw.get("terminal_gap", {})
        for X in sorted({t.o for t in trains} | {t.d for t in trains}):
            g = gaps.get(X, gaps.get("default", 0)); th = self.cfg.st(X).get("throat", 0)
            for kd, L in (("発", sorted(((t.dep(X), t) for t in trains if t.o == X), key=lambda z: z[0])), ("着", sorted(((t.arr(X), t) for t in trains if t.d == X), key=lambda z: z[0]))):
                for (a, A), (b, B) in zip(L, L[1:]):
                    if self.cfg.raw.get("ops", {}).get("kaisou_no_gap") and "回送" in (A.kind, B.kind): continue      # 回送には始発・終着の間隔を当てない（入口の交差は見る）
                    if b - a < g: out.append(("gap", b, X, [A, B]))
            if th:
                for A in trains:
                    if A.d != X: continue
                    for D in trains:
                        if D.o == X and D is not A and 0 <= A.arr(X) - D.dep(X) < th: out.append(("throat", A.arr(X), X, [D, A]))
        out.sort(key=lambda c: c[1]); return out

    # ---- 待避（抜く列車 A, 抜かれる列車 B, 駅, 乗り換えができるか）
    def leaves_together(self, A, B, x):
        """A と B が x を出たあと、同じ駅間を同じ線で走る（複々線のある設定の待避の見方。pattern.py の待避と同じ：
        抜かれる列車は、抜く列車を先に出すために待つ。x の手前が別の線でも、x の先で同じ線に合流するなら待避＝学院前の下り・新犬村の上り。
        x の先で別の線・別の駅間へ分かれるなら、どちらも相手を待っていないので待避にしない）"""
        i, j = A.index(x) + 1, B.index(x) + 1
        if i >= len(A.route) or j >= len(B.route) or A.route[i] != B.route[j]: return False
        return self.cfg.edge_track(A.kind, x, A.route[i]) == self.cfg.edge_track(B.kind, x, B.route[j])

    def overtakes(self, trains):
        out = []; by = {}; quad = bool(self.cfg.raw.get("quad"))
        for t in trains: by.setdefault(t.dir, []).append(t)
        for L in by.values():
            for B in L:
                for x in B.route[1:-1]:
                    if not B.stopped(x): continue
                    for A in L:
                        if A is B or x not in A._i or x in (A.o, A.d): continue
                        if B.arr(x) < A.arr(x) and A.dep(x) < B.dep(x):
                            if quad and not self.leaves_together(A, B, x): continue      # 複々線のある設定：x の先で同じ線を続けて走るときだけ待避
                            out.append((A, B, x, A.stopped(x)))
        return out

    # ---- 本人の方針と例外の待ち
    def exception_for(self, t, x):
        """列車 t の駅 x に当たる例外の待ち（秒）。なければ None"""
        for e in self.cfg.exceptions():
            if e.get("station") != x: continue
            if "kind" in e and e["kind"] != t.kind: continue
            if "dir" in e and {"上り": "U", "下り": "D"}.get(e["dir"], e["dir"]) != t.dir: continue
            if "origin" in e and e["origin"] != t.o: continue
            if "dest" in e and e["dest"] != t.d: continue
            dp = t.dep(t.o) - (t.holds.get(t.o, 0))
            if "from" in e and dp < e["from"]: continue
            if "to" in e and dp > e["to"]: continue
            return e["hold"]
        return None

    def work_for(self, t, x):
        """分割・併合の作業の時間（秒）：直通の列車の両数が split_at で変わるとき、停車延長のうちこのぶんは方針の上限に数えない"""
        cc = self.cfg.raw.get("cars", {})
        if not cc or not t.cars or len(t.cars) != 2 or t.cars[0] == t.cars[1] or x != cc.get("split_at"): return 0
        from cars import work_wait          # [[cars.work_wait]]：作業の駅で長く止まってよいと決めた列車（2026-11-23）は、そのぶんも数えない
        return (cc.get("cut_sec", 60) if t.cars[0] > t.cars[1] else cc.get("join_sec", 120)) + work_wait(self.cfg, t)

    def policy_violations(self, trains):
        pol = self.cfg.policy; out = []
        exp = set(self.cfg.raw["kinds"]["order"][:-1])      # 優等（各停より上）
        for t in trains:
            for x, h in t.holds.items():
                if x in (t.o, t.d) or not h: continue
                h -= self.work_for(t, x)
                if h <= 0: continue
                ex = self.exception_for(t, x)
                if ex is not None and h <= ex: continue
                if t.kind in exp and h > pol.get("express_hold_max", 1e9): out.append(("優等の停車延長", t, x, h))
                if t.kind == "急行" and pol.get({"U": "no_hold_express_up", "D": "no_hold_express_down"}[t.dir]) and ex is None: out.append((("上り" if t.dir == "U" else "下り") + "の急行の途中の待ち", t, x, h))
                if t.kind == "各停" and h > pol.get("local_hold_max", 1e9): out.append(("各停の停車延長", t, x, h))
            if t.shift > pol.get("origin_shift_max", 1e9): out.append(("発車の繰り下げ", t, t.o, t.shift))
            for x in t.route[1:-1]:
                ex = self.exception_for(t, x)
                if ex is not None and t.holds.get(x, 0) < ex: out.append(("例外の待ちが足りない", t, x, t.holds.get(x, 0)))
        if pol.get("no_same_kind_overtake"):
            for A, B, x, _ in self.overtakes(trains):
                if A.kind == B.kind and A.kind != "回送": out.append(("同じ種別の追い越し", B, x, A))
        return out
