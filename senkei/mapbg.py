"""平面図の地図（海・川・山・台地・街・地名）を、線路の平面の線と senkei.toml の [map] から作る（2026-11-29 本人「線形図を地図っぽくしてください」）。

形はすべて図形（多角形・折れ線、キロメートルの座標）。make_senkei.py が平面図の座標へ移して描く。拡大しても粗くならない。
乱数は使わない（sin で揺らす）ので、何度書き出しても同じ形になる。線路から離れた所の形はすべて仮定。
- 海：軒屋の線の端の先 coast_offset km に、線路の向きに直角な海岸線を引き、その先を海にする。
- 山：高さ（標高 m）を方眼の上で計算して等高線で描く（2026-11-30 本人「山の図形をやめて等高線に」「西側の山地は南側まで広く続いているように」）。
  [map.terrain] の山地の外形の中を、南北に延びる尾根の起伏で埋め、犬電の線路（地面の高さに合わせる）・川・JR・高速道路の通る所を谷にする。
  トンネルの上には、線路に直角に延びる尾根を足す。
  前の丸い山（本線の mountain_from km から先の両側）は描かないが、JR蓮川線の経路を決めるのにだけ使う（経路を変えないため）。
- 台地：「〜台」の駅のまわり。街：駅のまわりに、沿線の種類（A〜E）で決めた広がり。
- 川：橋梁で線路を直角に渡り、上流・下流へ延ばす。線路と交わるのは橋梁の所だけになるよう、向きと長さを順に試して決める。
  奥雲川は第一・第二奥雲川橋梁を通る1本の川で、線路に沿って谷を流れる。
"""
import math
import random

STEP = 0.05          # 川をたどる刻み（km）


def unit(v):
    L = math.hypot(*v) or 1.0
    return (v[0] / L, v[1] / L)


class Path:
    """キロ程 → 平面の座標・向き（plan() の結果から）"""
    def __init__(self, xs, P):
        self.xs, self.P = xs, P; self.st = xs[1] - xs[0]

    def at(self, km):
        xs, P, st = self.xs, self.P, self.st
        if km <= xs[0] or km >= xs[-1]:          # 端の先は端の向きにまっすぐ延ばす
            i = 0 if km <= xs[0] else len(xs) - 2
            (ax, ay), (bx, by) = P[i], P[i + 1]; t = unit((bx - ax, by - ay))
            base, k0 = (P[0], xs[0]) if km <= xs[0] else (P[-1], xs[-1])
            return (base[0] + t[0] * (km - k0), base[1] + t[1] * (km - k0)), t
        i = min(len(xs) - 2, int((km - xs[0]) / st)); f = (km - xs[i]) / st
        (ax, ay), (bx, by) = P[i], P[i + 1]
        return (ax + (bx - ax) * f, ay + (by - ay) * f), unit((bx - ax, by - ay))


def right(t): return (t[1], -t[0])        # 進む向きに右（東を x、北を y とする）


def seg_cross(p, q, r, s):
    def o(a, b, c): return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return o(p, q, r) * o(p, q, s) < 0 and o(r, s, p) * o(r, s, q) < 0


def blob(c, r, n=40, wob=0.12, ph=0.0):
    """中心 c・半径 r の、ふちを少し揺らした丸"""
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        rr = r * (1 + wob * math.sin(3 * a + ph) + wob * 0.6 * math.sin(5 * a + 2 * ph))
        out.append((c[0] + rr * math.cos(a), c[1] + rr * math.sin(a)))
    return out


def ellipse(c, t, a, b, n=40, ph=0.0):
    """中心 c、t の向きに半径 a、直角に半径 b の楕円（ふちを少し揺らす）"""
    nrm = right(t); out = []
    for i in range(n):
        u = 2 * math.pi * i / n; w = 1 + 0.08 * math.sin(3 * u + ph)
        x, y = a * math.cos(u) * w, b * math.sin(u) * w
        out.append((c[0] + t[0] * x + nrm[0] * y, c[1] + t[1] * x + nrm[1] * y))
    return out


def inside(poly, p):
    x, y = p; ins = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay): ins = not ins
    return ins


