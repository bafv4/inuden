"""早朝・深夜の急行停車駅の手当て：各停の秋田台発着を犬塚まで延ばす（2026-11-11 本人の決定「秋田台始発終着の各停を延長」。旧 early.py の FAR=ext3 の主な部分）。
使い方（犬電 のフォルダで）: python dia2/far.py 1日のフォルダ 出力フォルダ [--time 秒]
・延ばす列車：設定 [allday.far] の早朝（軒屋の発着が until より前）・深夜（since から）の、各停の秋田台発着。
  下りは軒屋〜秋田台の時刻を変えず、秋田台から先で待ってよい。上りは秋田台から先（軒屋側）の時刻を変えず、犬塚を早く出て途中で待ってよい。
  犬塚に着くのが [allday].arr_end より遅い下りは新狛野まで、犬塚を出るのが first_up より早い上りは新狛野から（end_stations・start_stations のうち間に合う駅）。
・待つ駅と時間は rush.py と同じモデルで、停車延長の合計が最小になるように解く（ほかの列車は動かさない）。
"""
import os, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from runtime import Runtime
from pattern import U
from train import Train, fmt
from dayplan import load_day, save_day, report, from_rec, to_rec, name_frame, ref_time
from rush import Rush
from ortools.sat.python import cp_model


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=300)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day)
    cfg = Config.load(a.config); rt = Runtime(cfg); ad = cfg.raw["allday"]; far = ad["far"]
    tr = [from_rec(cfg, rt, to_rec(t)) for t in tr0]
    until, since, X0, X1 = hms(far["until"]), hms(far["since"]), far["from"], far["to"]
    fu, ae = hms(ad["first_up"]), hms(ad["arr_end"])
    spec = {}; new = []; log = []
    for t in tr:
        nm, fr = name_frame(t); r = ref_time(cfg, t)
        if not (t.kind == far["kind"] and nm == far["kind"] and (r < until or r >= since)): new.append(t); continue
        if t.dir == "D" and t.d == X0:
            for end in [X1] + [x for x in reversed(cfg.route(X0, X1)[1:-1]) if x in ad["end_stations"]]:
                rr = cfg.route(t.o, end); T = rt.run(t.kind, rr, t.holds, add=t.add)
                n = Train.from_run(cfg, t.kind, rr, T, t.dep(t.o), holds=t.holds, note=t.note, add=t.add); n.tag = t.tag
                if n.arr(end) + 600 <= ae: break         # 待つぶん（10分まで）を見込んで間に合う駅
            else: new.append(t); continue
            new.append(n); oc = {x for x in rr[rr.index(X0):-1] if n.stopped(x)}
            spec[id(n)] = {"lo": n.dep(n.o), "hi": n.dep(n.o), "hold_at": oc}
            log.append((n, t))
        elif t.dir == "U" and t.o == X0:
            got = None
            for st in [X1] + [x for x in reversed(cfg.route(X1, X0)[1:-1]) if x in ad["start_stations"]]:
                rr = cfg.route(st, t.d); T = rt.run(t.kind, rr, t.holds, add=t.add); base = t.dep(X0) - dict(zip(rr, T))[X0][1]
                if base - 900 >= fu: got = (rr, T, base); break   # 途中で待つぶん（15分まで）を見込んで、first_up より後に出られる駅
            if got is None: new.append(t); continue
            rr, T, base = got
            n = Train.from_run(cfg, t.kind, rr, T, base, holds=t.holds, note=t.note, add=t.add); n.tag = t.tag
            new.append(n); oc = {x for x in rr[1:rr.index(X0) + 1] if n.stopped(x)}
            spec[id(n)] = {"lo": base - 900, "hi": base, "hold_at": oc, "pins": [(X0, "発", t.dep(X0))]}
            log.append((n, t))
        else: new.append(t)
    print(f"延ばす各停 {len(spec)} 本")
    class A: pass
    o = A(); o.pol = {}; o.window = ["4:00", "26:30"]; o.free = ["0:00", "0:00"]; o.extra_range = ["0:00", "0:00"]; o.extras = []
    o.move = 900; o.spacing = ["0:00", "0:00"]; o.spacing_w = 0; o.target = 0; o.kgap = {}; o.kinds = set(); o.spec = spec
    rs = Rush(cfg, rt); rs.relax = set(filter(None, os.environ.get("RELAX", "").split(","))); rs.soft_cum = os.environ.get("SOFT") == "1"     # 原因を探すとき：RELAX＝外す決まり、SOFT=1＝線の数を超えてよい（超えた駅を出す）
    ck0 = __import__("rules").Checker(cfg); bad0 = ck0.conflicts(tr)
    rs.skip_turn_at = {c[2] for c in bad0 if c[0] == "occ"} | {X1}     # すでに折返しで引っかかっている駅と、延ばした先の駅の折返しは運用の段で（ここでは数えない）
    keep_end = {t.o if t.dir == "D" else t.d for t in new if id(t) in spec}       # 延ばす列車の軒屋側の終点：時刻を変えないので、その駅の折返しもここでは数えない（2026-11-23 軒屋の留置線が、ほかの列車の都合で1本あふれて解なしになった）
    rs.skip_turn_at |= keep_end
    print("折返しを数えない駅：", sorted(rs.skip_turn_at))
    m, parts = rs.build(new, o)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m); nm_ = s.status_name(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print("解が見つからなかった：", nm_); sys.exit(1)
    V = m.vars; pv = {k: s.value(v) / rs.Q for k, v in parts.items()}
    print(f"{nm_}  評価 {sum(pv.values()):.1f} {pv}")
    for key, ov in getattr(m, "overs", []):
        if s.value(V[ov]): print("   線の数を超えた：", key, s.value(V[ov]))
    byid = {id(c.tr): c for c in rs.free}
    out = []
    for t in new:
        c = byid.get(id(t))
        if c is None: out.append(t); continue
        holds = {x: s.value(V[v]) * U for x, v in c.hold.items() if s.value(V[v])}
        T = rt.run(t.kind, t.route, holds, add=t.add); dep = s.value(V[c.D]) * U
        n = Train.from_run(cfg, t.kind, t.route, T, dep, holds=holds, note=t.note, add=t.add); n.tag = t.tag; out.append(n)
        old = next(o_ for nn, o_ in log if nn is t)
        add = {x: v - old.holds.get(x, 0) for x, v in holds.items() if v != old.holds.get(x, 0)}
        print(f"   {'下り' if n.dir == 'D' else '上り'} 各停 {n.o}{fmt(n.dep(n.o))} → {n.d}{fmt(n.arr(n.d))}（元 {old.o}→{old.d}）  増やした停車 {add}")
    cs, tc, pvs = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:12]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    save_day(a.out, a.config, out, {"作り方": f"{a.day} の早朝・深夜の各停 {X0}発着を {X1} まで延ばした", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}), "延長の待ち": pv,
                                     "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pvs)}})
    print("保存", a.out)


if __name__ == "__main__":
    main()
