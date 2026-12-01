"""平面図の地図を GeoJSON にする（MapLibre GL JS で描くため。2026-11-30 本人「LibreMap（MapLibre）を正式に採用してください」）。
make_senkei.py が mapbg.py の図形（MAPF）と線路の平面の線から呼び、senkei/geo/land.geojson・rail.geojson に書き出して、ページにも埋め込む。
  land … 海・川・等高線・台地・街・公園・沿岸部・空港・境界・地名
  rail … 犬電の線路・駅・配線図の線路（拡大したとき）・JR・地下鉄・新交通・道路・IC
もとは試作の senkei/map2/export_geo.py（2026-11-30 本人「地図をもっとスマートな方法で描けませんかね？」「地図ライブラリを使う方法は向いている」）。

座標：平面図の km（x 東・y 北）を、メルカトル図法で赤道上に置いたときの経度・緯度にする（1km がそのまま地図の 1km になる。
数十 km の範囲なので縮尺の狂いは 0.0003% ほど）。km へ戻すのは km_of()。
"""
import os, json, math, re
R = 6378137.0


def deg(p):
    """km → [経度, 緯度]（小数7桁＝約1cm）"""
    x, y = p[0] * 1000.0, p[1] * 1000.0
    return [round(math.degrees(x / R), 7), round(math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2), 7)]


def km_of(c):
    lon, lat = c
    return (math.radians(lon) * R / 1000.0, R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) / 1000.0)


def simplify(P, tol):
    """ダグラス・ポーカーで点を間引く（両端は残す）"""
    if len(P) < 3: return list(P)
    (ax, ay), (bx, by) = P[0], P[-1]; dx, dy = bx - ax, by - ay; L = math.hypot(dx, dy)
    best, bi = -1.0, 0
    for i in range(1, len(P) - 1):
        px, py = P[i]
        d = abs(dy * (px - ax) - dx * (py - ay)) / L if L > 1e-12 else math.hypot(px - ax, py - ay)
        if d > best: best, bi = d, i
    if best <= tol: return [P[0], P[-1]]
    return simplify(P[:bi + 1], tol)[:-1] + simplify(P[bi:], tol)


def chaikin(P, it=4):
    for _ in range(it):
        if len(P) < 3: break
        Q = [P[0]]
        for a, b in zip(P, P[1:]):
            Q += [(0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]), (0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1])]
        Q.append(P[-1]); P = Q
    return P


def smooth_border(P):
    """境界の折れ線：方眼（120m）の階段を消してから丸める。両端（3つの区がぶつかる点・海岸）は動かさないので、隣の境界とつながったまま"""
    return chaikin(simplify(P, 0.10), 4)


def feat(geom_type, coords, **props):
    return {"type": "Feature", "properties": props, "geometry": {"type": geom_type, "coordinates": coords}}


def line(P, **props): return feat("LineString", [deg(p) for p in P], **props)
def poly(P, **props):
    ring = [deg(p) for p in P]
    if ring[0] != ring[-1]: ring.append(ring[0])
    return feat("Polygon", [ring], **props)
def point(p, **props): return feat("Point", deg(p), **props)


