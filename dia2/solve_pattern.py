"""日中パターンを解いて保存する。
使い方（犬電 のフォルダで）:
  python dia2/solve_pattern.py 設定.toml 出力フォルダ [--hint 出発点] [--time 秒]
    出発点：これまでの pickle（dia2/tests/legacy/data/cyc3_*.pkl。性能は設定ファイルのもので組み直す）か、dia2 の出力フォルダ（pattern.json）
出力フォルダには pattern.json（型ごとの始発時刻・停車延長・繰り下げ）、設定ファイルの写し、summary.txt を置く。
解いたあと、数時間ぶんの列車に展開して判定（rules.Checker の競合・終点・方針）にかけ、1件でも出たら保存しない。
"""
import os, sys, json, shutil, argparse, pickle
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config
from runtime import Runtime
from pattern import Pattern, U
from rules import Checker
from train import Train, fmt
from ortools.sat.python import cp_model


def expand(pt, C, sol, hours=range(-2, 5), t0=9 * 3600):
    """型の解（D・停車延長）を、t0 を基準に何時間ぶんか並べた列車にする"""
    out = []
    for c in C:
        D, holds, shift = sol[c.name()]; D %= pt.P          # 1時間ずらしても同じパターン
        for h in hours:
            start = t0 + 3600 * h + D * U
            T = pt.rt.run(c.kind, c.route, {x: v * U for x, v in holds.items()})
            t = Train.from_run(pt.cfg, c.kind, c.route, T, start, holds={x: v * U for x, v in holds.items()}, shift=shift * U, note=c.note)
            t.tag = c.name(); out.append(t)
    return out


def verify(pt, trains, lo, hi):
    ck = Checker(pt.cfg)
    cs = [c for c in ck.conflicts(trains) if lo <= c[1] < hi]
    tc = [c for c in ck.terminal_conflicts(trains) if lo <= c[1] < hi]
    pv = [v for v in ck.policy_violations(trains) if lo <= v[1].dep(v[1].o) < hi]
    return cs, tc, pv


