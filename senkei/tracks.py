"""配線図（犬村電鉄 線路配線図.html）の線路・分岐・ホーム・車止めを、線形の案の平面図の上に置き直す。

配線図は縦＝線の進む向き（駅の付近を伸ばした模式図）、横＝線路の並び。ここでは
- 縦：駅ごとに、その駅の図形が届く範囲を「駅の窓」とし、窓の中は 1単位＝SCALE m（ホーム100単位＝150m）で、
  窓と窓のあいだは駅のキロ程に合うように伸び縮みさせる（隣の窓と重なるときは窓の縮尺を詰める）。
- 横：本線は x＝530、蓮木線は x＝130 が中心。中心から20単位（上下線）までは 1単位＝0.1m（線路の間隔4m）、
  その外は 1単位＝LAT_OUT m（ホームや副本線の幅）。右（x が大きい）が下り方向に進んで右。
- 蓮木線の分かれ目：本線の図の中の蓮木線（内側2線）は、左へ斜めに出る所で切り、そこから蓮木線の図の始まりまでは、
  蓮木線の平面の線の左右 2m に2線を引く。
戻り値はキロ程と横の位置（m）の点の列で、平面図の座標へは make_senkei.py が中心線に沿って置く。
"""
import math, re

SCALE = 1.5          # 駅の窓の中の 1単位（m）
LAT_IN = 0.1         # 中心から20単位まで（m/単位）
LAT_OUT = 0.2        # その外（m/単位）
STEP = 0.01          # 長い線を区切る長さ（km）
CONV = {}            # 学院前の下り方で、本線の外側2線が内側へ戻る所（本線のキロ程）。make_senkei.py の detail が、蓮木線が上り本線を
                     # くぐり終わる所の先へずらす（2026-11-29 本人「蓮木線の線形は引き直して」。配線図では蓮木線が斜めに出てすぐ本線が
                     # 戻るが、平面の線では蓮木線は本線の上下線のあいだを地上まで下りてからくぐるので、本線はそこまで外側を通る）
FRAME = {"本線": 530.0, "蓮木線": 130.0}
# 車庫は配線図では場所の都合で駅の横に折りたたんで描かれているので、駅の窓の計算から外し、別に置く。
# box＝配線図の中の範囲 (x0, x1, y0, y1)、anchor＝車庫の頭（図形のいちばん上）を置く配線図の y（None なら図形のまま）。
# 犬塚車庫は配線図の説明「引上線の3線目の先から入出庫線が分かれる」に合わせ、引上線の終わり（y 8551）の先に置く。
DEPOTS = [("犬塚車庫", (150, 450, 7600, 8100), 8561.0), ("就島車庫", (260, 520, 4320, 4700), None)]
# 配線図に描かれていない入出庫線：(車庫, 配線図の上のつなぐ元の点, 車庫の図形の中のつなぐ先の点)。つなぐ元の車止めは外す
LINKS = [("犬塚車庫", (430.0, 8551.0), (444.0, 7674.0))]
DSCALE = 0.8         # 車庫の中の縦の 1単位（m）。留置線が約230mになる（8両＋ゆとり）。仮定


def _num(a, k):
    m = re.search(r'\b' + k + r'="([-\d.]+)"', a)
    return float(m.group(1)) if m else None


def parse(path):
    s = open(path, encoding="utf-8").read()
    big = max(re.findall(r"<svg.*?</svg>", s, flags=re.S), key=len)
    labels = [(float(m.group(1)), float(m.group(2)), m.group(3)) for m in
              re.finditer(r'<g transform="translate\(([\d.]+),([\d.]+)\)">.*?class="st-name"[^>]*>([^<]+)<', big)]
    els = []
    for m in re.finditer(r'<(polyline|rect|line)\b([^>]*)/?>', big):
        t, a = m.group(1), m.group(2)
        c = re.search(r'class="([^"]+)"', a)
        c = c.group(1) if c else ""
        if c not in ("main", "side", "depot", "hasu", "hside", "plat", "stop", "shed"): continue
        if t == "polyline":
            P = [tuple(map(float, p.split(","))) for p in re.search(r'points="([^"]+)"', a).group(1).split()]
            els.append((c, "line", P))
        elif t == "line":
            els.append((c, "line", [(_num(a, "x1"), _num(a, "y1")), (_num(a, "x2"), _num(a, "y2"))]))
        else:
            x, y, w, h = _num(a, "x"), _num(a, "y"), _num(a, "width"), _num(a, "height")
            els.append((c, "rect", [(x, y), (x + w, y + h)]))
    gaps = [(float(m.group(1)), float(m.group(2))) for m in re.finditer(r'<text class="gap-km" x="([\d.]+)" y="([\d.]+)"', big)]
    return labels, els, gaps


