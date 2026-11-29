// 運転台ページ（vehicle/cab_analog.html#inu5000、グラスコックピット）の絵から、BVE6 の運転台パネルの画像と配置を書き出す。
// 2026-11-28 本人「運転台のデザインを今決めているものに合わせてください」。
// 使い方：python bve/save_server.py を起動しておき、運転台ページを #inu5000 で開いて、このファイルの中身をページで走らせる
//   （例：開発者ツールのコンソールに貼る。Claude はブラウザの javascript_tool で読み込んで走らせた）。
//   画像と layout.json が bve/assets/panel5000/ に保存され、python bve/make_bve.py が Panel.txt に組む。
// 画像の決まり：縦横とも 2 の累乗（BVE6 では、そうでないと縮められて位置がずれた）。透明は PNG のアルファ。
// 座標：ページの SVG（1600×900）を S 倍した点がパネルの点（パネル画像 4096×2048 の左上がページの左上）。
// 動く部品（BVE の状態量で動かす）：速度計の針と数字、ハンドル位置、圧力（MR・BC）とモーター電流の棒、戸閉の灯、携帯時計の針、マスコンの握り。
// 動かさない部品：ATC の許容・予告と外周の点、表示灯（ATC・EB など）、運転支援の画面（BVE の状態量に無い・保安装置なし）。消えた状態で描く。
(async () => {
  const S = 2, SAVE = 'http://127.0.0.1:8772/';
  const NS = 'http://www.w3.org/2000/svg';
  const root = document.getElementById('cab');
  const OFF = '#1E2022', CREAM = '#F5F1E9', SUB = '#A9A7A2', COAL = '#35383B', RED = '#FF4B3E', AMB = '#FFA62B', BLUE = '#5FB4FF';
  const HP = ['非常', 'B6', 'B5', 'B4', 'B3', 'B2', 'B1', 'N', 'P1', 'P2', 'P3'];
  const pow2 = n => { let p = 1; while (p < n) p *= 2; return p; };
  const layout = { S, items: [] };

  // ---------------- 字の形：Google Fonts の字の形を、使う字の分だけ data URL にして SVG に埋める（img に描く SVG は外のファイルを読めないため）
  const cssUrl = [...document.querySelectorAll('link[rel=stylesheet]')].map(l => l.href).find(h => h.includes('fonts.googleapis.com'));
  const cssText = await (await fetch(cssUrl)).text();
  const faces = cssText.split('@font-face').slice(1).map(b => ({ family: (b.match(/font-family:\s*'([^']+)'/) || [])[1], weight: (b.match(/font-weight:\s*(\d+)/) || [])[1], url: (b.match(/url\(([^)]+)\)/) || [])[1], range: (b.match(/unicode-range:\s*([^;]+);/) || [])[1] }));
  const inRange = (cp, range) => !range || range.split(',').some(r => { r = r.trim().replace('U+', ''); const [a, b] = r.includes('-') ? r.split('-') : [r, r]; return cp >= parseInt(a, 16) && cp <= parseInt(b, 16); });
  const fontCache = {};
  async function fontCss(text) {
    const cps = [...new Set([...text].map(c => c.codePointAt(0)))];
    let out = '';
    for (const f of faces) {
      if (!f.url || !cps.some(cp => inRange(cp, f.range))) continue;
      if (!fontCache[f.url]) { const buf = await (await fetch(f.url)).arrayBuffer(); let s = ''; const u = new Uint8Array(buf); for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); fontCache[f.url] = 'data:font/woff2;base64,' + btoa(s); }
      out += `@font-face{font-family:'${f.family}';font-weight:${f.weight};src:url(${fontCache[f.url]}) format('woff2');unicode-range:${f.range}}`;
    }
    return out;
  }
  const STYLE = `svg{font-family:"Zen Kaku Gothic New","Noto Sans JP",sans-serif} .gscr{font-family:"BIZ UDPGothic","Noto Sans JP",sans-serif} .gscr .n{font-family:"Barlow Semi Condensed","BIZ UDPGothic",sans-serif} .num{font-family:"IBM Plex Mono",monospace} .tbd{fill:none;stroke:#9aa1a7;stroke-width:1.5;stroke-dasharray:6 5}`;

  // ---------------- SVG の文字列を PNG にする
  async function raster(svgText, w, h, cw, ch, post) {
    const style = `<style>${await fontCss(svgText.replace(/<[^>]+>/g, ''))}${STYLE}</style>`;
    const full = svgText.replace(/^<svg([^>]*)>/, `<svg$1>${style}`);
    const img = new Image(); img.src = URL.createObjectURL(new Blob([full], { type: 'image/svg+xml' }));
    await img.decode(); await new Promise(r => setTimeout(r, 300));
    const c = document.createElement('canvas'); c.width = cw || pow2(w); c.height = ch || pow2(h);
    const g = c.getContext('2d'); g.drawImage(img, 0, 0, w, h); g.clearRect(0, 0, 0, 0); g.drawImage(img, 0, 0, w, h);   // 字の形の読み込み待ちのため、念のため2回描く
    if (post) post(g);
    URL.revokeObjectURL(img.src); return c;
  }
  async function save(name, canvas) {
    const blob = await new Promise(r => canvas.toBlob(r, 'image/png'));
    const res = await fetch(SAVE + name, { method: 'POST', body: blob }); if (!res.ok) throw new Error('保存できない ' + name);
  }
  const ser = el => new XMLSerializer().serializeToString(el);

  // ---------------- ページの座標
  const toRoot = el => root.getScreenCTM().inverse().multiply(el.getScreenCTM());
  const pt = (m, x, y) => { const p = new DOMPoint(x, y).matrixTransform(m); return [p.x, p.y]; };
  const scr = [...root.querySelectorAll('svg.gscr')];   // [メイン, サブ]
  const MM = toRoot(scr[0].querySelector('g'));        // メイン画面の中（1280×720）→ ページ
  const k = MM.a;                                      // 画面の中の 1 → ページの k
  const inner2px = (x, y) => pt(MM, x, y).map(v => v * S);

  // ---------------- 画面の中身（動かない形）
  const P = (s, attrs) => { const e = document.createElementNS(NS, s); for (const a in attrs) e.setAttribute(a, attrs[a]); return e; };
  function staticMain(noBars) {   // noBars：棒を地の色で描く（上かけ用。穴のふちに棒の色が残らないように）
    const g = P('g', {}); g.innerHTML = scr[0].querySelector('g').innerHTML;
    const q = s => [...g.querySelectorAll(s)];
    q('path').forEach(e => { if ((e.getAttribute('d') || '').startsWith('M-7 20')) e.remove(); });            // 速度計の針
    q('text').forEach(e => { const fs = e.getAttribute('font-size'); if (fs === '104' || fs === '70' || fs === '30') e.remove(); if (e.getAttribute('x') === '352' && e.getAttribute('y') === '126') e.remove();
      if (e.textContent === '許容' || e.textContent === '予告') e.setAttribute('fill', '#3a3c3e'); });
    q('circle').forEach(e => { if (e.getAttribute('r') === '11') { if (e.getAttribute('fill') === '#FFD83A') e.remove(); else { e.setAttribute('r', '6'); e.setAttribute('fill', OFF); } } if (e.getAttribute('r') === '88') e.setAttribute('stroke', COAL); });
    q('rect').forEach(e => {
      const x = e.getAttribute('x'), w = e.getAttribute('width'), f = e.getAttribute('fill');
      if (w === '64' && (f === RED || f === '#fff')) { e.setAttribute('y', 134); e.setAttribute('height', 372); if (noBars) e.setAttribute('fill', OFF); }   // 圧力の棒はいっぱいに描き、上を BVE の幕で隠す
      if (x === '320' && w === '64' && (f === BLUE || f === AMB)) e.remove();
      if (x === '1144') e.setAttribute('fill', OFF);
      if (w === '199') e.setAttribute('fill', OFF);
      if ((w === '800' || w === '424') && (f === AMB || f === RED)) e.remove();
    });
    q('text').forEach(e => { if (e.getAttribute('x') === '1200') { e.setAttribute('fill', '#8b8d8f'); e.removeAttribute('font-weight'); } if (e.getAttribute('font-size') === '25' && e.getAttribute('fill') === '#000') { e.setAttribute('fill', '#6f7173'); e.removeAttribute('font-weight'); } });
    const off = q('rect').find(e => e.getAttribute('x') === '320' && e.getAttribute('fill') === OFF);   // モーター電流：上の半分は青、下の半分は橙をいっぱいに
    off.after(P('rect', { x: 320, y: 134, width: 64, height: 186, fill: noBars ? OFF : BLUE }), P('rect', { x: 320, y: 320, width: 64, height: 186, fill: noBars ? OFF : AMB }));
    q('text').forEach(e => { if (e.textContent === 'km/h' && e.getAttribute('font-size') === '20') e.remove(); });   // km/h は真ん中の丸（BVE で針の上に重ねる）に入れる
    return g;
  }
  function staticSub() {
    const g = P('g', {}); g.innerHTML = scr[1].querySelector('g').innerHTML;
    const kids = [...g.children]; let keep = true;
    kids.forEach((e, i) => { if (i >= 7 && !(e.textContent || '').startsWith('編成') && keep) e.remove(); else if ((e.textContent || '').startsWith('編成')) keep = false; });
    const note = P('text', { x: 640, y: 330, 'font-size': 28, fill: SUB, 'text-anchor': 'middle' }); note.textContent = '運転支援の表示は、BVE 版では出していません'; g.appendChild(note);
    return g;
  }

  // ---------------- 下地の絵（窓は透明、動く部品は外す）
  const knob = root.querySelector('rect[width="140"][height="161"]').parentNode.querySelector('g[pointer-events="none"]');
  const hands = [...root.querySelectorAll('line')].filter(l => l.getAttribute('x1') === '853' && l.getAttribute('x2') === '853' && l.getAttribute('stroke') !== '#333');   // 時・分・秒の針（目盛は除く）
  const glG = scr[0].closest('g'); const lens = [...glG.querySelectorAll('circle')].find(c => c.getAttribute('fill') === 'url(#dlOff)' || c.getAttribute('fill') === 'url(#dlOn)');
  const glow = lens.previousElementSibling.previousElementSibling.previousElementSibling;   // 丸い灯のにじみ（縁・黒い輪の前）
  function cabClone(opt) {
    const c = root.cloneNode(true);
    const map = el => { const path = []; let n = el; while (n !== root) { path.unshift([...n.parentNode.children].indexOf(n)); n = n.parentNode; } let m = c; path.forEach(i => { m = m.children[i]; }); return m; };
    const mk = map(knob), mh = hands.map(map), mL = map(lens), mG = map(glow);   // 先に写しの中の対応を取る（消す前に）
    const bg = [...c.children].find(e => e.tagName === 'rect' && e.getAttribute('width') === '1600' && e.getAttribute('height') === '900');
    bg.replaceWith(P('path', { d: 'M0 0H1600V1024H0Z M170 20H1410A10 10 0 0 1 1420 30V480A10 10 0 0 1 1410 490H170A10 10 0 0 1 160 480V30A10 10 0 0 1 170 20Z', 'fill-rule': 'evenodd', fill: '#101214' }));
    [...c.querySelectorAll('rect')].forEach(e => { if (e.getAttribute('fill') === 'url(#sky)' && e.getAttribute('x') === '160') e.remove(); });
    [...c.querySelectorAll('path')].forEach(e => { if (e.getAttribute('stroke') === '#d8dcd6') e.remove(); });   // 窓の向こうの線路の絵
    const s2 = [...c.querySelectorAll('svg.gscr')];
    s2[0].querySelector('g').replaceWith(staticMain(opt.noBars)); s2[1].querySelector('g').replaceWith(staticSub());
    mk.setAttribute('display', opt.knob == null ? 'none' : 'inline'); if (opt.knob != null) mk.setAttribute('transform', `translate(0 ${728 + opt.knob * 12.2})`);
    mh.forEach(h => h.setAttribute('display', 'none'));
    const L = mL, G = mG; L.setAttribute('fill', opt.door ? 'url(#dlOn)' : 'url(#dlOff)'); G.setAttribute('opacity', opt.door ? .35 : 0);
    [...c.querySelectorAll('.hit, .tap')].forEach(e => { e.removeAttribute('class'); });
    return c;
  }
  async function rasterCab(opt, vb, wpx, hpx) {   // vb：ページの範囲 [x, y, w, h]
    const c = cabClone(opt); c.setAttribute('viewBox', vb.join(' ')); c.setAttribute('width', wpx); c.setAttribute('height', hpx); c.setAttribute('xmlns', NS);
    return raster(ser(c), wpx, hpx, null, null, opt.post);
  }

  // 1) 下地
  const base = await rasterCab({}, [0, 0, 1600, 1024], 1600 * S, 1024 * S); await save('base.png', base);
  layout.base = { w: base.width, h: base.height, right: 1600 * S, bottom: 1024 * S };

  // 2) 棒の幕を隠す上かけ（棒の所だけ穴をあけた下地の切り抜き）。幕（BVE の針）はこれの下に描く
  const bars = [['mr', 30, 134, 64, 372, 'up', 0, 1000], ['bc', 152, 134, 64, 372, 'up', 0, 1000], ['am', 320, 134, 64, 186, 'up', 0, 300], ['am', 320, 320, 64, 186, 'down', -300, 0]];
  const [ox0, oy0] = pt(MM, -60, -420), [ox1, oy1] = pt(MM, 470, 740);   // 幕が動く範囲を覆う
  const ow = Math.round((ox1 - ox0) * S), oh = Math.round((oy1 - oy0) * S);
  const holes = bars.map(([s, x, y, w, h]) => { const [a, b] = inner2px(x, y), [c2, d] = inner2px(x + w, y + h); return [a - ox0 * S, b - oy0 * S, c2 - a, d - b]; });
  const over = await rasterCab({ noBars: true, post: g => holes.forEach(([x, y, w, h]) => { const x0 = Math.floor(x), y0 = Math.floor(y); g.clearRect(x0, y0, Math.ceil(x + w) - x0, Math.ceil(y + h) - y0); }) }, [ox0, oy0, ow / S, oh / S], ow, oh);   // 穴は外側へ丸める
  await save('cover.png', over); layout.items.push({ t: 'lamp', subject: 'true', img: 'cover.png', x: Math.round(ox0 * S), y: Math.round(oy0 * S), layer: 3 });
  layout.bars = bars.map(([s, x, y, w, h, dir, lo, hi]) => { const [a, b] = inner2px(x, y), [c2, d] = inner2px(x + w, y + h); return { subject: s, x0: a, y0: b, x1: c2, y1: d, dir, min: lo, max: hi, color: OFF, layer: 2 }; });

  // 3) 速度計の針・真ん中の丸・数字
  const [scx, scy] = inner2px(766, 341), kp = k * S;   // 画面の中の 1 → パネルの kp px
  {
    const len = 218 * kp, tail = 20 * kp, w = 14 * kp, iw = 16, ih = pow2(Math.ceil(len + tail + 4)), oy = Math.ceil(len) + 2;
    const sv = `<svg xmlns="${NS}" width="${iw}" height="${ih}" viewBox="0 0 ${iw} ${ih}"><path d="M${iw / 2 - w / 2} ${oy + tail}L${iw / 2 - 4 * kp} ${oy - len}L${iw / 2 + 4 * kp} ${oy - len}L${iw / 2 + w / 2} ${oy + tail}Z" fill="${CREAM}"/></svg>`;
    await save('spd_needle.png', await raster(sv, iw, ih, iw, ih));
    layout.items.push({ t: 'needle', subject: 'kmph', img: 'spd_needle.png', x: scx, y: scy, ox: iw / 2, oy, radius: oy, a0: -135, a1: 135, min: 0, max: 140, layer: 4 });
    const R = 93 * kp, hs = pow2(Math.ceil(2 * R));
    const hub = `<svg xmlns="${NS}" width="${hs}" height="${hs}" viewBox="${766 - hs / kp / 2} ${341 - hs / kp / 2} ${hs / kp} ${hs / kp}"><g class="gscr"><circle cx="766" cy="341" r="88" fill="#000" stroke="${COAL}" stroke-width="5"/><text x="766" y="404" font-size="20" fill="${SUB}" text-anchor="middle">km/h</text></g></svg>`;
    await save('spd_hub.png', await raster(hub, hs, hs, hs, hs));
    layout.items.push({ t: 'lamp', subject: 'true', img: 'spd_hub.png', x: scx - hs / 2, y: scy - hs / 2, layer: 5 });
    // 数字：0〜140 を縦に並べた帯（1コマ ih2 px）
    const fw = 128, fh = 48, n = 141, H2 = pow2(fh * n), vw = fw / kp, vh = fh / kp;
    let t = ''; for (let i = 0; i < n; i++) t += `<text x="${vw / 2}" y="${i * vh + 0.86 * vh}" font-size="104" fill="${CREAM}" text-anchor="middle" class="n" font-weight="600">${i}</text>`;
    await save('spd_num.png', await raster(`<svg xmlns="${NS}" width="${fw}" height="${H2}" viewBox="0 0 ${vw} ${H2 / kp}"><g class="gscr">${t}</g></svg>`, fw, H2, fw, H2));
    const [nx, ny] = inner2px(766 - vw / 2, 371 - 0.86 * vh);
    layout.items.push({ t: 'number', subject: 'kmph', img: 'spd_num.png', x: nx, y: ny, interval: fh, layer: 6 });
  }

  // 4) 圧力の数字（0.xx MPa）：小数第1位・第2位は kPa の百の位・十の位（mrd2・mrd1 など）の帯。
  //    BVE はこの桁の値の頭の 0 を出さないので、下に「0.00」を置き、帯の1コマは黒い地にして上から重ねる（0 のときは下の 0 が見える）
  {
    const fs = 30, c = document.createElement('canvas').getContext('2d'); c.font = `600 ${fs}px "Barlow Semi Condensed"`;
    const w0 = c.measureText('0').width, wp = c.measureText('0.').width, tot = wp + 2 * w0;
    const fw = 8, fh = 16, vw = fw / kp, vh = fh / kp, H2 = pow2(fh * 10), bo = 24 / vh;   // bo：1コマの上から基線まで（棒の下端 506 より下に1コマの上を置く）
    let t = ''; for (let i = 0; i < 10; i++) t += `<rect x="0" y="${i * vh}" width="${vw}" height="${vh}" fill="#000"/><text x="${vw / 2}" y="${i * vh + bo * vh}" font-size="${fs}" fill="${CREAM}" text-anchor="middle" class="n" font-weight="600">${i}</text>`;
    await save('p_digit.png', await raster(`<svg xmlns="${NS}" width="${fw}" height="${H2}" viewBox="0 0 ${vw} ${H2 / kp}"><g class="gscr">${t}</g></svg>`, fw, H2, fw, H2));
    const zw = 32, zv = zw / kp;   // 「0.00」（左端を x0 にそろえる）
    await save('p_zero.png', await raster(`<svg xmlns="${NS}" width="${zw}" height="${fh}" viewBox="0 0 ${zv} ${vh}"><g class="gscr"><text x="${wp}" y="${bo * vh}" font-size="${fs}" fill="${CREAM}" text-anchor="end" class="n" font-weight="600">0.</text><text x="${wp + w0 / 2}" y="${bo * vh}" font-size="${fs}" fill="${CREAM}" text-anchor="middle" class="n" font-weight="600">0</text><text x="${wp + w0 * 1.5}" y="${bo * vh}" font-size="${fs}" fill="${CREAM}" text-anchor="middle" class="n" font-weight="600">0</text></g></svg>`, zw, fh, zw, pow2(fh)));
    [['mr', 30], ['bc', 152]].forEach(([s, x]) => {
      const x0 = x + 32 - tot / 2;   // 「0.78」の左端（画面の中）
      const [zx, zy] = inner2px(x0, 538 - bo * vh);
      layout.items.push({ t: 'lamp', subject: 'true', img: 'p_zero.png', x: zx, y: zy, layer: 6 });
      [[s + 'd2', x0 + wp + w0 / 2], [s + 'd1', x0 + wp + w0 * 1.5]].forEach(([sub, cx]) => { const [dx, dy] = inner2px(cx - vw / 2, 538 - bo * vh); layout.items.push({ t: 'number', subject: sub, img: 'p_digit.png', x: dx, y: dy, interval: fh, layer: 7 }); });
    });
  }

  // 5) ハンドル位置（今の段まで全部点ける）：ブレーキの帯（0＝N、1〜6＝B1〜B6、7＝非常）の上に、力行の帯（0＝透明、1〜3＝P1〜P3）を重ねる
  {
    const x0 = 1144, y0 = 104, w = 112, h = 11 * 40, fw = Math.ceil(w * kp) + 2, fh = Math.ceil(h * kp) + 2, vw = fw / kp, vh = fh / kp;
    const cells = on => HP.map((s, i) => { const y = y0 + i * 40, c = s === 'N' ? CREAM : s[0] === 'P' ? BLUE : s === '非常' ? RED : AMB, o = on(s, i);
      return `<rect x="${x0}" y="${y}" width="112" height="35" fill="${o ? c : OFF}" rx="3"/><text x="1200" y="${y + 26}" font-size="24" fill="${o ? '#000' : '#8b8d8f'}" text-anchor="middle"${o ? ' font-weight="700"' : ''}>${s}</text>`; }).join('');
    const strip = (frames, name) => { const H2 = pow2(fh * frames.length); let t = ''; frames.forEach((f, i) => { if (f) t += `<g transform="translate(0 ${i * vh})"><rect x="${x0 - 1 / kp}" y="${y0 - 1 / kp}" width="${vw}" height="${vh}" fill="#000"/>${cells(f)}</g>`; });
      return raster(`<svg xmlns="${NS}" width="${fw}" height="${H2}" viewBox="${x0 - 1 / kp} ${y0 - 1 / kp} ${vw} ${H2 / kp}"><g class="gscr">${t}</g></svg>`, fw, H2, pow2(fw), H2).then(cv => save(name, cv)); };
    await strip([0, 1, 2, 3, 4, 5, 6, 7].map(b => (s, i) => b === 0 ? s === 'N' : (s[0] === 'B' && +s[1] <= b) || (b === 7 && s === '非常')), 'hd_brake.png');
    await strip([null, 1, 2, 3].map(p => p && ((s) => s[0] === 'P' && +s[1] <= p)), 'hd_power.png');
    const [hx, hy] = inner2px(x0 - 1 / kp, y0 - 1 / kp);
    layout.items.push({ t: 'number', subject: 'brake', img: 'hd_brake.png', x: hx, y: hy, interval: fh, layer: 6 }, { t: 'number', subject: 'power', img: 'hd_power.png', x: hx, y: hy, interval: fh, layer: 7 });
  }

  // 6) 戸閉の灯（全部の戸が閉まると点く）
  {
    const m = toRoot(lens), [cx, cy] = pt(m, +lens.getAttribute('cx'), +lens.getAttribute('cy')), r = 23, px = 2 * r * S;
    const cv = await rasterCab({ door: true }, [cx - r, cy - r, 2 * r, 2 * r], px, px); await save('door_on.png', cv);
    layout.items.push({ t: 'lamp', subject: 'door', img: 'door_on.png', x: (cx - r) * S, y: (cy - r) * S, layer: 2 });
  }

  // 7) 携帯時計の針（時・分・秒）
  {
    const m = toRoot(hands[0]), [cx, cy] = pt(m, 853, 658), sc = Math.hypot(m.a, m.b) * S;   // 針は回っているので、倍率は行列の長さで取る
    const hand = async (name, len, tail, w, col, sub, max) => {
      const iw = 8, ih = pow2(Math.ceil((len + tail) * sc) + 4), oy = Math.ceil(len * sc) + 2;
      const sv = `<svg xmlns="${NS}" width="${iw}" height="${ih}" viewBox="0 0 ${iw} ${ih}"><path d="M${iw / 2} ${oy + tail * sc}V${oy - len * sc}" stroke="${col}" stroke-width="${w * sc}" stroke-linecap="butt"/></svg>`;
      await save(name, await raster(sv, iw, ih, iw, ih));
      layout.items.push({ t: 'needle', subject: sub, img: name, x: cx * S, y: cy * S, ox: iw / 2, oy, radius: oy, a0: 0, a1: 360, min: 0, max, layer: 3, nostop: true });
    };
    await hand('clk_h.png', 10, 0, 2.2, '#222', 'hour', 12); await hand('clk_m.png', 14, 0, 1.3, '#222', 'min', 60); await hand('clk_s.png', 15, 3, 0.8, '#c0392b', 'sec', 60);
  }

  // 8) マスコンの握り：ブレーキの帯（0＝N、1〜6＝B1〜B6、7＝非常）の上に、力行の帯（0＝透明、1〜3＝P1〜P3）
  {
    const mg = knob.parentNode, m = toRoot(mg), [x0, y0] = pt(m, 380 - 72, 692), [x1, y1] = pt(m, 380 + 72, 866), fw = Math.round((x1 - x0) * S), fh = Math.round((y1 - y0) * S);
    const frame = idx => rasterCab({ knob: idx }, [x0, y0, x1 - x0, y1 - y0], fw, fh);
    const strip = async (idxs, name) => { const W2 = pow2(fw), H2 = pow2(fh * idxs.length), c = document.createElement('canvas'); c.width = W2; c.height = H2; const g = c.getContext('2d');
      for (let i = 0; i < idxs.length; i++) if (idxs[i] != null) g.drawImage(await frame(idxs[i]), 0, i * fh);
      await save(name, c); };
    const N = HP.indexOf('N');
    await strip([N, N - 1, N - 2, N - 3, N - 4, N - 5, N - 6, 0], 'mc_brake.png');
    await strip([null, N + 1, N + 2, N + 3], 'mc_power.png');
    layout.items.push({ t: 'number', subject: 'brake', img: 'mc_brake.png', x: x0 * S, y: y0 * S, interval: fh, layer: 2 }, { t: 'number', subject: 'power', img: 'mc_power.png', x: x0 * S, y: y0 * S, interval: fh, layer: 3 });
  }

  // 9) 視点：窓の向こうの線路の絵が集まる点（消失点）。ページの絵の線路は (696, 214) あたりで交わる
  layout.origin = [696 * S, 214 * S];
  await fetch(SAVE + 'layout.json', { method: 'POST', body: JSON.stringify(layout, null, 1) });
  return 'done ' + layout.items.length;
})();
