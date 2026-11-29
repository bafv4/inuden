"""犬電の線形の案（senkei/senkei.toml）を検査し、平面図・縦断図・曲線の表・所要時間への影響（参考）のページを書き出す。

使い方（犬電のフォルダで）: python senkei/make_senkei.py   → senkei/senkei.html
駅とキロ程・車両の性能・停車駅は dia2/inuden.toml から読む。ダイヤ（dia2/）はここからは何も書き換えない。
所要時間は dia2/runtime.py の計算をそのまま使い、制限速度を位置ごとにし、勾配の分だけ加速度を増減したもの。
曲線も勾配もない状態で dia2/runtime.py と同じ値になることを、計算した区間すべてで確かめてから比べる。
"""
import math, os, sys, tomllib, html

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "dia2")); sys.path.insert(0, HERE)
from config import Config          # noqa: E402
from runtime import Runtime        # noqa: E402

S = tomllib.load(open(os.path.join(HERE, "senkei.toml"), "rb"))
CFG = Config.load(os.path.join(ROOT, "dia2", "inuden.toml"))
RT = Runtime(CFG)
R_ = S["rules"]; Z = S["station_zone"]
K = R_["G"] / 127.1                  # カント C(mm) = K·V²/R（V km/h・R m）。C/G = v²/(gR) から
GK = 9.80665 * 3.6 / 1000            # 勾配1‰ が加速度に効く分（km/h/s）

LINES = {ln["name"]: ln for ln in S["line"]}
DLINES = {ln["name"]: ln for ln in CFG.raw["line"]}
CHECKS = []                          # (ok, 区分, 文)
CROSS = {}                           # 学院前で蓮木線が上り本線の下をくぐる所


def check(ok, kind, msg): CHECKS.append((bool(ok), kind, msg))


def interp(pts, x):
    if x <= pts[0][0]: return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1: return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 > x0 else y1
    return pts[-1][1]


def grade_at(pts, x):
    """x の所の勾配（‰、キロ程が増える向きに上りが正）"""
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x < x1: return (y1 - y0) / (x1 - x0)
    return 0.0


