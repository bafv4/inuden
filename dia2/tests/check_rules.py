"""照合：dia2 の判定（rules.py）が、これまでの判定（legacy/src の sched.py conflicts_full・ops.py・morning.py link_nl。前の src/ から移した）と同じ競合を出すか。
使い方（犬電 のフォルダで）: python dia2/tests/check_rules.py [HW_DIFF の秒（既定0）]
同じ列車の集まりを両方にかけ、競合を (種類, 時刻, 場所, 列車) で1件ずつ比べる。
"""
import os, sys, pickle, random
HW = int(sys.argv[1]) if len(sys.argv) > 1 else 0
os.environ["PERF_QUIET"] = "1"          # 性能は呼び出すときの PERF のまま（加速度を上げた候補を見るときは PERF=3.3,60,100 を付ける）
if HW: os.environ["HW_DIFF"] = str(HW)
else: os.environ.pop("HW_DIFF", None)
HERE = os.path.dirname(os.path.abspath(__file__)); D2 = os.path.dirname(HERE); ROOT = os.path.dirname(D2)
LEG = os.path.join(HERE, "legacy"); sys.path.insert(0, os.path.join(LEG, "src")); sys.path.insert(0, D2)      # 前の判定（src/）と pickle（data/）は 2026-11-23 に legacy/ へ移した
os.chdir(os.path.join(LEG, "data"))         # pickle の名前・前の判定が読むファイルは legacy/data の中で探す
sys.argv = [sys.argv[0], "cyc3_375_720_135_300_855_c.pkl"]
from morning_run import *            # これまでの判定（pickle の読み込みにも要る）
import ops, sched
from morning import link_nl
from config import Config
from rules import Checker
from train import Train
from legacy_names import n, nw         # legacy の駅名（高砂町）をいまの駅名（栄町）に読みかえる

cfg = Config.load(os.path.join(D2, "inuden.toml")); cfg.rules["headway_diff"] = HW; cfg.rules["named_links"] = "fifo"; cfg.st("秋田台")["turn"].pop("cross_siding", None); cfg.st("新犬村")["turn"] = dict(cfg.raw["station_default"]["turn"]); cfg.st("学院前")["turn"].pop("stay_notes", None)   # これまでの判定と同じ組み合わせ方・渡りの見方
cfg.st("新狛野")["sidings"] = 12; cfg.st("犬塚")["sidings"] = 3     # これまでのダイヤの設備（狛野車庫が新狛野にあった。2026-11-23 本人が車庫を犬塚へ移したので、照合だけ前の設備に戻す）
ck = Checker(cfg)

def old_conf(tr, stored):
    ops.STORED.clear(); ops.STORED.update(stored or {})
    for t in tr: t.compute()
    links, _ = link_nl(tr)
    for t in tr:
        if getattr(t, "src", None) is not None: links[t] = t.src
    return sched.conflicts_full(tr, ops.turn_occ(tr, links)) + ops.cross_conf(tr, links)

def convert(tr):
    m = {}
    for t in tr:
        m[id(t)] = Train(t.kind, nw(t.route), {n(x): tuple(v) for x, v in t.times.items()}, t.dir, no=getattr(t, "no", None), nolink=getattr(t, "nolink", False))
    for t in tr:
        s = getattr(t, "src", None)
        if s is not None: m[id(t)].src = m[id(s)]
    return [m[id(t)] for t in tr]

def norm_old(cs, idx):
    out = []
    for c in cs:
        if c[0] == "seg": out.append(("seg", round(c[1], 1), (n(c[4]), n(c[5])), tuple(sorted({idx[id(c[2])], idx[id(c[3])]}))))
        elif c[0] == "occ": out.append(("occ", round(c[1], 1), n(c[4]), tuple(sorted(idx[id(t)] for t in c[3]))))
        elif c[0] == "single": out.append(("single", round(c[1], 1), tuple(nw(c[4])), tuple(sorted({idx[id(c[2])], idx[id(c[3])]}))))
        elif c[0] == "cross": out.append(("cross", round(c[1], 1), n(c[4]), tuple(sorted({idx[id(c[2])], idx[id(c[3])]}))))
    return sorted(out)

def norm_new(cs, idx):
    return sorted((c[0], round(c[1], 1), c[2], tuple(sorted({idx[id(t)] for t in c[3]}) if c[0] != "occ" else sorted(idx[id(t)] for t in c[3]))) for c in cs)

def compare(name, tr, stored=None):
    a = old_conf(tr, stored); nt = convert(tr)
    b = ck.conflicts(nt, nw(stored))
    ia = {id(t): i for i, t in enumerate(tr)}; ib = {id(t): i for i, t in enumerate(nt)}
    A = norm_old(a, ia); B = norm_new(b, ib)
    ok = A == B
    from collections import Counter
    print(f"{name}：列車 {len(tr)}  これまでの判定 {len(A)} 件 {dict(Counter(x[0] for x in A))}  dia2 {len(B)} 件  {'一致' if ok else '違う'}")
    if not ok:
        sa, sb = Counter(A), Counter(B)
        for x in list((sa - sb).elements())[:5]: print("   これまでだけ", x)
        for x in list((sb - sa).elements())[:5]: print("   dia2 だけ", x)
    return ok

ok = True
for fn in ("day_final.pkl", "final.pkl"):
    tr = pickle.load(open(fn, "rb"))[0]
    for t in tr:
        if getattr(t, "slow", None) is None: t.slow = {}
    ok &= compare(f"採用版 {fn}", tr, getattr(tr[0], "stored", None))
pt = pickle.load(open("cyc3_375_720_135_300_855_c.pkl", "rb"))[0]
ok &= compare("採用中の日中パターン", pt)
if os.path.exists("p33t/day_final.pkl"):
    tr = pickle.load(open("p33t/day_final.pkl", "rb"))[0]
    for t in tr:
        if getattr(t, "slow", None) is None: t.slow = {}
    ok &= compare("加速度を上げた終日の候補 p33t", tr, getattr(tr[0], "stored", None))
rnd = random.Random(7)
for trial in range(3):
    tr = pickle.load(open("day_final.pkl", "rb"))[0]
    for t in tr:
        if getattr(t, "slow", None) is None: t.slow = {}
    for t in rnd.sample(tr, 120):
        mids = [x for x in t.route[1:-1] if t.is_stop(x)]
        if mids: x = rnd.choice(mids); t.hold[x] = t.hold.get(x, 0) + rnd.choice([30, 60, 120, 240])
        if rnd.random() < 0.3: t.dep0 += rnd.choice([-120, -60, 60, 120])
    ok &= compare(f"停車延長をでたらめに変えたもの {trial + 1}", tr, getattr(tr[0], "stored", None))
print("全部一致" if ok else "違いあり")
sys.exit(0 if ok else 1)
