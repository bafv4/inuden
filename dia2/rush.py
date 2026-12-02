"""朝の上りの急行・各停の入る所を探し直す（2026-11-22 本人「朝の上りは骨組みだけ残したうえで急行と普通が入るところを探しなおして」）。
使い方（犬電 のフォルダで）: python dia2/rush.py 終日のフォルダ（day.json） 出力フォルダ [--time 秒] [--express-hold 秒] …
・動かす列車：上りの急行・各停（支線の各停は除く）のうち、軒屋着が free の範囲（既定 7:00〜9:30）のもの。発車は元の時刻の前後 move 秒、途中の停車延長も変えてよい。
・足す列車：設定ファイルの [[rush.extra]]（なければ既定の6本：急行 新狛野発2・蓮木市発2、各停 高島発2。2026-11-11 の本人の決定）。
・固定：骨組み（快速・奥雲線の各停）と下りの全部、ほかの時間帯の列車、蓮木線内の各停。
・決まり：日中パターンと同じ（rules.Checker と同じもの）を、時刻の決まった1日の上で。終点の折返しは、並べただけの1日の折返しの組み合わせのまま。
・評価：停車延長・発車のずれ・待避（パターンと同じ重み）と、軒屋着の間隔が target 秒より詰まる秒。
解いたあと、1日ぶんを rules.Checker にかけ、競合・終点・方針が0件なら保存する（day.json）。
"""
import os, sys, json, argparse, copy
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from runtime import Runtime
from pattern import Pattern, Cls, M, L, U
from rules import Checker
from train import Train, fmt
from dayplan import load_day, save_day, report
from ortools.sat.python import cp_model

DEFAULT_EXTRAS = [  # 2026-11-11 本人が決めた朝の増発（案19）：急行4（新狛野発2・蓮木市発2）・各停2（高島発2）。軒屋着の目安の範囲
    {"kind": "急行", "o": "新狛野", "d": "軒屋", "n": 2}, {"kind": "急行", "o": "蓮木市", "d": "軒屋", "n": 2}, {"kind": "各停", "o": "高島", "d": "軒屋", "n": 2}]


