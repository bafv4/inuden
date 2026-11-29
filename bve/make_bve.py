"""犬電の BVE Trainsim 6 用シナリオ（路線・車両）を書き出す。
使い方（犬電 のフォルダで）: python bve/make_bve.py [出力フォルダ（既定 bve/out）]
出力フォルダの中身を、BVE の Scenarios フォルダ（ふつうは ドキュメント\\BveTs\\Scenarios）へそのまま写すと、
シナリオ選択に「犬電 急行3017 軒屋→高島」が出る。

2026-11-28 本人「BVE6の路線・車両ファイルを作りたい」。範囲は本人の選択どおり：
  路線：本線 軒屋〜高島（19.5km・18駅）。駅・キロ程はダイヤの設定ファイル、列車は採用ダイヤ（案M）の急行3017。
  車両：5000系 4両（電動車2・付随車2）。性能は犬電の値（起動加速度3.3km/h/s、定出力60km/hから、特性域100km/hから、
        常用最大4.0km/h/s、非常4.5km/h/s、走行抵抗はダイヤと同じ式）。
  作り込み：走れる最小限。景色は自作の簡単な箱（レール・道床・ホーム・停止位置目標）、保安装置なし。音は bve/make_sound.js が書く（node が要る）。
書式は公式（https://bvets.net/jp/edit/formats/）の各ページと、公開されている車両データの実例（性能ファイルに見出し行がないこと、
性能テーブルの書き方）に合わせた。BVE6 本体での動作は、この機械に BVE6 が無いため確かめていない。
"""
import os, sys, struct, zlib, math, json

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "dia2"))

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "out")
SC = os.path.join(OUT, "Inuden")                 # シナリオの中身はこのフォルダに入れる
ROUTE = os.path.join(SC, "Route"); VEH = os.path.join(SC, "Vehicle5000")

# ---------------------------------------------------------------- 列車（採用ダイヤの急行3017）
DAY = os.path.join(ROOT, "dia2", "out", "thinM", "joint_b")
FIRST, LAST = "軒屋", "高島"
def load_train():
    from publish import Day
    cfgs = [f for f in os.listdir(DAY) if f.endswith(".toml")]
    D = Day(DAY, os.path.join(DAY, cfgs[0]))
    t = next(x for x in D.pv if D.no[id(x)] == "3017")
    km = dict(D.MAIN)
    route = t.route[: t.route.index(LAST) + 1]
    return [(x, km[x], t.times[x][0], t.times[x][1], bool(t.times[x][2])) for x in route]

# 下りの本線で、ホームが進行方向の右にある駅（配線図：学院前・高島は外側の2線が本線で、島式ホームが内側。ほかの駅は左）
RIGHT_SIDE = {"学院前", "高島"}
ORIGIN = 200.0          # 軒屋の停止位置の距離程 [m]（手前に線路を少し伸ばすため）
GAUGE = 1.435           # 軌間（車両寸法の表）
CARS = 4; CAR_LEN = 18.0

def hms(t):
    t = int(round(t)); return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"

def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f: f.write(text)

