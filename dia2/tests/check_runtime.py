"""照合：dia2 の走行時分が、これまでの net.py（legacy/src。前の src/ から移した）と同じになるか。
使い方（犬電 のフォルダで）: python dia2/tests/check_runtime.py
性能は 2.5・40・80（採用版）と 3.3・60・100（設定ファイル）の両方で、全種別・日中パターンの全経路の停車駅間を比べる。
"""
import os, sys, subprocess, json
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
from config import Config
from runtime import Runtime
sys.path.insert(0, HERE); import legacy_names    # legacy の駅名（高砂町）といまの駅名（栄町）の読みかえ

ROUTES = [("各停", "軒屋", "秋田台"), ("各停", "軒屋", "高島"), ("各停", "軒屋", "犬塚"), ("各停", "軒屋", "奥雲温泉"),
          ("急行", "軒屋", "犬塚"), ("急行", "軒屋", "蓮木市"), ("快速", "軒屋", "犬塚"), ("快速", "軒屋", "奥雲温泉"),
          ("各停", "学院前", "蓮木市"), ("各停", "新狛野", "奥雲温泉")]

def ours(perf):
    cfg = Config.load(os.path.join(os.path.dirname(HERE), "inuden.toml"))
    cfg.vehicle["start_accel"], cfg.vehicle["const_power_from"], cfg.vehicle["characteristic_from"] = perf
    rt = Runtime(cfg); out = {}
    for kind, o, d in ROUTES:
        for a, b in ((o, d), (d, o)):
            r = cfg.route(a, b); st = cfg.stop_pattern(kind, r); si = [i for i, s in enumerate(st) if s]
            for i, j in zip(si, si[1:]):
                tot, ps = rt.seg(tuple(r[i:j + 1])); out["|".join(r[i:j + 1])] = [tot, [round(p, 6) for p in ps]]
            T = rt.run(kind, r); out[f"計 {kind} {a}→{b}"] = T[-1][0]
    return out

OLD = r'''
import sys, json
sys.path.insert(0, sys.argv[1])
import net
net.A0, net.V1, net.V2 = map(float, sys.argv[2].split(","))
OLD = json.loads(sys.argv[3])          # いまの駅名 → 前の駅名（legacy_names.OLD）
o = lambda x: OLD.get(x, x)
out = {}
for key in json.loads(sys.stdin.read()):
    if key.startswith("計 "):
        _, kind, ab = key.split(" "); a, b = ab.split("→")
        r = net.route(o(a), o(b)); st = net.STOPS[kind]
        idx = [i for i, s in enumerate(r) if i in (0, len(r) - 1) or st is None or s in st]
        tot = 0
        for i, j in zip(idx, idx[1:]):
            tot += net.seg(tuple(r[i:j + 1]))[0]
            if j != len(r) - 1: tot += net.dwell(r[j])
        out[key] = tot
    else:
        tot, ps = net.seg(tuple(o(x) for x in key.split("|"))); out[key] = [tot, [round(p, 6) for p in ps]]
print(json.dumps(out, ensure_ascii=False))
'''

ok = True
for perf in ((2.5, 40, 80), (3.3, 60, 100)):
    a = ours(perf)
    env = dict(os.environ, PERF_QUIET="1", PYTHONIOENCODING="utf-8"); env.pop("PERF", None)
    p = subprocess.run([sys.executable, "-c", OLD, os.path.join(HERE, "legacy", "src"), ",".join(map(str, perf)), json.dumps(legacy_names.OLD, ensure_ascii=False)],
                       input=json.dumps(list(a), ensure_ascii=False), capture_output=True, text=True, encoding="utf-8", env=env)
    if p.returncode: print(p.stderr); sys.exit(1)
    b = json.loads(p.stdout)
    diff = [k for k in a if a[k] != b[k]]
    f = lambda s: f"{int(s)//60}:{int(s)%60:02d}"
    tot = {k: f(v) for k, v in a.items() if k.startswith("計 ") and "軒屋→" in k}
    print(f"性能 {perf}：停車駅間 {sum(1 for k in a if not k.startswith('計 '))} 区間・経路の計 {sum(1 for k in a if k.startswith('計 '))} 本を比べた。違い {len(diff)}")
    for k in diff[:5]: print("   違う", k, a[k], b[k])
    print("   ", tot)
    ok &= not diff
print("一致" if ok else "違いあり")
sys.exit(0 if ok else 1)
