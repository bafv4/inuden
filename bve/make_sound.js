// BVE6 の 5000系の走行音を書き出す（2026-11-28 本人「走行音を出せるようにしてください」）。
// 音は vehicle/vvvf_engine.js（走行音ページ・運転台ページと同じエンジン）を node で動かして作る。エンジンは変えない。
// BVE のモーター音は「速度ごとの音量・ピッチの表」で決まった音（wav のループ）を鳴らす仕組みなので、
// 速度を止めた状態のループを速度ごとに作り、速度に合わせて切り替える（ウェーブテーブルの形）。
//   力行 = P3、ブレーキ = B4（回生）。音色は走行音ページの「車内」。転動音はモーター音に入れず、Run0.wav（惰行の音）に分ける。
// 切り替えの作り（重ね方で音量が揺れないように。表から組み立てた音で確かめた）：
//   ・ループは基本波（インバータの出力周波数）の周期の整数倍、約1秒で切り、終わりの続きを頭に直線で短く重ねる。
//   ・本の分け方は plan() の説明のとおり（PLAN で選ぶ。採用中は v7）。本の分け方を変えたら、表から組み立てた音で、音量の揺れと音色の急な変わり目を
//     エンジン直接の音と比べて確かめる（2026-11-28 本人「音が階段状に上がる」「加減速時の音の上がり方・下がり方にぶつ切り感」で2回作り直した）。
// 使い方（犬電のフォルダで）： node bve/make_sound.js  → bve/out/Inuden/Vehicle5000/Sound/ に wav と表（csv）を書く。PLAN=v5 と OUT=… で試作を別のフォルダへ
'use strict';
const fs = require('fs'), path = require('path');
const { Engine } = require('../vehicle/vvvf_engine.js')();

const SR = 44100, XF = 0.05, PRE = 1.6;   // つなぎ目の重ね 0.05 秒、録る前に 1.6 秒回して落ち着かせる
const PLAN = process.env.PLAN || 'v7';   // 本の分け方。採用中は v7（2026-11-28 本人「v7 を採用」）。v3・v5・v6 は比べるために残してある
const V6 = PLAN === 'v6' || PLAN === 'v7';   // v7 は v6 の直し（下の説明）
const LOOP = V6 ? 6.0 : 1.0;   // ループの長さ [秒]。v6 は約6秒（1秒だとキャリアのランダムな揺らぎが毎秒くり返して聞こえる。実車の車両データの wav は3〜27秒）
const RS = +(process.env.RS || (PLAN === 'v3' ? 0.08 : 0.15)), XW = +(process.env.XW || 0.1), VMAX = 130, RA = +(process.env.RA || 0.02);
const OUT = process.env.OUT || path.join(__dirname, 'out', 'Inuden', 'Vehicle5000', 'Sound');
const CABIN = { model: 0, hp: 80, lp: 1960, eq: [[600, 0.8, 7], [2150, 3, -5], [2900, 1.5, 6]], gain: 1 };   // sound.html の「車内」
const NOISE = 1.0, ROLL = 0.16;   // 歯車音 100%・転動音 16%（「車内」と同じ）
const MODES = [['P', 3], ['B', -4]];
const XW6 = PLAN === 'v7' ? 2 : 4;   // v6 で隣の範囲と重ねる幅 [km/h]（実車の車両データと同じくらい）。v7 は 2（重なって聞こえる時間を短く）
const wid = b => Math.max(0.01, Math.min(XW, 0.02 * b));   // 狭く入れ替えるときの幅（低い速度では本の幅が狭いので、それに合わせて狭く）
const CARRIER = new Set(['async', 'dip', 'uni', 'off']);   // キャリアが速度で動かない形