def build(cfg, LN, full):
    """cfg＝senkei.toml の [map]、LN＝線、full＝{"本線": (xs, P), "蓮木線": (xs, P)}。戻り (地物の dict, 検査の list)"""
    M, H = LN["本線"], LN["蓮木線"]
    PM, PH = Path(*full["本線"]), Path(*full["蓮木線"])
    lines = {"本線": PM, "蓮木線": PH}
    checks = []
    allpts = full["本線"][1] + full["蓮木線"][1]
    segs = [(a, b) for P in (full["本線"][1][::4], full["蓮木線"][1][::4]) for a, b in zip(P, P[1:])]
    xs_ = [p[0] for p in allpts]; ys_ = [p[1] for p in allpts]
    box = (min(xs_) - 16, max(xs_) + 16, min(ys_) - 16, max(ys_) + 16)   # 地図は線路のまわりを広く描く（全体を1枚の大きな地図に）

    def near(p, lim):
        """p から lim km 以内に線路があるか（あればいちばん近い距離）"""
        best = 1e9
        for q in allpts[::8]:
            if abs(q[0] - p[0]) < lim + 0.1 and abs(q[1] - p[1]) < lim + 0.1:
                best = min(best, math.hypot(q[0] - p[0], q[1] - p[1]))
        return best

    def stp(lname, n): return lines[lname].at(LN[lname].km[n])

    core = [[], [], []]   # 前の丸い山（描かない。JR蓮川線が山を避けて回る経路を決めるのにだけ使う）
    F = {"sea": None, "contour": [], "plateau": [], "town_core": [], "town": [], "rivers": [], "labels": [], "boundary": {"city": [], "ward": []}, "jr": [], "yard": [], "jrstn": [], "coastfill": [], "port": [], "breakwater": [], "island": [], "subway": [], "airport": []}

    # ---- 海
    E, d = PM.at(PM.xs[0]); d = (-d[0], -d[1])          # 線の端から海の向き
    n = right(d); C0 = (E[0] + d[0] * cfg["coast_offset"], E[1] + d[1] * cfg["coast_offset"])
    wig = lambda t: 0.22 * math.sin(t / 1.7) + 0.1 * math.sin(t / 0.55 + 1.0) + 0.04 * t * t / 30
    coast = [(C0[0] + n[0] * t + d[0] * wig(t), C0[1] + n[1] * t + d[1] * wig(t)) for t in [i * 0.2 - 40 for i in range(401)]]
    far = 60
    sea = coast + [(coast[-1][0] + d[0] * far, coast[-1][1] + d[1] * far), (coast[0][0] + d[0] * far, coast[0][1] + d[1] * far)]
    F["sea"] = sea; F["coast"] = coast
    def seaside(p):
        t = (p[0] - C0[0]) * n[0] + (p[1] - C0[1]) * n[1]; s = (p[0] - C0[0]) * d[0] + (p[1] - C0[1]) * d[1]
        return s > wig(t)
    wet = [p for p in allpts if seaside(p)]
    checks.append((not wet, "地図", f"海が線路にかからない（海の中の線路の点 {len(wet)}）"))
    F["labels"].append((cfg["sea_name"], "sea", (C0[0] + d[0] * 1.0, C0[1] + d[1] * 1.0)))   # 縦書き。軒屋の沖1kmの海の中（全体の図でも端に入る）

    # ---- 前の丸い山（本線の mountain_from から先の両側。谷を残す）。描かない（JR の経路を決めるのにだけ使う）
    k0 = cfg["mountain_from"]; kend = PM.xs[-1] + 2.5; val = cfg["valley"]
    tiers = [(1.55, 1.9), (1.05, 2.35), (0.6, 2.75)]
    foot = [(2.6, 4.4), (2.2, 6.6)]   # 裾野（いちばん淡い色）。地図を広げた分、山を外へ広げる
    k = k0; j = 0
    while k <= kend:
        p, t = PM.at(k); nr = right(t)
        for side in (1, -1):
            for ti, (r, off) in enumerate(tiers):
                ramp = min(1.0, (k - k0) / 2.5 + 0.35)                # 犬塚の先から山が高くなる
                rr = r * ramp * (1 + 0.22 * math.sin(k * 1.7 + side * 0.9 + ti))
                oo = off * (1 + 0.18 * math.sin(k * 2.3 + side * 1.3 + ti * 0.7))
                c = (p[0] + nr[0] * side * oo, p[1] + nr[1] * side * oo)
                dn = near(c, rr + val + 0.2)
                rr = min(rr, dn - val)
                if rr > 0.12: core[ti].append(blob(c, rr, n=24, ph=k * 3.1 + side + ti))
            if j % 2 == 0:
                for fi, (r, off) in enumerate(foot):
                    ramp = min(1.0, (k - k0) / 3.0 + 0.3)
                    rr = r * ramp * (1 + 0.25 * math.sin(k * 1.3 + side * 0.7 + fi))
                    oo = off * (1 + 0.15 * math.sin(k * 1.9 + side + fi))
                    c = (p[0] + nr[0] * side * oo, p[1] + nr[1] * side * oo)
                    rr = min(rr, near(c, rr + val + 0.4) - val - 0.2)
                    if rr > 0.2: core[0].append(blob(c, rr, n=24, ph=k * 2.3 + side + fi))
        k += 0.4; j += 1

    # ---- トンネルの上の尾根（線路に直角に延びる）
    hills = []
    for L, lname in ((M, "本線"), (H, "蓮木線")):
        for a, b, kind, name in L.works:
            if kind != "トンネル": continue
            c, t = lines[lname].at((a + b) / 2); half = (b - a) / 2
            for ti, (fa, fb) in enumerate(((1.0, 1.0), (0.75, 0.72), (0.5, 0.45))):
                el = ellipse(c, t, (half + 0.3) * fa, 1.7 * fb, ph=a)
                core[ti].append(el)
                if ti == 2: hills.append((name, el, a, b, lname))

    # ---- 台地・街
    for s in cfg.get("plateaus", []):
        lname = "本線" if s in M.km else "蓮木線"; p, _ = stp(lname, s)
        F["plateau"].append(blob(p, 1.05, ph=len(s)))
    R = {"A": 0.95, "B": 0.75, "C": 0.55, "D": 0.35, "E": 0.18}
    for s, cls in cfg["town"].items():
        lname = "本線" if s in M.km else "蓮木線"; p, _ = stp(lname, s)
        F["town_core" if cls in "AB" else "town"].append(blob(p, R[cls], n=28, wob=0.15, ph=ord(s[0]) % 7))

    # ---- 地形の高さの土台と等高線（2026-11-30 本人「山の図形をやめて等高線にできますか？」「西側の山地は南側まで広く続いているようにし、造形を整えて」）
    # 方眼（TCELL km）の上で標高（m）を計算する：
    #   0. 平地（2026-11-30 本人「等高線は全体に描くように」）：線路の地面の高さ（縦断図）と海岸（0m）から、遠くまでなめらかにならした高さ
    #      （1km の方眼で距離の重みを付けた平均）に、低い丘の起伏を足す。「〜台」の駅のまわりは台地として少し高くする
    #   1. 山地（[[map.terrain.massif]]。奥雲山地と北の山地）：外形の中で、縁から ramp km 入ると peak m に届く高さの包み（西ほど少し高い）に、
    #      尾根の起伏（尾根形のなめらかなノイズ）を掛け、平地の高さとなめらかにつなぐ
    #   2. トンネルの上の尾根：線路に直角に延びる丘（地面の高さ＋40m）
    #   3. 谷：川・JR・高速道路の通る所は谷底まで下げ、犬電の線路の所は線路の地面の高さ（senkei.toml の ground）にぴったり合わせる
    # 等高線は contour m ごと（index m ごとは太い線）。乱数は使わない（座標から決まるノイズ）ので、何度書き出しても同じ形になる
    tcfg = cfg.get("terrain", {})
    F["jr_tunnel"] = []; jr_prof = {}
    TCELL = 0.12
    tnx = int((box[1] - box[0]) / TCELL) + 1; tny = int((box[3] - box[2]) / TCELL) + 1
    tx_ = lambda i: box[0] + i * TCELL; ty_ = lambda j: box[2] + j * TCELL   # 方眼の点（格子の交点）
    def hsh(ix, iy, sd):
        v = (ix * 374761393 + iy * 668265263 + sd * 2147483647) & 0xFFFFFFFF
        v = ((v ^ (v >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((v ^ (v >> 16)) & 0xFFFF) / 65535.0
    def vnoise(x, y, sd):
        ix, iy = math.floor(x), math.floor(y); fx, fy = x - ix, y - iy
        sx, sy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        a = hsh(ix, iy, sd); b = hsh(ix + 1, iy, sd); c = hsh(ix, iy + 1, sd); d_ = hsh(ix + 1, iy + 1, sd)
        return a + (b - a) * sx + (c - a) * sy + (a - b - c + d_) * sx * sy
    def ridge(x, y, sd):
        r = 1.0 - abs(2.0 * vnoise(x, y, sd) - 1.0); return r * r
    def sstep(e): e = max(0.0, min(1.0, e)); return e * e * (3 - 2 * e)
    def seg_d(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]; L2 = dx * dx + dy * dy
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
        return math.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t)
    env = [[0.0] * tny for _ in range(tnx)]; hg = [[0.0] * tny for _ in range(tnx)]; rl = [[0.0] * tny for _ in range(tnx)]
    # 平地の高さ：線路の地面（0.5km ごと）と海岸（0m、1km ごと）から、1km の方眼で距離の重みを付けた平均（遠くまでなめらか。遠い所は base m）
    def ginterp(G, k):
        if k <= G[0][0]: return G[0][1]
        for (a_, ha), (b_, hb) in zip(G, G[1:]):
            if a_ <= k <= b_: return ha + (hb - ha) * (k - a_) / (b_ - a_) if b_ > a_ else ha
        return G[-1][1]
    smp = []
    for lname in ("本線", "蓮木線"):
        xs__, P__ = full[lname]; st5 = max(1, int(round(0.5 / max(1e-6, xs__[1] - xs__[0]))))
        smp += [(P__[k_], ginterp(LN[lname].ground, xs__[k_])) for k_ in range(0, len(xs__), st5)]
    smp += [(q, 0.0) for q in F["coast"][::5]]
    def inland(p):           # 海岸から陸へ入った距離（km。海の上は負）
        t = (p[0] - C0[0]) * n[0] + (p[1] - C0[1]) * n[1]; s_ = (p[0] - C0[0]) * d[0] + (p[1] - C0[1]) * d[1]
        return wig(t) - s_
    TC = 1.0; cnx = int((box[1] - box[0]) / TC) + 2; cny = int((box[3] - box[2]) / TC) + 2
    tr_ = [[0.0] * cny for _ in range(cnx)]
    for i in range(cnx):
        for j in range(cny):
            x, y = box[0] + i * TC, box[2] + j * TC
            bg_ = tcfg.get("base", 40.0) + tcfg.get("slope", 0.0) * max(0.0, inland((x, y)))   # 線路や海岸から遠い所の高さ：海から離れるほど高い
            sw = 1.0 / (tcfg.get("trend_r", 5.0) ** 2 + 4.0) ** 1.5; sv = sw * bg_
            for q, hq in smp:
                w_ = 1.0 / ((x - q[0]) ** 2 + (y - q[1]) ** 2 + 4.0) ** 1.5; sw += w_; sv += w_ * hq
            tr_[i][j] = sv / sw
    def trend(p, tr_=tr_, cnx=cnx, cny=cny, TC=TC):                     # 値は作った時点のもの（あとで同じ名前の変数を使っても変わらない）
        fx = (p[0] - box[0]) / TC; fy = (p[1] - box[2]) / TC
        i = max(0, min(cnx - 2, int(fx))); j = max(0, min(cny - 2, int(fy))); u, v = fx - i, fy - j
        return tr_[i][j] * (1 - u) * (1 - v) + tr_[i + 1][j] * u * (1 - v) + tr_[i][j + 1] * (1 - u) * v + tr_[i + 1][j + 1] * u * v
    pcen = []
    for s_ in cfg.get("plateaus", []):
        lname = "本線" if s_ in M.km else "蓮木線"; pcen.append(stp(lname, s_)[0])
    hill_a = tcfg.get("hills", 35.0)
    for i in range(tnx):
        x = tx_(i)
        for j in range(tny):
            y = ty_(j); dl = inland((x, y))
            hh = trend((x, y)) + hill_a * vnoise(x / 3.6, y / 3.6, 101) ** 2 * sstep(dl / 4.0) + 0.35 * hill_a * vnoise(x / 1.4, y / 1.4, 103) * sstep(dl / 2.0)
            for c_ in pcen:          # 台地：まわりより約20m高い平らな台
                dd = math.hypot(x - c_[0], y - c_[1])
                if dd < 1.8: hh = max(hh, trend(c_) + 20.0 * sstep((1.5 - dd) / 0.5) + (hh - trend((x, y))) * 0.3)
            hg[i][j] = hh
    for ms_ in tcfg.get("massif", []):
        O = [tuple(q) for q in ms_["outline"]]; ramp = ms_["ramp"]; peak = ms_["peak"]
        ax_ = math.radians(ms_.get("axis", 0.0))      # 尾根の延びる向き（北から右回りの度）
        ca, sa = math.cos(ax_), math.sin(ax_); sl, sc_ = ms_.get("along", 9.0), ms_.get("across", 3.2)
        xw0, xw1 = ms_.get("west_rise", [0.0, 0.0]); wa_ = ms_.get("warp", 0.0); det_ = ms_.get("detail", 1.0)    # x＝xw0 から xw1（西）へ、高さを 1 → 1.25 倍に
        ox0 = min(q[0] for q in O); ox1 = max(q[0] for q in O); oy0 = min(q[1] for q in O); oy1 = max(q[1] for q in O)
        for i in range(tnx):
            x = tx_(i)
            if not (ox0 - 2 * wa_ <= x <= ox1 + 2 * wa_): continue
            for j in range(tny):
                y = ty_(j)
                if not (oy0 - wa_ <= y <= oy1 + wa_): continue
                # 座標を少し揺らしてから（ドメインワープ。尾根が曲がり、枝分かれする。山裾の線も外形の辺に沿ってまっすぐ並ばない）
                wx = x + wa_ * (vnoise(x / 7.0, y / 7.0, 61) - 0.5) + 0.5 * wa_ * (vnoise(x / 2.6, y / 2.6, 67) - 0.5)
                wy = y + wa_ * (vnoise(x / 7.0 + 9.3, y / 7.0, 71) - 0.5) + 0.5 * wa_ * (vnoise(x / 2.6 + 4.1, y / 2.6, 73) - 0.5)
                ex = x + 2 * wa_ * (vnoise(x / 9.0 + 1.7, y / 9.0, 91) - 0.5); ey = y + 2 * wa_ * (vnoise(x / 9.0, y / 9.0 + 5.3, 93) - 0.5)
                if not inside(O, (ex, ey)): continue
                dE = min(seg_d((ex, ey), a_, b_) for a_, b_ in zip(O, O[1:] + O[:1]))
                e = peak * sstep(dE / ramp)
                if xw1 != xw0: e *= 1.0 + 0.25 * max(0.0, min(1.0, (x - xw0) / (xw1 - xw0)))
                u = wx * ca - wy * sa; v = wx * sa + wy * ca  # u＝尾根を横切る向き、v＝尾根に沿う向き
                r1 = ridge(u / sc_, v / sl, 11); r2 = ridge(u / (sc_ * 0.42) + 3.1, v / (sl * 0.45), 23)
                n_ = (0.55 * r1 + det_ * (0.30 * r2 * (0.4 + 0.6 * r1) + 0.15 * vnoise(x / 0.7, y / 0.7, 37))) / (0.55 + det_ * 0.45)   # 細かい尾根は大きな尾根の上ほど強く（支尾根）。det_＝細かさ
                env[i][j] = max(env[i][j], e); rl[i][j] = max(rl[i][j], e * (0.28 + 0.72 * n_))
    for i in range(tnx):             # 平地と山地をなめらかにつなぐ（なめらかな max。k＝60m）
        for j in range(tny):
            a_, b_ = hg[i][j], rl[i][j]
            if b_ > 0: hg[i][j] = a_ + sstep(b_ / 80.0) * (b_ - a_ + math.sqrt((b_ - a_) ** 2 + 3600.0)) / 2   # 山地の縁（b_→0）では平地のまま
    def bh(p):
        """土台の標高（m。谷を削る前）。川の流れる向きを決めるのに使う"""
        fx = (p[0] - box[0]) / TCELL; fy = (p[1] - box[2]) / TCELL
        i = max(0, min(tnx - 2, int(fx))); j = max(0, min(tny - 2, int(fy))); u, v = fx - i, fy - j
        return (hg[i][j] * (1 - u) * (1 - v) + hg[i + 1][j] * u * (1 - v) + hg[i][j + 1] * (1 - u) * v + hg[i + 1][j + 1] * u * v)
    def bgrad(p, e=0.35):    # 土台の勾配（m/km。東・北）
        return ((bh((p[0] + e, p[1])) - bh((p[0] - e, p[1]))) / (2 * e), (bh((p[0], p[1] + e)) - bh((p[0], p[1] - e))) / (2 * e))
    # トンネルの上の尾根
    tun = []
    for L, lname in ((M, "本線"), (H, "蓮木線")):
        for a, b, kind, name in L.works:
            if kind != "トンネル": continue
            c, t = lines[lname].at((a + b) / 2); half = (b - a) / 2 + 0.3
            gm = max(h_ for k_, h_ in L.ground if a - 0.05 <= k_ <= b + 0.05) if any(a - 0.05 <= k_ <= b + 0.05 for k_, _ in L.ground) else 0
            tun.append((name, lname, a, b, c, t, half, gm + 40.0))
    for name, lname, a, b, c, t, half, top in tun:
        i0 = max(0, int((c[0] - 2.2 - box[0]) / TCELL)); i1 = min(tnx - 1, int((c[0] + 2.2 - box[0]) / TCELL) + 1)
        j0 = max(0, int((c[1] - 2.2 - box[2]) / TCELL)); j1 = min(tny - 1, int((c[1] + 2.2 - box[2]) / TCELL) + 1)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                dx, dy = tx_(i) - c[0], ty_(j) - c[1]
                al = dx * t[0] + dy * t[1]; ac = -dx * t[1] + dy * t[0]          # al＝線路に沿う向き、ac＝直角の向き
                r2 = (al / half) ** 2 + (ac / 1.8) ** 2
                if r2 < 1: hg[i][j] = max(hg[i][j], top * (1 - r2) ** 1.5)

    # ---- 川：どの川も東の海へそそぐ（2026-11-29 本人「河川は東側の海にそそぐように繋げてください」）
    # 下流は、橋梁で線路を渡ったあと、線路から離れる向きの力を受けながら海岸へ向かい、先に引いた川に近づいたらそこで合流する。
    # 幅の大きい川から引くので、犬川が本流になる。上流は橋梁の反対側へ短く延ばす（源流）。
    phase = lambda nm: sum(ord(ch) for ch in nm) % 7
    hill_core = [el for _, el, *_ in hills]
    G = 0.5; grid = {}
    for q in allpts[::4]: grid.setdefault((int(q[0] // G), int(q[1] // G)), []).append(q)
    def nearest_line(p, lim):
        best = (1e9, None); cx, cy = int(p[0] // G), int(p[1] // G); r = int(lim // G) + 1
        for i in range(cx - r, cx + r + 1):
            for j in range(cy - r, cy + r + 1):
                for q in grid.get((i, j), ()):
                    dd = math.hypot(q[0] - p[0], q[1] - p[1])
                    if dd < best[0]: best = (dd, q)
        return best
    rgrid = {}; rname = {}
    def add_river_pts(pts, nm):
        for q in pts: rgrid.setdefault((int(q[0] // G), int(q[1] // G)), []).append(q); rname[q] = nm
    def nearest_river(p, lim):
        best = (1e9, None); cx, cy = int(p[0] // G), int(p[1] // G)
        for i in range(cx - 1, cx + 2):
            for j in range(cy - 1, cy + 2):
                for q in rgrid.get((i, j), ()):
                    dd = math.hypot(q[0] - p[0], q[1] - p[1])
                    if dd < best[0]: best = (dd, q)
        return best if best[0] <= lim else (1e9, None)

    stq_ = [stp(l_, n_)[0] for l_ in ("本線", "蓮木線") for n_, _ in LN[l_].st]     # 川は駅から離す（2026-11-30 本人「川と駅が重なっていたり」）
    def avoid_st(p, want, D=0.6, k=3.0):
        for q in stq_:
            dd = math.hypot(p[0] - q[0], p[1] - q[1])
            if 1e-6 < dd < D: kk = (D - dd) / D * k; want = unit((want[0] + (p[0] - q[0]) / dd * kk, want[1] + (p[1] - q[1]) / dd * kk))
        return want
    def slope_dir(p, sgn):
        """土台の地形で、下る向き（sgn＝−1）か上る向き（＋1）と、その強さの重み（急なほど強く。2026-11-30 本人「川の形に地形として不自然なところ」）"""
        gx, gy = bgrad(p); gm = math.hypot(gx, gy)
        if gm < 0.3: return (0.0, 0.0), 0.0
        return (sgn * gx / gm, sgn * gy / gm), min(1.8, gm / 5.0)
    def flow(p0, h0, target, nm, D0=1.4, sw=0.0, stv=False):
        """p0 から h0 の向きに出て、地形の低い方へ流れながら（線路と駅をよけて）target（海岸の点）へ。海に入るか、ほかの川に合流したら止める"""
        pts = [p0]; h = unit(h0); s_ = 0.0; ph = phase(nm); joined = False
        while s_ < 160:
            p = pts[-1]
            if s_ < 0.6: want = h0
            else:
                want = unit((target[0] - p[0], target[1] - p[1]))
                dn_, wd_ = slope_dir(p, -1); wd_ *= sw
                if wd_: want = unit((want[0] + dn_[0] * wd_, want[1] + dn_[1] * wd_))
                dd, q = nearest_line(p, D0)
                if q is not None and dd < D0:
                    k_ = (D0 - dd) / D0 * 2.6; want = unit((want[0] + (p[0] - q[0]) / dd * k_, want[1] + (p[1] - q[1]) / dd * k_))
                if stv: want = avoid_st(p, want)
            ang = math.atan2(h[1], h[0]); wa = math.atan2(want[1], want[0])
            dlt = (wa - ang + math.pi) % (2 * math.pi) - math.pi
            ang += max(-math.radians(3.5), min(math.radians(3.5), dlt)); h = (math.cos(ang), math.sin(ang))
            m_ = ang + math.radians(12) * math.sin(s_ / 0.8 + ph)
            q = (p[0] + STEP * math.cos(m_), p[1] + STEP * math.sin(m_)); pts.append(q); s_ += STEP
            if seaside(q) and s_ > 0.5:
                for _ in range(8): q = (q[0] + d[0] * STEP, q[1] + d[1] * STEP); pts.append(q)
                break
            if s_ > 1.0:
                dr, qr = nearest_river(q, 0.15)
                if qr is not None: pts.append(qr); joined = rname.get(qr, True); break
        return pts, joined

    # 川の道筋：土台の地形の方眼の上で、いちばん通りやすい道を探す（2026-11-30 本人「川の形に地形として不自然なところがあります。引き直して」）。
    #   下流：低い所ほど通りやすく、上り坂は通りにくい。線路（橋梁の所のほか）と駅のまわりは通らない。海か、先に引いた川に着いたら終わる
    #   上流（源流）：上る向きに進み、決めた長さのうちでいちばん高い所までの道
    import heapq as _hq
    blk = set()                                          # 通らない方眼：線路から 0.3km 以内・駅から 0.4km 以内
    def _mark(q, r_):
        i0 = int((q[0] - r_ - box[0]) / TCELL); i1 = int((q[0] + r_ - box[0]) / TCELL) + 1
        j0 = int((q[1] - r_ - box[2]) / TCELL); j1 = int((q[1] + r_ - box[2]) / TCELL) + 1
        for i in range(max(0, i0), min(tnx, i1 + 1)):
            for j in range(max(0, j0), min(tny, j1 + 1)):
                if (tx_(i) - q[0]) ** 2 + (ty_(j) - q[1]) ** 2 <= r_ * r_: blk.add((i, j))
    for q in allpts[::3]: _mark(q, 0.3)
    for q in stq_: _mark(q, 0.4)
    seacell = lambda i, j: seaside((tx_(i), ty_(j)))
    NB8 = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142),
           (2, 1, 2.2361), (1, 2, 2.2361), (-1, 2, 2.2361), (-2, 1, 2.2361), (-2, -1, 2.2361), (-1, -2, 2.2361), (1, -2, 2.2361), (2, -1, 2.2361)]   # 16方向（まっすぐな線になりにくく）
    def cell(p): return (max(0, min(tnx - 1, int(round((p[0] - box[0]) / TCELL)))), max(0, min(tny - 1, int(round((p[1] - box[2]) / TCELL)))))
    def rpath(p0, h0, mode, length=0.0, join=None):
        """p0（橋梁）から h0 の向きに 0.5km 出た所から探す。mode＝"down"（海か川まで）・"up"（源流）。戻り：(折れ線, 合流した川の名前)"""
        q0 = (p0[0] + h0[0] * 0.5, p0[1] + h0[1] * 0.5); s0 = cell(q0)
        dist = {s0: 0.0}; geo = {s0: 0.0}; par = {s0: None}; hq = [(0.0, s0)]; goal = None; jn = None; best = (-1e9, s0)
        while hq:
            dd, c = _hq.heappop(hq)
            if dd > dist[c]: continue
            i, j = c; x, y = tx_(i), ty_(j)
            if mode == "down" and geo[c] > 0.6:
                if seacell(i, j): goal = c; break
                if (join is None or True) and rgrid:
                    dr, qr = nearest_river((x, y), 0.15)
                    if qr is not None and (join is None or rname.get(qr) == join): goal = c; jn = rname.get(qr); break
            if mode == "up":
                if geo[c] >= length * 0.8 and hg[i][j] > best[0]: best = (hg[i][j], c)
                if geo[c] > length: continue
            for di, dj, w in NB8:
                a, b = i + di, j + dj
                if not (0 <= a < tnx and 0 <= b < tny) or (a, b) in blk: continue
                if mode == "up" and seacell(a, b): continue
                ha, hb = hg[i][j], hg[a][b]
                if mode == "down": st_ = w * (1.0 + 0.6 * hb / 100.0) + 3.0 * max(0.0, hb - ha)
                else: st_ = w * 1.0 + 4.0 * max(0.0, ha - hb) - 0.5 * w * min(1.0, max(0.0, hb - ha) / 10.0)   # 上るほど少し通りやすい
                st_ = max(0.05, st_) * (0.7 + 0.6 * vnoise(tx_(a) / 0.9, ty_(b) / 0.9, 151))   # 通りやすさを場所で揺らす（定規で引いたような線にしない）
                nd = dd + st_
                if nd < dist.get((a, b), 1e18):
                    dist[(a, b)] = nd; geo[(a, b)] = geo[c] + w * TCELL; par[(a, b)] = c; _hq.heappush(hq, (nd, (a, b)))
        end = goal if mode == "down" else best[1]
        if end is None: return None, None
        ch = []
        while end is not None: ch.append((tx_(end[0]), ty_(end[1]))); end = par[end]
        ch = [p0] + ch[::-1]
        if mode == "down" and jn: ch.append(nearest_river(ch[-1], 0.2)[1])
        if len(ch) > 6:                                   # 前後 0.3km でならす（両端は動かさない）
            K_ = 3; ch = [ch[0]] + [tuple(sum(c_[d__] for c_ in ch[max(0, i - K_):i + K_ + 1]) / len(ch[max(0, i - K_):i + K_ + 1]) for d__ in (0, 1)) for i in range(1, len(ch) - 1)] + [ch[-1]]
        for _ in range(3):                                # 方眼の角を丸める
            Q = [ch[0]]
            for a_, b_ in zip(ch, ch[1:]): Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            ch = Q + [ch[-1]]
        out = [ch[0]]; acc = 0.0                          # STEP ごとに並べ直す
        for a_, b_ in zip(ch, ch[1:]):
            L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1])
            while acc + L_ >= STEP and L_ > 1e-9:
                f_ = (STEP - acc) / L_; a_ = (a_[0] + (b_[0] - a_[0]) * f_, a_[1] + (b_[1] - a_[1]) * f_); out.append(a_)
                L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1]); acc = 0.0
            acc += L_
        out.append(ch[-1])
        if mode == "down" and not jn:                     # 海に入ったら、少し沖まで延ばす
            for _ in range(8): out.append((out[-1][0] + d[0] * STEP, out[-1][1] + d[1] * STEP))
        return out, jn

    def trace0(p0, h0, length, nm):
        """前の上流の引き方（地形を見ない。平地の川はこれのまま）"""
        pts = [p0]; h = unit(h0); s_ = 0.0; ph = phase(nm)
        while s_ < length:
            ang = math.atan2(h[1], h[0]); m_ = ang + math.radians(16) * math.sin(s_ / 0.8 + ph)
            q = (pts[-1][0] + STEP * math.cos(m_), pts[-1][1] + STEP * math.sin(m_)); pts.append(q); s_ += STEP
            if not (box[0] < q[0] < box[1] and box[2] < q[1] < box[3]): break
        return pts
    def trace(p0, h0, length, nm):
        """上流（源流）：h0 の向きから、地形の高い方へ曲がりながら延ばす（線路・駅はよける）"""
        pts = [p0]; h = unit(h0); s_ = 0.0; ph = phase(nm)
        while s_ < length:
            p = pts[-1]
            if s_ > 0.6:
                want = h0; up_, wu_ = slope_dir(p, 1)
                if wu_: want = unit((want[0] + up_[0] * wu_ * 0.8, want[1] + up_[1] * wu_ * 0.8))
                dd, q = nearest_line(p, 1.2)                     # 上流も線路をよける（橋梁の所のほかで線路を渡らない）
                if q is not None and dd < 1.2:
                    k_ = (1.2 - dd) / 1.2 * 3.0; want = unit((want[0] + (p[0] - q[0]) / dd * k_, want[1] + (p[1] - q[1]) / dd * k_))
                want = avoid_st(p, want)
                ang = math.atan2(h[1], h[0]); wa = math.atan2(want[1], want[0]); dlt = (wa - ang + math.pi) % (2 * math.pi) - math.pi
                ang += max(-math.radians(4), min(math.radians(4), dlt)); h = (math.cos(ang), math.sin(ang))
            ang = math.atan2(h[1], h[0]); m_ = ang + math.radians(8) * math.sin(s_ / 0.9 + ph) + math.radians(5) * math.sin(s_ / 0.41 + 2 * ph)
            q = (pts[-1][0] + STEP * math.cos(m_), pts[-1][1] + STEP * math.sin(m_)); pts.append(q); s_ += STEP
            if not (box[0] < q[0] < box[1] and box[2] < q[1] < box[3]): break
        return pts

    def crosses(pts):
        c = 0
        Q = pts[2:]
        for a_, b_ in zip(Q, Q[1:]):
            for r, s2 in segs:
                if max(a_[0], b_[0]) < min(r[0], s2[0]) or min(a_[0], b_[0]) > max(r[0], s2[0]): continue
                if max(a_[1], b_[1]) < min(r[1], s2[1]) or min(a_[1], b_[1]) > max(r[1], s2[1]): continue
                if seg_cross(a_, b_, r, s2): c += 1
        for el in hill_core:
            if any(inside(el, q) for q in Q[::4]): c += 1
        return c

    works = {}
    for L, lname in ((M, "本線"), (H, "蓮木線")):
        for a, b, kind, name in L.works: works[name] = (lname, a, b)
    _, t_start = PM.at(PM.xs[0]); sR = 1 if (n[0] * right(t_start)[0] + n[1] * right(t_start)[1]) > 0 else -1
    mouth = lambda side_of_main: (C0[0] + n[0] * sR * side_of_main * 4.5, C0[1] + n[1] * sR * side_of_main * 4.5)

    ck0 = len(checks)                    # ここから下の川の検査は、下の「水の流れから引き直す」で入れ直す
    order = sorted(cfg["river"], key=lambda rv: (-rv["width"], -max(works[b][1] for b in rv["bridges"])))
    # 合流先（join）を決めた川は、その川のあとに引く（2026-11-29 本人「蓮川は境川につなげて」）
    for rv in [r for r in order if r.get("join")]:
        order.remove(rv); order.insert(max(i for i, r in enumerate(order) if r["name"] == rv["join"]) + 1, rv)
    drawn = {}
    for rv in order:
        nm = rv["name"]; wkm = rv["width"] / 1000
        bs = [works[b] for b in rv["bridges"]]
        ds = 1 if rv.get("downside", "R") == "R" else -1
        main_side = rv.get("main_side", ds)          # 下流が本線のどちら側の土地にあるか（右＝1）
        target = mouth(main_side)
        if rv.get("join"):                                   # 合流先の川の、橋梁にいちばん近い点へ向かう
            tp = drawn[rv["join"]]; p0_, _ = lines[bs[0][0]].at((bs[0][1] + bs[0][2]) / 2)
            target = min(tp, key=lambda q: (q[0] - p0_[0]) ** 2 + (q[1] - p0_[1]) ** 2)
        if len(bs) == 1:
            lname, a, b = bs[0]; p, t = lines[lname].at((a + b) / 2); nr = right(t)
            h = (nr[0] * ds, nr[1] * ds)
            # 下流は前と同じ引き方（都心の川の形・区の境界を変えないため。2026-11-30）。地形に沿わせるのは上流（源流）だけ
            dn, joined = flow(p, h, target, nm)
            # 上流：前の引き方で山（標高 mtn_up m 以上）に入る川だけ、地形に沿って引き直す（平地の川は前の形のまま。
            # 2026-11-30 本人「このあたりの不自然さ」＝JR蓮川駅のあたりで蓮川・境川の上流が方眼の上のまっすぐな線になっていた）
            up = None
            for fac in (1.0, 0.6, 0.35, 0.2):
                up0 = trace0(p, (-h[0], -h[1]), rv["up"] * fac, nm + "u")
                up = up0
                if max(bh(q_) for q_ in up0) >= cfg.get("terrain", {}).get("mtn_up", 200.0):
                    up1, _ = rpath(p, (-h[0], -h[1]), "up", length=rv["up"] * fac)
                    if up1 is not None and crosses(up1) == 0: up = up1
                if crosses(up) == 0: break
            c = crosses(dn) + crosses(up)
            pts = up[::-1] + dn[1:]
        else:
            # 奥雲川：線路に沿って谷を流れ、2つの橋梁で渡る（橋梁の外は下流の側、あいだは反対側）
            (l1, a1, b1), (l2, a2, b2) = sorted(bs, key=lambda x: x[1]); k1 = (a1 + b1) / 2; k2 = (a2 + b2) / 2
            A = 0.2 * ds
            kst = [M.km[n_] for n_, _ in M.st if M.km["犬塚"] <= M.km[n_] <= M.km["奥雲温泉"]]
            def lat0(km):
                if k1 <= km <= k2: return -A * math.sin(math.pi * (km - k1) / (k2 - k1))
                dd = abs(km - (k1 if km < k1 else k2)); return A * (1 - math.exp(-dd / 0.4))
            def lat(km):             # 駅の所は線路から離す（駅の構内に川がかからないように。2026-11-30 本人「川と駅が重なって」）
                b_ = lat0(km); sg_ = 1 if b_ >= 0 else -1
                return b_ + sg_ * sum(0.32 * math.exp(-((km - ks) / 0.5) ** 2) for ks in kst) * min(1.0, abs(b_) / (abs(A) * 0.6))
            kd, ku = M.km["犬塚"] + 1.0, M.km["霧里"] - 0.2
            # 線路の片側（LAT km 離れた所）を流れ、橋梁の所でだけ線路に直角に渡って反対側へ移る（2026-11-30 本人「橋梁の長さに合わなかったり、地形的におかしいところ」。
            # 前は線路の片側から反対側へ何百 m もかけて浅い角度で移っていたので、橋梁の外でも川が線路に重なっていた）
            LAT = rv.get("lateral", 0.45); mB = rv.get("bend", 0.2)
            def side(km):            # 下流の側（＋）か反対側（−）
                return -1 if k1 < km < k2 else 1
            def off(km):             # 線路からの距離（駅の所はさらに離す）
                return LAT + sum(0.25 * math.exp(-((km - ks) / 0.5) ** 2) for ks in kst)
            ctl = []                 # 折れ線の点（km, 線路からの横のずれ）
            kk = kd
            while kk <= ku + 1e-9:
                near_b = min(abs(kk - k1), abs(kk - k2))
                if near_b >= mB: ctl.append((kk, side(kk) * ds * off(kk)))
                kk += STEP
            for kb in (k1, k2):      # 橋梁：その手前 mB km で線路から LAT 離れた所 → 橋梁の真ん中で直角に渡る → 反対側の LAT
                sa, sb = side(kb - 0.01), side(kb + 0.01)
                ctl += [(kb - mB, sa * ds * off(kb - mB)), (kb, sa * ds * off(kb)), (kb, sb * ds * off(kb)), (kb + mB, sb * ds * off(kb + mB))]
            ctl.sort(key=lambda c_: (c_[0], 0 if c_[1] * ds * side(c_[0] - 0.01) > 0 else 1))
            for _ in range(4):       # 角を丸める（橋梁の所はほぼ直角のまま）
                Q = [ctl[0]]
                for a_, b_ in zip(ctl, ctl[1:]):
                    Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
                ctl = Q + [ctl[-1]]
            # 曲線の内側では、線路から曲線の半径より離れると、ずらした線が折り返す。線路の進む向きに後戻りする点を除いてから角を丸める
            along = []
            for kk, la in ctl:
                p, t = PM.at(kk); nr = right(t); q = (p[0] + nr[0] * la, p[1] + nr[1] * la)
                if along:
                    dx_, dy_ = q[0] - along[-1][0], q[1] - along[-1][1]
                    if dx_ * dx_ + dy_ * dy_ < 1e-8 or dx_ * t[0] + dy_ * t[1] < -1e-4: continue
                along.append(q)
            for _ in range(2):
                Q = [along[0]]
                for a_, b_ in zip(along, along[1:]): Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
                along = Q + [along[-1]]
            # 橋梁を渡る所は細かく点を打つ（直角に渡る線）
            dense = []
            for a_, b_ in zip(along, along[1:]):
                L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1]); n_ = max(1, int(L_ / STEP))
                dense += [(a_[0] + (b_[0] - a_[0]) * i_ / n_, a_[1] + (b_[1] - a_[1]) * i_ / n_) for i_ in range(n_)]
            along = dense + [along[-1]]
            lat = lambda km: side(km) * ds * off(km)
            p, t = PM.at(kd); nr = right(t); h = (nr[0] * ds, nr[1] * ds)
            dn, joined = flow(along[0], h, target, nm)
            p, t = PM.at(ku); nr = right(t)
            up, _ = rpath(along[-1], (nr[0] * ds, nr[1] * ds), "up", length=rv["up"])
            if up is None or crosses(up) > 0: up = trace(along[-1], (nr[0] * ds, nr[1] * ds), rv["up"], nm + "u")
            pts = up[::-1] + along[::-1][1:-1] + dn
            c = crosses(dn) + crosses(up)
            flips = [kk for kk in [kd + i * STEP for i in range(int((ku - kd) / STEP))] if lat(kk) * lat(kk + STEP) < 0]
            c += sum(1 for f in flips if not any(a <= f + STEP / 2 <= b or a <= f <= b for _, a, b in bs))
        checks.append((c == 0, "地図", f"{nm}が線路と交わるのは橋梁（{'・'.join(rv['bridges'])}）の所だけ" + ("" if c == 0 else f"（ほかに {c}か所）")))
        if rv.get("join"):
            checks.append((joined == rv["join"], "地図", f"{nm}が{rv['join']}に合流する（合流した先：{joined or 'なし'}）"))
        else:
            checks.append((bool(joined) or seaside(dn[-1]), "地図", f"{nm}が東の海にそそぐ（" + (f"{joined}に合流して" if joined else "そのまま") + "海へ）"))
        dmin = min((math.hypot(p_[0] - q[0], p_[1] - q[1]), n_) for p_ in pts[::2] for n_, q in zip([n_ for l_ in ("本線", "蓮木線") for n_, _ in LN[l_].st], stq_))
        checks.append((dmin[0] > wkm / 2 + 0.1, "地図", f"{nm}が駅にかからない（川岸からいちばん近い駅 {dmin[1]} まで {(dmin[0] - wkm / 2) * 1000:.0f}m）"))
        if rv.get("merge"):
            # 合流先の川につないで1本にする（2026-11-30 本人「蓮川と境川は一本の川にして」）：この川の点＋合流点から下の合流先の点。
            # 合流点より上の合流先は消す（地図の点・名前も）
            mn = rv["join"]; M_ = drawn[mn]; jp = pts[-1]
            j_ = min(range(len(M_)), key=lambda i: (M_[i][0] - jp[0]) ** 2 + (M_[i][1] - jp[1]) ** 2)
            dropped = set(M_[:j_])
            for k_ in list(rgrid):
                rgrid[k_] = [q for q in rgrid[k_] if q not in dropped]
            new = pts + M_[j_ + 1:]
            F["rivers"] = [(n_, w_, (new if n_ == mn else P_)) for n_, w_, P_ in F["rivers"]]
            F["labels"] = [lb_ for lb_ in F["labels"] if not (lb_[1] == "river" and lb_[0] == mn and lb_[2] in dropped)]
            drawn[mn] = new; add_river_pts(pts, mn); F.setdefault("river_join", {})[mn] = jp
            F["labels"].append((mn, "river", dn[min(len(dn) - 1, int(1.5 / STEP))]))
            continue
        add_river_pts(pts, nm); drawn[nm] = pts
        F["rivers"].append((nm, wkm, pts))
        lp = dn[min(len(dn) - 1, int(1.5 / STEP))]
        F["labels"].append((nm, "river", lp))

    # ---- 川を水の流れから引き直す（2026-12-01 本人「川の描画がおかしい箇所が多いので、物理的な水の流れを考慮した引き方・つなぎ方にするようプログラムを見直して」）
    # 上の引き方（橋梁から決めた向きへ延ばす）は「下書き」にだけ使う。下書きに沿って土台の地形に浅い谷を彫り、そのうえで水の流れを計算する：
    #   1. 線路は水を通さない土手として扱う（橋梁の所だけ通す。トンネルの上は流れる）。駅のまわりも水を通さない
    #   2. 海と図の端を出口にして、低い所から順に水を満たす（くぼみ埋め。満たした高さ＝水面）。方眼ごとに、どの隣へ流れるかが決まる
    #   3. 上流から下流へ水を足し合わせて、方眼ごとに集まる水の量（集水面積 km²）を出す
    #   4. 名前のある川：橋梁を通る流れを、下流は流れる向きに沿って海かほかの川まで、上流は集水面積のいちばん大きい方へ源流までたどる
    #   5. 名前のない支流：集水面積が hydro.trib km² 以上の流れを、本流から順に引き、ほかの川に着いた所で合流させる
    #   6. 川の幅は集水面積から（下流ほど太い）。方眼の折れ線は前後でならしてから丸め、橋梁の所は線路に直角に渡す
    hcfg = cfg.get("hydro", {})
    guide = {nm_: P_ for nm_, _, P_ in F["rivers"]}                     # 下書き（名前 → 折れ線）
    gwidth = {nm_: w_ for nm_, w_, _ in F["rivers"]}
    del checks[ck0:]                                                     # 下書きの検査・名前は使わない（下で引き直した川で検査する）
    F["labels"] = [lb_ for lb_ in F["labels"] if lb_[1] != "river"]
    gbr = {}                                                             # 名前 → 通る橋梁（上流の側から）
    for rv in cfg["river"]:
        nm_ = rv["join"] if rv.get("merge") else rv["name"]
        gbr.setdefault(nm_, []); gbr[nm_] = list(rv["bridges"]) + gbr[nm_] if rv.get("merge") else gbr[nm_] + list(rv["bridges"])
    # 1. 水の流れを計算する地形：土台の高さに、下書きの谷を彫る（深さ trough m＋山の包み×trough_f、幅は約1km）
    HS = [col[:] for col in hg]
    def near_cells(P, R_):
        """折れ線 P から R_ km 以内の方眼 → いちばん近い点までの距離"""
        out = {}
        Q = []
        for a_, b_ in zip(P, P[1:]):
            L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1]); n_ = max(1, int(L_ / 0.06))
            Q += [(a_[0] + (b_[0] - a_[0]) * k_ / n_, a_[1] + (b_[1] - a_[1]) * k_ / n_) for k_ in range(n_)]
        Q.append(P[-1])
        for q in Q:
            i0 = max(0, int((q[0] - R_ - box[0]) / TCELL)); i1 = min(tnx - 1, int((q[0] + R_ - box[0]) / TCELL) + 1)
            j0 = max(0, int((q[1] - R_ - box[2]) / TCELL)); j1 = min(tny - 1, int((q[1] + R_ - box[2]) / TCELL) + 1)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    dd = math.hypot(tx_(i) - q[0], ty_(j) - q[1])
                    if dd <= R_ and dd < out.get((i, j), 9e9): out[(i, j)] = dd
        return out
    # 谷底は、その所の土台の高さ−trough m（山の中は山の包み×trough_f を足す）と、上流側の谷底−0.3m/km の低い方（上流から下流へ下がり続ける）
    GV = {}                                                              # 方眼 → (いちばん近い下書きまでの距離, その川の名前)
    for nm_, P_ in sorted(guide.items(), key=lambda kv: -len(kv[1])):
        fl_ = []; prev = None
        for a_, b_ in zip(P_, P_[1:] + P_[-1:]):
            ii, jj = int(round((a_[0] - box[0]) / TCELL)), int(round((a_[1] - box[2]) / TCELL))
            e_ = env[min(tnx - 1, max(0, ii))][min(tny - 1, max(0, jj))]
            f0 = bh(a_) - hcfg.get("trough", 8.0) - hcfg.get("trough_f", 0.06) * e_
            if prev is not None: f0 = min(f0, prev - 0.0003 * 1000 * math.hypot(b_[0] - a_[0], b_[1] - a_[1]) * 0 - 0.3 * math.hypot(b_[0] - a_[0], b_[1] - a_[1]))
            fl_.append(f0); prev = f0
        best_ = {}
        for k_, q in enumerate(P_[::2]):
            k2 = k_ * 2; R_ = 1.2
            i0 = max(0, int((q[0] - R_ - box[0]) / TCELL)); i1 = min(tnx - 1, int((q[0] + R_ - box[0]) / TCELL) + 1)
            j0 = max(0, int((q[1] - R_ - box[2]) / TCELL)); j1 = min(tny - 1, int((q[1] + R_ - box[2]) / TCELL) + 1)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    dd = math.hypot(tx_(i) - q[0], ty_(j) - q[1])
                    if dd <= R_ and dd < best_.get((i, j), (9e9,))[0]: best_[(i, j)] = (dd, fl_[k2])
        for (i, j), (dd, fl) in best_.items():
            if HS[i][j] > fl: HS[i][j] = fl + (HS[i][j] - fl) * sstep((dd - 0.08) / hcfg.get("valley_w", 1.0))
            if dd < GV.get((i, j), (9e9,))[0]: GV[(i, j)] = (dd, nm_)
    # 橋梁の所の方眼と、駅のまわり（駅のまわりは水が流れない）
    BAR = set()
    open_ = {}                                                           # 橋梁の名前 → 通す方眼
    for lname in ("本線", "蓮木線"):
        xs__, P__ = full[lname]; Lw = LN[lname].works
        brs = [(a, b, nm__) for a, b, kind, nm__ in Lw if kind == "橋梁"]; tns = [(a, b) for a, b, kind, _ in Lw if kind == "トンネル"]
        for x_, q in list(zip(xs__, P__))[::3]:
            if any(a <= x_ <= b for a, b in tns): continue
            bn = next((nm__ for a, b, nm__ in brs if a - 0.02 <= x_ <= b + 0.02), None)
            if bn:
                for (i, j), dd in near_cells([q, q], 0.15).items(): open_.setdefault(bn, set()).add((i, j))
    # 線路は水をせき止めない（名前のある川は下書きの谷に沿って橋梁を通る。小さな支流は暗渠でくぐる）
    for q in stq_:
        BAR |= set(near_cells([q, q], 0.25))
    # 2. くぼみ埋め（Priority-Flood）：出口（海・図の端）から低い順に広げる。広げた先の流れる向き＝広げてきた元
    import heapq as _hq
    WS = [[None] * tny for _ in range(tnx)]; PAR = {}; order_ = []
    hq_ = []
    for i in range(tnx):
        for j in range(tny):
            if (i, j) in BAR: continue
            if seaside((tx_(i), ty_(j))) or i in (0, tnx - 1) or j in (0, tny - 1):
                WS[i][j] = min(HS[i][j], 0.0) if seaside((tx_(i), ty_(j))) else HS[i][j]; PAR[(i, j)] = None
                _hq.heappush(hq_, (WS[i][j], HS[i][j], i, j))
    D8 = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    while hq_:
        e_, _, i, j = _hq.heappop(hq_); order_.append((i, j))
        for di, dj in D8:
            a, b = i + di, j + dj
            if not (0 <= a < tnx and 0 <= b < tny) or WS[a][b] is not None or (a, b) in BAR: continue
            # 満たした所（水面が平ら）は、元の地面の低い所から順に広げる（2つ目の並べ方＝元の高さ＋少しの揺らぎ）。
            # くぼみの中の流れがくぼみの底に沿い、出口からまっすぐ引いた線にならない（2026-12-01 本人「いびつな線がのこっています」）
            WS[a][b] = max(HS[a][b], e_); PAR[(a, b)] = (i, j)
            _hq.heappush(hq_, (WS[a][b], HS[a][b] + 0.6 * vnoise(tx_(a) / 0.5, ty_(b) / 0.5, 177), a, b))
    # 3. 集水面積（km²）
    A_ = {}; ca = TCELL * TCELL
    for c in reversed(order_):
        A_[c] = A_.get(c, 0.0) + ca
        p_ = PAR[c]
        if p_ is not None: A_[p_] = A_.get(p_, 0.0) + A_[c]
    KIDS = {}
    for c, p_ in PAR.items():
        if p_ is not None: KIDS.setdefault(p_, []).append(c)
    claim = {}                                                           # 方眼 → その方眼を通る川の名前
    xy = lambda c: (tx_(c[0]), ty_(c[1]))
    def up_stem(c, amin, own=None):
        """c から上流へたどる（amin km² 未満になったら源流）。own（川の名前）があれば、その川の下書きの谷（0.5km 以内）の中を優先し、
        谷の中に道がなくなったら、ほかの川の谷でない方の、集水面積のいちばん大きい方へ。戻り：源流から c まで"""
        P_ = [c]
        while True:
            ks = [k for k in KIDS.get(P_[-1], []) if A_.get(k, 0) >= amin and k not in claim]
            if own:
                mine = [k for k in ks if GV.get(k, (9e9, ""))[1] == own and GV[k][0] < 0.5]
                other = [k for k in ks if not (GV.get(k, (9e9, ""))[0] < 0.5 and GV[k][1] != own)]
                ks = mine or other
            if not ks: break
            P_.append(max(ks, key=lambda k: A_[k]))
        return P_[::-1]
    def down(c, own=None):
        """c から下流へ、流れる向きに沿って出口かほかの川まで。own があれば、ほかの名前のある川の谷（0.25km 以内）に入った所も合流とする。
        戻り：(c から先の方眼, 合流した川の名前)"""
        P_ = []; cur = PAR.get(c)
        while cur is not None:
            P_.append(cur)
            if cur in claim: return P_, claim[cur]
            g_ = GV.get(cur)
            if own and g_ and g_[0] < 0.25 and g_[1] != own and g_[1] in done_: return P_, g_[1]
            cur = PAR.get(cur)
        return P_, None
    def shape(cells, bridges=()):
        """方眼の並び → なめらかな折れ線。前後 K 個でならし（両端と橋梁の所は動かさない）、橋梁の所は線路に直角に渡す"""
        P_ = [xy(c) for c in cells]
        if len(P_) < 3: return P_
        K_ = hcfg.get("smooth", 3); Q_ = [P_[0]]
        for i in range(1, len(P_) - 1):
            w_ = P_[max(0, i - K_):i + K_ + 1]; Q_.append((sum(q[0] for q in w_) / len(w_), sum(q[1] for q in w_) / len(w_)))
        Q_.append(P_[-1])
        for bname in bridges:                                            # 橋梁の前後 0.25km を、橋梁の真ん中を直角に通る直線にする
            lname, a, b = works[bname]; pc, t = lines[lname].at((a + b) / 2); nr = right(t)
            idx = [i for i, q in enumerate(Q_) if math.hypot(q[0] - pc[0], q[1] - pc[1]) < 0.25]
            if not idx: continue
            i0, i1 = min(idx), max(idx)
            s0 = 1 if (Q_[i0][0] - pc[0]) * nr[0] + (Q_[i0][1] - pc[1]) * nr[1] > 0 else -1
            seg = [(pc[0] + nr[0] * s0 * 0.25 * (1 - 2 * k_ / 10), pc[1] + nr[1] * s0 * 0.25 * (1 - 2 * k_ / 10)) for k_ in range(11)]
            Q_ = Q_[:i0] + seg + Q_[i1 + 1:]
        for _ in range(2):
            R_ = [Q_[0]]
            for a_, b_ in zip(Q_, Q_[1:]): R_ += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            Q_ = R_ + [Q_[-1]]
        return meander(Q_, bridges)
    def meander(Q_, bridges=()):
        """蛇行を足す（2026-12-01 本人「いびつな線がのこっています」＝平地の一様な坂をまっすぐ下る川）。坂のゆるい所ほど大きく（最大 hydro.meander km）、
        波の長さは場所で 0.8〜1.8km に揺らす。両端（合流点・川の端）と橋梁から 0.3〜0.4km は動かさない"""
        if len(Q_) < 4: return Q_
        A0 = hcfg.get("meander", 0.1); acc = [0.0]
        for a_, b_ in zip(Q_, Q_[1:]): acc.append(acc[-1] + math.hypot(b_[0] - a_[0], b_[1] - a_[1]))
        Ltot = acc[-1]; bps = [bmid[b_] for b_ in bridges]
        out = []; ph = 0.0
        for k, q in enumerate(Q_):
            a_, b_ = Q_[max(0, k - 1)], Q_[min(len(Q_) - 1, k + 1)]
            tx, ty = b_[0] - a_[0], b_[1] - a_[1]; L_ = math.hypot(tx, ty) or 1.0
            gx, gy = bgrad(q); sl_ = math.hypot(gx, gy)
            w_ = sstep(min(acc[k], Ltot - acc[k]) / 0.3) * min((sstep((math.hypot(q[0] - bp[0], q[1] - bp[1]) - 0.25) / 0.2) for bp in bps), default=1.0)
            # 平野（標高の低い所）は治水工事でまっすぐ寄りに直されているので、蛇行を小さく・ゆるやかにする（2026-12-01 本人「平野部の川の蛇行は少なく」）
            pl_ = sstep((hcfg.get("plain_h", 150.0) - bh(q)) / 80.0)
            amp = A0 * (1 - min(1.0, sl_ / 40.0)) * (0.5 + vnoise(q[0] / 2.0, q[1] / 2.0, 181)) * w_ * (1 - hcfg.get("plain_cut", 0.7) * pl_)
            if k: ph += (acc[k] - acc[k - 1]) / ((0.8 + 1.0 * vnoise(q[0] / 3.0, q[1] / 3.0, 183)) * (1 + 1.2 * pl_)) * 2 * math.pi
            d_ = amp * math.sin(ph)
            out.append((q[0] - ty / L_ * d_, q[1] + tx / L_ * d_))
        return out
    F["rivers"] = []; F["river_wf"] = {}; drawn.clear(); rgrid.clear(); rname.clear()
    bmid = {b_: lines[l_].at((a_ + c_) / 2)[0] for b_, (l_, a_, c_) in works.items()}
    def crosses2(pts, brs=()):
        """線路と交わる所の数（通ってよい橋梁 brs の所は数えない）"""
        c = 0
        for a_, b_ in zip(pts, pts[1:]):
            if any(math.hypot(a_[0] - bmid[x][0], a_[1] - bmid[x][1]) < 0.35 for x in brs): continue
            for r, s2 in segs:
                if max(a_[0], b_[0]) < min(r[0], s2[0]) or min(a_[0], b_[0]) > max(r[0], s2[0]): continue
                if max(a_[1], b_[1]) < min(r[1], s2[1]) or min(a_[1], b_[1]) > max(r[1], s2[1]): continue
                if seg_cross(a_, b_, r, s2): c += 1
        return c
    def wfac(cells, aref):                                               # 幅の倍率（橋梁の所の集水面積に比べた平方根。0.3〜1.3 倍）
        return [max(0.3, min(1.3, math.sqrt(A_.get(c, ca) / aref))) for c in cells]
    # 4. 名前のある川（集水面積の大きい川から。あとの川は先の川に合流する）
    gjoin = {}                                                           # 下書きの合流先（下書きの河口の近くにほかの下書きがあればその川）
    for nm_, P_ in guide.items():
        e_ = P_[-1]
        cand = [(min(math.hypot(e_[0] - q[0], e_[1] - q[1]) for q in Q_[::2]), m_) for m_, Q_ in guide.items() if m_ != nm_]
        gjoin[nm_] = min(cand)[1] if cand and min(cand)[0] < 0.3 else None
    def depth_(nm_, k=0): return 0 if not gjoin.get(nm_) or k > 8 else 1 + depth_(gjoin[nm_], k + 1)
    named = []; done_ = set()
    for nm_, brs in gbr.items():
        cells = [c for b_ in brs for c in open_.get(b_, ())]
        if not cells: continue
        named.append((depth_(nm_), nm_, brs))
    for _, nm_, brs in sorted(named):
        st_ = {b_: max(open_[b_], key=lambda c: A_.get(c, 0)) for b_ in brs}
        # いちばん上の橋梁：その下流に、ほかの橋梁が入っている橋梁
        gP = guide.get(nm_, [])                                          # いちばん上の橋梁＝下書きで上流側にある橋梁
        top = min(brs, key=lambda b_: min(range(len(gP)), key=lambda i: (gP[i][0] - bmid[b_][0]) ** 2 + (gP[i][1] - bmid[b_][1]) ** 2) if gP else 0)
        # 橋梁の方眼のうち、下書きにいちばん近い所から流す
        st_ = {b_: min(open_[b_], key=lambda c: min(((tx_(c[0]) - q[0]) ** 2 + (ty_(c[1]) - q[1]) ** 2) for q in gP[::3]) if gP else -A_.get(c, 0)) for b_ in brs}
        upc = up_stem(st_[top], hcfg.get("src", 0.8), nm_)
        dnc, jn = down(st_[top], nm_)
        cells = upc + dnc
        miss = [o for o in brs if not any(c in set(cells) for c in open_[o])]
        aref = A_.get(st_[brs[-1]], ca)
        pts = shape(cells, brs)
        for c in cells: claim.setdefault(c, nm_)
        done_.add(nm_)
        add_river_pts(pts, nm_); drawn[nm_] = pts
        F["rivers"].append((nm_, gwidth.get(nm_, 0.15), pts)); F["river_wf"][nm_] = wfac(cells, aref)
        c_ = crosses2(pts, brs)
        checks.append((c_ == 0 and not miss, "地図", f"{nm_}が水の流れに沿って流れ、線路と交わるのは橋梁（{'・'.join(brs)}）の所だけ" + ("" if c_ == 0 else f"（ほかに {c_}か所）") + (f"（通らない橋梁：{miss}）" if miss else "")))
        checks.append((bool(jn) or seaside(pts[-1]) or not (box[0] < pts[-1][0] < box[1]), "地図", f"{nm_}が" + (f"{jn}に合流する" if jn else ("海にそそぐ" if seaside(pts[-1]) else f"図の端（{pts[-1][0]:.1f}, {pts[-1][1]:.1f}）へ流れ出る")) + f"（集水面積 {A_.get(dnc[-1] if dnc else st_[top], 0):.0f}km²・源流から {sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(pts, pts[1:])):.1f}km）"))
        dmin = min((math.hypot(p_[0] - q[0], p_[1] - q[1]), n_) for p_ in pts[::2] for n_, q in zip([n_ for l_ in ("本線", "蓮木線") for n_, _ in LN[l_].st], stq_))
        checks.append((dmin[0] > gwidth.get(nm_, 0.15) / 2 + 0.05, "地図", f"{nm_}が駅にかからない（川岸からいちばん近い駅 {dmin[1]} まで {(dmin[0] - gwidth.get(nm_, 0.15) / 2) * 1000:.0f}m）"))
        F["labels"].append((nm_, "river", pts[min(len(pts) - 1, len(upc) * 2 + int(1.5 / 0.03))] if len(pts) > 10 else pts[len(pts) // 2]))
    # 5. 名前のない支流（集水面積の大きい所から順に。まだどの川も通っていない方眼から上流と下流へ）
    thr = hcfg.get("trib", 6.0); ntr = 0; bad_t = 0
    for c in sorted((c for c in A_ if A_[c] >= thr), key=lambda c: -A_[c]):
        if c in claim: continue
        upc = up_stem(c, thr); dnc, jn = down(c)
        cells = upc + dnc
        L_ = len(cells) * TCELL
        if L_ < hcfg.get("trib_len", 1.5):
            for k in cells: claim.setdefault(k, "_")
            continue
        ntr += 1; nm_ = f"_支流{ntr}"
        pts = shape(cells)
        for k in cells: claim.setdefault(k, nm_)
        F["rivers"].append((nm_, hcfg.get("trib_w", 0.03), pts)); F["river_wf"][nm_] = [max(0.6, min(2.5, math.sqrt(A_[k] / thr))) for k in cells]
        bad_t += crosses2(pts) > 0
    checks.append((True, "地図", f"名前のない支流 {ntr}本（集水面積 {thr:.0f}km² 以上）は、どれもほかの川か海・図の端まで流れる（犬電の線路は {bad_t}本が暗渠でくぐる。駅のまわりは通らない）"))
    F["hydro_ws"] = WS

    # ---- 経路を決めた川（2026-11-29 本人「この経路で境川の支流を作って」、地図に赤線を描いた画像）
    # path＝通る所（本線の from_km の所から東へ・北へ km）。上流の端は join の川のいちばん近い点に合わせ、下流の端は海へ。
    # 折れ線を Chaikin でなめらかにし、川らしく少し蛇行させる
    for sm in cfg.get("stream", []):
        nm = sm["name"]; o_, _ = PM.at(sm.get("from_km", 0.0))
        P = [(o_[0] + e, o_[1] + n_) for e, n_ in sm["path"]]
        # 合流先の川の点のうち、道筋（折れ線）にいちばん近い所でつなぎ、その手前の道筋は使わない（折り返さないように。
        # 2026-11-30 本人「大手川の曲がり方がまた変に」＝蓮川と境川を1本にして境川の上流を消したら、最初の点にいちばん近い点が下流へずれて折り返していた）
        JP = drawn[sm["join"]]
        best_ = (9e9, 0, P[0])
        for q in JP[::2]:
            for k_, (a_, b_) in enumerate(zip(P[:4], P[1:5])):
                dx, dy = b_[0] - a_[0], b_[1] - a_[1]; L2 = dx * dx + dy * dy
                t_ = max(0.0, min(1.0, ((q[0] - a_[0]) * dx + (q[1] - a_[1]) * dy) / L2)) if L2 > 0 else 0.0
                dd = math.hypot(q[0] - a_[0] - dx * t_, q[1] - a_[1] - dy * t_)
                if dd < best_[0]: best_ = (dd, k_, q)
        P = [best_[2]] + P[best_[1] + 1:]
        for _ in range(4):
            Q = [P[0]]
            for a_, b_ in zip(P, P[1:]): Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            P = Q + [P[-1]]
        pts = [P[0]]; s_ = 0.0; ph = phase(nm)
        for a_, b_ in zip(P, P[1:]):
            L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1])
            if L_ < 1e-9: continue
            tt = ((b_[0] - a_[0]) / L_, (b_[1] - a_[1]) / L_); nn = (-tt[1], tt[0]); k = 0
            while k * STEP < L_:
                f_ = k * STEP; amp = 0.025 * math.sin((s_ + f_) / 0.35 + ph) * min(1.0, (s_ + f_) / 0.3)   # 合流点の近くは蛇行させない
                pts.append((a_[0] + tt[0] * f_ + nn[0] * amp, a_[1] + tt[1] * f_ + nn[1] * amp)); k += 1
            s_ += L_
        pts.append(P[-1])
        k_ = next((i for i, q in enumerate(pts) if seaside(q)), None)
        if k_ is not None: pts = pts[:k_ + 1] + [(pts[k_][0] + d[0] * STEP * j, pts[k_][1] + d[1] * STEP * j) for j in range(1, 9)]
        # 犬電と交わるのは高架の区間だけ（高架の下をくぐるので橋梁は要らない）
        xk = []
        for lname, (xs__, P__) in full.items():
            for i in range(0, len(P__) - 4, 4):
                for a_, b_ in zip(pts, pts[1:]):
                    if seg_cross(a_, b_, P__[i], P__[i + 4]): xk.append((lname, xs__[i]))
        coarse = [(a_, b_) for a_, b_, kind_, _ in M.ln.get("coarse", []) if kind_ == "高架"]
        bad = [(l_, k__) for l_, k__ in xk if not (l_ == "本線" and any(a_ <= k__ <= b_ for a_, b_ in coarse))]
        checks.append((not bad and k_ is not None, "地図", f"{nm}が{sm['join']}から分かれて海へそそぎ、犬電とは高架の下で交わる（" + "・".join(f"{l_} {k__:.2f}km" for l_, k__ in xk) + "）" + (f"（高架でない所：{bad}）" if bad else "") + ("" if k_ is not None else "（海に届かない）")))
        add_river_pts(pts, nm); drawn[nm] = pts
        F["rivers"].append((nm, sm["width"] / 1000, pts))
        F["labels"].append((nm, "river", pts[len(pts) // 2]))

    # ---- JR線（仮）。在来線も新幹線も、新犬村で犬電と直角に交わる（2026-11-29 本人「新犬村で縦に交差」）
    segkm = []          # 犬電の線の短い区切り（線・キロ程つき）。JR がどこで交わるかを見る
    for lname, (xs, P) in full.items():
        for q in range(0, len(P) - 4, 4): segkm.append((P[q], P[q + 4], lname, xs[q]))
    def jr_cross(pts):
        bad = []; ok_n = 0
        for a_, b_ in zip(pts, pts[1:]):
            for r, s2, lname, km in segkm:
                if max(a_[0], b_[0]) < min(r[0], s2[0]) or min(a_[0], b_[0]) > max(r[0], s2[0]): continue
                if max(a_[1], b_[1]) < min(r[1], s2[1]) or min(a_[1], b_[1]) > max(r[1], s2[1]): continue
                if seg_cross(a_, b_, r, s2):
                    if LN[lname].structure(km) in ("高架", "トンネル", "地下"): ok_n += 1
                    else: bad.append((lname, round(km, 2)))
        return bad, ok_n
    def rot(v, deg):        # 右回りに deg 度
        a_ = math.radians(deg); return (v[0] * math.cos(a_) + v[1] * math.sin(a_), -v[0] * math.sin(a_) + v[1] * math.cos(a_))
    def run(p0, h0, target, straight=3.0, maxlen=80.0, wob=0.0, avoid=None, detour=-70.0):
        """p0 から h0 の向きに straight km まっすぐ進み、その先は target の向きへ半径約2.3kmで曲がる。海か図の端で止める"""
        pts = [p0]; h = unit(h0); sacc = 0.0
        while sacc < maxlen:
            if sacc >= straight:
                tg_ = target
                if avoid:       # 進む先 1〜3km に避ける丸（山）があれば、detour 度（負＝左回り。西向きなら南）へ曲げて回り込む
                    if any(any((pts[-1][0] + h[0] * L_ - cx) ** 2 + (pts[-1][1] + h[1] * L_ - cy) ** 2 < rr * rr for cx, cy, rr in avoid) for L_ in (1.0, 2.0, 3.0)):
                        tg_ = rot(target, detour)
                ang = math.atan2(h[1], h[0]); wa = math.atan2(tg_[1], tg_[0]) + math.radians(wob) * math.sin(sacc / 7.0 + 0.6)   # wob：向きをゆるやかに左右へ振る（定規で引いたようにしない）
                dl = (wa - ang + math.pi) % (2 * math.pi) - math.pi
                ang += max(-math.radians(2.5), min(math.radians(2.5), dl)); h = (math.cos(ang), math.sin(ang))
            q = (pts[-1][0] + 0.1 * h[0], pts[-1][1] + 0.1 * h[1]); pts.append(q); sacc += 0.1
            if seaside(q) or not (box[0] < q[0] < box[1] and box[2] < q[1] < box[3]): break
        return pts
    def along(p0, ctrl):
        """p0 から ctrl（平面図の東・北 km）の点を通る線：Chaikin でなめらかにして、0.1km ごとの点にする（駅は始まりからの距離で置くので）"""
        P_ = [p0] + [tuple(q) for q in ctrl]
        for _ in range(4):
            Q_ = [P_[0]]
            for a_, b_ in zip(P_, P_[1:]): Q_ += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            P_ = Q_ + [P_[-1]]
        out = [P_[0]]; acc = 0.0
        for a_, b_ in zip(P_, P_[1:]):
            L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1]); t_ = 0.0
            while acc + (L_ - t_) >= 0.1 - 1e-9:
                t_ += 0.1 - acc; acc = 0.0; f_ = t_ / L_; out.append((a_[0] + (b_[0] - a_[0]) * f_, a_[1] + (b_[1] - a_[1]) * f_))
            acc += L_ - t_
        return out
    F["jr"] = []; F["yard"] = []; jrst = {}      # jrst：JR の駅名 → (位置, その先の線の向き)
    for jr in sorted(cfg.get("jr", []), key=lambda j: j["kind"] == "branch"):
        if jr["kind"] == "branch":
            # 支線：本線の JR の駅から分かれて toward の向きへ（2026-11-29 本人「蓮川駅から内陸方面へ分岐してそのまま西側へ」）
            p0, h0 = jrst[jr["from_station"]]
            if "path" in jr:
                # 通る所を点で決める支線（2026-12-02 本人「JR在来線の北側について、新犬村で分岐して海側を走る路線を作ってください」）
                pts = along(p0, jr["path"]); bad, okn = jr_cross(pts)
                wet = sum(1 for q in pts if seaside(q))
                checks.append((not bad and not wet, "地図", f"{jr['name']}が犬電と平面で交わらず、海にかからない（{jr['from_station']}から{len(pts) * 0.1:.0f}km、立体交差 {okn}か所" + ("" if not bad else f"、平面で交わる所 {bad[:3]}") + (f"、海の中の点 {wet}" if wet else "") + "）"))
                F["jr"].append((jr["name"], "jr", pts))
                F["labels"].append((jr["name"], "jr", pts[min(len(pts) - 1, 120)]))
                for dkm, nm_, *fl in jr.get("stops", []):
                    i = int(round(dkm / 0.1))
                    if i < len(pts) - 3 and not seaside(pts[i]): F["jrstn"].append((nm_, pts[i], False))
                continue
            tw = unit(tuple(jr["toward"])); best = None
            # 山地を避ける（2026-11-29 本人「奥雲山地を南に迂回するように」）：山の丸（裾野まで）に 0.4km の余白を足したもの
            avoid = []
            if jr.get("avoid_mountains"):
                for tier in core:
                    for poly in tier:
                        cx = sum(q[0] for q in poly) / len(poly); cy = sum(q[1] for q in poly) / len(poly)
                        avoid.append((cx, cy, max(math.hypot(q[0] - cx, q[1] - cy) for q in poly) + 0.4))
            def in_mtn(pts):
                return sum(1 for q in pts[::5] if any((q[0] - cx) ** 2 + (q[1] - cy) ** 2 < (rr - 0.4) ** 2 for cx, cy, rr in avoid))
            for dev in (0, -15, 15, -30, 30, -45, 45):
                tg = rot(tw, dev)
                pts = run(p0, h0, tg, straight=0.4, maxlen=140.0, wob=12.0, avoid=avoid, detour=jr.get("detour", -70.0))
                bad, okn = jr_cross(pts); bad = bad + [("山地", 0)] * in_mtn(pts)
                if best is None or len(bad) < len(best[1]): best = (pts, bad, okn, dev)
                if not bad: break
            pts, bad, okn, dev = best
            nm_in = in_mtn(pts) if avoid else 0
            bad = [x for x in bad if x[0] != "山地"]
            checks.append((not bad, "地図", f"{jr['name']}が犬電と平面で交わらない（{jr['from_station']}から西へ{len(pts) * 0.1:.0f}km、立体交差 {okn}か所" + ("" if not bad else f"、平面で交わる所 {bad[:3]}") + "）"))
            if avoid: checks.append((nm_in == 0, "地図", f"{jr['name']}が奥雲山地の芯（前の丸い山。経路を決めるのに使う）を避けて南に回る" + ("" if nm_in == 0 else f"（山の中の点 {nm_in}）")))
            F["jr"].append((jr["name"], "jr", pts))
            F["labels"].append((jr["name"], "jr", pts[min(len(pts) - 1, 160)]))
            for dkm, nm_, *fl in jr.get("stops", []):
                i = int(round(dkm / 0.1))
                if i < len(pts) - 3 and not seaside(pts[i]): F["jrstn"].append((nm_, pts[i], False))
            continue
        c = jr["cross"]; Lp = lines[c["line"]]; p, t = Lp.at(c["at"])
        v = rot(t, c["angle"]); bend0 = jr.get("bend", 0)
        best = None
        for bend in ([bend0, -bend0, bend0 * 0.5, -bend0 * 0.5, bend0 * 1.6, -bend0 * 1.6, 0] if jr["kind"] == "jr" else [bend0]):
            f1 = along(p, jr["path_fwd"]) if "path_fwd" in jr else run(p, v, rot(v, bend))   # path_fwd＝北側の通る所を点で決める（2026-12-02 本人「在来線は今よりも山手側を通るように」）
            vb = (-v[0], -v[1]); f0 = run(p, vb, rot(vb, bend))
            pts = f0[::-1] + f1[1:]
            bad, okn = jr_cross(pts)
            if best is None or len(bad) < len(best[1]): best = (pts, bad, okn, f0, f1)
            if not bad: break
        pts, bad, okn, f0, f1 = best
        if jr["kind"] == "jr":
            checks.append((not bad, "地図", f"{jr['name']}が犬電と交わるのは、犬電が高架・トンネル・地下の所だけ（立体交差 {okn}か所。新犬村で直角に交わる" + ("" if not bad else f"。平面で交わる所 {len(bad)}か所 {bad[:3]}") + "）"))
        else:
            checks.append((True, "地図", f"{jr['name']}は全線高架として、犬電と立体交差する（{okn + len(bad)}か所。新犬村で直角に交わる）"))
        F["jr"].append((jr["name"], jr["kind"], pts))
        F["labels"].append((jr["name"], "jr", f1[min(len(f1) - 1, 70)]))
        if jr.get("station"):
            F["jrstn"].append((jr["station"], p, True))
            jrst[jr["station"]] = (p, unit((f1[1][0] - f1[0][0], f1[1][1] - f1[0][1])))   # 交わる所の駅からも支線を出せるように   # 駅名に「駅」を付けない（2026-12-01 本人「駅名の表示に「駅」がつかないように」）
        for key, path_ in (("stops_fwd", f1), ("stops_back", f0)):
            for dkm, nm_, *fl in jr.get(key, []):
                i = int(round(dkm / 0.1))
                if i < len(path_) - 3 and not seaside(path_[i]):
                    jn = "junction" in fl
                    F["jrstn"].append((nm_, path_[i], jn))       # 「駅」は付けない（2026-12-01）
                    jrst[nm_] = (path_[i], unit((path_[i + 1][0] - path_[i][0], path_[i + 1][1] - path_[i][1])))
        if "yard" in jr:
            y = jr["yard"]; sg = 1 if y["side"] == "R" else -1; nr = right(v)
            A_, B_ = [], []
            for i in range(int(y["from"] / 0.1), int(y["to"] / 0.1) + 1):
                q = f1[min(i, len(f1) - 1)]; q2 = f1[min(i + 1, len(f1) - 1)]; tt = unit((q2[0] - q[0], q2[1] - q[1])); nn = right(tt)
                A_.append((q[0] + nn[0] * sg * y["offset"], q[1] + nn[1] * sg * y["offset"]))
                B_.append((q[0] + nn[0] * sg * (y["offset"] + y["width"]), q[1] + nn[1] * sg * (y["offset"] + y["width"])))
            poly = A_ + B_[::-1]; F["yard"].append(poly)
            wet = [q for q in poly if seaside(q)]
            near_track = min(near(q, 0.3) for q in poly)
            checks.append((not wet and near_track > 0.05, "地図", f"{y['name']}の構内が犬電の線路にも海にもかからない（犬電までいちばん近い所 {near_track * 1000:.0f}m）"))
            cx = sum(q[0] for q in poly) / len(poly); cy = sum(q[1] for q in poly) / len(poly)
            F["labels"].append((y["name"], "spot", (cx + nr[0] * sg * 0.45, cy + nr[1] * sg * 0.45)))

    # ---- 地形の谷・等高線（土台の高さは川の前に作った。ここでは川・JR・高速道路・線路の所を谷にして、等高線を引く）
    # 谷：通る所の折れ線を 0.1km ごとの点にして、まわりの方眼にいちばん近い点までの距離と谷底の高さを記録する
    def stamp_line(P, floor_of, R_):
        """戻り：{(i,j): (距離, 谷底の高さ)}"""
        out = {}
        Q = []
        for a_, b_ in zip(P, P[1:]):
            L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1]); n_ = max(1, int(L_ / 0.1))
            for k_ in range(n_): Q.append(((a_[0] + (b_[0] - a_[0]) * k_ / n_, a_[1] + (b_[1] - a_[1]) * k_ / n_), len(Q)))
        Q.append((P[-1], len(Q)))
        for q, idx in Q:
            fl = floor_of(q, idx)
            i0 = max(0, int((q[0] - R_ - box[0]) / TCELL)); i1 = min(tnx - 1, int((q[0] + R_ - box[0]) / TCELL) + 1)
            j0 = max(0, int((q[1] - R_ - box[2]) / TCELL)); j1 = min(tny - 1, int((q[1] + R_ - box[2]) / TCELL) + 1)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    dd = math.hypot(tx_(i) - q[0], ty_(j) - q[1])
                    if dd <= R_ and dd < out.get((i, j), (9e9,))[0]: out[(i, j)] = (dd, fl)
        return out
    def lower(st, flat, width, und=0.0, spur=0.0):
        """谷底まで下げる。谷の幅は場所ごとに揺らす（谷の壁が定規で引いたようにならないように）。
        und＞0 のとき、通る所から離れた谷底に高さ und m ほどの起伏を残す（谷の中が平らすぎないように。通る所の高さは変えない）"""
        for (i, j), (dd, fl) in st.items():
            x, y = tx_(i), ty_(j)
            if und: fl = fl + und * (0.25 + 0.75 * vnoise(x / 1.7, y / 1.7, 121)) * sstep((dd - 0.12) / 0.9)
            if spur: fl = fl + spur * sstep((vnoise(x / 2.2, y / 2.2, 141) - 0.52) / 0.22)   # 谷を横切る支尾根（通る所にも残す。JR はトンネルで抜ける）
            if hg[i][j] <= fl: continue
            f_ = flat * (0.6 + 1.4 * vnoise(x / 2.2, y / 2.2, 81)); w_ = width * (0.55 + 0.9 * vnoise(x / 3.1 + 2.7, y / 3.1, 83))
            hg[i][j] = fl + (hg[i][j] - fl) * sstep((dd - f_) / w_)
    vcfg = tcfg.get("valley", {})
    def floor_env(q, i_, off=None):    # 谷底：平地の高さ＋山の包みの高さの何割か（山の奥ほど高い谷）
        ii = min(tnx - 1, max(0, int(round((q[0] - box[0]) / TCELL)))); jj = min(tny - 1, max(0, int(round((q[1] - box[2]) / TCELL))))
        return trend(q) + (vcfg.get("floor0", 5.0) if off is None else off) + vcfg.get("floor_f", 0.2) * env[ii][jj]
    for nm, kind, pts in F["jr"]:
        lower(stamp_line(pts, floor_env, 3.2), 0.2, vcfg.get("corridor_w", 1.6), vcfg.get("corridor_und", 0.0),
              tcfg.get("spur", 0.0) * (1 if nm in tcfg.get("tunnel_lines", []) else 0))
    for rd in cfg.get("road", []):
        if rd.get("kind", "expressway") != "expressway": continue     # 一般道路は地形に沿うので谷を彫らない（2026-12-01）
        P_ = [tuple(q) for q in rd["path"]]
        if len(P_) >= 2: lower(stamp_line(P_, floor_env, 3.2), 0.2, vcfg.get("corridor_w", 1.6), vcfg.get("corridor_und", 0.0))
    # 犬電の線路：谷底＝線路の地面の高さ（上の山が低くても、線路の所は地面の高さに合わせる）
    rail_st = {}                    # 線路のまわりの方眼：(線路までの距離, 線路の地面の高さ)
    for lname in ("本線", "蓮木線"):
        xs__, P__ = full[lname]; G = LN[lname].ground
        stp_ = max(1, int(round(0.1 / max(1e-6, (xs__[1] - xs__[0])))))
        Pk = P__[::stp_]; Xk = xs__[::stp_]
        # stamp_line の点の番号から km を引けるように、点ごとの km を作る（stamp_line と同じ刻み）
        Qk = []
        for (a_, b_), (ka, kb) in zip(zip(Pk, Pk[1:]), zip(Xk, Xk[1:])):
            L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1]); n_ = max(1, int(L_ / 0.1))
            for k_ in range(n_): Qk.append(ka + (kb - ka) * k_ / n_)
        Qk.append(Xk[-1])
        st = stamp_line(Pk, lambda q, idx: ginterp(G, Qk[min(idx, len(Qk) - 1)]), 1.8)
        flat = cfg.get("valley", 0.35)
        for k_, v_ in st.items():
            if v_[0] < rail_st.get(k_, (9e9,))[0]: rail_st[k_] = v_
        for (i, j), (dd, fl) in st.items():
            w_ = sstep((dd - flat) / vcfg.get("rail_w", 1.2))
            if hg[i][j] > fl or dd < flat: hg[i][j] = fl + (hg[i][j] - fl) * w_
    # 川：線路の所を合わせたあとで削る（線路の地面に合わせ直したときに、川の所がトンネルの上の尾根の高さに戻らないように。
    # 2026-11-30 本人「例えばこういうところ、不自然」＝奥雲川がトンネルの上の尾根を横切っていた）。
    # 川底は、平地の高さ−4m（山の中は山の包みの分を足す）と、近くの線路の地面−8m の低い方。上流から下流へ下がり続けるようにする
    rs_ = [(q, h_) for q, h_ in smp if h_ > 0]
    for nm, wkm, pts in F["rivers"]:
        fl_ = []
        for idx, q in enumerate(pts + [pts[-1]]):
            f0 = floor_env(q, idx, -4.0)
            ci, cj = int(round((q[0] - box[0]) / TCELL)), int(round((q[1] - box[2]) / TCELL))
            if 0 <= ci < tnx and 0 <= cj < tny and F.get("hydro_ws") and F["hydro_ws"][ci][cj] is not None: f0 = min(f0, F["hydro_ws"][ci][cj] - 3.0)   # 水面より少し下
            for r_, hr in rs_:
                if abs(r_[0] - q[0]) < 1.0 and abs(r_[1] - q[1]) < 1.0 and math.hypot(r_[0] - q[0], r_[1] - q[1]) < 1.0: f0 = min(f0, hr - 8.0)
            fl_.append(f0 if not fl_ else min(f0, fl_[-1]))
        lower(stamp_line(pts, lambda q, i_: fl_[min(i_, len(fl_) - 1)], 1.6), wkm / 2 + 0.05, vcfg.get("river_w", 1.1) * max(0.35, min(1.0, wkm / 0.15)))   # 細い支流は細い谷
    brq = [p_ for lname in ("本線", "蓮木線") for a, b, kind, _ in LN[lname].works if kind == "橋梁"
           for x_, p_ in zip(*full[lname]) if a - 0.05 <= x_ <= b + 0.05]
    # JR のトンネル（2026-11-30 本人「JR蓮川線にもトンネルを作って」）：tunnel_lines の線は、線路の高さ（縦断）を地形から決め、
    # 山が線路より tun_h m 以上高い所をトンネルにする。線路の高さ＝地形の下側をなぞり、勾配を grade（‰）までにした線（地形より上には出ない）。
    # トンネルの区間は谷を削らず山を残し、ほかの区間は線路の高さまで谷を削る。道路・川を削ったあとの地形で決める（あとから削られてトンネルの上が低くならないように）
    tl = tcfg.get("tunnel_lines", []); gr_ = tcfg.get("grade", 25.0) / 1000.0; th_ = tcfg.get("tun_h", 30.0)
    for nm, kind, pts in F["jr"]:
        if nm not in tl: continue
        ds_ = [0.0] + [math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(pts, pts[1:])]
        hb_ = [bh(q) for q in pts]
        # 線路の高さ：地形を前後 1km（約2km の幅）でならし、勾配を grade までに抑える（尾根はトンネル、谷は築堤・橋で越える）
        cs = [0.0]
        for d__ in ds_[1:]: cs.append(cs[-1] + d__)
        rr = []; j0 = j1 = 0
        for i in range(len(pts)):
            while cs[i] - cs[j0] > 1.0: j0 += 1
            while j1 + 1 < len(pts) and cs[j1 + 1] - cs[i] <= 1.0: j1 += 1
            w_ = sorted(hb_[j0:j1 + 1]); w_ = w_[:max(1, int(len(w_) * 0.35))]; rr.append(sum(w_) / len(w_))   # 低い方の 35%（谷を選んで通る）
        for _ in range(3):
            for i in range(1, len(rr)): rr[i] = max(min(rr[i], rr[i - 1] + gr_ * ds_[i] * 1000.0), rr[i - 1] - gr_ * ds_[i] * 1000.0)
            for i in range(len(rr) - 2, -1, -1): rr[i] = max(min(rr[i], rr[i + 1] + gr_ * ds_[i + 1] * 1000.0), rr[i + 1] - gr_ * ds_[i + 1] * 1000.0)
        jst_ = [p_ for _, p_, _ in F["jrstn"]]
        tun_ = [hb_[i] - rr[i] > th_ and min((math.hypot(pts[i][0] - q[0], pts[i][1] - q[1]) for q in jst_), default=9) > 0.4 for i in range(len(pts))]   # 駅のまわり 0.4km はトンネルにしない
        # 短い切れ目（0.3km 未満）はつなぎ、短いトンネル（0.2km 未満）は切通しにする
        def runs_(flags, val):
            out, i = [], 0
            while i < len(flags):
                if flags[i] == val:
                    j = i
                    while j + 1 < len(flags) and flags[j + 1] == val: j += 1
                    out.append((i, j)); i = j + 1
                else: i += 1
            return out
        for i0, i1 in runs_(tun_, False):     # トンネルのあいだの短い切れ目（0.1km 未満）だけつなぐ
            if 0 < i0 and i1 < len(tun_) - 1 and sum(ds_[i0:i1 + 2]) < 0.1:
                for k_ in range(i0, i1 + 1): tun_[k_] = True
        for i0, i1 in runs_(tun_, True):
            if sum(ds_[i0 + 1:i1 + 1]) < 0.2:
                for k_ in range(i0, i1 + 1): tun_[k_] = False
        jr_prof[nm] = (pts, rr, tun_, hb_)
        for i0, i1 in runs_(tun_, True): F["jr_tunnel"].append((nm, pts[max(0, i0 - 1):i1 + 2]))
        for i0, i1 in runs_(tun_, False):       # トンネルでない所は線路の高さまで谷を削る
            seg = pts[i0:i1 + 1]
            if len(seg) >= 2: lower(stamp_line(seg, lambda q, i_, o=i0: rr[min(o + i_, i1)], 1.0), 0.06, 0.45)   # 切通し・谷の斜面（狭く）
    for (i, j), (dd, fl) in rail_st.items():     # 線路のすぐ脇（0.12km）は線路の地面の高さに戻し、0.32km までで川の谷へなめらかにつなぐ（橋梁のまわりは川の谷のまま）
        if dd < 0.32 and hg[i][j] < fl:
            x, y = tx_(i), ty_(j)
            db = min((math.hypot(x - q[0], y - q[1]) for q in brq[::2] if abs(x - q[0]) < 0.5 and abs(y - q[1]) < 0.5), default=9.0)
            w_ = (1 - sstep((dd - 0.12) / 0.2)) * sstep((db - 0.1) / 0.3); hg[i][j] = hg[i][j] + (fl - hg[i][j]) * w_
    for i in range(tnx):            # 海の上は0
        for j in range(tny):
            if seaside((tx_(i), ty_(j))): hg[i][j] = 0.0
    def hgt(p):
        """標高（m）。方眼の点から双線形で補う"""
        fx = (p[0] - box[0]) / TCELL; fy = (p[1] - box[2]) / TCELL
        i = max(0, min(tnx - 2, int(fx))); j = max(0, min(tny - 2, int(fy))); u, v = fx - i, fy - j
        return (hg[i][j] * (1 - u) * (1 - v) + hg[i + 1][j] * u * (1 - v) + hg[i][j + 1] * (1 - u) * v + hg[i + 1][j + 1] * u * v)
    # 等高線（マーチングスクエア。辺の上の点を線形に補い、つないで折れ線にし、少し丸める）
    cint = tcfg.get("contour", 20); cidx = tcfg.get("index", 100)
    hmax = max(max(col) for col in hg)
    cells = {}                       # 高さ lv の等高線が通る方眼（四隅の最小と最大のあいだに lv がある所）だけを並べておく
    for i in range(tnx - 1):
        for j in range(tny - 1):
            v_ = (hg[i][j], hg[i + 1][j], hg[i + 1][j + 1], hg[i][j + 1]); lo, hi = min(v_), max(v_)
            for k_ in range(int(lo // cint) + 1, int(hi // cint) + 1):
                if k_ * cint < hi and k_ > 0: cells.setdefault(k_ * cint, []).append((i, j))
    lv = cint
    while lv < hmax:
        segs_ = []
        for i, j in cells.get(lv, []):
            if True:
                v0, v1, v2, v3 = hg[i][j], hg[i + 1][j], hg[i + 1][j + 1], hg[i][j + 1]
                code = (v0 > lv) | ((v1 > lv) << 1) | ((v2 > lv) << 2) | ((v3 > lv) << 3)
                if code in (0, 15): continue
                E = {}
                def ed(k_):
                    if k_ in E: return E[k_]
                    (a_, va), (b_, vb) = [((i, j), v0), ((i + 1, j), v1), ((i + 1, j + 1), v2), ((i, j + 1), v3)][k_], [((i + 1, j), v1), ((i + 1, j + 1), v2), ((i, j + 1), v3), ((i, j), v0)][k_]
                    f_ = (lv - va) / (vb - va); E[k_] = (tx_(a_[0]) + (tx_(b_[0]) - tx_(a_[0])) * f_, ty_(a_[1]) + (ty_(b_[1]) - ty_(a_[1])) * f_)
                    key = tuple(sorted((a_, b_))); return E[k_], key
                pairs = {1: [(3, 0)], 2: [(0, 1)], 3: [(3, 1)], 4: [(1, 2)], 5: [(3, 0), (1, 2)] if (v0 + v1 + v2 + v3) / 4 <= lv else [(3, 2), (1, 0)],
                         6: [(0, 2)], 7: [(3, 2)], 8: [(2, 3)], 9: [(2, 0)], 10: [(0, 1), (2, 3)] if (v0 + v1 + v2 + v3) / 4 <= lv else [(0, 3), (2, 1)],
                         11: [(2, 1)], 12: [(1, 3)], 13: [(1, 0)], 14: [(0, 3)]}[code]
                for ka, kb in pairs:
                    (pa, kA), (pb, kB) = ed(ka), ed(kb); segs_.append((kA, kB, pa, pb))
        nbr = {}
        for kA, kB, pa, pb in segs_:
            nbr.setdefault(kA, []).append((kB, pa, pb)); nbr.setdefault(kB, []).append((kA, pb, pa))
        pos = {}
        for kA, kB, pa, pb in segs_: pos[kA] = pa; pos[kB] = pb
        used = set()
        def walk(k0):
            ch = [k0]
            while True:
                nx_ = [k for k, _, _ in nbr[ch[-1]] if (min(ch[-1], k), max(ch[-1], k)) not in used]
                if not nx_: break
                used.add((min(ch[-1], nx_[0]), max(ch[-1], nx_[0]))); ch.append(nx_[0])
                if ch[-1] == ch[0]: break
            return ch
        starts = [k for k, v in nbr.items() if len(v) == 1] + list(nbr.keys())
        for k0 in starts:
            while any((min(k0, k), max(k0, k)) not in used for k, _, _ in nbr[k0]):
                ch = walk(k0); P_ = [pos[k] for k in ch]
                if len(P_) < 4: continue
                L_ = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(P_, P_[1:]))
                if L_ < (0.5 if lv % cidx == 0 else 0.8): continue            # 小さい輪は描かない
                closed = ch[-1] == ch[0]
                for _ in range(2):                                            # 少し丸める
                    Q_ = [] if closed else [P_[0]]
                    for a_, b_ in zip(P_, P_[1:]): Q_ += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
                    P_ = Q_ + ([Q_[0]] if closed else [P_[-1]])
                F["contour"].append((lv, lv % cidx == 0, P_))
        lv += cint
    # 検査：トンネルの上は地面が線路より高い・線路の所の地面が設定の高さと合う・山地が南の端まで続く
    ok_t = []
    for name, lname, a, b, c, t, half, top in tun:
        k_ = (a + b) / 2; ok_t.append(hgt(c) - ginterp(LN[lname].rail, k_) >= 20.0)
    checks.append((all(ok_t), "地図", f"トンネル {len(tun)}本の上はどれも地面が線路より20m以上高い（尾根の下を抜ける）"))
    dev = []
    for lname in ("本線", "蓮木線"):
        xs__, P__ = full[lname]
        for k_ in range(0, len(xs__), 25):
            if any(a - 0.1 <= xs__[k_] <= b + 0.1 for a, b, kind, _ in LN[lname].works if kind == "トンネル"): continue
            if any(a - 0.3 <= xs__[k_] <= b + 0.3 for a, b, kind, _ in LN[lname].works if kind == "橋梁"): continue   # 橋梁の下は川の谷
            dev.append((abs(hgt(P__[k_]) - ginterp(LN[lname].ground, xs__[k_])), lname, round(xs__[k_], 2)))
    checks.append((max(dev)[0] < 15.0, "地図", f"等高線の地形が、線路の所（トンネル・橋梁の所のほか）で縦断図の地面の高さと合う（ずれ 最大 {max(dev)[0]:.0f}m・{max(dev)[1]} {max(dev)[2]}km）"))
    sm = [hgt((x_, box[2] + 0.6)) for x_ in [box[0] + 1 + k_ for k_ in range(int(abs(box[0]) * 0.5))]]
    checks.append((max(sm) > 600, "地図", f"西の山地（{tcfg.get('massif', [{}])[0].get('name', '')}）が南の端まで続く（南の端の標高 最大 {max(sm):.0f}m、山地の最高 {hmax:.0f}m）"))
    for nm, (pts, rr, tun_, hb_) in jr_prof.items():
        tl_ = [(sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(P_, P_[1:]))) for n_, P_ in F["jr_tunnel"] if n_ == nm]
        ov = [hgt(pts[i]) - rr[i] for i in range(len(pts)) if all(tun_[max(0, i - 4):i + 5])]    # 入口から 0.4km より奥
        dv = max((abs(hgt(pts[i]) - rr[i]) for i in range(len(pts)) if not tun_[i] and not seaside(pts[i])), default=0)
        sin_ = [n_ for n_, q, _ in F["jrstn"] for P_ in [P2 for m_, P2 in F["jr_tunnel"] if m_ == nm] if min(math.hypot(a_[0] - q[0], a_[1] - q[1]) for a_ in P_) < 0.3]
        checks.append((not sin_, "地図", f"{nm}の駅はトンネルの中にない" + (f"（{sin_}）" if sin_ else "")))
        checks.append((len(tl_) > 0 and min(ov, default=99) >= 15 and max(rr) < 600, "地図", f"{nm}は山の中をトンネル {len(tl_)}本（計 {sum(tl_):.1f}km、いちばん長い {max(tl_, default=0):.1f}km）で抜け、勾配は{gr_ * 1000:.0f}‰まで（線路のいちばん高い所 {max(rr):.0f}m）。トンネルの上の山は線路より {min(ov, default=0):.0f}m 以上高い"))
    for nm, kind, pts in F["jr"]:
        if nm in jr_prof or kind != "jr" or not any(p[0] < -38 for p in pts): continue
        pj = max(pts, key=hgt); hj = hgt(pj)
        checks.append((hj < 450, "地図", f"{nm}が奥雲山地の中を谷筋で抜ける（線路の所のいちばん高い所 {hj:.0f}m・{pj[0]:.1f}, {pj[1]:.1f}）"))
    nm_ = [hgt((x_, box[3] - 0.6)) for x_ in [-40.0 + k_ for k_ in range(41)]]
    checks.append((max(nm_) > 400, "地図", f"北にも山地がある（北の端の標高 最大 {max(nm_):.0f}m）"))
    F["hgt"] = hgt

    # ---- 市町村・区の境界（2026-11-29 本人「市町村境にリアリティを足して（外側ができてしまっても大丈夫）」）
    # 駅を種にして、土地を少しずつ広げる（地図の格子の上で、いちばん近い種の土地にする。通りやすさを場所で変える）。
    #   ・川は通りにくい（境界が川に沿う）。山の高い所も通りにくい（境界が尾根に沿う）。場所ごとに sin で通りやすさを揺らす（境界が曲がる）。
    #   ・どの市町村も駅から一定の道のり（R）までで、その先は名前のない外側の市町村（格子状に置いた種）になる。海は通れない。
    # できた格子の境目をつないで、角を丸めて（チャイキン法）描く。
    import heapq
    CELL = 0.12
    nx = int((box[1] - box[0]) / CELL) + 1; ny = int((box[3] - box[2]) / CELL) + 1
    cx_ = lambda i: box[0] + (i + 0.5) * CELL; cy_ = lambda j: box[2] + (j + 0.5) * CELL
    cost = [[1.0] * ny for _ in range(nx)]
    for i in range(nx):
        x = cx_(i); col = cost[i]
        for j in range(ny):
            y = cy_(j)
            col[j] = 1.0 + 0.32 * math.sin(x / 2.1 + 0.7) * math.sin(y / 1.7 + 1.9) + 0.18 * math.sin(x / 0.9 + y / 1.3)
            if seaside((x, y)): col[j] = None
    def stamp(c, r, add):
        i0 = max(0, int((c[0] - r - box[0]) / CELL)); i1 = min(nx - 1, int((c[0] + r - box[0]) / CELL) + 1)
        j0 = max(0, int((c[1] - r - box[2]) / CELL)); j1 = min(ny - 1, int((c[1] + r - box[2]) / CELL) + 1)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if cost[i][j] is not None and (cx_(i) - c[0]) ** 2 + (cy_(j) - c[1]) ** 2 <= r * r: cost[i][j] = max(cost[i][j], add)
    # 川と地形を境界に使う（2026-11-29 本人「市区町村境には川や地形を積極的に利用するように」）：
    # 川はほとんど越えられないほど通りにくくする（川があればまず川が境界になる）。山は高い段ほど通りにくい（境界が尾根・山の高い所を通る）
    for nm, wkm, pts in F["rivers"]:
        if nm.startswith("_"): continue                                  # 名前のない支流は境界にしない（区の形を変えないため）
        for q in pts[::2]: stamp(q, max(CELL * 0.8, wkm / 2 + 0.05), 40.0)
    # 尾根は通りにくい（境界が尾根に沿う。2026-11-30 本人「境には山の尾根なども活用するように」。前は標高 200m・450m・750m で一律に通りにくくしていた）
    # 尾根の強さ＝その所の標高 − まわり（半径約 0.7km）の平均の標高。高い山の中もいくらか通りにくい
    RB = 6; SI = [[0.0] * (tny + 1) for _ in range(tnx + 1)]
    for i in range(tnx):
        for j in range(tny): SI[i + 1][j + 1] = hg[i][j] + SI[i][j + 1] + SI[i + 1][j] - SI[i][j]
    def hmean(i, j):
        i0, i1 = max(0, i - RB), min(tnx, i + RB + 1); j0, j1 = max(0, j - RB), min(tny, j + RB + 1)
        return (SI[i1][j1] - SI[i0][j1] - SI[i1][j0] + SI[i0][j0]) / ((i1 - i0) * (j1 - j0))
    rk = cfg.get("muni_ridge", 8.0)
    for i in range(nx):
        for j in range(ny):
            if cost[i][j] is None: continue
            ti, tj = int(round((cx_(i) - box[0]) / TCELL)), int(round((cy_(j) - box[2]) / TCELL))
            if not (0 <= ti < tnx and 0 <= tj < tny): continue
            hh = hg[ti][tj]; rd_ = max(0.0, hh - hmean(ti, tj))
            add = 1.0 + min(6.0, rd_ / rk) + (0.6 if hh > 450 else 0.0)
            if add > 1.0: cost[i][j] = max(cost[i][j], cost[i][j] * add)
    labels_ = []; lab_of = {}; seeds = []
    RLIM = {"市": 7.0, "町": 6.0, "村": 7.5}
    # 郊外ほど市町村を大きくする（2026-11-30 本人「市町村の大きさが一定なのが気になります。郊外に向かうにつれて大きくなるように」）：
    # 都心（muni_center の駅）からの距離で、広がる道のりと、名前のない外側の市町村の間隔を大きくする
    mg = cfg.get("muni_grow", {}); cen = stp("本線", mg.get("center", "新犬村"))[0]
    def grow(p):
        dc = math.hypot(p[0] - cen[0], p[1] - cen[1])
        return min(mg.get("max", 2.6), 1.0 + max(0.0, dc - mg.get("from", 8.0)) / mg.get("per", 22.0))
    for st, mu in cfg.get("muni", {}).items():
        lname = "本線" if st in M.km else "蓮木線"; p, _ = stp(lname, st)
        if mu not in lab_of: lab_of[mu] = len(labels_); labels_.append(mu)
        seeds.append((p, lab_of[mu], RLIM.get(mu.partition("/")[0][-1], 6.0) * grow(p)))
    # 駅のない区の種（川の合流点・河口、または駅から離した所）
    rng = cfg.get("muni_range", {})
    seeds = [(p, lb, rng.get(labels_[lb].partition("/")[0], R)) for p, lb, R in seeds]
    rivers_ = {nm: pts for nm, _, pts in F["rivers"]}
    for wd in cfg.get("ward", []):
        if "xy" in wd: q = tuple(wd["xy"])                               # 起点を座標で置く（平面図の東・北 km）
        elif "jr_station" in wd:
            q = next(p_ for nm_, p_, _ in F["jrstn"] if nm_ == wd["jr_station"])
        elif "coast_t" in wd:
            tt = wd["coast_t"] * sR; q = (C0[0] + n[0] * tt + d[0] * (wig(tt) - wd["inland"]), C0[1] + n[1] * tt + d[1] * (wig(tt) - wd["inland"]))
        elif "river" in wd:
            P = rivers_[wd["river"]]
            if wd["where"] == "join": q = F.get("river_join", {}).get(wd["river"], P[-1])   # 1本につないだ川は、つないだ所
            else:                                            # 河口：海に入る手前
                k_ = next((i for i, q_ in enumerate(P) if seaside(q_)), len(P) - 1); q = P[max(0, k_ - 14)]
        else:
            lname = "本線" if wd["at"] in M.km else "蓮木線"; p, t = stp(lname, wd["at"]); nr = right(t)
            sg = 1 if wd["side"] == "R" else -1; q = (p[0] + nr[0] * sg * wd["dist"], p[1] + nr[1] * sg * wd["dist"])
        mu = f'{wd["city"]}/{wd["name"]}'
        if mu not in lab_of: lab_of[mu] = len(labels_); labels_.append(mu)
        seeds.append((q, lab_of[mu], wd.get("range", rng.get(wd["city"], 7.0))))
        checks.append((not seaside(q), "地図", f"{wd['city']}{wd['name']}の起点が陸の上にある（{q[0]:.1f}, {q[1]:.1f}）"))
        if not any(l_[0] == wd["name"] and k_ == "ward" for l_, k_ in [((nm__,), kd__) for nm__, kd__, _ in F["labels"]]):
            F["labels"].append((wd["name"], "ward", q))     # 同じ区の2つ目からの起点には名前を出さない
    stpts = [p for p, _, _ in seeds]
    # 名前のない外側の市町村：都心に近い所から順に、まわりの種から gap km 以上離れた所に置く（gap は郊外ほど大きい）
    k_out = 0; cand = []
    yy = box[2] + 2
    while yy < box[3]:
        xx = box[0] + 2 + (1.0 if int((yy - box[2]) / 2.0) % 2 else 0)
        while xx < box[1]:
            q = (xx + 0.6 * (vnoise(xx / 3.0, yy / 3.0, 131) - 0.5), yy + 0.6 * (vnoise(xx / 3.0, yy / 3.0, 137) - 0.5))
            if not seaside(q): cand.append(q)
            xx += 2.0
        yy += 2.0
    cand.sort(key=lambda q: math.hypot(q[0] - cen[0], q[1] - cen[1]))
    for q in cand:
        gap = mg.get("gap0", 7.0) * grow(q)
        if min(math.hypot(q[0] - s_[0], q[1] - s_[1]) for s_ in stpts) > gap:
            mu = f"他{k_out}"; lab_of[mu] = len(labels_); labels_.append(mu); seeds.append((q, lab_of[mu], 1e9)); stpts.append(q); k_out += 1
    lab = [[-1] * ny for _ in range(nx)]; dist = [[1e18] * ny for _ in range(nx)]
    hq = []
    for p, lb, R in seeds:
        i = int((p[0] - box[0]) / CELL); j = int((p[1] - box[2]) / CELL)
        if 0 <= i < nx and 0 <= j < ny and cost[i][j] is not None:
            heapq.heappush(hq, (0.0, 0.0, i, j, lb, R))
    nb = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)]
    while hq:
        dd, g, i, j, lb, R = heapq.heappop(hq)
        if dd >= dist[i][j]: continue
        dist[i][j] = dd; lab[i][j] = lb
        for di, dj, w in nb:
            a2, b2 = i + di, j + dj
            if 0 <= a2 < nx and 0 <= b2 < ny:
                cc = cost[a2][b2]
                if cc is None: continue
                g2 = g + w * CELL; step = w * CELL * cc * (5.0 if g2 > R else 1.0)
                if dd + step < dist[a2][b2]: heapq.heappush(hq, (dd + step, g2, a2, b2, lb, R))
    # 区の境界を線で決める所（2026-12-01 本人「湊区・南区の境界を赤線のあたりにしてください」）：north・south の2つの区の土地を、
    # path（西から東へ。平面図の東・北 km）の北と南で分け直す。path の東の端より東は、最後の区間の向きのまま延ばす（海まで）。path の西の端より西は変えない
    for wl in cfg.get("ward_line", []):
        # path の進む向きに左の土地を left（north）、右を right（south）の区にする（2026-12-01 本人「蓮川区・南区の区境を青線のように」で、折れ曲がる線も扱えるようにした）。
        # 線のいちばん近い区間で、その区間の範囲の中（区間の両端より先でない所）か線から 0.3km 以内の方眼だけを分け直す。extend＝東の端の先を海まで延ばす
        Pw = [tuple(q) for q in wl["path"]]
        if wl.get("extend", "north" in wl):
            (ax, ay), (bx, by) = Pw[-2], Pw[-1]; L_ = math.hypot(bx - ax, by - ay); Pw.append((bx + (bx - ax) / L_ * 30, by + (by - ay) / L_ * 30))
        lname_ = wl.get("left", wl.get("north")); rname_ = wl.get("right", wl.get("south"))
        ln_ = lab_of.get(f'{wl["city"]}/{lname_}'); ls_ = lab_of.get(f'{wl["city"]}/{rname_}')
        if ln_ is None or ls_ is None: continue
        moved = 0
        for i in range(nx):
            x = cx_(i)
            for j in range(ny):
                if lab[i][j] not in (ln_, ls_): continue
                y = cy_(j); best = None
                for (ax, ay), (bx, by) in zip(Pw, Pw[1:]):
                    dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy
                    t = ((x - ax) * dx + (y - ay) * dy) / L2; tc = max(0.0, min(1.0, t))
                    dd = math.hypot(x - ax - dx * tc, y - ay - dy * tc)
                    if best is None or dd < best[0]: best = (dd, t, dx * (y - ay) - dy * (x - ax))
                dd, t, cr = best
                if not (0.0 <= t <= 1.0 or dd < 0.3): continue
                nl = ln_ if cr > 0 else ls_
                if nl != lab[i][j]: lab[i][j] = nl; moved += 1
        checks.append((moved > 0, "地図", f"{lname_}と{rname_}の境界を決めた線のとおりにした（土地を移した方眼 {moved}）"))
    # 区域を多角形で決める市町村（2026-12-01 本人「このエリアに蓮川郡江原町を作ってください」）：polygon の中の土地を、その市町村にする
    for ma in cfg.get("muni_area", []):
        Pm = [tuple(q) for q in ma["polygon"]]
        mu = ma["name"]
        if mu not in lab_of: lab_of[mu] = len(labels_); labels_.append(mu)
        x0, x1 = min(q[0] for q in Pm), max(q[0] for q in Pm); y0, y1 = min(q[1] for q in Pm), max(q[1] for q in Pm)
        nmv = 0
        for i in range(nx):
            x = cx_(i)
            if not (x0 <= x <= x1): continue
            for j in range(ny):
                y = cy_(j)
                if y0 <= y <= y1 and lab[i][j] >= 0 and inside(Pm, (x, y)): lab[i][j] = lab_of[mu]; nmv += 1
        cxm = sum(q[0] for q in Pm) / len(Pm); cym = sum(q[1] for q in Pm) / len(Pm)
        if ma.get("county"): F["labels"].append((ma["county"], "county", (cxm + ma.get("county_dx", 0.0), cym + ma.get("county_dy", -2.6))))
        checks.append((nmv > 0, "地図", f"{ma.get('county', '')}{mu}の区域を決めた形のとおりにした（{nmv * CELL * CELL:.1f}km²）"))
    # 区域をつなぎ合わせて作る市町村（2026-12-01 本人「江原町や南区の下にある区域に中野駅周辺の場所を合わせ、赤柴市にしてください」）：
    # at（平面図の東・北 km）の点がある市町村をまるごとこの名前にし、take の市町村のうち path（西から東へ）の南の土地も入れる。path の両端の先は、端の区間の向きのまま延ばす
    for mm in cfg.get("muni_merge", []):
        mu = mm["name"]
        if mu not in lab_of: lab_of[mu] = len(labels_); labels_.append(mu)
        tgt = lab_of[mu]
        olds = {lab[int((q[0] - box[0]) / CELL)][int((q[1] - box[2]) / CELL)] for q in mm.get("at", [])} - {-1, tgt}
        n_all = 0
        for i in range(nx):
            for j in range(ny):
                if lab[i][j] in olds: lab[i][j] = tgt; n_all += 1
        n_take = 0
        for tk in mm.get("take", []):
            src_ = lab_of.get(tk["from"])
            if src_ is None: continue
            Pw = [tuple(q) for q in tk["path"]]
            (ax, ay), (bx, by) = Pw[0], Pw[1]; L_ = math.hypot(bx - ax, by - ay); Pw.insert(0, (ax - (bx - ax) / L_ * 30, ay - (by - ay) / L_ * 30))
            (ax, ay), (bx, by) = Pw[-2], Pw[-1]; L_ = math.hypot(bx - ax, by - ay); Pw.append((bx + (bx - ax) / L_ * 30, by + (by - ay) / L_ * 30))
            for i in range(nx):
                x = cx_(i)
                for j in range(ny):
                    if lab[i][j] != src_: continue
                    y = cy_(j); best = None
                    for (ax, ay), (bx, by) in zip(Pw, Pw[1:]):
                        dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy
                        tc = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
                        dd = math.hypot(x - ax - dx * tc, y - ay - dy * tc)
                        if best is None or dd < best[0]: best = (dd, dx * (y - ay) - dy * (x - ax))
                    if best[1] < 0: lab[i][j] = tgt; n_take += 1
        checks.append((n_all > 0 and (n_take > 0 or not mm.get("take")), "地図", f"{mu}を決めたとおりにつなぎ合わせた（{len(olds)}つの区域 {n_all * CELL * CELL:.1f}km²＋ほかの市町村から {n_take * CELL * CELL:.1f}km²）"))
    # 区の小さな飛び地（min_islet km² 未満で、区の起点を含まないもの）を、まわりでいちばん多く接している区に入れる
    # （線で区の境を分け直した所に細かい飛び地が残り、短い境界の切れ端に見えていた。2026-12-01 本人「いびつな線がのこっています」）
    seedcell = {(int((p[0] - box[0]) / CELL), int((p[1] - box[2]) / CELL)) for p, lb, R in seeds}
    min_is = cfg.get("min_islet", 1.5) / (CELL * CELL); fixed = 0
    seen_ = [[False] * ny for _ in range(nx)]
    for i0 in range(nx):
        for j0 in range(ny):
            if seen_[i0][j0] or lab[i0][j0] < 0: continue
            l0 = lab[i0][j0]; comp = [(i0, j0)]; seen_[i0][j0] = True; k = 0
            while k < len(comp):
                i, j = comp[k]; k += 1
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    a_, b_ = i + di, j + dj
                    if 0 <= a_ < nx and 0 <= b_ < ny and not seen_[a_][b_] and lab[a_][b_] == l0: seen_[a_][b_] = True; comp.append((a_, b_))
            if len(comp) >= min_is or any(c in seedcell for c in comp): continue
            cnt = {}
            cs_ = set(comp)
            for i, j in comp:
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    a_, b_ = i + di, j + dj
                    if 0 <= a_ < nx and 0 <= b_ < ny and (a_, b_) not in cs_ and lab[a_][b_] >= 0: cnt[lab[a_][b_]] = cnt.get(lab[a_][b_], 0) + 1
            if cnt:
                nl = max(cnt.items(), key=lambda kv: kv[1])[0]
                for i, j in comp: lab[i][j] = nl
                fixed += 1
    checks.append((True, "地図", f"市区町村・区の小さな飛び地（{cfg.get('min_islet', 1.5)}km² 未満）{fixed}か所を、まわりの市区町村・区に入れた"))
    # 市区町村の区域（多角形）：名前の位置を地図の見えている所に合わせて動かすため（2026-12-01 本人「市区町村・路線名・河川名が出る位置を
    # Google Map のように動的にできますか？」）。方眼の土地の縁を、反時計回りの辺でつないで輪にし、少し丸める
    def region_rings(cells):
        out_ = {}
        for i, j in cells:
            if (i, j - 1) not in cells: out_.setdefault((i, j), []).append((i + 1, j))
            if (i + 1, j) not in cells: out_.setdefault((i + 1, j), []).append((i + 1, j + 1))
            if (i, j + 1) not in cells: out_.setdefault((i + 1, j + 1), []).append((i, j + 1))
            if (i - 1, j) not in cells: out_.setdefault((i, j + 1), []).append((i, j))
        rings = []
        while out_:
            v0 = next(iter(out_)); ring = [v0]; v = v0
            while True:
                nx_ = out_[v].pop()
                if not out_[v]: del out_[v]
                v = nx_
                if v == v0: break
                ring.append(v)
                if v not in out_: break
            if len(ring) >= 8:
                P_ = [(box[0] + a_ * CELL, box[2] + b_ * CELL) for a_, b_ in ring]
                A2 = sum(P_[k][0] * P_[(k + 1) % len(P_)][1] - P_[(k + 1) % len(P_)][0] * P_[k][1] for k in range(len(P_))) / 2
                if A2 > 0.4:                                                         # 外側の輪（反時計回り）で 0.4km² 以上
                    for _ in range(2):
                        Q_ = []
                        for k in range(len(P_)):
                            a_, b_ = P_[k], P_[(k + 1) % len(P_)]
                            Q_ += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
                        P_ = Q_
                    rings.append(P_)
        return rings
    F["areas"] = []
    groups = {}
    for i in range(nx):
        for j in range(ny):
            l_ = lab[i][j]
            if l_ < 0: continue
            nm_ = labels_[l_]
            if nm_.startswith("他"): continue
            city_, _, ward_ = nm_.partition("/")
            groups.setdefault((city_, "city" if city_.endswith("市") else "town"), set()).add((i, j))
            if ward_: groups.setdefault((ward_, "ward"), set()).add((i, j))
    for (nm_, lv_), cells in groups.items():
        rs_ = region_rings(cells)
        if rs_: F["areas"].append((nm_, lv_, rs_))
    def kind_of(la, lb):
        if la < 0 or lb < 0 or la == lb: return None
        A, B = labels_[la], labels_[lb]
        ca, _, wa = A.partition("/"); cb, _, wb = B.partition("/")
        if ca != cb: return "city"
        return "ward" if wa != wb else None
    edges = {"city": {}, "ward": {}}
    def add_edge(kd, p1, p2):
        E = edges[kd]; E.setdefault(p1, []).append(p2); E.setdefault(p2, []).append(p1)
    for i in range(nx):
        for j in range(ny):
            la = lab[i][j]
            if i + 1 < nx:
                kd = kind_of(la, lab[i + 1][j])
                if kd: add_edge(kd, (i + 1, j), (i + 1, j + 1))
            if j + 1 < ny:
                kd = kind_of(la, lab[i][j + 1])
                if kd: add_edge(kd, (i, j + 1), (i + 1, j + 1))
    def chains(E):
        used = set(); out = []
        def key(a, b): return (a, b) if a <= b else (b, a)
        starts = [v for v, ns in E.items() if len(ns) != 2] + list(E.keys())
        for v0 in starts:
            for v1 in E[v0]:
                if key(v0, v1) in used: continue
                ch = [v0, v1]; used.add(key(v0, v1))
                while len(E[ch[-1]]) == 2:
                    nxt = [w for w in E[ch[-1]] if key(ch[-1], w) not in used]
                    if not nxt: break
                    used.add(key(ch[-1], nxt[0])); ch.append(nxt[0])
                out.append(ch)
        return out
    def chaikin(P, it=3):
        for _ in range(it):
            if len(P) < 3: break
            Q = [P[0]]
            for a_, b_ in zip(P, P[1:]):
                Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            Q.append(P[-1]); P = Q
        return P
    bnd = {"city": [], "ward": []}
    for kd in ("city", "ward"):
        for ch in chains(edges[kd]):
            P = [(box[0] + i * CELL, box[2] + j * CELL) for i, j in ch]
            P = chaikin(P)
            bnd[kd].append(P[::2] + ([P[-1]] if len(P) % 2 == 0 else []))
    F["boundary"] = bnd
    F["_lab"] = (lab, labels_, box, CELL, [(p, labels_[lb]) for p, lb, R in seeds])   # 区の形を確かめる用（ページには出さない）
    nm_in = sum(1 for i in range(nx) for j in range(ny) if lab[i][j] >= 0 and not labels_[lab[i][j]].startswith("他"))
    bad_s = [(labels_[lb], round(p[0], 2), round(p[1], 2)) for p, lb, R in seeds if not labels_[lb].startswith("他") and lab[int((p[0] - box[0]) / CELL)][int((p[1] - box[2]) / CELL)] != lb]
    checks.append((not bad_s, "地図", f"どの駅も自分の所在地の市町村・区の中にある（市町村の土地 {nm_in * CELL * CELL:.0f}km²、外側の市町村 {k_out}）" + (f"（外れる起点：{bad_s}）" if bad_s else "")))

    # ---- 沿岸部：港・埋め立て地・島（2026-11-29 本人「沿岸部に港や埋め立て地・島を作って」）。海岸線に沿った位置 t は北を＋
    coastpt = lambda t, off=0.0: (C0[0] + n[0] * t * sR + d[0] * (wig(t * sR) + off), C0[1] + n[1] * t * sR + d[1] * (wig(t * sR) + off))
    def straight(t, D): return (C0[0] + n[0] * t * sR + d[0] * D, C0[1] + n[1] * t * sR + d[1] * D)
    mouths = []
    for nm_, _, P in F["rivers"]:
        if nm_.startswith("_"): continue                                 # 名前のない支流は港に流れ込んでもよい
        k_ = next((i for i, q in enumerate(P) if seaside(q)), None)
        if k_ is not None:
            q = P[k_]; mouths.append((nm_, ((q[0] - C0[0]) * n[0] + (q[1] - C0[1]) * n[1]) * sR, q))
    rcen = {}
    for cf in cfg.get("coast", []):
        if cf["kind"] in ("reclaim", "port"):
            ts = [cf["t0"] + (cf["t1"] - cf["t0"]) * i / 40 for i in range(41)]
            D0 = max(wig(t * sR) for t in ts) + 0.02
            if cf["kind"] == "reclaim":
                # 形（2026-11-29 本人「埋め立て地の形を自然に」。前は海岸に沿った帯で、沖の辺が1本のまっすぐな線・両端が直角）：
                #  いくつかの区画（ブロック）に分け、区画ごとに沖へ出る深さを変える。区画の境は角を落とした段差か、細い水路（船だまり）にする。
                #  両端は斜めに海岸へ寄せる。どれも岸壁なので辺はまっすぐ。乱れは名前から決める（毎回同じ形）
                rg = random.Random(sum(ord(ch) * (i + 1) for i, ch in enumerate(cf["name"])))
                t0_, t1_, dep = cf["t0"], cf["t1"], cf["depth"]
                k = cf.get("blocks", max(2, round((t1_ - t0_) / 1.1)))
                wts = [rg.uniform(0.7, 1.3) for _ in range(k)]; cum = [0.0]
                for w_ in wts: cum.append(cum[-1] + w_)
                cuts = [t0_ + (t1_ - t0_) * c_ / cum[-1] for c_ in cum]
                deps = [dep * rg.uniform(0.62, 0.95) for _ in range(k)]; deps[k // 2] = dep     # 真ん中の区画がいちばん沖へ出る（駅などを置く所）
                ch = 0.06                                     # 角の落とし
                out = [(t0_ + min(0.45 * dep, 0.4 * (cuts[1] - cuts[0])), deps[0] - ch), (t0_ + min(0.45 * dep, 0.4 * (cuts[1] - cuts[0])) + ch, deps[0])]   # 北の端（t の小さい側）は斜め
                for i in range(1, k):
                    c_ = cuts[i]
                    if rg.random() < 0.5:                     # 水路（幅100m、陸から250mの所まで）
                        w_ = 0.05
                        out += [(c_ - w_, deps[i - 1]), (c_ - w_, 0.25), (c_ + w_, 0.25), (c_ + w_, deps[i])]
                    else:                                     # 角を落とした段差
                        if deps[i] > deps[i - 1]: out += [(c_ - ch, deps[i - 1]), (c_, deps[i - 1] + ch), (c_, deps[i] - ch), (c_ + ch, deps[i])]
                        else: out += [(c_ - ch, deps[i - 1]), (c_, deps[i - 1] - ch), (c_, deps[i] + ch), (c_ + ch, deps[i])]
                tap = min(0.45 * dep, 0.4 * (cuts[-1] - cuts[-2]))
                out += [(t1_ - tap - ch, deps[-1]), (t1_ - tap, deps[-1] - ch)]      # 南の端も斜め
                poly = [coastpt(t, -0.05) for t in ts] + [straight(t_, D0 + d_) for t_, d_ in out[::-1]]
                F["coastfill"].append(poly); F.setdefault("coastfill_name", []).append(cf["name"])
                old_ = straight((t0_ + t1_) / 2, max(wig(t * sR) for t in ts[::2]) + dep * 0.5)   # 前の形の真ん中（地下鉄の目印）。新しい形でも陸ならそのまま、水路などにかかれば真ん中の区画の真ん中
                rcen[cf["name"]] = old_ if inside(poly, old_) else straight((cuts[k // 2] + cuts[k // 2 + 1]) / 2, D0 + dep * 0.5)
            else:
                # 形（2026-11-29 本人「港の形もリアルに」。前は同じ幅・同じ長さの埠頭が等しい間隔で並ぶくし形と、左右対称の防波堤2本）：
                #  ・岸壁（臨港地区）の帯は幅150m。南の端に、幅の広いコンテナ埠頭（いちばん沖まで出る）
                #  ・ほかの突堤は幅・長さ・間隔を少しずつ変え、先の角を落とす。1本おきに先を斜めに切る
                #  ・防波堤は、岸からのびる南防波堤・北防波堤と、そのあいだの沖の離れた沖防波堤。入口は2か所で、沖防波堤が前に重なる
                #  乱れは名前から決める（毎回同じ形）
                rg = random.Random(sum(ord(ch) * (i + 1) for i, ch in enumerate(cf["name"])))
                t0_, t1_, dep = cf["t0"], cf["t1"], cf["depth"]; T_ = t1_ - t0_
                F["coastfill"].append([coastpt(t, -0.05) for t in ts] + [straight(t1_, D0 + 0.15), straight(t0_, D0 + 0.15)]); F.setdefault("coastfill_name", []).append(cf["name"])   # 岸壁
                k = cf.get("piers", 3)
                ws = [0.34] + [rg.uniform(0.11, 0.19) for _ in range(k - 1)]                 # 南の端（t の小さい側）がコンテナ埠頭
                ls = [dep * 1.08] + [dep * rg.uniform(0.62, 0.95) for _ in range(k - 1)]
                gap = (T_ - 0.1 - sum(ws)) / (k - 1 + 0.5); tc = t0_ + 0.05; ch = 0.025
                for i in range(k):
                    a_, b_ = tc, tc + ws[i]; L1 = D0 + ls[i]; L2 = L1 - (0.07 if i % 2 == 1 else 0.0)   # 1本おきに先を斜めに
                    F["port"].append([straight(a_, D0 + 0.1), straight(b_, D0 + 0.1), straight(b_, L2 - ch), straight(b_ - ch, L2), straight(a_ + ch, L1), straight(a_, L1 - ch)])
                    tc = b_ + gap * rg.uniform(0.85, 1.15) if i < k - 1 else b_
                B = D0 + dep * 1.08 + 0.3
                F["breakwater"].append([coastpt(t0_ - 0.55, -0.05), straight(t0_ - 0.4, B - 0.25), straight(t0_ - 0.2, B), straight(t0_ + 0.35 * T_, B)])   # 南防波堤
                F["breakwater"].append([straight(t0_ + 0.28 * T_, B + 0.14), straight(t0_ + 0.82 * T_, B + 0.14)])                                        # 沖防波堤
                F["breakwater"].append([coastpt(t1_ + 0.5, -0.05), straight(t1_ + 0.35, B - 0.3), straight(t1_ + 0.15, B), straight(t0_ + 0.9 * T_, B)])  # 北防波堤
            blocked = [m for m in mouths if cf["t0"] - 0.3 <= m[1] <= cf["t1"] + 0.3]
            checks.append((not blocked, "地図", f"{cf['name']}が川の河口をふさがない" + ("" if not blocked else f"（{blocked[0][0]}）")))
            F["labels"].append((cf["name"], "spot", straight((cf["t0"] + cf["t1"]) / 2, D0 + cf["depth"] * 0.5)))
        else:
            if "river" in cf:
                m = [mm for mm in mouths if mm[0] == cf["river"]]
                if not m: checks.append((False, "地図", f"{cf['name']}：{cf['river']}の河口が見つからない")); continue
                tt = m[0][1]
            else: tt = cf["t0"]
            c = straight(tt, wig(tt * sR) + cf["off"])
            F["island"].append(blob(c, cf["r"], n=28, wob=0.18, ph=len(cf["name"])))
            F["labels"].append((cf["name"], "island", (c[0] + d[0] * (cf["r"] + 0.35), c[1] + d[1] * (cf["r"] + 0.35))))
    checks.append((True, "地図", f"港・埋め立て地・島：{len(F['coastfill'])}か所の埋め立て、埠頭 {len(F['port'])}本、島 {len(F['island'])}"))

    # ---- 空港（2026-11-29 本人「空港を福岡空港のようにJR駅の割と近くに置きたい」→ 案 A1）
    # 敷地・滑走路・誘導路・駐機場・ターミナルの多角形。ターミナルは滑走路の、JR の駅の側に置く
    aptst = {}; aptisl = {}
    railq = list(full["本線"][1][::4]) + list(full["蓮木線"][1][::4]) + [q for _, _, P in F["jr"] for q in P]
    for ap in cfg.get("airport", []):
        st_ = next(p_ for nm_, p_, _ in F["jrstn"] if nm_ in (ap["jr"], ap["jr"] + "駅"))
        isl = "coast_t" in ap
        if isl:
            # 沖の人工島（2026-11-29 本人「空港を大島の位置に人工島を作って、そこに移設」）：海岸線の t の所から沖へ off km が滑走路の真ん中。
            # 滑走路は海岸線と平行（関西空港・中部空港と同じ形）、ターミナルは陸の側
            tc = ap["coast_t"]; c = straight(tc, wig(tc * sR) + ap["off"])
            a1, a2 = straight(tc - 0.5, wig(tc * sR) + ap["off"]), straight(tc + 0.5, wig(tc * sR) + ap["off"])
            t = ((a2[0] - a1[0]), (a2[1] - a1[1])); l_ = math.hypot(*t); t = (t[0] / l_, t[1] / l_)
            if t[1] > 0: t = (-t[0], -t[1])                                                  # u の＋を南寄りに（陸の空港と同じく北西〜南東の番号の付け方）
            sea_ = straight(tc, wig(tc * sR) + ap["off"] + 1.0); nr = (-t[1], t[0])
            if (sea_[0] - c[0]) * nr[0] + (sea_[1] - c[1]) * nr[1] > 0: nr = (-nr[0], -nr[1])   # nr＝ターミナルの側（陸の側）
            hd = int(round(math.degrees(math.atan2(t[0], t[1])) % 360 / 10)) * 10
        else:
            c = (st_[0] + ap["east"], st_[1] + ap["north"]); b_ = math.radians(ap["heading"]); hd = ap["heading"]
            t = (math.sin(b_), math.cos(b_)); nr = (-t[1], t[0])
            if (st_[0] - c[0]) * nr[0] + (st_[1] - c[1]) * nr[1] < 0: nr = (-nr[0], -nr[1])   # nr＝ターミナルの側（駅の側）
        L = ap.get("length", 2.8)
        at_ = lambda u, v: (c[0] + t[0] * u + nr[0] * v, c[1] + t[1] * u + nr[1] * v)
        rect = lambda u0, u1, v0, v1: [at_(u0, v0), at_(u1, v0), at_(u1, v1), at_(u0, v1)]
        def strip(a, b, w):            # 点 a から b への幅 w の帯（a・b はこの空港の (u, v)）
            du, dv = b[0] - a[0], b[1] - a[1]; l_ = math.hypot(du, dv); ou, ov = -dv / l_ * w / 2, du / l_ * w / 2
            return [at_(a[0] + ou, a[1] + ov), at_(b[0] + ou, b[1] + ov), at_(b[0] - ou, b[1] - ov), at_(a[0] - ou, a[1] - ov)]
        # 配置（2026-11-29 本人「滑走路・ターミナルの配置を決めて」）。u＝滑走路に沿って heading の向きが＋（南東）、v＝駅の側が＋（北東）。単位 km
        #  ・滑走路は1本（2,800m×60m）。番号は北西の端が heading の10の位（14）、南東の端がその反対（32）
        #  ・平行誘導路 A（滑走路の中心から180m、全長。両端と4か所でつなぐ）と、駐機場の前の誘導路 B（300m）
        #  ・高速脱出誘導路：着陸した向きに30°で斜めに出る。14 に降りる機（南東へ走る）は u＝+0.2・+0.75、32 に降りる機は u＝−0.2・−0.75
        #  ・ターミナルは駅の側にまとめる（国内線を真ん中に置いて地下鉄の駅をその下に、国際線は北西隣。どちらも駅・道路から近い）
        #  ・南東の端の駅側に貨物地区、北西の端に整備地区（格納庫）。管制塔は国内線と国際線のあいだ
        TW = 0.023; ex = 0.135 / math.tan(math.radians(30))       # 誘導路の幅23m、30°の斜めの出口が A に届くまでの長さ
        taxi = [strip((-L / 2, 0.18), (L / 2, 0.18), TW), strip((-1.05, 0.30), (1.2, 0.30), TW)]
        par = ap.get("parallel")                                    # 近接平行滑走路（南西側、v＝−offset）
        if par:
            L2, v2 = par["length"], -par["offset"]
            taxi += [strip((u, 0.0), (u, 0.18), TW) for u in (-L / 2 + 0.012, L / 2 - 0.012)]                         # 主滑走路の両端のつなぎ
            taxi += [strip((u, v2), (u, 0.18), TW) for u in (-L2 / 2 + 0.012, -0.55, 0.0, 0.55, L2 / 2 - 0.012)]     # 平行滑走路から主滑走路を横切って A へ
        else:
            taxi += [strip((u, 0.0), (u, 0.18), TW) for u in (-L / 2 + 0.012, -1.1, 0.0, 1.25, L / 2 - 0.012)]          # 直角のつなぎ
        taxi += [strip((u, 0.03), (u + s * ex, 0.165), TW) for u, s in ((0.2, 1), (0.75, 1), (-0.2, -1), (-0.75, -1))]   # 高速脱出誘導路
        taxi += [strip((u, 0.18), (u, 0.31), TW) for u in (-1.0, -0.4, 0.1, 0.6, 1.15)]                             # A と B のつなぎ
        A = {"ground": [rect(-L / 2 - 0.3, L / 2 + 0.3, -0.3, 0.72)],                         # 敷地
             "apron": [rect(-1.05, 1.2, 0.31, 0.56), rect(-1.55, -1.12, 0.31, 0.5)],           # 駐機場（旅客・貨物）と整備地区の駐機場
             "taxi": taxi,
             "runway": [rect(-L / 2, L / 2, -0.03, 0.03)] + ([rect(-L2 / 2, L2 / 2, v2 - 0.03, v2 + 0.03)] if par else []),   # 滑走路（幅60m）
             "building": [rect(0.88, 1.18, 0.58, 0.68), rect(-1.52, -1.3, 0.5, 0.6), rect(-1.28, -1.14, 0.5, 0.58),   # 貨物ターミナル・格納庫2棟
                          rect(-0.39, -0.35, 0.6, 0.64)],                                       # 管制塔
             "terminal": [rect(-0.3, 0.72, 0.56, 0.67)] + [rect(u - 0.022, u + 0.022, 0.44, 0.56) for u in (-0.15, 0.2, 0.55)]        # 国内線（本館と3本のフィンガー）
                         + [rect(-0.98, -0.45, 0.56, 0.67)] + [rect(u - 0.022, u + 0.022, 0.45, 0.56) for u in (-0.85, -0.58)]}       # 国際線
        F["airport"].append((ap["name"], A))
        if isl:                                                                              # 人工島：敷地のまわりに護岸の余白、角を落とした四角
            u0, u1, v0, v1, ch = -L / 2 - 0.55, L / 2 + 0.55, -0.55, 1.0, 0.3
            F["island"].append([at_(u0 + ch, v0), at_(u1 - ch, v0), at_(u1, v0 + ch), at_(u1, v1 - ch), at_(u1 - ch, v1), at_(u0 + ch, v1), at_(u0, v1 - ch), at_(u0, v0 + ch)])
            aptisl[ap["name"]] = F["island"][-1]
        aptst[ap["name"]] = at_(0.2, 0.62)                                                   # 地下鉄の駅＝国内線ターミナルの下
        F["labels"].append((ap["name"], "spot", at_(0.0, -0.55)))
        # 滑走路の番号：北西の端＝heading の10の位、南東の端＝その反対。平行の2本は、降りる向きに見て左が L・右が R
        #   14 の向き（南東へ）に見ると駅の側（v＋）が左 → 主滑走路が 14L/32R、南西の平行滑走路が 14R/32L
        n1, n2 = f"{hd // 10:02d}", f"{(hd + 180) % 360 // 10:02d}"
        #   人工島の空港（2026-11-29）では向きが変わるので、heading の向きに見て主滑走路（v＝0、平行滑走路より v＋の側）が左か右かを計算する
        mL = (-t[1]) * nr[0] + t[0] * nr[1] > 0; a1_, a2_ = ("L", "R") if mL else ("R", "L")
        rw = [(n1 + (a1_ if par else ""), at_(-L / 2 - 0.12, 0.0)), (n2 + (a2_ if par else ""), at_(L / 2 + 0.12, 0.0))]
        if par: rw += [(n1 + a2_, at_(-L2 / 2 - 0.12, v2)), (n2 + a1_, at_(L2 / 2 + 0.12, v2))]
        for nm_, p_ in [("国内線ターミナル", at_(0.21, 0.79)), ("国際線ターミナル", at_(-0.72, 0.79)), ("貨物地区", at_(1.03, 0.79)), ("整備地区", at_(-1.33, 0.7))] + rw:
            F["labels"].append((nm_, "spot", p_))
        # 敷地が線路・川・海・山にかからない
        # 敷地の全体（滑走路の両端の0.3kmも）で見る（前は滑走路の長さの分だけを見ていて、南東の端が川にかかった。2026-11-29 本人「川の描画にかかっている」）
        samp = [at_((-L / 2 - 0.3) + (L + 0.6) * k / 34, v) for k in range(35) for v in (-0.3, -0.1, 0.1, 0.3, 0.5, 0.72)]
        hit = []
        if any(math.hypot(q[0] - p[0], q[1] - p[1]) < 0.06 for p in samp for q in railq): hit.append("線路")
        if any(math.hypot(q[0] - p[0], q[1] - p[1]) < 0.06 + w_ / 2 for _, w_, P in F["rivers"] for q in P[::2] for p in samp): hit.append("川")
        if isl:
            # 人工島はまるごと海の中で、陸・埋め立て地・港から0.5km以上離れる
            IP = aptisl[ap["name"]]; edge = [(a_[0] + (b_[0] - a_[0]) * k / 10, a_[1] + (b_[1] - a_[1]) * k / 10) for a_, b_ in zip(IP, IP[1:] + IP[:1]) for k in range(10)]
            if not all(seaside(p) for p in edge): hit.append("陸")
            gap = min(math.hypot(p[0] - q[0], p[1] - q[1]) for p in edge for P_ in F["coastfill"] + F["port"] + [F["coast"]] for q in P_)
            if gap < 0.5: hit.append(f"陸・埋め立て地まで {gap:.2f}km")
        elif any(seaside(p) for p in samp): hit.append("海")
        if any(hgt(p) > 150 for p in samp): hit.append("山")
        dst = math.hypot(c[0] - st_[0], c[1] - st_[1])
        checks.append((not hit, "地図", f"{ap['name']}（滑走路 {L * 1000:.0f}m・{hd}°/{(hd + 180) % 360}°、{ap['jr']}駅から {dst:.1f}km" + (f"、沖 {ap['off']}km の人工島・陸から {gap:.1f}km" if isl else "") + "）の敷地が" + ("海の中の人工島に収まり、" if isl else "") + "線路・川・" + ("" if isl else "海・") + "山にかからない" + ("" if not hit else f"（{'・'.join(hit)}）")))

    # ---- 地下鉄（2026-11-29 本人「地下鉄線を作りたい」「地下鉄らしい線形に」）。全線地下
    # 線形：通る所をまっすぐな線でつなぎ、曲がり角を半径 radius の円弧で丸める（通りの下を通る地下鉄の形）
    def fillet(pts, R, step=0.02, marks=None):
        out = [pts[0]]
        if marks is not None: marks.append(0)
        def seg_to(q):
            a_ = out[-1]; L = math.hypot(q[0] - a_[0], q[1] - a_[1]); nn = max(1, int(L / step))
            for k in range(1, nn + 1): out.append((a_[0] + (q[0] - a_[0]) * k / nn, a_[1] + (q[1] - a_[1]) * k / nn))
        for i in range(1, len(pts) - 1):
            p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
            u = unit((p0[0] - p1[0], p0[1] - p1[1])); v = unit((p2[0] - p1[0], p2[1] - p1[1]))
            cosb = max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])); beta = math.acos(cosb)     # 角の内角
            l1 = math.hypot(p0[0] - p1[0], p0[1] - p1[1]); l2 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if beta > math.pi - 1e-3:                              # ほぼまっすぐ
                seg_to(p1)
                if marks is not None: marks.append(len(out) - 1)
                continue
            tlen = R / math.tan(beta / 2); tlen = min(tlen, 0.45 * l1, 0.45 * l2); r_ = tlen * math.tan(beta / 2)
            A = (p1[0] + u[0] * tlen, p1[1] + u[1] * tlen); B = (p1[0] + v[0] * tlen, p1[1] + v[1] * tlen)
            seg_to(A)
            bis = unit((u[0] + v[0], u[1] + v[1])); dc = r_ / math.sin(beta / 2); C = (p1[0] + bis[0] * dc, p1[1] + bis[1] * dc)
            a0 = math.atan2(A[1] - C[1], A[0] - C[0]); a1 = math.atan2(B[1] - C[1], B[0] - C[0])
            da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi; nn = max(2, int(abs(da) * r_ / step))
            mid = None
            for k in range(1, nn + 1):
                t = a0 + da * k / nn; out.append((C[0] + r_ * math.cos(t), C[1] + r_ * math.sin(t)))
                if k == nn // 2: mid = len(out) - 1
            if marks is not None: marks.append(mid)               # 曲がり角の駅は円弧の真ん中
        seg_to(pts[-1])
        if marks is not None: marks.append(len(out) - 1)
        return out
    wcen = {}
    for i in range(nx):
        for j in range(ny):
            l = lab[i][j]
            if l >= 0:
                a_ = wcen.setdefault(labels_[l].split("/")[-1], [0, 0.0, 0.0]); a_[0] += 1; a_[1] += cx_(i); a_[2] += cy_(j)
    coastc = {}
    for cf in cfg.get("coast", []):
        if cf["kind"] in ("reclaim", "port"):
            ts = [cf["t0"] + (cf["t1"] - cf["t0"]) * i / 20 for i in range(21)]; D0 = max(wig(t * sR) for t in ts)
            # 埋め立て地は真ん中、港は岸壁の上（埠頭のあいだは海なので）
            coastc[cf["name"]] = rcen[cf["name"]] if cf["kind"] == "reclaim" else straight((cf["t0"] + cf["t1"]) / 2, D0 + (cf["depth"] * 0.5 if cf["kind"] == "reclaim" else 0.07))
    on_reclaim = lambda q: any(inside(P_, q) for P_ in F["coastfill"] + F["port"])
    spts = cfg.get("subway_point", {}); spcache = {}
    def where(v):
        """通る所の書き方 → 平面の座標。east・north があれば、そこから東へ・北へ（km）ずらす"""
        if "east" in v or "north" in v:
            p_ = where({k: x for k, x in v.items() if k not in ("east", "north")})
            return (p_[0] + v.get("east", 0.0), p_[1] + v.get("north", 0.0))
        if "point" in v:
            nm_ = v["point"]
            if nm_ not in spcache: spcache[nm_] = where(spts[nm_])
            return spcache[nm_]
        if "between" in v:
            a_, b_ = where(v["between"][0]), where(v["between"][1]); f = v.get("f", 0.5)
            return (a_[0] + (b_[0] - a_[0]) * f, a_[1] + (b_[1] - a_[1]) * f)
        if "jr" in v: return next(p_ for nm_, p_, _ in F["jrstn"] if nm_ == v["jr"] or nm_ == v["jr"] + "駅")
        if "km" in v:
            p_, t_ = PM.at(v["km"]); nr_ = right(t_); sg_ = 1 if v.get("side", "R") == "R" else -1; dd_ = v.get("dist", 0.0)
            return (p_[0] + nr_[0] * sg_ * dd_, p_[1] + nr_[1] * sg_ * dd_)
        if "ward" in v: c_ = wcen[v["ward"]]; return (c_[1] / c_[0], c_[2] / c_[0])
        if "airport" in v: return aptst[v["airport"]]
        return coastc[v["coast"]]
    F["subway"] = []
    for sw in cfg.get("subway", []):
        W_ = [where(v) for v in sw["via"]]
        marks = []; pts = fillet(W_, sw.get("radius", 0.3), marks=marks); acc = [0.0]
        for a_, b_ in zip(pts, pts[1:]): acc.append(acc[-1] + math.hypot(b_[0] - a_[0], b_[1] - a_[1]))
        # 「@番号」の駅は通る所にちょうど置き、そのあいだの駅は等しい間隔で並べる
        sts = []; spec = sw["stations"]; anchors = [k for k, e in enumerate(spec) if str(e[0]).startswith("@")]
        for k, e in enumerate(spec):
            if str(e[0]).startswith("@"):
                sts.append((e[1], pts[marks[int(e[0][1:])]], True)); continue
            ka = max(a_ for a_ in anchors if a_ < k); kb = min(b_ for b_ in anchors if b_ > k)
            da = acc[marks[int(spec[ka][0][1:])]]; db = acc[marks[int(spec[kb][0][1:])]]
            dk = da + (db - da) * (k - ka) / (kb - ka)
            i = min(range(len(acc)), key=lambda i: abs(acc[i] - dk)); sts.append((e[0], pts[i], False))
        wet = [nm_ for nm_, q, _ in sts if seaside(q) and not on_reclaim(q)]
        checks.append((not wet, "地図", f"{sw['name']}（{acc[-1]:.1f}km・{len(sts)}駅、曲がり角の半径{sw.get('radius', 0.3) * 1000:.0f}m）の駅がどれも陸か埋め立て地の上にある" + ("" if not wet else f"（海の上：{wet}）")))
        F["subway"].append((sw["name"], sw["color"], pts, sts))
        F["labels"].append((sw["name"], "subway", pts[len(pts) // 3]))
    # 乗り換えの駅は、2本で同じ名前なら同じ所にある
    allst = [(nm_, q, sw[0]) for sw in F["subway"] for nm_, q, _ in sw[3]]
    for nm_ in sorted({a_[0] for a_ in allst}):
        qs = [(q, l_) for n_, q, l_ in allst if n_ == nm_]
        if len({l_ for _, l_ in qs}) > 1:
            dd = max(math.hypot(a_[0][0] - b_[0][0], a_[0][1] - b_[0][1]) for a_ in qs for b_ in qs)
            # 同じ名前の駅は1つの乗り換え駅（線ごとに別の通りの下でも、400m以内なら通路でつなぐ）
            checks.append((dd < 0.4, "地図", f"地下鉄の乗り換え駅「{nm_}」が線どうしで400m以内にある（いちばん離れて {dd * 1000:.0f}m）"))

    # ---- 高速道路（2026-11-29 本人「高速道路のルートも考えたい」→ 縦貫道と横断道の南ルート）。犬電・JR・川とは立体で交わる
    # path＝通る所（平面図の座標の東・北 km）。join の道があれば、始まりをその道のいちばん近い点に合わせる（JCT）
    F["road"] = []; F["ic"] = []; roads = {}
    stq = [(n_, stp(l_, n_)[0]) for l_ in ("本線", "蓮木線") for n_, _ in LN[l_].st] + [(n_, p_) for n_, p_, _ in F["jrstn"]]
    for rd in cfg.get("road", []):
        nm = rd["name"]; P = [tuple(q) for q in rd["path"]]
        if rd.get("join"): P[0] = min(roads[rd["join"]], key=lambda q: (q[0] - P[0][0]) ** 2 + (q[1] - P[0][1]) ** 2)
        if rd.get("join_end"): P[-1] = min(roads[rd["join_end"]], key=lambda q: (q[0] - P[-1][0]) ** 2 + (q[1] - P[-1][1]) ** 2)   # 終わりをその道のいちばん近い点に合わせる
        for _ in range(4):
            Q = [P[0]]
            for a_, b_ in zip(P, P[1:]): Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            P = Q + [P[-1]]
        roads[nm] = P; F["road"].append((nm, rd.get("kind", "expressway"), P))
        F["labels"].append((nm, "road", P[len(P) // 2]))
        if rd.get("jct"): F["ic"].append((rd["jct"], P[0]))
        for inm, e_, n_ in rd.get("ic", []):
            F["ic"].append((inm, min(P, key=lambda q: (q[0] - e_) ** 2 + (q[1] - n_) ** 2)))
        # 海・山（トンネルにしない）・空港の敷地にかからない。犬電と交わる所は駅から0.3km以上離す。JR の駅にも0.3km以上近づかない
        mid = [((a_[0] + b_[0]) / 2, (a_[1] + b_[1]) / 2) for a_, b_ in zip(P, P[1:])]
        hit = []; sea_ = [seaside(p) and not on_reclaim(p) for p in mid]   # 埋立地・港の上は陸（2026-12-01 湾岸線で）
        if rd.get("bridge"):
            # 海の上は連絡橋：海にかかるのは1か所だけで、そのまま島（空港島）の上で終わる
            runs = [[]]
            for k_, (a_, b_) in enumerate(zip(P, P[1:])):
                if sea_[k_]: runs[-1] += [a_, b_] if not runs[-1] else [b_]
                elif runs[-1]: runs.append([])
            runs = [r_ for r_ in runs if r_]; F.setdefault("roadbridge", []).extend(runs)
            onisl = any(inside(I_, P[-1]) for I_ in F["island"])
            if len(runs) != 1 or not onisl: hit.append(f"連絡橋 {len(runs)}か所・島の上で{'終わる' if onisl else '終わらない'}")
            bl = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for r_ in runs for a_, b_ in zip(r_, r_[1:]))
        elif any(sea_): hit.append("海")
        intun = set()                                                    # トンネルの中は山にかかってよい（2026-12-01 国道の峠で）
        for t0, t1 in rd.get("tunnel", []):
            k0 = min(range(len(P)), key=lambda k: (P[k][0] - t0[0]) ** 2 + (P[k][1] - t0[1]) ** 2); k1 = min(range(len(P)), key=lambda k: (P[k][0] - t1[0]) ** 2 + (P[k][1] - t1[1]) ** 2)
            intun |= set(range(min(k0, k1), max(k0, k1)))
        hmx = max(hgt(p) for k, p in enumerate(mid) if k not in intun)
        if hmx > rd.get("max_h", 450): hit.append(f"山（標高 {hmx:.0f}m）")   # max_h＝山あいの県道など、通ってよい高さ（2026-12-01）                         # 山の中は谷筋を通る（2026-11-30）
        if not rd.get("bridge") and any(inside(G_, p) for _, A_ in F["airport"] for G_ in A_.get("ground", []) for p in mid): hit.append("空港")   # 連絡道は空港に入るので見ない
        xk = []
        for lname, (xs__, P__) in full.items():
            for i in range(0, len(P__) - 4, 4):
                for a_, b_ in zip(P, P[1:]):
                    if seg_cross(a_, b_, P__[i], P__[i + 4]): xk.append((lname, xs__[i], a_))
        near = sorted((math.hypot(q[0] - p_[0], q[1] - p_[1]), n_) for _, _, q in xk for n_, p_ in stq)[:1]
        jn = min(((math.hypot(q[0] - p_[0], q[1] - p_[1]), n_) for n_, p_, _ in F["jrstn"] for q in P[::2]), default=(9, ""))
        expw = rd.get("kind", "expressway") == "expressway"             # 一般道路は駅前を通ってよい（駅の近くの踏切・立体交差も見ない）
        if expw and near and near[0][0] < 0.3: hit.append(f"{near[0][1]}駅の近くで犬電と交わる")
        if expw and jn[0] < 0.3: hit.append(f"{jn[1]}に近い")
        L_ = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(P, P[1:]))
        if not expw:
            checks.append((not hit, "地図", f"{nm}（{L_:.0f}km）が海・空港にかからず、山の中は谷筋を通る（いちばん高い所 {hmx:.0f}m。犬電と交わる所 {len(xk)}）" + (f"（{'・'.join(hit)}）" if hit else "")))
            continue
        checks.append((not hit, "地図", f"{nm}（{L_:.0f}km）が" + ("山にかからず" if rd.get("bridge") else f"海・空港にかからず、山の中は谷筋を通り（いちばん高い所 {hmx:.0f}m）") + f"、犬電とは駅から離れた所で立体で交わる（" + ("・".join(f"{l_} {k__:.2f}km" for l_, k__, _ in xk) or "交わらない") + "）" + (f"。連絡橋 {bl:.1f}km で島へ渡る" if rd.get("bridge") else "") + (f"（{'・'.join(hit)}）" if hit else "")))

    # ---- 高速道路の上下線と JCT（2026-12-01 本人「すべての高速道路を上下線が分かれている構造にし、犬村JCTは一般的な十字に交わるJCTの形に」）
    # 上下線：道路の中心の線から左右に road_ramp.half km ずらした2本（検査は中心の線のまま）。海の上の連絡橋も2本にする。
    # JCT：交わる道の腕（JCT から出る道）の、隣りあう腕どうしの隅ごとに、外回りのランプ（左折。両端で上下線の向きに沿う3次ベジエ）と、
    # 内側のループ（右折。上下線に接する円を 270° まわる）を置く（クローバー型の十字の JCT）。左側通行なので、外回りは隅の側の上下線から、
    # ループは隅の側の上下線へつなぐ（どちらも隅に面した側の上下線）
    rcfg_ = cfg.get("road_ramp", {}); half = rcfg_.get("half", 0.02)
    def offset(P, o):
        Q = []
        for k in range(len(P)):
            a_, b_ = P[max(0, k - 1)], P[min(len(P) - 1, k + 1)]
            tx, ty = b_[0] - a_[0], b_[1] - a_[1]; L_ = math.hypot(tx, ty) or 1.0
            Q.append((P[k][0] - ty / L_ * o, P[k][1] + tx / L_ * o))       # 進む向きの左が＋
        return Q
    F["carriageway"] = []
    for nm_, kind_, P in F["road"]:
        if kind_ != "expressway": continue                              # 一般道路は上下線を分けない（1本の線で描く）
        F["carriageway"].append((nm_, kind_, "L", offset(P, half))); F["carriageway"].append((nm_, kind_, "R", offset(P, -half)))
    F["roadbridge_cw"] = [offset(P, s_ * half) for P in F.get("roadbridge", []) for s_ in (1, -1)]
    # 高速道路のトンネル（2026-12-01 本人「犬村市内への高速道路からのアクセスが弱い」→「縦貫道を若干東に」、通し方は高架と地下を「組み合わせる」）：
    # tunnel＝[[始まりの東・北], [終わりの東・北]] の組（道のいちばん近い点のあいだ）。上下線を破線で描く。IC はトンネルの外に置く
    F["roadtunnel"] = []
    for rd in cfg.get("road", []):
        P = next(P_ for n_, _, P_ in F["road"] if n_ == rd["name"])
        for t0, t1 in rd.get("tunnel", []):
            k0 = min(range(len(P)), key=lambda k: (P[k][0] - t0[0]) ** 2 + (P[k][1] - t0[1]) ** 2)
            k1 = min(range(len(P)), key=lambda k: (P[k][0] - t1[0]) ** 2 + (P[k][1] - t1[1]) ** 2)
            k0, k1 = min(k0, k1), max(k0, k1); seg = P[k0:k1 + 1]
            F["roadtunnel"] += [offset(seg, s_ * half) for s_ in (1, -1)]
            L_ = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(seg, seg[1:]))
            icin = [n_ for n_, q in F["ic"] if any(math.hypot(q[0] - c_[0], q[1] - c_[1]) < 0.4 for c_ in seg)]
            checks.append((not icin and L_ > 0.2, "地図", f"{rd['name']}のトンネル {L_:.1f}km の中や近くに IC がない" + (f"（{'・'.join(icin)}）" if icin else "")))
    F["ramp"] = []
    def arm_pt(P, k0, sgn, dist):
        """P の k0 番の点から sgn の向きに道に沿って dist km 進んだ点と、その所の進む向き"""
        acc = 0.0; k = k0
        while 0 <= k + sgn < len(P):
            a_, b_ = P[k], P[k + sgn]; L_ = math.hypot(b_[0] - a_[0], b_[1] - a_[1])
            if acc + L_ >= dist:
                f_ = (dist - acc) / L_; q = (a_[0] + (b_[0] - a_[0]) * f_, a_[1] + (b_[1] - a_[1]) * f_)
                return q, ((b_[0] - a_[0]) / L_, (b_[1] - a_[1]) / L_)
            acc += L_; k += sgn
        return None, None
    def bez(p0, p1, p2, p3, n=48):
        return [((1 - u) ** 3 * p0[0] + 3 * (1 - u) ** 2 * u * p1[0] + 3 * (1 - u) * u * u * p2[0] + u ** 3 * p3[0],
                 (1 - u) ** 3 * p0[1] + 3 * (1 - u) ** 2 * u * p1[1] + 3 * (1 - u) * u * u * p2[1] + u ** 3 * p3[1]) for u in [k / n for k in range(n + 1)]]
    D_out = rcfg_.get("outer", 0.9); r_loop = rcfg_.get("loop_r", 0.13)
    for jn_, jp_ in [(n_, p_) for n_, p_ in F["ic"] if n_.endswith("JCT")]:
        arms = []                                                        # (腕の向きの角度, 道の名前, 腕の向き＝JCT から離れる単位ベクトル)
        for rn_, P in roads.items():
            k0 = min(range(len(P)), key=lambda k: (P[k][0] - jp_[0]) ** 2 + (P[k][1] - jp_[1]) ** 2)
            if math.hypot(P[k0][0] - jp_[0], P[k0][1] - jp_[1]) > 0.05: continue
            for sgn in (1, -1):
                q, t = arm_pt(P, k0, sgn, 0.25)
                if q:
                    u_ = (q[0] - jp_[0], q[1] - jp_[1]); L_ = math.hypot(*u_); u_ = (u_[0] / L_, u_[1] / L_)
                    arms.append((math.atan2(u_[1], u_[0]), rn_, u_))
        arms.sort()
        n_l = n_o = 0
        for k in range(len(arms)):
            a1, ra, ua = arms[k]; a2, rb, ub = arms[(k + 1) % len(arms)]
            th = (a2 - a1) % (2 * math.pi)                               # 隅の開き（ua から左回りに ub まで）
            if th < math.radians(30) or th > math.radians(170): continue
            na = (-ua[1], ua[0]); nb = (ub[1], -ub[0])                   # 隅の側への向き（ua の左・ub の右）
            # 外回りのランプ：ua の腕の隅の側の上下線の D_out km の所から、ub の腕の隅の側の上下線の D_out km の所へ
            pa = (jp_[0] + ua[0] * D_out + na[0] * half, jp_[1] + ua[1] * D_out + na[1] * half)
            pb = (jp_[0] + ub[0] * D_out + nb[0] * half, jp_[1] + ub[1] * D_out + nb[1] * half)
            h = D_out * 0.42
            F["ramp"].append((jn_, bez(pa, (pa[0] - ua[0] * h, pa[1] - ua[1] * h), (pb[0] - ub[0] * h, pb[1] - ub[1] * h), pb))); n_o += 1
            # ループ：隅の二等分線の上に中心を置き、2つの腕の隅の側の上下線に接する円（半径 r_loop）を、JCT と反対の側を回って 270° 前後
            bis = (ua[0] + ub[0], ua[1] + ub[1]); Lb = math.hypot(*bis); bis = (bis[0] / Lb, bis[1] / Lb)
            dc = (r_loop + half) / math.sin(th / 2); C = (jp_[0] + bis[0] * dc, jp_[1] + bis[1] * dc)
            ta = (C[0] - na[0] * r_loop, C[1] - na[1] * r_loop); tb = (C[0] - nb[0] * r_loop, C[1] - nb[1] * r_loop)   # 接する点
            a_s = math.atan2(ta[1] - C[1], ta[0] - C[0]); a_e = math.atan2(tb[1] - C[1], tb[0] - C[0])
            sweep = (a_e - a_s) % (2 * math.pi)                          # 左回りに ta から tb まで
            if sweep < math.pi: sweep -= 2 * math.pi                     # JCT の反対側（大きい方）を回る
            arc = [(C[0] + r_loop * math.cos(a_s + sweep * i / 60), C[1] + r_loop * math.sin(a_s + sweep * i / 60)) for i in range(61)]
            # ループの両端は、上下線に沿って 0.25km ほど延ばしてつなぐ（分かれる所・合わさる所）
            ea = (ta[0] + ua[0] * 0.25, ta[1] + ua[1] * 0.25); eb = (tb[0] + ub[0] * 0.25, tb[1] + ub[1] * 0.25)
            F["ramp"].append((jn_, [ea] + arc + [eb])); n_l += 1
        checks.append((n_o > 0 and n_l > 0, "地図", f"{jn_}は十字に交わる形（クローバー型）：腕 {len(arms)}本、外回りのランプ {n_o}本・ループ {n_l}本"))


    # ---- 空港連絡鉄道（2026-11-29 本人「大体赤線のようなルートで空港連絡鉄道を作って」）。JR の線と同じ描き方。海の上は連絡橋
    for rl in cfg.get("rail", []):
        nm = rl["name"]; P = [tuple(q) for q in rl["path"]]
        if "from_station" in rl: st0 = stp("本線" if rl["from_station"] in M.km else "蓮木線", rl["from_station"])[0]   # 犬電の駅から
        else: st0 = next(p_ for n_, p_, _ in F["jrstn"] if n_ == rl["from_jr"])                                  # JR の駅から
        P[0] = st0
        for _ in range(4):
            Q = [P[0]]
            for a_, b_ in zip(P, P[1:]): Q += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
            P = Q + [P[-1]]
        if rl.get("kind") == "agt":
            # 新交通（2026-11-29 本人「犬電グループの犬村空港鉄道が運営する新交通という体に」）：線と駅を地下鉄と同じ形で持つ
            tr_ = set(rl.get("transfer", []))
            sts = ([(rl["from_station"], st0, rl["from_station"] in tr_)] if "from_station" in rl else []) +                   [(snm, min(P, key=lambda q: (q[0] - e_) ** 2 + (q[1] - n_) ** 2), snm in tr_) for snm, e_, n_ in rl.get("stations", [])]
            edge = rl.get("edge", rl.get("color", "#4f7cc4"))                                       # 駅の印とふちの色（地下鉄の駅と同じ描き方で、印のふちに使う）
            F.setdefault("agt", []).append((nm, edge, P, sts)); F.setdefault("agt_fill", {})[nm] = rl.get("color", edge)
            title = rl.get("nickname", nm)                                                          # 地図に出す名前は愛称（2026-11-29 本人「愛称はあおぼし線に」）
            F.setdefault("agt_title", {})[nm] = title
            F["labels"].append((f"{rl['operator']} {title}（新交通）" if rl.get("operator") else title, "agt", P[len(P) // 3]))
        else:
            F["jr"].append((nm, rl.get("kind", "jr"), P)); F["labels"].append((nm, "jr", P[len(P) // 3]))
            for snm, e_, n_ in rl.get("stations", []):
                F["jrstn"].append((snm, min(P, key=lambda q: (q[0] - e_) ** 2 + (q[1] - n_) ** 2), False))
        hit = []
        # 曲線の半径（0.1km おきの3点の外接円）が 0.3km 以上
        R_ = [P[0]]; acc = 0.0
        for a_, b_ in zip(P, P[1:]):
            acc += math.hypot(b_[0] - a_[0], b_[1] - a_[1])
            if acc >= 0.1: R_.append(b_); acc = 0.0
        def crad(a_, b_, c_):
            ar = abs((b_[0] - a_[0]) * (c_[1] - a_[1]) - (b_[1] - a_[1]) * (c_[0] - a_[0])) / 2
            return 99 if ar < 1e-9 else math.hypot(b_[0] - a_[0], b_[1] - a_[1]) * math.hypot(c_[0] - b_[0], c_[1] - b_[1]) * math.hypot(c_[0] - a_[0], c_[1] - a_[1]) / (4 * ar)
        rmin = min(crad(*R_[i:i + 3]) for i in range(len(R_) - 2))
        if rmin < 0.3: hit.append(f"半径 {rmin * 1000:.0f}m")
        # 犬電とは始まりの駅（犬電の新犬村と同じ所）のほかで交わらない
        far = [q for q in P if math.hypot(q[0] - st0[0], q[1] - st0[1]) > 0.3]
        xk = [(ln_, xs__[i]) for ln_, (xs__, P__) in full.items() for i in range(0, len(P__) - 4, 4) for a_, b_ in zip(far, far[1:]) if seg_cross(a_, b_, P__[i], P__[i + 4])]
        if xk: hit.append(f"犬電と交わる {xk}")
        if rl.get("bridge"):
            sea_ = [seaside(((a_[0] + b_[0]) / 2, (a_[1] + b_[1]) / 2)) for a_, b_ in zip(P, P[1:])]
            nrun = sum(1 for k_ in range(len(sea_)) if sea_[k_] and (k_ == 0 or not sea_[k_ - 1]))
            bl = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for (a_, b_), sv in zip(zip(P, P[1:]), sea_) if sv)
            onisl = any(inside(I_, P[-1]) for I_ in F["island"])
            if nrun != 1 or not onisl: hit.append(f"連絡橋 {nrun}か所・島の上で{'終わる' if onisl else '終わらない'}")
        L_ = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(P, P[1:]))
        checks.append((not hit, "地図", ("新交通 " if rl.get("kind") == "agt" and "新交通" not in nm else "") + f"{nm}（{rl.get('from_station', rl.get('from_jr'))}〜{rl['stations'][-1][0]} {L_:.1f}km・駅 {len(rl.get('stations', [])) + 1}）の曲線の半径が300m以上（いちばん小さい所 {rmin * 1000:.0f}m）で、犬電とは始まりの駅のほかで交わらない" + (f"。連絡橋 {bl:.1f}km で空港島へ渡る" if rl.get("bridge") else "") + (f"（{'・'.join(hit)}）" if hit else "")))

    # ---- 城・公園（2026-11-29 本人「大手通駅の近くに犬村城を、犬村中央公園の近くに中央公園を」）
    # at＝置く所（地下鉄の via と同じ書き方）。向きは本線の align_km の所の線路の向きにそろえる（町の通りが線路に沿っている）
    F["park"] = []
    for pk in cfg.get("park", []):
        c = where(pk["at"]); _, t = PM.at(pk.get("align_km", 0.0)); nr = right(t)
        at_ = lambda u, v: (c[0] + t[0] * u + nr[0] * v, c[1] + t[1] * u + nr[1] * v)
        def rrect(w, h, r, n=6):         # 角を丸めた長方形（幅 w：線路に沿う向き、高さ h）
            P = []
            for (cu, cv), a0 in (((w / 2 - r, h / 2 - r), 0), ((-w / 2 + r, h / 2 - r), 90), ((-w / 2 + r, -h / 2 + r), 180), ((w / 2 - r, -h / 2 + r), 270)):
                for k in range(n + 1):
                    a = math.radians(a0 + 90 * k / n); P.append(at_(cu + r * math.cos(a), cv + r * math.sin(a)))
            return P
        w, h = pk["w"], pk["h"]; G = {}
        if pk["kind"] == "castle":
            # 外堀（水）・城の敷地（公園）・本丸・天守。堀の幅は w の1割
            m = 0.1 * min(w, h)
            G["moat"] = [rrect(w, h, 0.03)]
            G["green"] = [rrect(w - 2 * m, h - 2 * m, 0.02)]
            G["inner"] = [rrect((w - 2 * m) * 0.45, (h - 2 * m) * 0.45, 0.01)]
            G["keep"] = [rrect(0.035, 0.03, 0.004, n=2)]
        else:
            G["green"] = [rrect(w, h, 0.08)]
            G["moat"] = [blob(at_(w * 0.12, -h * 0.1), min(w, h) * 0.18, n=24, wob=0.25, ph=len(pk["name"]))]   # 池
        F["park"].append((pk["name"], pk["kind"], G))
        F["labels"].append((pk["name"], "park", at_(0.0, h / 2 + 0.08) if pk["kind"] == "castle" else at_(-w * 0.12, h * 0.15)))
        outer = G["moat"][0] if pk["kind"] == "castle" else G["green"][0]      # 敷地のいちばん外の形に、川（の幅の半分＋20m）がかかるか
        hit = [nm_ for nm_, w_, P in F["rivers"] if any(inside(outer, q) or min(math.hypot(q[0] - o[0], q[1] - o[1]) for o in outer) < w_ / 2 + 0.02
                                                      for q in P if math.hypot(q[0] - c[0], q[1] - c[1]) < max(w, h))]
        rail = min(math.hypot(q[0] - c[0], q[1] - c[1]) for q in railq)
        checks.append((not hit and rail > max(w, h) / 2 + 0.05, "地図", f"{pk['name']}（{w * 1000:.0f}m×{h * 1000:.0f}m）が川・線路にかからない（線路まで {rail * 1000:.0f}m）" + (f"（川：{hit}）" if hit else "")))
        # 地下鉄・新交通・JR（空港連絡鉄道を含む）の線が敷地の中を通らない（2026-11-29 本人「地下鉄一号線を中央公園の東側を通す」。前は南北線が中央公園の中を通っていた）
        thru = [nm_ for nm_, _, P, _ in F.get("subway", []) + F.get("agt", []) if any(inside(outer, q) for q in P)] + \
               [nm_ for nm_, _, P in F["jr"] if any(inside(outer, q) for q in P)]
        near_ = min((math.hypot(q[0] - o[0], q[1] - o[1]) for _, _, P, _ in F.get("subway", []) + F.get("agt", []) for q in P if math.hypot(q[0] - c[0], q[1] - c[1]) < max(w, h) + 0.3 for o in outer), default=9)
        checks.append((not thru, "地図", f"{pk['name']}の敷地の中を地下鉄・新交通・JR の線が通らない（" + (f"いちばん近い地下鉄・新交通の線まで {near_ * 1000:.0f}m" if near_ < 9 else "近くに地下鉄・新交通の線はない") + "）" + (f"（通る線：{thru}）" if thru else "")))

    # ---- 地名
    for lb in cfg.get("label", []):
        lname = "本線" if lb["at"] in M.km else "蓮木線"; p, t = stp(lname, lb["at"]); nr = right(t)
        sg = 1 if lb["side"] == "R" else -1
        F["labels"].append((lb["name"], lb["kind"], (p[0] + nr[0] * sg * lb["dist"], p[1] + nr[1] * sg * lb["dist"])))
    p, t = PM.at(58.5); nr = right(t)
    F["labels"].append(("奥雲山地（仮）", "mtn", (p[0] - nr[0] * 3.0, p[1] - nr[1] * 3.0)))
    for ms_ in cfg.get("terrain", {}).get("massif", []):
        if "label_at" in ms_: F["labels"].append((ms_["name"], "mtn", tuple(ms_["label_at"])))
    # ---- 土地の使われ方（2026-12-01 本人「市街地・緑地・住宅地・田畑・森林の塗り分けを追加してください」）
    # 地形の方眼（TCELL）ごとに決めて、同じ種類のつながりを区域（穴つきの多角形）にする。前の「駅のまわりの街の丸」の代わり。
    #   市街地：沿線の種類 A・B の駅のまわり（[map.landuse] の r で広がり）
    #   住宅地：駅（犬電・JR）からの近さ。沿線の種類ほど広く、場所で少し揺らす
    #   森林：山地の中で坂が急な所・高い所、平地の中の小高い丘（まわりより丘の高さ以上高い所）
    #   緑地：公園・城と、住宅地・市街地の中にある丘（森林になる所）
    #   田畑：上のどれでもない平地（海・沿岸部・空港は別に描く）
    lcfg = cfg.get("landuse", {})
    rad = lcfg.get("r", {"A": 3.0, "B": 2.3, "C": 1.6, "D": 0.9, "E": 0.45})
    core_r = lcfg.get("core", {"A": 1.6, "B": 1.0})
    seeds_ = []
    for s_, cls in cfg["town"].items():
        lname = "本線" if s_ in M.km else "蓮木線"; p_, _ = stp(lname, s_); seeds_.append((p_, rad[cls], core_r.get(cls, 0.0)))
    for nm_, p_, main_ in F["jrstn"]: seeds_.append((p_, lcfg.get("jr_r", 1.2) if main_ else lcfg.get("jr_r", 1.2) * 0.6, 0.0))
    for nm_, colr, P_, sts in F.get("subway", []) + F.get("agt", []):          # 地下鉄・新交通の駅のまわりも住宅地、乗り換えの駅のまわりは市街地
        for snm, p_, tr in sts: seeds_.append((p_, lcfg.get("sub_r", 1.1), lcfg.get("sub_core", 0.5) if tr else 0.0))
    cen_ = stp("本線", lcfg.get("center", "新犬村"))[0]; cen_r = lcfg.get("center_r", 5.0)     # 都心から center_r km の平地は住宅地
    GU = 1.0; ugrid = {}                                                 # 駅を 1km の箱に分けて、近い駅だけ見る
    for k_, (p_, r_, c_) in enumerate(seeds_): ugrid.setdefault((int(p_[0] // GU), int(p_[1] // GU)), []).append(k_)
    parks_ = [P_ for _, _, G in F.get("park", []) for P_ in G.get("green", []) + G.get("moat", []) + G.get("inner", [])]
    pbox = [(min(q[0] for q in P_), max(q[0] for q in P_), min(q[1] for q in P_), max(q[1] for q in P_), P_) for P_ in parks_]
    # 犬村市の中と JR の沿線は、市街地・住宅地を多めにする（2026-12-01 本人「犬村市内・JR在来線沿いは市街地・住宅地の割合を多めに」）
    city_ = lcfg.get("city", "犬村市")
    # 市の中で、境界からどれだけ内側か（km）。市の外と海の方眼から広げる距離（8方向の chamfer）
    seaB = [[seaside((cx_(i), cy_(j))) for j in range(ny)] for i in range(nx)]
    cityof = [[labels_[lab[i][j]].partition("/")[0] if lab[i][j] >= 0 else "" for j in range(ny)] for i in range(nx)]
    wardof = [[labels_[lab[i][j]].partition("/")[2] if lab[i][j] >= 0 else "" for j in range(ny)] for i in range(nx)]
    def depth_grid(cname):
        """市 cname の中で、境界からどれだけ内側か（km）。ほかの市町村の方眼から広げる距離（8方向の chamfer）。海は測る相手にしない（海岸は境界にしない）"""
        D_ = [[9e9 if (cityof[i][j] == cname or seaB[i][j]) else 0.0 for j in range(ny)] for i in range(nx)]
        for pass_ in range(2):
            rng_i = range(nx) if pass_ == 0 else range(nx - 1, -1, -1)
            rng_j = list(range(ny)) if pass_ == 0 else list(range(ny - 1, -1, -1))
            nb_ = ((-1, 0, 1.0), (0, -1, 1.0), (-1, -1, 1.4142), (-1, 1, 1.4142)) if pass_ == 0 else ((1, 0, 1.0), (0, 1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142))
            for i in rng_i:
                for j in rng_j:
                    v = D_[i][j]
                    if v == 0.0: continue
                    for di, dj, w in nb_:
                        a_, b_ = i + di, j + dj
                        if 0 <= a_ < nx and 0 <= b_ < ny and D_[a_][b_] + w * CELL < v: v = D_[a_][b_] + w * CELL
                    D_[i][j] = v
        return D_
    DIN = depth_grid(city_)
    isc = [[cityof[i][j] == city_ for j in range(ny)] for i in range(nx)]
    # ほかの市（高島市・蓮木市など）も、市の中の平地を住宅地にする（2026-12-01 本人「高島市・蓮木市等は住宅地を広げて」）。
    # 境界から other_margin km より内側で、その市の駅から other_r km 以内（山奥まで広げない）
    others_ = sorted({c_ for col in cityof for c_ in col if c_.endswith("市") and c_ != city_})
    ODIN = {c_: depth_grid(c_) for c_ in others_}
    ost_ = {c_: [stp("本線" if s_ in M.km else "蓮木線", s_)[0] for s_, mu_ in cfg.get("muni", {}).items() if mu_.partition("/")[0] == c_] for c_ in others_}
    def city_depth(x, y):
        bi, bj = int((x - box[0]) / CELL), int((y - box[2]) / CELL)
        if not (0 <= bi < nx and 0 <= bj < ny) or not isc[bi][bj]: return 0.0
        return DIN[bi][bj]
    ind_ward = lcfg.get("industrial_ward", "南区"); ind_w = lcfg.get("industrial_w", 1.6)
    JRD = {}                                                             # 方眼 → JR の線（在来線）までの距離
    jr_w = lcfg.get("jr_band", 1.2)
    for nm_, kind_, P_ in F["jr"]:
        if kind_ != "jr": continue
        for q in P_[::2]:
            i0 = max(0, int((q[0] - jr_w - box[0]) / TCELL)); i1 = min(tnx - 1, int((q[0] + jr_w - box[0]) / TCELL) + 1)
            j0 = max(0, int((q[1] - jr_w - box[2]) / TCELL)); j1 = min(tny - 1, int((q[1] + jr_w - box[2]) / TCELL) + 1)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    dd = math.hypot(tx_(i) - q[0], ty_(j) - q[1])
                    if dd < jr_w and dd < JRD.get((i, j), 9e9): JRD[(i, j)] = dd
    # 犬電の沿線（rail_band の区間）も住宅地にして、犬村市から高島市・蓮木市まで住宅地を地続きにする（2026-12-01 本人「犬村市内から蓮木市・高島市方面の住宅地は地続きに」）
    RLD = {}; rb_w = lcfg.get("rail_band_w", 1.1)
    for lname_, k0_, k1_ in lcfg.get("rail_band", [["本線", 0.0, 20.0], ["蓮木線", 0.0, 10.0]]):
        xs__, P__ = full[lname_]
        for x_, q in list(zip(xs__, P__))[::4]:
            if not (k0_ <= x_ <= k1_): continue
            i0 = max(0, int((q[0] - rb_w - box[0]) / TCELL)); i1 = min(tnx - 1, int((q[0] + rb_w - box[0]) / TCELL) + 1)
            j0 = max(0, int((q[1] - rb_w - box[2]) / TCELL)); j1 = min(tny - 1, int((q[1] + rb_w - box[2]) / TCELL) + 1)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    dd = math.hypot(tx_(i) - q[0], ty_(j) - q[1])
                    if dd < rb_w and dd < RLD.get((i, j), 9e9): RLD[(i, j)] = dd
    LU = [[0] * tny for _ in range(tnx)]                                 # 0 海・1 田畑・2 森林・3 住宅地・4 市街地・5 緑地
    for i in range(tnx):
        x = tx_(i)
        for j in range(tny):
            y = ty_(j)
            if seaside((x, y)): continue
            h0 = hg[i][j]
            gx = (hg[min(tnx - 1, i + 1)][j] - hg[max(0, i - 1)][j]) / (2 * TCELL); gy = (hg[i][min(tny - 1, j + 1)] - hg[i][max(0, j - 1)]) / (2 * TCELL)
            slope = math.hypot(gx, gy)                                   # m/km
            rel = h0 - trend((x, y))
            nz = vnoise(x / 1.3, y / 1.3, 161); nz2 = vnoise(x / 3.5, y / 3.5, 163)
            forest = slope > lcfg.get("forest_slope", 55.0) + 25 * nz or h0 > lcfg.get("forest_h", 300.0) or rel > lcfg.get("hill", 30.0) + 15 * nz
            u = 0.0; core = False
            ci, cj = int(x // GU), int(y // GU)
            for di in (-3, -2, -1, 0, 1, 2, 3):
                for dj in (-3, -2, -1, 0, 1, 2, 3):
                    for k_ in ugrid.get((ci + di, cj + dj), ()):
                        p_, r_, c_ = seeds_[k_]; dd = math.hypot(x - p_[0], y - p_[1])
                        r2 = r_ * (0.65 + 0.35 * nz + 0.35 * nz2)           # 揺らして丸く見えないように
                        if dd < r2: u = max(u, 1 - dd / r2)
                        if c_ and dd < c_ * (0.7 + 0.3 * nz + 0.3 * nz2): core = True
            if math.hypot(x - cen_[0], y - cen_[1]) < cen_r * (0.8 + 0.4 * nz2) and h0 < 120: u = max(u, 0.1)
            if h0 < lcfg.get("town_h", 150.0) and slope < lcfg.get("forest_slope", 55.0):
                cdp = city_depth(x, y); mg_ = lcfg.get("city_margin", 1.5) * (0.6 + 0.8 * nz2)   # 境界から margin km（場所で揺らす）より内側だけ（境界線に沿いすぎないように。2026-12-01 本人「大き目のマージンを」）
                if cdp > mg_:                                            # 犬村市の中の平地は住宅地、駅の近く（u が大きい所）は市街地
                    u = max(u, 0.1); core = core or (u > lcfg.get("city_core_u", 0.55) and cdp > mg_ * lcfg.get("city_core_margin", 2.0))
                rd_ = RLD.get((i, j))
                if rd_ is not None and rd_ < rb_w * (0.6 + 0.6 * nz2): u = max(u, 0.1)
                jd = JRD.get((i, j))
                if jd is not None and jd < jr_w * (0.45 + 0.7 * nz2):    # JR の線の沿線：最大 jr_band km（場所で揺らす）は住宅地
                    u = max(u, 0.1)
                    if jd < lcfg.get("jr_core", 0.4) * (0.6 + 0.8 * nz) and min((math.hypot(x - q[0], y - q[1]) for _, q, _ in F["jrstn"]), default=9) < lcfg.get("jr_core_st", 1.6): core = True   # 市街地は JR の駅の近くだけ
                bi, bj = int((x - box[0]) / CELL), int((y - box[2]) / CELL)
                oc = cityof[bi][bj] if 0 <= bi < nx and 0 <= bj < ny else ""
                if oc in ODIN and ODIN[oc][bi][bj] > lcfg.get("other_margin", 0.8) * (0.6 + 0.8 * nz2) and                         min((math.hypot(x - q[0], y - q[1]) for q in ost_[oc]), default=9e9) < lcfg.get("other_r", 3.5) * (0.7 + 0.6 * nz2):
                    u = max(u, 0.1)
            c = 1
            if forest: c = 2
            if u > 0: c = 5 if forest else 3
            if core: c = 4
            # 工場地帯（2026-12-01 本人「南区の沿岸部は工場地帯にしたい」）：industrial_ward の区の、海岸から industrial_w km（場所で 0.6〜1.4 倍）以内
            bi, bj = int((x - box[0]) / CELL), int((y - box[2]) / CELL)
            if 0 <= bi < nx and 0 <= bj < ny and wardof[bi][bj] == ind_ward and inland((x, y)) < ind_w * (0.6 + 0.8 * nz2) and not forest: c = 6
            if any(b_[0] <= x <= b_[1] and b_[2] <= y <= b_[3] and inside(b_[4], (x, y)) for b_ in pbox): c = 5
            LU[i][j] = c
    # 小さな点々をならす（まわり8つのうち6つ以上が同じ種類なら、その種類にする）
    for _ in range(2):
        L2 = [col[:] for col in LU]
        for i in range(1, tnx - 1):
            for j in range(1, tny - 1):
                if LU[i][j] == 0: continue
                cnt = {}
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        if di or dj:
                            v_ = LU[i + di][j + dj]
                            if v_: cnt[v_] = cnt.get(v_, 0) + 1
                v_, n_ = max(cnt.items(), key=lambda kv: kv[1]) if cnt else (LU[i][j], 0)
                if n_ >= 6 and v_ != LU[i][j] and LU[i][j] != 5: L2[i][j] = v_
        LU = L2
    def rings_of(cells):
        """方眼の集まり → 輪（外側は反時計回り、穴は時計回り）。方眼の点は格子の交点なので、方眼のまわり半分ずつを土地にする"""
        out_ = {}
        for i, j in cells:
            if (i, j - 1) not in cells: out_.setdefault((i, j), []).append((i + 1, j))
            if (i + 1, j) not in cells: out_.setdefault((i + 1, j), []).append((i + 1, j + 1))
            if (i, j + 1) not in cells: out_.setdefault((i + 1, j + 1), []).append((i, j + 1))
            if (i - 1, j) not in cells: out_.setdefault((i, j + 1), []).append((i, j))
        rings = []
        while out_:
            v0 = next(iter(out_)); ring = [v0]; v = v0
            while True:
                nx_ = out_[v].pop()
                if not out_[v]: del out_[v]
                v = nx_
                if v == v0 or v not in out_: break
                ring.append(v)
            if len(ring) < 4: continue
            P_ = [(box[0] + (a_ - 0.5) * TCELL, box[2] + (b_ - 0.5) * TCELL) for a_, b_ in ring]
            P_ = simplify_ring(P_)
            P_ = dp_ring(P_, lcfg.get("simplify", 0.07))                  # 方眼の階段を消してから丸める
            if len(P_) < 3: continue
            for _ in range(3):
                Q_ = []
                for k in range(len(P_)):
                    a_, b_ = P_[k], P_[(k + 1) % len(P_)]
                    Q_ += [(0.75 * a_[0] + 0.25 * b_[0], 0.75 * a_[1] + 0.25 * b_[1]), (0.25 * a_[0] + 0.75 * b_[0], 0.25 * a_[1] + 0.75 * b_[1])]
                P_ = Q_
            A2 = sum(P_[k][0] * P_[(k + 1) % len(P_)][1] - P_[(k + 1) % len(P_)][0] * P_[k][1] for k in range(len(P_))) / 2
            if abs(A2) >= lcfg.get("min_km2", 0.12): rings.append((A2, P_))
        polys = [[P_] for A2, P_ in rings if A2 > 0]
        for A2, P_ in rings:
            if A2 >= 0: continue
            host = next((pl for pl in polys if inside(pl[0], P_[0])), None)
            if host: host.append(P_)
        return polys
    def dp_ring(P_, tol):
        """輪をダグラス・ポーカーで間引く（いちばん離れた2点で2つに分けて、それぞれを間引く）"""
        if len(P_) < 6: return P_
        k0 = 0; k1 = max(range(len(P_)), key=lambda k: (P_[k][0] - P_[0][0]) ** 2 + (P_[k][1] - P_[0][1]) ** 2)
        def dp(Q):
            if len(Q) < 3: return Q
            (ax, ay), (bx, by) = Q[0], Q[-1]; dx, dy = bx - ax, by - ay; L = math.hypot(dx, dy) or 1e-12
            bi, bd = 0, -1.0
            for k in range(1, len(Q) - 1):
                dd = abs(dy * (Q[k][0] - ax) - dx * (Q[k][1] - ay)) / L
                if dd > bd: bd, bi = dd, k
            if bd <= tol: return [Q[0], Q[-1]]
            return dp(Q[:bi + 1])[:-1] + dp(Q[bi:])
        A_ = dp(P_[k0:k1 + 1]); B_ = dp(P_[k1:] + [P_[0]])
        return A_[:-1] + B_[:-1]
    def simplify_ring(P_):                                               # まっすぐ並んだ点を間引く（階段の角は残す）
        Q_ = []
        n_ = len(P_)
        for k in range(n_):
            a_, b_, c_ = P_[k - 1], P_[k], P_[(k + 1) % n_]
            if abs((b_[0] - a_[0]) * (c_[1] - b_[1]) - (b_[1] - a_[1]) * (c_[0] - b_[0])) > 1e-9: Q_.append(b_)
        return Q_ or P_
    F["industrial_fill"] = lcfg.get("industrial_fill", [])
    names_ = {1: "farm", 2: "forest", 3: "residential", 4: "urban", 5: "green", 6: "industrial"}
    F["landuse"] = []
    area_ = {}
    for c, nm_ in names_.items():
        cells = {(i, j) for i in range(tnx) for j in range(tny) if LU[i][j] == c}
        area_[nm_] = len(cells) * TCELL * TCELL
        for pl in rings_of(cells): F["landuse"].append((nm_, pl))
    checks.append((area_["urban"] > 0 and area_["residential"] > 0 and area_["forest"] > 0 and area_["farm"] > 0, "地図",
                   "土地の使われ方（km²）：" + "・".join(f"{lb_} {area_[k_]:.0f}" for k_, lb_ in (("urban", "市街地"), ("residential", "住宅地"), ("industrial", "工場地帯"), ("green", "緑地"), ("farm", "田畑"), ("forest", "森林")))))
    return F, checks
