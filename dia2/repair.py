"""判定で引っかかった列車だけを、元の時刻の近くで決め直す（2026-11-23。番線で見つかった秋田台の渡りの交差のため）。
使い方（犬電 のフォルダで）: python dia2/repair.py 1日のフォルダ 出力フォルダ [--move 秒] [--time 秒]
・判定（rules.Checker）の競合のうち、渡りの交差（cross）は出る列車、ほかは回送でない列車を、発車を前後 move 秒・停車延長つきで動かしてよいものにする。
・評価は停車延長と、元の発車からのずれ（rush.py と同じモデル）。ほかの列車は動かさない。
"""
import os, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config
from runtime import Runtime
from rules import Checker
from pattern import U
from train import Train, fmt
from dayplan import load_day, save_day, report, from_rec, to_rec
from rush import Rush
from ortools.sat.python import cp_model


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--move", type=int, default=300); ap.add_argument("--time", type=float, default=120)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day); cfg = Config.load(a.config); rt = Runtime(cfg)
    m_ = {id(t): from_rec(cfg, rt, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
    for t0, t in zip(tr0, tr):
        if t0.src is not None: t.src = m_[id(t0.src)]
        t.cars = t0.cars
    cs = Checker(cfg).conflicts(tr) + Checker(cfg).terminal_conflicts(tr)
    pick = []
    for c in cs:
        L = [c[3][0]] if c[0] == "cross" else [t for t in c[3] if t.kind != "回送"]
        for t in L:
            if t not in pick: pick.append(t)
    print(f"判定 {len(cs)} 件 → 動かす列車 {len(pick)} 本：", [str(t) for t in pick])
    if not pick: print("直すものがない"); return
    spec = {id(t): {"lo": t.dep(t.o) - a.move, "hi": t.dep(t.o) + a.move, "nom": t.dep(t.o), "hold_at": set(t.route[1:-1])} for t in pick}
    class O: pass
    o = O(); o.pol = {}; o.window = ["4:00", "27:00"]; o.free = ["0:00", "0:00"]; o.extra_range = ["0:00", "0:00"]; o.extras = []
    o.move = a.move; o.spacing = ["0:00", "0:00"]; o.spacing_w = 0; o.target = 0; o.kgap = {}; o.kinds = set(); o.spec = spec
    rs = Rush(cfg, rt); rs.soft_cum = True; m, parts = rs.build(tr, o)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print("解が見つからなかった：", s.status_name(st)); sys.exit(1)
    V = m.vars; print(s.status_name(st), {k: s.value(v) / rs.Q for k, v in parts.items()})
    byid = {id(c.tr): c for c in rs.free}; rebuilt = {}
    for t in tr:
        c = byid.get(id(t))
        if c is None: continue
        holds = {x: s.value(V[v]) * U for x, v in c.hold.items() if s.value(V[v])}
        T = rt.run(t.kind, t.route, holds, add=t.add); dep = s.value(V[c.D]) * U
        n = Train.from_run(cfg, t.kind, t.route, T, dep, holds=holds, note=t.note, nolink=t.nolink, add=t.add); n.tag = t.tag; n.src = t.src; n.cars = t.cars; rebuilt[id(t)] = n
        print(f"   {t.kind} {t.o}{fmt(t.dep(t.o))}発 → {fmt(dep)}発、{t.d}{fmt(t.arr(t.d))}着 → {fmt(n.arr(n.d))}着  停車延長 {t.holds} → {holds}")
    out = [rebuilt.get(id(t), t) for t in tr]
    for t in out:
        if t.src is not None and id(t.src) in rebuilt: t.src = rebuilt[id(t.src)]
    cs, tc, pv = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:10]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    save_day(a.out, a.config, out, {"作り方": f"{a.day} の判定で引っかかった {len(pick)} 本を決め直した", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}),
                                    "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pv)}})
    print("保存", a.out)


if __name__ == "__main__":
    main()
