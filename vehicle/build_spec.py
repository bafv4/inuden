"""犬電の車両仕様のページ（vehicle/spec.html）を、Claude Docs「犬村電鉄 車種別仕様」の写しから書き出す（2026-11-23）。
使い方（犬電 のフォルダで）: python vehicle/build_spec.py
・元にするのは vehicle/source/spec_*.xml（Docs の4つのタブ。中身は Docs の読み出しをそのまま保存したもの。寸法のタブだけは書き写し）。
  Docs を直したら、同じ形で取り直してから動かす。取り直した写しからは、人の言及（<mention user=…/>。アカウントの表示名と ID）を消してから置く（リポジトリは公開）。ページの文は書き換えない（見出し・表・箇条書き・リンク・太字をそのまま HTML にする）。
・図2つ（編成図・側面寸法図）は Docs の図のコードと同じ座標で SVG にした。外観の絵は vehicle/img/*.jpg（Docs の画像を縮めたもの）。
・元の Docs：https://claude.ai/artifact/YHkmDQBXrtmcSDu3W2ZfgA（車種別仕様）、https://claude.ai/artifact/S1eAgku7cnkkBCANGKMUnm（車両基本寸法）
"""
import os, html, xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.join(HERE, "source")
TABS = [("shubetsu", "車種別仕様"), ("hensei", "編成表"), ("sunpo", "車両基本寸法"), ("untendai", "運転台・保安装置")]
IMG = {"3000系 外観（行先表示LED化済みの編成）": "img/3000.jpg", "4000系 外観": "img/4000.jpg", "5000系 外観": "img/5000.jpg",
       "犬塗装車 4種": "img/5000_inugara.jpg", "6000系 外観": "img/6000.jpg"}
TABREF = {"file/4c831ad5-d32c": "sunpo", "file/45ae52cf-fe31": "untendai", "file/46fd0c75-aff9": "shubetsu", "file/fecfaeac-3c35": "hensei"}
E = html.escape


# ---------------------------------------------------------------- 図
def svg_formation():
    """編成図（Docs の図 node/29f68e93-7702 と同じ座標）"""
    X = (210, 362, 514, 666); yA4, yA2, yB4, yB2 = 112, 216, 360, 464
    out = ['<svg viewBox="0 0 760 560" role="img" aria-label="編成図：4000系までは電動車を分け、5000系からは全車0.5M" font-size="13">',
           '<text x="24" y="28" font-size="15" font-weight="600" class="ink">編成図：4000系までは電動車を分け、5000系からは全車0.5M</text>',
           '<text x="24" y="50" font-size="11.5" class="quiet">左が1号車（起点側）。色付きは電動台車のある車両。車番のNは系列の千の位、nnは編成番号</text>']
    def car(cx, y0, m, typ, no, eq):
        cls = "box m" if m else "box"
        return (f'<rect x="{cx - 70}" y="{y0}" width="140" height="72" rx="8" class="{cls}"/>'
                f'<text x="{cx}" y="{y0 + 24}" text-anchor="middle" font-weight="600" class="ink">{typ}</text>'
                f'<text x="{cx}" y="{y0 + 44}" text-anchor="middle" class="ink">{no}</text>'
                f'<text x="{cx}" y="{y0 + 62}" text-anchor="middle" font-size="11.5" class="quiet">{eq}</text>')
    def row(y0, label, cars):
        s = f'<text x="24" y="{y0 + 40}" class="ink">{label}</text>'
        for i, c in enumerate(cars):
            s += f'<text x="{X[i]}" y="{y0 - 8}" text-anchor="middle" font-size="11.5" class="quiet">{i + 1}号車</text>' + car(X[i], y0, *c)
            if i < len(cars) - 1: s += f'<line x1="{X[i] + 70}" x2="{X[i] + 82}" y1="{y0 + 36}" y2="{y0 + 36}" class="edge"/>'
        return s
    out.append('<text x="24" y="84" font-size="14" font-weight="600" class="ink">3000系・4000系</text>')
    out.append(row(yA4, "4両編成", [(False, "先頭付随車", "N0nn", "SIV・CP"), (True, "電動車", "N1nn", "VVVF・PT（2基）"), (True, "電動車", "N2nn", "VVVF"), (False, "先頭付随車", "N3nn", "SIV・CP")]))
    out.append(row(yA2, "2両編成", [(False, "先頭付随車", "N0nn", "SIV・CP"), (True, "先頭電動車", "N4nn", "VVVF・PT（2基）")]))
    out.append('<text x="24" y="332" font-size="14" font-weight="600" class="ink">5000系・6000系（0.5M方式）</text>')
    out.append(row(yB4, "4両編成", [(True, "先頭車", "N0nn", "VVVF・SIV・CP"), (True, "中間車", "N1nn", "VVVF・PT"), (True, "中間車", "N2nn", "VVVF・SIV・CP"), (True, "先頭車", "N3nn", "VVVF・PT")]))
    out.append(row(yB2, "2両編成", [(True, "先頭車", "N0nn", "VVVF・SIV・CP"), (True, "先頭車", "N3nn", "VVVF・PT（2基）")]))
    out.append("</svg>")
    return "".join(out)