def hint_from_pickle(pt, C, fn):
    """これまでの pickle の列車（10時台に始発駅を出るもの）を、型へ当てはめて (D, 停車延長) の出発点にする"""
    LEG = os.path.join(HERE, "tests", "legacy"); sys.path.insert(0, os.path.join(LEG, "src"))     # 前の src/・data/ は 2026-11-23 に legacy/ へ移した
    sv = sys.argv; sys.argv = [sv[0], "cyc3_375_720_135_300_855_c.pkl"]; os.environ["PERF_QUIET"] = "1"
    cwd = os.getcwd(); os.chdir(os.path.join(LEG, "data"))
    try:
        import morning_run  # noqa: F401  pickle の読み込みに要る
        tr = pickle.load(open(os.path.join(cwd, fn) if not os.path.isabs(fn) else fn, "rb"))[0]
    finally:
        os.chdir(cwd); sys.argv = sv
    W = [t for t in tr if 10 * 3600 <= t.dep(t.o) < 11 * 3600]
    hint = {}                     # (向き, 種別, 始発, 終着, 支線か) → [(D, 停車延長, 繰り下げ)]（どの枠かは consistent_hint で決める）
    for t in W:
        d0 = (t.dep0 + t.hold.get(t.o, 0)) % 3600
        key = (t.dir, t.kind, t.o, t.d, t.note in ("線内", "奥雲線"))
        hint.setdefault(key, []).append((int(d0 // U), {x: int(v // U) for x, v in t.hold.items() if v and x != t.o}, int((t.dep0 - getattr(t, "anchor", t.dep0) + t.hold.get(t.o, 0)) // U)))
    return hint


def consistent_hint(pt, m, info, C, h):
    """出発点を、モデルの式（D ＝ 枠の位置＋オフセット＋繰り下げ、支線は親の時刻＋時分差）に合う値で入れる"""
    V = m.vars; cfg = pt.cfg; cyc = cfg.raw["meta"]["cycle"] // U; P = pt.P; ref = cfg.raw["meta"].get("up_reference")
    val = {}; offs = {}; n = 0
    groups = {}
    for c in C: groups.setdefault((c.dir, c.kind, c.o, c.d, bool(c.note)), []).append(c)
    for key, cs in groups.items():
        if key[4] or key not in h: continue
        cands = h[key]
        if len(cands) != len(cs): continue
        cs = sorted(cs, key=lambda c: c.frame); best = None
        for perm_start in range(len(cands)):
            ol = sorted(cands, key=lambda z: z[0]); ol = ol[perm_start:] + ol[:perm_start]; got = []
            for (D0, holds, s0), c in zip(ol, cs):
                base = 0 if c.dir == "D" else int(round(-c.cd[ref] / U))
                r = (D0 - base - cyc * c.frame - s0) % P
                if r < cyc: got.append((c, base + cyc * c.frame + s0 + r, holds, s0, r))
            if best is None or len(got) > len(best): best = got
        for c, D, holds, s0, r in best:
            val[c.name()] = (D, holds, s0); offs.setdefault((c.svc, c.dir), []).append(r)
    for key, rs in offs.items():
        if key in info.get("off", {}): m.m.add_hint(V[info["off"][key]], max(set(rs), key=rs.count))
    brs = {}
    for c in C:
        if not c.note: continue
        key = (c.dir, c.kind, c.o, c.d, True)
        if key not in h or c.parent is None or c.parent.name() not in val: continue
        p = c.parent; pD, ph, _ = val[p.name()]; st = cfg.raw["service"][c.svc]["origin"]
        pa = pD + sum(v for x, v in ph.items() if p.idx[x] < p.idx[st]) + int(round(p.ca[st] / U))
        best = None
        for D0, holds, s0 in h[key]:
            if c.dir == "D": br = (D0 - pa - s0) % P; D = pa + br + s0
            else: ca = int(round(c.ca[st] / U)); br = (pa + s0 - ca - D0) % P; D = pa - br + s0 - ca
            if best is None or br < best[0]: best = (br, D, holds, s0)
        br, D, holds, s0 = best; val[c.name()] = (D, holds, s0); brs.setdefault((c.svc, c.dir), []).append(br)
    for key, bs in brs.items():
        if key in info.get("br", {}): m.m.add_hint(V[info["br"][key]], max(set(bs), key=bs.count))
    for c in C:
        if c.name() not in val: continue
        D, holds, s0 = val[c.name()]
        m.m.add_hint(V[c.D], D); m.m.add_hint(V[c.shift], s0); n += 1
        for x, v in c.hold.items(): m.m.add_hint(V[v], holds.get(x, 0))
    return n


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("config"); ap.add_argument("out"); ap.add_argument("--hint"); ap.add_argument("--time", type=float, default=300)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    cfg = Config.load(a.config); rt = Runtime(cfg); pt = Pattern(cfg, rt)
    warm = a.hint and os.path.isdir(a.hint)
    C = pt.canonical(); m, info = pt.build(C, pin={} if warm else None)      # 出力フォルダから始めるときは発車の位置を固定しない（その案の固定のしかたと合わないことがあるため）
    if m.bad: print("定数の矛盾：", m.bad[:5])
    V = m.vars
    if a.hint:
        if warm:          # dia2 の出力フォルダ：その解に全部を固定したモデルを解いて、補助の変数まで含めた値を得て、それを全部出発点に入れる（2026-12-02。前は型の名前で引く値を組で引いていて、1つも入っていなかった）
            pj = json.load(open(os.path.join(a.hint, "pattern.json"), encoding="utf-8"))["classes"]
            sol0 = {k: (v["D"], {x: int(y) for x, y in v["holds"].items()}, v["shift"]) for k, v in pj.items()}
            m0, _ = pt.build(pt.canonical(), freeze=sol0, pin={})
            s0 = cp_model.CpSolver(); s0.parameters.max_time_in_seconds = 120; s0.parameters.num_workers = a.workers
            st0 = s0.solve(m0.m); assert st0 in (cp_model.OPTIMAL, cp_model.FEASIBLE), f"出発点の解がモデルで成り立たない：{s0.status_name(st0)}"
            assert len(m0.vars) == len(m.vars), "出発点のモデルと変数の数が合わない"
            for i0, v0 in m0.vars.items(): m.m.add_hint(m.vars[i0], s0.value(v0))
            n = len(C); print(f"出発点の評価 {s0.objective_value / pt.Q:.1f}")
        else:
            h = hint_from_pickle(pt, C, a.hint)
            n = consistent_hint(pt, m, info, C, h)
        print(f"出発点：{a.hint}（{n}/{len(C)} 型に入れた）")
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m); name = s.status_name(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print("解が見つからなかった：", name); sys.exit(1)
    parts = {k: s.value(v) / pt.Q for k, v in info["parts"].items()}
    total = sum(parts.values())
    print(f"{name}  評価 {total:.1f} {parts}  下界 {s.best_objective_bound / pt.Q:.0f}  {s.wall_time:.0f}秒")
    sol = {c.name(): (s.value(V[c.D]), {x: s.value(V[v]) for x, v in c.hold.items() if s.value(V[v])}, s.value(V[c.shift])) for c in C}
    trains = expand(pt, C, sol)
    cs, tc, pv = verify(pt, trains, 10 * 3600, 13 * 3600)
    print(f"判定（10〜13時）：競合 {len(cs)}  終点 {len(tc)}  方針 {len(pv)}")
    for c in (cs + tc)[:5]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    for v in pv[:5]: print("   ", v[0], v[1], v[2], v[3])
    if cs or tc or pv: print("判定で引っかかったので保存しない"); sys.exit(2)
    os.makedirs(a.out, exist_ok=True)
    shutil.copy(a.config, os.path.join(a.out, os.path.basename(a.config)))
    offs = {f"{k[0]}{k[1]}": s.value(m.vars[v]) * U for k, v in info.get("off", {}).items()}
    json.dump({"評価": total, "内訳": parts, "状態": name, "オフセット（秒）": offs,
               "classes": {k: {"D": D, "holds": h, "shift": sh, "始発の時刻": fmt(9 * 3600 + D * U)} for k, (D, h, sh) in sol.items()}},
              open(os.path.join(a.out, "pattern.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "summary.txt"), "w", encoding="utf-8") as f:
        f.write(f"評価 {total:.1f} {parts}\n状態 {name}\n")
        for t in sorted([t for t in trains if 10 * 3600 <= t.dep(t.o) < 11 * 3600], key=lambda t: (t.dir, t.dep(t.o))):
            f.write(f"{t.dir} {t.kind} {t.o}{fmt(t.dep(t.o))} → {t.d}{fmt(t.arr(t.d))}  停車延長 {t.holds}  繰り下げ {t.shift}\n")
    print("保存", a.out)


if __name__ == "__main__":
    main()