def floor5(v): s = R_["speed_step"]; return int(v // s * s)


# ---------------------------------------------------------------- 線ごとの下ごしらえ
class Line:
    def __init__(self, ln):
        self.ln = ln; self.name = ln["name"]
        d = DLINES[self.name]
        self.st = [(n, k) for n, k in d["stations"]]
        self.km = dict(self.st)
        names = [n for n, _ in self.st]
        self.single = [(self.km[a], self.km[b]) for a, b in d.get("single", [])]
        self.vmax = d["max_speed"]; self.vsingle = d.get("single_speed", d["max_speed"])
        extra = [tuple(p) for p in ln["rail"]]; self.ground = [tuple(p) for p in ln["ground"]]
        self.x0 = extra[0][0]; self.x1 = extra[-1][0]
        # 駅の範囲（平ら・直線にする所）
        self.zones = {}
        for n, k in self.st:
            tok = ln.get("stations", {}).get(n, "").split()
            up = dn = Z["platform"] / 2
            if "4線" in tok or "交換" in tok: up += Z["turnout"]; dn += Z["turnout"]
            if "終端上" in tok: up = Z["platform"] / 2 + Z["end"]
            if "終端下" in tok: dn = Z["platform"] / 2 + Z["end"]
            if "分岐上" in tok: up += Z["turnout"]
            if "分岐下" in tok: dn += Z["turnout"]
            if "8上" in tok: up += Z["siding"]
            if "8下" in tok: dn += Z["siding"]
            self.zones[n] = (k - up / 1000, k + dn / 1000)
        # レール面：駅の範囲とその前後 vc_margin は駅の高さで平ら、あいだは途中の点と直線で結ぶ
        m = R_["vc_margin"] / 1000; pts = list(extra)
        for n, h in ln["heights"].items():
            a, b = self.zones[n]
            pts += [(max(self.x0, a - m), h), (min(self.x1, b + m), h)]
        pts.sort()
        for p, q in zip(pts, pts[1:]):
            if q[0] - p[0] < 1e-9 and abs(q[1] - p[1]) > 1e-9:
                raise SystemExit(f"{self.name} {p[0]}km に高さが2つ（{p[1]}・{q[1]}）")
        self.rail = [p for i, p in enumerate(pts) if i == 0 or p[0] - pts[i - 1][0] > 1e-9]
        miss = [n for n, _ in self.st if n not in ln["heights"]]
        if miss: raise SystemExit(f"{self.name} 高さのない駅：{miss}")
        # 曲線
        self.curves = []
        for s, e, r, side, *_ in ln["curves"]:
            vline = self.vline((s + e) / 2)
            cant = min(R_["cant_max"], max(0, math.ceil((K * vline ** 2 / r - R_["cant_deficiency"]) / 5) * 5))
            vlim = floor5(math.sqrt((cant + R_["cant_deficiency"]) * r / K))
            tc = max(R_["tc_min"], cant * R_["tc_per_cant"])
            L = (e - s) * 1000
            self.curves.append(dict(s=s, e=e, r=r, side=side, cant=cant, tc=tc, L=L,
                                    lim=vlim if vlim < vline else None, vline=vline,
                                    theta=max(0.0, (L - tc) / r)))
        self.works = [tuple(w) for w in ln.get("works", [])]
        self.coarse = [tuple(c) for c in ln["coarse"]]

    def vline(self, x):
        return self.vsingle if any(a <= x <= b for a, b in self.single) else self.vmax

    def curve_lim(self, x, down):
        """x にいる列車の頭が受ける曲線の制限（編成の最後尾が抜けるまで続く）"""
        tl = R_["train_length"] / 1000; v = 999
        for c in self.curves:
            if c["lim"] is None: continue
            a, b = (c["s"], c["e"] + tl) if down else (c["s"] - tl, c["e"])
            if a <= x <= b: v = min(v, c["lim"])
        return v

    def structure(self, x):
        """その位置の構造：地下・トンネル・橋梁・高架・盛土・切取・地平"""
        for a, b, kind, _ in self.works:
            if a <= x <= b: return {"川の下": "地下"}.get(kind, kind)
        for a, b, kind, _ in self.coarse:
            if a <= x < b and kind in ("地下", "高架"): return kind
        d = interp(self.rail, x) - interp(self.ground, x)
        return "盛土" if d > 1.5 else ("切取" if d < -1.5 else "地平")


LN = {n: Line(ln) for n, ln in LINES.items()}


# ---------------------------------------------------------------- 検査
def run_checks():
    for L in LN.values():
        nm = L.name
        # 駅の範囲が線の端の中にあるか
        for n, (a, b) in L.zones.items():
            if nm == "蓮木線" and n == "学院前": pass
            check(L.x0 <= a + 1e-9 and b <= L.x1 + 1e-9, "範囲", f"{nm} {n} の駅の範囲 {a:.3f}〜{b:.3f}km が線の端（{L.x0}〜{L.x1}km）の中")
        # 曲線
        cs = sorted(L.curves, key=lambda c: c["s"])
        for c in cs:
            tag = f"{nm} {c['s']:.2f}〜{c['e']:.2f}km R{c['r']}"
            check(c["r"] >= R_["radius_min"], "曲線", f"{tag}：半径 ≥ {R_['radius_min']}m")
            check(c["L"] >= 2 * c["tc"], "曲線", f"{tag}：緩和曲線（{c['tc']:.0f}m×2）が曲線の長さ（{c['L']:.0f}m）に入る")
            for n, (a, b) in L.zones.items():
                if c["s"] < b and a < c["e"]:
                    check(False, "曲線", f"{tag}：{n} の駅の範囲（{a:.3f}〜{b:.3f}km）にかかる")
        for c, d in zip(cs, cs[1:]):
            check((d["s"] - c["e"]) * 1000 >= R_["tangent_min"], "曲線", f"{nm} {c['e']:.2f}km と {d['s']:.2f}km の曲線の間の直線 ≥ {R_['tangent_min']}m")
        # 勾配
        pts = L.rail
        check(all(b[0] > a[0] for a, b in zip(pts, pts[1:])), "勾配", f"{nm} 勾配の変わる点のキロ程が順に並ぶ")
        gmax = max(abs(grade_at(pts, (a[0] + b[0]) / 2)) for a, b in zip(pts, pts[1:]))
        check(gmax <= R_["grade_max"] + 1e-9, "勾配", f"{nm} 最急勾配 {gmax:.1f}‰ ≤ {R_['grade_max']}‰")
        for n, (a, b) in L.zones.items():
            g = max(abs(grade_at(pts, a + (b - a) * t)) for t in (0.001, 0.25, 0.5, 0.75, 0.999))
            check(g <= R_["station_grade_max"] + 1e-9, "勾配", f"{nm} {n} の駅の範囲の勾配 {g:.1f}‰ ≤ {R_['station_grade_max']}‰")
        # 縦曲線（勾配の変わる所の前後 T＝R·Δi/2 が駅の範囲・ほかの縦曲線と重ならない）
        vcs = []
        for (xa, ya), (xb, yb), (xc, yc) in zip(pts, pts[1:], pts[2:]):
            di = abs((yc - yb) / (xc - xb) - (yb - ya) / (xb - xa))    # ‰
            if di >= R_["vc_from"]:
                T = R_["vc_radius"] * di / 1000 / 2 / 1000          # km
                vcs.append((xb - T, xb + T, xb, di))
        for a, b, x, di in vcs:
            for n, (za, zb) in L.zones.items():
                if a < zb - 1e-9 and za + 1e-9 < b:
                    check(False, "縦曲線", f"{nm} {x:.3f}km の縦曲線（{di:.0f}‰の変化・前後{(b - a) / 2 * 1000:.0f}m）が {n} の駅の範囲にかかる")
        for (a, b, x, _), (c, d, y, _) in zip(vcs, vcs[1:]):
            check(c >= b - 1e-9, "縦曲線", f"{nm} {x:.3f}km と {y:.3f}km の縦曲線が重ならない")
        check(True, "縦曲線", f"{nm} 縦曲線 {len(vcs)}か所（半径{R_['vc_radius']}m。勾配の変化{R_['vc_from']}‰以上）を検査した")
        # 構造と高さ（端の0.08kmは坑口・取り付けとして除く）
        def samples(a, b):
            n = max(2, int((b - a) / 0.01)); return [a + (b - a) * i / n for i in range(n + 1) if a + 0.08 <= a + (b - a) * i / n <= b - 0.08]
        for a, b, kind, _ in L.coarse:
            if kind == "地下":
                bad = [x for x in samples(a, b) if interp(L.ground, x) - interp(L.rail, x) < 8]
                check(not bad, "構造", f"{nm} 地下 {a}〜{b}km：レール面が地面より8m以上深い" + (f"（浅い所 {bad[0]:.2f}km）" if bad else ""))
            if kind == "高架":
                bad = [x for x in samples(a, b) if interp(L.rail, x) - interp(L.ground, x) < 5]
                check(not bad, "構造", f"{nm} 高架 {a}〜{b}km：レール面が地面より5m以上高い" + (f"（低い所 {bad[0]:.2f}km）" if bad else ""))
        for a, b, kind, name in L.works:
            if kind == "トンネル":
                bad = [x for x in samples(a, b) if interp(L.ground, x) - interp(L.rail, x) < 8]
                check(not bad, "構造", f"{nm} {name}：レール面の上に8m以上の土かぶり" + (f"（薄い所 {bad[0]:.2f}km）" if bad else ""))
            if kind == "橋梁":
                bad = [x for x in samples(a, b) if interp(L.rail, x) - interp(L.ground, x) < 5]
                check(not bad, "構造", f"{nm} {name}：レール面が川より5m以上高い" + (f"（低い所 {bad[0]:.2f}km）" if bad else ""))
        cov = sorted(L.coarse)
        check(abs(cov[0][0] - L.x0) < 1e-9 and abs(cov[-1][1] - L.x1) < 1e-9 and all(abs(p[1] - q[0]) < 1e-9 for p, q in zip(cov, cov[1:])),
              "構造", f"{nm} 区間ごとの構造が線の端から端まで切れ目なく続く")
    # 蓮木線の分かれ目
    H = LN["蓮木線"]; M = LN["本線"]; br = H.ln["branch"]; cu = H.ln["cross"]; over = cu.get("how") == "上"
    k0 = M.km[br["at"]]
    check(abs(interp(H.rail, 0) - interp(M.rail, k0)) < 0.01, "分岐", f"蓮木線の学院前の高さ（{interp(H.rail, 0):.1f}m）が本線の学院前（{interp(M.rail, k0):.1f}m）と同じ")


# ---------------------------------------------------------------- 平面図の座標（曲率を積み上げる）
def plan(L, start=(0.0, 0.0), heading=0.0, x_from=None):
    x_from = L.x0 if x_from is None else x_from
    step = 0.005; xs = []; P = []; px, py = start; h = math.radians(heading); x = x_from
    def kappa(x):
        for c in L.curves:
            if c["s"] <= x <= c["e"]:
                sg = 1 if c["side"] == "右" else -1
                u = (x - c["s"]) * 1000; w = (c["e"] - x) * 1000; tc = c["tc"]
                f = min(1.0, u / tc, w / tc) if tc > 0 else 1.0
                return sg * f / c["r"]
        return 0.0
    while x <= L.x1 + 1e-9:
        xs.append(x); P.append((px, py))
        h += kappa(x + step / 2) * step * 1000
        px += math.sin(h) * step; py += math.cos(h) * step; x += step
    return xs, P, math.degrees(h)


def seg_cross(p, q, r, s):
    def o(a, b, c): return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return o(p, q, r) * o(p, q, s) < 0 and o(r, s, p) * o(r, s, q) < 0


def plan_all():
    M = LN["本線"]; H = LN["蓮木線"]
    xm, pm, _ = plan(M, heading=M.ln.get("start_heading", 0))
    k0 = M.km["学院前"]
    i0 = min(range(len(xm)), key=lambda i: abs(xm[i] - (k0 + H.x0)))
    # 蓮木線は学院前の上り方（−0.4km）の本線の位置・向きから始める
    hx = math.degrees(math.atan2(pm[i0 + 1][0] - pm[i0][0], pm[i0 + 1][1] - pm[i0][1]))
    xh, ph, _ = plan(H, start=pm[i0], heading=hx)
    xm_, pm_ = xm, pm
    # 自分と交わらない・本線と交わらない（分かれ目の1.2kmは除く）
    def selfcross(P, every=4):
        Q = P[::every]
        for i in range(len(Q) - 1):
            for j in range(i + 2, len(Q) - 1):
                if seg_cross(Q[i], Q[i + 1], Q[j], Q[j + 1]): return i
        return None
    for nm, P in (("本線", pm), ("蓮木線", ph)):
        c = selfcross(P); check(c is None, "平面", f"{nm} の平面の形が自分と交わらない")
    # 学院前の下り方：蓮木線が上り本線の下にいる所を平面の線から求め、そこで高さの差を見る
    def offset(p):
        """p の、本線の線からの横の位置（m。進む向きに左が負）と、いちばん近い本線のキロ程"""
        best = None
        for i in range(max(0, i0 - 10), min(len(pm) - 1, i0 + 600)):
            (ax, ay), (bx, by) = pm[i], pm[i + 1]; dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy
            t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2)); qx, qy = ax + t * dx, ay + t * dy
            dist = math.hypot(p[0] - qx, p[1] - qy); sg = 1 if dx * (p[1] - ay) - dy * (p[0] - ax) < 0 else -1
            if best is None or dist < best[0]: best = (dist, sg * dist * 1000, xm[i] + t * (xm[i + 1] - xm[i]))
        return best[1], best[2]
    under = []; right = 0.0; over = H.ln["cross"].get("how") == "上"
    for x, p in zip(xh, ph):
        if x < 0 or x > 1.5: continue
        off, km = offset(p)
        if not under or under[-1][0] < x - 0.006: right = max(right, off)
        if abs(off - R_["up_offset"]) <= R_["cross_half_width"]: under.append((x, km, off))
    under = [u for u in under if u[0] > 0.2]          # 学院前の駅の中（同じ高さで並ぶ所）は除く
    check(bool(under), "分岐", "蓮木線が学院前の下り方で上り本線と立体交差する")
    if under:
        xa_, xb_ = under[0][0], under[-1][0]
        gap = min((interp(H.rail, x) - interp(M.rail, km)) * (1 if over else -1) for x, km, _ in under)
        check(gap >= R_["clearance"], "分岐", f"蓮木線 {xa_:.2f}〜{xb_:.2f}km（本線 {under[0][1]:.2f}〜{under[-1][1]:.2f}km）で上り本線の{'上を越える' if over else '下をくぐる'}：高さの差の最小 {gap:.1f}m ≥ {R_['clearance']}m")
        if over: check(all(H.structure(x) == "高架" for x, _, _ in under), "分岐", "越える所の蓮木線は高架")
        check(all(M.structure(km) == "高架" for _, km, _ in under), "分岐", "交差する所の本線は高架")
        CROSS.update(x0=xa_, x1=xb_, k0=under[0][1], k1=under[-1][1], gap=gap)
    check(right <= 0.5, "分岐", f"蓮木線が交差する所まで本線の右へはみ出さない（右へ最大 {right:.1f}m）")
    Qm = pm[::4]; Qh = [p for p, x in zip(ph, xh) if x > 1.2][::4]
    hit = any(seg_cross(a, b, c, d) for a, b in zip(Qm, Qm[1:]) for c, d in zip(Qh, Qh[1:]))
    check(not hit, "平面", "蓮木線が学院前から1.2kmより先で本線と交わらない")
    return (xm, pm), (xh, ph)