def svg_sidedims():
    """側面寸法図（「犬村電鉄 車両基本寸法」の図 node/9ca41993-d25b と同じ値・同じ縮尺）"""
    d = dict(door1=3350, door2=8750, door3=14150, end=17500, bogie1=2750, bogie2=14750, floor=1130, roof=3650, doorw=1300, doorh=1850,
             coupled=18000, wheel=860, axle=2100, pocket=812.5, winEnd=1525, winMid=2475, post=362.5)
    s = 600 / d["end"]; x0, rail = 110, 236
    Xm = lambda mm: x0 + mm * s; Yh = lambda mm: rail - mm * s
    fmt = lambda n: f"{int(n):,}" if n == int(n) else f"{n:,}"
    floorY, roofY = Yh(d["floor"]), Yh(d["roof"]); dw, dh = d["doorw"] * s, d["doorh"] * s; wr = d["wheel"] / 2 * s
    half = (d["coupled"] - d["end"]) / 2; ax = d["axle"] / 2 * s
    doors = [d["door1"], d["door2"], d["door3"]]; bogies = [d["bogie1"], d["bogie2"]]; last = d["end"]
    wins = [(d["post"], d["winEnd"]), (doors[0] + d["doorw"] / 2 + d["pocket"], d["winMid"]), (doors[1] + d["doorw"] / 2 + d["pocket"], d["winMid"]),
            (last - d["post"] - d["winEnd"], d["winEnd"])]
    tick = lambda x, y: f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y - 6}" y2="{y + 6}" class="edge"/>'
    dY, wY, bY, oY = 272, 312, 352, 84
    o = ['<svg viewBox="0 0 760 412" role="img" aria-label="扉位置と台車位置は全世代で同じにする" font-size="11.5">',
         '<text x="24" y="28" font-size="15" font-weight="600" class="ink">扉位置と台車位置は全世代で同じにする</text>',
         '<text x="24" y="48" class="quiet">犬電標準車の側面（単位mm、長さと高さは同じ縮尺）</text>',
         f'<line x1="{Xm(-half):.1f}" x2="{Xm(last + half):.1f}" y1="{oY}" y2="{oY}" class="edge"/>{tick(Xm(-half), oY)}{tick(Xm(last + half), oY)}',
         f'<text x="{Xm(last / 2):.1f}" y="{oY - 8}" text-anchor="middle" class="ink">連結面間 {fmt(d["coupled"])}</text>',
         f'<line x1="96" x2="{Xm(0):.1f}" y1="{roofY:.1f}" y2="{roofY:.1f}" class="grid"/><line x1="96" x2="{Xm(0):.1f}" y1="{floorY:.1f}" y2="{floorY:.1f}" class="grid"/>',
         f'<text x="92" y="{roofY + 4:.1f}" text-anchor="end" class="quiet">屋根 {fmt(d["roof"])}</text>',
         f'<text x="92" y="{floorY + 4:.1f}" text-anchor="end" class="quiet">床面 {fmt(d["floor"])}</text>',
         f'<text x="92" y="{rail + 4}" text-anchor="end" class="quiet">レール面</text>',
         f'<line x1="96" x2="730" y1="{rail}" y2="{rail}" class="edge" stroke-width="1.25"/>',
         f'<rect x="{Xm(0):.1f}" y="{roofY:.1f}" width="{last * s:.1f}" height="{floorY - roofY:.1f}" rx="6" class="body"/>']
    for r in doors:
        o.append(f'<rect x="{Xm(r - d["doorw"] / 2 - d["pocket"]):.1f}" y="{floorY - dh:.1f}" width="{d["pocket"] * s:.1f}" height="{dh:.1f}" class="tint"/>'
                 f'<rect x="{Xm(r + d["doorw"] / 2):.1f}" y="{floorY - dh:.1f}" width="{d["pocket"] * s:.1f}" height="{dh:.1f}" class="tint"/>')
    for a, w in wins:
        o.append(f'<rect x="{Xm(a):.1f}" y="{floorY - dh + 6:.1f}" width="{w * s:.1f}" height="{dh - 28:.1f}" rx="2" class="win"/>')
    for r in doors:
        o.append(f'<rect x="{Xm(r) - dw / 2:.1f}" y="{floorY - dh:.1f}" width="{dw:.1f}" height="{dh:.1f}" rx="2" class="door"/>'
                 f'<line x1="{Xm(r):.1f}" x2="{Xm(r):.1f}" y1="{floorY - dh:.1f}" y2="{floorY:.1f}" class="acc"/>')
    o.append(f'<text x="{Xm(doors[0]):.1f}" y="{floorY - dh - 8:.1f}" text-anchor="middle" class="ink">扉 {fmt(d["doorw"])}×{fmt(d["doorh"])}</text>')
    for r in bogies:
        o.append(f'<circle cx="{Xm(r) - ax:.1f}" cy="{rail - wr:.1f}" r="{wr:.1f}" class="wheel"/><circle cx="{Xm(r) + ax:.1f}" cy="{rail - wr:.1f}" r="{wr:.1f}" class="wheel"/>'
                 f'<line x1="{Xm(r) - ax:.1f}" x2="{Xm(r) + ax:.1f}" y1="{rail - wr:.1f}" y2="{rail - wr:.1f}" class="edge" stroke-width="1.25"/>'
                 f'<line x1="{Xm(r):.1f}" x2="{Xm(r):.1f}" y1="{floorY:.1f}" y2="{rail - wr:.1f}" class="edge" stroke-width="1.25"/>')
    def dimrow(y, pts, label):
        q = [f'<line x1="{Xm(0):.1f}" x2="{Xm(last):.1f}" y1="{y}" y2="{y}" class="edge"/>{tick(Xm(0), y)}{tick(Xm(last), y)}']
        for r in pts: q.append(tick(Xm(r), y) + f'<line x1="{Xm(r):.1f}" x2="{Xm(r):.1f}" y1="{rail + 4}" y2="{y - 6}" class="grid"/>')
        edges = [0] + pts + [last]
        for a, b in zip(edges, edges[1:]): q.append(f'<text x="{Xm((a + b) / 2):.1f}" y="{y - 8}" text-anchor="middle" class="ink">{fmt(b - a)}</text>')
        q.append(f'<text x="92" y="{y + 4}" text-anchor="end" class="quiet">{label}</text>')
        return "".join(q)
    o.append(dimrow(dY, doors, "扉中心"))
    for a, w in wins:
        o.append(f'<line x1="{Xm(a):.1f}" x2="{Xm(a + w):.1f}" y1="{wY}" y2="{wY}" class="edge"/>{tick(Xm(a), wY)}{tick(Xm(a + w), wY)}'
                 f'<text x="{Xm(a + w / 2):.1f}" y="{wY - 8}" text-anchor="middle" class="ink">{fmt(w)}</text>')
    o.append(f'<text x="92" y="{wY + 4}" text-anchor="end" class="quiet">窓幅（最大）</text>')
    o.append(dimrow(bY, bogies, "台車中心"))
    o.append(f'<text x="24" y="382" class="quiet">網掛けは戸袋＋戸当たり・窓柱（扉の片側 {fmt(d["pocket"])}）。点線の窓は幅の上限で、高さは未定のため仮の位置</text>')
    o.append('<text x="24" y="400" class="quiet">座席・前面形状は描いていない（世代ごとに変えてよい項目）</text></svg>')
    return "".join(o)


