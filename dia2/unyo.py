"""運用：編成の数の帳簿（駅ごとに置いてある編成の数を時刻順に数える）。
使い方（犬電 のフォルダで）: python dia2/unyo.py 1日のフォルダ [--show 駅,…]（帳簿を見る）
                          python dia2/unyo.py plan 1日のフォルダ 出力フォルダ（回送を足して時刻を決める）
・折返しの組み合わせは rules.Checker.link（着いた順・同じ組どうし・min_turn 以上）。相手のない出発は、その駅に置いてある編成（夜を越したもの・留置線・車庫）から出る。相手のない到着は、その駅に置く。
・駅ごとに、朝に要る編成の数（その日のうちでいちばん足りなくなる数）・夜に残る編成の数・日中にいちばん多く置く数を出し、夜に置ける数（sidings＋night_platforms）と比べる。
  夜に残る数と朝に要る数が駅ごとに合わなければ、夜（か朝）の回送で運ぶ必要がある。全駅の合計は必ず合う。
"""
import os, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from rules import Checker
from train import fmt
from config import hms
from dayplan import load_day


def ledger(cfg, trains):
    ck = Checker(cfg); links = ck.link(trains)
    used = {id(A) for A in links.values() if A is not None}
    ev = {}
    for t in trains:
        if t.note == "車両回送": continue          # 車両だけの回送（cars.py）は編成の帳簿に入れない
        if not (t in links and links[t] is not None): ev.setdefault(t.o, []).append((t.dep(t.o), -1, t))     # 置いてある編成から出る
        if id(t) not in used: ev.setdefault(t.d, []).append((t.arr(t.d), +1, t))                             # 着いて置く
    out = {}
    for X, L in ev.items():
        L.sort(key=lambda z: (z[0], -z[1])); s = 0; low = 0; high = 0; hist = []
        for tm, d, t in L:
            s += d; low = min(low, s); high = max(high, s); hist.append((tm, s, d, t))
        st = cfg.st(X); cap = st.get("sidings", 0) + st.get("night_platforms", 0)
        # 夜は、切り離した車両を置く留置線（[cars].keep の両数ぶんの線。[ops].night_reserve で駅ごとに上書き）を空けておく（2026-11-23 本人「夜は車庫へ寄せる」）
        keep = cfg.raw.get("cars", {}).get("keep", {}).get(X, 0); sc = st.get("siding_cars", 8)
        nr = cfg.raw.get("ops", {}).get("night_reserve")      # 試した結果（day_bansen3）かえって悪くなったので、既定では空けない。{"秋田台" = 1, …} か "keep"（keep の両数ぶん）で空ける
        if nr == "keep": cap -= -(-keep // sc)
        elif isinstance(nr, dict): cap -= nr.get(X, 0)
        out[X] = {"朝に要る": -low, "夜に残る": s - low, "日中の最多": high - low, "置ける数": cap, "hist": [(tm, s - low, d, t) for tm, s, d, t in hist]}
    return out, links


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("--show", default="", help="出入りを時刻順に出す駅（カンマ区切り）")
    a = ap.parse_args()
    cfg, rt, tr, meta = load_day(a.day)
    L, links = ledger(cfg, tr)
    tot0 = sum(v["朝に要る"] for v in L.values()); tot1 = sum(v["夜に残る"] for v in L.values())
    print(f"列車 {len(tr)}  編成 {tot0}（朝） / {tot1}（夜）")
    print(f"{'駅':<6} 朝に要る 夜に残る 差 日中の最多 置ける数")
    for X, v in sorted(L.items(), key=lambda z: -z[1]["朝に要る"]):
        mark = []
        if v["朝に要る"] > v["置ける数"] or v["夜に残る"] > v["置ける数"]: mark.append("夜に置ききれない")
        if v["夜に残る"] != v["朝に要る"]: mark.append("夜の回送が要る")
        print(f"{X:<6} {v['朝に要る']:>4} {v['夜に残る']:>8} {v['夜に残る'] - v['朝に要る']:>+3} {v['日中の最多']:>8} {v['置ける数']:>6}  {'・'.join(mark)}")
    for X in [x for x in a.show.split(",") if x]:
        print(f"== {X}")
        print(" ".join(f"{fmt(tm)}{'着' if d > 0 else '発'}{t.kind[0]}{s}" for tm, s, d, t in L[X]["hist"]))


if __name__ == "__main__" and not (len(sys.argv) > 1 and sys.argv[1] == "plan"):
    main()


# ---- 回送の計画と時刻決め
def kaisou(cfg, rt, o, d, dep):
    from train import Train
    r = cfg.route(o, d); T = rt.run("回送", r, {})
    t = Train.from_run(cfg, "回送", r, T, dep, note="回送", nolink=True); t.tag = f"回送{o}→{d}"
    return t


def chain(cfg, rt, X, legs_to, start, back=False):
    """X から車庫まで（back なら車庫から X まで）の回送のつながり。legs_to は経路の駅の並び"""
    path = [X] + legs_to if not back else list(reversed([X] + legs_to))
    out = []; tm = start
    for a, b in zip(path, path[1:]):
        k = kaisou(cfg, rt, a, b, tm)
        if out: k.src = out[-1]
        out.append(k); tm = k.arr(b) + cfg.st(b)["min_turn"]
    return out


def plan(cfg, rt, trains, log):
    oc = cfg.raw["ops"]; depots = set(oc["depots"]); route = {k: [x for x in v.split(",")] for k, v in oc["route"].items()}
    new = []                       # (回送のつながり, 窓の種類, 基準の時刻)
    # 1. 増発の入庫：着いたら車庫へ
    named0 = {id(z.src) for z in trains if z.src is not None}
    for t in trains:
        if t.note == "増発" and t.d == "軒屋" and id(t) not in named0:     # 軒屋で折り返さない増発だけ入庫する（折り返した下りは、着いた駅＝元の始発駅に置く）
            ch = chain(cfg, rt, t.d, route[t.d], t.arr(t.d) + cfg.st(t.d)["min_turn"]); ch[0].src = t
            new.append((ch, "after", t.arr(t.d))); log.append(f"増発の入庫：{t.d}{fmt(t.arr(t.d))}着 → {'・'.join(k.d for k in ch)}")
    # 1b. 設定 [[ops.out]] の列車：着いたら車庫へ（2026-11-23 快速を急行に置き換えて軒屋に遅く着く編成が、そのあとの折返しを1本ずつずらしたため）
    for e in oc.get("out", []):
        hit = [t for t in trains if t.kind == e["kind"] and t.o == e["o"] and t.d == e["at"] and abs(t.dep(t.o) - hms(e["dep"])) <= e.get("tol", 120)]
        if len(hit) != 1: log.append(f"注意：着いたら車庫へ入れる列車が見つからない {e}"); continue
        t = hit[0]; X = t.d
        ch = chain(cfg, rt, X, route[X], t.arr(X) + cfg.st(X)["min_turn"]); ch[0].src = t
        new.append((ch, "after", t.arr(X))); log.append(f"着いたら入庫：{t.kind} {t.o}{fmt(t.dep(t.o))}発の編成 {X}{fmt(t.arr(X))}着 → {'・'.join(k.d for k in ch)}")
    eve = hms(oc.get("evening", "21:00")); grp = Checker(cfg).turn_group
    # 2. 夜に置く数を決め、朝の送り込み・夜の入庫を足す。足したことで組み合わせが変わるので、足すものがなくなるまで繰り返す
    for rnd in range(6):
        allk = [k for ch, _, _ in new for k in ch]; L, links = ledger(cfg, trains + allk); added = 0
        named = {id(z.src) for z in trains + allk if z.src is not None}
        for X, v in sorted(L.items()):
            if X in depots or X not in route: continue
            n = min(v["夜に残る"], v["朝に要る"], v["置ける数"]); s = n; need = []; placed = []
            for tm, _, d, t in v["hist"]:
                if d < 0:
                    if s > 0: s -= 1
                    else: need.append(t)
                    placed = []                # 置いた編成がそのあと出ていくなら、夜まで残るのはそれより後に着いたもの
                else: s += 1; placed.append(t)
            for t in need:             # 送り込み：車庫から、発車の min_turn 前までに着く
                ch = chain(cfg, rt, X, route[X], 0, back=True)
                run = ch[-1].arr(X) - ch[0].dep(ch[0].o)
                ch = chain(cfg, rt, X, route[X], t.dep(X) - cfg.st(X)["min_turn"] - run, back=True)
                t.src = ch[-1]; added += 1
                new.append((ch, "before", t.dep(X))); log.append(f"送り込み：{'・'.join(k.o for k in ch)} → {X}（{t.kind} {fmt(t.dep(X))}発のため）")
            extra = s - n
            # 夜に車庫へ送る編成：駅で待つ編成の列（着いた順。1編成で往復する系統は除く）を時刻順にたどり、eve から後に日中（12〜15時）より多くたまったら、着いたばかりの編成を送る。足りなければ夜まで残るものから
            q = []; base = 0; cand = []
            evs = sorted([(t.arr(X), 1, t) for t in trains + allk if t.d == X and not t.nolink and id(t) not in named and not grp(t)]
                         + [(t.dep(X), -1, t) for t in trains if t.o == X and not t.nolink and t.src is None and not grp(t)], key=lambda z: (z[0], -z[1]))
            for tm, d, t in evs:
                if d > 0: q.append(t)
                elif q: q.pop(0)
                if 12 * 3600 <= tm < 15 * 3600: base = max(base, len(q))
                if tm >= eve and d > 0 and len(q) > base and len(cand) < extra: cand.append(q.pop())
            cand += [t for t in placed if t not in cand]
            for t in cand[:max(0, extra)]:
                ch = chain(cfg, rt, X, route[X], t.arr(X) + cfg.st(X)["min_turn"]); ch[0].src = t; added += 1
                new.append((ch, "after", t.arr(X))); log.append(f"夜の入庫：{X}{fmt(t.arr(X))}着の{t.kind} → {'・'.join(k.d for k in ch)}")
            if extra < 0 and rnd == 0: log.append(f"注意：{X} は夜に {-extra} 本足りない（夜に車庫から運ぶ回送はまだ作っていない）")
        if not added: break
    # 3. 車庫どうしの過不足：夜に、余る車庫から足りない車庫へ
    allk = [k for ch, _, _ in new for k in ch]; L, _ = ledger(cfg, trains + allk)
    sur = [X for X in depots if X in L for _ in range(max(0, L[X]["夜に残る"] - L[X]["朝に要る"]))]
    dfc = [X for X in depots if X in L for _ in range(max(0, L[X]["朝に要る"] - L[X]["夜に残る"]))]
    for a_, b_ in zip(sur, dfc):
        last = max(t.arr(a_) for t in trains + allk if t.d == a_)
        k = kaisou(cfg, rt, a_, b_, last + 600)
        new.append(([k], "after", last)); log.append(f"夜の車庫どうし：{a_} → {b_}")
    return new


def place(cfg, rt, trains, new, a, log):
    from rush import Rush
    from ortools.sat.python import cp_model
    from pattern import U
    W = cfg.raw["ops"].get("window", 3600)
    day = trains + [k for it in new for k in it[0]]
    spec = {}
    for item in new:
        ch, kind, ref = item[:3]; W = item[3] if len(item) > 3 else cfg.raw["ops"].get("window", 3600)
        for k in ch:
            dep = k.dep(k.o)
            ha = set(k.route[1:-1])         # 運転停車する駅で待ってよい
            if kind == "after": spec[id(k)] = {"lo": dep, "hi": dep + W, "hold_at": ha, "nom": dep}
            else: spec[id(k)] = {"lo": dep - W, "hi": dep, "hold_at": ha, "nom": dep}      # 決めた時刻（nom）からのずれを減点する（必要な直前に運ぶため）
    class O: pass
    o = O(); o.pol = {}; o.window = ["3:00", "27:30"]; o.free = ["0:00", "0:00"]; o.extra_range = ["0:00", "0:00"]; o.extras = []
    o.move = 3600; o.spacing = ["0:00", "0:00"]; o.spacing_w = 0; o.target = 0; o.kgap = {}; o.kinds = set(); o.spec = spec
    rs = Rush(cfg, rt); rs.relax = set(getattr(a, "relax", set())); rs.soft_cum = getattr(a, "soft_cum", True); m, parts = rs.build(day, o)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): log.append(f"回送の時刻が決まらなかった（{s.status_name(st)}）"); return None
    V = m.vars; byid = {id(c.tr): c for c in rs.free}; rebuilt = {}
    for key, v in m.overs:
        if s.value(V[v]): log.append(f"線が足りない：{key} で {s.value(V[v])} 本あふれる")
    for t in day:
        c = byid.get(id(t))
        if c is None: continue
        holds = {x: s.value(V[v]) * U for x, v in c.hold.items() if s.value(V[v])}
        T = rt.run(t.kind, t.route, holds, add=t.add); dep = s.value(V[c.D]) * U
        from train import Train
        n = Train.from_run(cfg, t.kind, t.route, T, dep, holds=holds, note=t.note, nolink=t.nolink, add=t.add); n.tag = t.tag; n.src = t.src; n.cars = t.cars; rebuilt[id(t)] = n
    out = [rebuilt.get(id(t), t) for t in day]
    for t in out:                   # 名指しの相手も置きかえる
        if t.src is not None and id(t.src) in rebuilt: t.src = rebuilt[id(t.src)]
    return out