function engine(v, notch, roll, noise) {
  const e = new Engine(SR);
  e.setPreset('inu5000'); e.setTone(CABIN); e.noise = noise; e.roll = roll; e.jointLen = 0;
  const ctl = e.control.bind(e);
  e.control = dt => { e.v = v; ctl(dt); e.v = v; };   // 速度を止める（エンジンは自分で加減速するので、毎回戻す）
  e.setNotch(notch);
  return e;
}
// その速度の形（音は出さずに、制御だけ回す）
function modeAt(v, notch) {
  const e = engine(v, notch, 0, NOISE); for (let i = 0; i < 40; i++) e.control(0.05);
  // 止まる直前・動き出しの「ぷーん」：インバータ周波数が stop.below より低い間は、キャリアがランダム変調なしの一定の高さ（5000系は 200Hz）になる
  return e.mode === 'async' && e.spread === 0 && e.p.stop && e.p.stop.type === 'step' && e.fc === e.p.stop.fc ? 'stop' : e.mode;
}

function render(v, notch, roll, noise) {
  const e = engine(v, notch, roll, noise);
  const pre = Math.round(PRE * SR), L0 = new Float32Array(pre), R0 = new Float32Array(pre); e.process(L0, R0);
  // 長さ：LOOP の前後で、頭の 0.05 秒と「その長さだけ先」の 0.05 秒がいちばんよく似る長さ（歯車音など、基本波と周期の合わない音も含めて合わせる）
  const X = Math.round(XF * SR), M = Math.round(LOOP * 1.05 * SR + 0.1 * SR), L = new Float32Array(M + X), R = new Float32Array(M + X); e.process(L, R);
  const x = new Float32Array(M + X); for (let i = 0; i < x.length; i++) x[i] = (L[i] + R[i]) / 2;
  const W = Math.round(0.05 * SR); let e0 = 0; for (let i = 0; i < W; i++) e0 += x[i] * x[i];
  let best = Math.round(LOOP * SR), br = -2;
  for (let n = Math.round((LOOP === 1 ? 0.85 : LOOP - 0.15) * SR); n <= M - W; n++) { let c = 0, e1 = 0; for (let i = 0; i < W; i += 2) { c += x[i] * x[n + i]; e1 += x[n + i] * x[n + i]; } const r = c / Math.sqrt(e0 / 2 * e1 + 1e-12); if (r > br) { br = r; best = n; } }
  const N = best, out = new Float32Array(N);
  for (let i = 0; i < N; i++) out[i] = x[i];
  // 終わりの続きを頭に重ねる。よく似ていれば直線（打ち消し合わない）、似ていなければ等パワー（雑音の重ねで小さくならない）
  for (let i = 0; i < X; i++) { const t = i / X, a = br > 0.6 ? t : Math.sin(t * Math.PI / 2), b = br > 0.6 ? 1 - t : Math.cos(t * Math.PI / 2); out[i] = x[i] * a + x[N + i] * b; }
  return { pcm: out, mode: e.mode, r: br };
}

function wav(file, pcm, gain) {
  const n = pcm.length, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVE', 8); b.write('fmt ', 12); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(SR, 24); b.writeUInt32LE(SR * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(pcm[i] * gain * 32767))), 44 + i * 2);
  fs.writeFileSync(file, b);
}

// 低い側と高い側に分ける（足すと元の音に戻る分け方）。ループの頭と終わりがつながるよう、ループを3回並べて前後から同じフィルターをかける（位相がずれない）
function split(pcm, fc) {
  const n = pcm.length, x = new Float64Array(3 * n); for (let k = 0; k < 3; k++) x.set(pcm, k * n);
  const w = 2 * Math.PI * fc / SR, al = Math.sin(w) / (2 * Math.SQRT1_2), c = Math.cos(w), a0 = 1 + al;
  const b0 = (1 - c) / 2 / a0, b1 = (1 - c) / a0, b2 = b0, a1 = -2 * c / a0, a2 = (1 - al) / a0;
  const run = arr => { let x1 = 0, x2 = 0, y1 = 0, y2 = 0; for (let i = 0; i < arr.length; i++) { const x0 = arr[i], y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2; x2 = x1; x1 = x0; y2 = y1; y1 = y0; arr[i] = y0; } };
  run(x); x.reverse(); run(x); x.reverse();
  const lo = new Float32Array(n), hi = new Float32Array(n); for (let i = 0; i < n; i++) { lo[i] = x[n + i]; hi[i] = pcm[i] - lo[i]; }
  return { lo, hi };
}
const FX = 650;   // 分ける高さ [Hz]。歯車音（34km/h で約290Hz、2倍音で約580Hz）は下、キャリア（約1,050Hz）とその周りは上