# ---------------------------------------------------------------- 所要時間（dia2/runtime.py の計算を位置ごとの制限・勾配に広げたもの）
def profile(L, ka, kb, base_lims_fn, use):
    """L 線の ka→kb を走る。use＝False なら dia2 と同じ（勾配・曲線なし）。戻り (d, t[], v[], 位置[])"""
    down = kb > ka; Lk = abs(kb - ka); n = max(1, int(round(Lk / RT.dx))); d = Lk / n
    pos = lambda xr: ka + xr if down else ka - xr
    lims = [base_lims_fn((i + 0.5) * d) for i in range(n)]
    if use: lims = [min(l, L.curve_lim(pos((i + 0.5) * d), down)) for i, l in enumerate(lims)]
    gr = [(grade_at(L.rail, pos((i + 0.5) * d)) * (1 if down else -1)) if use else 0.0 for i in range(n)]
    f = [0.0] * (n + 1)
    for i in range(n):
        v = min(f[i], lims[i]); a = RT.accel(v)
        if gr[i]: a = a - GK * gr[i]
        f[i + 1] = min(math.sqrt(max((v / 3.6) ** 2 + 2 * (a / 3.6) * d * 1000, 0.0)) * 3.6, lims[i], lims[i + 1] if i + 1 < n else lims[i])
    b = [0.0] * (n + 1)
    for i in range(n, 0, -1):
        b[i - 1] = min(math.sqrt((b[i] / 3.6) ** 2 + 2 * (RT.brk / 3.6) * d * 1000) * 3.6, lims[i - 1], lims[i - 2] if i >= 2 else lims[i - 1])
    v = [min(f[i], b[i]) for i in range(n + 1)]
    t = [0.0] * (n + 1)
    for i in range(n): t[i + 1] = t[i] + d * 1000 / max((v[i] + v[i + 1]) / 2 / 3.6, 0.05)
    return d, t, v, [pos(i * d) for i in range(n + 1)]


def seg(L, names, use):
    es = [CFG.edge(a, b) for a, b in zip(names, names[1:])]
    bounds = []; s = 0.0
    for e in es: s += e.length; bounds.append(s)
    lims = [e.limit for e in es]
    def base(x):
        for bd, l in zip(bounds, lims):
            if x <= bd: return min(l, RT.vmax)
        return min(lims[-1], RT.vmax)
    d, t, v, P = profile(L, L.km[names[0]], L.km[names[-1]], base, use)
    raw = t[-1]; tot = int(math.ceil(raw * (1 + RT.margin) / RT.rnd - 1e-9)) * RT.rnd
    return tot, raw, v, P


TRIPS = [("各停", "本線", "軒屋", "高島"), ("各停", "本線", "軒屋", "秋田台"), ("各停", "本線", "犬塚", "奥雲温泉"),
         ("急行", "本線", "軒屋", "高島"), ("急行", "本線", "軒屋", "犬塚"), ("快速", "本線", "軒屋", "犬塚"), ("快速", "本線", "犬塚", "奥雲温泉"),
         ("各停", "蓮木線", "学院前", "蓮木市"), ("急行", "蓮木線", "学院前", "蓮木市")]
ENV = {}           # 線 → {"base": {位置: v}, "plan": {...}} の最高速度（両向き・全種別）
SEGMISMATCH = []


def trip(kind, lname, o, dd, use):
    L = LN[lname]; route = CFG.route(o, dd); stop = CFG.stop_pattern(kind, route)
    si = [i for i, s in enumerate(stop) if s]; t = 0; run = 0
    env = ENV.setdefault(lname, {}).setdefault("plan" if use else "base", {})
    for i, j in zip(si, si[1:]):
        names = tuple(route[i:j + 1]); tot, raw, v, P = seg(L, names, use)
        if not use:
            ref = RT.seg(names)[0]
            if ref != tot: SEGMISMATCH.append((names, ref, tot))
        for x, s in zip(P, v):
            k = round(x, 2); env[k] = max(env.get(k, 0), s)
        t += tot; run += tot
        if j != len(route) - 1: t += CFG.dwell(route[j], kind)
    return t, run


def runtimes():
    rows = []
    for kind, lname, o, d in TRIPS:
        for a, b in ((o, d), (d, o)):
            t0, r0 = trip(kind, lname, a, b, False); t1, r1 = trip(kind, lname, a, b, True)
            # dia2 の run で同じ所要になるか（停車時間を含む）
            ref = RT.run(kind, CFG.route(a, b)); tref = ref[-1][0]
            rows.append((kind, a, b, t0, t1, tref))
    return rows


# ---------------------------------------------------------------- ページ
def esc(s): return html.escape(str(s))


def mmss(s):
    s = int(round(s)); return f"{s // 60}:{s % 60:02d}"


ZOOMUI = '<div class="zoomui"><button type="button" data-z="in" aria-label="拡大">＋</button><button type="button" data-z="out" aria-label="縮小">−</button><button type="button" data-z="fit">全体</button></div>'

COLORS = {"地下": "var(--s-under)", "トンネル": "var(--s-tunnel)", "橋梁": "var(--s-bridge)", "高架": "var(--s-via)",
          "盛土": "var(--s-emb)", "切取": "var(--s-cut)", "地平": "var(--s-flat)"}


