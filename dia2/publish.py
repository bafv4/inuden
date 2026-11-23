"""公開ページ（GitHub Pages に出している page/dia_all.html・unyo.html・board.html と同じ形）を、dia2 の1日から書き出す
（2026-11-23 本人「今GitHub Pagesに公開しているHTMLと同じ形のものを出力できるようにしてください」）。
使い方（犬電 のフォルダで）: python dia2/publish.py 1日のフォルダ（bansen.py の出力） [出力フォルダ（既定 dia2/out/pages）] [--config 設定]
・画面は page/ のひな形（page_tmpl.html・board_tmpl.html）と LED の字の表（page/ledfont16.txt・ledfont24.txt）をそのまま使う。
  データの形は src/export.py・src/board.py・src/unyo.py と同じにして、dia2 の列車・運用のつながり・両数・番線（bansen.json）から作る。
・旅客案内の列車（dayplan.passenger_view：途中の駅まで各駅に止める列車は各停と元の種別の2本）で、列車番号・時刻・発車標を作る。
  運用表は運用上の列車（1本）で、列車番号は分けた2本の番号を「・」でつなぐ。
・列車番号の付け方は src/trainno.py と同じ（系統の千の位：1 快速 奥雲温泉発着・2 快速 ほか・3 急行 ほか・4 急行 蓮木市発着・
  5 各停・6 各停 高島発着・7 蓮木線内・8 奥雲線内・9 回送。下りは奇数・上りは偶数。増発は下3桁 501〜）。
・出力フォルダには index.html と route.html（停車駅のご案内）も page/ から写し、公開するのと同じ5つのページをそろえる。
  公開しているページを差し替えるときは、出力フォルダを page/ にする（それから commit・push すると .github/workflows/pages.yml が出す）。
"""
import os, sys, json, argparse, datetime, math, random, shutil, html as _h
from collections import Counter, defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); PAGE = os.path.join(ROOT, "page")
sys.path.insert(0, HERE)
from config import Config
from rules import Checker
from train import fmt
from dayplan import load_day, passenger_view
import cars as C
import unyo as UN


def T(h, m=0, s=0): return h * 3600 + m * 60 + s


MAJ_M = {"軒屋", "新犬村", "学院前", "就島", "高島", "秋田台", "新狛野", "犬塚", "奥雲温泉"}
MAJ_H = {"学院前", "佐茂町", "蓮木市"}
NOTE = {"接続3": "線内", "接続4": "奥雲線"}          # dia2 の系統 → 旧ページの注記
KC = {"快速": "rap", "急行": "exp", "各停": "loc", "回送": "dh"}


class Day:
    """1日のデータ：運用上の列車（op）・旅客案内の列車（pv）・番線・入換・列車番号"""
    def __init__(self, folder, cfg_path):
        self.cfg = cfg = Config.load(cfg_path)
        _, _, tr, meta = load_day(folder)
        for i, t in enumerate(tr): t.no = i            # day.json の並び＝bansen.json の番号
        self.op = tr; self.meta = meta; self.folder = folder
        bj = json.load(open(os.path.join(folder, "bansen.json"), encoding="utf-8"))
        self.trk = {int(k): v for k, v in bj["番線"].items()}
        self.shunts = bj.get("入換", [])
        self.pv = passenger_view(cfg, tr)
        self.parts = defaultdict(list)
        for p in self.pv: self.parts[p.no].append(p)
        self.links = Checker(cfg).link(tr)
        self.succ = {id(A): D for D, A in self.links.items() if A is not None}
        self.number()
        lines = {L["name"]: L for L in cfg.raw["line"]}
        self.MAIN = [(s, k) for s, k in lines["本線"]["stations"]]; self.HASU = [(s, k) for s, k in lines["蓮木線"]["stations"]]
        self.MN = [s for s, _ in self.MAIN]; self.HN = [s for s, _ in self.HASU]
        km = dict(self.MAIN); self.SINGLE = [[km[a], km[b]] for a, b in lines["本線"].get("single", [])]
        self.depots = list(cfg.raw["ops"]["depots"])

    # ---- 列車番号（src/trainno.py と同じ規則。旅客案内の列車に付ける）
    def system_of(self, t):
        if t.kind == "回送": return 9
        nt = NOTE.get(t.note or "")
        if nt == "線内": return 7
        if nt == "奥雲線": return 8
        if t.kind == "快速": return 1 if "奥雲温泉" in (t.o, t.d) else 2
        if t.kind == "急行": return 4 if "蓮木市" in (t.o, t.d) else 3
        return 6 if "高島" in (t.o, t.d) else 5

    def number(self):
        seq = defaultdict(int); self.no = {}; self.over = []; seen = set()
        for t in sorted(self.pv, key=lambda t: (t.dep(t.o), t.kind, t.o, t.d)):
            s = self.system_of(t); x = self.extra(t)
            seq[(s, x, t.dir)] += 1; n = seq[(s, x, t.dir)]
            v = (500 if x else 0) + 2 * n - (1 if t.dir == "D" else 0)
            if v > (999 if x else 499): self.over.append(t)
            no = f"{s}{v:03d}"
            if no in seen: self.over.append(t)
            seen.add(no); self.no[id(t)] = no

    def extra(self, t): return t.note == "増発"
    def no_op(self, t): return "・".join(self.no[id(p)] for p in self.parts[t.no])      # 運用上の列車の番号（分けた2本は「・」でつなぐ）
    def plat(self, t, x):
        v = self.trk.get(t.no, {}).get(x); return None if v is None else str(v)
    def cars(self, t):
        c = t.cars or [4]; return c[0], c[-1]
    def label(self, t): return "回送" if t.kind == "回送" else t.kind + ("（増発）" if self.extra(t) else "")
    def note(self, t):
        if t.note == "車両回送": return "車両だけの回送"
        return NOTE.get(t.note or "", "")
    def depot_name(self, X): return f"{X}車庫"
    def part_at(self, i, X, end):
        """運用上の列車 i の旅客案内の列車のうち、駅 X に着く（end="d"）・X を出る（end="o"）もの"""
        return next((p for p in self.parts[i] if getattr(p, end) == X), self.parts[i][0])

    def shunt_text(self):
        """到着後・発車前に引上線・留置線・折返し線・車庫へ出入りする動き（src/export.py の shunt と同じ文）。旅客案内の列車 id → 文の列"""
        out = defaultdict(list)
        for z in self.shunts:
            X = z["駅"]; nm = z["線"]; A = self.op[z["着いた列車"]]; Dt = self.op[z["出る列車"]]
            a = self.part_at(A.no, X, "d"); d = self.part_at(Dt.no, X, "o")
            out[id(d)].append(f"発車前 {nm}から {fmt(z['戻る'])} にホームへ（{self.no[id(a)]} で {fmt(a.arr(X))} に着いた編成）")
            out[id(a)].append(f"到着後 {fmt(z['出る'])} に{nm}へ（{self.no[id(d)]} になって {fmt(d.dep(X))} に発車）")
        return out

    def after(self, t):
        """着いたあとの行き先（増発の表）：つながる次の列車から"""
        n = self.succ.get(id(t))
        if n is None: return f"{t.d}に置く"
        if n.kind == "回送":
            while n.kind == "回送" and id(n) in self.succ and self.succ[id(n)].kind == "回送": n = self.succ[id(n)]
            return f"{self.depot_name(n.d) if n.d in self.depots else n.d}へ回送"
        return f"{n.kind}{n.d}行（{self.no[id(self.part_at(n.no, n.o, 'o'))]}）で折り返し"


def line_map(day, t):
    on_h = any(x in day.HN[1:] for x in t.route); m = {}
    for x in t.route:
        if x in day.HN[1:]: m[x] = "H"
        elif x == "学院前": m[x] = "H" if (on_h and not any(y in day.MN and y != "学院前" for y in t.route)) else "M"
        else: m[x] = "M"
    return m


def _ms(v): v = int(round(v)); return (f"{v // 60}分{v % 60:02d}秒" if v % 60 else f"{v // 60}分") if v >= 60 else f"{v}秒"


def waits(t): return "、".join(f"{k} {v // 60}分{v % 60:02d}秒" if v >= 60 else f"{k} {v}秒" for k, v in t.holds.items() if v)