def run_plan():
    from config import Config
    from runtime import Runtime
    from dayplan import save_day, from_rec, to_rec, report
    ap = argparse.ArgumentParser(); ap.add_argument("cmd"); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=300)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day)
    cfg = Config.load(a.config); rt = Runtime(cfg)
    m_ = {id(t): from_rec(cfg, rt, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
    for t0, t in zip(tr0, tr):
        if t0.src is not None: t.src = m_[id(t0.src)]
    log = []; new = plan(cfg, rt, tr, log)
    for x in log: print("  ", x)
    out = place(cfg, rt, tr, new, a, log)
    if out is None: print(log[-1]); sys.exit(1)
    for x in log:
        if x.startswith("線が足りない"): print("  ", x)
    cs, tc, pv = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:12]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    L, _ = ledger(cfg, out)
    print("回送", sum(1 for t in out if t.kind == "回送"), "本")
    for X, v in sorted(L.items(), key=lambda z: -z[1]["朝に要る"]):
        print(f"   {X:<6} 朝 {v['朝に要る']} 夜 {v['夜に残る']} 置ける {v['置ける数']} {'夜に置ききれない' if max(v['朝に要る'], v['夜に残る']) > v['置ける数'] else ''}{' 合わない' if v['朝に要る'] != v['夜に残る'] else ''}")
    save_day(a.out, a.config, out, {"作り方": f"{a.day} に回送（増発の入庫・送り込み・夜の入庫）を足した", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}),
                                    "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pv)}, "回送": log})
    print("保存", a.out)


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "plan":
    run_plan(); sys.exit(0)
