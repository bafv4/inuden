"""一緒に解く：駅ごとに、番線・夜を越す編成の置き場・切り離した車両の両数・車両だけの回送（いつ何両）を1つのモデルで決める（2026-11-23 本人「一緒に解くモデルを作り、かつ始発の時間に運んでくるのではなく、必要なタイミングで運ぶ」）。
使い方（犬電 のフォルダで）: python dia2/joint.py 1日のフォルダ（両数を決め、車両だけの回送のないもの） 出力フォルダ [--time 秒]
・駅ごと（[ops].route に車庫までの経路がある駅）に、bansen.solve_station を trip つきで解く：5分ごとの区切りに「車庫へ何両」「車庫から何両」を変数にし、
  置いてある車両の両数（マイナスにならない・1日で元に戻る）と、留置線などの両数・線数（折返しで外へ出る編成・留置線に置く夜の編成と合わせて）を式で守る。
  評価は、あふれ（重い）＋回送の本数＋置いてある車両の両×時間（必要な直前に運ぶほど小さい）。
・決まった回送を列車にして（経路は [ops].route）、ほかの列車とぶつからない時刻を探す（unyo.place）。車庫どうしの過不足は夜に運ぶ。
・最後に、1日ぶんを判定にかけて保存する。番線・置き場の確かめは、保存したものに bansen.py・audit_siding.py をかけて行う。
"""
import os, sys, argparse
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config
from runtime import Runtime
from rules import Checker
from train import fmt
from dayplan import load_day, save_day, report, from_rec, to_rec
import bansen as B
import unyo as U


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=60)
    ap.add_argument("--place-time", type=float, default=300); ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--w-trip", type=int, default=3000); ap.add_argument("--w-hold", type=int, default=1); ap.add_argument("--slot", type=int, default=300)
    ap.add_argument("--lead", action="store_true", help="運ぶ車両の着く・出る時刻のずれ（作業・折返し）をモデルに入れる"); ap.add_argument("--hard", action="store_true")
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day); cfg = Config.load(a.config); rt = Runtime(cfg); B._CFG = cfg
    m_ = {id(t): from_rec(cfg, rt, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
    for t0, t in zip(tr0, tr):
        if t0.src is not None: t.src = m_[id(t0.src)]
        t.cars = t0.cars
    assert not any(t.note == "車両回送" for t in tr), "車両だけの回送のない1日を渡す（cars.py plan --no-moves）"
    oc = cfg.raw["ops"]; depots = set(oc["depots"]); route = {k: v.split(",") for k, v in oc["route"].items()}
    cc = cfg.raw["cars"]; work = cc.get("work", 300); W = cc.get("window", 1200)
    links = Checker(cfg).link(tr); items = B.items_of(cfg, tr, links); B.overtaken(items)
    by = defaultdict(list)
    for it in items: by[it["X"]].append(it)
    stays, _ = B.stays_of(items); E = B.car_events(cfg, tr)
    fside = defaultdict(list)
    for it in items:
        sd = it.get("side")
        if isinstance(sd, dict) and it["role"] == "arr": fside[sd["X"]].append((sd["out"], sd["back"], (sd["A"].cars or [8])[-1]))
    trips = []; summary = []
    for X in sorted(x for x in E if x not in depots):
        if not any(d for _, d in E[X]): continue
        st = B.St(cfg, X); sy = [z for z in stays if z["X"] == X]
        res, nm = B.solve_station(cfg, st, by[X], a, sy, fside.get(X, []), None,
                                  trip={"events": E[X], "route": X in route, "slot": a.slot, "w_trip": a.w_trip, "w_hold": a.w_hold,
                                        "lead_in": (work + cfg.st(X)["min_turn"]) if a.lead else 0, "lag_out": work if a.lead else 0})
        if res is None: print(f"{X}：解けない（{nm}）"); continue
        summary.append((X, nm, st.over_v, st.overn_v, st.L0, len(st.trips), sum(n for _, n, _ in st.trips)))
        for dr, n, tm in st.trips: trips.append((X, dr, n, tm))
    print("駅ごと（状態・あふれ両・線・前の晩から置く両・回送の本数・両数）：")
    for z in summary: print("   ", z)
    # 車両だけの回送を列車に
    new = []; log = []
    for X, dr, n, tm in sorted(trips, key=lambda z: z[3]):
        if X not in route: log.append(f"注意：{X} の車庫までの経路がない"); continue
        path = [X] + route[X] if dr == "out" else list(reversed([X] + route[X]))
        if dr == "out": t0 = tm + work
        else:
            run = 0
            for a_, b_ in zip(path, path[1:]):
                k = U.kaisou(cfg, rt, a_, b_, 0); run += k.arr(b_) + cfg.st(b_)["min_turn"]
            t0 = tm - work - run
        legs = []; tt = t0
        for a_, b_ in zip(path, path[1:]):
            k = U.kaisou(cfg, rt, a_, b_, tt); k.note = "車両回送"; k.cars = [n]; k.tag = f"車両回送{a_}→{b_}"
            if legs: k.src = legs[-1]
            legs.append(k); tt = k.arr(b_) + cfg.st(b_)["min_turn"]
        new.append((legs, "after" if dr == "out" else "before", tm, W))
        log.append(f"車両回送：{'・'.join([legs[0].o] + [k.d for k in legs])} {n}両（{X} {fmt(tm)} {'から車庫へ' if dr == 'out' else 'の増結・発車のため'}）")
    # 車庫どうしの過不足（夜に）
    bal = {D: 0 for D in depots}
    for X, dr, n, tm in trips:
        if X in route: bal[route[X][-1]] += n if dr == "out" else -n
    for D in depots: bal[D] += sum(d for _, d in E.get(D, []))
    sur = [D for D in depots if bal[D] > 0]; dfc = [D for D in depots if bal[D] < 0]; mx = max(cc["choices"])
    for s_ in sur:
        for d_ in dfc:
            n = min(bal[s_], -bal[d_])
            while n > 0:
                q = min(n, mx); k = U.kaisou(cfg, rt, s_, d_, 25.5 * 3600); k.note = "車両回送"; k.cars = [q]; k.tag = f"車両回送{s_}→{d_}"
                new.append(([k], "after", 25.5 * 3600, 3600)); log.append(f"車両回送：{s_}・{d_} {q}両（車庫どうし・夜）"); bal[s_] -= q; bal[d_] += q; n -= q
    print(f"車両だけの回送 {len(new)} 組（{sum(len(z[0]) for z in new)} 本）")
    for x in log: print("   ", x)
    class O: pass
    o = O(); o.time = a.place_time; o.workers = a.workers; o.soft_cum = not a.hard     # --hard：線の数を必ず守る（解なしになることがある）
    out = U.place(cfg, rt, tr, new, o, log)
    if out is None: print(log[-1]); sys.exit(1)
    for x in log:
        if x.startswith("線が足りない"): print("   ", x)
    cs, tc, pv = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:10]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    save_day(a.out, a.config, out, {"作り方": f"{a.day} に、駅ごとに一緒に解いた車両だけの回送を足した", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}),
                                    "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pv)}, "車両回送": log, "駅ごと": [list(map(str, z)) for z in summary]})
    print("保存", a.out)


if __name__ == "__main__":
    main()
