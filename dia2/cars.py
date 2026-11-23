"""両数：編成ごとの1日の行程（運用）を作り、列車ごとの両数を決め、駅ごとの車両の数を数える。
使い方（犬電 のフォルダで）: python dia2/cars.py 1日のフォルダ [--config 設定] [--show 駅,…]（両数と車両の帳簿を見る）
                          python dia2/cars.py plan 1日のフォルダ 出力フォルダ（両数を決め、車両だけの回送を足して時刻を決める）
                          python dia2/cars.py work 1日のフォルダ 出力フォルダ（新狛野の分割・併合の作業の時間を停車に足す）
・運用：折返しのつながり（rules.Checker.link。名指しの src を含む）で、列車を編成ごとの並びにする。
・両数：行程ごとに、設定 [cars] の決まり（ラッシュの最小・支線・犬塚より先は4両まで）を満たす両数のうち、
  「走る両数×距離 ＋ change_cost×増結・切り離しの回数」が最小になるものを選ぶ（動的計画法）。両数を変えてよいのは change_at の駅での折返しと、
  犬塚より先へ直通する列車の split_at（新狛野）の停車中だけ。
・帳簿：駅ごとに、切り離した車両（＋）とつないだ車両（−）を時刻順に数え、朝に要る両数・夜に残る両数・昼にいちばん多く置く両数を出す。
"""
import os, sys, argparse
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from rules import Checker
from train import fmt
from dayplan import load_day, name_frame


def chains(cfg, trains):
    links = Checker(cfg).link(trains); succ = {}
    for D, A in links.items():
        if A is not None:
            assert id(A) not in succ, ("同じ編成が2本に使われている", A, D, succ.get(id(A)))
            succ[id(A)] = D
    has_pred = {id(D) for D, A in links.items() if A is not None}
    out = []
    for t in sorted(trains, key=lambda t: t.dep(t.o)):
        if id(t) in has_pred: continue
        ch = [t]
        while id(ch[-1]) in succ: ch.append(succ[id(ch[-1])])
        out.append(ch)
    assert sum(len(c) for c in out) == len(trains), "どの運用にも入らない列車がある"
    return out


def km(cfg, route): return sum(cfg.edge(a, b).length for a, b in zip(route, route[1:]))


def legs(cfg, t):
    """列車を両数の決まる区間に分ける：犬塚より先へ直通する列車は split_at で2つ"""
    cc = cfg.raw["cars"]; sp = cc["split_at"]; bx = cc["beyond"]
    main = [s for s, _ in next(L for L in cfg.raw["line"] if L["name"] == "本線")["stations"]]
    far = set(main[main.index(bx) + 1:])
    goes = any(x in far for x in t.route); stm = set(cc.get("split_terminals", []))
    if sp in t.route[1:-1] and (goes or t.o in stm or t.d in stm):      # 犬塚より先へ直通する列車と、split_terminals（犬塚）を発着する列車は split_at（新狛野）で2つ
        i = t.route.index(sp); a, b = t.route[:i + 1], t.route[i:]
        return [(a, any(x in far for x in a)), (b, any(x in far for x in b))]
    return [(t.route, goes)]


def train_key(t): return f"{t.kind} {t.o}{fmt(t.dep(t.o))}→{t.d}"


def work_wait(cfg, t):
    """設定 [[cars.work_wait]]（kind・o・at_dep＝split_at の発車・max 秒）に当たる列車の、作業の駅で足して止まってよい秒。なければ 0"""
    from config import hms
    X = cfg.raw.get("cars", {}).get("split_at")
    for e in cfg.raw.get("cars", {}).get("work_wait", []):
        if t.kind == e["kind"] and t.o == e["o"] and X in t._i and abs(t.dep(X) - hms(e["at_dep"])) < 1: return e["max"]
    return 0


def goes_far(cfg, t):
    cc = cfg.raw["cars"]; bx = cc["beyond"]
    main = [s for s, _ in next(L for L in cfg.raw["line"] if L["name"] == "本線")["stations"]]
    return any(x in set(main[main.index(bx) + 1:]) for x in t.route)


