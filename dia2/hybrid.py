"""新狛野と犬塚の併用（2026-11-23 本人「新狛野との併用を試してみてください」）：犬塚を発着する列車のうち、新狛野で作業の時間（切り離し1分・増結2分）を足しても
ほかの列車とぶつからないものだけ新狛野で増結・切り離しし、ほかは犬塚で行う。
使い方（犬電 のフォルダで）: python dia2/hybrid.py 1日のフォルダ（回送の計画まで） 出力フォルダ --config dia2/inuden_hybrid.toml [--rounds 3]
・両数を決め（cars.py と同じ）、新狛野で両数が変わる犬塚発着の列車を1本ずつ、cars.py work と同じ形で入るか試す。入らない列車を設定の split_skip に足して、
  両数を決め直す。入らない列車がなくなるまで繰り返す。最後に split_skip を書いた設定の写しと、両数を入れた1日（車両だけの回送なし）を保存する。
"""
import os, sys, argparse, io, re
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config
from runtime import Runtime
from dayplan import load_day, save_day, from_rec, to_rec, report
from rush import Rush
from ortools.sat.python import cp_model
import cars as C


def fits(cfg, rt, tr, t, sec):
    cc = cfg.raw["cars"]; X = cc["split_at"]
    w = cc["cut_sec"] if t.cars[0] > t.cars[1] else cc["join_sec"]; i = t.index(X); base = t.holds.get(X, 0)
    if t.dir == "D": sp = {"lo": t.dep(t.o), "hi": t.dep(t.o), "hold_at": set(t.route[i + 1:-1]), "min_hold": {X: base + w}}
    else: sp = {"lo": t.dep(t.o) - 900, "hi": t.dep(t.o), "hold_at": set(t.route[1:i]), "min_hold": {X: base + w}, "pins": [(X, "発", t.dep(X))]}
    class O: pass
    o = O(); o.pol = {}; o.window = ["4:00", "27:00"]; o.free = ["0:00", "0:00"]; o.extra_range = ["0:00", "0:00"]; o.extras = []
    o.move = 900; o.spacing = ["0:00", "0:00"]; o.spacing_w = 0; o.target = 0; o.kgap = {}; o.kinds = set(); o.spec = {id(t): sp}
    rs = Rush(cfg, rt); rs.soft_cum = True; m, parts = rs.build(tr, o)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = sec; s.parameters.num_workers = 8
    return s.solve(m.m) in (cp_model.OPTIMAL, cp_model.FEASIBLE)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out"); ap.add_argument("--config", default=os.path.join(HERE, "inuden_hybrid.toml"))
    ap.add_argument("--rounds", type=int, default=3); ap.add_argument("--sec", type=float, default=20)
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day); skip = []
    for rnd in range(a.rounds):
        cfg = Config.load(a.config); cfg.raw["cars"]["split_skip"] = list(skip); rt = Runtime(cfg)
        m_ = {id(t): from_rec(cfg, rt, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
        for t0, t in zip(tr0, tr):
            if t0.src is not None: t.src = m_[id(t0.src)]
        chs, cars, bad = C.run(cfg, tr)
        for t in tr: t.cars = cars[id(t)]
        cand = [t for t in tr if t.cars and len(t.cars) == 2 and t.cars[0] != t.cars[1] and not C.goes_far(cfg, t)]
        ng = [t for t in cand if C.train_key(t) not in skip and not fits(cfg, rt, tr, t, a.sec)]
        print(f"{rnd + 1}回め：新狛野で変える犬塚発着の列車 {len(cand)} 本、入らない {len(ng)} 本", [C.train_key(t) for t in ng])
        if not ng: break
        skip += [C.train_key(t) for t in ng]
    # 設定の写し（split_skip を書き足したもの）と1日を保存
    os.makedirs(a.out, exist_ok=True)
    txt = io.open(a.config, encoding="utf-8").read()
    line = "split_skip = [" + ", ".join(f'"{k}"' for k in skip) + "]   # 新狛野で作業の時間が取れない列車（hybrid.py が調べた）。犬塚で増結・切り離しする\n"
    txt = re.sub(r"(\[cars\]\n)", r"\1" + line.replace("\\", "\\\\"), txt, count=1)
    cp = os.path.join(a.out, os.path.basename(a.config)); io.open(cp, "w", encoding="utf-8").write(txt)
    cs, tc, pv = report(cfg, tr, "1日ぶんの判定")
    save_day(a.out, cp, tr, {"作り方": f"{a.day} の両数を、新狛野と犬塚の併用で決めた（車両だけの回送なし）", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}), "新狛野で変えない列車": skip})
    print("保存", a.out, "新狛野で変えない", len(skip), "本")


if __name__ == "__main__":
    main()