# ================================================================ ダイヤ（dia_all.html。src/export.py の終日・FINAL の形）
def dia_all(day, out):
    cfg = day.cfg; T0, T1 = T(4, 45), T(25, 30)
    ck = Checker(cfg); cs = ck.conflicts(day.op) + ck.terminal_conflicts(day.op) + ck.policy_violations(day.op)
    sh = day.shunt_text()
    trains = []
    for i, t in enumerate(sorted(day.pv, key=lambda t: t.dep(t.o))):
        if t.dep(t.o) > T1: continue
        co, cd = day.cars(t)
        rows = []
        for x in t.route:
            ar, dp, stp = t.times[x]; p = day.plat(t, x); tk = f"{p}番線" if p else None
            if x == t.o: rows.append([x, None, dp, 1, t.holds.get(x, 0), tk])
            elif x == t.d: rows.append([x, ar, None, 1, 0, tk])
            else: rows.append([x, ar, dp, 1 if stp else 0, t.holds.get(x, 0), tk])
        trains.append({"id": f"t{i}", "kind": t.kind, "label": day.label(t), "o": t.o, "d": t.d, "dir": t.dir, "cars": co if co == cd else f"{co}→{cd}",
                       "no": day.no[id(t)], "extra": day.extra(t), "after": day.after(t) if day.extra(t) and t.d == "軒屋" else "", "note": day.note(t),
                       "local": day.note(t) in ("線内", "奥雲線"), "line": line_map(day, t), "rows": rows, "shunt": sh.get(id(t), [])})
    ext = sorted([t for t in day.pv if day.extra(t) and t.d == "軒屋"], key=lambda t: t.arr("軒屋"))
    extras = [{"kind": t.kind, "label": day.label(t), "o": t.o, "dep": t.dep(t.o), "mid": t.dep("新犬村") if "新犬村" in t.times else None,
               "arr": t.arr("軒屋"), "cars": day.cars(t)[0], "wait": waits(t), "after": day.after(t)} for t in ext]
    L, _ = UN.ledger(cfg, day.op)
    stab = []
    firsts = defaultdict(list)
    for D_, A in day.links.items():
        if A is None: firsts[D_.o].append(D_)
    for X, v in sorted(L.items(), key=lambda z: -z[1]["朝に要る"]):
        if not v["朝に要る"]: continue
        fs = sorted(firsts.get(X, []), key=lambda t: t.dep(t.o))
        stab.append({"st": X, "n": v["朝に要る"], "cap": v["置ける数"],
                     "first": "、".join(f"{fmt(t.dep(t.o))} {t.kind}{t.d}行" for t in fs[:6]) + ("…" if len(fs) > 6 else "")})
    nk = [t for t in day.pv if t.d == "軒屋" and t.kind != "回送" and T(7, 30) <= t.arr("軒屋") <= T(9, 0)]
    _comp = {}
    for t in ext: _comp.setdefault(t.kind, Counter())[t.o] += 1
    comp = "・".join(f"{k}{sum(_comp[k].values())}（" + "・".join(f"{o}発{n}" for o, n in _comp[k].items()) + "）" for k in ("快速", "急行", "各停") if k in _comp)
    up = sum(1 for t in trains if t["dir"] == "U"); dn = len(trains) - up
    n_kai = sum(1 for t in day.op if t.kind == "回送")
    D = {"t0": T0, "t1": T1, "scrollTo": T(6, 30),
         "lead": "始発から終電までの1日ぶんのダイヤです。日中パターン（15分ごとに各停・急行・快速）を始発から当てはめ、朝の上り（軒屋着7:00〜9:30）の急行・各停を探し直して"
                 f"増発{len(ext)}本を入れ、早朝・深夜は各停を中心に間引いています。回送・運用・両数・番線まで入れています（dia2 の {os.path.relpath(day.folder, ROOT).replace(os.sep, '/')}）。"
                 "途中の駅まで各駅に止める快速は、案内では各停と快速の2本に分けて載せています（運用上は1本）。",
         "facts": [["列車本数（終日。回送を含む）", f"<span class='n'>{len(trains)}</span>本", f"上り{up}・下り{dn}（回送{n_kai}本）"],
                   ["朝の増発（上り）", f"<span class='n'>{len(ext)}</span>本", comp],
                   ["軒屋着 7:30〜9:00", f"<span class='n'>{len(nk)}</span>本", "上り・ピーク方向"],
                   ["競合", f"<span class='n'>{len(cs)}</span>件", "続行・駅の在線・単線の行き違い・学院前の内外線・折返し・本人の方針"]],
         "notes": [], "main": [[s, k, s in MAJ_M] for s, k in day.MAIN], "hasu": [[s, k, s in MAJ_H] for s, k in day.HASU], "single": day.SINGLE,
         "trains": trains, "extras": extras, "stab": stab,
         "title": "始発から終電までのダイヤ", "pagetitle": "犬電 終日ダイヤ", "noExtraHi": True, "noWaitHi": True,
         "links": [["車両運用表", "unyo.html", "編成1本ずつの動きと、日またぎの順序"]]}
    tmpl = open(os.path.join(PAGE, "page_tmpl.html"), encoding="utf-8").read()
    page = tmpl.replace("__DATA__", json.dumps(D, ensure_ascii=False).replace("</", "<\\/"))
    page = page.replace("<title>犬電 朝ダイヤ</title>", "<title>" + D["pagetitle"] + "</title>", 1)
    if "charset" not in page[:300].lower(): page = '<meta charset="utf-8">' + chr(10) + page
    open(os.path.join(out, "dia_all.html"), "w", encoding="utf-8").write(page)
    print("書き出し dia_all.html  列車", len(trains), "競合", len(cs), "番号の重なり・あふれ", len(day.over))


# ================================================================ 発車標（board.html。src/board.py と同じ形）
EN = {"軒屋": "Nokiya", "土佐浜": "Tosahama", "大手通": "Otedori", "裏町": "Uramachi", "高砂町": "Takasagocho", "千代町": "Sendaicho", "境橋": "Sakaibashi", "新犬村": "Shin-Inumura", "船場町": "Sembacho", "錦町": "Nishikicho", "羅丹庵": "Ranian", "学院前": "Gakuin-mae", "瑞法院": "Zuihoin", "本位堂": "Hon-ido", "城見台": "Shiromidai", "就島": "Shujima", "高島公園": "Takashima-koen", "高島": "Takashima", "西高島": "Nishi-Takashima", "吹上台": "Fukiagedai", "朝日台": "Asahidai", "岩瀬": "Iwase", "秋田台": "Akitadai", "院庄": "In-nosho", "三宅": "Miyake", "戌居": "Inui", "狛野": "Komano", "新狛野": "Shin-Komano", "北川津": "Kita-Kawatsu", "星野": "Hoshino", "犬塚": "Inuzuka", "長坂": "Nagasaka", "下岩田": "Shimoiwata", "羽土": "Hado", "小椋": "Ogura", "東松田": "Higashi-Matsuda", "東蔵寺": "Tozoji", "奥雲口": "Ogumoguchi", "霧里": "Kirinosato", "奥雲温泉": "Ogumo-Onsen", "甲斐野": "Kaino", "佐茂町": "Samocho", "北洋台": "Hokuyodai", "売布": "Urufu", "丑島": "Ushijima", "桜湧水": "Sakurayusui", "牧羊町": "Bokuyocho", "蓮木市": "Hasukishi"}
BOUND_EN = {"上り 学院前・軒屋方面": "for Gakuin-mae / Nokiya", "下り 蓮木市方面": "for Hasukishi", "上り 軒屋方面": "for Nokiya",
            "下り 犬塚・蓮木市方面": "for Inuzuka / Hasukishi", "下り 犬塚・奥雲温泉方面": "for Inuzuka / Ogumo-Onsen", "下り 奥雲温泉方面": "for Ogumo-Onsen"}
BOUNDS = ["上り 軒屋方面", "上り 学院前・軒屋方面", "下り 犬塚・蓮木市方面", "下り 犬塚・奥雲温泉方面", "下り 奥雲温泉方面", "下り 蓮木市方面"]