def lateral(x, c):
    d = x - c; a = abs(d)
    return math.copysign(min(a, 20) * LAT_IN + max(a - 20, 0) * LAT_OUT, d)


def mapper(stations, feats, bounds):
    """stations＝[(y, km)]（並び順）、feats＝その線の図形の点の y、bounds＝駅と駅の境目の y（配線図の駅間の距離の数字の位置）。
    駅の窓は、境目と境目のあいだにあるその駅の図形が届く範囲（前後で別々の長さ）。y → km の関数"""
    ys = [y for y, _ in stations]; bounds = sorted(bounds)
    lo = [40.0] * len(stations); hi = [40.0] * len(stations)
    for fy in feats:
        i = sum(1 for b in bounds if b < fy)              # 何番目の駅の区切りに入るか
        if i >= len(ys): i = len(ys) - 1
        if fy < ys[i]: lo[i] = max(lo[i], ys[i] - fy + 5)
        else: hi[i] = max(hi[i], fy - ys[i] + 5)
    sc = [SCALE] * len(stations)
    for _ in range(30):                         # 隣の窓とキロ程で重ならないように縮尺を詰める
        ok = True
        for i in range(len(stations) - 1):
            k0, k1 = stations[i][1], stations[i + 1][1]
            a = hi[i] * sc[i] / 1000; b = lo[i + 1] * sc[i + 1] / 1000; room = (k1 - k0) - 0.02
            if a + b > room + 1e-9:
                f = room / (a + b); sc[i] *= f; sc[i + 1] *= f; ok = False
        if ok: break
    bp = []
    for (y, k), l, h, s in zip(stations, lo, hi, sc):
        bp += [(y - l, k - l * s / 1000), (y + h, k + h * s / 1000)]

    def f(y):
        if y <= bp[0][0]: return bp[0][1] + (y - bp[0][0]) * sc[0] / 1000
        if y >= bp[-1][0]: return bp[-1][1] + (y - bp[-1][0]) * sc[-1] / 1000
        for (ya, ka), (yb, kb) in zip(bp, bp[1:]):
            if ya <= y <= yb: return ka + (kb - ka) * (y - ya) / (yb - ya) if yb > ya else ka
        return bp[-1][1]
    return f, list(zip(lo, hi, sc))


