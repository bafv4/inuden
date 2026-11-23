"""番線：どの列車が駅の何番線を使うか、引上線・留置線・車庫へいつ出入りするかを決める（2026-11-23 本人「番線に進む」）。
使い方（犬電 のフォルダで）: python dia2/bansen.py 1日のフォルダ 出力フォルダ [--config 設定] [--time 秒]
・線の形と使い方は設定の [layout.*]・[bansen]（番号の付け方と決まりは src/tracks.py と同じ。駅ごとの形はデータで持つ）。
・在線の時間は rules.Checker と同じ式（途中駅の停車・通過、折返し・始発・終着。折返しの相手は Checker.link）。
・決まり：同じ線に2本が重ならない／通過列車は本線／抜かれる列車は副本線（抜く列車が本線）／折返し・始発・終着は副本線／
  引上線などへ出入りする列車は siding_from の番線／学院前は判定と同じ（蓮木線は内側、本線は外側、ふさがっていれば内側）／
  終点は種別ごとの好みの番線から、入口で到着と出発の進路が交差しないように／新犬村などは本線と副本線をおよそ交互に。
・駅ごとに CP-SAT で、選びにくさの合計が最小の割り当てを探す（入らない在線は「線が足りない」として出す）。
・入換：引上線・留置線・車庫へ出る・戻る時刻を、判定の決まった時刻から少し動かして、本線の列車とぶつからない時刻にする。
出力：出力フォルダに day.json（入力の写し）と bansen.json（列車の番号 → 駅 → 番線、入換、問題の一覧）。
"""
import os, sys, json, shutil, argparse
from collections import defaultdict, Counter
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from config import Config, hms
from rules import Checker
from train import fmt
from dayplan import load_day
from ortools.sat.python import cp_model


_SI = None
def single_inner(cfg):
    """単線区間の途中の駅（両端の交換できる駅を除く）"""
    global _SI
    if _SI is None:
        _SI = set()
        for x, y, es in cfg.single_blocks():
            for a_, b_ in es: _SI |= {a_, b_}
            _SI -= {x, y}
    return _SI


class St:
    """駅の線の形"""
    def __init__(self, cfg, X):
        b = cfg.raw.get("bansen", {}); name = b.get("layout", {}).get(X); s = cfg.st(X)
        L = cfg.raw.get("layout", {}).get(name, {}) if name else {}
        self.X = X; self.name = name; self.L = L
        if "tracks" in L: self.tracks = L["tracks"]
        elif X in single_inner(cfg): self.tracks = [{"no": 1, "dir": "B", "main": True}]       # 単線の途中の駅（交換できない）は線が1本
        else: self.tracks = [{"no": 1, "dir": "D", "main": True}, {"no": 2, "dir": "U", "main": True}]
        self.nos = [t["no"] for t in self.tracks]; self.tr = {t["no"]: t for t in self.tracks}
        self.terminal = "pref" in L
        self.alt = X in b.get("alternate", [])


def items_of(cfg, trains, links):
    """在線の時間（rules.Checker の conflicts・turn_occ と同じ式）を、役割つきで"""
    ck = Checker(cfg); pad = ck.pad; pre = ck.pre; LG = ck.long; items = []
    def add(X, dr, s, e, t, role, A=None, D=None, side=None):
        items.append(dict(X=X, dir=dr, s=int(round(s)), e=int(round(e)), t=t, role=role, A=A, D=D, side=side, grp=ck.key(X, dr, t)[2] if len(ck.key(X, dr, t)) == 3 else None))
    for t in trains:
        tf = wait_from(t)
        if tf is not None and tf < t.dep(t.o) - cfg.st(t.o)["turn"]["first_before"]:      # 切り離した車両がホームで待つ（回送の発車までその番線を使う）
            add(t.o, t.dir, tf, t.dep(t.o) - cfg.st(t.o)["turn"]["first_before"], t, "wait")
        for x, (ar, dp, stp) in t.times.items():
            if x == t.o or x == t.d: continue
            if stp: add(x, t.dir, ar, dp + pad, t, "stop")
            else: add(x, t.dir, ar - pre, ar + pad, t, "pass")
    used = set(); pend = defaultdict(list)
    for D, A in links.items():
        X = D.o; s = cfg.st(X); tn = s["turn"]; lay = St(cfg, X).L
        if A is not None: used.add(id(A))
        stay = lay.get("stay_turn", tn.get("stay_max", LG))
        if A is None: add(X, D.dir, D.dep(X) - tn["first_before"], D.dep(X) + pad, D, "dep", None, D, "back" if s.get("sidings") else None)
        elif not (tn.get("always_out") and not (A is not None and D is not None and A.note in tn.get("stay_notes", []) and D.note in tn.get("stay_notes", []))) and D.dep(X) - A.arr(X) <= stay: add(X, A.dir, A.arr(X), D.dep(X) + pad, D, "turn", A, D)
        else: pend[X].append((A.arr(X) + tn["out_after"], D.dep(X) - tn["back_before"], A, D))
    for X, L in pend.items():
        s = cfg.st(X); tn = s["turn"]; free = []
        for b, e, A, D in sorted(L, key=lambda z: z[0]):
            if e <= b: out = True
            else:
                free = [f for f in free if f > b]; out = len(free) < s.get("sidings", 0)
                if out: free.append(e)
            if out:
                sd = {"X": X, "A": A, "D": D, "out": b, "back": e}
                add(X, A.dir, A.arr(X), A.arr(X) + tn["out_after"], A, "arr", A, None, sd)
                add(X, D.dir, D.dep(X) - tn["back_before"], D.dep(X) + pad, D, "dep", None, D, sd)
            else:
                side = D.dir if tn.get("stay_side") == "dep" else A.dir
                add(X, side, A.arr(X), D.dep(X) + pad, D, "turn", A, D)
    for A in trains:
        if id(A) in used: continue
        X = A.d; s = cfg.st(X)
        add(X, A.dir, A.arr(X), A.arr(X) + s["turn"]["out_after"], A, "arr", A, None, "out" if s.get("sidings") else None)
    return items