class Rush(Pattern):
    def cap_of(self, key):
        if len(key) == 3 and key[1] == "留置": return self.cfg.st(key[0]).get("sidings", 0)
        return super().cap_of(key)

    def __init__(self, cfg, rt):
        super().__init__(cfg, rt)
        self.H = 2 * 86400; self.P = self.H // U          # 周期を2日にして、時刻の決まった1日の上で使う
        self.relax = set()      # 原因を探すときに外す決まり（gap・throat・turn・cum・run）

    def build(self, day, a):
        cfg = self.cfg; rt = self.rt; pol = dict(cfg.policy); pol.update(a.pol)
        m = M(self.P); mm = m.m; V = m.vars
        w0, w1 = hms(a.window[0]), hms(a.window[1]); f0, f1 = hms(a.free[0]), hms(a.free[1]); G = a.extra_range
        inwin = [t for t in day if t.arr(t.d) >= w0 and t.dep(t.o) <= w1]
        spec = getattr(a, "spec", None)      # far.py など：{id(列車): {lo, hi（始発の発車の範囲・秒）, hold_at（停車延長を変えてよい駅）, pins（[(駅, "発"/"着", 秒)]）}}
        if spec is not None: free = set(spec)
        else: free = {id(t) for t in inwin if t.dir == "U" and t.kind in a.kinds and not t.note and t.d == "軒屋" and f0 <= t.arr(t.d) < f1}
        C = []; c_of = {}
        lim = lambda kind: (pol.get("local_hold_max", 600) if kind in ("各停", "回送") else pol.get("express_hold_max", 60)) // U
        def holds_var(c):
            hm = lim(c.kind)
            if c.kind == "急行" and pol.get({"U": "no_hold_express_up", "D": "no_hold_express_down"}[c.dir]): hm = 0
            c.hold = {x: m.iv(0, hm, "h") for x in c.route[1:-1] if c.stop[x] and self.can_pass(x, c) and hm}; c.hmax = hm * len(c.hold)
        for i, t in enumerate(inwin):
            c = Cls(cfg, rt, t.dir, t.kind, t.o, t.d, i, t.note, add=t.add); c.svc = None; c.tr = t
            d0 = int(round(t.dep(t.o) / U)); assert abs(d0 * U - t.dep(t.o)) < 1e-6
            if spec is not None and id(t) in free:
                sp = spec[id(t)]; c.fixed = False; c.nom = int(sp["nom"] // U) if "nom" in sp else None; c.lo, c.hi = int(sp["lo"] // U), int(sp["hi"] // U); c.D = m.iv(c.lo, c.hi, "D"); holds_var(c)
                for x, sec in sp.get("min_hold", {}).items():      # 作業の時間など：その駅の停車延長はこれ以上（上限も同じだけ上げる。max_hold があればそれまで）
                    c.hold[x] = m.iv(int(sec // U), int(sp.get("max_hold", {}).get(x, sec + lim(c.kind) * U) // U), "h")
                for x in list(c.hold):
                    if x not in sp["hold_at"] and x not in sp.get("min_hold", {}): v = int(t.holds.get(x, 0) // U); c.hold[x] = m.iv(v, v, "h")
                for x, v in t.holds.items():
                    if x not in c.hold and v: c.hold[x] = m.iv(int(v // U), int(v // U), "h")
                c.hmax = sum(1 for _ in c.hold) * lim(c.kind) + int(sum(sp.get("min_hold", {}).values()) // U) + int(sum(sp.get("max_hold", {}).values()) // U)
                for x, ev_, sec in sp.get("pins", []): m.rng(c.dep(x) if ev_ == "発" else c.arr(x), sec, sec)
            elif id(t) in free:
                c.fixed = False; c.nom = d0; c.lo, c.hi = d0 - a.move // U, d0 + a.move // U; c.D = m.iv(c.lo, c.hi, "D"); holds_var(c)
            else:
                c.fixed = True; c.lo = c.hi = d0; c.D = m.iv(d0, d0, "D"); c.hold = {x: m.iv(int(v // U), int(v // U), "h") for x, v in t.holds.items() if v}; c.hmax = sum(int(v // U) for v in t.holds.values())
            c.shift = m.iv(0, 0, "s"); C.append(c); c_of[id(t)] = c
        ex = []
        for e in a.extras:
            for j in range(e["n"]):
                c = Cls(cfg, rt, "U", e["kind"], e["o"], e["d"], len(C), "増発"); c.svc = None; c.tr = None; c.fixed = False; c.nom = None
                run = c.ca[c.d]
                lo = int((hms(G[0]) - run) // U); hi = int((hms(G[1]) - run) // U)
                c.lo, c.hi = lo, hi; c.D = m.iv(lo, hi, "D"); holds_var(c); c.shift = m.iv(0, 0, "s"); C.append(c); ex.append(c)
        for e in a.extras:                       # 同じ型の増発は、決めた順に10分以上あける（入れ替えただけの同じ解を除く）
            g = [c for c in ex if (c.kind, c.o) == (e["kind"], e["o"])]
            for p, q in zip(g, g[1:]): mm.add(V[q.D] >= V[p.D] + 600 // U)
        self.C = C; self.free = [c for c in C if not c.fixed]
        span = {}
        for c in C: span[id(c)] = (c.lo * U - 600, c.hi * U + c.ca[c.d] + c.hmax * U + 600)
        def skip(ci, cj):
            if ci.fixed and cj.fixed: return True
            a1, b1 = span[id(ci)]; a2, b2 = span[id(cj)]
            return b1 < a2 or b2 < a1
        self.skip = skip
        over = self._running(m, C) if "run" not in self.relax else []
        if pol.get("no_same_kind_overtake"):
            for ci, cj, st, k1, k2 in over:
                if ci.kind == cj.kind: mm.add(V[k1] == V[k2])
        gak = self._stations(m, C)
        self._rush_turns(m, C, day, c_of, gak)
        self._groups(m, gak)
        m.soft = getattr(self, "soft_cum", False)
        if "cum" not in self.relax: m.cum_build(self.cap_of)
        self._rush_terminals(m, C)
        parts = self._rush_score(m, C, over, a)
        return m, parts

    def _ev(self, t, c_of, x, arr):
        c = c_of.get(id(t))
        if c is not None: return c.arr(x) if arr else c.dep(x)
        return L({}, t.arr(x) if arr else t.dep(x))

    def _rush_turns(self, m, C, day, c_of, gak):
        """終点の折返し：並べただけの1日の折返しの組み合わせ（rules.Checker.link）のまま、在線を数える。動く列車がかかわる組は、折返しの時間が long_turn 以下ならホームで待ち、超えれば外へ出る"""
        mm = m.m; V = m.vars; LG = self.long; ck = Checker(self.cfg)
        links = ck.link(day); used = set()
        def add(X, dir, s, e, pres=None, t=None):         # t：その在線の列車（rules.Checker.turn_key と同じまとまり）
            st = self.cfg.st(X); g = self.cfg.turn_group(X, t)
            if g: gak.setdefault((X, dir, g), []).append((None, s, e) if pres is None else (None, s, e, pres))
            else: m.cum_add((X, "*") if "platforms_total" in st else (X, dir), s, e, pres)
        involved = lambda t: t is not None and id(t) in c_of
        skip_at = getattr(self, "skip_turn_at", set())     # 折返しを数えない駅（far.py：運用の段で回送・留置を決める駅）
        for D, A in links.items():
            if A is not None: used.add(id(A))
            if not (involved(D) or involved(A)): continue
            X = D.o; st = self.cfg.st(X); tn = st["turn"]
            if X in skip_at: continue
            dD = self._ev(D, c_of, X, False)
            if A is None:
                add(X, D.dir, dD - tn["first_before"], dD + self.pad, t=D)
                if tn.get("cross_siding") and D.dir == "U" and not c_of[id(D)].fixed: self._cross(m, C, X, dD, None)
                continue
            aA = self._ev(A, c_of, X, True)
            movable = any(involved(t) and not c_of[id(t)].fixed for t in (D, A))
            sid = st.get("sidings", 0)
            if not movable:
                lay = D.dep(X) - A.arr(X)
                if not (tn.get("always_out") and not (A is not None and D is not None and A.note in tn.get("stay_notes", []) and D.note in tn.get("stay_notes", []))) and lay <= tn.get("stay_max", LG): add(X, A.dir, aA, dD + self.pad, t=A)
                else:
                    add(X, A.dir, aA, aA + tn["out_after"], t=A); add(X, D.dir, dD - tn["back_before"], dD + self.pad, t=D)
                    if sid and lay > tn["out_after"] + tn["back_before"]: m.cum_add((X, "留置", ""), aA + tn["out_after"], dD - tn["back_before"])      # 外で待つ編成は留置線を使う
                continue
            if "turn" not in self.relax: m.ge(dD - aA, st["min_turn"])                     # 組み合わせを保つ
            if (tn.get("always_out") and not (A is not None and D is not None and A.note in tn.get("stay_notes", []) and D.note in tn.get("stay_notes", []))):
                add(X, A.dir, aA, aA + tn["out_after"], t=A); add(X, D.dir, dD - tn["back_before"], dD + self.pad, t=D)
                if sid:                                        # 外で待つあいだ留置線を使う（待つ時間が短く、出てすぐ戻るときは使わない）
                    bo = m.bv("bo"); m.ge(dD - aA, tn["out_after"] + tn["back_before"] + U, enf=[bo]); m.rng(dD - aA, None, tn["out_after"] + tn["back_before"], enf=[-bo])
                    m.cum_add((X, "留置", ""), aA + tn["out_after"], dD - tn["back_before"], bo)
                continue
            bs = m.bv("bs"); bl = m.bv("bl"); mm.add(V[bs] + V[bl] == 1)
            m.rng(dD - aA, None, tn.get("stay_max", LG), enf=[bs]); m.ge(dD - aA, tn.get("stay_max", LG) + 1, enf=[bl])
            add(X, A.dir, aA, dD + self.pad, bs, t=A)
            add(X, A.dir, aA, aA + tn["out_after"], bl, t=A); add(X, D.dir, dD - tn["back_before"], dD + self.pad, bl, t=D)
            if sid: m.cum_add((X, "留置", ""), aA + tn["out_after"], dD - tn["back_before"], bl)
            if tn.get("cross_siding") and D.dir == "U": self._cross(m, C, X, dD, bl)
            if tn.get("cross_up") and D.dir == "U":
                for c in C:
                    if not c.through(X): continue
                    tt = c.arr(X) if c.dir == "D" else c.dep(X)
                    k = m.k(); m.rng(tt - dD + m.per(k), self.xwin, self.H - self.xwin, enf=[bs])
        for c in C:
            t = c.tr
            if t is not None and id(t) in used: continue
            if t is not None and c.fixed: continue
            X = c.d
            if X in skip_at: continue
            add(X, c.dir, c.arr(X), c.arr(X) + self.cfg.st(X)["turn"]["out_after"], t=c)       # 折り返さない到着（増発など）：着いて out_after で外へ
        for c in C:
            if c.tr is None or (not c.fixed and c.tr not in links):     # 増発・回送の始発：外（留置線・車庫）から入ってくる
                X = c.o
                if X in skip_at: continue
                tn = self.cfg.st(X)["turn"]; add(X, c.dir, c.dep(X) - tn["first_before"], c.dep(X) + self.pad, t=c)

    def _cross(self, m, C, X, dD, enf):
        """下り側のホームから上り線へ渡って出る列車（時刻 dD）と、駅を通る列車の間を cross_window 秒あける"""
        for c in C:
            if not c.through(X): continue
            tt = c.arr(X) if c.dir == "D" else c.dep(X)
            k = m.k(); m.rng(tt - dD + m.per(k), self.xwin, self.H - self.xwin, enf=[enf] if enf is not None else None)

    def _rush_terminals(self, m, C):
        gaps = self.cfg.raw.get("terminal_gap", {}); H = self.H; ev = {}
        for c in C:
            ev.setdefault((c.o, "発"), []).append(c); ev.setdefault((c.d, "着"), []).append(c)
        tm = lambda c, X, kd: c.dep(X) if kd == "発" else c.arr(X)
        for (X, kd), G in ev.items():
            g = gaps.get(X, gaps.get("default", 0))
            if not g: continue
            for i in range(len(G)):
                for j in range(i + 1, len(G)):
                    if self.skip(G[i], G[j]): continue
                    if ("gap" in self.relax or self.cfg.raw["ops"].get("kaisou_no_gap")) and "回送" in (G[i].kind, G[j].kind): continue
                    k = m.k(); m.rng(tm(G[j], X, kd) - tm(G[i], X, kd) + m.per(k), g, H - g)
        for X in sorted({c.d for c in C}):
            th = self.cfg.st(X).get("throat", 0)
            if not th: continue
            for ca in ev.get((X, "着"), []):
                for cd in ev.get((X, "発"), []):
                    if self.skip(ca, cd): continue
                    if "throat" in self.relax and "回送" in (ca.kind, cd.kind): continue
                    k = m.k(); m.rng(ca.arr(X) - cd.dep(X) + m.per(k), th, H - 1)

    def _rush_score(self, m, C, over, a):
        mm = m.m; V = m.vars; sc = self.cfg.raw["score"]; Q = 4; exp = set(self.cfg.raw["kinds"]["order"][:-1]); parts = {}
        wait = []
        for c in self.free:
            w = sc["hold_express"] if c.kind in exp else sc["hold_local"]
            wait.append(int(round(Q * w)) * U * sum(V[h] for h in c.hold.values()))
            if c.nom is not None:
                dv = m.iv(0, a.move // U, "dv"); mm.add(V[dv] >= V[c.D] - c.nom); mm.add(V[dv] >= c.nom - V[c.D])
                wait.append(int(round(Q * sc["origin_shift"])) * U * V[dv])
        parts["待ち"] = sum(wait)
        y = {}; yn = {}
        for ci, cj, st, k1, k2 in over:
            dk = m.iv(-1, 1, "dk"); mm.add(V[dk] == V[k2] - V[k1])
            b1 = m.bv("ov"); b2 = m.bv("ov"); mm.add(V[dk] == V[b1] - V[b2]); mm.add(V[b1] + V[b2] <= 1)
            for c, b, other in ((ci, b1, cj), (cj, b2, ci)):
                if (id(c), st) not in y: y[id(c), st] = m.bv("y"); yn[id(c), st] = m.bv("yn")
                mm.add_implication(V[b], V[y[id(c), st]])
                if not other.stop.get(st, False): mm.add_implication(V[b], V[yn[id(c), st]])
        for key in y: mm.add_implication(V[yn[key]], V[y[key]])
        parts["待避"] = Q * (sc["overtake_connected"] * sum(V[v] for v in y.values()) + (sc["overtake"] - sc["overtake_connected"]) * sum(V[v] for v in yn.values()))
        g0, g1 = hms(a.spacing[0]), hms(a.spacing[1]); X = "軒屋"; T = a.target
        G = [c for c in C if c.dir == "U" and c.d == X]
        pens = []
        for i in range(len(G)):
            for j in range(i + 1, len(G)):
                if self.skip(G[i], G[j]): continue
                ci, cj = G[i], G[j]
                def near(c):
                    if c.fixed: return g0 <= c.tr.arr(X) < g1
                    return True
                if not (near(ci) and near(cj)): continue
                k = m.k(); d = m.iv(0, self.P - 1, "gd"); m.eq_units(cj.arr(X) - ci.arr(X) + m.per(k), d)
                p = m.iv(0, T, "pen"); mm.add(V[p] >= T - U * V[d]); mm.add(V[p] >= T - U * (self.P - V[d])); pens.append(V[p])
        parts["軒屋着の詰まり"] = int(round(Q * a.spacing_w)) * sum(pens)
        for kind, gap in a.kgap.items():         # --kgap 急行:300：その種別どうしの軒屋着を gap 秒以上あける（2026-11-11 本人の要望「既存の急行と増発の急行がくっついて走っているのが気になる」）
            K = [c for c in G if c.kind == kind and (not c.fixed or g0 - 900 <= c.tr.arr(X) < g1 + 900)]
            for i in range(len(K)):
                for j in range(i + 1, len(K)):
                    if self.skip(K[i], K[j]): continue
                    k = m.k(); m.rng(K[j].arr(X) - K[i].arr(X) + m.per(k), gap, self.H - gap)
        if m.overs: parts["線のあふれ"] = Q * 100000 * sum(V[v] for _, v in m.overs)
        mm.minimize(sum(parts.values())); self.Q = Q
        return parts


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--time", type=float, default=300); ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--window", default="5:30,11:00"); ap.add_argument("--free", default="7:00,9:30"); ap.add_argument("--extra-range", default="7:35,8:55")
    ap.add_argument("--move", type=int, default=600, help="動かす列車の発車を元の時刻から前後に何秒まで動かすか")
    ap.add_argument("--express-hold", type=int, help="朝の上りの急行の途中の停車延長の上限（秒）。付けると上りの急行を途中で待たせない方針を外す")
    ap.add_argument("--target", type=int, default=200); ap.add_argument("--spacing", default="7:30,9:00"); ap.add_argument("--spacing-w", type=float, default=1.0)
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml"), help="[rush] を読む設定ファイル"); ap.add_argument("--no-extras", action="store_true"); ap.add_argument("--kgap", default="", help="種別:秒（例 急行:300）。軒屋着の同じ種別どうしの最小間隔")
    a = ap.parse_args()
    rc = Config.load(a.config).raw.get("rush", {})
    for k, dflt in (("free", "7:00,9:30"), ("extra_range", "7:35,8:55"), ("kgap", "")):     # 引数で書かなければ設定の [rush] を使う
        if getattr(a, k) == dflt and k in rc: setattr(a, k, rc[k])
    a.window = a.window.split(","); a.free = a.free.split(","); a.extra_range = a.extra_range.split(","); a.spacing = a.spacing.split(",")
    a.kinds = {"急行", "各停"}; a.kgap = {k: int(v) for k, v in (z.split(":") for z in a.kgap.split(",") if z)}
    cfg, rt, day, meta = load_day(a.day)
    a.extras = [] if a.no_extras else cfg.raw.get("rush", {}).get("extra", DEFAULT_EXTRAS)
    a.pol = {}
    if a.express_hold is not None: a.pol = {"no_hold_express_up": False, "express_hold_max": a.express_hold}
    rs = Rush(cfg, rt)
    m, parts = rs.build(day, a)
    print(f"動かす列車 {sum(1 for c in rs.free if c.tr is not None)}・足す列車 {sum(1 for c in rs.free if c.tr is None)}・固定 {sum(1 for c in rs.C if c.fixed)}  定数の矛盾 {len(m.bad)}")
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m); nm = s.status_name(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print("解が見つからなかった：", nm); sys.exit(1)
    V = m.vars; pv = {k: s.value(v) / rs.Q for k, v in parts.items()}
    print(f"{nm}  評価 {sum(pv.values()):.1f} {pv}  下界 {s.best_objective_bound / rs.Q:.0f}  {s.wall_time:.0f}秒")
    new = [t for t in day if not any(c.tr is t for c in rs.free)]
    for c in rs.free:
        holds = {x: s.value(V[v]) * U for x, v in c.hold.items() if s.value(V[v])}
        T = rt.run(c.kind, c.route, holds, add=c.add); dep = s.value(V[c.D]) * U
        t = Train.from_run(cfg, c.kind, c.route, T, dep, holds=holds, note=(c.tr.note if c.tr else "増発"), nolink=c.tr is None, add=c.add)   # 増発は折返しの相手にしない（着いたら外へ出る。入庫の回送は運用の段で）
        t.tag = c.tr.tag if c.tr else f"増発{c.kind}{c.o}"
        new.append(t)
        was = f"（元 {fmt(c.tr.dep(c.tr.o))}発・{fmt(c.tr.arr(c.tr.d))}着）" if c.tr else ""
        print(f"   {'増発' if c.tr is None else '　　'} {c.kind} {c.o}{fmt(dep)} → 軒屋{fmt(t.arr(t.d))}  停車延長 {holds} {was}")
    ck_cfg = cfg
    if a.pol:                                               # 判定の方針も同じに（朝の上りの急行の停車延長を認める）
        ck_cfg = copy.copy(cfg); ck_cfg.raw = copy.deepcopy(cfg.raw); ck_cfg.raw.setdefault("policy", {}).update(a.pol)
    cs, tc, pvs = report(ck_cfg, new, "1日ぶんの判定")
    for c in (cs + tc)[:8]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    for v in pvs[:8]: print("   ", v[0], v[1], v[2], v[3])
    if cs or tc or pvs: print("判定で引っかかったので保存しない"); sys.exit(2)
    save_day(a.out, [p for p in __import__("glob").glob(os.path.join(a.day, "*.toml"))][0], new,
             {"作り方": f"{a.day} の朝の上り（軒屋着 {a.free[0]}〜{a.free[1]} の急行・各停）を探し直し、増発 {sum(e['n'] for e in a.extras)} 本を入れた", "引数": {k: v for k, v in vars(a).items() if k not in ("extras", "pol", "kinds")}, "評価": pv, "状態": nm,
              "方針の変更": a.pol})
    print("保存", a.out)


if __name__ == "__main__":
    main()