// 本の速度を決める（形が変わる所で区切る）。本は { v：録る速度, lo〜hi：鳴らす速度, wlo・whi：両端で隣と入れ替える幅, ep：等パワーで重ねるか, band }
// 止まる直前の「ぷーん」（インバータ周波数が4.5Hz未満でキャリアがランダム変調なしの200Hz）はどちらの分け方でも 1 本・ピッチ 1。
// v3（v7 の前の採用）：非同期は ±RA（2%）ごと、同期は ±RS（8%）ごとに 1 本。ピッチは 速度 ÷ その本の速度。隣とは狭い幅で入れ替える。
//   本人の評価：「ぷーん」は良い。加減速時の音の上がり方・下がり方にぶつ切り感（非同期では本来一定のキャリアが本の境目ごとに 4% 跳ぶ）。
// v4（不採用。2026-11-28 本人「悪化しました」＝ぶつ切り感が増え、音がにごる・二重に聞こえ、大きさが不自然）：非同期を 650Hz で高い側と低い側に分け、
//   高い側を 1km/h ごと・ピッチ 1 で隣と広く等パワーで重ねた。表から組み立てた音の数字は良かったが、BVE で聞くと悪かった
//   （本が鳴り始めるたびの遅れなど、BVE の鳴らし方が手元のまね方と違うと見ている。広く重ねたので、別々に録ったキャリアが二重になった）。
// v7（採用。2026-11-28 本人「v7 を採用」。v6 に「音の重なり方は不自然ですが、良くなりました」）：v6 と同じ形で、同じ範囲の2層を1回録った音から分け、隣と重ねる幅を 2km/h に。
// v6（試作。2026-11-28 本人「v5も違和感」→ 実車の車両データ E233系3000番台（ver1.072）を調べて、その作りに合わせた）：
//   ループを約6秒に。範囲（非同期は 0・5・10・16・23・30km/h で区切る、同期は約10km/h ごと）ごとに本をまとめ、隣とは 4km/h で直線で重ね、形の境目はすぐ切り替える。
//   非同期は同じ範囲に高い側（キャリア、ピッチ1）と低い側（歯車音など、ピッチを速度に比例）の2層、同期は1層。ピッチは 0km/h まで速度に比例。
// v5（試作。本人「違和感」）：公開されている車両データ（automatic9045/BveEX の E217r）と同じく本を少なくする。同期は形ごとに 1 本、非同期は高い側を 5km/h ごと・
//   ピッチ 1・境目を 1km/h で入れ替え、低い側（歯車音など）を 3 本・ピッチを速度に合わせる。1本で広い速度を受け持つ本は速度で変わる大きさを表の音量で付ける。
function plan(notch) {
  const seg = [];   // [形, 始め, 終わり]（0.25km/h 刻みで調べる）
  for (let v = 0; v <= VMAX + 1e-9; v += 0.25) { const m = modeAt(v, notch); if (seg.length && seg[seg.length - 1][0] === m) seg[seg.length - 1][2] = v; else seg.push([m, v, v]); }
  const T = [];
  const run = (list, wIn, ep) => { for (let k = 1; k < list.length; k++) { const w = wIn(list[k - 1], list[k]); list[k - 1].whi = w; list[k].wlo = w; } list.forEach(t => { t.ep = ep; T.push(t); }); return list; };
  const edges = [];   // 形の境目（どの本も同じ幅で入れ替える）
  seg.forEach(([m, a, b], si) => {
    const lo0 = si === 0 ? 0 : (seg[si - 1][2] + a) / 2, hi0 = si === seg.length - 1 ? VMAX + 10 : (b + seg[si + 1][1]) / 2;
    const at = (x, y) => Math.min(b, Math.max(a, (x + y) / 2));
    const steps = (next) => { const L = []; let x = lo0; while (x < hi0 - 1e-9) { const y = Math.min(hi0, next(x)); L.push({ v: at(x, y), lo: x, hi: y, mode: m, wlo: 0, whi: 0 }); x = y; } return L; };
    if (V6 && m !== 'stop') {
      // v6：実車の車両データ（E233系3000番台）と同じ形。範囲ごとに本をまとめ、隣とは XW6 の幅で直線で重ねる（形の境目はすぐ切り替える）。
      //   非同期は同じ範囲に 2 層（高い側＝キャリア、ピッチ 1／低い側＝歯車音など、ピッチを速度に比例）、同期は 1 層（ピッチを速度に比例）
      const CUTS = CARRIER.has(m) ? [5, 10, 16, 23, 30] : null, cut = [lo0];
      if (CUTS) CUTS.filter(c => c > lo0 + 2 && c < hi0 - 2).forEach(c => cut.push(c));
      else { const top = Math.min(hi0, VMAX), n = Math.max(1, Math.round((top - lo0) / 10)); for (let k = 1; k < n; k++) cut.push(lo0 + (top - lo0) * k / n); }
      cut.push(hi0);
      const layers = CARRIER.has(m) ? ['H', 'L'] : ['S'];
      layers.forEach(band => {
        const Lt = [];
        for (let k = 1; k < cut.length; k++) { const x = cut[k - 1], y = cut[k], vm = (x + Math.min(y, VMAX)) / 2; Lt.push({ v: Math.min(b, Math.max(a, vm)), lo: x, hi: y, mode: m, wlo: 0, whi: 0, band }); }
        run(Lt, (p, q) => Math.min(XW6, 0.5 * (p.hi - p.lo), 0.5 * (q.hi - q.lo)), false);
      });
    } else if (m === 'stop') run([{ v: (Math.max(a, lo0) + Math.min(b, hi0)) / 2, lo: lo0, hi: hi0, mode: m, fixed: true, band: 'S', wlo: 0, whi: 0 }], () => 0, false);
    else if (CARRIER.has(m) && PLAN === 'v3') run(steps(x => Math.max(x + 0.1, x * (1 + RA) / (1 - RA))).map(t => Object.assign(t, { band: 'S' })), (p, q) => wid(q.lo), false);
    else if (CARRIER.has(m)) {
      run(steps(x => x + 5).map(t => Object.assign(t, { band: 'H' })), () => 1, false);
      // 低い側は境目を少なく（4km/h と 12km/h だけ）。澄んだ歯車音どうしを重ねると位相で打ち消し合うので、境目は狭く。録る速度は受け持つ範囲の真ん中（掛け算で）
      const cut = [lo0, ...[4, 12].filter(c => c > lo0 + 1 && c < hi0 - 1), hi0], Lt = [];
      for (let k = 1; k < cut.length; k++) { const x = cut[k - 1], y = cut[k], vm = Math.sqrt(Math.max(1, x) * Math.min(y, b)); Lt.push({ v: Math.min(b, Math.max(a, vm)), lo: x, hi: y, mode: m, wlo: 0, whi: 0, band: 'L' }); }
      run(Lt, (p, q) => wid(q.lo), false);
    } else if (PLAN === 'v3') run(steps(x => Math.max(x + 1, x * (1 + RS) / (1 - RS))).map(t => Object.assign(t, { band: 'S' })), (p, q) => wid(q.lo), false);
    else { const x = lo0, y = hi0, vm = Math.sqrt(Math.max(1, x) * Math.min(y, b)); run([{ v: Math.min(b, Math.max(a, vm)), lo: x, hi: y, mode: m, wlo: 0, whi: 0, band: 'S' }], () => 0, false); }   // v5：同期は形ごとに 1 本
    if (si > 0) edges.push(lo0);
  });
  T.forEach(t => { if (edges.some(e => Math.abs(e - t.lo) < 1e-9)) t.wlo = wid(t.lo); if (edges.some(e => Math.abs(e - t.hi) < 1e-9)) t.whi = wid(t.hi); });   // 形の境目は狭く・直線で
  return T.sort((p, q) => p.lo - q.lo);
}

