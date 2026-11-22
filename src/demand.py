# 駅ごとの1日の乗降客数を、今のダイヤの輸送力から逆算する（2026-11-22 本人の依頼「各駅の乗降客数はどのくらいに設定しておくのがいい？
#   混雑率は上げない方向で」。本人は最混雑区間 120% の案を選んだ）。ダイヤは書き換えない。
#   1. 駅の比率 W（スプレッドシートの「沿線」「乗り換え・周辺施設」から決めた。新犬村は JR との乗り換え、学院前・高島は大学、奥雲温泉・霧里は行楽地）
#   2. 二重制約の重力モデル（各駅の乗車＝降車＝乗降客数/2、距離の重み exp(-km/DECAY)）で1日の駅どうしの行き来を作り、区間・向きごとの通過人員にする
#   3. 時間帯ごとの「いちばん混む1時間に通る割合」SHARE を掛けて1時間の通過人員にし、今のダイヤのその時間帯の両数×定員で割って混雑率にする
#      両数は、朝（6〜10時）・夕（16:30〜20時）はいちばん両数の多い60分、日中（10〜15時）はいちばん少ない60分
#   4. 本線と蓮木線を別々の倍率で拡大縮小し、それぞれの最混雑（朝・夕・日中のうち最大）が TARGET になるようにする
#      （蓮木線はラッシュの両数が朝48両・夕32両と少なく、同じ倍率だと蓮木線だけ先にいっぱいになるため）
#   定員：1両125人（2026-11-22 に本人が決めた車両：18 m級・3扉。先頭車120人・中間車130人ほどの平均として私が置いた値）。仮定（プロジェクトでは決まっていない値）：SHARE（朝の上り20%・夕の下り14%・ラッシュの逆方向7%・日中は毎時5%）
#   使い方（data で）: PYTHONPATH=../src python ../src/demand.py cyc3_375_720_135_300_855_c.pkl [day_final.pkl]
#   環境変数: TARGET=1.20（最混雑の混雑率） TEIIN=125（1両の定員） DECAY=15（距離の重みの km）
import sys, pickle, math, os
from collections import defaultdict
PKF = sys.argv[1]; SRC = sys.argv[2] if len(sys.argv) > 2 else "day_final.pkl"
sys.argv = [sys.argv[0], PKF]
from morning_run import *
import net
TEIIN = float(os.environ.get("TEIIN", "125")); TARGET = float(os.environ.get("TARGET", "1.20")); DECAY = float(os.environ.get("DECAY", "15"))
W = dict(軒屋=100, 土佐浜=30, 大手通=55, 裏町=25, 高砂町=40, 千代町=35, 境橋=30, 新犬村=130, 船場町=8, 錦町=14, 羅丹庵=12, 学院前=40,
         瑞法院=12, 本位堂=16, 城見台=13, 就島=24, 高島公園=13, 高島=36, 西高島=12, 吹上台=15, 朝日台=15, 岩瀬=4, 秋田台=18, 院庄=4, 三宅=8,
         戌居=3, 狛野=8, 新狛野=10, 北川津=3, 星野=3, 犬塚=8, 長坂=2, 下岩田=1, 羽土=0.5, 小椋=2, 東松田=2, 東蔵寺=1, 奥雲口=1, 霧里=3, 奥雲温泉=6,
         甲斐野=12, 佐茂町=25, 北洋台=12, 売布=10, 丑島=10, 桜湧水=10, 牧羊町=12, 蓮木市=30)
SHARE = {"朝": {"U": 0.20, "D": 0.07}, "夕": {"D": 0.14, "U": 0.07}, "日中": {"U": 0.05, "D": 0.05}}
WIN = {"朝": (T(6, 0), T(10, 0)), "夕": (T(16, 30), T(20, 0)), "日中": (T(10, 0), T(15, 0))}
ST = list(W); BR = set(net.HN[1:])                  # 蓮木線の駅（学院前は本線に数える）
def km(o, d):
    r = net.route(o, d); tot = 0
    for a, b in zip(r, r[1:]):
        tot += abs(net.KM[("M", a)] - net.KM[("M", b)]) if ("M", a) in net.KM and ("M", b) in net.KM else abs(net.KM[("H", a)] - net.KM[("H", b)])
    return tot