FIG = {"node/29f68e93-7702": svg_formation, "sidedims": svg_sidedims}


# ---------------------------------------------------------------- 文
def inline(e):
    """paragraph の中身（text・link・bold・mention・date）"""
    out = []
    for c in e:
        if c.tag == "text":
            s = E(c.text or "")
            for k in c:
                if k.tag == "link": s += f'<a href="{E(k.get("href"))}">{inline_text(k)}</a>'
                elif k.tag == "bold": s += f"<strong>{inline_text(k)}</strong>"
                else: s += inline_text(k)
                s += E(k.tail or "")
            out.append(s)
        elif c.tag == "mention":
            if c.get("ref") in TABREF: out.append(f'<a href="#{TABREF[c.get("ref")]}">「{E(c.get("label"))}」</a>')
            # 人の名前の言及は載せない
        elif c.tag == "date": out.append(E(c.get("value")))
        elif c.tag == "media":
            pass
    return "".join(out)


def inline_text(e):
    s = E(e.text or "")
    for k in e:
        if k.tag == "link": s += f'<a href="{E(k.get("href"))}">{inline_text(k)}</a>'
        elif k.tag == "bold": s += f"<strong>{inline_text(k)}</strong>"
        else: s += inline_text(k)
        s += E(k.tail or "")
    return s