def simplify(pts, tol):
    """ダグラス・ポーカー法で点を間引く（tol＝許すずれ。画面の座標の単位）。拡大したときの重さを減らすため"""
    if len(pts) < 3 or tol <= 0: return pts
    keep = [False] * len(pts); keep[0] = keep[-1] = True; st = [(0, len(pts) - 1)]
    while st:
        i, j = st.pop(); (ax, ay), (bx, by) = pts[i], pts[j]; dx, dy = bx - ax, by - ay; L = math.hypot(dx, dy) or 1e-12
        best, bi = 0.0, -1
        for k in range(i + 1, j):
            px, py = pts[k]; dd = abs(dy * (px - ax) - dx * (py - ay)) / L
            if dd > best: best, bi = dd, k
        if best > tol: keep[bi] = True; st += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]


SHAPES = []          # 配線図から読んだ線路・ホーム（main で読む）
T_SC = [1.0]         # 平面図の縮尺（座標の単位/km。detail の間引きに使う）
MAPF = {}            # 平面図の地図（海・川・山・街・地名。mapbg.py が作る）


def chunks(pts, size):
    """折れ線を、画面の座標で長さ size ごとの短い折れ線に分ける（つなぎ目の点は両方に入れる）。
    ブラウザは画面の外の図形を飛ばして描けるので、拡大したときに軽くなる（長い1本のままだと、画面の外の破線まで毎回作り直す）"""
    out = []; cur = [pts[0]]; acc = 0.0
    for a_, b_ in zip(pts, pts[1:]):
        cur.append(b_); acc += math.hypot(b_[0] - a_[0], b_[1] - a_[1])
        if acc >= size: out.append(cur); cur = [b_]; acc = 0.0
    if len(cur) > 1: out.append(cur)
    return out