def overtaken(items):
    """同じ向きで、あとから着いて先に出る列車（通過も含む）がある停車"""
    by = defaultdict(list)
    for i in items:
        if i["role"] in ("stop", "pass"): by[(i["X"], i["dir"])].append(i)
    for L in by.values():
        L.sort(key=lambda i: i["s"])
        for i in L:
            if i["role"] != "stop": continue
            a, d = i["t"].arr(i["X"]), i["t"].dep(i["X"])
            i["ovt"] = any(j is not i and a < j["t"].arr(j["X"]) and j["t"].dep(j["X"]) < d for j in L if j["s"] < i["e"] and j["e"] > i["s"])


def stays_of(items):
    """置く編成：駅ごとに、相手のない到着（置く）と、相手のない出発（置いてある編成から出る）を、着いた順に組む。
       その日の最初の出発の相手は前の晩に着いた編成（夜を越す。wrap）。車両だけの回送は別に数える"""
    arrs = defaultdict(list); deps = defaultdict(list)
    for it in items:
        if isinstance(it.get("side"), dict) or it["t"].note == "車両回送": continue
        if it["role"] == "arr" and it["D"] is None: arrs[it["X"]].append(it)
        if it["role"] == "dep" and it["A"] is None: deps[it["X"]].append(it)
    out = []; bad = []
    cc = _CFG.raw.get("cars", {}); at = set(cc.get("change_at", [])) | set(_CFG.raw.get("ops", {}).get("depots", []))
    nf = hms(cc.get("night_from", "20:00")); mu = hms(cc.get("morning_until", "9:00"))
    for X in set(arrs) | set(deps):
        if X in at:                       # 増結・切り離しのできる駅：夜を越す編成だけ（cars.ledger と同じ組み方）。ほかは切り離した車両と同じに数える
            E = sorted([i for i in arrs[X] if i["A"].arr(X) >= nf], key=lambda i: i["A"].arr(X)); S_ = sorted([i for i in deps[X] if i["D"].dep(X) < mu], key=lambda i: i["D"].dep(X))
            n = min(len(E), len(S_))
            for ia, idp in zip(E[len(E) - n:], S_[:n]): out.append(dict(X=X, ia=ia, idp=idp, wrap=True, night_grp=X))     # 組み方は solve_station で選ぶ（着いた順は初めの形）
            continue
        ev = sorted([(i["A"].arr(X), 1, i) for i in arrs[X]] + [(i["D"].dep(X), -1, i) for i in deps[X]], key=lambda z: (z[0], -z[1]))
        c = 0; low = 0
        for tm, d, _ in ev: c += d; low = min(low, c)
        k = -low; q = [(i, True) for i in sorted(arrs[X], key=lambda i: i["s"])[len(arrs[X]) - k:]] if k else []
        for tm, d, i in ev:
            if d > 0: q.append((i, False))
            else:             # 同じ種別の編成を先に充てる（奥雲温泉：奥雲線の各停と快速が夜を越す。2026-11-23）。なければ着いた順
                j = next((k for k, (ia_, w_) in enumerate(q) if ia_["A"].kind == i["D"].kind), 0)
                ia, wrap = q.pop(j); out.append(dict(X=X, ia=ia, idp=i, wrap=wrap))
        left = [ia for ia, w in q if not w]
        if len(left) != k: bad.append((X, len(left), k))
    return out, bad


def wait_from(t):
    """切り離した車両がホームで回送を待ちはじめる時刻（車両だけの回送の名前の @ のあと）"""
    tg = t.tag or ""
    return int(tg.rsplit("@", 1)[1]) if t.note == "車両回送" and "@" in tg else None


def car_events(cfg, trains):
    """切り離した車両の出入り（駅 → [(時刻, 両数の増減)]）：増結・切り離し・置く・出す・夜の組み替え（cars.py の帳簿）。車両だけの回送は入れない"""
    import cars as C
    real = [t for t in trains if t.note != "車両回送"]
    chs, cars, badc = C.run(cfg, real); ev, morning, night = C.ledger(cfg, chs, cars)
    E = defaultdict(list)
    for X, L in ev.items():
        for tm, d, t, w in L: E[X].append((tm, d))
    first = defaultdict(lambda: None); last = defaultdict(lambda: None)
    for ch in chs:
        X = ch[0].o; tm = ch[0].dep(X)
        if first[X] is None or tm < first[X]: first[X] = tm
        Y = ch[-1].d; tm = ch[-1].arr(Y)
        if last[Y] is None or tm > last[Y]: last[Y] = tm
    for X in set(morning) | set(night):
        d = sum(morning.get(X, [])) - sum(night.get(X, []))
        if d > 0: E[X].append((first[X], -d))
        elif d < 0: E[X].append((last[X], -d))
    return E


