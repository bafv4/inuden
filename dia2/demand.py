"""駅ごとの1日の乗降客数の概算を、採用中のダイヤの輸送力から逆算する。ダイヤは書き換えない。
使い方（犬電 のフォルダで）: python dia2/demand.py [1日のフォルダ（既定 dia2/out/thinM/joint_b）] [--old]
  --old：前の駅の重み（2026-11-22 の W_OLD）で出す（重みを変えたぶんの違いを見るため）
環境変数: TARGET=1.20（最混雑の混雑率） TEIIN=125（1両の定員） DECAY=15（距離の重みの km）

もとは前の世代の src/demand.py（2026-11-22 本人「各駅の乗降客数はどのくらいに設定しておくのがいい？混雑率は上げない方向で」。
本人は最混雑区間 120% の案を選んだ。コミット e819e0b）。2026-11-29 本人「乗降客数の概算を今の地理・乗り換えに合わせて更新して」で
dia2 に移し、採用中のダイヤ（day.json）の両数で数え直すようにして、駅の重みを地図（senkei）の地理・乗り換えに合わせて直した。
  1. 駅の重み W（沿線の街・乗り換え・周辺施設から決めた比率。下の W のコメント）
  2. 二重制約の重力モデル（各駅の乗車＝降車＝乗降客数/2、距離の重み exp(-km/DECAY)）で1日の駅どうしの行き来を作り、区間・向きごとの通過人員にする
  3. 時間帯ごとの「いちばん混む1時間に通る割合」SHARE を掛けて1時間の通過人員にし、ダイヤのその時間帯の両数×定員で割って混雑率にする
     両数は、朝（6〜10時）・夕（16:30〜20時）はいちばん両数の多い60分、日中（10〜15時）はいちばん少ない60分
  4. 本線と蓮木線を別々の倍率で拡大縮小し、それぞれの最混雑（朝・夕・日中のうち最大）が TARGET になるようにする
     （蓮木線はラッシュの両数が少なく、同じ倍率だと蓮木線だけ先にいっぱいになるため）
     奥雲線（犬塚より先の駅）は本線と同じ倍率にし、奥雲線の区間（長坂→犬塚など）が TARGET を超えるときだけ奥雲線の駅を小さくする
     （2026-11-29。案M のダイヤは朝の奥雲線が2本・6両で、本線と同じ倍率のままだと奥雲線が先にいっぱいになり、本線の人数まで小さくなるため）
  乗り換え：他社線（JR・地下鉄・新交通）から乗り換える人も、その駅の乗降客数に入れる（日本の駅の乗降人員の数え方）。
  犬電の中での乗り換え（学院前の本線と蓮木線など）は数えない。
  仮定（プロジェクトでは決まっていない値）：SHARE（朝の上り20%・夕の下り14%・ラッシュの逆方向7%・日中は毎時5%）
"""
import sys, os, math
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from dayplan import load_day

args = [a for a in sys.argv[1:] if not a.startswith("--")]
FOLDER = args[0] if args else os.path.join(HERE, "out", "thinM", "joint_b")
OLD = "--old" in sys.argv
TEIIN = float(os.environ.get("TEIIN", "125")); TARGET = float(os.environ.get("TARGET", "1.20")); DECAY = float(os.environ.get("DECAY", "15"))

# 前の重み（2026-11-22。スプレッドシートの「沿線」「乗り換え・周辺施設」から。新犬村は JR との乗り換え、学院前・高島は大学、奥雲温泉・霧里は行楽地）
W_OLD = dict(軒屋=100, 土佐浜=30, 大手通=55, 裏町=25, 栄町=40, 千代町=35, 境橋=30, 新犬村=130, 船場町=8, 錦町=14, 羅丹庵=12, 学院前=40,
             瑞法院=12, 本位堂=16, 城見台=13, 就島=24, 高島公園=13, 高島=36, 西高島=12, 吹上台=15, 朝日台=15, 岩瀬=4, 秋田台=18, 院庄=4, 三宅=8,
             戌居=3, 狛野=8, 新狛野=10, 北川津=3, 星野=3, 犬塚=8, 長坂=2, 下岩田=1, 羽土=0.5, 小椋=2, 東松田=2, 東蔵寺=1, 奥雲口=1, 霧里=3, 奥雲温泉=6,
             甲斐野=12, 佐茂町=25, 北洋台=12, 売布=10, 丑島=10, 桜湧水=10, 牧羊町=12, 蓮木市=30)
