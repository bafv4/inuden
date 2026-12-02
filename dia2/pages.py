"""dia2 の日中パターン（出力フォルダ）を見比べるページを書き出す。
使い方（犬電 のフォルダで）: python dia2/pages.py ラベル=出力フォルダ … [書き出し先.html]
  例: python dia2/pages.py b1=dia2/out/b1 e240=dia2/out/e240 dia2/out/compare.html
  --only 快速,各停（奥雲線） を付けると、その種別の列車だけを出す（骨組みだけを見るとき）
各フォルダの pattern.json と設定ファイルの写しを読み、数時間ぶんの列車に展開して、指標・発着の並び・ダイヤグラム・列車ごとの待ち・待避・乗り換えを出す。
ページの見た目は page/compare_tmpl.html（これまでの比較ページ）と同じで、指標の欄だけ dia2 の評価に合わせた dia2/compare_tmpl.html を使う。
"""
import os, sys, json, glob
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from runtime import Runtime
from pattern import Pattern, U
from rules import Checker
from solve_pattern import expand, verify
from train import fmt

W0, W1 = 10 * 3600, 11 * 3600            # 指標を数える1時間（この間に始発駅を出る列車）
DW = (10 * 3600, 11 * 3600 + 1800)      # ダイヤグラムに描く範囲
MAJ = {"軒屋", "新犬村", "学院前", "就島", "高島", "秋田台", "新狛野", "犬塚", "奥雲温泉", "佐茂町", "蓮木市"}
ONLY = set()                            # --only で絞る種別（空なら全部）
BRANCH = {"学院前": "線内", "新狛野": "奥雲線", "犬塚": "奥雲線"}      # 接続する系統の始発駅 → 呼び名


def load(folder):
    cf = [f for f in glob.glob(os.path.join(folder, "*.toml"))]
    assert len(cf) == 1, (folder, cf)
    if os.path.exists(os.path.join(folder, "day.json")):       # 終日のダイヤ（dayplan.py・rush.py の出力）
        from dayplan import load_day
        cfg, rt, trains, meta = load_day(folder); pt = Pattern(cfg, rt); sv = cfg.raw["service"]
        for i, t in enumerate(trains): t.no = i          # day.json の並び（bansen.json の番号）
        main_of = {s["kind"]: i for i, s in enumerate(sv) if "connect" not in s}
        svc = {}
        for t in trains:
            nt = t.note or ""
            svc[t.tag] = int(nt[2:]) if nt.startswith("接続") else main_of.get(t.kind)     # 回送は系統なし（None）
        ev = meta.get("評価", {}) if isinstance(meta.get("評価"), dict) else {}
        pj = {"評価": sum(ev.values()), "内訳": ev, "状態": meta.get("状態", ""), "作り方": meta.get("作り方", "")}
        return cfg, pt, pj, trains, svc, os.path.basename(cf[0])
    cfg = Config.load(cf[0]); pt = Pattern(cfg, Runtime(cfg))
    pj = json.load(open(os.path.join(folder, "pattern.json"), encoding="utf-8"))
    C = pt.canonical()
    sol = {k: (v["D"], {x: int(h) for x, h in v["holds"].items()}, v["shift"]) for k, v in pj["classes"].items()}
    trains = expand(pt, C, sol)
    svc = {c.name(): c.svc for c in C}
    return cfg, pt, pj, trains, svc, os.path.basename(cf[0])


def note_of(cfg, t, svc):
    if svc.get(t.tag) is None: return ""
    s = cfg.raw["service"][svc[t.tag]]
    return BRANCH.get(s["origin"], "支線") if "connect" in s else ""


def kname(t, note): return t.kind + (f"（{note}）" if note else "")


def line_map(cfg, t):
    hasu = [s for s, _ in next(L for L in cfg.raw["line"] if L["name"] == "蓮木線")["stations"]]
    main = {s for L in cfg.raw["line"] if L["name"] != "蓮木線" for s, _ in L["stations"]}
    on_h = any(x in hasu[1:] for x in t.route); m = {}
    for x in t.route:
        if x in hasu[1:]: m[x] = "H"
        elif x == "学院前": m[x] = "H" if (on_h and not any(y in main and y != "学院前" for y in t.route)) else "M"
        else: m[x] = "M"
    return m