def need(cfg, t):
    cc = cfg.raw["cars"]
    if t.kind == "回送": return min(cc["choices"]), max(cc["choices"])
    nm, _ = name_frame(t) if t.tag else (t.kind, None)
    if nm in cc.get("branch", {}): return tuple(cc["branch"][nm])
    lo = cc["base"]
    for r in cc.get("rush", []):
        dr = {"上り": "U", "下り": "D"}[r["dir"]]
        if t.dir != dr or "軒屋" not in t._i: continue
        tm = t.arr("軒屋") if dr == "U" else t.dep("軒屋")
        if hms(r["from"]) <= tm < hms(r["to"]): lo = max(lo, r["need"].get(t.kind, lo))
    return lo, max(cc["choices"])


def assign(cfg, ch):
    """1つの運用の両数（列車ごとに区間の両数のリスト）"""
    cc = cfg.raw["cars"]; C = cc["choices"]; cost_ch = cc["change_cost"]; mb = cc["max_beyond"]; at = set(cc["change_at"])
    ja = hms(cc.get("join_after", "0:00")); ej = cc.get("early_join_cost", 0); depots = set(cfg.raw.get("ops", {}).get("depots", []))
    seq = []                       # (列車, 区間の番号, 経路, 最小, 最大, この区間の前で両数を変えてよいか, 増やしてよいか)
    for k, t in enumerate(ch):
        lo, hi = need(cfg, t)
        lg = legs(cfg, t)
        for j, (r, far) in enumerate(lg):
            h = min(hi, mb) if far else hi
            if len(lg) > 1 and "軒屋" not in r and lo > cc["base"]: lo_ = cc["base"]      # ラッシュの両数は軒屋側の区間に当てる（新狛野〜犬塚は日中の両数でよい）
            else: lo_ = lo
            can = (j > 0) or (k > 0 and t.o in at)
            if j > 0 and not goes_far(cfg, t) and t.dir not in cc.get("split_dirs", ["D", "U"]): can = False     # 犬塚を発着する列車は、split_dirs の向き（下り）だけ新狛野で変える
            if j > 0 and not goes_far(cfg, t) and train_key(t) in set(cc.get("split_skip", [])): can = False     # 新狛野で作業の時間が取れない列車（hybrid.py が調べる）は、新狛野で変えない
            tm = t.dep(r[0])
            up = can and (tm >= ja or r[0] in depots)
            seq.append((t, j, r, lo_ if (not far or lo_ <= h) else h, h, can, up))
    INF = float("inf"); best = [{c: (c * km(cfg, seq[0][2]), None) for c in C if seq[0][3] <= c <= seq[0][4]}]
    for i in range(1, len(seq)):
        t, j, r, lo, hi, can, up = seq[i]; row = {}; d = km(cfg, r)
        for c in C:
            if not (lo <= c <= hi): continue
            cx = cc.get("change_cost_at", {}).get(r[0], cost_ch)        # 駅ごとの増結・切り離しの重さ（車庫のとなりの新狛野は軽く）
            opts = [(v[0] + (0 if p == c else cx + (0 if c < p or up else ej)), p) for p, v in best[-1].items() if p == c or can]
            if opts: v, p = min(opts); row[c] = (v + c * d, p)
        best.append(row)
        if not row: return None, seq
    c = min(best[-1], key=lambda z: best[-1][z][0]); res = [c]
    for i in range(len(seq) - 1, 0, -1): c = best[i][c][1]; res.append(c)
    res.reverse()
    out = {}
    for (t, j, *_), c in zip(seq, res): out.setdefault(id(t), []).append(c)
    return out, seq


def run(cfg, trains):
    chs = chains(cfg, trains); cars = {}; bad = []
    for ch in chs:
        a, seq = assign(cfg, ch)
        if a is None: bad.append(ch); continue
        cars.update(a)
    return chs, cars, bad