def block(e, tab, hs):
    """ブロック1つを HTML に。hs：見出しの目次"""
    if e.tag == "paragraph":
        med = e.find("media")
        if med is not None:
            src = IMG.get(med.get("alt"))
            return f'<figure class="photo"><img src="{src}" alt="{E(med.get("alt"))}" loading="lazy"><figcaption>{E(med.get("alt"))}</figcaption></figure>' if src else ""
        body = inline(e).strip()
        if not body or body == "·" or body == " · ": return ""
        h = e.get("heading")
        if h:
            lv = int(h); hid = f"{tab}-{len(hs)}"
            if lv == 1: return f"<h2 id=\"{tab}-top\">{body}</h2>"
            if lv == 2: hs.append((hid, re_strip(body)))
            return f'<h{lv + 1} id="{hid}">{body}</h{lv + 1}>'
        return f"<p>{body}</p>"
    if e.tag == "table":
        rows = list(e)
        head = [r for r in rows if all(c.get("header") == "true" for c in r)]
        o = ['<div class="tbl"><table>']
        for r in rows:
            th = all(c.get("header") == "true" for c in r)
            tag = "th" if th else "td"
            cells = "".join(f"<{tag}>{'<br>'.join(inline(p) for p in c.findall('paragraph'))}</{tag}>" for c in r)
            o.append(f"<tr>{cells}</tr>")
        o.append("</table></div>")
        return "".join(o)
    if e.tag == "list":
        t = "ol" if e.get("kind") == "ordered" else "ul"
        items = []
        for li in e:
            items.append("<li>" + "".join(block(c, tab, hs) for c in li).replace("<p>", "").replace("</p>", "<br>").removesuffix("<br>") + "</li>")
        return f"<{t}>{''.join(items)}</{t}>"
    if e.tag == "embed":
        f = FIG.get(e.get("ref"))
        cap = e.get("caption", "")
        return f'<figure class="fig"><div class="svgwrap">{f()}</div><figcaption>{E(cap)}</figcaption></figure>' if f else ""
    return ""


def re_strip(s):
    import re
    return re.sub(r"<[^>]+>", "", s)


def main():
    secs = []; toc = []
    for key, name in TABS:
        root = ET.parse(os.path.join(SRC, f"spec_{key}.xml")).getroot()
        hs = []
        body = "".join(block(c, key, hs) for c in root)
        secs.append(f'<section class="tab" id="{key}" aria-label="{name}">{body}</section>')
        toc.append((key, name, hs))
    nav = "".join(f'<li><a href="#{k}">{n}</a><ul>' + "".join(f'<li><a href="#{i}">{t}</a></li>' for i, t in hs) + "</ul></li>" for k, n, hs in toc)
    page = TMPL.replace("__NAV__", nav).replace("__BODY__", "".join(secs))
    out = os.path.join(HERE, "spec.html")
    open(out, "w", encoding="utf-8", newline="\n").write(page)
    print("書き出し", os.path.relpath(out), f"{len(page) // 1024}KB", "タブ", len(secs), "見出し", sum(len(h) for _, _, h in toc))