def car_stock(cfg, trains):
    """切り離した車両の置いてある両数（駅ごと、時刻順の (時刻, 両数)）。cars.py の帳簿と車両だけの回送から"""
    import cars as C
    real = [t for t in trains if t.note != "車両回送"]
    chs, cars, badc = C.run(cfg, real); ev, morning, night = C.ledger(cfg, chs, cars)
    E = defaultdict(list)
    for X, L in ev.items():
        for tm, d, t, w in L: E[X].append((tm, d))
    cont = {id(t.src) for t in trains if t.note == "車両回送" and t.src is not None and t.src.note == "車両回送"}
    for t in trains:
        if t.note == "車両回送" and t.cars:     # 途中の駅で折り返すあいだ（次の区間へ続く）は在線（turn・留置線へ出る）で数えるので、ここでは数えない（2026-11-23 学院前で二重に数えていた）
            # 着いてから out_after のあいだはホーム（在線の arr）にいるので、留置線などにはそのあとから数える（2026-11-23 蓮木市で30秒重なって見えていた）。出る側は、切り離してすぐホームから出る車両があるので発車の時刻のまま
            if not (t.src is not None and t.src.note == "車両回送"): E[t.o].append((t.dep(t.o), -t.cars[0]))
            if id(t) not in cont: E[t.d].append((t.arr(t.d) + cfg.st(t.d)["turn"]["out_after"], t.cars[0]))
            tf = wait_from(t)
            if tf is not None: E[t.o].append((tf, -t.cars[0])); E[t.o].append((t.dep(t.o), t.cars[0]))     # ホームで待つあいだは留置線に数えない
    # 夜を越す編成の組み替え：朝に出る編成の両数の合計が夜に着いた編成より多ければ、朝いちばんの発車で置いてある車両をつなぐ（少なければ夜に切り離して置く）
    first = defaultdict(lambda: None); last = defaultdict(lambda: None)
    for ch in chs:
        X = ch[0].o; tm = ch[0].dep(X)
        if first[X] is None or tm < first[X]: first[X] = tm
        Y = ch[-1].d; tm = ch[-1].arr(Y)
        if last[Y] is None or tm > last[Y]: last[Y] = tm
    for X in set(morning) | set(night):
        d = sum(morning.get(X, [])) - sum(night.get(X, []))
        if d > 0: E[X].append((first[X], -d))
        elif d < 0: E[X].append((last[X], -d))
    prof = {}; CAR_NET.clear()
    for X, L in E.items():
        L.sort(); c = 0; low = 0
        for tm, d in L: c += d; low = min(low, c)
        if c: CAR_NET[X] = c          # 1日で両数が合わない（入る両数と出る両数の差）。夜を越す車両がいつのまにか増える・減る
        lv = -low; pts = []
        for tm, d in L: lv += d; pts.append((tm, lv))
        prof[X] = (-low, pts)
    return prof


CAR_NET = {}


def options(st, it):
    """番線の候補と選びにくさ（1000 以上は決まりに合わない）"""
    X = st.X; role = it["role"]; t = it["t"]; L = st.L; dr = it["dir"]
    mine = [x for x in st.tracks if x["dir"] in (dr, "B")]
    main = [x["no"] for x in mine if x.get("main")]; sub = [x["no"] for x in mine if not x.get("main")]
    sf = L.get("siding_from"); side = it.get("side")
    if st.terminal:
        pr = L["pref"].get(t.kind, L["pref"].get("default", st.nos))
        res = [(p, 0.1 * k) for k, p in enumerate(pr)]
        if side and sf: res = [(p, c) if p in sf else (p, 1000 if isinstance(side, dict) else c + 1) for p, c in res]     # 折返しのあいだに外へ出る列車は必ず、夜を越す・朝に出る編成はなるべく
        return res
    if it.get("grp"):                 # 学院前：線を分けて使う駅
        same = [x["no"] for x in mine if x.get("group") == it["grp"]]; other = [x["no"] for x in mine if x.get("group") != it["grp"]]
        ov = any(g.get("overflow") for g in cfg_groups(st) if g["name"] == it["grp"])
        res = [(p, 0) for p in same] + [(p, (5 if role == "pass" else 6) if ov else 1000) for p in other]
        if side and sf: res = [(p, c) if p in sf else (p, 1000 if isinstance(side, dict) else c + 1) for p, c in res]     # 折返しのあいだに外へ出る列車は必ず、夜を越す・朝に出る編成はなるべく
        return res
    if len(st.tracks) == 1: return [(st.nos[0], 0)]
    if "pref_dir" in L:               # 下岩田：通過は本線だけ、止まる列車は向きごとの好み
        if role == "pass": return [(p, 0) for p in main] + [(p, 1000) for p in st.nos if p not in main]
        return [(p, 0.5 * k) for k, p in enumerate(L["pref_dir"][dr])]
    if "other_cost" in L:             # 交換駅：自分の向きの線、反対側も使える
        own = [x["no"] for x in st.tracks if x["dir"] == dr]
        return [(p, 0) for p in own] + [(p, L["other_cost"] if role != "pass" else 1000) for p in st.nos if p not in own]
    if side and sf:                       # 外へ出入りする列車：向きにかかわらず、外へつながる番線（秋田台は下り側の1番線から上り線へ渡る）。夜を越す・朝に出る編成はなるべく
        if isinstance(side, dict): return [(p, 0) for p in sf] + [(p, 1000) for p in st.nos if p not in sf]
        return [(p, 0) for p in sf] + [(p, 3) for p in st.nos if p not in sf and st.tr[p]["dir"] in (dr, "B")] + [(p, 4) for p in L.get("night", []) if p not in sf and st.tr[p]["dir"] not in (dr, "B")] + [(p, 1000) for p in st.nos if p not in sf and st.tr[p]["dir"] not in (dr, "B") and p not in L.get("night", [])]
    other = [p for p in st.nos if p not in main and p not in sub]
    if role == "pass": res = [(p, 0) for p in main] + [(p, 1000) for p in sub + other]
    elif role == "stop":
        if not sub: res = [(p, 0) for p in main] + [(p, 1000) for p in other]
        elif it.get("ovt"): res = [(p, 0) for p in sub] + [(p, 1.5) for p in main] + [(p, 1000) for p in other]
        elif it.get("alt"): res = [(it["alt"], 0)] + [(p, 1) for p in main + sub if p != it["alt"]] + [(p, 1000) for p in other]
        else: res = [(p, 0) for p in main] + [(p, 2) for p in sub] + [(p, 1000) for p in other]
    else:                             # 折返し・始発・終着。夜を越す編成は、渡り線で反対側の副本線（layout の night）にも入れる
        nt = [p for p in L.get("night", []) if p not in sub and p not in main]
        res = [(p, 0) for p in sub] + [(p, 3) for p in main] + [(p, 4 if (p in nt and role in ("arr", "dep") and not isinstance(side, dict)) else 1000) for p in other]
    if side and sf: res = [(p, c) if p in sf else (p, 1000 if isinstance(side, dict) else c + 1) for p, c in res]
    return res