# ---------------------------------------------------------------- ストラクチャー（DirectX .x テキスト形式の箱）
def x_file(boxes):
    """boxes: [(x0,x1,y0,y1,z0,z1,(r,g,b))]。裏面も見えるよう、面は両回りで入れる。色は自発光（光の向きに左右されない）"""
    mats = []; V = []; F = []; FM = []
    for (x0, x1, y0, y1, z0, z1, col) in boxes:
        if col not in mats: mats.append(col)
        mi = mats.index(col); b = len(V)
        V += [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
        quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        for q in quads:
            a, c, d, e = (b + i for i in q)
            for tri in ((a, c, d), (a, d, e), (a, d, c), (a, e, d)):
                F.append(tri); FM.append(mi)
    L = ["xof 0302txt 0032", "Mesh {", f" {len(V)};"]
    L += [f" {x:.4f};{y:.4f};{z:.4f};" + ("," if i < len(V) - 1 else ";") for i, (x, y, z) in enumerate(V)]
    L += [f" {len(F)};"] + [f" 3;{a},{b},{c};" + ("," if i < len(F) - 1 else ";") for i, (a, b, c) in enumerate(F)]
    L += [" MeshMaterialList {", f"  {len(mats)};", f"  {len(FM)};", "  " + ",".join(map(str, FM)) + ";;"]
    for (r, g, b) in mats:
        L += ["  Material {", f"   {r:.3f};{g:.3f};{b:.3f};1.000;;", "   0.000;", "   0.000;0.000;0.000;;", f"   {r * .8:.3f};{g * .8:.3f};{b * .8:.3f};;", "  }"]
    L += [" }", "}", ""]
    return "\n".join(L)

def structures():
    g = GAUGE / 2; rail = (0.78, 0.78, 0.80); tie = (0.42, 0.36, 0.30); ballast = (0.45, 0.45, 0.47)
    S = {}
    # 線路 5m：レール2本（頭頂面が y=0）と枕木（0.625m おき）
    track = [(-g - 0.035, -g + 0.035, -0.15, 0.0, 0, 5, rail), (g - 0.035, g + 0.035, -0.15, 0.0, 0, 5, rail)]
    track += [(-1.1, 1.1, -0.30, -0.15, z, z + 0.2, tie) for z in (0.0, 0.625, 1.25, 1.875, 2.5, 3.125, 3.75, 4.375)]
    S["track"] = track
    S["ballast"] = [(-1.8, 1.8, -0.45, -0.30, 0, 25, ballast), (-3.4, 3.4, -0.62, -0.45, 0, 25, (0.30, 0.34, 0.26))]   # 道床と路盤
    # ホーム（長さ 80m：4両 72m と前後の余裕。高さはレール面から 1.10m）。左と右
    pl = (0.70, 0.70, 0.68); edge = (0.95, 0.82, 0.25)
    S["platformL"] = [(-5.4, -1.55, -0.6, 1.10, -78, 2, pl), (-1.95, -1.75, 1.10, 1.115, -78, 2, edge)]
    S["platformR"] = [(1.55, 5.4, -0.6, 1.10, -78, 2, pl), (1.75, 1.95, 1.10, 1.115, -78, 2, edge)]
    # 停止位置目標（4両）。柱と黄色い板
    sign = [(-0.04, 0.04, 1.1, 2.6, -0.04, 0.04, (0.3, 0.3, 0.3)), (-0.25, 0.25, 2.6, 3.0, -0.02, 0.02, (1.0, 0.85, 0.1))]
    S["stopL"] = [(x0 - 2.3, x1 - 2.3, y0, y1, z0, z1, c) for (x0, x1, y0, y1, z0, z1, c) in sign]
    S["stopR"] = [(x0 + 2.3, x1 + 2.3, y0, y1, z0, z1, c) for (x0, x1, y0, y1, z0, z1, c) in sign]
    # 架線柱（50m おき。右側）
    S["pole"] = [(3.2, 3.4, -0.4, 7.0, 0, 0.2, (0.55, 0.55, 0.55)), (-2.2, 3.4, 6.6, 6.8, 0, 0.2, (0.55, 0.55, 0.55))]
    return S

# ---------------------------------------------------------------- 路線
def route(ST):
    S = structures()
    for k, boxes in S.items(): write(os.path.join(ROUTE, "Structures", k + ".x"), x_file(boxes))
    write(os.path.join(ROUTE, "Structure.txt"), "BveTs Structure List 2.00:utf-8\n" + "".join(f"{k},Structures\\{k}.x\n" for k in S))
    # 停車場リスト
    rows = []
    for i, (n, km, arr, dep, stop) in enumerate(ST):
        if not stop: a, d, w = "p", hms(dep), 0
        elif i == 0: a, d, w = hms(dep - 30), hms(dep), 30
        elif i == len(ST) - 1: a, d, w = hms(arr), "t", 30
        else: a, d, w = hms(arr), hms(dep), int(round(dep - arr))
        jump = hms((dep if dep is not None else arr) - 90)
        rows.append(f"{n}, {n}, {a}, {d}, {w}, {jump}, 0, 10, 0.5, , , 0, 0")
    write(os.path.join(ROUTE, "Station.txt"), "BveTs Station List 2.00:utf-8\n# 停車場名, 表示名, 到着（p＝通過）, 出発・通過（t＝終着）, 停車時間, ジャンプ時の時刻, 出発信号, 降車時間, 乗車率, 到着音, 発車音, 再開閉の確率, 挟まる時間\n" + "\n".join(rows) + "\n")
    # マップ
    end = ORIGIN + ST[-1][1] * 1000 + 300
    M = ["BveTs Map 2.02:utf-8",
         "# 犬電 本線 軒屋〜高島（下り）。距離程 = " + f"{ORIGIN:.0f}m + キロ程。曲線・勾配・信号は入れていない（走れる最小限）",
         "Structure.Load('Structure.txt');", "Station.Load('Station.txt');", "",
         "0;", f"Curve.SetGauge({GAUGE});", "SpeedLimit.Begin(120);",
         "Repeater['track'].Begin0(0, 3, 5, 5, 'track');", "Repeater['ballast'].Begin0(0, 3, 25, 25, 'ballast');", "Repeater['pole'].Begin0(0, 3, 50, 50, 'pole');", ""]
    for (n, km, arr, dep, stop) in ST:
        d = ORIGIN + km * 1000; side = "R" if n in RIGHT_SIDE else "L"
        M += [f"{d:.1f};  # {n}（{km:.1f}km・{'停車' if stop else '通過'}）",
              f"Station['{n}'].Put({1 if side == 'R' else -1}, -5, 3);",
              f"Structure['platform{side}'].Put0(0, 3, 5);"]
        if stop: M.append(f"Structure['stop{side}'].Put0(0, 3, 5);")
        M.append("")
    M += [f"{end:.1f};", "Repeater['track'].End();", "Repeater['ballast'].End();", "Repeater['pole'].End();", ""]
    write(os.path.join(ROUTE, "Map.txt"), "\n".join(M))

# ---------------------------------------------------------------- 車両（5000系 4両）
MASS_M, MASS_T, NM, NT, KM, KT = 32000.0, 28000.0, 2, 2, 0.1, 0.05       # 質量は仮（仕様に記載なし）。慣性係数は BVE の既定値
A0, V1, V2, BMAX, EB = 3.3, 60.0, 100.0, 4.0, 4.5
RES = (13.0, 0.15, 0.0024)
def veh():
    inert = NM * MASS_M * (1 + KM) + NT * MASS_T * (1 + KT)      # 慣性を含めた質量 [kg]
    fmax = inert * A0 / 3.6 / NM                                   # P3 の電動車1両あたりの引張力 [N]（走行抵抗はBVEが別に引く）
    bforce = inert * BMAX / 3.6 / NM                               # 常用最大の回生ブレーキ力（電動車1両あたり。全電気ブレーキ）
    speeds = list(range(0, 131, 5))
    def pf(p, v):
        f = fmax * p / 3
        return f if v <= V1 else (f * V1 / v if v <= V2 else f * V1 * V2 / (v * v))
    def pc(p, v): return 250.0 * p / 3 * (1 if v <= V2 else V2 / v)   # 主電動機電流 [A]（仮）
    tbl = lambda name, rows: "BveTs Vehicle Performance Table 2.01:utf-8\n# " + name + "\n" + "\n".join(rows) + "\n"
    N = os.path.join(VEH, "Notch")
    write(os.path.join(N, "PowerForce.csv"), tbl("力行の引張力 [N]（電動車1両あたり）。列は P1・P2・P3", [f"{v}, " + ", ".join(f"{pf(p, v):.0f}" for p in (1, 2, 3)) for v in speeds]))
    write(os.path.join(N, "PowerCurrent.csv"), tbl("力行の主電動機電流 [A]（仮）", [f"{v}, " + ", ".join(f"{pc(p, v):.1f}" for p in (1, 2, 3)) for v in speeds]))
    write(os.path.join(N, "PowerNoLoad.csv"), tbl("無負荷電流 [A]", ["0, 1, 1, 1"]))
    write(os.path.join(N, "PowerParams.csv"), tbl("進段パラメーター。列は P1・P2・P3", [
        "BreakerDelay_On, 0, 0, 0", "BreakerDelay_Off, 0, 0, 0", "ResetTime, 0, 0, 0", "CurrentReducingTime, 0, 0, 0",
        "JerkRegulation_Up, 300, 300, 300", "JerkRegulation_Down, 600, 600, 600",
        "RequiredNotch_Up, 2, 3, 4", "RequiredNotch_Down, 0, 1, 2", "StepDelay_Up, 0, 0, 0", "StepDelay_Down, 0, 0, 0",
        "CurrentLimitingValue_Empty, 0, 0, 0", "CurrentLimitingValue_Full, 0, 0, 0"]))
    bv = [0, 1, 2, 3] + list(range(5, 131, 5))
    bf = lambda v: bforce * min(1.0, v / 2.0)                       # 停止の直前まで回生（5000系は全電気ブレーキ）
    write(os.path.join(N, "BrakeForce.csv"), tbl("回生ブレーキ力 [N]（電動車1両あたり・常用最大）", [f"{v}, {bf(v):.0f}" for v in bv]))
    write(os.path.join(N, "BrakeCurrent.csv"), tbl("回生の主電動機電流 [A]（仮）", [f"{v}, {250.0 * min(1.0, v / 2.0):.1f}" for v in bv]))
    write(os.path.join(N, "BrakeNoLoad.csv"), tbl("無負荷電流 [A]", ["0, 1"]))
    write(os.path.join(N, "BrakeParams.csv"), tbl("進段パラメーター（電気ブレーキ）", [
        "BreakerDelay_On, 0", "BreakerDelay_Off, 0", "ResetTime, 0", "CurrentReducingTime, 0", "JerkRegulation_Up, 400", "JerkRegulation_Down, 600",
        "RequiredNotch_Up, 2", "RequiredNotch_Down, 0", "StepDelay_Up, 0", "StepDelay_Down, 0", "CurrentLimitingValue_Empty, 0", "CurrentLimitingValue_Full, 0"]))
    write(os.path.join(N, "Notch.txt"), "\n".join(["[Power]", "Force = PowerForce.csv", "MaxForce = PowerForce.csv", "Current = PowerCurrent.csv", "MaxCurrent = PowerCurrent.csv", "NoLoadCurrent = PowerNoLoad.csv", "Params = PowerParams.csv", "",
        "[Brake]", "Force = BrakeForce.csv", "MaxForce = BrakeForce.csv", "Current = BrakeCurrent.csv", "MaxCurrent = BrakeCurrent.csv", "NoLoadCurrent = BrakeNoLoad.csv", "Params = BrakeParams.csv", ""]))
    # ブレーキ：電気指令式。常用最大で BC 440kPa（空車）、非常はその 4.5/4.0 倍。制輪子の摩擦係数は速度によらず 0.3（簡単のため）
    mu, pmax = 0.30, 440000.0
    area = ((NM * MASS_M * (1 + KM) + NT * MASS_T * (1 + KT)) / (NM + NT)) * (BMAX / 3.6) / (mu * pmax)   # A = (1+k)ma/(μp)（公式の解説の式）
    rates = [0] + [round(i / 6, 4) for i in range(1, 7)] + [round(EB / BMAX, 4)]
    mt = (NM * MASS_M + NT * MASS_T) / 1000.0                       # 編成の質量 [t]
    rr = (RES[2] * mt, RES[1] * mt, RES[0] * mt)                    # BVE の FR = a·v² + b·v + c [N]。ダイヤの式（N/t）に編成の質量を掛けた
    P = ["BveTs Vehicle Parameters 2.01:utf-8", "# 犬電 5000系 4両（電動車2・付随車2）。質量は仮", "FirstCar = T", "LoadCompensating = false", "",
         "[OneLeverCab]", "PowerNotchCount = 3", "BrakeNotchCount = 6", "MotorBrakeNotch = 1", "AtsCancelNotch = 1",
         "ReverserText = 後,切,前", "PowerText = N,P1,P2,P3", "BrakeText = N,B1,B2,B3,B4,B5,B6,非常", "",
         "[MainCircuit]", "RegenerationLimit = 0.5", "LeverDelay = 0.3", "BrakePriority = true", "",
         # 空転・滑走の再粘着制御（2026-11-28 本人「途中でノッチを変えると音の高さが激しく上下する」）。書かないと再粘着制御が無く、
         # 段を変えて力が急に変わったときの空転・滑走が戻らない（BVE のモーター音は軸の回る速さで高さが決まると見ている）。値は実車の車両データ（E233系3000番台）と同じ考え方で、
         # 基準速度の加速度・減速度は犬電の最大（起動 3.3・非常 4.5km/h/s）より少し大きく
         "[PowerReAdhesion]", "SlipVelocity = 3", "SlipAcceleration = 10", "BalanceAcceleration = -5", "HoldingTime = 0.05",
         "ReferenceAcceleration = 4", "ReferenceDeceleration = 6", "CurrentDecrease = 2000", "CurrentIncrease = 2000", "",
         "[BrakeReAdhesion]", "SlipVelocity = 15", "SlipDeceleration = 20", "BalanceDeceleration = 0", "HoldingTime = 0",
         "ReferenceDeceleration = 6", "BcReleaseSpeed = 700", "BcApplySpeed = 700", "",
         "[Ecb]", f"MaximumPressure = {pmax:.0f}", "PressureRates = " + ", ".join(str(r) for r in rates), "LeverDelay = 0.2", "",
         "[AirSupplement]", f"MaximumPressure = {pmax:.0f}", "RegenerationLimit = 0.5", f"ShoeFriction = {mu}", "",
         "[BcServo]", "",
         "[Brake]", f"PistonArea = {area:.4f}", f"ShoeFriction = {mu}, 0, 0", "",
         "[Compressor]", "LowerPressure = 784000", "UpperPressure = 882000", "",
         "[Dynamics]", f"MotorcarWeight = {MASS_M:.0f}", f"TrailerWeight = {MASS_T:.0f}", f"MotorcarCount = {NM}", f"TrailerCount = {NT}",
         f"MotorcarInertiaFactor = {KM}", f"TrailerInertiaFactor = {KT}", f"CarLength = {CAR_LEN}",
         f"RunningResistanceFactor = {rr[0]:.4f}, {rr[1]:.3f}, {rr[2]:.1f}", "",
         "[Passengers]", "Capacity = 125", "",
         "[Door]", "CloseTime = 4", "",
         "[ViewPoint]", "X = -0.6", "Y = 2.35", "Z = -1.2", ""]
    write(os.path.join(VEH, "Parameters.txt"), "\n".join(P))
    panel()
    sound()
    write(os.path.join(VEH, "Vehicle.txt"), "BveTs Vehicle 2.00:utf-8\nPerformanceCurve = Notch\\Notch.txt\nParameters = Parameters.txt\nPanel = Panel\\Panel.txt\nSound = Sound\\Sound.txt\nMotorNoise = Sound\\Motor.txt\n")
    return fmax, bforce, area

# ---------------------------------------------------------------- 運転台パネル（2026-11-28 本人「運転台のデザインを今決めているものに合わせてください」）
# 絵は運転台ページ（vehicle/cab_analog.html#inu5000、グラスコックピット）から bve/panel_export.js が書き出した bve/assets/panel5000/ の画像と layout.json。
# ページを直したら、python bve/save_server.py を起動し、ページで panel_export.js を走らせて取り直す。
# 画像は縦横とも 2 の累乗（BVE6 では、そうでないと縮められて位置がずれた）。透明は PNG のアルファ（TransparentColor は効かなかった）。
def png(path, w, h, px):
    raw = b"".join(b"\x00" + bytes(px[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))

ASSET = os.path.join(HERE, "assets", "panel5000")
FAST = ["NaturalFreq = 100", "DampingRatio = 1"]   # 針の揺れの遅れをなくす（100 は公開されている車両データの例と同じ値）（液晶なので値どおりにすぐ動く。2026-11-28 本人「計器の表示に若干の遅れ」）
MASK_L = 2500   # 棒の幕（BVE の針）の回転の中心から幕までの長さ [px]。遠いほど、幕がまっすぐ上下に動く。中心はパネルの中に置く（外に置くと描かれなかった）。Location は整数で書く（小数だと BVE6 が読めない）
def panel():
    import shutil
    D = os.path.join(VEH, "Panel"); os.makedirs(D, exist_ok=True)
    for f in os.listdir(D): os.remove(os.path.join(D, f))
    lay = json.load(open(os.path.join(ASSET, "layout.json"), encoding="utf-8"))
    for f in os.listdir(ASSET):
        if f.endswith(".png"): shutil.copy(os.path.join(ASSET, f), D)
    r = lambda v: int(round(v))
    ox, oy = lay["origin"]
    L = ["BveTs Instrument Panel 2.01:utf-8",
         "# 5000系（グラスコックピット）。絵は運転台ページ（vehicle/cab_analog.html）から書き出したもの。窓は透明",
         "# 動く部品：速度計の針と数字、ハンドル位置、MR・BC とモーター電流の棒（幕で隠す）、戸閉の灯、携帯時計の針、マスコンの握り。",
         "# ATC の許容・予告、表示灯、運転支援の画面は BVE の状態量に無いので、消えた形で描いてある",
         "[This]", "Resolution = 2400", "Left = 0", "Top = 0", f"Right = {lay['base']['right']}", f"Bottom = {lay['base']['bottom']}", "DaytimeImage = base.png",
         f"Center = {r(ox)}, 1040", f"Origin = {r(ox)}, {r(oy)}", ""]
    # 棒（MR・BC・モーター電流）：下地に棒をいっぱいに描き、棒の色の無い所を「幕」で隠す。幕は遠くに回転の中心を置いた針で、値に合わせてほぼまっすぐ上下に動く。
    # 幕の上に、棒の所だけ穴をあけた下地の切り抜き（cover.png）を重ねて、幕のはみ出しを隠す。
    m = 14
    for i, b in enumerate(lay["bars"]):
        H = b["y1"] - b["y0"]; BW = (b["x1"] - b["x0"]) + 2 * m; iw, ih = 256, 4096
        px = bytearray([0, 0, 0, 0] * (iw * ih)); col = bytes(int(b["color"][j:j + 2], 16) for j in (1, 3, 5)) + b"\xff"
        for y in range(int(math.ceil(BW))):
            for x in range(iw - 1 - int(math.ceil(H)) - 4, iw): k = (y * iw + x) * 4; px[k:k + 4] = col   # 上下に 2px ずつ余分に（丸めで棒の端が細く見えないように）
        name = f"mask{i}.png"; png(os.path.join(D, name), iw, ih, px)
        # 針は左向き（270°）。回転の中心は棒の右 MASK_L、幕は画像の上の端（中心から MASK_L）で、画像の右の端が棒の上の端に当たる
        d = math.degrees(H / MASK_L)
        a0, a1 = (270, 270 + d) if b["dir"] == "up" else (270 - d, 270)
        L += ["[Needle]", f"Subject = {b['subject']}", f"Location = {r(b['x0'] - m + MASK_L)}, {r(b['y0'] - 2)}", f"DaytimeImage = {name}", f"Origin = {iw - 1}, {MASK_L}",
              f"Layer = {b['layer']}", f"Radius = {MASK_L}", f"InitialAngle = {a0:.4f}", f"LastAngle = {a1:.4f}", f"Minimum = {b['min']}", f"Maximum = {b['max']}", "StopPin = True"] + FAST + [""]
    for it in lay["items"]:
        if it["t"] == "lamp":
            L += ["[PilotLamp]", f"Subject = {it['subject']}", f"Location = {r(it['x'])}, {r(it['y'])}", f"DaytimeImage = {it['img']}", f"Layer = {it['layer']}", ""]
        elif it["t"] == "number":
            L += ["[DigitalNumber]", f"Subject = {it['subject']}", f"Location = {r(it['x'])}, {r(it['y'])}", f"DaytimeImage = {it['img']}", f"Layer = {it['layer']}", f"Interval = {it['interval']}", ""]
        else:
            L += ["[Needle]", f"Subject = {it['subject']}", f"Location = {r(it['x'])}, {r(it['y'])}", f"DaytimeImage = {it['img']}", f"Origin = {it['ox']}, {it['oy']}", f"Layer = {it['layer']}",
                  f"Radius = {it['radius']}", f"InitialAngle = {it['a0']}", f"LastAngle = {it['a1']}", f"Minimum = {it['min']}", f"Maximum = {it['max']}"] + ([] if it.get("nostop") else ["StopPin = True"]) + FAST + [""]
    write(os.path.join(D, "Panel.txt"), "\n".join(L))

# ---------------------------------------------------------------- 音（2026-11-28 本人「走行音を出せるようにしてください」）
def sound(veh=None, plan="v7"):
    """インバータ音・歯車音（モーター音）と惰行の転動音。wav と速度ごとの表は bve/make_sound.js（vehicle/vvvf_engine.js を node で動かす）が書く。
    plan：本の分け方（make_sound.js の説明。採用中は v7。2026-11-28 本人「v7 を採用」）"""
    import subprocess
    veh = veh or VEH
    subprocess.run(["node", os.path.join(HERE, "make_sound.js")], check=True, stdout=subprocess.DEVNULL, env=dict(os.environ, PLAN=plan, OUT=os.path.join(veh, "Sound")))
    tracks = json.load(open(os.path.join(veh, "Sound", "tracks.json"), encoding="utf-8"))
    L = ["BveTs Vehicle Sound 3.01:utf-8", f"# 5000系（日立 H2I-3）の車内の音（本の分け方 {plan}）。モーター音は速度ごとのループ（v3 は約1秒、v6・v7 は約6秒）で、表（Motor.txt）が速度に合わせて切り替える",
         "[Run]", "0 = Run0.wav", "", "[Motor]"] + [f"{i} = {f}" for i, f in enumerate(tracks)] + [""]
    write(os.path.join(veh, "Sound", "Sound.txt"), "\n".join(L))

# 音の試作：同じ車両で音だけを試作にした車両と、それを使うシナリオを並べて書く（採用中の Vehicle5000 の音は上書きしない）
TRIALS = []   # 例：[("Vehicle5000s", "v6", "Inuden_3017_s.txt")]。v6・v7 を並べて聞き比べ、v7 を採用したので今は空
def trial(ST):
    import shutil
    for name, plan, sc in TRIALS:
        d = os.path.join(SC, name)
        if os.path.isdir(d): shutil.rmtree(d)
        shutil.copytree(VEH, d, ignore=shutil.ignore_patterns("Sound"))
        sound(d, plan); scenario(ST, sc, name, f"（音の試作 {plan}）")

# ---------------------------------------------------------------- シナリオ
def scenario(ST, name="Inuden_3017.txt", veh="Vehicle5000", note=""):
    write(os.path.join(OUT, name), "\n".join(["BveTs Scenario 2.00:utf-8", f"Title = 犬電 急行3017 {FIRST}→{LAST}{note}", "Image =",
        "Route = Inuden\\Route\\Map.txt", "RouteTitle = 犬電 本線（軒屋〜高島）", f"Vehicle = Inuden\\{veh}\\Vehicle.txt", f"VehicleTitle = 犬電 5000系 4両{note}",
        "Author =", f"Comment = 採用ダイヤ（案M）の急行3017。{FIRST} {hms(ST[0][3])}発、{LAST} {hms(ST[-1][2])}着。信号・曲線なし{note}", ""]))

if __name__ == "__main__":
    ST = load_train()
    route(ST); fmax, bforce, area = veh(); scenario(ST)
    trial(ST)
    print(f"書き出し {OUT}：{len(ST)}駅（停車 {sum(s[4] for s in ST)}）、{hms(ST[0][3])}発 → {hms(ST[-1][2])}着")
    print(f"P3 の引張力 {fmax / 1000:.1f}kN/電動車、常用最大の回生 {bforce / 1000:.1f}kN/電動車、PistonArea {area:.4f}m²")