fs.mkdirSync(path.join(OUT, 'motor'), { recursive: true });
for (const f of fs.readdirSync(path.join(OUT, 'motor'))) if (f.endsWith('.wav')) fs.unlinkSync(path.join(OUT, 'motor', f));   // 前の本数の残りを消す
const tracks = [];   // { kind, v, lo, hi, mode, file, pcm }
for (const [kind, notch] of MODES) {
  const T = plan(notch);
  T.forEach(t => {   // 1本で広い速度を受け持つ本（止まる直前・非同期の低い側）は、速度で変わる大きさを表の音量で付ける（録った速度での大きさとの比）
    if (!t.fixed && !(PLAN !== 'v3' && (t.band === 'L' || (t.band === 'S' && t.mode !== 'off')))) return;
    const rms = v => { let r = render(v, notch, 0, NOISE).pcm; if (t.band === 'L') r = split(r, FX).lo; let e = 0; for (const x of r) e += x * x; return Math.sqrt(e / r.length); };
    const r0 = rms(t.v); t.gain = [];
    for (let v = Math.ceil(t.lo * 2) / 2; v <= Math.min(t.hi, VMAX) + 1e-9; v += v < 10 ? 0.5 : 1) t.gain.push([v, Math.min(4, rms(Math.max(v, t.lo + 0.05)) / r0)]);
  });
  const cache = {};   // v7：同じ範囲の2層（高い側・低い側）は、1回録った音から分ける（別々に録ると揺らぎが層ごとに違い、足しても元の音に戻らない）
  T.forEach((t, i) => {
    const r = PLAN === 'v7' ? (cache[t.v] = cache[t.v] || render(t.v, notch, 0, NOISE)) : render(t.v, notch, 0, NOISE), pcm = t.band === 'S' ? r.pcm : split(r.pcm, FX)[t.band === 'L' ? 'lo' : 'hi'];
    tracks.push(Object.assign(t, { kind, file: `motor/${kind}${String(i).padStart(3, '0')}_${t.band}${String(Math.round(t.v * 10)).padStart(4, '0')}.wav`, pcm, mode: t.fixed ? 'stop' : r.mode }));
  });
  process.stdout.write(`${kind} ${T.length} 本 `);
}
// 惰行の音（転動音と、トルクの抜けた歯車の音）。BVE の Run は速度でピッチと音量を変える（基準の速度は未確認）。36km/h で 1 つだけ作る
const run = render(36, 0, ROLL, NOISE).pcm;
// 大きさ：全部の本を同じ倍率にして（速度・力行とブレーキの大小はエンジンのまま）、いちばん大きい所を 0.9 にする
let peak = 0; for (const t of tracks) for (const x of t.pcm) peak = Math.max(peak, Math.abs(x));
const GAIN = 0.9 / peak;
tracks.forEach(t => wav(path.join(OUT, t.file), t.pcm, GAIN)); wav(path.join(OUT, 'Run0.wav'), run, GAIN);
console.log(`倍率 ${GAIN.toFixed(2)}（${(20 * Math.log10(GAIN)).toFixed(1)}dB）`);