def rows(t, trk=None):
    out = []; trk = trk or {}
    for x in t.route:
        a, d, stp = t.times[x]
        if x == t.o: out.append([x, None, d, 1, t.shift, 0, trk.get(x)])
        elif x == t.d: out.append([x, a, None, 1, 0, 0, trk.get(x)])
        else: out.append([x, a, d, 1 if stp else 0, t.holds.get(x, 0), 0, trk.get(x)])
    return out


def pattern(label, folder):
    cfg, pt, pj, tr, svc, cfn = load(folder)
    ck = Checker(cfg); exp = set(cfg.raw["kinds"]["order"][:-1])
    cs, tc, pv = verify(pt, tr, W0 - 1800, W1 + 7200) if "day" not in pj.get("作り方", "") and not os.path.exists(os.path.join(folder, "day.json")) else verify(pt, tr, 0, 30 * 3600)
    from dayplan import passenger_view
    tr = passenger_view(cfg, tr)       # ここから先は旅客案内の列車（途中の駅まで各駅に止める列車は、各停と元の種別の2本に分ける）。判定は上で運用上の列車のまま数えた
    hour = sorted([t for t in tr if W0 <= t.dep(t.o) < W1], key=lambda t: (t.dir, t.dep(t.o)))
    notes = {id(t): note_of(cfg, t, svc) for t in tr}
    if ONLY:        # --only：その種別（例 快速・各停（奥雲線））の列車だけを出す。判定は全部の列車で数えたまま
        tr = [t for t in tr if kname(t, notes[id(t)]) in ONLY]
        hour = sorted([t for t in tr if W0 <= t.dep(t.o) < W1], key=lambda t: (t.dir, t.dep(t.o)))
    # 発着の並び（始発・終着の駅ごと、1時間の中の秒）
    ev = {}
    for t in hour:
        ev.setdefault(t.o + "発", []).append([round(t.dep(t.o)) % 3600, t.kind, notes[id(t)], t.d])
    for t in tr:
        if W0 <= t.arr(t.d) < W1: ev.setdefault(t.d + "着", []).append([round(t.arr(t.d)) % 3600, t.kind, notes[id(t)], t.o])
    gap = {}
    for k, L in ev.items():
        L.sort(); xs = [e[0] for e in L]
        if len(xs) > 1: gap[k] = min((xs[(i + 1) % len(xs)] - xs[i]) % 3600 for i in range(len(xs)))
    # 列車ごとの待ち
    waits = []; cnt = {}
    for t in hour:
        g = (t.dir, kname(t, notes[id(t)]), t.o, t.d); cnt[g] = cnt.get(g, 0) + 1
        hs = [[x, v] for x, v in t.holds.items() if v]
        waits.append({"key": "|".join(g) + f"|{cnt[g]}", "name": f"{'下り' if t.dir == 'D' else '上り'}　{kname(t, notes[id(t)])}　{t.o}→{t.d}", "nth": cnt[g],
                      "dep": fmt(t.dep(t.o)), "shift": t.shift, "holds": hs, "sum": t.shift + sum(v for _, v in hs), "kind": t.kind})
    # 待避（B が駅 x で A に抜かれる）。B が10時台に始発駅を出るもの
    ov = []; seen = set()
    for A, B, x, astop in ck.overtakes(tr):
        if not (W0 <= B.dep(B.o) < W1) or (id(B), x, id(A)) in seen: continue
        seen.add((id(B), x, id(A)))
        ov.append([kname(B, notes[id(B)]), f"{B.o}→{B.d} {fmt(B.dep(B.o))}", x, kname(A, notes[id(A)]), f"{A.d}行" + ("" if astop else "（通過・乗り換えできない）")])
    nov = len({(o[1], o[2]) for o in ov})
    # 支線の乗り換え待ち（接続する種別のうち、60秒以上あとの最初の列車まで）
    xf = []
    for t in hour:
        if not notes[id(t)]: continue
        s = cfg.raw["service"][svc[t.tag]]; st = s["origin"]; best = None
        for x in tr:
            if notes[id(x)] or x.kind not in s["connect"] or x.dir != t.dir or st not in x._i or not x.stopped(st): continue
            w = (t.dep(st) - x.arr(st)) if t.o == st else (x.dep(st) - t.arr(st))
            if w >= 60 and (best is None or w < best): best = w
        if best is not None: xf.append([kname(t, notes[id(t)]), f"{t.o}→{t.d} {fmt(t.dep(t.o))}", st, best])
    m = {"評価": pj["評価"], **{"点:" + k: v for k, v in pj["内訳"].items()},
         "待ち秒": sum(w["sum"] for w in waits), "優等の待ち秒": sum(w["sum"] for w in waits if w["kind"] in exp),
         "待避": nov, "乗換待ち秒": sum(x[3] for x in xf), "競合": len(cs) + len(tc) + len(pv)}
    off = {}            # 発車の位置：下りは軒屋発、上りは新犬村発の、15分枠の中の秒（系統の番号＋向き → 秒）。b1 の pattern.json のオフセットは書き出しの不具合で正しくないので、列車から出し直す
    for t in hour:
        if notes[id(t)]: continue
        x = "軒屋" if t.dir == "D" else "新犬村"
        if x not in t._i: continue
        k = f"{svc[t.tag]}{t.dir}"; v = round(t.dep(x)) % 900
        off[k] = min(off.get(k, v), v)
    sp = {}             # 新犬村の発車の間隔（種別ごと・向きごと、10時台に新犬村を出る列車。支線の系統は除く）：[最短, 最長]（2026-12-02 本人「新犬村で各種別の間隔がある程度一定に」）
    for dr in ("D", "U"):
        for kd in cfg.raw["kinds"]["order"]:
            xs = sorted({round(t.dep("新犬村")) % 3600 for t in tr if t.dir == dr and t.kind == kd and "新犬村" in t._i and t.stopped("新犬村") and not notes[id(t)] and W0 <= t.dep("新犬村") < W1})
            if len(xs) > 1:
                gs = [(xs[(i + 1) % len(xs)] - xs[i]) % 3600 for i in range(len(xs))]; sp[dr + kd] = [min(gs), max(gs)]
    trains = []
    bj = os.path.join(folder, "bansen.json"); TRK = {}       # 番線（bansen.py の結果があれば）
    if os.path.exists(bj):
        B = json.load(open(bj, encoding="utf-8"))["番線"]
        TRK = {id(t): B.get(str(t.no), {}) for t in tr}
    for i, t in enumerate(sorted(tr, key=lambda t: t.dep(t.o))):
        if t.dep(t.o) > DW[1] or t.arr(t.d) < DW[0]: continue
        trains.append({"id": f"t{i}", "kind": t.kind, "o": t.o, "d": t.d, "dir": t.dir, "note": notes[id(t)], "line": line_map(cfg, t), "rows": rows(t, TRK.get(id(t))), "cars": t.cars, "kai": t.note == "車両回送"})
    return {"label": label, "file": f"{os.path.relpath(folder).replace(os.sep, '/')}（{cfn}）", "how": pj.get("作り方", ""), "state": pj.get("状態", ""),
            "off": off, "sp": sp, "m": m, "n": len(hour), "ev": ev, "gap": gap, "waits": waits, "ov": ov, "xf": xf, "trains": trains,
            "score": cfg.raw["score"], "quad": bool(cfg.raw.get("quad")), "even": cfg.raw.get("build", {}).get("even", []), "nohold": {k: v for k, v in cfg.policy.items() if k.startswith("no_hold")}}


