"""確かめ：駅ごとに、留置線・引上線を埋めるものを時刻順に数え、置ける両数と比べる（2026-11-23）。
使い方（犬電 のフォルダで）: python dia2/audit_siding.py 1日のフォルダ [--config 設定] [--station 駅,…]
・数えるもの：折返しのあいだに外へ出る編成（判定と同じ数え方）、置く編成（相手のない到着〜置いてある編成から出る発車。bansen.py と同じ組み方）、
  切り離した車両（cars.py の帳簿・車両だけの回送・夜の組み替え）。
・上限：留置線などの両数（sidings×siding_cars）と、夜に置いてよいホームの線（layout の night）×siding_cars を足したもの。どの帳簿の形でもこれは超えられない。
"""
import os, sys, argparse
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config
from rules import Checker
from train import fmt
from dayplan import load_day
import bansen as B

DAY = 86400


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--station", default="")
    a = ap.parse_args()
    _, _, tr, meta = load_day(a.day); cfg = Config.load(a.config); B._CFG = cfg
    links = Checker(cfg).link(tr); items = B.items_of(cfg, tr, links)
    stays, _ = B.stays_of(items); prof = B.car_stock(cfg, tr)
    src = defaultdict(list)       # 駅 → [(始め, 終わり, 両数, 種類, 説明)]（ひと回りの時刻。bansen.cyc と同じ数え方）
    for it in items:
        sd = it.get("side")
        if isinstance(sd, dict) and it["role"] == "arr":
            for a_, b_ in B.cyc(sd["out"], sd["back"]): src[sd["X"]].append((a_, b_, (sd["A"].cars or [8])[-1], "折返しで外", str(sd["A"])))
    for z in stays:
        s0 = z["ia"]["e"]; e0 = z["idp"]["s"] + (DAY if z["wrap"] else 0)
        for a_, b_ in B.cyc(s0, e0): src[z["X"]].append((a_, b_, (z["ia"]["A"].cars or [8])[-1], "置く編成", f"{z['ia']['A']}→{z['idp']['D']}"))
    for X, st_ in prof.items():
        for a_, b_, lv in B.stock_intervals(st_): src[X].append((a_, b_, lv, "切り離した車両", ""))
    if B.CAR_NET: print("車両の数が1日で合わない駅：", B.CAR_NET)
    want = [x for x in a.station.split(",") if x]
    for X in sorted(src):
        S = cfg.st(X); sc = S.get("siding_cars", 8); cap = S.get("sidings", 0) * sc; nt = len(B.St(cfg, X).L.get("night", [])) * sc
        L = src[X]
        ts = sorted({t for s, e, *_ in L for t in (s, e) if t < DAY})
        worst = None; over = []
        for t in ts:
            here = [z for z in L if z[0] <= t < z[1]]
            tot = sum(z[2] for z in here)
            if worst is None or tot > worst[0]: worst = (tot, t, here)
            if tot > cap: over.append((t, tot))
        if not over and X not in want: continue
        print(f"== {X}  留置線など {cap}両（{S.get('sidings', 0)}線）・夜に置けるホーム {nt}両  いちばん多い {worst[0]}両（{fmt(worst[1] % DAY)}）"
              f"  留置線などを超える時間帯 {len(over)} 区切り  上限（留置線＋夜のホーム）を超える {sum(1 for t, v in over if v > cap + nt)} 区切り")
        for s, e, c, k, d in sorted(worst[2], key=lambda z: z[0]): print(f"     {k}　{c}両　{fmt(s % DAY)}〜{fmt(e % DAY)}　{d}")
        # 超えている時間帯をまとめて出す
        segs = []
        for t, v in over:
            if segs and t - segs[-1][1] <= 1800: segs[-1][1] = t; segs[-1][2] = max(segs[-1][2], v)
            else: segs.append([t, t, v])
        print("     超える時間帯：", "、".join(f"{fmt(s % DAY)}〜{fmt(e % DAY)}（最多 {v}両）" for s, e, v in segs[:10]))


if __name__ == "__main__":
    main()
