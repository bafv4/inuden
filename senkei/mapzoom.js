// 平面図の拡大縮小（make_senkei.py がページに埋め込む）。
// 線と方眼は <g class="map"> ごと拡大し（十分に拡大すると、配線図から置いた線路・分岐・ホームを出す）、駅の丸と名前（.pins）は大きさを変えずに位置だけ動かす。
// 軽くするため（2026-11-29 本人「拡大すると重い」）：
//  ・ホイール・ドラッグ・ピンチの間は、描いてある絵を CSS の transform で拡大・移動するだけにする（ブラウザが絵のまま動かすので速い。少しぼやける）。
//  ・手を止めて IDLE ミリ秒たったら、地図の transform・線の太さ（--k）・駅名の位置・縮尺を入れ直して描き直す（くっきりする）。
//  ・線の太さは CSS の calc(… * var(--k)) で決める（vector-effect は使わない）。
(() => {
  const NICE = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20];
  const IDLE = 160;
  document.querySelectorAll('.mapbox').forEach(box => {
    const svg = box.querySelector('svg.plan');
    const map = svg.querySelector('.map');
    const vb = svg.viewBox.baseVal, W = vb.width, H = vb.height;
    const sc = +svg.dataset.sc, minor = +svg.dataset.minor || 0, ZMAX = +svg.dataset.zmax || 40, zdet = +svg.dataset.zdet || 1e9;
    const pins = [...svg.querySelectorAll('.pins [data-x]')];
    const bar = svg.querySelector('.scale'), bart = svg.querySelector('.scalet'), x2 = +bar.dataset.x2;
    let z = 1, tx = 0, ty = 0;          // 目ざす表示（操作で変わる）
    let cz = 1, ctx = 0, cty = 0;       // いま描いてある表示
    let timer = 0, raf = 0;

    const clamp = () => {
      z = Math.min(ZMAX, Math.max(1, z));
      tx = Math.min(0, Math.max(W - W * z, tx));
      ty = Math.min(0, Math.max(H - H * z, ty));
    };
    // 画面の1単位（viewBox）が何 px か、と絵の左上の位置（preserveAspectRatio の余白を考える）
    const frame = () => {
      const b = box.getBoundingClientRect(), cw = svg.clientWidth, ch = svg.clientHeight;
      const r = { left: b.left + box.clientLeft, top: b.top + box.clientTop };   // 枠の線の内側＝svg の左上（CSS で動かしても変わらない）
      const f = Math.min(cw / W, ch / H); return { r, f, ox: (cw - W * f) / 2, oy: (ch - H * f) / 2 };
    };
    function commit() {             // 描き直す
      timer = 0; clamp();
      svg.style.transform = ''; svg.classList.remove('moving');
      map.setAttribute('transform', `translate(${tx} ${ty}) scale(${z})`);
      svg.style.setProperty('--k', (1 / z).toFixed(6));
      svg.classList.toggle('det', z >= zdet);   // 線路の間隔4mが1.4より大きく見えたら、線路・ホームを出す
      for (const e of pins) {
        const x = tx + z * +e.dataset.x, y = ty + z * +e.dataset.y;
        const off = x < -40 || x > W + 40 || y < -20 || y > H + 20;
        const hide = off || (e.classList.contains('minor') && z < minor);
        e.style.display = hide ? 'none' : '';
        if (hide) continue;
        if (e.tagName === 'circle') { e.setAttribute('cx', x); e.setAttribute('cy', y); }
        else { e.setAttribute('x', x + +(e.dataset.dx || 0)); e.setAttribute('y', y + +e.dataset.dy); }   // dx：四角の印（IC）は左上の角を置く
      }
      // 縮尺：画面で120くらいの長さになるきりのよい長さ
      const want = 120 / (sc * z);
      const km = NICE.reduce((a, b) => Math.abs(Math.log(b / want)) < Math.abs(Math.log(a / want)) ? b : a);
      const len = km * sc * z;
      bar.setAttribute('x1', x2 - len);
      bart.setAttribute('x', x2 - len / 2);
      bart.textContent = km < 1 ? `${Math.round(km * 1000)} m` : `${km} km`;
      cz = z; ctx = tx; cty = ty;
    }
    function preview() {            // 操作の間：描いてある絵を CSS で動かすだけ
      raf = 0; clamp();
      const s = z / cz, { f, ox, oy } = frame();
      const dx = (tx - s * ctx) * f + ox * (1 - s), dy = (ty - s * cty) * f + oy * (1 - s);
      svg.classList.add('moving');
      svg.style.transform = `translate(${dx}px, ${dy}px) scale(${s})`;
    }
    function changed() {
      if (!raf) raf = requestAnimationFrame(preview);
      clearTimeout(timer); timer = setTimeout(commit, IDLE);
    }
    // 画面の点（clientX/Y）→ 描いてある表示の viewBox の座標（CSS で動かしている分は含めない）
    const pt = ev => {
      const { r, f, ox, oy } = frame();
      const s = z / cz, dx = (tx - s * ctx) * f + ox * (1 - s), dy = (ty - s * cty) * f + oy * (1 - s);
      // いま見えている絵の上の点 → 目ざす表示の viewBox 座標
      const sx = (ev.clientX - r.left - dx) / s, sy = (ev.clientY - r.top - dy) / s;   // 描いてある絵の px
      return { x: (sx - ox) / f * 1, y: (sy - oy) / f * 1, cx: ev.clientX, cy: ev.clientY, s };
    };
    // 目ざす表示での viewBox 座標：描いてある絵の点 u（viewBox）は、目ざす表示では (u - ctx)/cz*z + tx の所に見える
    const toTarget = p => ({ x: (p.x - ctx) / cz * z + tx, y: (p.y - cty) / cz * z + ty });
    function zoomAt(p, f) {
      const q = toTarget(p);
      const nz = Math.min(ZMAX, Math.max(1, z * f)); f = nz / z;
      tx = q.x - (q.x - tx) * f; ty = q.y - (q.y - ty) * f; z = nz; changed();
    }

    svg.addEventListener('wheel', ev => {
      ev.preventDefault();
      zoomAt(pt(ev), Math.exp(-ev.deltaY * (ev.deltaMode ? 0.05 : 0.0015)));
    }, { passive: false });
    svg.addEventListener('dblclick', ev => zoomAt(pt(ev), 2));

    const ptrs = new Map(); let pinch = null;
    const scr = ev => { const { f } = frame(); return { x: ev.clientX / f, y: ev.clientY / f }; };   // 画面の点を viewBox の単位で
    svg.addEventListener('pointerdown', ev => { try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* 捕まえられなくても動かせる */ } ptrs.set(ev.pointerId, scr(ev)); pinch = null; });
    svg.addEventListener('pointermove', ev => {
      if (!ptrs.has(ev.pointerId)) return;
      const p = scr(ev);
      if (ptrs.size === 1) {
        const q = ptrs.get(ev.pointerId); tx += p.x - q.x; ty += p.y - q.y; ptrs.set(ev.pointerId, p); changed();
      } else if (ptrs.size === 2) {
        ptrs.set(ev.pointerId, p);
        const [a, b] = [...ptrs.values()];
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        if (pinch && pinch.d > 0) {
          const m = pt({ clientX: (ptrs.get([...ptrs.keys()][0]).x + ptrs.get([...ptrs.keys()][1]).x) / 2 * frame().f,
                         clientY: (ptrs.get([...ptrs.keys()][0]).y + ptrs.get([...ptrs.keys()][1]).y) / 2 * frame().f });
          tx += (a.x + b.x) / 2 - pinch.cx; ty += (a.y + b.y) / 2 - pinch.cy; zoomAt(m, d / pinch.d);
        }
        pinch = { d, cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2 };
      }
    });
    const up = ev => { ptrs.delete(ev.pointerId); pinch = null; };
    svg.addEventListener('pointerup', up);
    svg.addEventListener('pointercancel', up);

    box.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
      const c = { x: (W / 2 - tx) / z * cz + ctx, y: (H / 2 - ty) / z * cz + cty };   // 目ざす表示の真ん中（描いてある絵の座標で）
      if (b.dataset.z === 'in') zoomAt(c, 1.6);
      else if (b.dataset.z === 'out') zoomAt(c, 1 / 1.6);
      else { z = 1; tx = 0; ty = 0; changed(); }
    }));
    commit();
  });
})();
