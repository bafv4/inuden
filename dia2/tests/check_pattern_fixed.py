"""照合：既知の日中パターンの列車をモデル（pattern.py）に固定して入れ、成り立つか（決まり・方針を満たすか）を見る。
使い方（犬電 のフォルダで）: PERF=3.3,60,100 python dia2/tests/check_pattern_fixed.py [パターン.pkl[:条件] …]
  パターン.pkl は dia2/tests/legacy/data の中の名前（既定は採用中の日中パターン cyc3_375_720_135_300_855_c.pkl）
  条件：all（決まり＋方針、既定）／rules（決まりだけ。方針は外す）／nothroat（軒屋の入口の決まりを外す）／old（これまでの判定と同じ決まりだけ）。0 を付けると速さの違う列車どうしの続行も90秒（例 rules0）
列車の時刻は dia2 の runtime で組み直し、pickle の時刻と一致することも確かめる。
"""
import os, sys, pickle, copy
HERE = os.path.dirname(os.path.abspath(__file__)); D2 = os.path.dirname(HERE); ROOT = os.path.dirname(D2)
LEG = os.path.join(HERE, "legacy"); sys.path.insert(0, os.path.join(LEG, "src")); sys.path.insert(0, D2)      # 前の判定（src/）と pickle（data/）は 2026-11-23 に legacy/ へ移した
os.chdir(os.path.join(LEG, "data"))         # pickle の名前・前の判定が読むファイルは legacy/data の中で探す
args = sys.argv[1:] or ["cyc3_375_720_135_300_855_c.pkl"]; sys.argv = [sys.argv[0], "cyc3_375_720_135_300_855_c.pkl"]; os.environ["PERF_QUIET"] = "1"
from morning_run import *
from config import Config
from runtime import Runtime
from pattern import Pattern, Cls, U
from ortools.sat.python import cp_model
from legacy_names import n            # legacy の駅名（高砂町）をいまの駅名（栄町）に読みかえる

SVC = {"線内": 3, "奥雲線": 4}
MISMATCH = []
def classes(pt, tr):
    C = []
    for t in tr:
        if not (T(10, 0) <= t.dep(t.o) < T(11, 0)): continue
        note = f"接続{SVC[t.note]}" if t.note in SVC else ""
        c = Cls(pt.cfg, pt.rt, t.dir, t.kind, n(t.o), n(t.d), len(C), note); c.svc = SVC.get(t.note, 0)
        h0 = t.hold.get(t.o, 0); d0 = (t.dep0 + h0) % 3600
        assert d0 % U == 0 and all(v % U == 0 for v in t.hold.values()), (t.kind, t.o, d0)
        c.fix = (int(d0 // U), {n(x): int(v // U) for x, v in t.hold.items() if v and x != t.o})
        # 時刻の照合：runtime で組み直した時刻（＋停車延長）と pickle の時刻
        base = t.dep(t.o) - c.cd[n(t.o)]
        bad = [x for x in t.route if abs(c.ca[n(x)] + base + sum(v for y, v in t.hold.items() if y != t.o and c.idx[n(y)] < c.idx[n(x)]) - t.arr(x)) > 0.5]
        if bad: MISMATCH.append((t.kind, t.o, t.d, len(bad)))
        C.append(c)
    return C

for a in args:
    fn, _, mode = a.partition(":"); mode = mode or "all"
    cfg = Config.load(os.path.join(D2, "inuden.toml"))
    perf = os.environ.get("PERF", "2.5,40,80")      # pickle を作ったときの性能に合わせる（PERF がなければ採用版の 2.5・40・80）
    cfg.vehicle["start_accel"], cfg.vehicle["const_power_from"], cfg.vehicle["characteristic_from"] = map(float, perf.split(","))
    MISMATCH.clear()
    if mode.endswith("0"): cfg.rules["headway_diff"] = 0; mode = mode[:-1]
    if mode == "rules": cfg.raw["policy"] = {}
    if mode == "nothroat": cfg.raw["station"]["軒屋"].pop("throat", None); cfg._st = {}
    if mode == "old":       # これまでの判定と同じ決まりだけ（方針・終点の入口・始発と終着の最小間隔を外す）
        cfg.raw["policy"] = {}; cfg.raw["terminal_gap"] = {}; cfg.raw["station"]["軒屋"].pop("throat", None); cfg._st = {}
    pt = Pattern(cfg, Runtime(cfg))
    tr = pickle.load(open(fn, "rb"))[0]
    for t in tr: t.compute()
    C = classes(pt, tr)
    m, info = pt.build(C, fixed=True)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = 60; s.parameters.num_workers = 8
    st = s.solve(m.m)
    res = {cp_model.OPTIMAL: "成立", cp_model.FEASIBLE: "成立", cp_model.INFEASIBLE: "不成立"}.get(st, s.status_name(st))
    parts = {k: (s.value(v) / pt.Q if not isinstance(v, int) else v / pt.Q) for k, v in info["parts"].items()} if res == "成立" else {}
    print(f"{fn}（{a.partition(':')[2] or 'all'}）：{len(C)} 本  時刻が合わない列車 {len(MISMATCH)}  モデル {res}  定数の矛盾 {len(m.bad)}  評価 {round(sum(parts.values()), 1) if parts else '-'} {parts}")