def svg_map(T, sc, minor):
    """地図の地物を平面図の座標で描く。戻り (地図の要素, 地名の pins)。
    重さを減らすため（2026-11-29 本人「拡大すると重い」）、点を間引き（3m）、長い線は約1kmずつ、塗りは1つずつ別の図形にする"""
    if not MAPF: return "", []
    tol = 0.003 * sc         # 3m より小さいずれは間引く
    CH = 1.0 * sc            # 線を分ける長さ（約1km）
    fmt = lambda pts: " L".join(f"{u:.3f},{w:.3f}" for u, w in pts)
    def fills(polys, cls):
        return "".join(f'<path d="M{fmt(simplify([T(p) for p in P], tol))} Z" class="{cls}"/>' for P in polys)
    def lines(pts, cls, extra="", simp=True):
        P = [T(p) for p in pts]
        if simp: P = simplify(P, tol)
        return "".join(f'<path d="M{fmt(c)}" class="{cls}"{extra}/>' for c in chunks(P, CH))
    o = ['<g class="mapbg">']
    o.append(fills(MAPF["plateau"], "m-plateau"))
    for i, tier in enumerate(MAPF["mtn"]):
        o.append(fills(tier, f"m-mtn{i + 1}"))
    o.append(fills(MAPF["town"], "m-town"))
    o.append(fills(MAPF["town_core"], "m-core"))
    for nm, kind, G in MAPF.get("park", []):                     # 城・公園：城は外堀（水）の上に敷地・本丸・天守、公園は緑の上に池
        for key in (("moat", "green", "inner", "keep") if kind == "castle" else ("green", "moat")): o.append(fills(G.get(key, []), f"m-park-{key}"))
    for nm, wkm, pts in MAPF["rivers"]:
        # 川の幅：上流の端（源流）へ向かって細くする。最初の1/4は0.35倍、次の1/4は0.65倍、残りは橋梁の幅
        n = len(pts); cut = [0, n // 4, n // 2, n - 1]
        for (i0, i1), f in zip(zip(cut, cut[1:]), (0.35, 0.65, 1.0)):
            o.append(lines(pts[i0:i1 + 1], "m-river", f' stroke-width="{wkm * f * sc:.3f}"', simp=False))
        o.append(lines(pts, "m-river-line"))
    o.append(f'<path d="M{fmt(simplify([T(p) for p in MAPF["sea"]], tol))} Z" class="m-sea"/>')
    # 境界は川の上に描く（川に沿う境界が見えるように）
    for kind in ("ward", "city"):
        for P in MAPF["boundary"][kind]: o.append(lines(P, f"m-bnd-{kind}"))
    o.append(fills(MAPF["coastfill"], "m-fill")); o.append(fills(MAPF["port"], "m-port")); o.append(fills(MAPF["island"], "m-island"))
    for P in MAPF["breakwater"]: o.append(lines(P, "m-bw", simp=False))
    for nm, A in MAPF.get("airport", []):                         # 空港：敷地・駐機場・誘導路・滑走路・ターミナル
        for key in ("ground", "apron", "taxi", "runway", "building", "terminal"): o.append(fills(A.get(key, []), f"m-apt-{key}"))
    for nm, kind, pts in MAPF.get("road", []):                 # 高速道路：茶色のふちどりの中に黄色の線（鉄道の下に描く）
        o.append(lines(pts, "m-road-case")); o.append(lines(pts, f"m-{kind}"))
    for P in MAPF.get("roadbridge", []):                       # 海の上の連絡橋：ふちを濃くした線を上に重ねる
        o.append(lines(P, "m-road-bridge")); o.append(lines(P, "m-expressway"))
    if MAPF["yard"]: o.append(fills(MAPF["yard"], "m-yard"))
    for nm, kind, pts in MAPF["jr"]:
        o.append(lines(pts, f"m-{kind}")); o.append(lines(pts, f"m-{kind}-dash"))
    o.append(lines(MAPF["coast"], "m-coast"))
    for nm, colr, pts, sts in MAPF.get("agt", []):             # 新交通：濃いふちの中に線の色（あおぼし線は青白）、まん中にふちの色の細い破線（高架の案内軌条）
        fill = MAPF.get("agt_fill", {}).get(nm, colr)
        o.append(lines(pts, "m-agt-case", f' style="stroke:{colr}"')); o.append(lines(pts, "m-agt", f' style="stroke:{fill}"')); o.append(lines(pts, "m-agt-dash", f' style="stroke:{colr}"'))
    for nm, colr, pts, sts in MAPF.get("subway", []):          # 地下鉄：白いふちどりの上に線の色
        o.append(lines(pts, "m-sub-case")); o.append(lines(pts, "m-sub", f' style="stroke:{colr}"'))
    o.append("</g>")
    pins = []
    for nm, colr, pts, sts in MAPF.get("subway", []) + MAPF.get("agt", []):   # 地下鉄・新交通の駅（乗り換えの駅は大きく、名前を常に出す）
        for snm, p, tr in sts:
            u, w = T(p)
            pins.append(f'<circle cx="{u:.1f}" cy="{w:.1f}" r="{4 if tr else 2.8}" class="sub-stn{" tr" if tr else ""}" style="stroke:{colr}" data-x="{u:.4f}" data-y="{w:.4f}"/>')
            pins.append(f'<text x="{u:.1f}" y="{w - 7:.1f}" class="ml ml-substn{"" if tr else " minor"} mid" data-x="{u:.4f}" data-y="{w:.4f}" data-dy="-7">{esc(snm)}</text>')
    for nm, p in MAPF.get("ic", []):       # 高速道路の IC・JCT（大きさを変えない四角の印）
        u, w = T(p)
        pins.append(f'<rect x="{u - 3.2:.1f}" y="{w - 3.2:.1f}" width="6.4" height="6.4" rx="1.2" class="ic" data-x="{u:.4f}" data-y="{w:.4f}" data-dx="-3.2" data-dy="-3.2"/>')
        pins.append(f'<text x="{u:.1f}" y="{w + 4:.1f}" dx="7" class="ml ml-ic minor" data-x="{u:.4f}" data-y="{w:.4f}" data-dy="4">{esc(nm)}</text>')
    for nm, p, main in MAPF["jrstn"]:      # JR の駅（大きさを変えない印）
        u, w = T(p)
        pins.append(f'<circle cx="{u:.1f}" cy="{w:.1f}" r="{4.2 if main else 3}" class="jr-stn" data-x="{u:.4f}" data-y="{w:.4f}"/>')
        pins.append(f'<text x="{u:.1f}" y="{w + 4:.1f}" dx="7" class="ml ml-jrstn{"" if main else " minor"}" data-x="{u:.4f}" data-y="{w:.4f}" data-dy="4">{esc(nm)}</text>')
    for nm, kind, p in MAPF["labels"]:
        u, w = T(p); mn = " minor" if (minor and kind in ("spot", "ward", "river", "jr", "subway", "road", "agt")) else ""
        pins.append(f'<text x="{u:.1f}" y="{w:.1f}" class="ml ml-{kind}{mn} mid" data-x="{u:.4f}" data-y="{w:.4f}" data-dy="0">{esc(nm)}</text>')
    return "".join(o), pins


def place(xp, P, km, lat):
    """中心線（キロ程 xp・座標 P）の km の所から、右へ lat m ずらした座標（km）"""
    st = xp[1] - xp[0]; i = int((km - xp[0]) / st); i = max(0, min(len(xp) - 2, i)); t = (km - xp[i]) / st
    (ax, ay), (bx, by) = P[i], P[i + 1]; dx, dy = bx - ax, by - ay; L = math.hypot(dx, dy) or 1
    cx, cy = ax + dx * t, ay + dy * t
    return cx + dy / L * lat / 1000, cy - dx / L * lat / 1000


def detail(full, T, kmain, khasu):
    lim = {"本線": kmain, "蓮木線": khasu}; o = ['<g class="detail">']
    # 蓮木線が上り本線の下をくぐる形なら、本線を上に描く
    under = LN["蓮木線"].ln.get("cross", {}).get("how", "下") == "下"
    order = {"plat": 0, "shed": 0, "depot": 1, "side": 2, "main": 5 if under else 3, "hside": 3.5 if under else 4, "hasu": 4 if under else 5, "stop": 6}
    # 学院前の下り方：本線の外側2線を、蓮木線が上り本線をくぐり終わる所（CROSS）の先まで外側のまま延ばす（2026-11-29 本人「蓮木線の線形は引き直して」）
    import tracks
    cv = tracks.CONV; g = None
    if cv and CROSS.get("k1"):
        ks, ka, kb = cv["ks"], cv["ka"], cv["kb"]; ta = max(ka, CROSS["k1"] + 0.03); tb = ta + (kb - ka)
        kc = LN["本線"].km["学院前"] + 0.5 * (LN["本線"].km["瑞法院"] - LN["本線"].km["学院前"]) + 0.3   # 学院前と瑞法院の中ほどより先（ここまでは本線がまっすぐ続くだけ）
        if tb < kc:
            def g(k):
                if ks <= k <= ka: return ks + (k - ks) * (ta - ks) / (ka - ks)
                if ka < k <= kb: return ta + (k - ka)
                if kb < k <= kc: return tb + (k - kb) * (kc - tb) / (kc - kb)
                return k
    for fr, c, k, Q in sorted(SHAPES, key=lambda s: order.get(s[1], 9)):
        xp, P = full[fr]; m = lim[fr]
        if m is not None and min(q[0] for q in Q) > m: continue
        if g and fr == "本線": Q = [(g(a), b) for a, b in Q]
        pts = simplify([T(place(xp, P, a, b)) for a, b in Q], 0.0002 * T_SC[0])
        d = " ".join(f"{u:.3f},{w:.3f}" for u, w in pts)
        if k == "poly": o.append(f'<polygon points="{d}" class="t-{c}"/>')
        else: o.append(f'<polyline points="{d}" class="t-{c}"/>')
    o.append("</g>")
    return "".join(o)


def svg_plan(pm, ph, kmain=None, khasu=None, W=1600, grid=5, alt=True, minor=0, HH=900):
    """平面図（全体を1枚の大きな地図に。2026-11-29 本人「都心の拡大はなしにして、全体を大きな一つのマップに」）。
    幅 W・高さ HH の枠に線路全体が入る縮尺にし、まわりは地図で埋める。kmain・khasu を渡すとそのキロ程までを描く"""
    M = LN["本線"]; H = LN["蓮木線"]
    cut = lambda xp, P, k: (xp, P) if k is None else ([x for x in xp if x <= k], P[:len([x for x in xp if x <= k])])
    full = {"本線": pm, "蓮木線": ph}
    pm = cut(*pm, kmain); ph = cut(*ph, khasu)
    xs = [p[0] for p in pm[1] + ph[1]]; ys = [p[1] for p in pm[1] + ph[1]]
    # 沿岸部（港・埋め立て地・島）も枠に入れる（海の側が切れないように。少し余白を足す）
    extra = [q for key in ("coastfill", "port", "island") for P in MAPF.get(key, []) for q in P]
    if extra:
        xs += [q[0] for q in extra] + [max(q[0] for q in extra) + 1.0, min(q[0] for q in extra) - 1.0]
        ys += [q[1] for q in extra]
    pad = 60
    dx, dy = max(xs) - min(xs), max(ys) - min(ys); Hh = HH
    sc = min((W - 2 * pad) / dx, (Hh - 2 * pad) / dy)
    ox = (W - sc * dx) / 2; oy = (Hh - sc * dy) / 2
    x0, y0 = min(xs), min(ys)
    T = lambda p: (ox + (p[0] - x0) * sc, Hh - oy - (p[1] - y0) * sc)
    # 方眼を枠いっぱいに引くため、枠の端のキロメートルの座標
    xs = [min(xs) - ox / sc, max(xs) + (W - ox - sc * dx) / sc]; ys = [min(ys) - oy / sc, max(ys) + oy / sc]
    out = [f'<svg viewBox="0 0 {W} {Hh}" class="plan" role="img" aria-label="平面図" data-sc="{sc:.4f}" data-minor="{minor}" data-zmax="{40 / (sc * 0.004):.0f}" data-zdet="{1.4 / (sc * 0.004):.1f}">', '<g class="map">']; pins = []
    bg, mpins = svg_map(T, sc, minor); out.append(bg); pins += mpins
    for gx in range(math.floor(min(xs) / grid) * grid, math.ceil(max(xs)) + 1, grid):
        a = T((gx, min(ys))); b = T((gx, max(ys)))
        out.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" class="grid"/>')
    for gy in range(math.floor(min(ys) / grid) * grid, math.ceil(max(ys)) + grid, grid):
        a = T((min(xs), gy)); b = T((max(xs), gy))
        if 0 <= a[1] <= Hh: out.append(f'<line x1="0" y1="{a[1]:.1f}" x2="{W}" y2="{b[1]:.1f}" class="grid"/>')

    def path(L, xp, P, color):
        res = []; runs = []; cur = None
        for x, p in zip(xp, P):
            st = L.structure(x); sg = "u" if st in ("地下", "トンネル") else "o"
            key = (sg, any(a <= x <= b for a, b in L.single))
            if cur is None or cur[0] != key:
                cur = [key, [cur[1][-1]] if cur else []]; runs.append(cur)
            cur[1].append(T(p))
        for (sg, single), pts in runs:
            cls = ("cl cl-s" if single else "cl cl-d") + (" cl-u" if sg == "u" else "")
            for c in chunks(simplify(pts, 0.0003 * sc), 1.0 * sc):
                res.append(f'<polyline points="{" ".join(f"{a:.3f},{b:.3f}" for a, b in c)}" fill="none" stroke="{color}" stroke-linecap="butt" class="{cls}"/>')
        return res
    xm, P = pm; k = len([x for x in xm if x < M.km["新狛野"]])
    out += path(M, xm[:k + 1], P[:k + 1], "var(--c-main)")
    if k + 1 < len(xm): out += path(M, xm[k:], P[k:], "var(--c-okumo)")
    out += path(H, ph[0], ph[1], "var(--c-hasu)")
    for L, (xp, PP) in ((M, pm), (H, ph)):
        for a, b, kind, name in L.works:
            if kind != "橋梁": continue
            pts = [T(p) for x, p in zip(xp, PP) if a <= x <= b]
            if len(pts) >= 2:
                out.append(f'<polyline points="{" ".join(f"{u:.3f},{w:.3f}" for u, w in pts)}" fill="none" class="bridge cl"/>')
    # 線路・分岐・ホーム（配線図から。拡大したときだけ出す）
    T_SC[0] = sc
    out.append(detail(full, T, kmain, khasu))
    # 駅（本線は上と下へ交互に、蓮木線は線の外側へ）
    for L, (xp, PP), col in ((M, pm, "var(--c-main)"), (H, ph, "var(--c-hasu)")):
        j = 0
        for n, kpos in L.st:
            if L.name == "蓮木線" and n == "学院前": continue
            if kpos > xp[-1] + 1e-6: continue
            i = min(range(len(xp)), key=lambda i: abs(xp[i] - kpos)); u, w = T(PP[i])
            big = n in ("軒屋", "新犬村", "学院前", "就島", "高島", "秋田台", "新狛野", "犬塚", "小椋", "奥雲温泉", "蓮木市")
            pins.append(f'<circle cx="{u:.1f}" cy="{w:.1f}" r="{4.5 if big else 3.2}" class="stn" stroke="{col}" data-x="{u:.4f}" data-y="{w:.4f}"/>')
            up = (j % 2 == 0) if (alt and L.name == "本線") else (L.name == "蓮木線")
            dy = -9 if up else 17
            pins.append(f'<text x="{u:.1f}" y="{w + dy:.1f}" class="{"lb big" if big else "lb minor"} mid" data-x="{u:.4f}" data-y="{w:.4f}" data-dy="{dy}">{esc(n)}</text>')
            j += 1
    km = 5 if grid >= 5 else 1
    out.append('</g><g class="pins">' + "".join(pins) + '</g>')
    out.append(f'<line x1="{W - pad - km * sc:.1f}" y1="{Hh - 14}" x2="{W - pad:.1f}" y2="{Hh - 14}" class="scale" data-x2="{W - pad}"/>'
               f'<text x="{W - pad - km * sc / 2:.1f}" y="{Hh - 20}" class="lb mid scalet">{km} km</text>')
    out.append(f'<text x="12" y="20" class="lb">↑ 北（仮）　方眼 {grid} km</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_profile(L, xa, xb, ya, yb, pxkm, title, env):
    W = int((xb - xa) * pxkm) + 90; top = 26; Hp = 260; band = 18
    rows = ["構造", "曲線", "勾配"]
    Hs = 130; H = top + Hp + 8 + band * 2 + 34 + 22 + Hs + 30
    X = lambda x: 60 + (x - xa) * pxkm
    Y = lambda y: top + Hp - (y - ya) / (yb - ya) * Hp
    o = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" class="prof" role="img" aria-label="{esc(title)}">']
    # 高さの目盛り
    stp = 10 if yb - ya <= 160 else 50
    for yy in range(int(math.ceil(ya / stp) * stp), int(yb) + 1, stp):
        o.append(f'<line x1="60" y1="{Y(yy):.1f}" x2="{W - 30}" y2="{Y(yy):.1f}" class="grid"/><text x="54" y="{Y(yy) + 4:.1f}" class="ax end">{yy}</text>')
    o.append(f'<text x="8" y="{top - 10}" class="ax">高さ（m）</text>')
    # 地面
    xsamp = [xa + i * 0.01 for i in range(int((xb - xa) / 0.01) + 1)]
    gpts = " ".join(f"{X(x):.1f},{Y(interp(L.ground, x)):.1f}" for x in xsamp)
    o.append(f'<polygon points="{X(xa):.1f},{Y(ya):.1f} {gpts} {X(xb):.1f},{Y(ya):.1f}" class="ground"/>')
    # 立体交差の相手（蓮木線の図に、くぐる・越える上り本線の高さを描く）
    if L.name == "蓮木線" and CROSS:
        M = LN["本線"]; a0, b0 = CROSS["x0"] - 0.03, CROSS["x1"] + 0.03
        hy = interp(M.rail, (CROSS["k0"] + CROSS["k1"]) / 2)
        o.append(f'<rect x="{X(a0):.1f}" y="{Y(hy) - 3:.1f}" width="{X(b0) - X(a0):.1f}" height="6" class="xing"><title>上り本線（高架）{hy:.1f}m</title></rect>')
        o.append(f'<text x="{X(b0) + 4:.1f}" y="{Y(hy) + 4:.1f}" class="ax">上り本線（高架 {hy:.0f}m）</text>')
    # 構造物の名前
    for a, b, kind, name in L.works:
        if b < xa or a > xb: continue
        u = X((a + b) / 2); w = Y(max(interp(L.rail, (a + b) / 2), interp(L.ground, (a + b) / 2))) - 8
        o.append(f'<text x="{u:.1f}" y="{w:.1f}" class="ax mid">{esc(name)}</text>')
    # レール面
    rpts = " ".join(f"{X(x):.1f},{Y(interp(L.rail, x)):.1f}" for x in xsamp)
    o.append(f'<polyline points="{rpts}" class="rail"/>')
    # 駅
    for n, k in L.st:
        if not (xa <= k <= xb): continue
        a, b = L.zones[n]
        o.append(f'<rect x="{X(a):.1f}" y="{top}" width="{max(1, X(b) - X(a)):.1f}" height="{Hp}" class="zone"/>')
        o.append(f'<line x1="{X(k):.1f}" y1="{top}" x2="{X(k):.1f}" y2="{top + Hp}" class="stl"/>')
        o.append(f'<text x="{X(k) + 3:.1f}" y="{top + 12}" class="lb sm" transform="rotate(0)">{esc(n)}</text>')
        o.append(f'<text x="{X(k) + 3:.1f}" y="{top + 24}" class="ax">{k:.1f}</text>')
    y0 = top + Hp + 8
    # 帯：構造
    lab = lambda r, i: o.append(f'<text x="54" y="{y0 + band * i + 13:.0f}" class="ax end">{r}</text>')
    lab("構造", 0); cur = None; x = xa
    while x < xb:
        st = L.structure(x)
        if cur is None or cur[0] != st: cur = [st, x]; o.append(None)
        o[-1] = f'<rect x="{X(cur[1]):.1f}" y="{y0 + 2}" width="{X(x + 0.01) - X(cur[1]):.1f}" height="{band - 4}" fill="{COLORS[st]}"><title>{st}</title></rect>'
        x += 0.01
    # 帯：曲線（右は上の段・左は下の段。半径は帯の中に書く）
    lab("曲線", 1.4); yc = y0 + band; ch = 15
    o.append(f'<line x1="60" y1="{yc + ch:.1f}" x2="{W - 30}" y2="{yc + ch:.1f}" class="grid"/>')
    o.append(f'<text x="{W - 26}" y="{yc + 11}" class="ax">右</text><text x="{W - 26}" y="{yc + ch + 11}" class="ax">左</text>')
    for c in L.curves:
        if c["e"] < xa or c["s"] > xb: continue
        up = c["side"] == "右"; yy = yc + (1 if up else ch + 1); cls = "cv lim" if c["lim"] else "cv"
        w = X(c["e"]) - X(c["s"])
        o.append(f'<rect x="{X(c["s"]):.1f}" y="{yy:.1f}" width="{w:.1f}" height="{ch - 2}" class="{cls}"><title>R{c["r"]} {c["side"]}　カント{c["cant"]}mm　制限{c["lim"] or "なし"}</title></rect>')
        if w >= 20: o.append(f'<text x="{X((c["s"] + c["e"]) / 2):.1f}" y="{yy + 10:.1f}" class="cvt{" on" if c["lim"] else ""}">{c["r"]}</text>')
    # 帯：勾配
    lab("勾配", 2.67); yg = y0 + band + 2 * 15 + 4
    for (x0, r0), (x1, r1) in zip(L.rail, L.rail[1:]):
        if x1 < xa or x0 > xb: continue
        g = (r1 - r0) / (x1 - x0); a = max(x0, xa); b = min(x1, xb)
        o.append(f'<line x1="{X(a):.1f}" y1="{yg + 2}" x2="{X(a):.1f}" y2="{yg + band - 2}" class="grid"/>')
        if X(b) - X(a) > 26 and abs(g) >= 0.05:
            o.append(f'<text x="{X((a + b) / 2):.1f}" y="{yg + 13}" class="ax mid">{"+" if g > 0 else "−"}{abs(g):.1f}</text>')
        elif X(b) - X(a) > 26:
            o.append(f'<text x="{X((a + b) / 2):.1f}" y="{yg + 13}" class="ax mid">L</text>')
    # 速度（制限と、いまの計算・案の計算での最高速度）
    ys0 = yg + band + 22
    VS = lambda v: ys0 + Hs - v / 130 * Hs
    o.append(f'<text x="8" y="{ys0 - 8}" class="ax">速度（km/h）</text>')
    for vv in (0, 40, 80, 120):
        o.append(f'<line x1="60" y1="{VS(vv):.1f}" x2="{W - 30}" y2="{VS(vv):.1f}" class="grid"/><text x="54" y="{VS(vv) + 4:.1f}" class="ax end">{vv}</text>')
    lpts = []
    for i in range(int((xb - xa) / 0.005) + 1):
        x = xa + i * 0.005; v = min(L.vline(x), L.curve_lim(x, True), L.curve_lim(x, False))
        lpts.append(f"{X(x):.1f},{VS(min(v, 130)):.1f}")
    o.append(f'<polyline points="{" ".join(lpts)}" class="vlim"/>')
    for key, cls in (("base", "vbase"), ("plan", "vplan")):
        e = env.get(key, {}); ks = sorted(k for k in e if xa <= k <= xb)
        o.append(f'<polyline points="{" ".join(f"{X(k):.1f},{VS(e[k]):.1f}" for k in ks)}" class="{cls}"/>')
    o.append(f'<text x="{X(xb):.1f}" y="{H - 8}" class="ax end">キロ程（km）</text>')
    for kk in range(int(math.ceil(xa)), int(xb) + 1):
        o.append(f'<text x="{X(kk):.1f}" y="{H - 8}" class="ax mid">{kk}</text>')
    o.append("</svg>")
    return "\n".join(s for s in o if s)


def page(pm, ph, rows):
    M = LN["本線"]; H = LN["蓮木線"]
    ok = all(c[0] for c in CHECKS); nbad = sum(1 for c in CHECKS if not c[0])
    css = open(os.path.join(HERE, "senkei.css"), encoding="utf-8").read()
    h = [f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>犬電 線形の案</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;500;700&family=JetBrains+Mono:wght@400;500&display=swap">
<style>{css}</style></head><body><main>
<header><p class="eyebrow">犬村電気鉄道 ／ 線形（案）</p><h1>犬電 線形の案</h1>
<p class="lede">本線・奥雲線（軒屋〜奥雲温泉 65.5km）と蓮木線（学院前〜蓮木市 9.8km）の、構造・高さ・曲線・勾配の案です。
川・山・高さ・曲線の位置は、スプレッドシートの沿線・所在地・設備・備考と配線図から私が置いた<b>仮定</b>です。ダイヤ（dia2/）と BVE にはまだ入れていません。</p>
<p class="status {"ok" if ok else "ng"}">検査 {len(CHECKS) - nbad}/{len(CHECKS)} 件が通過{"" if ok else f"・{nbad}件が不合格"}</p></header>"""]
    # 区間ごとの考え方
    h.append('<section><h2>区間ごとの考え方</h2><p class="note">ここが大まかな決め方です。ここを変えると、下の曲線・勾配も作り直します。</p><div class="tw"><table><thead><tr><th>線</th><th>区間（km）</th><th>構造</th><th>考え方</th></tr></thead><tbody>')
    for L in (M, H):
        for a, b, kind, why in L.coarse:
            h.append(f'<tr><td>{esc(L.name)}</td><td class="num">{max(a, 0):.1f}〜{b:.1f}</td><td><span class="chip" style="--c:{COLORS[kind]}">{kind}</span></td><td>{esc(why)}</td></tr>')
    h.append("</tbody></table></div></section>")
    # 平面図
    h.append(f'<section><h2>平面図</h2><p class="note">曲線の半径と長さを積み上げて描いた形です（向きは仮）。まわりの海・川・山・台地・街の形は、駅の沿線の種類・橋梁・トンネルの位置から置いた仮定です（川は橋梁の所でだけ線路と交わり、トンネルの上は尾根）。JR在来線（白黒の線）と新幹線（青と白の線）は、新犬村で乗り換えられることと船場町のそばの貨物ターミナルから置いた仮の線で、どちらも新犬村で犬電と直角に交わります。在来線が犬電と交わるのは犬電が高架の所だけ、新幹線は全線高架としています。地下鉄南北線（橙）・海岸線（水色）・中央線（緑）は全線地下の仮の線と駅です。高速道路（茶色のふちの黄色の線、四角は IC・JCT）は、海沿いの平野を南北に通る縦貫道と、犬村南JCT から JR蓮川線の南に沿って奥雲山地を南に回る横断道の仮の道です（犬電・JR・川とは立体で交わる）。空港は沖の人工島（前の大島の所）にあり、犬村南JCT からの空港連絡道が連絡橋（ふちの濃い所）で渡ります。犬村空港連絡新交通空港線は、犬電グループの犬村空港鉄道が運営する新交通（全線高架）で、愛称は「あおぼし線」です（あおぼし＝シリウスの和名。青白い線、まん中の破線は案内軌条）。犬電の栄から犬村中央公園・南台（地下鉄と乗り換え）を通って南へ下り、道路と並ぶ連絡橋で空港島へ渡ります。市町村の境界（一点鎖線）と区の境界（点線）は、駅の所在地を元に、川や尾根に沿うように引いた仮の線です。駅から離れた所は名前のない別の市町村としています。地名は所在地・周辺施設から取り、新しく付けた名前には（仮）を付けました。太線は複線、細線は単線、破線は地下・トンネル、白い太線は橋梁です。拡大すると、線路・分岐・ホーム（茶色）・車止め（赤）・車庫を描きます。並びは配線図（犬村電鉄 線路配線図.html）から取り、駅の付近はホームが約150mになる縮尺、上下線の間は4m、ホームの幅は約5mに置き直しました。分岐の長さは配線図の形のままなので実際の分岐器より短めです。犬塚車庫・就島車庫は配線図では横に折りたたんで描かれているので、引上線の先・駅の下り方に置き直しました（犬塚の入出庫線は配線図の説明から足したもの）。</p><div class="mapbox full">{svg_plan(pm, ph, minor=1.6)}{ZOOMUI}</div><p class="cap">ホイール・ピンチ・ボタンで拡大縮小、ドラッグで移動、ダブルクリックで拡大。駅名・区・施設・川の小さい字は少し拡大すると出ます。さらに拡大すると線路とホームが出ます。</p>'
             '<div class="legend"><span><i style="background:var(--c-main)"></i>本線</span><span><i style="background:var(--c-okumo)"></i>奥雲線（新狛野から）</span><span><i style="background:var(--c-hasu)"></i>蓮木線</span></div></section>')
    # 縦断図
    h.append('<section><h2>縦断図</h2><p class="note">上段はレール面（線）と地面（塗り）の高さで、縦は縮めずに伸ばしています。網かけは駅の範囲（平らで直線にする所）です。帯は構造、曲線（上が右・下が左、数字は半径m、濃い色は制限がかかる曲線）、勾配（‰。下り＝キロ程が増える向きに進んで上りが＋、L は平ら）です。下段の速度は、灰色の線がいまのダイヤの計算での最高速度（各停・急行・快速の両方向）、色の線がこの案の曲線と勾配を入れたときの最高速度、細い線が制限速度です。</p>')
    legend = ('<div class="legend">' + "".join(f'<span><i style="background:{COLORS[k]}"></i>{k}</span>' for k in ("地下", "高架", "盛土", "地平", "切取", "トンネル", "橋梁"))
              + '<span><i class="ln base"></i>いまの計算</span><span><i class="ln plan"></i>案の計算</span><span><i class="ln lim"></i>制限速度</span></div>')
    h.append(legend)
    for L, xa, xb, ya, yb, px, t in ((M, -0.2, 44.6, -25, 125, 62, "本線 軒屋〜犬塚"), (M, 44.3, 65.6, 40, 530, 62, "奥雲線 犬塚〜奥雲温泉"), (H, -0.4, 10.15, 0, 45, 90, "蓮木線 学院前〜蓮木市")):
        h.append(f'<h3>{t}</h3><div class="sc">{svg_profile(L, xa, xb, ya, yb, px, t, ENV.get(L.name, {}))}</div>')
    h.append("</section>")
    # 曲線の表
    h.append(f'<section><h2>曲線の一覧</h2><p class="note">カントは、その区間の最高速度（複線{M.vmax}・単線{M.vsingle}km/h）で要るだけ（上限{R_["cant_max"]}mm）。制限速度は V＝√((カント＋カント不足{R_["cant_deficiency"]}mm)×R÷{K:.2f}) を{R_["speed_step"]}km/h単位で切り下げた値（{K:.2f}＝G {R_["G"]}mm÷127.1）。「いまの最高」は、いまのダイヤの計算でその曲線の中で出している速度です。</p><div class="tw"><table><thead><tr><th>線</th><th>区間（km）</th><th>半径</th><th>向き</th><th>カント</th><th>緩和曲線</th><th>制限</th><th>いまの最高</th><th>影響</th></tr></thead><tbody>')
    nhit = 0
    for L in (M, H):
        e = ENV.get(L.name, {}).get("base", {})
        for c in L.curves:
            vm = max([e[k] for k in e if c["s"] <= k <= c["e"]] or [0])
            hit = c["lim"] is not None and vm > c["lim"] + 0.5; nhit += hit
            h.append(f'<tr class="{"hit" if hit else ""}"><td>{esc(L.name)}</td><td class="num">{c["s"]:.2f}〜{c["e"]:.2f}</td><td class="num">{c["r"]}m</td><td>{c["side"]}</td><td class="num">{c["cant"]}mm</td><td class="num">{c["tc"]:.0f}m</td>'
                     f'<td class="num">{c["lim"] or "—"}</td><td class="num">{vm:.0f}</td><td>{"減速が要る" if hit else ""}</td></tr>')
    h.append(f'</tbody></table></div><p class="note">曲線 {sum(len(L.curves) for L in (M, H))}か所のうち、いまのダイヤの計算より低い制限がかかるのは {nhit}か所です。</p></section>')
    # 所要時間
    h.append('<section><h2>所要時間への影響（参考）</h2><p class="note">この案の曲線の制限と勾配を走行計算に入れたときの所要時間です（停車時間を含む。計算値に3%を足して15秒単位に切り上げるのはダイヤと同じ）。'
             '「いまの計算」は dia2/runtime.py と同じ計算で、右の「dia2」と一致することを確かめています。分岐器の制限、曲線の抵抗は入れていません。下りの勾配でのブレーキは平らな所と同じ減速度で止まるとしています。</p>'
             '<div class="tw"><table><thead><tr><th>種別</th><th>区間</th><th>dia2</th><th>いまの計算</th><th>案</th><th>差</th></tr></thead><tbody>')
    for kind, a, b, t0, t1, tref in rows:
        dlt = t1 - t0
        h.append(f'<tr><td>{kind}</td><td>{esc(a)}→{esc(b)}</td><td class="num">{mmss(tref)}</td><td class="num">{mmss(t0)}</td><td class="num">{mmss(t1)}</td><td class="num {"pos" if dlt > 0 else ""}">{"+" if dlt >= 0 else "−"}{mmss(abs(dlt))}</td></tr>')
    h.append("</tbody></table></div></section>")
    # 決まり
    h.append('<section><h2>設計の決まり（仮定）</h2><div class="tw"><table><tbody>')
    for k, v in (("軌間", f"{R_['gauge']}mm（G＝{R_['G']}mm）"), ("最大カント", f"{R_['cant_max']}mm"), ("許容カント不足", f"{R_['cant_deficiency']}mm"),
                 ("緩和曲線", f"カント×{R_['tc_per_cant']}m（最短{R_['tc_min']}m）"), ("最小曲線半径", f"{R_['radius_min']}m"), ("曲線の間の直線", f"{R_['tangent_min']}m以上"),
                 ("最急勾配", f"{R_['grade_max']}‰（この案の最急は本線 {max(abs(grade_at(M.rail, (a[0] + b[0]) / 2)) for a, b in zip(M.rail, M.rail[1:])):.1f}‰）"),
                 ("駅の勾配", f"{R_['station_grade_max']}‰以下（この案ではどの駅も平ら）"), ("縦曲線", f"半径{R_['vc_radius']}m（勾配の変化{R_['vc_from']}‰以上）"),
                 ("駅の範囲", f"ホーム{Z['platform']}mの半分＋分岐器{Z['turnout']}m・8両の線{Z['siding']}m・車止め{Z['end']}m（設備から）"),
                 ("立体交差", f"レール面の差{R_['clearance']}m以上"), ("曲線の制限", f"編成の最後尾（{R_['train_length']}m）が抜けるまで")):
        h.append(f"<tr><th>{k}</th><td>{v}</td></tr>")
    h.append("</tbody></table></div></section>")
    # 検査
    h.append('<section><h2>検査の結果</h2><ul class="checks">')
    for okc, kind, msg in sorted(CHECKS, key=lambda c: c[0]):
        h.append(f'<li class="{"ok" if okc else "ng"}"><span>{"通過" if okc else "不合格"}</span><b>{kind}</b> {esc(msg)}</li>')
    h.append("</ul></section></main><script>" + open(os.path.join(HERE, "mapzoom.js"), encoding="utf-8").read() + "</script></body></html>")
    return "\n".join(h)


def main():
    import tracks
    run_checks()
    SHAPES.extend(tracks.build(os.path.join(ROOT, "犬村電鉄 線路配線図.html"), LN["本線"].km, LN["蓮木線"].km))
    pm, ph = plan_all()
    import mapbg
    mf, mchecks = mapbg.build(S["map"], LN, {"本線": pm, "蓮木線": ph})
    MAPF.update(mf)
    for okc, kind, msg in mchecks: check(okc, kind, msg)
    rows = runtimes()
    check(not SEGMISMATCH, "計算", f"曲線・勾配なしの計算が dia2/runtime.py の駅間の所要と一致（不一致 {len(SEGMISMATCH)}区間）")
    check(all(t0 == tref for _, _, _, t0, _, tref in rows), "計算", "曲線・勾配なしの計算の停車時間を含む所要が dia2 の run と一致")
    out = os.path.join(HERE, "senkei.html")
    open(out, "w", encoding="utf-8").write(page(pm, ph, rows))
    for okc, kind, msg in CHECKS:
        if not okc: print("不合格", kind, msg)
    print(f"検査 {sum(c[0] for c in CHECKS)}/{len(CHECKS)} 通過 → {out}")
    for kind, a, b, t0, t1, tref in rows:
        print(f"  {kind} {a}→{b}: dia2 {mmss(tref)} / いま {mmss(t0)} / 案 {mmss(t1)}")


if __name__ == "__main__":
    main()