def land_features(mf):
    F = []
    F.append(poly(mf["sea"], k="sea"))
    for P in mf["plateau"]: F.append(poly(P, k="plateau"))
    for lv, idx, P in mf.get("contour", []): F.append(line(simplify(P, 0.004), k="contour", h=lv, index=bool(idx)))   # 等高線（標高 h m）
    # 土地の使われ方（市街地・住宅地・緑地・田畑・森林。穴つきの多角形。前の「街の丸」town・core の代わり）
    for nm, pl in mf.get("landuse", []): F.append(feat("Polygon", [[deg(q) for q in r_] + [deg(r_[0])] for r_ in pl], k="lu", lu=nm))
    for nm, kind, G in mf.get("park", []):
        for key, polys in G.items():
            for P in polys: F.append(poly(P, k=f"park-{key}", name=nm))
    for nm, wkm, pts in mf["rivers"]:
        # 川の幅：集水面積から決めた倍率（mapbg.py の river_wf。下流ほど太い）を 0.1 刻みにして、同じ倍率の所をひとつながりにする
        wf = mf.get("river_wf", {}).get(nm)
        if not wf:
            F.append(line(pts, k="river", name=nm, w=round(wkm, 4), sub=nm.startswith("_"))); continue
        fq = [round(wf[min(len(wf) - 1, int(i * len(wf) / len(pts)))] * 10) / 10 for i in range(len(pts))]
        i0 = 0
        for i in range(1, len(pts) + 1):
            if i == len(pts) or fq[i] != fq[i0]:
                F.append(line(pts[max(0, i0 - 1):i + 1 if i < len(pts) else i], k="river", name=nm, w=round(wkm * fq[i0], 4), sub=nm.startswith("_"))); i0 = i
        if not nm.startswith("_"): F.append(line(pts, k="river-name", name=nm))     # 川の名前を川に沿って出すための線（描かない）
    cn_ = mf.get("coastfill_name", [])
    for k_, P in enumerate(mf["coastfill"]): F.append(poly(P, k="coastfill", ind=(cn_[k_] if k_ < len(cn_) else "") in mf.get("industrial_fill", [])))   # ind＝工場地帯の埋め立て地
    for P in mf["port"]: F.append(poly(P, k="port"))
    for P in mf["island"]: F.append(poly(P, k="island"))
    for P in mf["breakwater"]: F.append(line(P, k="breakwater"))
    for nm, A in mf.get("airport", []):
        for key in ("ground", "apron", "taxi", "runway", "building", "terminal"):
            for P in A.get(key, []): F.append(poly(P, k=f"apt-{key}", name=nm))
    for kind in ("ward", "city"):
        for P in mf["boundary"][kind]: F.append(line(smooth_border(P), k=f"bnd-{kind}"))
    for nm, kind, p in mf["labels"]: F.append(point(p, k="label", kind=kind, name=nm))
    # 市区町村の区域（名前を見えている所に置くため。塗らない）
    for nm, lv, rings in mf.get("areas", []):
        F.append(feat("MultiPolygon", [[[deg(q) for q in r_] + [deg(r_[0])]] for r_ in rings], k="area", name=nm, level=lv))
    return F


DET = re.compile(r'<(polygon|polyline) points="([^"]+)" class="t-(\w+)"/>')