def ledger(cfg, chs, cars):
    """駅ごとの車両の出入り（切り離し＋・つなぎ−、夜を越す編成の両数）"""
    sp = cfg.raw["cars"]["split_at"]; ev = {}; night = {}; morning = {}
    for ch in chs:
        prev = None
        for t in ch:
            c = cars[id(t)]
            if len(c) == 2:          # 新狛野で分割・併合
                x = sp; tm = t.dep(x)
                if c[0] != c[1]: ev.setdefault(x, []).append((tm, c[0] - c[1], t, "分割" if c[0] > c[1] else "併合"))
            if prev is not None:
                pc = cars[id(prev)][-1]; x = t.o
                if pc != c[0]:
                    tm = prev.arr(x) if pc > c[0] else t.dep(x)
                    ev.setdefault(x, []).append((tm, pc - c[0], t, "切り離し" if pc > c[0] else "増結"))
            prev = t
    # 運用の始まり（置いてある車両から出る）と終わり（着いて置く）。増結・切り離しのできる駅では、夜を越す編成（night_from より後に着き、
    # 翌朝 morning_until より前に出る。着いた順に組む）だけを編成のまま数え、ほかは車両として、実際の時刻で出し入れする（2026-11-23 本人「帳簿をまとめる」）
    cc = cfg.raw["cars"]; at = set(cc["change_at"]) | set(cfg.raw.get("ops", {}).get("depots", []))
    nf = hms(cc.get("night_from", "20:00")); mu = hms(cc.get("morning_until", "9:00"))
    ends = defaultdict(list); starts = defaultdict(list)
    for ch in chs: starts[ch[0].o].append(ch[0]); ends[ch[-1].d].append(ch[-1])
    for X in set(ends) | set(starts):
        E = sorted(ends[X], key=lambda t: t.arr(X)); S = sorted(starts[X], key=lambda t: t.dep(X))
        if X not in at:
            for t in E: night.setdefault(X, []).append(cars[id(t)][-1])
            for t in S: morning.setdefault(X, []).append(cars[id(t)][0])
            continue
        ne = [t for t in E if t.arr(X) >= nf]; ms = [t for t in S if t.dep(X) < mu]; n = min(len(ne), len(ms))
        keepE = ne[len(ne) - n:] if n else []; keepS = ms[:n]
        for t in keepE: night.setdefault(X, []).append(cars[id(t)][-1])
        for t in keepS: morning.setdefault(X, []).append(cars[id(t)][0])
        for t in E:
            if t not in keepE: ev.setdefault(X, []).append((t.arr(X), cars[id(t)][-1], t, "置く"))
        for t in S:
            if t not in keepS: ev.setdefault(X, []).append((t.dep(X), -cars[id(t)][0], t, "出す"))
    return ev, morning, night


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--show", default="")
    a = ap.parse_args()
    _, rt, tr, meta = load_day(a.day); cfg = Config.load(a.config)
    kai = [t for t in tr if t.note == "車両回送"]; tr = [t for t in tr if t.note != "車両回送"]     # 車両だけの回送は運用に入れない
    chs, cars, bad = run(cfg, tr)
    if kai: print(f"車両だけの回送 {len(kai)} 本（{sum(t.cars[0] for t in kai)} 両ぶん）")
    print(f"運用 {len(chs)}  両数が決まらない運用 {len(bad)}")
    for ch in bad[:5]: print("   ", " → ".join(f"{t.kind}{t.o}{fmt(t.dep(t.o))}→{t.d}{need(cfg, t)}" for t in ch))
    if bad: sys.exit(1)
    from collections import Counter
    mx = Counter(max(max(cars[id(t)]) for t in ch) for ch in chs); print("運用のいちばん長い両数：", dict(sorted(mx.items())))
    ev, morning, night = ledger(cfg, chs, cars)
    nch = sum(len(v) for v in ev.values()); print(f"増結・切り離し・分割・併合 {nch} 回")
    cc = cfg.raw["cars"]; short = []           # 折返しでの増結・切り離しに、min_turn＋作業の時間があるか
    for ch in chs:
        for A, D in zip(ch, ch[1:]):
            p_, q_ = cars[id(A)][-1], cars[id(D)][0]
            if p_ == q_: continue
            X = D.o; need_ = cfg.st(X)["min_turn"] + (cc.get("cut_sec", 60) if p_ > q_ else cc.get("join_sec", 120))
            if D.dep(X) - A.arr(X) < need_: short.append(f"{X} {fmt(A.arr(X))}着→{fmt(D.dep(X))}発（{'切り離し' if p_ > q_ else '増結'}）")
    print(f"折返しで作業の時間が足りない増結・切り離し {len(short)} 回", short[:5])
    keep = cfg.raw["cars"].get("keep", {}); depots = set(cfg.raw.get("ops", {}).get("depots", []))
    print(f"{'駅':<6} 回数 朝に要る 夜に残る 昼の最多 置ける")
    for X in sorted(ev, key=lambda x: -len(ev[x])):
        L = sorted(ev[X], key=lambda z: z[0]); s = 0; low = 0; high = 0
        for tm, d, t, w in L: s += d; low = min(low, s); high = max(high, s)
        cap = "車庫" if X in depots else keep.get(X, 0)
        print(f"{X:<6} {len(L):>3} {-low:>6} {s - low:>8} {high - low:>7} {cap!s:>6}")
    print("夜を越す編成（駅：両数）", {X: sorted(v) for X, v in sorted(night.items())})
    print("朝に出る編成（駅：両数）", {X: sorted(v) for X, v in sorted(morning.items())})
    for X in [x for x in a.show.split(",") if x]:
        print(f"== {X}"); print(" ".join(f"{fmt(tm)}{w}{abs(d)}" for tm, d, t, w in sorted(ev.get(X, []), key=lambda z: z[0])))