TMPL = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>犬電 車両仕様</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;500;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
/* 犬電のほかのページ（page/index.html）と同じ色。会社の配色 #35383B・#B89A82・#F5F1E9 */
:root{--bg:#F5F1E9;--fg:#24272A;--sub:#6B7076;--card:#FFFDF8;--line:#DDD6C8;--acc:#2C78E4;--brown:#8A6A52;--tint:rgba(184,154,130,.22);--m:rgba(44,120,228,.12);color-scheme:light;
  --f-ui:"Zen Kaku Gothic New","Hiragino Kaku Gothic ProN","Noto Sans JP","Yu Gothic",sans-serif;--f-num:"IBM Plex Mono",ui-monospace,Menlo,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#2E3134;--fg:#ECE9E2;--sub:#A3A8AD;--card:#383C40;--line:#4A4F54;--acc:#7FB0F5;--brown:#C9AE97;--tint:rgba(184,154,130,.18);--m:rgba(127,176,245,.16);color-scheme:dark}}
:root[data-theme="dark"]{--bg:#2E3134;--fg:#ECE9E2;--sub:#A3A8AD;--card:#383C40;--line:#4A4F54;--acc:#7FB0F5;--brown:#C9AE97;--tint:rgba(184,154,130,.18);--m:rgba(127,176,245,.16);color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font-family:var(--f-ui);font-size:15px;line-height:1.75}
a{color:var(--acc)}
.wrap{max-width:1180px;margin:0 auto;padding-block:24px 64px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));display:grid;grid-template-columns:240px minmax(0,1fr);gap:40px}
header.top{grid-column:1/-1;border-bottom:3px solid var(--brown);padding-bottom:12px}
header.top h1{margin:0;font-size:26px;letter-spacing:.02em}
header.top p{margin:4px 0 0;color:var(--sub);font-size:13.5px}
nav{position:sticky;top:16px;align-self:start;font-size:13.5px;max-height:calc(100vh - 32px);overflow:auto}
nav ul{list-style:none;margin:0;padding:0}
nav>ul>li{margin-bottom:10px}
nav>ul>li>a{font-weight:700;color:var(--fg);text-decoration:none}
nav ul ul{margin:4px 0 0 2px;border-left:2px solid var(--line);padding-left:10px}
nav ul ul a{color:var(--sub);text-decoration:none;display:block;padding:1px 0}
nav a:hover{color:var(--acc)}
main{min-width:0}
section.tab{padding-bottom:28px;margin-bottom:28px;border-bottom:1px solid var(--line)}
h2{font-size:22px;margin:0 0 12px;padding-top:8px;text-wrap:balance}
h3{font-size:18px;margin:32px 0 8px;padding-left:10px;border-left:4px solid var(--brown);text-wrap:balance}
h4{font-size:15.5px;margin:22px 0 6px;text-wrap:balance}
p{margin:8px 0;max-width:72ch}
ul,ol{margin:8px 0;padding-left:1.4em;max-width:76ch}
li{margin:3px 0}
.tbl{overflow-x:auto;margin:10px 0 14px;border:1px solid var(--line);border-radius:8px;background:var(--card)}
table{border-collapse:collapse;width:100%;font-size:13.5px;line-height:1.55}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{background:var(--tint);font-weight:700;white-space:nowrap}
tr:last-child td{border-bottom:0}
td:first-child{white-space:nowrap}
figure{margin:14px 0}
figure.photo img{display:block;width:100%;max-width:760px;height:auto;border-radius:8px;border:1px solid var(--line);background:#fff}
figcaption{font-size:12.5px;color:var(--sub);margin-top:4px}
.svgwrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px}
.svgwrap svg{display:block;width:100%;min-width:600px;max-width:820px;height:auto;font-family:var(--f-ui)}
svg .ink{fill:var(--fg)} svg .quiet{fill:var(--sub)}
svg .edge{stroke:var(--sub);stroke-width:1} svg .grid{stroke:var(--line);stroke-dasharray:3 3}
svg .box{fill:none;stroke:var(--sub);stroke-width:1.25} svg .box.m{fill:var(--m);stroke:var(--acc);stroke-width:2}
svg .body{fill:none;stroke:var(--sub);stroke-width:1.25} svg .tint{fill:var(--tint)}
svg .win{fill:none;stroke:var(--sub);stroke-dasharray:4 3} svg .door{fill:var(--m);stroke:var(--acc);stroke-width:2} svg .acc{stroke:var(--acc)}
svg .wheel{fill:none;stroke:var(--sub);stroke-width:1.25}
.note{font-size:12.5px;color:var(--sub)}
@media (max-width:860px){.wrap{grid-template-columns:minmax(0,1fr);gap:16px}nav{position:static;max-height:none;border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--card)}nav ul ul{display:none}nav>ul{display:flex;flex-wrap:wrap;gap:4px 16px}nav>ul>li{margin:0}}
</style>
</head>
<body>
<div class="wrap">
<header class="top">
<h1>犬電 車両仕様</h1>
<p>3000系・4000系・5000系・6000系の仕様・編成・寸法・運転台。Claude Docs「<a href="https://claude.ai/artifact/YHkmDQBXrtmcSDu3W2ZfgA">犬村電鉄 車種別仕様</a>」（2026-11-23 時点）を、このフォルダに写したものです。直すときは Docs を直してから <code>python vehicle/build_spec.py</code> で書き出し直します。</p>
</header>
<nav aria-label="目次"><ul>__NAV__</ul></nav>
<main>__BODY__</main>
</div>
</body>
</html>
"""

if __name__ == "__main__":
    main()