SEED = {(i, j): math.exp(-km(i, j) / DECAY) for i in ST for j in ST if i != j}
ROUTES = {k: list(zip(net.route(*k), net.route(*k)[1:])) for k in SEED}
def gravity(Wx):
    P = {s: Wx[s] / 2 for s in ST}; a = {s: 1.0 for s in ST}; b = {s: 1.0 for s in ST}
    for _ in range(100):
        for i in ST: a[i] = P[i] / sum(SEED[(i, j)] * b[j] for j in ST if j != i)
        for j in ST: b[j] = P[j] / sum(SEED[(i, j)] * a[i] for i in ST if i != j)
    return {k: a[k[0]] * b[k[1]] * v for k, v in SEED.items()}
def volumes(Wx):
    V = defaultdict(float)
    for k, f in gravity(Wx).items():
        for e in ROUTES[k]: V[e] += f
    return V
def edir(x, y):
    if x in net.MN and y in net.MN: return "D" if net.MN.index(y) > net.MN.index(x) else "U"
    return "D" if net.HN.index(y) > net.HN.index(x) else "U"
# ---- 今のダイヤの両数（回送は除く。新狛野で分割・併合する列車は区間ごとの両数）
tr = pickle.load(open(SRC, "rb"))[0]
for t in tr:
    if getattr(t, "slow", None) is None: t.slow = {}
    t.compute()
CO = lambda t: getattr(t, "cars_o", t.cars); CD = lambda t: getattr(t, "cars_d", t.cars)
def cars_at(t, x):
    sp = getattr(t, "split", None)
    if sp and CO(t) != CD(t) and sp in t.route: return CO(t) if t.route.index(x) < t.route.index(sp) else CD(t)
    return t.cars
SEC = defaultdict(list)
for t in tr:
    if t.kind == "回送": continue
    for x, y in zip(t.route, t.route[1:]): SEC[(x, y)].append((t.dep(x), cars_at(t, x)))
def hour(Lx, lo, hi, most):
    Lx = sorted(z for z in Lx if lo <= z[0] < hi); out = []
    for i in range(len(Lx)):
        if not most and Lx[i][0] + 3600 > hi: break
        w = [z for z in Lx[i:] if z[0] < Lx[i][0] + 3600]; out.append((sum(z[1] for z in w), len(w)))
    return (max if most else min)(out) if out else (0, 0)
EDGES = sorted({e for r in ROUTES.values() for e in r})
CAP = {(bd, e): hour(SEC[e], *WIN[bd], bd != "日中") for bd in WIN for e in EDGES}
def rates(V):
    return {(bd, e): V[e] * SHARE[bd][edir(*e)] / (CAP[(bd, e)][0] * TEIIN) for bd in WIN for e in EDGES if CAP[(bd, e)][0]}
isH = lambda e: e[0] in BR or e[1] in BR
kM = kH = 1.0
for _ in range(40):
    Wk = {s: W[s] * (kH if s in BR else kM) for s in ST}
    V = volumes(Wk); R = rates(V)
    mM = max(v for (bd, e), v in R.items() if not isH(e)); mH = max(v for (bd, e), v in R.items() if isH(e))
    if abs(mM - TARGET) < 1e-5 and abs(mH - TARGET) < 1e-5: break
    kM *= TARGET / mM; kH *= TARGET / mH
def nice(x): return int(round(x, -3)) if x >= 10000 else int(round(x, -2))     # 1万人以上は千人、それ未満は百人で丸める
print(f"最混雑 {TARGET * 100:.0f}%（定員 {TEIIN:.0f}人/両）  1日の乗降客数の合計 {round(sum(Wk.values())):,}人")
for s in ST: print(f"  {s}\t{nice(Wk[s]):,}\t（{round(Wk[s]):,}）")
print("時間帯ごとに混雑率の高い区間")
for bd in WIN:
    for grp, f in (("本線・奥雲線", lambda e: not isH(e)), ("蓮木線", isH)):
        e = max((e for e in EDGES if f(e) and (bd, e) in R), key=lambda e: R[(bd, e)])
        c, n = CAP[(bd, e)]
        print(f"  {bd} {grp}：{e[0]}→{e[1]} {round(V[e] * SHARE[bd][edir(*e)]):,}人 {n}本・{c}両 {R[(bd, e)] * 100:.0f}%")
for e in (("瑞法院", "学院前"), ("長坂", "犬塚"), ("西高島", "高島"), ("院庄", "秋田台")):
    c, n = CAP[("朝", e)]; print(f"  朝 {e[0]}→{e[1]} {round(V[e] * SHARE['朝']['U']):,}人 {n}本・{c}両 {R[('朝', e)] * 100:.0f}%")
