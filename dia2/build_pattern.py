"""日中パターンを最初から組む（2026-11-22 本人の方針「奥雲線各停と快速を固定しておいて、そこに急行と各停を差し込む感じで組む」）。
使い方（犬電 のフォルダで）: python dia2/build_pattern.py 設定.toml 出力フォルダ [--keep 5] [--time 180]
  1. 骨組み：設定ファイルの build.backbone の種別（快速）と、それに接続する系統（奥雲線の各停）だけで解く。
     下りの快速のオフセットを0に固定し、上りの快速のオフセットを15秒刻みで全部試して、評価の良い形を keep 個残す。
  2. 差し込み：それぞれの骨組みを固定し、残りの系統（急行・各停・蓮木線内の各停）を出発点なしで解く。いちばん良いものを保存する。
出力は solve_pattern.py と同じ（pattern.json・設定ファイルの写し・summary.txt）。どの段も、展開して判定にかけてから保存する。
"""
import os, sys, json, shutil, argparse, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config
from runtime import Runtime
from pattern import Pattern, U
from solve_pattern import expand, verify
from train import fmt
from ortools.sat.python import cp_model


def solve(m, sec, workers):
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = sec; s.parameters.num_workers = workers
    st = s.solve(m.m); return s, st


def values(s, m, C):
    V = m.vars
    return {c.name(): (s.value(V[c.D]), {x: s.value(V[v]) for x, v in c.hold.items() if s.value(V[v])}, s.value(V[c.shift])) for c in C}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("config"); ap.add_argument("out")
    ap.add_argument("--keep", type=int, default=5); ap.add_argument("--try", dest="tries", help="骨組みで試す上りの快速のオフセット（秒、カンマ区切り）。省くと全部"); ap.add_argument("--time", type=float, default=180)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    cfg = Config.load(a.config); rt = Runtime(cfg); pt = Pattern(cfg, rt)
    bb_kinds = set(cfg.raw.get("build", {}).get("backbone", ["快速"]))
    svcs = cfg.raw["service"]; cyc = cfg.raw["meta"]["cycle"] // U
    bb = {i for i, s in enumerate(svcs) if "connect" not in s and s["kind"] in bb_kinds}
    bb |= {i for i, s in enumerate(svcs) if "connect" in s and s["connect"][0] in bb_kinds}
    main_bb = min(i for i in bb if "connect" not in svcs[i])
    t0 = time.time()
    # ---- 1. 骨組み
    res = []
    us = [int(v) // U for v in a.tries.split(",")] if a.tries else range(cyc)
    for u in us:
        C1 = [c for c in pt.canonical() if c.svc in bb]
        m, info = pt.build(C1, pin={(main_bb, "D"): 0, (main_bb, "U"): u})
        s, st = solve(m, 30, a.workers)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): continue
        sc = s.objective_value / pt.Q
        res.append((sc, u, values(s, m, C1), s.status_name(st)))
    res.sort(key=lambda z: z[0])
    print(f"骨組み：上りの快速のオフセットを {len(us)} 通り試し、{len(res)} 通りが成り立った（{time.time() - t0:.0f}秒）")
    for sc, u, _, nm in res[:a.keep]: print(f"   上り {u * U}秒  評価 {sc:.1f}  {nm}")
    # ---- 2. 差し込み
    best = None
    for sc1, u, sol1, _ in res[:a.keep]:
        C = pt.canonical()
        m, info = pt.build(C, freeze=sol1, pin={})
        s, st = solve(m, a.time, a.workers)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print(f"   上り {u * U}秒：差し込めなかった（{s.status_name(st)}）"); continue
        parts = {k: s.value(v) / pt.Q for k, v in info["parts"].items()}; tot = sum(parts.values())
        sol = values(s, m, C); trains = expand(pt, C, sol)
        cs, tc, pv = verify(pt, trains, 10 * 3600, 13 * 3600)
        ok = not (cs or tc or pv)
        print(f"   上り {u * U}秒：評価 {tot:.1f} {parts}  {s.status_name(st)}  判定 競合{len(cs)}・終点{len(tc)}・方針{len(pv)}")
        for c in (cs + tc)[:4]: print("      ", c[0], fmt(c[1]), c[2], c[3])       # 判定で引っかかったもの（モデルと判定の食い違いを探すため）
        for v in pv[:4]: print("      ", v[0], v[1], v[2], v[3])
        if ok and (best is None or tot < best[0]):
            best = (tot, parts, u, sol, C, info, s, trains, s.status_name(st))
    if best is None: print("保存できる解がなかった"); sys.exit(1)
    tot, parts, u, sol, C, info, s, trains, nm = best
    os.makedirs(a.out, exist_ok=True)
    shutil.copy(a.config, os.path.join(a.out, os.path.basename(a.config)))
    offs = {f"{k[0]}{k[1]}": s.value(m.vars[v]) * U for k, v in info.get("off", {}).items()}
    json.dump({"評価": tot, "内訳": parts, "状態": nm, "作り方": f"骨組み（{'・'.join(sorted(bb_kinds))}と接続する系統）を上りの快速のオフセット {u * U}秒で固定し、残りを差し込んだ",
               "オフセット（秒）": offs, "classes": {k: {"D": D, "holds": h, "shift": sh, "始発の時刻": fmt(9 * 3600 + (D % pt.P) * U)} for k, (D, h, sh) in sol.items()}},
              open(os.path.join(a.out, "pattern.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "summary.txt"), "w", encoding="utf-8") as f:
        f.write(f"評価 {tot:.1f} {parts}\n状態 {nm}\n")
        for t in sorted([t for t in trains if 10 * 3600 <= t.dep(t.o) < 11 * 3600], key=lambda t: (t.dir, t.dep(t.o))):
            f.write(f"{t.dir} {t.kind} {t.o}{fmt(t.dep(t.o))} → {t.d}{fmt(t.arr(t.d))}  停車延長 {t.holds}  繰り下げ {t.shift}\n")
    print(f"保存 {a.out}（評価 {tot:.1f}、{time.time() - t0:.0f}秒）")


if __name__ == "__main__":
    main()
