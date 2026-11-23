"""編成の組み方を1日全体で決める（2026-11-23 本人「運用の組み方をうまくする」→「試す」）。
両数の計画（列車ごとの両数・増結・切り離し・犬塚での分割・併合・車両だけの回送）はそのままにして、
各列車（区間）を「4両の編成 n4 本＋2両の編成 n2 本」で組むかを決める。
  ・4·n4＋2·n2＝その区間の両数、n4＋n2 ≦ 3（1本の列車につなぐ編成は3本まで）
  ・運用のつながりの前後（折返し・分割・併合）で長さごとの本数が変わるぶんは、その駅に置く・その駅から取る
    （減るぶんは着いた時刻に置き、増えるぶんは出る時刻に取る）。運用の始まりは駅から取り、終わりは駅に置く
  ・駅ごと・長さごとに、置いてある本数はマイナスにならない。1日で元の本数に戻る
  ・朝4時に駅・車庫にいる両数の合計（＝要る車両）を最小に。同じなら編成の本数を少なく
使い方（犬電 のフォルダで）: python dia2/fleet.py 1日のフォルダ（bansen.py の出力） [--config 設定] [--time 秒]
publish.py の運用表も、ここで決めた組み方を使う（solve を呼ぶ）。
"""
import os, sys, argparse
from collections import defaultdict, Counter
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from ortools.sat.python import cp_model
import cars as C
from train import fmt


def legs_of(day, t):
    """列車の区間：[(両数, 出る駅, 出る時刻, 着く駅, 着く時刻)]。犬塚で分割・併合する列車は2区間"""
    c = t.cars or [4]; sp = day.cfg.raw["cars"].get("split_at")
    if len(c) == 2 and sp in t._i and t.o != sp and t.d != sp:
        return [(c[0], t.o, t.dep(t.o), sp, t.arr(sp)), (c[1], sp, t.dep(sp), t.d, t.arr(t.d))]
    return [(c[0], t.o, t.dep(t.o), t.d, t.arr(t.d))]


def solve(day, time=60, workers=None, verbose=True, swap=False):
    """swap=False：折返しのつながりはそのまま（編成は増結・切り離しのぶんだけ駅に置く・駅から取る）。True：増結・切り離しのできる駅で、着いた編成と次に出る列車の組み合わせの入れ替えも認める（番線・置き場は確かめ直しが要る）"""
    cfg = day.cfg; chains = C.chains(cfg, day.op)
    work = cfg.raw["cars"].get("work", 300); regroup = cfg.raw["cars"].get("regroup", False)
    CHG = set(cfg.raw["cars"]["change_at"]) | set(cfg.raw["ops"]["depots"]) | {cfg.raw["cars"].get("split_at")}   # 編成をつないだり外したりできる駅
    m = cp_model.CpModel(); SZ = (4, 2); nunits = []
    comp = {}                 # (列車の id, 区間の番号) → {4: 変数, 2: 変数}
    ev = defaultdict(list)    # (駅, 長さ) → [(時刻, 順, 増減の式)]  順：0 置く（着く）・1 取る（出る）
    for ch in chains:
        seq = []
        for t in ch:
            for j, (c, a, ta, b, tb) in enumerate(legs_of(day, t)):
                v = {4: m.new_int_var(0, 2, f"a4_{id(t)}_{j}"), 2: m.new_int_var(0, 3, f"a2_{id(t)}_{j}")}
                m.add(4 * v[4] + 2 * v[2] == c); m.add(v[4] + v[2] <= 3); nunits.append(v[4] + v[2])
                comp[(id(t), j)] = v; seq.append((v, a, ta, b, tb, c))
        v0, a, ta, _, _, _ = seq[0]
        for s in SZ: ev[(a, s)].append((ta, 1, -v0[s]))                     # 運用の始まり：駅から取る
        for (v1, _, _, b, tb, c1), (v2, a2, ta2, _, _, c2) in zip(seq, seq[1:]):     # つながりの前後
            if b not in CHG or (c1 == c2 and not regroup):     # 増結・切り離しのできない駅（軒屋など）と、両数の変わらない折返し（[cars] regroup が false のとき）：組み方をそのまま次へ（両数の計画にない組み替えをしない）
                for s in SZ: m.add(v1[s] == v2[s])
                continue
            for s in SZ:
                p = m.new_int_var(0, 3, ""); q = m.new_int_var(0, 3, ""); m.add(p - q == v1[s] - v2[s])
                m.add(p <= v1[s]); m.add(q <= v2[s])          # 置けるのは持っている編成まで、取るのは次に要る編成まで
                if not swap:                                    # 入れ替えなし：置くか取るかの片方だけ（そのまま乗っている編成は外さない）
                    bp = m.new_bool_var(""); m.add(p == 0).only_enforce_if(bp); m.add(q == 0).only_enforce_if(bp.negated())
                ev[(b, s)].append((tb + work, 0, p)); ev[(a2, s)].append((ta2, 1, -q))      # 切り離した車両は作業の時間がたってからほかの列車に使える
        vz, _, _, b, tb, _ = seq[-1]
        for s in SZ: ev[(b, s)].append((tb + work, 0, vz[s]))                # 運用の終わり：駅に置く
    I0 = {}; obj_cars = []; obj_units = []
    for (X, s), L in ev.items():
        L.sort(key=lambda z: (z[0], z[1]))
        I0[(X, s)] = m.new_int_var(0, 60, f"I0_{X}_{s}")
        acc = I0[(X, s)]
        for _, _, e in L:
            acc = acc + e; m.add(acc >= 0)
        m.add(sum(e for _, _, e in L) == 0)                                  # 1日で元の本数に戻る
        obj_cars.append(s * I0[(X, s)]); obj_units.append(I0[(X, s)])
    m.minimize(10 ** 6 * sum(obj_cars) + 10 ** 3 * sum(obj_units) + sum(nunits))      # 両数 → 編成の本数 → 1本の列車につなぐ編成の数（4両の列車は4両1本で）
    sv = cp_model.CpSolver(); sv.parameters.max_time_in_seconds = time; sv.parameters.num_workers = workers or max(1, (os.cpu_count() or 4) - 2)
    st = sv.solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): raise SystemExit(f"組み方が決まらなかった：{sv.status_name(st)}")
    res = {k: {s: sv.value(v[s]) for s in SZ} for k, v in comp.items()}
    stock = {k: sv.value(v) for k, v in I0.items()}
    n4 = sum(v for (X, s), v in stock.items() if s == 4); n2 = sum(v for (X, s), v in stock.items() if s == 2)
    if verbose:
        print(f"組み方：{sv.status_name(st)}  編成 {n4 + n2} 本（4両 {n4}・2両 {n2}）・{4 * n4 + 2 * n2} 両  下界 {sv.best_objective_bound / 10 ** 6:.1f} 両")
        print("   朝4時に置いてある編成（駅：4両・2両）：", {X: (stock.get((X, 4), 0), stock.get((X, 2), 0)) for X in sorted({k[0] for k in stock}) if stock.get((X, 4), 0) or stock.get((X, 2), 0)})
    return res, stock, st


def main():
    import publish as P
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=60)
    ap.add_argument("--swap", action="store_true", help="着いた編成と次に出る列車の組み合わせの入れ替えも認める")
    a = ap.parse_args()
    day = P.Day(a.day, a.config)
    res, stock, st = solve(day, a.time, swap=a.swap)
    ct = Counter()
    for (tid, j), v in res.items(): ct[(v[4], v[2])] += 1
    print("   区間の組み方（4両の本数, 2両の本数）：", dict(ct.most_common()))


if __name__ == "__main__":
    main()
