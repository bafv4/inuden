"""試し：終点の入口・始発と終着の間隔・本人の方針を、わかっている日中パターンで確かめる。
使い方（犬電 のフォルダで）: PERF=3.3,60,100 python dia2/tests/check_policy.py [パターン.pkl …]
  パターン.pkl は dia2/tests/legacy/data の中の名前（既定は採用中の日中パターン cyc3_375_720_135_300_855_c.pkl）
"""
import os, sys, pickle
from collections import Counter
HERE = os.path.dirname(os.path.abspath(__file__)); D2 = os.path.dirname(HERE); ROOT = os.path.dirname(D2)
LEG = os.path.join(HERE, "legacy"); sys.path.insert(0, os.path.join(LEG, "src")); sys.path.insert(0, D2)      # 前の判定（src/）と pickle（data/）は 2026-11-23 に legacy/ へ移した
os.chdir(os.path.join(LEG, "data"))         # pickle の名前・前の判定が読むファイルは legacy/data の中で探す
files = sys.argv[1:] or ["cyc3_375_720_135_300_855_c.pkl"]; sys.argv = [sys.argv[0], "cyc3_375_720_135_300_855_c.pkl"]; os.environ["PERF_QUIET"] = "1"
from morning_run import *
from config import Config
from rules import Checker
from train import Train
from legacy_names import n, nw         # legacy の駅名（高砂町）をいまの駅名（栄町）に読みかえる
cfg = Config.load(os.path.join(D2, "inuden.toml")); ck = Checker(cfg)
for fn in files:
    tr = pickle.load(open(fn, "rb"))[0]
    for t in tr: t.compute()
    nt = [Train(t.kind, nw(t.route), {n(x): tuple(v) for x, v in t.times.items()}, t.dir, holds={n(x): v for x, v in t.hold.items() if x != t.o}, shift=t.dep0 - getattr(t, "anchor", t.dep0) + t.hold.get(t.o, 0)) for t in tr]
    W = [t for t in nt if T(9, 30) <= t.dep(t.o) <= T(13, 0)]
    tc = [c for c in ck.terminal_conflicts(W) if T(10, 0) <= c[1] < T(12, 30)]
    pv = [v for v in ck.policy_violations(W) if T(10, 0) <= v[1].dep(v[1].o) < T(11, 0)]
    ov = [o for o in ck.overtakes(W) if T(10, 0) <= o[1].dep(o[1].o) < T(11, 0)]
    print(f"== {fn}：終点 {dict(Counter(c[0] for c in tc))}  方針（10時台に出る列車）{dict(Counter(v[0] for v in pv))}  待避 {len(ov)}（うち乗り換えのできる {sum(o[3] for o in ov)}）")
    for c in tc[:3]: print("    ", c[0], fmt(c[1]), c[2], c[3])
    for v in pv[:4]: print("    ", v[0], v[1], v[2], v[3])