def main():
    global ONLY, W0, W1, DW
    args = sys.argv[1:]; out = os.path.join(HERE, "out", "compare.html")
    title = lead = None
    for opt in ("--title", "--lead"):          # --title ページの題、--lead 冒頭の説明
        if opt in args:
            i = args.index(opt); v = args[i + 1]; del args[i:i + 2]
            if opt == "--title": title = v
            else: lead = v
    for opt in ("--hour", "--range"):         # --hour 7:00,8:00（指標を数える時間：始発駅を出た時刻）、--range 6:30,9:30（ダイヤグラムの範囲）
        if opt in args:
            i = args.index(opt); v = [hms(z) for z in args[i + 1].split(",")]; del args[i:i + 2]
            if opt == "--hour": W0, W1 = v
            else: DW = tuple(v)
    if "--only" in args:
        i = args.index("--only"); ONLY = set(args[i + 1].split(",")); del args[i:i + 2]
    if args and args[-1].endswith(".html"): out = args.pop()
    pats = [pattern(*a.split("=", 1)) for a in args]
    cfg = Config.load(os.path.join(HERE, "inuden.toml"))
    L = {l["name"]: l for l in cfg.raw["line"]}
    main_st = L["本線"]["stations"]; km = dict((s, k) for s, k in main_st)
    D = {"pats": pats, "t0": DW[0], "t1": DW[1], "only": sorted(ONLY), "split_at": cfg.raw.get("cars", {}).get("split_at", ""),
         "main": [[s, k, s in MAJ] for s, k in main_st], "hasu": [[s, k, s in MAJ] for s, k in L["蓮木線"]["stations"]],
         "single": [[km[a], km[b]] for a, b in L["本線"]["single"]],
         "quad": sorted({(km[q["from"]], km[q["to"]]) for p in args for q in Config.load(glob.glob(os.path.join(p.split("=", 1)[1], "*.toml"))[0]).raw.get("quad", []) if q["line"] == "本線"})}      # 複々線の区間（どれかの案にあれば、ダイヤグラムに帯で示す）
    tmpl = open(os.path.join(HERE, "compare_tmpl.html"), encoding="utf-8").read()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if len(pats) == 1 and not ONLY and not title:      # 1案だけのとき（--title があればそちらを使う。2026-11-23 指定した題が使われていなかった）：題名と説明を、その案のページにする
        tmpl = tmpl.replace("<title>犬電 日中パターンの比較（dia2）</title>", f"<title>犬電 日中パターン {pats[0]['label'].split()[0]}</title>").replace("<h1>日中パターンの比較（一から組んだ案）</h1>", f"<h1>日中パターン {pats[0]['label']}</h1>")
    if ONLY: tmpl = tmpl.replace("<title>犬電 日中パターンの比較（dia2）</title>", "<title>犬電 日中パターンの骨組み</title>").replace("<h1>日中パターンの比較（一から組んだ案）</h1>", "<h1>日中パターンの骨組み（" + "・".join(sorted(ONLY)) + "）</h1>")
    if title: tmpl = tmpl.replace("<title>犬電 日中パターンの比較（dia2）</title>", f"<title>{title}</title>").replace("<h1>日中パターンの比較（一から組んだ案）</h1>", f"<h1>{title.replace('犬電 ', '')}</h1>")
    if lead: D["lead"] = lead
    hl = f"{fmt(W0)}〜{fmt(W1)}"
    tmpl = (tmpl.replace("10時台に始発駅を出た列車（1時間ぶん）の合計です。", f"{hl}に始発駅を出た列車の合計です。").replace("実際の量（10時台に始発駅を出た列車）", f"実際の量（{hl}に始発駅を出た列車）")
            .replace("<span class=\"meta\">10:00〜11:30。", f"<span class=\"meta\">{fmt(DW[0])}〜{fmt(DW[1])}。").replace("競合・終点・方針。9:30〜13:00", "競合・終点・方針。日中パターンは 9:30〜13:00、終日のダイヤは1日ぶん"))
    open(out, "w", encoding="utf-8").write(tmpl.replace("__DATA__", json.dumps(D, ensure_ascii=False).replace("</", "<\\/")))
    print("書き出し", out, [(p["label"], p["m"]["評価"], "判定", p["m"]["競合"]) for p in pats])


if __name__ == "__main__":
    main()