def rail_features(ms, pm, ph, mf):
    F = []; M = ms.LN["本線"]; H = ms.LN["蓮木線"]
    # 犬電の線路（構造と単線・複線で分ける）
    def runs(L, xp, P, ln):
        cur = None; out = []
        for x, p in zip(xp, P):
            st = L.structure(x); key = (st in ("地下", "トンネル"), any(a <= x <= b for a, b in L.single))
            if cur is None or cur[0] != key:
                cur = [key, [cur[1][-1]] if cur else []]; out.append(cur)
            cur[1].append(p)
        for (under, single), pts in out:
            if len(pts) >= 2: F.append(line(simplify(pts, 0.0003), k="inuden", ln=ln, under=under, single=single, name={"main": "犬村本線", "okumo": "奥雲線", "hasu": "蓮木線"}[ln]))
    xm, P = pm; kk = len([x for x in xm if x < M.km["新狛野"]])
    runs(M, xm[:kk + 1], P[:kk + 1], "main")
    if kk + 1 < len(xm): runs(M, xm[kk:], P[kk:], "okumo")
    runs(H, ph[0], ph[1], "hasu")
    for L, (xp, PP) in ((M, pm), (H, ph)):
        for a, b, kind, name in L.works:
            if kind != "橋梁": continue
            pts = [p for x, p in zip(xp, PP) if a <= x <= b]
            if len(pts) >= 2: F.append(line(pts, k="bridge", name=name))
    # 配線図から置いた線路・分岐・ホーム（いまのページの detail() をそのまま使い、座標は km のまま受け取る）
    ms.T_SC[0] = 1.0
    svg = ms.detail({"本線": pm, "蓮木線": ph}, lambda p: p, None, None)
    for o, (tag, pts, c) in enumerate(DET.findall(svg)):      # o＝描く順（detail() の並び。蓮木線が上り本線をくぐる所は本線が上）
        Q = [tuple(map(float, s.split(","))) for s in pts.split()]
        if len(Q) < 2: continue
        F.append(poly(Q, k="trk", c=c, o=o) if tag == "polygon" else line(Q, k="trk", c=c, o=o))
    # 犬電の駅
    big_ = ("軒屋", "新犬村", "学院前", "就島", "高島", "秋田台", "新狛野", "犬塚", "小椋", "奥雲温泉", "蓮木市")
    for L, (xp, PP), ln in ((M, pm, "main"), (H, ph, "hasu")):
        for n, kpos in L.st:
            if L.name == "蓮木線" and n == "学院前": continue
            i = min(range(len(xp)), key=lambda i: abs(xp[i] - kpos))
            okumo = L.name == "本線" and kpos > M.km["新狛野"] + 1e-6
            F.append(point(PP[i], k="stn", name=n, big=n in big_, ln="okumo" if okumo else ln))
    for nm, kind, pts in mf["jr"]: F.append(line(pts, k="jr", kind=kind, name=nm))
    for nm, P in mf.get("jr_tunnel", []): F.append(line(P, k="jr-tunnel", name=nm))   # JR のトンネル
    for P in mf.get("yard", []): F.append(poly(P, k="yard"))
    for nm, p, main in mf["jrstn"]: F.append(point(p, k="jrstn", name=nm, main=bool(main)))
    for nm, colr, pts, sts in mf.get("subway", []):
        F.append(line(pts, k="subway", name=nm, color=colr))
        for snm, p, tr in sts: F.append(point(p, k="substn", name=snm, tr=bool(tr), color=colr, line=nm))
    for nm, colr, pts, sts in mf.get("agt", []):
        F.append(line(pts, k="agt", name=nm, title=mf.get("agt_title", {}).get(nm, nm), color=colr, fill=mf.get("agt_fill", {}).get(nm, colr)))
        for snm, p, tr in sts: F.append(point(p, k="substn", name=snm, tr=bool(tr), color=colr, line=nm))
    # 犬電・JR の駅と同じ名前で近くにある地下鉄・新交通の駅は、名前を1つだけ出す（乗り換えの駅）
    named = [(f["properties"]["name"].replace("駅", ""), km_of(f["geometry"]["coordinates"])) for f in F if f["properties"]["k"] in ("stn", "jrstn")]
    for f in F:
        if f["properties"]["k"] != "substn": continue
        q = km_of(f["geometry"]["coordinates"]); nm = f["properties"]["name"]
        f["properties"]["dup"] = any(n == nm and math.hypot(q[0] - p[0], q[1] - p[1]) < 0.5 for n, p in named)
        named.append((nm, q))                                    # 地下鉄どうしの乗り換えの駅（東栄・栄北など）も2つ目からは出さない
    # 高速道路：上下線の2本（road）と、名前を道に沿って出すための中心の線（road-name。描かない）
    for nm, kind, pts in mf.get("road", []): F.append(line(pts, k="road-name", kind=kind, name=nm))
    for nm, kind, pts in mf.get("road", []):                       # 一般道路（2026-12-01 本人「主要な一般道路を追加してください」）：kind＝national（国道）・pref（主要地方道）
        if kind != "expressway": F.append(line(pts, k="street", kind=kind, name=nm))
    for nm, kind, side, pts in mf.get("carriageway", []): F.append(line(pts, k="road", kind=kind, name=nm, side=side))
    for P in mf.get("roadbridge_cw", mf.get("roadbridge", [])): F.append(line(P, k="roadbridge"))
    for P in mf.get("roadtunnel", []): F.append(line(P, k="road-tunnel"))   # 高速道路のトンネル（上下線ごと）
    for nm, P in mf.get("ramp", []): F.append(line(P, k="ramp", name=nm))     # JCT のランプ
    for nm, p in mf.get("ic", []): F.append(point(p, k="ic", name=nm))
    return F


def save(path, F):
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"type": "FeatureCollection", "features": [\n')
        f.write(",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in F))   # 1行に1つの地物（差分が読めるように）
        f.write("\n]}\n")


def build(ms, pm, ph, mf, outdir):
    """GeoJSON を書き出して、ページに埋め込む (land, rail, 最初に見せる範囲) を返す"""
    land = land_features(mf); rail = rail_features(ms, pm, ph, mf)
    os.makedirs(outdir, exist_ok=True)
    save(os.path.join(outdir, "land.geojson"), land); save(os.path.join(outdir, "rail.geojson"), rail)
    pts = []                     # 最初に見せる範囲：犬電の線路と沿岸部・空港
    for f in rail:
        if f["properties"]["k"] in ("inuden", "agt"): pts += f["geometry"]["coordinates"]
    for f in land:
        if f["properties"]["k"] in ("coastfill", "port", "island", "apt-ground"): pts += f["geometry"]["coordinates"][0]
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    fc = lambda F: {"type": "FeatureCollection", "features": F}
    return fc(land), fc(rail), [[min(xs), min(ys)], [max(xs), max(ys)]]