_CFG = None
def cfg_groups(st): return _CFG.st(st.X).get("groups", [])


def throat_conflict(st, pa, pd):
    if pa == pd: return False
    L = st.L
    if "throat_ok" in L: return [pa, pd] not in L["throat_ok"]
    if "throat_ng" in L: return [pa, pd] in L["throat_ng"]
    return False


DAY = 86400; EARLY = 12 * 3600


def cyc(s, e):
    """区間 [s, e)（秒。24時を過ぎてもよい）を、1日をひと回りする時刻 [0, 24時) の区間に分ける（2026-11-23。番線・置き場・確かめで同じ数え方を使う）"""
    s, e = int(s), int(e)
    if e <= s: return []
    if e - s >= DAY: return [(0, DAY)]
    a, b = s % DAY, s % DAY + (e - s)
    return [(a, b)] if b <= DAY else [(a, DAY), (0, b - DAY)]


def stock_intervals(stock):
    """切り離した車両の帳簿 (はじめの両数, [(時刻, そのあとの両数)]) を、ひと回りの区間 [(始め, 終わり, 両数)] に"""
    if not stock: return []
    lv0, pts = stock
    if not pts: return [(0, DAY, lv0)] if lv0 > 0 else []
    out = []
    seq = pts + [(pts[0][0] + DAY, None)]
    for (t1, l1), (t2, _) in zip(seq, seq[1:]):
        if l1 > 0:
            for a_, b_ in cyc(t1, t2): out.append((a_, b_, l1))
    return out