if __name__ == "__main__" and not (len(sys.argv) > 1 and sys.argv[1] in ("plan", "work")):
    main()


# ---- 車両だけの回送（切り離した車両を車庫へ・増結の前に車庫から）
def siding_use(cfg, trains):
    """駅ごとに、編成が留置線などを使う区間 (始め, 終わり, 両数)：折返しのあいだに外へ出る編成と、夜を越す編成のうちホーム（layout の night）に入りきらないもの"""
    import bansen as B
    B._CFG = cfg; items = B.items_of(cfg, trains, Checker(cfg).link(trains)); stays, _ = B.stays_of(items)
    use = defaultdict(list); DAY = 86400
    for it in items:
        sd = it.get("side")
        if isinstance(sd, dict) and it["role"] == "arr": use[sd["X"]].append((sd["out"], sd["back"], (sd["A"].cars or [8])[-1]))
    for X in {z["X"] for z in stays}:
        Z = sorted([z for z in stays if z["X"] == X and z["wrap"]], key=lambda z: -((z["ia"]["A"].cars or [8])[-1]))
        nt = len(B.St(cfg, X).L.get("night", []))
        for z in Z[nt:]:            # 長い編成からホームに入れ、残りは留置線など
            c = (z["ia"]["A"].cars or [8])[-1]; s0 = z["ia"]["e"]; e0 = z["idp"]["s"]
            use[X].append((s0, DAY + 7200, c)); use[X].append((0, e0, c))
    return use