# いまの重み（2026-11-29。線形のページの地図の地理・乗り換えに合わせて、前の重みから次の駅だけ変えた）
W = dict(W_OLD)
W.update({
    "軒屋": 80,      # 地下鉄海岸線と乗り換え。南の犬村港・南埋立地（港湾・物流の勤め先）への入口（はじめ 112 → 本人「軒屋と境橋、学院前を少し下げる」で 104 → 本人「軒屋と栄をならして」「栄の方が多い感じで」で 80）
    "大手通": 60,    # 北に犬村城（城跡の公園・観光）
    "栄町": 88,        # （はじめ 66 → 本人「軒屋と栄をならして」「栄の方が多い感じで」で 88）前の高砂町。地下鉄南北線と、空港へのあおぼし線（空港連絡新交通）の始まりの駅。空港へ行く人・空港で働く人が乗り換える
    "千代町": 33,    # 南の中央公園の最寄りだが、北0.8kmに地下鉄中央線の千代町北ができ、都心の中の短い移動の一部が地下鉄へ移る
    "境橋": 34,      # 地下鉄中央線と乗り換え（はじめ 38 → 本人「少し下げる」）
    "新犬村": 142,   # JR在来線・新幹線に、地下鉄中央線との乗り換えが加わる
    "船場町": 7,     # 南0.5kmに地下鉄中央線の西新町。都心へ出る人の一部が地下鉄へ移る
    "錦町": 13,      # 同じく、南の地下鉄中央線（西原・西新町）へ一部が移る
    "学院前": 36,    # 本人「少し下げる」（前は 40。蓮木線との乗り換えは犬電の中なので数えない）
})
if OLD: W = dict(W_OLD)
SHARE = {"朝": {"U": 0.20, "D": 0.07}, "夕": {"D": 0.14, "U": 0.07}, "日中": {"U": 0.05, "D": 0.05}}
T = lambda h, m=0: h * 3600 + m * 60
WIN = {"朝": (T(6), T(10)), "夕": (T(16, 30), T(20)), "日中": (T(10), T(15))}

cfg, rt, trains, meta = load_day(FOLDER)
hasu = [s for s, _ in next(L for L in cfg.raw["line"] if L["name"] == "蓮木線")["stations"]]
BR = set(hasu[1:])                                       # 蓮木線の駅（学院前は本線に数える）
main = [s for s, _ in next(L for L in cfg.raw["line"] if L["name"] == "本線")["stations"]]
OK = set(main[main.index("犬塚") + 1:])                  # 奥雲線の駅（犬塚より先。犬塚は本線に数える）
ST = list(W)
allst = {s for L in cfg.raw["line"] for s, _ in L["stations"]}
assert set(ST) == allst, ("駅の重みと設定の駅が合わない", set(ST) ^ allst)

ROUTES = {(i, j): list(zip(cfg.route(i, j), cfg.route(i, j)[1:])) for i in ST for j in ST if i != j}
SEED = {k: math.exp(-sum(cfg.edge(a, b).length for a, b in r) / DECAY) for k, r in ROUTES.items()}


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


# ---- ダイヤの両数（回送は除く。犬塚で分割・併合する列車は区間ごとの両数）
SPLIT = cfg.raw.get("cars", {}).get("split_at")
def cars_at(t, x):
    c = t.cars or [4]
    if len(c) == 2 and SPLIT in t.route: return c[0] if t.index(x) < t.index(SPLIT) else c[1]
    return c[0]
SEC = defaultdict(list)
for t in trains:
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
edir = lambda x, y: "D" if cfg.is_down(x, y) else "U"
def rates(V):
    return {(bd, e): V[e] * SHARE[bd][edir(*e)] / (CAP[(bd, e)][0] * TEIIN) for bd in WIN for e in EDGES if CAP[(bd, e)][0]}
isH = lambda e: e[0] in BR or e[1] in BR
isO = lambda e: e[0] in OK or e[1] in OK
isM = lambda e: not isH(e) and not isO(e)

kM = kH = 1.0; fO = 1.0                                  # fO：奥雲線の駅の倍率を本線の何倍にするか（1 以下）
for _ in range(80):
    Wk = {s: W[s] * (kH if s in BR else kM * fO if s in OK else kM) for s in ST}
    V = volumes(Wk); R = rates(V)
    mM = max(v for (bd, e), v in R.items() if isM(e)); mH = max(v for (bd, e), v in R.items() if isH(e))
    mO = max(v for (bd, e), v in R.items() if isO(e))
    if abs(mM - TARGET) < 1e-5 and abs(mH - TARGET) < 1e-5 and mO <= TARGET + 1e-5: break
    kM *= TARGET / mM; kH *= TARGET / mH
    fO = min(1.0, fO * (TARGET / mO) if mO > TARGET else fO * 1.02)


def nice(x): return int(round(x, -3)) if x >= 10000 else int(round(x, -2))     # 1万人以上は千人、それ未満は百人で丸める


print(f"奥雲線の駅の倍率：本線の {fO:.2f} 倍")
print(f"{os.path.relpath(FOLDER)}  最混雑 {TARGET * 100:.0f}%（定員 {TEIIN:.0f}人/両）  重み {'前' if OLD else 'いま'}  1日の乗降客数の合計 {sum(nice(v) for v in Wk.values()):,}人（丸める前 {round(sum(Wk.values())):,}）")
for s in ST: print(f"  {s}\t{nice(Wk[s]):,}\t（{round(Wk[s]):,}）")
print("時間帯ごとに混雑率の高い区間")
for bd in WIN:
    for grp, f in (("本線", isM), ("奥雲線", isO), ("蓮木線", isH)):
        e = max((e for e in EDGES if f(e) and (bd, e) in R), key=lambda e: R[(bd, e)])
        c, n = CAP[(bd, e)]
        print(f"  {bd} {grp}：{e[0]}→{e[1]} {round(V[e] * SHARE[bd][edir(*e)]):,}人 {n}本・{c}両 {R[(bd, e)] * 100:.0f}%")
for e in (("瑞法院", "学院前"), ("長坂", "犬塚"), ("西高島", "高島"), ("院庄", "秋田台"), ("栄町", "裏町"), ("境橋", "千代町")):
    if ("朝", e) in R:
        c, n = CAP[("朝", e)]; print(f"  朝 {e[0]}→{e[1]} {round(V[e] * SHARE['朝']['U']):,}人 {n}本・{c}両 {R[('朝', e)] * 100:.0f}%")