def board(day, out):
    sys.path.insert(0, os.path.join(ROOT, "src")); import ledfont          # 字の表を読むだけ（src は書き換えない）
    BI = {n: i for i, n in enumerate(BOUNDS)}
    ST = day.MN + [s for s in day.HN if s != "学院前"]
    _MN = day.MN; _HN = [s for s in day.HN if s != "学院前"]
    NO = {s: (i + 1 if i < _MN.index("北川津") else 61 + i - _MN.index("北川津")) for i, s in enumerate(_MN)}
    NO.update({s: 41 + j for j, s in enumerate(_HN)})
    SI = {s: i for i, s in enumerate(ST)}; IDX = {s: i for i, s in enumerate(day.MN)}
    I_GAKU, I_INU = IDX["学院前"], IDX["犬塚"]; HN1 = set(day.HN[1:])
    def bound(t, x, k):
        up = t.dir == "U"
        if x in HN1: return "上り 学院前・軒屋方面" if up else "下り 蓮木市方面"
        if up: return "上り 軒屋方面"
        nxt = t.route[k + 1] if k + 1 < len(t.route) else None
        if x == "学院前" and nxt in HN1: return "下り 蓮木市方面"
        i = IDX[x]
        if i < I_GAKU: return "下り 犬塚・蓮木市方面"
        if i < I_INU: return "下り 犬塚・奥雲温泉方面"
        return "下り 奥雲温泉方面"
    trains = []; labels = defaultdict(Counter); nolane = Counter(); dirs = defaultdict(set)
    sp = day.cfg.raw.get("cars", {}).get("split_at")
    for t in sorted(day.pv, key=lambda t: t.dep(t.o)):
        co, cd = day.cars(t); stops = []
        for k, x in enumerate(t.route):
            ar, dp, stp = t.times[x]; p = day.plat(t, x)
            if p is None: nolane[(t.kind, x)] += 1
            elif k < len(t.route) - 1: labels[(x, p)][bound(t, x, k)] += 1
            else: labels[(x, p)]
            b = BI[bound(t, x, k)] if k < len(t.route) - 1 else None
            if b is not None and t.kind != "回送" and (stp or x == t.o): dirs[x].add(b)
            stops.append([SI[x], None if ar is None else int(ar), None if dp is None else int(dp), 1 if (stp or x in (t.o, t.d)) else 0, p, b])
        trains.append([day.no[id(t)], t.kind, t.d, t.o, t.dir, co, cd, sp if co != cd else None, 1 if day.extra(t) else 0, stops])
    if nolane: print("   番線が決まっていない停車・通過（発車標には番線なしで出す）", sum(nolane.values()), dict(nolane.most_common(6)))
    stations = []
    for s in ST:
        ps = sorted({p for (x, p) in labels if x == s}, key=lambda z: int(z) if z.isdigit() else 99); pl = []
        for p in ps:
            c = labels[(s, p)]; tot = sum(c.values())
            if not tot: pl.append([p, "当駅止まり（到着のみ）", "Arrivals only", 1]); continue
            names = [n for n, v in c.most_common() if v >= max(3, tot * 0.1)][:2] or [c.most_common(1)[0][0]]
            pl.append([p, " / ".join(names), " / ".join(BOUND_EN[n] for n in names), 0])
        stations.append([s, "H" if s in HN1 else "M", EN[s], pl, NO[s], sorted(dirs[s])])
    D = {"bounds": [[n, BOUND_EN[n]] for n in BOUNDS], "src": os.path.relpath(day.folder, ROOT).replace(os.sep, "/"), "made": datetime.date.today().isoformat(),
         "stations": stations, "trains": trains, "count": sum(1 for t in day.pv if t.kind != "回送"), "deadhead": sum(1 for t in day.pv if t.kind == "回送")}
    tmpl = open(os.path.join(PAGE, "board_tmpl.html"), encoding="utf-8").read()
    js = json.dumps(D, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    LF = {}
    for n in ledfont.SIZES:
        tb = ledfont.load(os.path.join(PAGE, f"ledfont{n}.txt"), n); LF[str(n)] = {"n": {}, "b": {}}
        for (v, cp), g in tb.items(): LF[str(n)][v][chr(cp)] = [g["w"], ledfont.tohex(g["rows"])]
    lf = json.dumps(LF, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    used = {ch for s in stations for ch in s[0]} | {ch for t in trains for ch in t[1] + t[2]}       # 盤面に出る字（駅名・種別・行先）
    miss = sorted(ch for ch in used if ch not in LF["16"]["n"] and not ch.isspace() and ch not in "/・")
    open(os.path.join(out, "board.html"), "w", encoding="utf-8").write(tmpl.replace("__DATA__", js).replace("__LEDFONT__", lf))
    print("書き出し board.html  列車", len(trains), "駅", len(stations), "番線", sum(len(s[3]) for s in stations), "／LEDの字の表にない字", "".join(miss) or "なし")


# ================================================================ 車両運用表（unyo.html。src/unyo.py と同じ考え方・同じ形）
def unyo_page(day, out):
    cfg = day.cfg; tr = day.op
    CO = lambda t: day.cars(t)[0]; CD = lambda t: day.cars(t)[1]; sp = cfg.raw["cars"].get("split_at")
    SPL = lambda t: sp if (t.cars and len(t.cars) == 2 and t.cars[0] != t.cars[1]) else None
    DEPOT = tuple(day.depots); DEPOT_NAME = {X: day.depot_name(X) for X in DEPOT}
    DEPOT_STAY = int(os.environ.get("DEPOT_STAY", "7200")); SWAP = os.environ.get("SWAP", "1") != "0"
    def km(t): return C.km(cfg, t.route)
    chains = C.chains(cfg, tr)
    base = [c for c in chains if not all(t.note == "車両回送" for t in c)]
    hauls = [t for c in chains if all(t.note == "車両回送" for t in c) for t in c]
    def is_oku(c): return any(NOTE.get(t.note or "") == "奥雲線" for t in c)
    def small(c): return is_oku(c) or min(min(CO(t), CD(t)) for t in c) == 2        # 1日のうちに2両まで減る運用は、2両の編成を基本にする（8両は 2＋4＋2）
    def make(c, size, get):
        """運用 c の朝の組み方：基本（small なら2両・ほかは4両）＋2両（端数）＋4両ずつ"""
        us = [get(2 if small(c) else 4, "基本")]; r = size - us[0].size
        if r % 4 == 2: us.append(get(2, "付属")); r -= 2
        while r >= 4: us.append(get(4, "付属")); r -= 4
        return us
    def cat(c):
        if is_oku(c): return "奥雲線内"
        if sum(1 for t in c if t.kind != "回送") <= 2: return "増発"
        if sum(1 for t in c if NOTE.get(t.note or "") == "線内") > len(c) / 2: return "蓮木線内"
        return "本線"
    ORDER = {"本線": 0, "蓮木線内": 1, "奥雲線内": 2, "増発": 3}; FIRST = {"本線": 1, "蓮木線内": 41, "奥雲線内": 51, "増発": 61}
    base.sort(key=lambda c: (ORDER[cat(c)], c[0].dep(c[0].o)))
    num = {}; cnt = Counter()
    for c in base: k = cat(c); num[id(c)] = FIRST[k] + cnt[k]; cnt[k] += 1
    uno = lambda c: f"{num[id(c)]:02d}"; BYNO = {uno(c): c for c in base}
    # 編成の組み方は fleet.py で1日全体を見て決める（区間ごとに4両の本数・2両の本数。両数の合計が最少になる形。2026-11-23 本人「運用の組み方をうまくする」）
    import fleet as FL
    RES, STOCK, _ = FL.solve(day, verbose=False)
    def legc(t): return [RES[(id(t), j)] for j in range(len(FL.legs_of(day, t)))]
    def sizes(v): return [4] * v[4] + [2] * v[2]                       # 4両を先に（先頭が基本の編成）
    def diff(v1, v2): return [s_ for s_ in (4, 2) for _ in range(max(0, v1[s_] - v2[s_]))], [s_ for s_ in (4, 2) for _ in range(max(0, v2[s_] - v1[s_]))]
    EV = []
    for c in base:
        for t in c:
            L = legc(t)
            if len(L) == 2:                                             # 犬塚での分割・併合
                dr, ad = diff(L[0], L[1])
                if dr: EV.append((t.arr(sp), 0, "cut", sp, dr, c, t))
                if ad: EV.append((t.dep(sp), 2, "join", sp, ad, c, t))
        for a, b in zip(c, c[1:]):
            dr, ad = diff(legc(a)[-1], legc(b)[0])
            if dr: EV.append((a.arr(a.d), 0, "cut", a.d, dr, c, a))
            if ad: EV.append((b.dep(b.o), 2, "join", b.o, ad, c, b))
    for t in hauls:
        sz = sizes(legc(t)[0])
        EV.append((t.dep(t.o), 2, "hdep", t.o, sz, None, t)); EV.append((t.arr(t.d), 1, "harr", t.d, sz, None, t))
    first_in = {}                    # 駅ごとの、その日はじめて車両が置かれる時刻（切り離し・車両だけの回送の着・運用の終わり）
    for tm, _, kind, X, *_r in EV:
        if kind in ("cut", "harr"): first_in[X] = min(first_in.get(X, 10 ** 9), tm)
    for c in base: first_in[c[-1].d] = min(first_in.get(c[-1].d, 10 ** 9), c[-1].arr(c[-1].d))
    LATE = {id(c) for c in base if c[0].dep(c[0].o) >= first_in.get(c[0].o, 10 ** 9)}     # その駅に車両が置かれたあとに始まる運用：前の晩から取り置かず、始まる時刻にその駅の車両で組む（fleet.py と同じ考え方。2026-11-23）
    for c in base:
        if id(c) in LATE: EV.append((c[0].dep(c[0].o) - 1, 2, "start", c[0].o, sizes(legc(c[0])[0]), c, c[0]))
        EV.append((c[-1].arr(c[-1].d), 0, "end", c[-1].d, None, c, c[-1]))       # 運用を終えた編成はその時刻から駅に置く（ほかの運用の増結に使える。fleet.py と同じ）
    EV.sort(key=lambda e: (e[0], e[1]))
    class Unit:
        n = 0
        def __init__(s, size): Unit.n += 1; s.id = Unit.n; s.size = size; s.log = []
    def pick(lst, n):
        f4 = [u for u in lst if u.size == 4]; f2 = [u for u in lst if u.size == 2]; got = []
        need4, need2 = {8: (2, 0), 6: (1, 1), 4: (1, 0), 2: (0, 1)}[n]
        while need4 > 0:
            if f4: got.append(f4.pop(0)); need4 -= 1
            elif len(f2) >= 2 + need2: got += [f2.pop(0), f2.pop(0)]; need4 -= 1
            else: return None
        while need2 > 0:
            if f2: got.append(f2.pop(0)); need2 -= 1
            else: return None
        return got
    bad = []
    def run_day(comp, pool, dayno, rec=None):
        """rec を渡すと、駅ごと・長さごとに、その日に置いてある編成の数のいちばん少ないときを入れる（ずっと使われない編成を外すため）"""
        new = []; riding = {}
        def note_pool():
            if rec is None: return
            for X in set(pool) | {k[0] for k in rec}:
                for sz in (2, 4):
                    v = sum(1 for u in pool.get(X, []) if u.size == sz); rec[(X, sz)] = min(rec.get((X, sz), v), v)
        for no, us in comp.items():
            for i, u in enumerate(us): u.log.append((dayno, 0, "朝", BYNO[no][0].o, "基本" + no if i == 0 else f"付属{no}-{i}"))      # 付属の番号は編成の中の位置（2026-11-23 長さの違う付属が2本付くと、名前が別の編成を指していた）
        for X, L in pool.items():
            for u in L: u.log.append((dayno, 0, "朝", X, "留置"))
        note_pool()
        def take(X, szs, tm, why):
            got = []
            for sz in szs:
                u = next((u for u in pool[X] if u.size == sz), None)
                if u is None:
                    u = Unit(sz); new.append((X, sz, tm, why)); u.log.append((dayno, 0, "朝", X, "留置"))
                else: pool[X].remove(u)
                got.append(u)
            return got
        for tm, _, kind, X, n, c, t in EV:
            if kind == "cut":
                us = []; no = uno(c)
                for sz in n:                 # 外す長さごとに：同じ長さが2本以上あれば先に付いていた方を外す（同じ編成が同じ運用に居つかないように）
                    k = next((i for i, u in enumerate(comp[no]) if u.size == sz), None) if SWAP else max((i for i, u in enumerate(comp[no]) if u.size == sz), default=None)
                    if k is None:
                        if dayno == 1: bad.append(("外す長さの編成がない", no, fmt(tm), X, sz))
                        continue
                    us.append(comp[no].pop(k))
                for u in us: pool[X].append(u); u.log.append((dayno, tm, "切り離し", X, no))
            elif kind == "join":
                for u in take(X, n, tm, f"運用{uno(c)}への増結"): comp[uno(c)].append(u); u.log.append((dayno, tm, "増結", X, uno(c)))
            elif kind == "hdep":
                us = take(X, n, tm, "車両だけの回送"); riding[id(t)] = us
                for u in us: u.log.append((dayno, tm, "回送発", X, t.d))
            elif kind == "harr":
                for u in riding.pop(id(t)): pool[X].append(u); u.log.append((dayno, tm, "回送着", X, t.o))
            elif kind == "start":
                us = take(X, n, tm, f"運用{uno(c)}の始まり"); comp[uno(c)] = us
                for u in us: u.log.append((dayno, tm, "入る", X, uno(c)))
            elif kind == "end":
                no = uno(c)
                for u in comp[no]: pool[X].append(u); u.log.append((dayno, tm, "終わり", X, no))
                comp[no] = []
            note_pool()
        for no, us in comp.items():
            c = BYNO[no]
            for u in us: u.log.append((dayno, c[-1].arr(c[-1].d), "夜", c[-1].d, no))
        for X, L in pool.items():
            for u in L: u.log.append((dayno, T(27, 0), "夜", X, "留置"))
        return new
    def night(comp, pool):
        at = defaultdict(list)
        for no, us in comp.items():
            for u in us: at[BYNO[no][-1].d].append(u)
        for X, L in pool.items(): at[X] += L
        for X in at: at[X].sort(key=lambda u: (u.log[-1][1], u.id))
        ncomp = {}; npool = defaultdict(list); new = []
        for X in sorted(set(at) | {c[0].o for c in base}):
            A = at[X]; S = sorted([c for c in base if c[0].o == X and id(c) not in LATE], key=lambda c: c[0].dep(X))
            def get(sz, why):
                for u in A:
                    if u.size == sz: A.remove(u); return u
                u = Unit(sz); new.append((X, sz, why)); return u
            for c in S: ncomp[uno(c)] = [get(sz, uno(c)) for sz in sizes(legc(c[0])[0])]      # 朝の組み方は fleet.py の決めたとおり
            npool[X] = list(A)
        for c in base:
            if id(c) in LATE: ncomp[uno(c)] = []
        return ncomp, npool, new
    pool = defaultdict(list)                  # はじめの晩：fleet.py が決めた、朝4時に駅・車庫に置く編成を作り、翌朝の運用に割り当てる
    for (X, sz), k in STOCK.items():
        for _ in range(k): u = Unit(sz); u.log.append((0, T(27, 0), "夜", X, "留置")); pool[X].append(u)
    comp, pool, _ = night({}, pool)
    hist = []; sig_prev = None; steady = None
    for d in range(1, 41):
        sig = (tuple(sorted((no, tuple(u.size for u in us)) for no, us in comp.items())), tuple(sorted((X, tuple(sorted(u.size for u in L))) for X, L in pool.items() if L)))
        new_d = run_day(comp, pool, d)
        comp, pool, new_n = night(comp, pool)
        hist.append((d, len(new_d), len(new_n), Unit.n))
        if os.environ.get("DEBUG_UNYO") and (new_d or new_n): print(f"    {d}日目に足した編成：", [(X, sz, fmt(tm), why) for X, sz, tm, why in new_d][:12], new_n[:6])
        if sig == sig_prev and not new_d and not new_n and steady is None: steady = d
        sig_prev = sig
        if steady and d >= steady + 1: break
    n_before = Unit.n
    # 落ち着いた日に、駅に一日じゅう置いたままの編成（置いてある数のいちばん少ないときの数）を外し、また回す。外せるものがなくなるまで（2026-11-23 本人「編成の数が多い理由を調べて減らす」：
    # はじめは車両を置いていない状態から回して、足りないたびに足すので、1日目などに足した編成が余ったまま回り続けていた）
    removed = 0
    for _ in range(30):
        rec = {}; d += 1
        new_d = run_day(comp, pool, d, rec); comp, pool, new_n = night(comp, pool)
        rm = {k: v for k, v in rec.items() if v > 0}
        if not rm and not new_d and not new_n: break
        for (X, sz), k in rm.items():
            for _ in range(k):
                u = next((u for u in pool.get(X, []) if u.size == sz), None)
                if u is not None: pool[X].remove(u); removed += 1
    for _ in range(3):               # 外したあと、足すものがない日が続くことを確かめる
        d += 1; new_d = run_day(comp, pool, d); comp, pool, new_n = night(comp, pool)
        hist.append((d, len(new_d), len(new_n), Unit.n))
        if new_d or new_n: print("   注意：外したあとに足した編成がある", new_d[:3], new_n[:3])
    print(f"   ずっと置いたままの編成を外した：{removed} 本")
    for b in bad[:5]: print("   注意：", b)
    units = {}
    for us in comp.values():
        for u in us: units[u.id] = u
    for L in pool.values():
        for u in L: units[u.id] = u
    DD = hist[-1][0]; roles = {}; stock = Counter()
    for u in units.values():
        lg = [x for x in u.log if x[0] == DD]
        if not lg: continue
        e0 = lg[0]; nm, st = (e0[4] if e0[4] != "留置" else None), e0[3]
        if nm is None: stock[(st, u.size)] += 1; nm = f"留置 {st} {u.size}両-{stock[(st, u.size)]}"
        stay = 0; in_since = None
        for (_, tm, kind, X, info) in lg:
            if kind in ("切り離し", "回送着", "入庫", "終わり") and X in DEPOT: in_since = tm
            elif kind == "朝" and info == "留置" and X in DEPOT: in_since = T(4, 0)
            elif kind in ("増結", "回送発", "入る") and in_since is not None: stay = max(stay, tm - in_since); in_since = None
        end = lg[-1][3]
        roles[nm] = dict(size=u.size, start=lg[0][3], end=end, endt=lg[-1][1], log=lg, day_depot=stay >= DEPOT_STAY, night_depot=end in DEPOT,
                         visit=(stay >= DEPOT_STAY) or end in DEPOT, unit=u.id)
    nxt = {}
    for no, us in comp.items():
        for i, u in enumerate(us): nxt[u.id] = "基本" + no if i == 0 else f"付属{no}-{i}"
    st2 = Counter()
    for X, L in pool.items():
        for u in L: st2[(X, u.size)] += 1; nxt[u.id] = f"留置 {X} {u.size}両-{st2[(X, u.size)]}"
    pi = {nm: nxt[r["unit"]] for nm, r in roles.items()}
    if set(pi.values()) != set(roles): print("   注意：定常の形になっていない", sorted(set(roles) - set(pi.values()))[:5])
    def cycles(p):
        seen = set(); res = []
        for r in sorted(p):
            if r in seen: continue
            cyc = []; x = r
            while x not in seen and x in p: seen.add(x); cyc.append(x); x = p[x]
            res.append(cyc)
        return res
    def runs_of(cyc):
        v = [roles[r]["visit"] for r in cyc]; n = len(v)
        if not any(v): return [10 ** 4]
        i0 = v.index(True); run = 0; res = []
        for k in range(1, n + 1):
            if v[(i0 + k) % n]:
                if run: res.append(run)
                run = 0
            else: run += 1
        return res
    def maxrun(cyc): return max(runs_of(cyc) or [0])
    LIM = int(os.environ.get("DEPOT_GAP", str(cfg.raw.get("inspection", {}).get("daily_gap", 2))))
    def score(p):
        cs_ = cycles(p); rs = [r for c in cs_ for r in runs_of(c)]
        return (sum(max(0, r - LIM) for r in rs), len(cs_), max(rs or [0]))
    grp = defaultdict(list)
    for nm, r in roles.items(): grp[(r["end"], r["size"])].append(nm)
    pairs = [(a, b) for L in grp.values() for i, a in enumerate(L) for b in L[i + 1:]]
    s0 = score(pi); best = (s0, dict(pi)); ITER = int(os.environ.get("ITER", "120000"))
    for seed in range(int(os.environ.get("SEEDS", "4"))):
        rnd = random.Random(seed + int(os.environ.get("SEED", "1"))); cur = dict(pi); c = score(cur)
        for it in range(ITER):
            if not pairs: break
            a, b = rnd.choice(pairs); cur[a], cur[b] = cur[b], cur[a]; s_ = score(cur)
            temp = max(0.01, 1.0 - it / ITER)
            if s_ <= c or rnd.random() < math.exp(-((s_[0] - c[0]) + 0.2 * (s_[1] - c[1])) / temp): c = s_
            else: cur[a], cur[b] = cur[b], cur[a]
            if c < best[0]: best = (c, dict(cur))
        if best[0][:2] == (0, len({r["size"] for r in roles.values()})): break
    bs, pi = best
    CYC = sorted(cycles(pi), key=lambda c: -len(c))
    def idle(nm):
        """役 nm の、駅・車庫で待っている時間 [(駅, 始め, 終わり)]（その日の中。朝は4時から、夜は27時まで）"""
        res = []; at = None
        for (_, tm, kind, X, info) in roles[nm]["log"]:
            if kind == "朝":
                if info == "留置": at = (X, T(4, 0))
            elif kind in ("切り離し", "回送着", "終わり"): at = (X, tm)
            elif kind in ("増結", "回送発", "入る") and at is not None: res.append((at[0], at[1], tm)); at = None
            elif kind == "夜" and at is not None: res.append((at[0], at[1], T(27, 0))); at = None
        return res
    if os.environ.get("DEBUG_UNYO"):        # 原因を探すとき：その時刻に、各編成がどこにいるか（走っている・駅で待つ・運用の始まりを待つ）
        tq = int(os.environ["DEBUG_UNYO"]) if os.environ["DEBUG_UNYO"].isdigit() else T(8, 20)
        where = Counter(); idle = []
        for u in units.values():
            lg = [x for x in u.log if x[0] == DD and x[1] <= tq]
            if not lg: continue
            _, tm, kind, X, info = lg[-1]
            if kind == "朝" and info != "留置":
                no = info[2:].split("-")[0]; c0 = BYNO[no][0]; c9 = BYNO[no][-1]
                if c0.dep(c0.o) <= tq <= c9.arr(c9.d): where["走る運用に付いている"] += u.size
                else: where[f"運用の始まりを待つ（{X}）"] += u.size; idle.append((no, X, fmt(c0.dep(c0.o)), u.size))
            elif kind == "増結": where["走る運用に付いている"] += u.size
            elif kind == "回送発": where["車両だけの回送で運ばれている"] += u.size
            else: where[f"駅・車庫で待つ（{X}）"] += u.size
        print("   ", fmt(tq), "に各編成がいるところ（両）：", dict(sorted(where.items(), key=lambda z: -z[1])))
        print("    運用の始まりを待つ編成：", sorted(idle, key=lambda z: z[2])[:20])
        print("    足した編成（日, その日に足した, 夜に足した, 総数）：", hist)
        never = Counter((r["start"], r["size"]) for nm, r in roles.items() if all(x[2] in ("朝", "夜") for x in r["log"]) and nm.startswith("留置"))
        print("    1日じゅう使われない編成（駅, 両数）：", dict(never))
        use = defaultdict(list)
        for nm, r in roles.items():
            ev = [(x[1], x[2], x[3]) for x in r["log"] if x[2] not in ("朝", "夜")]
            if nm.startswith("留置") and ev: use[(r["start"], r["size"])].append(fmt(ev[0][0]) + ev[0][1])
        print("    留置で朝を迎える編成の最初の出番：", {k: sorted(v) for k, v in use.items()})
    n4 = sum(1 for u in units.values() if u.size == 4); n2 = sum(1 for u in units.values() if u.size == 2)
    print(f"   運用：基本 {len(base)} 本（" + "、".join(f"{k} {v}" for k, v in cnt.items()) + f"）、編成 {len(units)} 本（4両 {n4}・2両 {n2}）、落ち着いた日 {steady}、日またぎの順序 {s0} → {bs}")
    # ---- ページ（src/unyo.py と同じ形）
    def place(X): return DEPOT_NAME.get(X, X)
    def label(nm):
        if nm.startswith("基本"): return f"運用{nm[2:]}（基本）"
        if nm.startswith("付属"):
            no, k = nm[2:].split("-"); return f"運用{no}の付属" + (f"（{k}本目）" if f"付属{no}-2" in roles else "")
        p = nm.split(); return f"{place(p[1])}で待機（{p[2]}）"
    def hhmm(tm): tm = int(round(tm)); return f"{tm // 3600}:{tm % 3600 // 60:02d}'{tm % 60:02d}"
    def story(nm):
        res = []
        for (_, tm, kind, X, info) in roles[nm]["log"]:
            if kind == "朝": res.append(f"朝 {place(X)}で待機" if info == "留置" else f"朝 {X}（運用{info[2:].split('-')[0]}の{info[:2]}）")
            elif kind == "増結": res.append(f"{hhmm(tm)} {X}で運用{info}に増結")
            elif kind == "切り離し": res.append(f"{hhmm(tm)} {X}で運用{info}から切り離し")
            elif kind == "回送発": res.append(f"{hhmm(tm)} 回送 {X}→{info}")
            elif kind == "夜": res.append(f"夜 {place(X)}" if info == "留置" else f"夜 {X}（運用{info}で {hhmm(tm)}着）")
            elif kind == "入る": res.append(f"{hhmm(tm)} {X}から運用{info}に入る")
            elif kind == "終わり": res.append(f"{hhmm(tm)} {X}で運用{info}を終える")
        return " → ".join(res)
    def depot_txt(r): return "・".join(x for x in ("昼" if r["day_depot"] else "", "夜" if r["night_depot"] else "") if x) or "—"
    def seq_cars(c):
        seq = []
        for t in c:
            for x in (CO(t), CD(t)):
                if not seq or seq[-1] != x: seq.append(x)
        return "→".join(map(str, seq))
    side_after = {}
    for z in day.shunts: side_after[z["着いた列車"]] = z["線"]
    def trk(t, x): p = day.plat(t, x); return f" <span class='tk'>{p}番線</span>" if p else ""
    rows_u = []
    for c in base:
        no = uno(c); tl = []
        for t in c:
            cars = str(CO(t)) if CO(t) == CD(t) else f"{CO(t)}→{CD(t)}"
            memo = "・".join(x for x in (day.note(t), "増発" if day.extra(t) else "", f"{SPL(t)}で分割・併合" if SPL(t) else "",
                                         "案内は " + "・".join(f"{p.kind}{p.o}→{p.d}" for p in day.parts[t.no]) if len(day.parts[t.no]) > 1 else "") if x)
            if t.no in side_after: memo = "・".join(x for x in (memo, f"到着後 {side_after[t.no]}へ") if x)
            tl.append(f"<tr><td class='n'>{day.no_op(t)}</td><td><span class='chip {KC[t.kind]}'>{t.kind}</span></td><td class='n'>{hhmm(t.dep(t.o))}</td><td>{t.o}{trk(t, t.o)}</td><td class='n'>{hhmm(t.arr(t.d))}</td><td>{t.d}{trk(t, t.d)}</td><td class='n'>{cars}</td><td class='s'>{_h.escape(memo)}</td></tr>")
        nk = sum(1 for t in c if t.kind == "回送")
        rows_u.append(f"<details class='u'><summary><span class='no'>{no}</span><span class='cat'>{cat(c)}</span><span class='od'>{c[0].o} {hhmm(c[0].dep(c[0].o))} → {c[-1].d} {hhmm(c[-1].arr(c[-1].d))}</span><span class='m'>{len(c) - nk}本" + (f"＋回送{nk}" if nk else "") + f"</span><span class='m'>{sum(km(t) for t in c):.0f}km</span><span class='m'>{seq_cars(c)}両</span></summary><div class='scrollx'><table class='t'><thead><tr><th>列車番号</th><th>種別</th><th>発</th><th></th><th>着</th><th></th><th>両数</th><th></th></tr></thead><tbody>{''.join(tl)}</tbody></table></div></details>")
    def role_key(nm): return (0 if nm.startswith("基本") else 1 if nm.startswith("付属") else 2, nm)
    rows_r = "".join(f"<tr><td>{label(nm)}</td><td class='n'>{roles[nm]['size']}両</td><td class='s'>{_h.escape(story(nm))}</td><td>{depot_txt(roles[nm])}</td><td>{label(pi[nm])}</td></tr>"
                     for nm in sorted(roles, key=role_key) if not nm.startswith("基本") or len(roles[nm]["log"]) > 2)
    cyc_html = ""
    for cyc in CYC:
        st = next((i for i in range(len(cyc)) if roles[cyc[i - 1]]["night_depot"]), 0); cyc = cyc[st:] + cyc[:st]
        body = ""; run = 0
        for d_, nm in enumerate(cyc, 1):
            r = roles[nm]; run = 0 if r["visit"] else run + 1
            body += f"<tr class='{'v' if r['visit'] else ''}{' warn' if run > LIM else ''}'><td class='n'>{d_}</td><td>{label(nm)}</td><td>{place(r['start']) if nm.startswith('留置') else r['start']} → {place(r['end']) if r['night_depot'] else r['end']}</td><td>{depot_txt(r)}</td><td class='n'>{run if run else ''}</td></tr>"
        sz = roles[cyc[0]]["size"]
        cyc_html += f"<details class='u' open><summary><span class='no'>{sz}両</span><span class='od'>{len(cyc)}日で一巡（{len(cyc)}本の編成が、1日ずつずれて同じ順序を回る）</span><span class='m'>車庫に入らない日は最大{maxrun(cyc)}日</span></summary><div class='scrollx'><table class='t'><thead><tr><th>日</th><th>その日の役</th><th>朝 → 夜</th><th>車庫に入る</th><th>入らない日数</th></tr></thead><tbody>{body}</tbody></table></div></details>"
    nightpos = defaultdict(lambda: [0, 0])
    for r in roles.values(): nightpos[r["end"]][0 if r["size"] == 4 else 1] += 1
    SPARE = {}       # 予備の編成（2026-11-11 本人の決定：4両3本・2両2本。車庫に置く。狛野車庫を犬塚へ移したので、新狛野のぶんは犬塚へ）
    for x in filter(None, os.environ.get("SPARE", f"{DEPOT[0]}:2:1,{DEPOT[1]}:1:1").split(",")):
        X_, a_, b_ = x.split(":"); SPARE[X_] = (int(a_), int(b_))
    s4 = sum(v[0] for v in SPARE.values()); s2 = sum(v[1] for v in SPARE.values())
    for X_, (a_, b_) in SPARE.items(): nightpos[X_][0] += a_; nightpos[X_][1] += b_
    def spare_txt(X): return "・".join(x for x in (f"4両{SPARE[X][0]}本" if SPARE[X][0] else "", f"2両{SPARE[X][1]}本" if SPARE[X][1] else "") if x) if X in SPARE else "—"
    insp_html, insp_notes = inspection(cfg, roles, CYC, SPARE, label, place, hhmm, idle, maxrun, LIM, n4, n2)
    L, _ = UN.ledger(cfg, tr); CAP = {X: v["置ける数"] for X, v in L.items()}
    def lines_need(X, n4_, n2_):
        if X == "奥雲温泉": return n4_ + -(-n2_ // 2)
        full = n4_ // 2; rest4 = n4_ % 2; n2r = n2_
        if rest4: full += 1; n2r = max(0, n2r - 2)
        return full + -(-n2r // 4)
    NL = {X: (lines_need(X, v[0], v[1]), CAP.get(X)) for X, v in nightpos.items()}
    night_over = [X for X, (a, b) in NL.items() if b is not None and a > b]
    rows_n = "".join(f"<tr class='{'warn' if X in night_over else ''}'><td>{X}{'（' + DEPOT_NAME[X] + 'を含む）' if X in DEPOT else ''}</td><td class='n'>{v[0]}</td><td class='n'>{v[1]}</td><td class='n'>{v[0] * 4 + v[1] * 2}</td><td>{spare_txt(X)}</td><td class='n'>{NL[X][0]}</td><td class='n'>{NL[X][1] if NL[X][1] is not None else '—'}</td></tr>" for X, v in sorted(nightpos.items(), key=lambda z: -(z[1][0] * 4 + z[1][1] * 2)))
    allruns = [x for c in CYC for x in runs_of(c)] or [0]; over = [x for x in allruns if x > LIM]
    mix = [no for no, us in sorted(comp.items()) if [u.size for u in us] == [4, 2, 2]]
    facts = [("編成の数", f"{len(units) + s4 + s2}本・{(n4 + s4) * 4 + (n2 + s2) * 2}両", f"4両編成 {n4 + s4}本、2両編成 {n2 + s2}本。" + (f"ダイヤを回すのに要る {len(units)}本（{n4 * 4 + n2 * 2}両）と、予備 {s4 + s2}本（4両 {s4}本・2両 {s2}本、{s4 * 4 + s2 * 2}両）" if s4 + s2 else "検査や故障に備える予備は含みません")),
             ("基本の運用", f"{len(base)}本", "、".join(f"{k} {v}本" for k, v in cnt.items())),
             ("日またぎの順序", "、".join(f"{roles[c[0]]['size']}両は{len(c)}日" for c in CYC) + "で一巡", "同じ長さの編成は、全部が同じ順序を1日ずつずれて回ります"),
             ("車庫に入る間隔", f"入らない日は最大{max(allruns)}日", f"目標は{LIM}日まで（{LIM + 1}日に一度は車庫）。" + (f"超えるところが{len(over)}か所あります" if over else "全部の編成が目標に収まっています"))]
    dn = "・".join(f"{DEPOT_NAME[X]}（{X}）" for X in DEPOT)
    notes = ["車両の単位は4両編成と2両編成の2種類です。8両は4＋4、6両は4＋2、奥雲線内の各停は2両で組みます。" + (f"朝、4両編成が足りない駅から出る運用{'・'.join(mix)}は、8両を4＋2＋2で組みます。" if mix else ""),
             "同じ長さの2本をつないだ編成（4＋4、2＋2）を切り離すときは、先に付いていた方を外します。残った方がそのあとの基本の編成になります。こうすると、同じ編成が同じ運用に居つかず、車庫へ入る順番が回ってきます。",
             f"車庫に入った日と数えるのは、夜を{dn}で越す日と、昼に車庫で{DEPOT_STAY // 3600}時間以上待つ日です。日常の検査は{DEPOT_NAME[DEPOT[0]]}（検査線2線）と{DEPOT_NAME[DEPOT[1]]}（検査線1線）で、3か月ごとの検査と4年ごとの検査（工場2線）は{DEPOT_NAME[DEPOT[0]]}で行う前提です。",
             "日またぎの順序は、同じ駅で夜を越す同じ長さの編成どうしで、翌朝の役を入れ替えて決めています。ダイヤ（列車の時刻、折返しの相手、回送）は変えていません。",
             "途中の駅まで各駅に止める快速は、運用上は1本の列車です。列車番号は、案内で分けた各停と快速の2本の番号を「・」でつないで書いています。",
             f"ダイヤを回すのに要る編成の数（{len(units)}本）は、同じ日課を毎日続けて回したときに足りる数です。増結・切り離しの作業の手順、夜のうちに編成を組み替える作業の時刻は入っていません。"]
    if s4 + s2: notes.insert(1, f"予備は4両編成 {s4}本・2両編成 {s2}本です。予備は" + "、".join(f"{place(X)}に{spare_txt(X)}" for X in SPARE) + "を置きます。日またぎの順序には入れていません。")
    full = [X for X, (a, b) in NL.items() if b is not None and a == b]
    notes.append("夜の置き場所は、" + ("置ける数を超える駅があります（" + "・".join(night_over) + "）。" if night_over else "どの駅も置ける数に収まります。") + "ただし、切り離して置いてある編成を、着いた列車と同じ線に縦に並べて1線8両まで詰める前提です" + (f"（{'・'.join(full)}は空きがありません）" if full else "") + "。")
    if over: notes.append(f"車庫に入らない日が目標（{LIM}日）より長く続くところが{len(over)}か所残ります（下の順序の表で色をつけた行）。")
    notes += insp_notes
    src_css = open(os.path.join(ROOT, "src", "unyo.py"), encoding="utf-8").read()
    css = src_css[src_css.index('css = """') + 9: src_css.index('"""', src_css.index('css = """') + 9)]       # 見た目は src/unyo.py と同じ
    n_rev = sum(1 for t in day.pv if t.kind != "回送"); n_kai = sum(1 for t in tr if t.kind == "回送")
    page = f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>犬電 車両運用表</title><style>{css}</style></head><body><main>
<header><a class="home" href="index.html"><svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3 5 8l5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>ホーム</a><h1>犬村電気鉄道 車両運用表</h1><p class="lead">終日のダイヤ（営業列車 {n_rev}本と回送 {n_kai}本）を、4両編成と2両編成でどう回すかをまとめた表です。編成を1本ずつ区別して、1日の動きと、翌日どの役に入るかを決めています。列車番号は<a href="dia_all.html">終日ダイヤのページ</a>と同じです。</p></header>
<section><dl class="facts">{''.join(f'<div class="fact"><dt>{a}</dt><dd>{b}<span class="s">{c}</span></dd></div>' for a, b, c in facts)}</dl></section>
<section><div class="sec-h"><h2>基本の運用</h2><span class="meta">折返しでつながった列車の並びが、基本の編成1本の1日の行路です。行を開くと、列車番号つきの行路が出ます。駅名の横は発着の番線です。両数は、付属の編成を付けたり外したりして変わります。</span></div>{''.join(rows_u)}</section>
<section><div class="sec-h"><h2>付属の編成・待機する編成の動き</h2><span class="meta">朝の時点の役ごとの1日の動きと、翌朝に入る役です。基本の編成のうち、途中で切り離されて入れ替わるものもここに載せています。</span></div>
<div class="scrollx"><table class="t"><thead><tr><th>朝の役</th><th>長さ</th><th>1日の動き</th><th>車庫に入る</th><th>翌朝の役</th></tr></thead><tbody>{rows_r}</tbody></table></div></section>
<section><div class="sec-h"><h2>日またぎの順序</h2><span class="meta">1本の編成が、日ごとにどの役を務めていくかの順序です。車庫で夜を越した翌朝を1日目にしています。色のついた行は、車庫に入らない日が目標より長く続くところです。</span></div>{cyc_html}</section>
{insp_html}
<section><div class="sec-h"><h2>夜を越す場所</h2><span class="meta">1日の終わりに、各駅・車庫にいる編成の数です（予備の編成を含みます）。「要る線」は、1線に8両まで（奥雲温泉は4両まで）、編成を縦に並べて詰めたときの線の数。「置ける数」は、夜に使えるホームと留置線・車庫の線の数です。</span></div>
<div class="scrollx"><table class="t"><thead><tr><th>駅・車庫</th><th>4両編成</th><th>2両編成</th><th>両数</th><th>うち予備</th><th>要る線</th><th>置ける数</th></tr></thead><tbody>{rows_n}</tbody></table></div></section>
<section><div class="sec-h"><h2>前提と気になる点</h2></div><ul class="notes">{''.join(f'<li>{x}</li>' for x in notes)}</ul></section>
</main></body></html>"""
    open(os.path.join(out, "unyo.html"), "w", encoding="utf-8").write(page)
    print("書き出し unyo.html", f"{len(page) // 1024}KB")


def inspection(cfg, roles, CYC, SPARE, label, place, hhmm, idle, maxrun, LIM, n4, n2):
    """検査入場運用（2026-11-23 本人「検査入場運用を作成してください」）。周期・作業の時間は設定 [inspection] の仮定。
    ・月検査：巡回ごとに、検査をする車庫で作業の時間（monthly_from〜monthly_to）ずっと待機している役を選び、その役の日に検査線へ入る。
      巡回の長さ L が周期の上限より短ければ、その役に入る m 回に1回（m·L 日ごと、m＝周期の上限 // L）にして、検査線の使い方をならす。
    ・工場での検査：巡回ごとに、工場のある車庫で夜を越す役を選び、その役を終えた晩に工場へ入る。翌朝の役は同じ長さの予備が受け持ち、
      工場から戻った編成が予備になる。入場の間隔は 周期（年）×365÷（その長さの編成の数）。
    戻り値：(ページの節の HTML, 前提と気になる点に足す文)"""
    ic = cfg.raw.get("inspection", {}); hm = lambda v: sum(int(x) * k for x, k in zip(str(v).split(":"), (3600, 60)))
    MD = ic.get("monthly_days", 90); MX = ic.get("monthly_at", "犬塚"); ML = ic.get("monthly_lines", 1)
    MF, MT = hm(ic.get("monthly_from", "9:30")), hm(ic.get("monthly_to", "16:00"))
    FY = ic.get("factory_years", 4); FD = ic.get("factory_days", 14); FX = ic.get("factory_at", "犬塚"); FL = ic.get("factory_lines", 2)
    rows_m = []; rows_f = []; notes = []; load = []; probs = []
    for cyc in CYC:
        Lc = len(cyc); sz = roles[cyc[0]]["size"]
        cand = []
        for i, nm in enumerate(cyc):
            for X, a, b in idle(nm):
                if X == MX and a <= MF and b >= MT: cand.append((b - a, i, nm, a, b))
        if cand:
            _, i, nm, a, b = max(cand); m = max(1, MD // Lc)
            load.append((sz, 1 / m))
            rows_m.append(f"<tr><td class='n'>{sz}両</td><td class='n'>{Lc}日</td><td>{label(nm)}（{i + 1}日目の役）</td><td class='n'>{hhmm(a)}〜{hhmm(b) if b < 26 * 3600 else '翌朝'}</td><td class='n'>{'毎回' if m == 1 else f'{m}回に1回'}</td><td class='n'>{m * Lc}日ごと</td><td class='n'>{1 / m:.2f}本</td></tr>")
        else:
            probs.append(f"{sz}両の{Lc}日の巡回には、{place(MX)}で{hhmm(MF)}〜{hhmm(MT)}ずっと待機する役がありません（月検査に入れる日がない）。")
        night = [(i, nm) for i, nm in enumerate(cyc) if roles[nm]["end"] == FX and roles[nm]["night_depot"]]
        N = Lc + (SPARE.get(FX, (0, 0))[0 if sz == 4 else 1] + sum(v[0 if sz == 4 else 1] for X, v in SPARE.items() if X != FX))
        sp_n = sum(v[0 if sz == 4 else 1] for v in SPARE.values())
        iv = 365 * FY / N; inside = N * FD / (365 * FY)
        if night:
            i, nm = night[0]
            rows_f.append(f"<tr><td class='n'>{sz}両</td><td class='n'>{N}本（予備{sp_n}本を含む）</td><td class='n'>年{N / FY:.1f}本・{iv:.0f}日ごと</td><td class='n'>平均{inside:.2f}本</td><td>{label(nm)}（{i + 1}日目の役）を終えた晩に{place(FX)}の工場へ。翌朝の{label(cyc[(i + 1) % Lc])}は、{place(FX)}にいる{sz}両の予備が受け持つ</td></tr>")
            if iv < FD: probs.append(f"{sz}両は工場への入場の間隔（{iv:.0f}日）が工場にいる日数（{FD}日）より短く、2本以上が同時に工場にいる日があります。")
            if sp_n < math.ceil(inside): probs.append(f"{sz}両の予備（{sp_n}本）が、工場にいる平均の本数（{inside:.2f}本）より少ない。")
        else:
            probs.append(f"{sz}両の{Lc}日の巡回には、{place(FX)}で夜を越す役がありません（工場に入る晩がない。回送を足す必要がある）。")
    cars_day = sum(sz * f for sz, f in load)
    if cars_day > 8 * ML: probs.append(f"月検査は1日に平均{cars_day:.1f}両で、検査線（{ML}線・1線8両）に入りきらない日があります。")
    thead_m = "<thead><tr><th>長さ</th><th>巡回</th><th>月検査に入る役</th><th>車庫にいる時間</th><th>入場</th><th>間隔</th><th>1日あたり</th></tr></thead>"
    thead_f = "<thead><tr><th>長さ</th><th>編成の数</th><th>入場</th><th>工場にいる本数</th><th>入場のしかた</th></tr></thead>"
    kinds = [f"<tr><td>日常の検査（列車検査）</td><td>{place(MX)}・就島車庫の検査線</td><td class='n'>{LIM + 1}日に一度は車庫</td><td>日またぎの順序で、車庫で夜を越す日か、昼に車庫で長く待機する日に行う（下の「日またぎの順序」の「車庫に入る」）</td></tr>",
             f"<tr><td>月検査（状態・機能検査）</td><td>{place(MX)}の検査線（{ML}線）</td><td class='n'>{MD}日以内</td><td>{place(MX)}で{hhmm(MF)}〜{hhmm(MT)}ずっと待機する役の日に入場（下の表）</td></tr>",
             f"<tr><td>重要部検査・全般検査</td><td>{place(FX)}の工場（{FL}線・4両ぶん）</td><td class='n'>{FY}年ごと・{FD}日</td><td>{place(FX)}で夜を越す役を終えた晩に入場し、予備と入れ替える（下の表）</td></tr>"]
    html = (f"""<section><div class="sec-h"><h2>検査入場運用</h2><span class="meta">どの検査を、どの役の日に、どこで受けるかです。検査の周期と作業の時間は仮の置き方です（設定の [inspection]）。日またぎの順序で同じ長さの編成は全部が同じ順序を回るので、決めた役の日に入場すれば、どの編成も同じ間隔で検査を受けます。</span></div>
<div class="scrollx"><table class="t"><thead><tr><th>検査</th><th>場所</th><th>周期</th><th>入場のしかた</th></tr></thead><tbody>{''.join(kinds)}</tbody></table></div>
<h3 style="margin:14px 0 6px;font-size:14px">月検査の入場</h3><div class="scrollx"><table class="t">{thead_m}<tbody>{''.join(rows_m)}</tbody></table></div>
<h3 style="margin:14px 0 6px;font-size:14px">工場への入場</h3><div class="scrollx"><table class="t">{thead_f}<tbody>{''.join(rows_f)}</tbody></table></div>"""
            + (f"<ul class='notes'>{''.join(f'<li>{x}</li>' for x in probs)}</ul>" if probs else "") + "</section>")
    notes.append(f"検査入場運用の周期と作業の時間（月検査 {MD}日以内・{hhmm(MF)}〜{hhmm(MT)}、工場 {FY}年ごと・{FD}日）は仮の置き方で、犬電としては決めていません。" + ("月検査は1日に平均" + f"{cars_day:.1f}両で、検査線{ML}線（8両）に収まります。" if cars_day <= 8 * ML else ""))
    print(f"   検査入場運用：月検査 {len(rows_m)}巡回・1日に平均{cars_day:.1f}両、工場 {len(rows_f)}巡回、気になる点 {len(probs)}件", probs[:3])
    return html, notes


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out", nargs="?", default=os.path.join(HERE, "out", "pages"))
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    day = Day(a.day, a.config)
    dia_all(day, a.out); board(day, a.out); unyo_page(day, a.out)
    for f in ("index.html", "route.html"):
        if os.path.abspath(os.path.join(a.out, f)) != os.path.abspath(os.path.join(PAGE, f)): shutil.copy(os.path.join(PAGE, f), os.path.join(a.out, f))
    print("出力", a.out)


if __name__ == "__main__":
    main()
