"""朝の増発の折り返し：軒屋に着いた増発の編成を、下りの営業列車として元の始発駅へ折り返させる（2026-11-23 本人「下りの営業列車にする」）。
使い方（犬電 のフォルダで）: python dia2/turnback.py 1日のフォルダ 出力フォルダ [--wait 秒] [--move 秒] [--time 秒]
・増発（note＝増発）で軒屋に着く列車ごとに、同じ種別で 軒屋→その列車の始発駅 の下りを1本足す（編成はその増発から。src で名指し）。
・足した下りの発車は、軒屋に着いてから min_turn〜wait 秒のあいだで探す。途中の停車延長も使ってよい。
・--move を付けると、朝（軒屋発 7:30〜9:30）の下りの急行・各停も、元の発車の前後 move 秒まで動かしてよい（既定 0＝動かさない）。
・決まり・評価は rush.py と同じモデル。解いたあと1日ぶんを判定にかけて保存する。
"""
import os, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from runtime import Runtime
from pattern import U
from train import Train, fmt
from dayplan import load_day, save_day, report, from_rec, to_rec
from rush import Rush
from ortools.sat.python import cp_model


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=300)
    ap.add_argument("--wait", type=int, default=2400); ap.add_argument("--move", type=int, default=0)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day)
    cfg = Config.load(a.config); rt = Runtime(cfg)
    m_ = {id(t): from_rec(cfg, rt, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
    for t0, t in zip(tr0, tr):
        if t0.src is not None: t.src = m_[id(t0.src)]
    X = "軒屋"; mt = cfg.st(X)["min_turn"]; spec = {}; new = []
    for t in sorted([t for t in tr if t.note == "増発" and t.d == X], key=lambda t: t.arr(X)):
        r = cfg.route(X, t.o); T = rt.run(t.kind, r, {}); dep = t.arr(X) + mt
        n = Train.from_run(cfg, t.kind, r, T, dep, note="増発", nolink=True); n.tag = f"増発{t.kind}{X}"; n.src = t   # 着いた先では着いた順の組み合わせに入れない（置く。つなぎ先は運用で）
        new.append(n); spec[id(n)] = {"lo": dep, "hi": t.arr(X) + a.wait, "hold_at": {x for x in r[1:-1]}}
    if a.move:
        for t in tr:
            if t.dir == "D" and t.o == X and t.kind in ("急行", "各停") and not t.note and hms("7:30") <= t.dep(X) < hms("9:30"):
                spec[id(t)] = {"lo": t.dep(X) - a.move, "hi": t.dep(X) + a.move, "hold_at": {x for x in t.route[1:-1]}}
    print(f"足す下り {len(new)} 本・動かしてよい既存の下り {len(spec) - len(new)} 本")
    class O: pass
    o = O(); o.pol = {}; o.window = ["6:00", "11:30"]; o.free = ["0:00", "0:00"]; o.extra_range = ["0:00", "0:00"]; o.extras = []
    o.move = a.move; o.spacing = ["0:00", "0:00"]; o.spacing_w = 0; o.target = 0; o.kgap = {}; o.kinds = set(); o.spec = spec
    rs = Rush(cfg, rt); rs.soft_cum = True; m, parts = rs.build(tr + new, o)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print("解が見つからなかった：", s.status_name(st)); sys.exit(1)
    V = m.vars; pv = {k: s.value(v) / rs.Q for k, v in parts.items()}
    print(f"{s.status_name(st)}  評価 {sum(pv.values()):.1f} {pv}")
    for key, v in m.overs:
        if s.value(V[v]): print(f"   線が足りない：{key} で {s.value(V[v])} 本あふれる")
    byid = {id(c.tr): c for c in rs.free}; rebuilt = {}
    for t in tr + new:
        c = byid.get(id(t))
        if c is None: continue
        holds = {x: s.value(V[v]) * U for x, v in c.hold.items() if s.value(V[v])}
        T = rt.run(t.kind, t.route, holds, add=t.add); dep = s.value(V[c.D]) * U
        n = Train.from_run(cfg, t.kind, t.route, T, dep, holds=holds, note=t.note, nolink=t.nolink, add=t.add); n.tag = t.tag; n.src = t.src; rebuilt[id(t)] = n
        if t in new: print(f"   増発の折り返し：{n.kind} {X}{fmt(n.dep(X))} → {n.d}{fmt(n.arr(n.d))}（{fmt(t.src.arr(X))}着の{t.src.kind} {t.src.o}発から）  停車延長 {holds}")
        elif dep != t.dep(t.o) or holds != t.holds: print(f"   動かした下り：{n.kind} {X}{fmt(t.dep(X))} → {fmt(dep)}  停車延長 {t.holds} → {holds}")
    out = [rebuilt.get(id(t), t) for t in tr + new]
    for t in out:
        if t.src is not None and id(t.src) in rebuilt: t.src = rebuilt[id(t.src)]
    cs, tc, pvs = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:10]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    save_day(a.out, a.config, out, {"作り方": f"{a.day} の朝の増発を、軒屋で下りの営業列車として折り返させた", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}),
                                    "折り返しの評価": pv, "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pvs)}})
    print("保存", a.out)


if __name__ == "__main__":
    main()