// 表：行は速度、列は本（トラック）。音量は lo〜hi で 1、両端で wlo・whi の幅で隣と入れ替える（ep の本は等パワー、ほかは直線）。
// ピッチは 速度 ÷ その本の速度（0.5〜2 に抑える）。0km/h の本、止まる直前の本、非同期の高い側の本は 1。
const head = 'BveTs Motor Noise Table 1.00';
const FR = [-0.5, -0.25, 0, 0.25, 0.5];
function vol(t, v) {
  const lo = t.lo, hi = t.hi;
  if (lo > 0 && t.wlo > 0 && v < lo - t.wlo / 2) return 0;
  if (hi < VMAX + 10 - 1e-9 && t.whi > 0 && v > hi + t.whi / 2) return 0;
  if ((lo > 0 && t.wlo === 0 && v < lo) || (t.whi === 0 && hi < VMAX + 10 - 1e-9 && v > hi)) return 0;
  let g = 1;
  if (lo > 0 && t.wlo > 0 && v < lo + t.wlo / 2) { const u = (v - (lo - t.wlo / 2)) / t.wlo; g = Math.min(g, t.ep ? Math.sin(u * Math.PI / 2) : u); }
  if (t.whi > 0 && hi < VMAX + 10 - 1e-9 && v > hi - t.whi / 2) { const u = (v - (hi - t.whi / 2)) / t.whi; g = Math.min(g, t.ep ? Math.cos(u * Math.PI / 2) : 1 - u); }
  return Math.max(0, g);
}
function table(kind, what) {
  const own = tracks.filter(t => t.kind === kind), pts = new Set([0, VMAX + 10]);
  own.forEach(t => { pts.add(t.v); (t.gain || []).forEach(([v]) => pts.add(v)); [[t.lo, t.wlo], [t.hi, t.whi]].forEach(([b, w]) => { if (b > 0 && b < VMAX + 10) FR.forEach(f => pts.add(+(b + f * w).toFixed(4))); }); });
  const rows = [...pts].filter(v => v >= 0).sort((a, b) => a - b);
  const L = [head, '# ' + (what === 'vol' ? '音量' : 'ピッチ') + '（' + (kind === 'P' ? '力行' : 'ブレーキ') + '）。列はトラック番号（Sound.txt の [Motor]）', '#,' + tracks.map((_, i) => i).join(',')];
  rows.forEach(v => {
    const cells = tracks.map(t => {
      if (what === 'vol') {
        if (t.kind !== kind) return 0;
        let k = 1; if (t.gain && t.gain.length) { const G = t.gain; if (v <= G[0][0]) k = G[0][1]; else if (v >= G[G.length - 1][0]) k = G[G.length - 1][1]; else for (let j = 1; j < G.length; j++) if (v <= G[j][0]) { k = G[j - 1][1] + (G[j][1] - G[j - 1][1]) * (v - G[j - 1][0]) / (G[j][0] - G[j - 1][0]); break; } }
        return +(vol(t, v) * k).toFixed(4);
      }
      return t.v === 0 || t.fixed || t.band === 'H' ? 1 : +Math.min(2, Math.max(V6 ? 0.02 : 0.5, v / t.v)).toFixed(4);   // v6 は実車の車両データと同じく 0km/h まで速度に比例
    });
    L.push([v, ...cells].join(','));
  });
  return L.join('\r\n') + '\r\n';
}
fs.writeFileSync(path.join(OUT, 'PowerVol.csv'), table('P', 'vol'));
fs.writeFileSync(path.join(OUT, 'PowerFreq.csv'), table('P', 'freq'));
fs.writeFileSync(path.join(OUT, 'BrakeVol.csv'), table('B', 'vol'));
fs.writeFileSync(path.join(OUT, 'BrakeFreq.csv'), table('B', 'freq'));
fs.writeFileSync(path.join(OUT, 'Motor.txt'), ['[Power]', 'Volume = PowerVol.csv', 'Frequency = PowerFreq.csv', '', '[Brake]', 'Volume = BrakeVol.csv', 'Frequency = BrakeFreq.csv', ''].join('\r\n'));
fs.writeFileSync(path.join(OUT, 'tracks.json'), JSON.stringify(tracks.map(t => t.file)));   // make_bve.py が Sound.txt の [Motor] を書くのに使う
const modes = {}; tracks.forEach(t => { const k = t.kind + ':' + t.mode + ':' + t.band; (modes[k] = modes[k] || []).push(t); });
console.log(Object.entries(modes).map(([k, a]) => `${k} ${a.length}本 ${a[0].lo.toFixed(1)}〜${Math.min(VMAX, a[a.length - 1].hi).toFixed(1)}km/h`).join('\n'));
