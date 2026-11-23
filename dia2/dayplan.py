"""終日のダイヤ：日中パターン（dia2 の出力フォルダ）を1日ぶんに並べ、判定にかけて保存する。
使い方（犬電 のフォルダで）: python dia2/dayplan.py パターンのフォルダ 出力フォルダ
      　　　　　　　　　　 python dia2/dayplan.py trim 1日のフォルダ 出力フォルダ [--config 設定]（始発・終電・間引きを当てる）
  1. 並べる：パターンの型を、4時台〜25時台に始発駅を出るぶんだけ並べる（始発・終電・間引きはまだ入れない）
  2. 判定：rules.Checker の競合・終点・方針を、時間帯（始発駅を出た時刻の時）ごと・種類ごとに数える
保存は day.json（列車ごとの種別・経路・始発駅の発車時刻・停車延長・繰り下げ・note・型の名前）と設定の写し。
列車の時刻は保存しない（読むときに走行時分から作り直す。load_day）。
"""
import os, sys, re, json, glob, shutil, argparse
from collections import Counter
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from runtime import Runtime
from pattern import Pattern, U
from rules import Checker
from solve_pattern import expand
from train import Train, fmt


def load_pattern(folder):
    cf = glob.glob(os.path.join(folder, "*.toml")); assert len(cf) == 1, (folder, cf)
    cfg = Config.load(cf[0]); pt = Pattern(cfg, Runtime(cfg))
    pj = json.load(open(os.path.join(folder, "pattern.json"), encoding="utf-8"))
    sol = {k: (v["D"], {x: int(h) for x, h in v["holds"].items()}, v["shift"]) for k, v in pj["classes"].items()}
    return cfg, pt, sol, cf[0]


def to_rec(t):
    return {"kind": t.kind, "o": t.o, "d": t.d, "route": t.route, "dep": t.dep(t.o), "holds": t.holds, "shift": t.shift, "note": t.note or "", "tag": t.tag or "", "nolink": bool(t.nolink), "cars": t.cars, **({"add": list(t.add)} if t.add else {})}


def from_rec(cfg, rt, r):
    T = rt.run(r["kind"], r["route"], r["holds"], add=r.get("add", ()))
    t = Train.from_run(cfg, r["kind"], r["route"], T, r["dep"], holds=r["holds"], shift=r["shift"], note=r["note"], nolink=r.get("nolink", False), add=r.get("add", ())); t.tag = r["tag"]; t.cars = r.get("cars")
    return t


def passenger_view(cfg, trains):
    """旅客案内（ページ・.oud2）向けの列車：[[allday.local]] で途中の駅まで各駅に止める列車は、運用上は1本のまま、
    案内では「各停 始発駅→その駅」と「元の種別 その駅→終着駅」の2本に分ける（2026-11-23 本人「運用上は同じでも旅客案内を分ける」）。ほかの列車はそのまま"""
    loc = cfg.raw.get("allday", {}).get("local", []); sp = cfg.raw.get("cars", {}).get("split_at")
    out = []
    for t in trains:
        e = next((e for e in loc if t.add and e["kind"] == t.kind and e["o"] == t.o and e["to"] in t._i and e["to"] != t.d), None)
        if e is None: out.append(t); continue
        k = t.index(e["to"])
        for kind, r in (("各停", t.route[:k + 1]), (t.kind, t.route[k:])):
            n = Train(kind, r, {x: t.times[x] for x in r}, t.dir, no=t.no, nolink=t.nolink, tag=t.tag, note=t.note,
                      holds={x: v for x, v in t.holds.items() if x in r[1:-1]}, shift=t.shift if r[0] == t.o else 0, add=tuple(x for x in t.add if x in r))
            c = t.cars
            if c and len(c) == 2 and e["to"] == sp: c = [c[0]] if r[0] == t.o else [c[1]]       # 分けた駅で両数が変わる（犬塚で併合）
            n.cars = c; n.src = t.src if r[0] == t.o else None
            out.append(n)
    return out