def solve_station(cfg, st, its, a, stays=(), fixed_side=(), stock=None, trip=None):
    """its：在線、stays：置く編成、fixed_side：折返しのあいだに留置線へ出る (始め, 終わり, 両数)、stock：切り離した車両 (朝の両数, [(時刻, 両数)])"""
    m = cp_model.CpModel(); x = {}; obj = []; per = defaultdict(list); NONE = 0
    def iv(s_, e_, lit, nm):
        return [m.new_optional_interval_var(a_, b_ - a_, b_, lit, nm) for a_, b_ in cyc(s_, e_)]
    for k, it in enumerate(its):
        opts = options(st, it); lits = []
        for p, c in opts:
            v = m.new_bool_var(f"x{k}_{p}"); x[k, p] = v; lits.append(v); obj.append(int(c * 10) * v)
            per[p].extend(iv(it["s"], it["e"], v, f"i{k}_{p}"))
        nv = m.new_bool_var(f"n{k}"); lits.append(nv); obj.append(100000 * nv); x[k, None] = nv
        m.add_exactly_one(lits)
    # 置き場：ホーム（layout の night）か、留置線・引上線・車庫（まとめて両数で数える）
    kof = {id(it): k for k, it in enumerate(its)}; sf = st.L.get("siding_from"); night = st.L.get("night", [])
    S = cfg.st(st.X); cap = S.get("sidings", 0) * S.get("siding_cars", 8); pool = []
    # 置き方の候補：(着いた編成, 出る編成) の組。増結・切り離しのできる駅の夜を越す編成は、どの朝の列車に充てるかも選ぶ（2026-11-23 秋田台：着いた順の決め打ちでは置き場が詰まった）
    cand = []; grp = defaultdict(list)
    for j, sy in enumerate(stays):
        if sy.get("night_grp"): grp[sy["night_grp"]].append(j)
        else: cand.append(dict(j=j, ia=sy["ia"], idp=sy["idp"], wrap=sy["wrap"], z=None))
    for g, js in grp.items():
        D_ = [stays[j]["idp"] for j in js]; zs = {}
        for ai, j in enumerate(js):
            for di, idp in enumerate(D_):
                v = m.new_bool_var(f"z{j}_{di}"); zs[ai, di] = v; obj.append((0 if ai == di else 5) * v)
                cand.append(dict(j=j, ia=stays[j]["ia"], idp=idp, wrap=True, z=v))
        for ai in range(len(js)): m.add_exactly_one([zs[ai, di] for di in range(len(D_))])
        for di in range(len(D_)): m.add_exactly_one([zs[ai, di] for ai in range(len(js))])
    for ci, c in enumerate(cand):
        ka, kd = kof[id(c["ia"])], kof[id(c["idp"])]; s0 = c["ia"]["e"]; e0 = c["idp"]["s"] + (DAY if c["wrap"] else 0)
        cars_ = (c["ia"]["A"].cars or [8])[-1]; lits = []; c["y"] = {}; c["s0"] = s0; c["e0"] = e0; c["cars"] = cars_
        for p in night:
            v = m.new_bool_var(f"y{ci}_{p}"); c["y"][p] = v; lits.append(v)
            per[p].extend(iv(s0, e0, v, f"s{ci}_{p}"))
            if (ka, p) in x: m.add_implication(v, x[ka, p])
            else: m.add(v == 0)
            if (kd, p) in x: m.add_implication(v, x[kd, p])
            else: m.add(v == 0)
        if cap:
            v = m.new_bool_var(f"y{ci}_side"); c["y"]["side"] = v; lits.append(v)
            for z in iv(s0, e0, v, f"ps{ci}"): pool.append((z, cars_))
            if sf:
                m.add_bool_or([x[ka, q] for q in sf if (ka, q) in x] + [v.negated()]); m.add_bool_or([x[kd, q] for q in sf if (kd, q) in x] + [v.negated()])
        nv = m.new_bool_var(f"yn{ci}"); c["y"][None] = nv; lits.append(nv); obj.append(100000 * nv)
        if c["z"] is None: m.add_exactly_one(lits)
        else: m.add(sum(lits) == c["z"])
    st.trips = []
    if trip is not None:              # 一緒に解く（joint.py）：切り離した車両の両数と車両だけの回送を、時間の区切りごとの式で
        G = trip.get("slot", 300); K = DAY // G; sc = S.get("siding_cars", 8); nsd = S.get("sidings", 0)
        evk = [0] * K
        for tm, d in trip["events"]: evk[int(tm % DAY) // G] += d
        def cover(a_, b_): return range(a_ // G, min(K, -(-b_ // G)))
        fc = [0] * K; fl = [0] * K
        for s_, e_, d in fixed_side:
            for a_, b_ in cyc(s_, e_):
                for k in cover(a_, b_): fc[k] += d; fl[k] += 1
        yk = defaultdict(list)
        for c in cand:
            if "side" not in c["y"]: continue
            for a_, b_ in cyc(c["s0"], c["e0"]):
                for k in cover(a_, b_): yk[k].append((c["cars"], c["y"]["side"]))
        L0 = m.new_int_var(0, 400, "L0"); ok = trip.get("route", True)
        inn = [m.new_int_var(0, 4 if ok else 0, f"in{k}") for k in range(K)]; out = [m.new_int_var(0, 4 if ok else 0, f"out{k}") for k in range(K)]
        ui = [m.new_bool_var(f"ui{k}") for k in range(K)]; uo = [m.new_bool_var(f"uo{k}") for k in range(K)]
        for k in range(K): m.add(inn[k] <= 4 * ui[k]); m.add(out[k] <= 4 * uo[k])
        over = m.new_int_var(0, 200, "over"); overn = m.new_int_var(0, 16, "overn"); obj.append(100000 * over); obj.append(100000 * overn)
        wk = trip.get("w_over_slot", 5000)      # あふれている区切り1つごと（線1本・4両あたり）。いちばん多いときだけを数えると、一度あふれたらほかの時間もあふれさせてよいことになる（2026-11-23 犬塚）
        cum = 0; Sk = []
        li = -(-trip.get("lead_in", 0) // G); lo_ = -(-trip.get("lag_out", 0) // G)     # 運んでくる車両は lead_in 秒前に着いて置かれ、運び出す車両は lag_out 秒あとまで置かれる
        for k in range(K):
            cum = cum + evk[k] + 2 * (inn[(k + li) % K] - out[(k - lo_) % K]); S_ = L0 + cum; Sk.append(S_)
            m.add(S_ >= 0)
            ln = m.new_int_var(0, 64, f"ln{k}"); m.add(sc * ln >= S_)
            ok_ = m.new_int_var(0, 200, f"ok{k}"); onk = m.new_int_var(0, 16, f"on{k}"); m.add(ok_ <= over); m.add(onk <= overn); obj.append(wk * onk); obj.append((wk // 4) * ok_)
            m.add(S_ + sum(c_ * v for c_, v in yk[k]) + fc[k] <= sc * nsd + ok_)
            m.add(ln + sum(v for c_, v in yk[k]) + fl[k] <= nsd + onk)
        m.add(sum(evk) + 2 * sum(inn[k] - out[k] for k in range(K)) == 0)      # 1日で元の両数に戻る
        obj.append(trip.get("w_trip", 3000) * (sum(ui) + sum(uo))); obj.append(trip.get("w_hold", 1) * sum(Sk))
        st.over = over; st.overn = overn; st._trip = (inn, out, L0, G, K)
    elif cap and (pool or fixed_side or stock):
        # 留置線などは、両数（1線に siding_cars 両まで）と本数（1線に1編成。切り離した車両は siding_cars 両ごとに1線）の両方で数える
        I = [z for z, _ in pool]; Dm = [d for _, d in pool]; Dn = [1 for _ in pool]
        sc = S.get("siding_cars", 8)
        for s_, e_, d in fixed_side:
            for a_, b_ in cyc(s_, e_): I.append(m.new_fixed_size_interval_var(a_, b_ - a_, "fs")); Dm.append(d); Dn.append(1)
        for a_, b_, lv in stock_intervals(stock): I.append(m.new_fixed_size_interval_var(a_, b_ - a_, "st")); Dm.append(lv); Dn.append(-(-lv // sc))
        over = m.new_int_var(0, 64, "over"); obj.append(100000 * over); overn = m.new_int_var(0, 16, "overn"); obj.append(100000 * overn)
        m.add_cumulative(I, Dm, cap + over); m.add_cumulative(I, Dn, S.get("sidings", 0) + overn); st.over = over; st.overn = overn
    else: st.over = None; st.overn = None
    smap = st.L.get("siding_map")         # {"番線": 留置線の番号}：番線の先に留置線がある駅（蓮木市）。その番線から出入りする編成は、その留置線を使う
    if smap:
        SI = defaultdict(list)
        sides_ = {}
        for k, it in enumerate(its):
            sd = it.get("side")
            if isinstance(sd, dict): sides_.setdefault(id(sd), [sd, None, None])[1 if it["role"] == "arr" else 2] = k
        for sd, ka, kd in sides_.values():
            if ka is None or kd is None: continue
            for p_, q in smap.items():
                p_ = int(p_)
                if (ka, p_) in x:
                    for a_, b_ in cyc(sd["out"], sd["back"]): SI[q].append(m.new_optional_interval_var(a_, b_ - a_, b_, x[ka, p_], f"sm{ka}_{q}"))
        for ci, c in enumerate(cand):
            if "side" not in c["y"]: continue
            ka = kof[id(c["ia"])]; ys = c["y"]["side"]
            for p_, q in smap.items():
                p_ = int(p_)
                if (ka, p_) not in x: continue
                b_ = m.new_bool_var(f"sb{ci}_{q}"); m.add_bool_and([ys, x[ka, p_]]).only_enforce_if(b_); m.add_bool_or([ys.negated(), x[ka, p_].negated(), b_])
                for a_, c_ in cyc(c["s0"], c["e0"]): SI[q].append(m.new_optional_interval_var(a_, c_ - a_, c_, b_, f"ss{ci}_{q}"))
        for q, I in SI.items(): m.add_no_overlap(I)
    for p, I in per.items(): m.add_no_overlap(I)
    th = cfg.st(st.X).get("throat", 90) if st.terminal else 0
    if st.terminal:                   # 終点の入口：到着（turn・arr）と出発（turn・dep）
        arrs = [(k, it["A"].arr(st.X)) for k, it in enumerate(its) if it["role"] in ("turn", "arr") and it["A"] is not None]
        deps = [(k, it["D"].dep(st.X)) for k, it in enumerate(its) if it["role"] in ("turn", "dep") and it["D"] is not None]
        for ka, ta in arrs:
            for kd, td in deps:
                if ka == kd or not (0 <= ta - td < th): continue
                for pa in st.nos:
                    for pd in st.nos:
                        if (ka, pa) in x and (kd, pd) in x and throat_conflict(st, pa, pd): m.add_bool_or([x[ka, pa].negated(), x[kd, pd].negated()])
    m.minimize(sum(obj))
    s = cp_model.CpSolver(); s.parameters.max_time_in_seconds = a.time; s.parameters.num_workers = a.workers
    r = s.solve(m)
    if r not in (cp_model.OPTIMAL, cp_model.FEASIBLE): return None, s.status_name(r)
    for k, it in enumerate(its):
        it["p"] = next((p for (kk, p), v in x.items() if kk == k and s.value(v)), None)
        it["cost"] = next((c for p, c in options(st, it) if p == it["p"]), 100000)
    for c in cand:
        if c["z"] is not None and not s.value(c["z"]): continue
        sy = stays[c["j"]]; sy["idp"] = c["idp"]; sy["place"] = next((p for p, v in c["y"].items() if s.value(v)), None)
    st.over_v = s.value(st.over) if st.over is not None else 0; st.overn_v = s.value(st.overn) if st.overn is not None else 0
    if getattr(st, "_trip", None):
        inn, out, L0, G, K = st._trip; st.L0 = s.value(L0)
        for k in range(K):
            if s.value(inn[k]): st.trips.append(("in", 2 * s.value(inn[k]), k * G))
            if s.value(out[k]): st.trips.append(("out", 2 * s.value(out[k]), k * G))
    return its, s.status_name(r)


def main():
    global _CFG
    ap = argparse.ArgumentParser(); ap.add_argument("day"); ap.add_argument("out"); ap.add_argument("--config", default=os.path.join(HERE, "inuden.toml"))
    ap.add_argument("--time", type=float, default=30); ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    _, _, tr, meta = load_day(a.day); cfg = Config.load(a.config); _CFG = cfg; b = cfg.raw["bansen"]
    links = Checker(cfg).link(tr); items = items_of(cfg, tr, links); overtaken(items)
    by = defaultdict(list)
    for it in items: by[it["X"]].append(it)
    # 交互に使う駅：向きごとに、着く順に本線・副本線（抜かれる列車・通過は除く）
    for X in b.get("alternate", []):
        st = St(cfg, X)
        for dr in ("D", "U"):
            mine = [x for x in st.tracks if x["dir"] == dr]; mn = [x["no"] for x in mine if x.get("main")]; sb = [x["no"] for x in mine if not x.get("main")]
            if not (mn and sb): continue
            k = 0
            for it in sorted([i for i in by.get(X, []) if i["dir"] == dr and i["role"] == "stop" and not i.get("ovt")], key=lambda i: i["s"]):
                it["alt"] = (mn + sb)[k % 2]; k += 1
    problems = []; stat = {}
    stays, sbad = stays_of(items)
    for X, l_, k_ in sbad: problems.append(("置く編成の数が合わない", X, l_, k_))
    prof = car_stock(cfg, tr)
    for X, c in CAR_NET.items(): problems.append(("車両の数が1日で合わない", X, f"{c:+}両"))
    fside = defaultdict(list)
    for it in items:
        sd = it.get("side")
        if isinstance(sd, dict) and it["role"] == "arr": fside[sd["X"]].append((sd["out"], sd["back"], (sd["A"].cars or [8])[-1]))
    for X, its in sorted(by.items()):
        st = St(cfg, X); sy = [z for z in stays if z["X"] == X]
        res, nm = solve_station(cfg, st, its, a, sy, fside.get(X, []), prof.get(X)); stat[X] = nm
        if res is None: problems.append(("解けない", X, nm)); continue
        if st.over_v or st.overn_v: problems.append(("留置線などがあふれる", X, f"{st.over_v}両・{st.overn_v}線"))
        for z in sy:
            if z["place"] is None: problems.append(("置き場がない", X, fmt(z["ia"]["s"]), str(z["ia"]["A"]), "→", str(z["idp"]["D"])))
        for it in its:
            if it["p"] is None: problems.append(("線が足りない", X, it["role"], fmt(it["s"]), str(it["t"])))
            elif it["cost"] >= 1000: problems.append(("決まりに合わない線", X, it["role"], f"{it['p']}番線", fmt(it["s"]), str(it["t"])))
    # 下り側の番線から上りへ出る列車（折返し・始発）が、駅を通る列車の進路と交差しないか（rules.Checker の cross_up と同じ見方を、番線で）
    ck0 = Checker(cfg); xw = ck0.xwin
    for X, its in by.items():
        st = St(cfg, X)
        if not cfg.st(X)["turn"].get("cross_up"): continue
        for it in its:
            D = it.get("D")
            if it["role"] not in ("turn", "dep") or D is None or D.dir != "U" or it.get("p") is None: continue
            if st.tr[it["p"]]["dir"] != "D": continue
            for T in tr:
                if not (X in T._i and T.o != X and T.d != X): continue
                tt = T.arr(X) if T.dir == "D" else T.dep(X)
                if abs(tt - D.dep(X)) < xw: problems.append(("渡りの交差", X, f"{it['p']}番線", fmt(D.dep(X)), str(D), str(T)))
    # 入換の時刻：引上線・留置線・車庫へ出る／戻る
    gap = b.get("shunt_gap", 60); up = set(b.get("shunt_up", [])); ck = Checker(cfg); shunts = []
    sides = {}
    for it in items:
        sd = it.get("side")
        if isinstance(sd, dict): sides.setdefault(id(sd), [sd, None, None]); sides[id(sd)][1 if it["role"] == "arr" else 2] = it
    def hit(X, what, tm, p, A, D):
        st = St(cfg, X)
        if st.L.get("shunt") == "departures":
            lo, hi = (-gap, gap) if what == "out" else (-90, gap)
            if any(T.o == X and T is not D and lo < tm - T.dep(X) < hi for T in tr): return True
            if p in (3, 4) and any(T.d == X and T is not A and (0 <= T.arr(X) - tm < ck.cfg.st(X).get("throat", 90) if what == "out" else abs(T.arr(X) - tm) < gap) for T in tr): return True
            return False
        if X in up: return any(T.dir == "U" and X in T.times and T.o != X and T is not A and T is not D and abs(T.arr(X) - tm) < gap for T in tr)
        return False
    nxt_on = lambda X, p, t0, me: min([j["s"] for j in by[X] if j is not me and j.get("p") == p and j["s"] >= t0] + [10 ** 9])
    for z in stays:                   # 留置線などに置いた編成も、着いたあと外へ出て、出る前に戻る
        if z["place"] != "side": continue
        ia, idp = z["ia"], z["idp"]; X = z["X"]; tn = cfg.st(X)["turn"]
        sd = {"X": X, "A": ia["A"], "D": idp["D"], "out": ia["A"].arr(X) + tn["out_after"], "back": idp["D"].dep(X) - tn["first_before"], "stay": z}
        sides[id(sd)] = [sd, ia, idp]
    for sd, ia, idp in sides.values():
        if ia is None or idp is None or ia.get("p") is None or idp.get("p") is None: continue
        X = sd["X"]; A, D = sd["A"], sd["D"]; s0, e0 = int(sd["out"]), int(sd["back"])
        nxt = nxt_on(X, ia["p"], ia["s"], ia)
        t_out = next((t for t in range(s0, max(s0, min(s0 + 240, nxt - ck.pad)) + 1, 15) if not hit(X, "out", t, ia["p"], A, D)), None)
        if t_out is None: t_out = next((t for t in range(int(min(s0, A.arr(X) + 120)), s0, 15) if t < nxt - ck.pad and not hit(X, "out", t, ia["p"], A, D)), None)
        t_back = next((t for t in range(e0, max(e0, int(D.dep(X)) - 150) + 1, 15) if not hit(X, "back", t, idp["p"], A, D)), None)
        if t_back is None and sd.get("stay"):     # 置いた編成：戻るのは発車の first_before 前より早くてもよい（その番線が空いていれば）
            t_back = next((t for t in range(e0 - 15, e0 - 901, -15) if not hit(X, "back", t, idp["p"], A, D)), None)
        if t_out is None: problems.append(("入換の交差", X, "出る", f"{ia['p']}番線", fmt(s0), str(A))); t_out = s0
        if t_back is None: problems.append(("入換の交差", X, "戻る", f"{idp['p']}番線", fmt(e0), str(D))); t_back = e0
        back = max(t_back, t_out) if not sd.get("stay") or not sd["stay"]["wrap"] else t_back
        shunts.append(dict(X=X, A=A, D=D, out=t_out, back=back, p_out=ia["p"], p_back=idp["p"], wrap=bool(sd.get("stay") and sd["stay"]["wrap"])))
    # 引上線などの番号：駅ごとに、出てから戻るまでを線の数に割り当てる（蓮木市は番線の先の留置線）
    nm = b.get("siding_name", {}); sid_no = {}
    for X in sorted({z["X"] for z in shunts}):        # 夜を越す編成を先に（夜から翌朝まで、その線を使う）。1線に1編成
        n = cfg.st(X).get("sidings", 0); occ = defaultdict(list)
        L = sorted([z for z in shunts if z["X"] == X], key=lambda z: (not z.get("wrap"), z["out"]))
        sf = St(cfg, X).L.get("siding_from")
        def span(z): return cyc(z["out"], z["back"] + (DAY if z.get("wrap") else 0))
        def free_(q, z): return all(not (a1 < b2 and a2 < b1) for a1, b1 in span(z) for a2, b2 in occ[q])
        for z in L:
            smap = St(cfg, X).L.get("siding_map")
            if smap:
                k = smap.get(str(z["p_out"]))
                if k is not None and not free_(k, z): k = None
            else: k = next((q for q in range(1, n + 1) if free_(q, z)), None)
            if k is None: problems.append(("引上線などが足りない", X, fmt(z["out"]), str(z["A"]))); continue
            occ[k].extend(span(z)); z["no"] = k
    # 別の計算で確かめる：同じ線に2本が重ならない・通過は本線・終点の入口
    chk = Counter()
    for X, its in by.items():
        st = St(cfg, X); L = sorted([i for i in its if i.get("p") is not None], key=lambda i: i["s"]); last = {}
        for i in L:
            p = i["p"]
            if p in last and last[p]["e"] > i["s"]: chk["同じ線に2本"] += 1
            if p not in last or last[p]["e"] < i["e"]: last[p] = i
            if i["role"] == "pass" and next((c for q, c in options(st, i) if q == p), 1000) >= 1000: chk["通過が本線でない"] += 1     # 学院前の内側は、外側がふさがっていれば優等列車が通ってよい
        if st.terminal:
            th = cfg.st(X).get("throat", 90)
            for ia in L:
                if ia["role"] not in ("turn", "arr") or ia["A"] is None: continue
                for idp in L:
                    if idp is ia or idp["role"] not in ("turn", "dep") or idp["D"] is None: continue
                    if 0 <= ia["A"].arr(X) - idp["D"].dep(X) < th and throat_conflict(st, ia["p"], idp["p"]): chk["終点の入口の交差"] += 1
    print("確かめ（別の計算）：", dict(chk) or "問題なし")
    # 結果
    idx = {id(t): i for i, t in enumerate(tr)}
    trk = defaultdict(dict)
    for it in items:
        if it.get("p") is None: continue
        t = it["t"] if it["role"] in ("stop", "pass", "wait") else (it["D"] if it["D"] is not None else it["A"])
        if it["role"] == "turn":
            trk[idx[id(it["A"])]][it["X"]] = it["p"]; trk[idx[id(it["D"])]][it["X"]] = it["p"]
        else: trk[idx[id(t)]][it["X"]] = it["p"]
    use = Counter((it["X"], it["p"]) for it in items if it.get("p") is not None and it["role"] != "pass")
    print(f"列車 {len(tr)}  在線 {len(items)}  駅 {len(by)}  入換 {len(shunts)}  問題 {len(problems)}")
    pc = Counter(p[0] for p in problems); print("  ", dict(pc))
    for p in problems[:25]: print("   ", p)
    for X in ("軒屋", "新犬村", "学院前", "高島", "秋田台", "犬塚", "蓮木市"):
        print(f"   {X}：", " ".join(f"{p}番線 {n}" for (x, p), n in sorted(use.items()) if x == X), "／入換", Counter(z.get("no") for z in shunts if z["X"] == X))
    os.makedirs(a.out, exist_ok=True)
    for f in os.listdir(a.day):
        if f.endswith(".json") or f.endswith(".toml"): shutil.copy(os.path.join(a.day, f), os.path.join(a.out, f))
    shutil.copy(a.config, os.path.join(a.out, os.path.basename(a.config)))
    json.dump({"番線": {str(k): v for k, v in trk.items()},
               "入換": [{"駅": z["X"], "線": f"{nm.get(z['X'], '留置線')}{z.get('no', '') if z['X'] not in ('就島', '新狛野') else ''}", "出る": z["out"], "戻る": z["back"],
                        "着いた列車": idx[id(z["A"])], "出る列車": idx[id(z["D"])], "出る番線": z["p_out"], "戻る番線": z["p_back"]} for z in shunts],
               "問題": [list(map(str, p)) for p in problems], "解き方": stat},
              open(os.path.join(a.out, "bansen.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("保存", a.out)


if __name__ == "__main__":
    main()