def car_moves(cfg, chs, cars, log, trains=None):
    cc = cfg.raw["cars"]; oc = cfg.raw["ops"]; depots = set(oc["depots"]); keep = cc.get("keep", {})
    route = {k: [x for x in v.split(",")] for k, v in oc["route"].items()}
    ev, morning, night = ledger(cfg, chs, cars)
    gather = cc.get("gather", 1800); work = cc.get("work", 300); mx = max(cc["choices"]); W = cc.get("window", 1200)
    use = siding_use(cfg, trains) if (trains is not None and cc.get("dynamic_keep", True)) else {}
    moves = []                     # (駅, 向き "out"（車庫へ）/"in"（車庫から）, 両数, 基準の時刻)
    for X, L in ev.items():
        if X in depots: continue
        S_ = cfg.st(X); full = S_.get("sidings", 0) * S_.get("siding_cars", 8)
        def capat(t0, t1=None):     # その時刻（から t1 まで）に切り離した車両を置ける両数：keep と、留置線などから編成が使うぶんを引いた残りの小さいほう
            t1 = t0 if t1 is None else t1
            ts = [t0] + [z[0] for z in use.get(X, []) if t0 < z[0] <= t1]
            return min(min(keep.get(X, 0), full - sum(c for a_, b_, c in use.get(X, []) if a_ <= t < b_)) for t in ts)
        L = sorted(L, key=lambda z: z[0]); pend = None
        c = 0; low = 0
        for tm, d, t, w in L: c += d; low = min(low, c)
        s0 = max(0, min(capat(0), -low)); s = s0          # 前の晩から置いておく車両（置ける両数まで）。朝の増結はまずここから
        for tm, d, t, w in L:
            cap = max(0, capat(tm, tm + work + W))            # 回送が出るまでのあいだも数える
            if d > 0:              # 切り離し：置ける数を超えたら車庫へ
                s += d
                while s > cap:
                    n = min(s - cap, mx)
                    if pend and pend[0] == "out" and tm - pend[2] <= gather and pend[1] + n <= mx: pend[1] += n; pend[3] = tm
                    else:
                        if pend: moves.append((X, pend[0], pend[1], pend[3], pend[2]))
                        pend = ["out", n, tm, tm]
                    s -= n
            else:                  # 増結：置いてある車両が足りなければ車庫から
                if s >= -d: s += d; continue
                n = -d - s; s = 0
                if pend and pend[0] == "in" and tm - pend[2] <= gather and pend[1] + n <= mx: pend[1] += n
                else:
                    if pend: moves.append((X, pend[0], pend[1], pend[3], pend[2]))
                    pend = ["in", n, tm, tm]
        if pend: moves.append((X, pend[0], pend[1], pend[3], pend[2]))
        # 夜：その駅に残る車両（置いた車両＋夜を越す編成）と、翌朝に要る車両（前の晩から置く s0＋朝に出る編成）の差を、夜のうちに車庫と運ぶ
        diff = (s - s0) + sum(night.get(X, [])) - sum(morning.get(X, []))
        while diff:
            n = min(abs(diff), mx)
            moves.append((X, "out" if diff > 0 else "in", n, 25.5 * 3600 if diff > 0 else 4.5 * 3600)); diff -= n if diff > 0 else -n
    for X in set(night) | set(morning):     # 切り離し・増結のない駅も、夜を越す編成の両数の過不足を運ぶ
        if X in depots or X in ev: continue
        diff = sum(night.get(X, [])) - sum(morning.get(X, []))
        while diff:
            n = min(abs(diff), mx)
            moves.append((X, "out" if diff > 0 else "in", n, 25.5 * 3600 if diff > 0 else 4.5 * 3600)); diff -= n if diff > 0 else -n
    # 車庫どうしの両数の過不足：1日のうちに車庫へ入る両数と出る両数の差を、夜に余る車庫から足りない車庫へ
    bal = {D: 0 for D in depots}
    for X, dr, n, tm, *_ in moves:
        if X in route: bal[route[X][-1]] += n if dr == "out" else -n
    for X, L in ev.items():
        if X in depots: bal[X] += sum(d for _, d, _, _ in L)
    for X in depots: bal[X] += sum(night.get(X, [])) - sum(morning.get(X, []))
    sur = [D for D in depots if bal[D] > 0]; dfc = [D for D in depots if bal[D] < 0]
    dmoves = []
    for a_ in sur:
        for b_ in dfc:
            n = min(bal[a_], -bal[b_])
            while n > 0:
                k = min(n, mx); dmoves.append((a_, b_, k)); bal[a_] -= k; bal[b_] += k; n -= k
    out = []
    from unyo import kaisou
    for a_, b_, n in dmoves:
        k = kaisou(cfg, RT, a_, b_, 25.5 * 3600); k.note = "車両回送"; k.cars = [n]; k.tag = f"車両回送{a_}→{b_}"
        out.append(([k], "after", 25.5 * 3600, 3600)); log.append(f"車両回送：{a_}・{b_} {n}両（車庫どうし・夜）")
    for X, dr, n, tm, *rest in moves:
        tf = rest[0] if rest else None
        if X not in route: log.append(f"注意：{X} の車両 {n} 両の行き先（車庫）が [ops].route にない"); continue
        path = [X] + route[X] if dr == "out" else list(reversed([X] + route[X]))
        legs_ = []; t0 = tm + work if dr == "out" else 0
        if dr == "in":             # 着く時刻から逆算
            run = 0
            for a_, b_ in zip(path, path[1:]):
                k = kaisou(cfg, RT, a_, b_, 0); run += k.arr(b_) + cfg.st(b_)["min_turn"]
            t0 = tm - work - run
        tt = t0
        for a_, b_ in zip(path, path[1:]):
            k = kaisou(cfg, RT, a_, b_, tt); k.note = "車両回送"; k.cars = [n]; k.tag = f"車両回送{a_}→{b_}"
            if not legs_ and dr == "out" and tf is not None and cc.get("wait_on_platform", True): k.tag += f"@{int(tf)}"   # 切り離した車両は、回送が出るまで切り離したホームで待つ（留置線に入れない）
            if legs_: k.src = legs_[-1]
            legs_.append(k); tt = k.arr(b_) + cfg.st(b_)["min_turn"]
        out.append((legs_, "after" if dr == "out" else "before", tm, cc.get("window", 1200)))
        log.append(f"車両回送：{'・'.join([legs_[0].o] + [k.d for k in legs_])} {n}両（{X}の{'切り離しのあと' if dr == 'out' else '増結の前'} {fmt(tm)}）")
    return out