def save_day(folder, cfg_path, trains, extra=None):
    """列車には保存の順に番号（id）を振り、折返しの相手を名指ししている列車（src）はその番号で残す"""
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, os.path.basename(cfg_path))
    if os.path.abspath(dst) != os.path.abspath(cfg_path): shutil.copy(cfg_path, dst)
    order = sorted(trains, key=lambda t: (t.dep(t.o), t.dir, t.kind)); idx = {id(t): i for i, t in enumerate(order)}
    recs = []
    for i, t in enumerate(order):
        r = to_rec(t); r["id"] = i
        if t.src is not None: r["src"] = idx[id(t.src)]
        recs.append(r)
    d = {"trains": recs}
    d.update(extra or {})
    json.dump(d, open(os.path.join(folder, "day.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)


def load_day(folder):
    cf = glob.glob(os.path.join(folder, "*.toml")); assert len(cf) == 1, (folder, cf)
    cfg = Config.load(cf[0]); rt = Runtime(cfg)
    d = json.load(open(os.path.join(folder, "day.json"), encoding="utf-8"))
    tr = [from_rec(cfg, rt, r) for r in d["trains"]]
    for t, r in zip(tr, d["trains"]):
        if r.get("src") is not None: t.src = tr[r["src"]]
    return cfg, rt, tr, d


def report(cfg, trains, label=""):
    ck = Checker(cfg)
    cs = ck.conflicts(trains); tc = ck.terminal_conflicts(trains); pv = ck.policy_violations(trains)
    by = Counter()
    for c in cs + tc: by[(int(c[1] // 3600), c[0])] += 1
    for v in pv: by[(int(v[1].dep(v[1].o) // 3600), "方針")] += 1
    print(f"{label} 列車 {len(trains)}  競合 {len(cs)}  終点 {len(tc)}  方針 {len(pv)}")
    hours = sorted({h for h, _ in by})
    for h in hours: print(f"   {h:2d}時台", dict((k, n) for (hh, k), n in sorted(by.items()) if hh == h))
    return cs, tc, pv


# ---- 始発・終電・間引き（設定ファイルの [allday]）
def name_frame(t):
    tag = t.tag or ""
    if tag.startswith("増発") or t.note == "増発": return "増発", None
    rest = tag[1:]; mt = re.match(r"接続\d+", rest)          # 型の名前：「向き＋（接続N か 種別）＋始発→終着＃枠」。途中から・途中までに縮めても型の名前は元のまま
    return (mt.group(0) if mt else t.kind), int(rest.rsplit("#", 1)[1])


def ref_time(cfg, t):
    """その列車を区切るときの時刻：軒屋を通るなら軒屋の発（下り）・着（上り）、通らないなら [allday].ref の駅の時刻をずらしたもの"""
    if "軒屋" in t._i: return t.dep("軒屋") if t.dir == "D" else t.arr("軒屋")
    for x, off in cfg.raw["allday"].get("ref", {}).items():
        if x in t._i: return t.dep(x) - off if t.dir == "D" else t.arr(x) + off
    return t.dep(t.o)


def cut(cfg, rt, t, a, b):
    """列車 t の経路を a〜b に縮めた列車（a の発車・途中の時刻はそのまま）"""
    r = t.route[t.index(a):t.index(b) + 1]
    holds = {x: v for x, v in t.holds.items() if x in r[1:-1]}
    add = tuple(x for x in t.add if x in r[1:-1]); T = rt.run(t.kind, r, holds, add=add)
    n = Train.from_run(cfg, t.kind, r, T, t.dep(a), holds=holds, note=t.note, nolink=t.nolink, add=add); n.tag = t.tag
    return n


def trim(cfg, rt, trains, log):
    ad = cfg.raw["allday"]; fd, fu, last, ae = (hms(ad[k]) for k in ("first_down", "first_up", "last", "arr_end"))
    bands = [(hms(b["to"]), b["keep"]) for b in ad["band"]]
    def kept(t):
        nm, fr = name_frame(t); rt_ = ref_time(cfg, t)
        for to, keep in bands:
            if rt_ < to:      # 「種別#枠:下り」「…:上り」と書くと、その向きだけ走らせる（2026-11-23 回送を減らす：早朝に下りの急行で編成を運ぶ）
                dn = {"D": "下り", "U": "上り"}[t.dir]
                return any(k in (nm, f"{nm}#{fr}", f"{nm}:{dn}", f"{nm}#{fr}:{dn}") for k in keep)
        return False
    out = []; cnt = {"間引き": 0, "始発より前": 0, "終電より後": 0, "途中から": 0, "途中まで": 0}
    for t in trains:
        r = ref_time(cfg, t)
        if r > last: cnt["終電より後"] += 1; continue
        if t.dir == "D" and r < fd: cnt["始発より前"] += 1; continue
        if not kept(t): cnt["間引き"] += 1; continue
        if t.dir == "U" and t.dep(t.o) < fu:
            st = [x for x in t.route[1:-1] if x in ad["start_stations"] and t.stopped(x) and t.dep(x) >= fu]
            if not st: cnt["始発より前"] += 1; continue
            t = cut(cfg, rt, t, st[0], t.d); cnt["途中から"] += 1; log.append(f"途中から：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {t.d}")
        if t.arr(t.d) > ae:
            st = [x for x in t.route[1:-1] if x in ad["end_stations"] and t.stopped(x) and t.arr(x) <= ae]
            if not st: cnt["終電より後"] += 1; continue
            t = cut(cfg, rt, t, t.o, st[-1]); cnt["途中まで"] += 1; log.append(f"途中まで：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {t.d}{fmt(t.arr(t.d))}着")
        out.append(t)
    for e in ad.get("extend", []):          # 送り込みの時だけ延ばす（奥雲線の各停の最初の下り・最後の上り）
        g = [t for t in out if name_frame(t)[0] == e["name"]]
        # 1編成で往復する系統（turn_self）は、最初の下りから最後の上りまでを1本のつながりとして残す：
        # 最初の下りより前に出る上り（夜を越した別の編成になる）と、最後の上りが犬塚に着いたあとに出る下り（編成がない）を外す
        D_ = sorted([t for t in g if t.dir == "D"], key=lambda t: t.dep(t.o)); U_ = sorted([t for t in g if t.dir == "U"], key=lambda t: t.dep(t.o))
        if D_ and U_ and e.get("sleep") == "far":     # 終点の側（奥雲温泉）で夜を越す：最初の上りから最後の下りまでを1本のつながりに（2026-11-23 始発・終電を各停に）
            firstu, lastd = U_[0], D_[-1]
            drop = [t for t in D_ if t.dep(t.o) < firstu.arr(firstu.d)] + [t for t in U_ if t.dep(t.o) > lastd.arr(lastd.d)]
            for t in drop:
                out.remove(t); g.remove(t); log.append(f"1編成のつながりの外：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {t.d}（走らせない）")
        elif D_ and U_:
            first, lastu = D_[0], U_[-1]
            drop = [t for t in U_ if t.dep(t.o) < first.arr(first.d)] + [t for t in D_ if t.dep(t.o) > lastu.arr(lastu.d)]
            for t in drop:
                out.remove(t); g.remove(t); log.append(f"1編成のつながりの外：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {t.d}（走らせない）")
            for _ in range(e.get("more", 0)):     # 最後の上りのあと、もう1往復（終電の時刻を過ぎていても）。2026-11-23 本人「奥雲線各停をもう一往復させる」
                allg = sorted([t for t in trains if name_frame(t)[0] == e["name"]], key=lambda t: t.dep(t.o))
                X = lastu.d; d1 = next((t for t in allg if t.dir == "D" and t.o == X and t.dep(X) >= lastu.arr(X) + cfg.st(X)["min_turn"]), None)
                u1 = d1 and next((t for t in allg if t.dir == "U" and t.o == d1.d and t.dep(t.o) >= d1.arr(d1.d) + cfg.st(d1.d)["min_turn"]), None)
                if not (d1 and u1): log.append(f"もう1往復：{e['name']} の続きの列車が見つからない"); break
                for t in (d1, u1):
                    if t not in out: out.append(t); g.append(t)
                lastu = u1; log.append(f"もう1往復：{d1.kind} {d1.o}{fmt(d1.dep(d1.o))}発・{u1.o}{fmt(u1.dep(u1.o))}発（{u1.d}{fmt(u1.arr(u1.d))}着）")
        for dr, key, pick in (("D", "first_from", min), ("U", "last_to", max)):
            if key not in e: continue
            G = [t for t in g if t.dir == dr]
            if not G: continue
            t = pick(G, key=lambda t: t.dep(t.o)); X = e[key]
            r = cfg.route(X, t.d) if dr == "D" else cfg.route(t.o, X)
            # 延ばしたぶんが前後の列車とぶつかるなら、元の始発駅（犬塚）で待つ時間を15秒ずつ増やす（下りは新狛野を早く出る、上りは犬塚を遅く出る）
            near = [x for x in out if x is not t and abs(x.dep(x.o) - t.dep(t.o)) < 7200]; ck = Checker(cfg); best = None
            for w in range(0, 1801, U):
                hs = dict(t.holds); hs[t.o] = hs.get(t.o, 0) + w if dr == "D" else hs.get(t.o, 0)
                if dr == "U": hs[t.d] = hs.get(t.d, 0) + w
                hs = {x: v for x, v in hs.items() if v and x in r[1:-1]}
                T = rt.run(t.kind, r, hs, add=t.add)
                b = (t.dep(t.o) - dict(zip(r, T))[t.o][1]) if dr == "D" else t.dep(t.o)
                n = Train.from_run(cfg, t.kind, r, T, b, holds=hs, note=t.note, add=t.add); n.tag = t.tag
                bad = [c for c in ck.conflicts(near + [n]) + ck.terminal_conflicts(near + [n]) if n in c[3]]
                if not bad: best = (w, n); break
            if best is None: log.append(f"送り込み：{t.o}→{t.d} はぶつからない時刻が30分以内に見つからなかった（延ばさない）"); continue
            w, n = best
            out[out.index(t)] = n; log.append(f"送り込み：{n.kind} {n.o}{fmt(n.dep(n.o))}発 → {n.d}{fmt(n.arr(n.d))}着（元 {t.o}→{t.d}。{t.o if dr == 'D' else t.d}で {w}秒待つ）")
    for e in ad.get("short", []):          # 1本だけ途中の駅まで（始発駅の発車はそのまま）。2026-11-23 本人「軒屋23:00発の快速は奥雲線に直通せず、犬塚どまりにしてほしい」
        hit = [t for t in out if t.kind == e["kind"] and t.o == e["o"] and abs(t.dep(t.o) - hms(e["dep"])) < 1]
        if len(hit) != 1: log.append(f"途中までにする列車が見つからない：{e}"); continue
        t = hit[0]; n = cut(cfg, rt, t, t.o, e["to"]); out[out.index(t)] = n
        log.append(f"途中までにする：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {e['to']}{fmt(n.arr(n.d))}着（元 {t.d}{fmt(t.arr(t.d))}着）")
    for e in ad.get("replace", []):        # 1本だけ種別を替える（始発駅の発車はそのまま。2026-11-23 本人「犬塚6:17'45発の快速を急行に置き換える」）
        hit = [t for t in out if t.kind == e["kind"] and t.o == e["o"] and abs(t.dep(t.o) - hms(e["dep"])) < 1]
        if len(hit) != 1: log.append(f"種別を替える列車が見つからない：{e}"); continue
        t = hit[0]; T = rt.run(e["to"], t.route, {})
        n = Train.from_run(cfg, e["to"], t.route, T, t.dep(t.o), note=t.note, nolink=t.nolink); n.tag = t.tag
        out[out.index(t)] = n; log.append(f"種別を替える：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {e['to']}（{t.d}{fmt(t.arr(t.d))}着 → {fmt(n.arr(n.d))}着）")
    for e in ad.get("local", []):          # 1本だけ、ある駅まで各駅に止める（2026-11-23 本人「犬塚5:32発の快速を秋田台まで各停にしてほしい」）。to から先の時刻は変えない
        hit = [t for t in out if t.kind == e["kind"] and t.o == e["o"] and abs(t.dep(t.o) - hms(e["dep"])) < 1]
        if len(hit) != 1: log.append(f"各駅に止める列車が見つからない：{e}"); continue
        t = hit[0]; X = e["to"]
        seg = t.route[1:t.index(X)] if t.index(X) > 0 else []
        add = tuple(sorted(set(t.add) | {x for x in seg if not t.stopped(x)}, key=t.index))
        T = rt.run(t.kind, t.route, t.holds, add=add); b = t.dep(X) - dict(zip(t.route, T))[X][1]
        n = Train.from_run(cfg, t.kind, t.route, T, b, holds=t.holds, note=t.note, nolink=t.nolink, add=add); n.tag = t.tag
        out[out.index(t)] = n; log.append(f"{X}まで各駅に止める：{t.kind} {t.o}{fmt(t.dep(t.o))}発 → {fmt(n.dep(n.o))}発（足す停車駅 {'・'.join(add)}。{X}から先は同じ）")
    return out, cnt


def hourly(trains):
    c = {}
    for t in trains:
        if "軒屋" not in t._i: continue
        h = int((t.dep("軒屋") if t.dir == "D" else t.arr("軒屋")) // 3600); c.setdefault(h, [0, 0])[0 if t.dir == "D" else 1] += 1
    return " ".join(f"{h}時 {d}/{u}" for h, (d, u) in sorted(c.items()))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "trim":
        ap = argparse.ArgumentParser(); ap.add_argument("cmd"); ap.add_argument("day"); ap.add_argument("out"); ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml"))
        a = ap.parse_args()
        _, _, tr, meta = load_day(a.day)
        cfg = Config.load(a.config); rt = Runtime(cfg)
        tr = [from_rec(cfg, rt, to_rec(t)) for t in tr]
        log = []; out, cnt = trim(cfg, rt, tr, log)
        print("始発・終電・間引き：", cnt); [print("  ", x) for x in log]
        print("軒屋の本数（下り発/上り着）：", hourly(out))
        cs, tc, pv = report(cfg, out, "1日ぶんの判定")
        for c in (cs + tc)[:10]: print("   ", c[0], fmt(c[1]), c[2], c[3])
        save_day(a.out, a.config, out, {"作り方": f"{a.day} に始発・終電・間引き（[allday]）を当てた", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}), "状態": meta.get("状態", ""), "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pv)}})
        print("保存", a.out); return
    ap = argparse.ArgumentParser(); ap.add_argument("pattern"); ap.add_argument("out")
    a = ap.parse_args()
    cfg, pt, sol, cfp = load_pattern(a.pattern)
    C = pt.canonical()
    tr = expand(pt, C, sol, hours=range(-6, 18))           # 3時台〜26時台を作って
    tr = [t for t in tr if 4 * 3600 <= t.dep(t.o) < 26 * 3600]
    report(cfg, tr, "並べただけ")
    save_day(a.out, cfp, tr, {"作り方": f"{a.pattern} を 4時台〜25時台に並べただけ"})
    print("保存", a.out)


if __name__ == "__main__":
    main()
