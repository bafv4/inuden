// 平面図の拡大縮小（make_senkei.py がページに埋め込む）。
// 線と方眼は <g class="map"> ごと拡大し（十分に拡大すると、配線図から置いた線路・分岐・ホームを出す）、駅の丸と名前（.pins）は大きさを変えずに位置だけ動かす。
(() => {
  const NICE = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20];
  document.querySelectorAll('.mapbox').forEach(box => {
    const svg = box.querySelector('svg.plan');
    const map = svg.querySelector('.map');
    const vb = svg.viewBox.baseVal, W = vb.width, H = vb.height;
    const sc = +svg.dataset.sc, minor = +svg.dataset.minor || 0, ZMAX = +svg.dataset.zmax || 40, zdet = +svg.dataset.zdet || 1e9;
    const pins = [...svg.querySelectorAll('.pins [data-x]')];
    const bar = svg.querySelector('.scale'), bart = svg.querySelector('.scalet'), x2 = +bar.dataset.x2;
    let z = 1, tx = 0, ty = 0;

    function apply() {
      z = Math.min(ZMAX, Math.max(1, z));
      tx = Math.min(0, Math.max(W - W * z, tx));
      ty = Math.min(0, Math.max(H - H * z, ty));
      map.setAttribute('transform', `translate(${tx} ${ty}) scale(${z})`);
      svg.classList.toggle('det', z >= zdet);   // 線路の間隔4mが1.4より大きく見えたら、線路・ホームを出す
      for (const e of pins) {
        const x = tx + z * +e.dataset.x, y = ty + z * +e.dataset.y;
        if (e.tagName === 'circle') { e.setAttribute('cx', x); e.setAttribute('cy', y); }
        else { e.setAttribute('x', x); e.setAttribute('y', y + +e.dataset.dy); }
        const off = x < -40 || x > W + 40 || y < -20 || y > H + 20;
        e.style.display = off || (e.classList.contains('minor') && z < minor) ? 'none' : '';
      }
      // 縮尺：画面で120くらいの長さになるきりのよい長さ
      const want = 120 / (sc * z);
      const km = NICE.reduce((a, b) => Math.abs(Math.log(b / want)) < Math.abs(Math.log(a / want)) ? b : a);
      const len = km * sc * z;
      bar.setAttribute('x1', x2 - len);
      bart.setAttribute('x', x2 - len / 2);
      bart.textContent = km < 1 ? `${Math.round(km * 1000)} m` : `${km} km`;
    }
    const pt = ev => new DOMPoint(ev.clientX, ev.clientY).matrixTransform(svg.getScreenCTM().inverse());
    function zoomAt(p, f) {
      const nz = Math.min(ZMAX, Math.max(1, z * f)); f = nz / z;
      tx = p.x - (p.x - tx) * f; ty = p.y - (p.y - ty) * f; z = nz; apply();
    }

    svg.addEventListener('wheel', ev => {
      ev.preventDefault();
      zoomAt(pt(ev), Math.exp(-ev.deltaY * (ev.deltaMode ? 0.05 : 0.0015)));
    }, { passive: false });
    svg.addEventListener('dblclick', ev => zoomAt(pt(ev), 2));

    const ptrs = new Map(); let pinch = null;
    svg.addEventListener('pointerdown', ev => { try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* 捕まえられなくても動かせる */ } ptrs.set(ev.pointerId, pt(ev)); pinch = null; });
    svg.addEventListener('pointermove', ev => {
      if (!ptrs.has(ev.pointerId)) return;
      const p = pt(ev);
      if (ptrs.size === 1) {
        const q = ptrs.get(ev.pointerId); tx += p.x - q.x; ty += p.y - q.y; ptrs.set(ev.pointerId, p); apply();
      } else if (ptrs.size === 2) {
        ptrs.set(ev.pointerId, p);
        const [a, b] = [...ptrs.values()];
        const d = Math.hypot(a.x - b.x, a.y - b.y), c = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        if (pinch && pinch.d > 0) { tx += c.x - pinch.c.x; ty += c.y - pinch.c.y; zoomAt(c, d / pinch.d); }
        pinch = { d, c };
      }
    });
    const up = ev => { ptrs.delete(ev.pointerId); pinch = null; };
    svg.addEventListener('pointerup', up);
    svg.addEventListener('pointercancel', up);

    box.querySelectorAll('[data-z]').forEach(b => b.addEventListener('click', () => {
      const c = { x: W / 2, y: H / 2 };
      if (b.dataset.z === 'in') zoomAt(c, 1.6);
      else if (b.dataset.z === 'out') zoomAt(c, 1 / 1.6);
      else { z = 1; tx = 0; ty = 0; apply(); }
    }));
    apply();
  });
})();