def run_plan():
    global RT
    from runtime import Runtime as R_
    from dayplan import save_day, from_rec, to_rec, report
    import unyo
    ap = argparse.ArgumentParser(); ap.add_argument("cmd"); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=300)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2)); ap.add_argument("--no-moves", action="store_true")
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day)
    cfg = Config.load(a.config); RT = R_(cfg)
    m_ = {id(t): from_rec(cfg, RT, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
    for t0, t in zip(tr0, tr):
        if t0.src is not None: t.src = m_[id(t0.src)]
    chs, cars, bad = run(cfg, tr)
    if bad: print("両数が決まらない運用がある"); sys.exit(1)
    for t in tr: t.cars = cars[id(t)]
    log = []; new = [] if a.no_moves else car_moves(cfg, chs, cars, log, tr)     # --no-moves：両数だけ決める（車両だけの回送は joint.py で）
    for x in log: print("  ", x)
    out = unyo.place(cfg, RT, tr, new, a, log) if new else list(tr)
    if out is None: print(log[-1]); sys.exit(1)
    for x in log:
        if x.startswith("線が足りない"): print("  ", x)
    for t in out:
        if t.cars is None and t.note != "車両回送": t.cars = cars.get(id(t))
    cs, tc, pv = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:12]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    print("車両回送", sum(1 for t in out if t.note == "車両回送"), "本")
    save_day(a.out, a.config, out, {"作り方": f"{a.day} に両数を決め、車両だけの回送を足した", "元": meta.get("作り方", ""), "評価": meta.get("評価", {}),
                                    "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pv)}, "車両回送": log})
    print("保存", a.out)


def run_work():
    """新狛野の分割・併合の作業の時間を停車に足す。軒屋側の時刻は変えない（下りは新狛野から先を遅らせ、上りは新狛野まで早める）"""
    from runtime import Runtime as R_
    from dayplan import save_day, from_rec, to_rec, report
    from rush import Rush
    from ortools.sat.python import cp_model
    from pattern import U
    from train import Train
    ap = argparse.ArgumentParser(); ap.add_argument("cmd"); ap.add_argument("day"); ap.add_argument("out")
    ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml")); ap.add_argument("--time", type=float, default=300)
    ap.add_argument("--move", type=int, default=900, help="上りを早めてよい秒")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    _, _, tr0, meta = load_day(a.day); cfg = Config.load(a.config); rt = R_(cfg); cc = cfg.raw["cars"]; X = cc["split_at"]
    m_ = {id(t): from_rec(cfg, rt, to_rec(t)) for t in tr0}; tr = [m_[id(t)] for t in tr0]
    for t0, t in zip(tr0, tr):
        if t0.src is not None: t.src = m_[id(t0.src)]
    spec = {}
    for t in tr:
        if not (t.cars and len(t.cars) == 2 and t.cars[0] != t.cars[1]): continue
        w = cc["cut_sec"] if t.cars[0] > t.cars[1] else cc["join_sec"]; i = t.index(X); base = t.holds.get(X, 0)
        if t.dir == "D":            # 軒屋→新狛野 はそのまま、新狛野から先で遅らせてよい
            spec[id(t)] = {"lo": t.dep(t.o), "hi": t.dep(t.o), "hold_at": {x for x in t.route[i + 1:-1]}, "min_hold": {X: base + w}}
        else:                        # 新狛野の発車はそのまま、新狛野まで（奥雲温泉の発車）を早めてよい
            spec[id(t)] = {"lo": t.dep(t.o) - a.move, "hi": t.dep(t.o), "hold_at": {x for x in t.route[1:i]}, "min_hold": {X: base + w}, "pins": [(X, "発", t.dep(X))]}
            ww = work_wait(cfg, t)
            if ww: spec[id(t)]["max_hold"] = {X: base + w + ww}       # 設定 [[cars.work_wait]]：この列車は作業の駅で長く止まってよい（2026-11-23 単線で行き違うため）
    print(f"作業の時間を足す列車 {len(spec)} 本")
    class O: pass
    o = O(); o.pol = {}; o.window = ["4:00", "27:00"]; o.free = ["0:00", "0:00"]; o.extra_range = ["0:00", "0:00"]; o.extras = []
    o.move = a.move; o.spacing = ["0:00", "0:00"]; o.spacing_w = 0; o.target = 0; o.kgap = {}; o.kinds = set(); o.spec = spec
    rs = Rush(cfg, rt); rs.soft_cum = True; rs.relax = set(filter(None, os.environ.get("RELAX", "").split(","))); m, parts = rs.build(tr, o)
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    st = s.solve(m.m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): print("解が見つからなかった：", s.status_name(st)); sys.exit(1)
    V = m.vars; pv = {k: s.value(v) / rs.Q for k, v in parts.items()}; print(s.status_name(st), pv)
    for key, v in m.overs:
        if s.value(V[v]): print(f"   線が足りない：{key} で {s.value(V[v])} 本あふれる")
    byid = {id(c.tr): c for c in rs.free}; rebuilt = {}
    for t in tr:
        c = byid.get(id(t))
        if c is None: continue
        holds = {x: s.value(V[v]) * U for x, v in c.hold.items() if s.value(V[v])}
        T = rt.run(t.kind, t.route, holds, add=t.add); dep = s.value(V[c.D]) * U
        n = Train.from_run(cfg, t.kind, t.route, T, dep, holds=holds, note=t.note, nolink=t.nolink, add=t.add); n.tag = t.tag; n.src = t.src; n.cars = t.cars; rebuilt[id(t)] = n
        print(f"   {'下り' if t.dir == 'D' else '上り'} 快速 {t.o}{fmt(t.dep(t.o))} → {n.o}{fmt(n.dep(n.o))}  {t.d}着 {fmt(t.arr(t.d))} → {fmt(n.arr(n.d))}  {X}の停車延長 {t.holds.get(X, 0)} → {holds.get(X, 0)}秒（{'分割' if t.cars[0] > t.cars[1] else '併合'}）  ほかの停車延長 { {x: v for x, v in holds.items() if x != X} }")
    out = [rebuilt.get(id(t), t) for t in tr]
    for t in out:
        if t.src is not None and id(t.src) in rebuilt: t.src = rebuilt[id(t.src)]
    cs, tc, pvs = report(cfg, out, "1日ぶんの判定")
    for c in (cs + tc)[:10]: print("   ", c[0], fmt(c[1]), c[2], c[3])
    for v in pvs[:10]: print("   ", v[0], v[1], v[2], v[3])
    save_day(a.out, a.config, out, {"作り方": f"{a.day} の新狛野の分割・併合に作業の時間（分割{cc['cut_sec']}秒・併合{cc['join_sec']}秒）を足した", "元": meta.get("作り方", ""),
                                    "評価": meta.get("評価", {}), "判定": {"競合": len(cs), "終点": len(tc), "方針": len(pvs)}})
    print("保存", a.out)


RT = None
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "work":
    run_work(); sys.exit(0)
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "plan":
    run_plan(); sys.exit(0)
