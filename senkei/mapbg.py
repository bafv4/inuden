"""平面図の地図（海・川・山・台地・街・地名）を、線路の平面の線と senkei.toml の [map] から作る（2026-11-29 本人「線形図を地図っぽくしてください」）。

形はすべて図形（多角形・折れ線、キロメートルの座標）。make_senkei.py が平面図の座標へ移して描く。拡大しても粗くならない。
乱数は使わない（sin で揺らす）ので、何度書き出しても同じ形になる。線路から離れた所の形はすべて仮定。
- 海：軒屋の線の端の先 coast_offset km に、線路の向きに直角な海岸線を引き、その先を海にする。
- 山：本線の mountain_from km から先の両側に、谷（valley km）を残して丸い山を重ね、3段の色で高さを見せる。トンネルの上には、線路に直角に延びる尾根を置く。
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

    F = {"sea": None, "mtn": [[], [], []], "plateau": [], "town_core": [], "town": [], "rivers": [], "labels": [], "boundary": {"city": [], "ward": []}, "jr": [], "yard": [], "jrstn": [], "coastfill": [], "port": [], "breakwater": [], "island": [], "subway": [], "airport": []}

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

    # ---- 山（本線の mountain_from から先の両側。谷を残す）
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
                if rr > 0.12: F["mtn"][ti].append(blob(c, rr, n=24, ph=k * 3.1 + side + ti))
            if j % 2 == 0:
                for fi, (r, off) in enumerate(foot):
                    ramp = min(1.0, (k - k0) / 3.0 + 0.3)
                    rr = r * ramp * (1 + 0.25 * math.sin(k * 1.3 + side * 0.7 + fi))
                    oo = off * (1 + 0.15 * math.sin(k * 1.9 + side + fi))
                    c = (p[0] + nr[0] * side * oo, p[1] + nr[1] * side * oo)
                    rr = min(rr, near(c, rr + val + 0.4) - val - 0.2)
                    if rr > 0.2: F["mtn"][0].append(blob(c, rr, n=24, ph=k * 2.3 + side + fi))
        k += 0.4; j += 1

    # ---- トンネルの上の尾根（線路に直角に延びる）
    hills = []
    for L, lname in ((M, "本線"), (H, "蓮木線")):
        for a, b, kind, name in L.works:
            if kind != "トンネル": continue
            c, t = lines[lname].at((a + b) / 2); half = (b - a) / 2
            for ti, (fa, fb) in enumerate(((1.0, 1.0), (0.75, 0.72), (0.5, 0.45))):
                el = ellipse(c, t, (half + 0.3) * fa, 1.7 * fb, ph=a)
                F["mtn"][ti].append(el)
                if ti == 2: hills.append((name, el, a, b, lname))
    ok = True
    for name, el, a, b, lname in hills:
        p, _ = lines[lname].at((a + b) / 2); ok &= inside(el, p)
    checks.append((ok, "地図", f"トンネル {len(hills)}本がどれも丘（尾根）の下にある"))

    # ---- 台地・街
    for s in cfg.get("plateaus", []):
        lname = "本線" if s in M.km else "蓮木線"; p, _ = stp(lname, s)
        F["plateau"].append(blob(p, 1.05, ph=len(s)))
    R = {"A": 0.95, "B": 0.75, "C": 0.55, "D": 0.35, "E": 0.18}
    for s, cls in cfg["town"].items():
        lname = "本線" if s in M.km else "蓮木線"; p, _ = stp(lname, s)
        F["town_core" if cls in "AB" else "town"].append(blob(p, R[cls], n=28, wob=0.15, ph=ord(s[0]) % 7))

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

    def flow(p0, h0, target, nm, D0=1.4):
        """p0 から h0 の向きに出て、線路をよけながら target（海岸の点）へ。海に入るか、ほかの川に合流したら止める"""
        pts = [p0]; h = unit(h0); s_ = 0.0; ph = phase(nm); joined = False
        while s_ < 160:
            p = pts[-1]
            if s_ < 0.6: want = h0
            else:
                want = unit((target[0] - p[0], target[1] - p[1]))
                dd, q = nearest_line(p, D0)
                if q is not None and dd < D0:
                    k_ = (D0 - dd) / D0 * 2.6; want = unit((want[0] + (p[0] - q[0]) / dd * k_, want[1] + (p[1] - q[1]) / dd * k_))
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

    def trace(p0, h0, length, nm):
        pts = [p0]; h = unit(h0); s_ = 0.0; ph = phase(nm)
        while s_ < length:
            ang = math.atan2(h[1], h[0]); m_ = ang + math.radians(16) * math.sin(s_ / 0.8 + ph)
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
            dn, joined = flow(p, h, target, nm)
            up = None
            for fac in (1.0, 0.6, 0.35, 0.2):
                up = trace(p, (-h[0], -h[1]), rv["up"] * fac, nm + "u")
                if crosses(up) == 0: break
            c = crosses(dn) + crosses(up)
            pts = up[::-1] + dn[1:]
        else:
            # 奥雲川：線路に沿って谷を流れ、2つの橋梁で渡る（橋梁の外は下流の側、あいだは反対側）
            (l1, a1, b1), (l2, a2, b2) = sorted(bs, key=lambda x: x[1]); k1 = (a1 + b1) / 2; k2 = (a2 + b2) / 2
            A = 0.2 * ds
            def lat(km):
                if k1 <= km <= k2: return -A * math.sin(math.pi * (km - k1) / (k2 - k1))
                dd = abs(km - (k1 if km < k1 else k2)); return A * (1 - math.exp(-dd / 0.4))
            kd, ku = M.km["犬塚"] + 1.0, M.km["霧里"] - 0.2
            along = []; kk = kd
            while kk <= ku:
                p, t = PM.at(kk); nr = right(t); along.append((p[0] + nr[0] * lat(kk), p[1] + nr[1] * lat(kk))); kk += STEP
            p, t = PM.at(kd); nr = right(t); h = (nr[0] * ds, nr[1] * ds)
            dn, joined = flow(along[0], h, target, nm)
            p, t = PM.at(ku); nr = right(t)
            up = trace(along[-1], (nr[0] * ds, nr[1] * ds), rv["up"], nm + "u")
            pts = up[::-1] + along[::-1][1:-1] + dn
            c = crosses(dn) + crosses(up)
            flips = [kk for kk in [kd + i * STEP for i in range(int((ku - kd) / STEP))] if lat(kk) * lat(kk + STEP) < 0]
            c += sum(1 for f in flips if not any(a <= f + STEP / 2 <= b or a <= f <= b for _, a, b in bs))
        checks.append((c == 0, "地図", f"{nm}が線路と交わるのは橋梁（{'・'.join(rv['bridges'])}）の所だけ" + ("" if c == 0 else f"（ほかに {c}か所）")))
        if rv.get("join"):
            checks.append((joined == rv["join"], "地図", f"{nm}が{rv['join']}に合流する（合流した先：{joined or 'なし'}）"))
        else:
            checks.append((bool(joined) or seaside(dn[-1]), "地図", f"{nm}が東の海にそそぐ（" + (f"{joined}に合流して" if joined else "そのまま") + "海へ）"))
        add_river_pts(pts, nm); drawn[nm] = pts
        F["rivers"].append((nm, wkm, pts))
        lp = dn[min(len(dn) - 1, int(1.5 / STEP))]
        F["labels"].append((nm, "river", lp))

    # ---- 経路を決めた川（2026-11-29 本人「この経路で境川の支流を作って」、地図に赤線を描いた画像）
    # path＝通る所（本線の from_km の所から東へ・北へ km）。上流の端は join の川のいちばん近い点に合わせ、下流の端は海へ。
    # 折れ線を Chaikin でなめらかにし、川らしく少し蛇行させる
    for sm in cfg.get("stream", []):
        nm = sm["name"]; o_, _ = PM.at(sm.get("from_km", 0.0))
        P = [(o_[0] + e, o_[1] + n_) for e, n_ in sm["path"]]
        P[0] = min(drawn[sm["join"]], key=lambda q: (q[0] - P[0][0]) ** 2 + (q[1] - P[0][1]) ** 2)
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
    F["jr"] = []; F["yard"] = []; jrst = {}      # jrst：JR の駅名 → (位置, その先の線の向き)
    for jr in sorted(cfg.get("jr", []), key=lambda j: j["kind"] == "branch"):
        if jr["kind"] == "branch":
            # 支線：本線の JR の駅から分かれて toward の向きへ（2026-11-29 本人「蓮川駅から内陸方面へ分岐してそのまま西側へ」）
            p0, h0 = jrst[jr["from_station"]]
            tw = unit(tuple(jr["toward"])); best = None
            # 山地を避ける（2026-11-29 本人「奥雲山地を南に迂回するように」）：山の丸（裾野まで）に 0.4km の余白を足したもの
            avoid = []
            if jr.get("avoid_mountains"):
                for tier in F["mtn"]:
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
            if avoid: checks.append((nm_in == 0, "地図", f"{jr['name']}が奥雲山地の中を通らない（南に回る）" + ("" if nm_in == 0 else f"（山の中の点 {nm_in}）")))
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
            f1 = run(p, v, rot(v, bend)); vb = (-v[0], -v[1]); f0 = run(p, vb, rot(vb, bend))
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
        if jr.get("station"): F["jrstn"].append((jr["station"] + "駅", p, True))
        for key, path_ in (("stops_fwd", f1), ("stops_back", f0)):
            for dkm, nm_, *fl in jr.get(key, []):
                i = int(round(dkm / 0.1))
                if i < len(path_) - 3 and not seaside(path_[i]):
                    jn = "junction" in fl
                    F["jrstn"].append((nm_ + ("駅" if jn else ""), path_[i], jn))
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
        for q in pts[::2]: stamp(q, max(CELL * 0.8, wkm / 2 + 0.05), 40.0)
    for tier_i, add in ((0, 1.6), (1, 2.6), (2, 4.0)):
        for poly in F["mtn"][tier_i]:
            cxm = sum(q[0] for q in poly) / len(poly); cym = sum(q[1] for q in poly) / len(poly)
            rm = max(math.hypot(q[0] - cxm, q[1] - cym) for q in poly) * 0.8
            stamp((cxm, cym), rm, add)
    labels_ = []; lab_of = {}; seeds = []
    RLIM = {"市": 7.0, "町": 6.0, "村": 7.5}
    for st, mu in cfg.get("muni", {}).items():
        lname = "本線" if st in M.km else "蓮木線"; p, _ = stp(lname, st)
        if mu not in lab_of: lab_of[mu] = len(labels_); labels_.append(mu)
        seeds.append((p, lab_of[mu], RLIM.get(mu.partition("/")[0][-1], 6.0)))
    # 駅のない区の種（川の合流点・河口、または駅から離した所）
    rng = cfg.get("muni_range", {})
    seeds = [(p, lb, rng.get(labels_[lb].partition("/")[0], R)) for p, lb, R in seeds]
    rivers_ = {nm: pts for nm, _, pts in F["rivers"]}
    for wd in cfg.get("ward", []):
        if "jr_station" in wd:
            q = next(p_ for nm_, p_, _ in F["jrstn"] if nm_ == wd["jr_station"])
        elif "coast_t" in wd:
            tt = wd["coast_t"] * sR; q = (C0[0] + n[0] * tt + d[0] * (wig(tt) - wd["inland"]), C0[1] + n[1] * tt + d[1] * (wig(tt) - wd["inland"]))
        elif "river" in wd:
            P = rivers_[wd["river"]]
            if wd["where"] == "join": q = P[-1]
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
    k_out = 0; yy = box[2] + 4
    while yy < box[3]:
        xx = box[0] + 4 + (3 if int((yy - box[2]) / 9) % 2 else 0)
        while xx < box[1]:
            q = (xx, yy)
            if not seaside(q) and min(math.hypot(q[0] - s_[0], q[1] - s_[1]) for s_ in stpts) > 8.5:
                mu = f"他{k_out}"; lab_of[mu] = len(labels_); labels_.append(mu); seeds.append((q, lab_of[mu], 1e9)); k_out += 1
            xx += 9.0
        yy += 9.0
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
    checks.append((all(lab[int((p[0] - box[0]) / CELL)][int((p[1] - box[2]) / CELL)] == lb for p, lb, R in seeds if not labels_[lb].startswith("他")),
                   "地図", f"どの駅も自分の所在地の市町村・区の中にある（市町村の土地 {nm_in * CELL * CELL:.0f}km²、外側の市町村 {k_out}）"))

    # ---- 沿岸部：港・埋め立て地・島（2026-11-29 本人「沿岸部に港や埋め立て地・島を作って」）。海岸線に沿った位置 t は北を＋
    coastpt = lambda t, off=0.0: (C0[0] + n[0] * t * sR + d[0] * (wig(t * sR) + off), C0[1] + n[1] * t * sR + d[1] * (wig(t * sR) + off))
    def straight(t, D): return (C0[0] + n[0] * t * sR + d[0] * D, C0[1] + n[1] * t * sR + d[1] * D)
    mouths = []
    for nm_, _, P in F["rivers"]:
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
                F["coastfill"].append(poly)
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
                F["coastfill"].append([coastpt(t, -0.05) for t in ts] + [straight(t1_, D0 + 0.15), straight(t0_, D0 + 0.15)])   # 岸壁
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
        if any(inside(P_, p) for P_ in F["mtn"][1] + F["mtn"][2] for p in samp): hit.append("山")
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
        hit = []; sea_ = [seaside(p) for p in mid]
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
        if any(inside(P_, p) for P_ in F["mtn"][1] + F["mtn"][2] for p in mid[::3]): hit.append("山")
        if not rd.get("bridge") and any(inside(G_, p) for _, A_ in F["airport"] for G_ in A_.get("ground", []) for p in mid): hit.append("空港")   # 連絡道は空港に入るので見ない
        xk = []
        for lname, (xs__, P__) in full.items():
            for i in range(0, len(P__) - 4, 4):
                for a_, b_ in zip(P, P[1:]):
                    if seg_cross(a_, b_, P__[i], P__[i + 4]): xk.append((lname, xs__[i], a_))
        near = sorted((math.hypot(q[0] - p_[0], q[1] - p_[1]), n_) for _, _, q in xk for n_, p_ in stq)[:1]
        jn = min(((math.hypot(q[0] - p_[0], q[1] - p_[1]), n_) for n_, p_, _ in F["jrstn"] for q in P[::2]), default=(9, ""))
        if near and near[0][0] < 0.3: hit.append(f"{near[0][1]}駅の近くで犬電と交わる")
        if jn[0] < 0.3: hit.append(f"{jn[1]}に近い")
        L_ = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(P, P[1:]))
        checks.append((not hit, "地図", f"{nm}（{L_:.0f}km）が" + ("山にかからず" if rd.get("bridge") else "海・山・空港にかからず") + f"、犬電とは駅から離れた所で立体で交わる（" + ("・".join(f"{l_} {k__:.2f}km" for l_, k__, _ in xk) or "交わらない") + "）" + (f"。連絡橋 {bl:.1f}km で島へ渡る" if rd.get("bridge") else "") + (f"（{'・'.join(hit)}）" if hit else "")))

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
    return F, checks