def build(path, km_main, km_hasu, hasu_root="学院前"):
    """戻り：shapes＝[(線, 分類, 'line'|'poly', [(km, 横m), ...])]"""
    labels, els, gaps = parse(path)
    main_st = [(y, km_main[n]) for x, y, n in labels if x > 500 and n in km_main]
    y_root = [y for x, y, n in labels if n == hasu_root and x > 500][0]
    hasu_lab = [(y, km_hasu[n]) for x, y, n in labels if x < 400 and n in km_hasu]
    y_h0 = min(y for y, _ in hasu_lab) - 100 if hasu_lab else 0
    hasu_st = [(y_root, 0.0)] + sorted(hasu_lab)
    y_h1 = max(y for y, _ in hasu_lab) + 300

    def frame_of(c, P):
        if c in ("hasu", "hside", "plat", "stop", "depot", "main") and max(p[0] for p in P) <= 260 and min(p[1] for p in P) >= y_h0 - 20 and max(p[1] for p in P) <= y_h1:
            return "蓮木線"
        return "本線"

    # 本線の図の中の蓮木線は、左へ斜めに出る所で切る
    cut = []; y_join = None
    for c, k, P in els:
        if c == "hasu" and frame_of(c, P) == "本線" and min(p[0] for p in P) < 460:
            Q = [P[0]]
            for p in P[1:]:
                if p[0] < 460: break
                Q.append(p)
            y_join = max(y_join or 0, Q[-1][1]); cut.append((c, k, Q))
        else:
            cut.append((c, k, P))
    els = cut
    y_hasu_start = min((min(p[1] for p in P) for c, k, P in els if frame_of(c, P) == "蓮木線"), default=None)

    def depot_of(c, P):
        if c not in ("depot", "shed", "stop"): return None
        for name, (x0, x1, y0, y1), anchor in DEPOTS:
            if all(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in P): return (name, anchor)
        return None
    dtop = {}
    for c, k, P in els:
        d = depot_of(c, P)
        if d: dtop[d[0]] = min(dtop.get(d[0], 1e9), min(p[1] for p in P))

    feats = {"本線": [], "蓮木線": []}
    for c, k, P in els:
        if depot_of(c, P): continue
        fr = frame_of(c, P)
        if c in ("main", "hasu") and all(abs(a[0] - b[0]) < 1e-6 for a, b in zip(P, P[1:])):
            continue                                   # まっすぐ続くだけの線は窓を広げない
        feats[fr] += [p[1] for p in P]
    fm, _ = mapper(main_st, feats["本線"], [y for x, y in gaps if x > 300])
    # 学院前の下り方で本線の外側2線が内側へ戻る所（蓮木線を切った所より先で、x が外から中へ戻る線分）
    CONV.clear()
    if y_join is not None:
        for c, k, P in els:
            if c != "main" or frame_of(c, P) != "本線": continue
            for (xa, ya), (xb, yb) in zip(P, P[1:]):
                if ya > y_join and abs(xa - FRAME["本線"]) > 30 and abs(xb - FRAME["本線"]) <= 20 and ya < y_join + 400:
                    CONV.update(ks=fm(y_join), ka=fm(ya), kb=fm(yb))
    fh, _ = mapper(hasu_st, [y for y in feats["蓮木線"] if y >= y_h0 - 20], [y for x, y in gaps if x < 300])
    F = {"本線": fm, "蓮木線": fh}

    shapes = []
    for c, k, P in els:
        fr = frame_of(c, P); f = F[fr]; cx = FRAME[fr]
        d = depot_of(c, P)
        if d:
            fr = "本線"; cx = FRAME[fr]; top = dtop[d[0]]; k0 = fm(d[1] if d[1] is not None else top)
            f = (lambda k0, top: (lambda y: k0 + (y - top) * DSCALE / 1000))(k0, top)
        if k == "rect":
            (x0, y0), (x1, y1) = P
            ka, kb = f(y0), f(y1); n = max(1, int(abs(kb - ka) / STEP))
            side_a = [(ka + (kb - ka) * i / n, lateral(x0, cx)) for i in range(n + 1)]
            side_b = [(ka + (kb - ka) * i / n, lateral(x1, cx)) for i in range(n, -1, -1)]
            shapes.append((fr, c, "poly", side_a + side_b))
            continue
        Q = []
        for (xa, ya), (xb, yb) in zip(P, P[1:]):
            ka, kb = f(ya), f(yb); n = max(1, int(abs(kb - ka) / STEP))
            for i in range(n + (1 if (xb, yb) == P[-1] else 0)):
                t = i / n
                Q.append((ka + (kb - ka) * t, lateral(xa + (xb - xa) * t, cx)))
        if len(P) == 1: continue
        if not Q or Q[-1] != (f(P[-1][1]), lateral(P[-1][0], cx)): Q.append((f(P[-1][1]), lateral(P[-1][0], cx)))
        shapes.append((fr, c, "line", Q))

    # 入出庫線を足し、つなぐ元の車止めを外す
    for name, (sx, sy), (dx, dy) in LINKS:
        top = dtop[name]; anchor = [a for n, _, a in DEPOTS if n == name][0]
        kd = fm(anchor if anchor is not None else top) + (dy - top) * DSCALE / 1000
        ks = fm(sy); n = max(1, int(abs(kd - ks) / STEP))
        la, lb = lateral(sx, FRAME["本線"]), lateral(dx, FRAME["本線"])
        shapes.append(("本線", "depot", "line", [(ks + (kd - ks) * i / n, la + (lb - la) * i / n) for i in range(n + 1)]))
        stop_k, stop_l = fm(sy), lateral(sx, FRAME["本線"])
        shapes = [sh for sh in shapes if not (sh[1] == "stop" and abs(sh[3][0][0] - stop_k) < 1e-6 and min(abs(q[1] - stop_l) for q in sh[3]) < 2)]
    # 分かれ目の2線（本線の図で切った所から、蓮木線の図の始まりまで）
    if y_join is not None and y_hasu_start is not None:
        a = fm(y_join) - km_main[hasu_root]; b = fh(y_hasu_start)
        if b > a:
            n = max(1, int((b - a) / STEP))
            for lat in (-2.0, 2.0):
                shapes.append(("蓮木線", "hasu", "line", [(a + (b - a) * i / n, lat) for i in range(n + 1)]))
    return shapes
