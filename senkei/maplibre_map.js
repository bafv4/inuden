// 線形のページの平面図（MapLibre GL JS 5.24.1。2026-11-30 本人「LibreMap を正式に採用」）。make_senkei.py がページに埋め込む。
// LAND・RAIL（GeoJSON）と BOUNDS（最初に見せる範囲）は、この前に置く。地名は glyphs を書かず、端末のフォント（FONT）で描く。
(() => {
// 道路網をいったん描かない（2026-12-02 本人「道路網はいったん表示しないようにしてください」）。データ（mapbg.py の道路・検査）はそのまま残し、
// 地図に渡す前に高速道路・一般道路・ランプ・IC・道路の名前を外す。SHOW_ROADS を true にすればまた描く
const SHOW_ROADS = false;
const ROAD_K = ["road", "road-name", "roadbridge", "road-tunnel", "street", "ramp", "ic"];
if (!SHOW_ROADS) RAIL.features = RAIL.features.filter(f => !ROAD_K.includes(f.properties.k));
// 長さ（m）→ 画面の px。ズーム z の1px は 40075016.686 /(512・2^z) m（赤道上）。km で決まる幅（川・線路の間隔）に使う
const C = 40075016.686;
const mw = (getW, minPx = 0, z0 = 6, z1 = 22) => ["interpolate", ["exponential", 2], ["zoom"],
  z0, ["max", minPx, ["*", getW, 512 * 2 ** z0 / C]], z1, ["max", minPx, ["*", getW, 512 * 2 ** z1 / C]]];
// ズームとともに太くする線（画面の px。ズーム z0 で a px、z1 で b px）
const zw = (a, b, z0 = 10, z1 = 16) => ["interpolate", ["linear"], ["zoom"], z0, a, z1, b];
// 地物ごとに太さが違う線：sel(a か b を選ぶ式の形) で、ズーム z0 と z1 の太さを地物ごとに選ぶ（ズームの式は外側に1つだけ置ける）
const zwk = (nat, pref, z0 = 10, z1 = 16) => ["interpolate", ["linear"], ["zoom"], z0, ["match", ["get", "kind"], "national", nat[0], pref[0]], z1, ["match", ["get", "kind"], "national", nat[1], pref[1]]];   // 一般道路の太さ（国道・主要地方道）
const zwd = (pick, z0 = 10, z1 = 16) => ["interpolate", ["linear"], ["zoom"], z0, pick(0), z1, pick(1)];
const FONT = ["Zen Kaku Gothic New", "Hiragino Sans", "Yu Gothic UI", "Yu Gothic", "Meiryo", "sans-serif"];
const K = k => ["==", ["get", "k"], k];
const DET = 14.8;              // これより拡大すると配線図の線路・ホームを出す（線路の間隔 4m が約1.4px より大きく見える所）
const ink = "#5f6368", halo = "#ffffff", water = "#aadaff", waterLine = "#86bff0", waterLabel = "#3f78c0";

const fill = (id, k, color, extra = {}) => ({ id, type: "fill", source: "land", filter: K(k), paint: { "fill-color": color, "fill-antialias": true, ...extra } });
const rfill = (id, k, color, extra = {}) => ({ id, type: "fill", source: "rail", filter: K(k), paint: { "fill-color": color, ...extra } });

const layers = [
  { id: "bg", type: "background", paint: { "background-color": "#f3f1ec" } },
  // 土地の使われ方（2026-12-01 本人「市街地・緑地・住宅地・田畑・森林の塗り分けを追加」。台地の塗りは緑地とまぎらわしいので描かない）
  { id: "landuse", type: "fill", source: "land", filter: K("lu"),
    paint: { "fill-color": ["match", ["get", "lu"], "farm", "#f0f0dd", "forest", "#d6e9cc", "residential", "#ebe9e5", "urban", "#dedbd6", "green", "#c6e6c1", "industrial", "#e7dde6", "#f3f1ec"], "fill-antialias": true } },
  { id: "contour", type: "line", source: "land", filter: ["all", K("contour"), ["any", ["get", "index"], [">=", ["zoom"], 11.6]]], layout: { "line-join": "round" },   // 主曲線（20m）は拡大したときだけ
    paint: { "line-color": ["case", ["get", "index"], "#a88d64", "#b9a07a"], "line-opacity": ["case", ["get", "index"], 0.85, 0.8],
      "line-width": zwd(i => ["case", ["get", "index"], [0.45, 1.4][i], [0.45, 1.0][i]], 10, 16) } },   // 縮小しているときは細く
  { id: "contour-label", type: "symbol", source: "land", filter: ["all", K("contour"), ["get", "index"]], minzoom: 11.5,
    layout: { "symbol-placement": "line", "text-field": ["to-string", ["get", "h"]], "text-font": FONT, "text-size": 10, "symbol-spacing": 400, "text-padding": 4 },
    paint: { "text-color": "#8a7250", "text-halo-color": "#f3f1ec", "text-halo-width": 1.4 } },
  fill("park-green", "park-green", "#c5e8c5"), fill("park-moat", "park-moat", water),
  fill("park-inner", "park-inner", "#b2dbb0", { "fill-outline-color": "#9bc79a" }), fill("park-keep", "park-keep", "#8d8478"),
  { id: "river", type: "line", source: "land", filter: K("river"), layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": water, "line-width": mw(["*", ["get", "w"], 1000], 1.2) } },
  fill("sea", "sea", water),
  { id: "bnd-ward", type: "line", source: "land", filter: K("bnd-ward"), layout: { "line-join": "round" },
    paint: { "line-color": "#7f868d", "line-opacity": 0.85, "line-width": zw(1, 1.8), "line-dasharray": [2.5, 2] } },
  { id: "bnd-city", type: "line", source: "land", filter: K("bnd-city"), layout: { "line-join": "round" },
    paint: { "line-color": "#8a9097", "line-opacity": 0.9, "line-width": zw(1.2, 2.4), "line-dasharray": [6, 2, 1.5, 2] } },
  fill("coastfill", "coastfill", ["case", ["get", "ind"], "#e7dde6", "#e7e4de"]), fill("port", "port", "#d9d6d0"),
  fill("island", "island", "#f3f1ec", { "fill-outline-color": "#c9c6bf" }),
  { id: "breakwater", type: "line", source: "land", filter: K("breakwater"), layout: { "line-cap": "round" }, paint: { "line-color": "#b9b6b0", "line-width": zw(1.6, 4) } },
  fill("apt-ground", "apt-ground", "#e8e6ef"), fill("apt-apron", "apt-apron", "#d9d7e3"), fill("apt-taxi", "apt-taxi", "#c9c7d4"),
  fill("apt-runway", "apt-runway", "#a9a8b6"), fill("apt-building", "apt-building", "#d3d0dd", { "fill-outline-color": "#b3afc2" }),
  fill("apt-terminal", "apt-terminal", "#c4c0d3", { "fill-outline-color": "#a5a1b6" }),
  // JCT のランプ（本線より細く、下に描く）
  { id: "ramp-case", type: "line", source: "rail", filter: K("ramp"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#b9772f", "line-width": zw(1.8, 4.2) } },
  { id: "ramp", type: "line", source: "rail", filter: K("ramp"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#f7cf74", "line-width": zw(0.8, 2.4) } },
  // 高速道路
  // 上下線の2本（2026-12-01）。縮小しているときは2本が重なって1本の太い道に見える
  // 一般道路（2026-12-01 本人「主要な一般道路を追加してください」）：国道＝薄い橙に濃い橙のふち、主要地方道＝白に灰色のふち。高速道路の下に描く
  { id: "street-case", type: "line", source: "rail", filter: K("street"), layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": ["match", ["get", "kind"], "national", "#c8743a", "#8f8778"], "line-width": zwk([2.8, 6.4], [2.2, 5.0]) } },
  { id: "street", type: "line", source: "rail", filter: K("street"), layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": ["match", ["get", "kind"], "national", "#f5c88e", "#ffffff"], "line-width": zwk([1.6, 4.4], [1.2, 3.4]) } },
  { id: "road-case", type: "line", source: "rail", filter: K("road"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#b9772f", "line-width": zw(2.4, 5.2) } },
  { id: "road-bridge", type: "line", source: "rail", filter: K("roadbridge"), paint: { "line-color": "#6b5a48", "line-width": zw(3, 6.4) } },
  { id: "road", type: "line", source: "rail", filter: ["any", K("road"), K("roadbridge")], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#f7cf74", "line-width": zw(1.3, 3.2) } },
  { id: "road-tunnel-bg", type: "line", source: "rail", filter: K("road-tunnel"), paint: { "line-color": "#f3f1ec", "line-width": zw(2.6, 5.6) } },
  { id: "road-tunnel", type: "line", source: "rail", filter: K("road-tunnel"), paint: { "line-color": "#b9772f", "line-width": zw(0.9, 1.6), "line-dasharray": [2.5, 2] } },   // 高速道路のトンネル
  // JR
  rfill("yard", "yard", "#e2dfd9", { "fill-outline-color": "#4a4d52" }),
  { id: "jr", type: "line", source: "rail", filter: K("jr"), layout: { "line-join": "round" },
    paint: { "line-color": ["match", ["get", "kind"], "shinkansen", "#3d7be0", "#4a4d52"], "line-width": zwd(i => ["match", ["get", "kind"], "shinkansen", [3.6, 6][i], [2.8, 5][i]]) } },
  { id: "jr-dash", type: "line", source: "rail", filter: K("jr"), paint: { "line-color": halo, "line-width": zwd(i => ["match", ["get", "kind"], "shinkansen", [1.8, 3][i], [1.4, 2.4][i]]), "line-dasharray": [4, 4] } },
  { id: "jr-tunnel-bg", type: "line", source: "rail", filter: K("jr-tunnel"), paint: { "line-color": "#f3f1ec", "line-width": zw(3.4, 5.8) } },
  { id: "jr-tunnel", type: "line", source: "rail", filter: K("jr-tunnel"), paint: { "line-color": "#4a4d52", "line-width": zw(1.1, 1.8), "line-dasharray": [2.5, 2] } },   // JR のトンネル
  // 新交通・地下鉄
  { id: "agt-case", type: "line", source: "rail", filter: K("agt"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": zw(5, 9) } },
  { id: "agt", type: "line", source: "rail", filter: K("agt"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "fill"], "line-width": zw(3.2, 6.4) } },
  { id: "agt-dash", type: "line", source: "rail", filter: K("agt"), paint: { "line-color": ["get", "color"], "line-width": zw(0.8, 1.4), "line-dasharray": [5, 4] } },
  { id: "sub-case", type: "line", source: "rail", filter: K("subway"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": halo, "line-width": zw(4.6, 8.4) } },
  { id: "sub", type: "line", source: "rail", filter: K("subway"), layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": zw(2.8, 5.2) } },
  // 犬電（拡大すると薄くして、配線図の線路を上に出す）
  { id: "bridge", type: "line", source: "rail", filter: K("bridge"), paint: { "line-color": "#fffdf9", "line-opacity": 0.9, "line-width": zw(7, 14) } },
  { id: "inuden", type: "line", source: "rail", filter: K("inuden"), layout: { "line-join": "round" },
    paint: {
      "line-color": ["match", ["get", "ln"], "hasu", "#236962", "okumo", "#8f6420", "#2b3a67"],
      "line-width": zwd(i => ["case", ["get", "single"], [2, 3.4][i], [3.4, 6][i]]),
      "line-opacity": ["interpolate", ["linear"], ["zoom"], DET - 0.3, 1, DET + 0.3, 0.18] } },
  { id: "inuden-under", type: "line", source: "rail", filter: ["all", K("inuden"), ["get", "under"]],
    paint: { "line-color": "#f3f1ec", "line-width": zwd(i => ["case", ["get", "single"], [1, 1.8][i], [1.8, 3.4][i]]), "line-dasharray": [2, 2], "line-opacity": ["interpolate", ["linear"], ["zoom"], DET - 0.3, 1, DET + 0.3, 0] } },
  { id: "trk-poly", type: "fill", source: "rail", minzoom: DET, filter: ["all", K("trk"), ["==", ["geometry-type"], "Polygon"]],
    paint: { "fill-color": ["match", ["get", "c"], "plat", "#b89a82", "#6c6a66"], "fill-opacity": ["match", ["get", "c"], "plat", 0.55, 0.35] } },
  { id: "trk", type: "line", source: "rail", minzoom: DET, filter: ["all", K("trk"), ["==", ["geometry-type"], "LineString"]],
    layout: { "line-sort-key": ["get", "o"] },
    paint: {
      "line-color": ["match", ["get", "c"], ["hasu", "hside"], "#236962", "depot", "#6c6a66", "stop", "#b23b30", "#2b3a67"],
      "line-opacity": ["match", ["get", "c"], ["side", "hside"], 0.7, 1],
      "line-width": zwd(i => ["match", ["get", "c"], "stop", [2.4, 4][i], ["hasu", "main"], [1.3, 2.6][i], [1, 2][i]], 15, 19) } },
  // 駅・IC
  { id: "ic", type: "circle", source: "rail", filter: K("ic"), minzoom: 10.5, paint: { "circle-radius": 3.2, "circle-color": "#fff", "circle-stroke-color": "#b9772f", "circle-stroke-width": 1.8 } },
  { id: "jrstn", type: "circle", source: "rail", filter: K("jrstn"), paint: { "circle-radius": ["case", ["get", "main"], 4.2, 3], "circle-color": "#fff", "circle-stroke-color": "#4a4d52", "circle-stroke-width": 2 } },
  { id: "substn", type: "circle", source: "rail", filter: K("substn"), minzoom: 10.8,
    paint: { "circle-radius": ["case", ["get", "tr"], 4, 2.8], "circle-color": "#fff", "circle-stroke-color": ["case", ["get", "tr"], "#3c4043", ["get", "color"]], "circle-stroke-width": 2 } },
  { id: "stn", type: "circle", source: "rail", filter: K("stn"),
    paint: { "circle-radius": ["case", ["get", "big"], 4.5, 3.2], "circle-color": "#fffdf9", "circle-stroke-width": 2,
      "circle-stroke-color": ["match", ["get", "ln"], "hasu", "#236962", "okumo", "#8f6420", "#2b3a67"],
      "circle-opacity": ["interpolate", ["linear"], ["zoom"], DET - 0.3, 1, DET + 0.3, 0], "circle-stroke-opacity": ["interpolate", ["linear"], ["zoom"], DET - 0.3, 1, DET + 0.3, 0] } },
];

// 地名（ライブラリが重なりを見て、出せる所だけ出す。大事なものほど先に置く＝symbol-sort-key が小さい）
const LABEL = {   // kind: [大きさ, 色, 太さの代わりの縁, 出すズーム, 並べる順]
  city: [15, "#3c4043", 2, 0, 1], county: [14, ink, 1.6, 0, 2], town: [12.5, ink, 1.6, 0, 3], sea: [13, waterLabel, 1.5, 0, 4],
  mtn: [13, "#4f7a45", 1.5, 0, 5], ward: [11.5, ink, 1.5, 10.6, 6], island: [11, "#3c4043", 1.5, 10.6, 7], park: [11, "#2f7a3a", 1.5, 11, 7],
  river: [11, waterLabel, 1.5, 11, 8], spot: [10.5, ink, 1.4, 11.6, 9], jr: [11, ink, 1.5, 11, 8], subway: [11, "#3c4043", 1.5, 11, 8],
  road: [11, "#8a5414", 1.5, 11, 8], agt: [11, "#3f6a99", 1.5, 11, 8],
};
// 市区町村・路線・川の名前は、下の「見えている所に置く名前」と「線に沿った名前」で出すので、点の名前からは外す（2026-12-01）
const DYN = ["city", "town", "ward", "river", "jr", "subway", "road", "agt"];
const kinds = Object.keys(LABEL).filter(k => !DYN.includes(k));
const by = i => ["match", ["get", "kind"], ...Object.keys(LABEL).flatMap(k => [k, LABEL[k][i]]), LABEL.spot[i]];
layers.push({ id: "label", type: "symbol", source: "land", filter: ["all", K("label"), ["any", ...kinds.map(k => ["all", ["==", ["get", "kind"], k], [">=", ["zoom"], LABEL[k][3]]])]],
  layout: { "text-field": ["get", "name"], "text-font": FONT, "text-size": by(0), "symbol-sort-key": by(4),
    "text-letter-spacing": ["match", ["get", "kind"], ["city", "county", "sea", "mtn"], 0.3, ["ward", "town"], 0.15, 0.02],
    "text-padding": 2 },
  paint: { "text-color": by(1), "text-halo-color": halo, "text-halo-width": by(2) } });
layers[layers.length - 1].filter.push(["!=", ["get", "kind"], "sea"]);
layers.push({ id: "label-sea", type: "symbol", source: "land", filter: ["all", K("label"), ["==", ["get", "kind"], "sea"]],
  layout: { "text-field": ["get", "name"], "text-font": FONT, "text-size": 13, "text-letter-spacing": 0.3, "text-writing-mode": ["vertical"] },
  paint: { "text-color": waterLabel, "text-halo-color": halo, "text-halo-width": 1.5 } });
// 線に沿った名前（Google マップのように、線の見えている所に、線に沿って出す。2026-12-01 本人「路線名・河川名が出る位置を動的に」）
const lineLabel = (id, src, filter, field, size, color, minz, spacing = 420) => ({ id, type: "symbol", source: src, filter, minzoom: minz,
  layout: { "symbol-placement": "line", "text-field": field, "text-font": FONT, "text-size": size, "symbol-spacing": spacing,
    "text-max-angle": 35, "text-keep-upright": true, "text-padding": 6, "text-letter-spacing": 0.05 },
  paint: { "text-color": color, "text-halo-color": halo, "text-halo-width": 1.6 } });
layers.push(lineLabel("river-name", "land", K("river-name"), ["get", "name"], 11.5, waterLabel, 10.2, 500));
layers.push(lineLabel("inuden-name", "rail", K("inuden"), ["get", "name"], 12, "#2b3a67", 10.8, 600));
layers.push(lineLabel("jr-name", "rail", K("jr"), ["get", "name"], 11, ink, 10.6, 600));
layers.push(lineLabel("subway-name", "rail", K("subway"), ["get", "name"], 11, "#3c4043", 11.4, 500));
layers.push(lineLabel("agt-name", "rail", K("agt"), ["get", "title"], 11, "#3f6a99", 11.0, 500));
layers.push(lineLabel("road-name", "rail", K("road-name"), ["get", "name"], 11, "#8a5414", 10.6, 600));
// 見えている所に置く名前（市区町村）：地図を動かすたびに、区域のうち画面に見えている部分のまん中あたりへ置き直す
layers.push({ id: "area-label", type: "symbol", source: "area-label",
  layout: { "text-field": ["get", "name"], "text-font": FONT, "text-size": ["match", ["get", "level"], "city", 15, "town", 12.5, 11.5],
    "text-letter-spacing": ["match", ["get", "level"], "ward", 0.2, 0.3], "symbol-sort-key": ["match", ["get", "level"], "city", 0, "town", 1, 2], "text-padding": 4 },
  paint: { "text-color": ["match", ["get", "level"], "ward", ink, "#3c4043"], "text-halo-color": halo, "text-halo-width": ["match", ["get", "level"], "ward", 1.5, 2] } });
// 駅名：線路の上下左右のうち空いている所に置く（text-variable-anchor）
const stnLabel = (id, k, size, color, minz, extra = {}) => ({ id, type: "symbol", source: "rail", filter: ["all", K(k), ...(extra.filter || [])], minzoom: minz,
  layout: { "text-field": ["get", "name"], "text-font": FONT, "text-size": size, "text-variable-anchor": ["top", "bottom", "right", "left"],
    "text-radial-offset": 0.7, "text-justify": "auto", "symbol-sort-key": extra.sort || 0, "text-padding": 1 },
  paint: { "text-color": color, "text-halo-color": halo, "text-halo-width": 1.6 } });
layers.push(stnLabel("stn-big", "stn", 13, "#35383b", 0, { filter: [["get", "big"]], sort: 0 }));
layers.push(stnLabel("stn-minor", "stn", 11.5, "#35383b", 10.9, { filter: [["!", ["get", "big"]]], sort: 1 }));
layers.push(stnLabel("jrstn-l", "jrstn", 11, "#3c4043", 10.4, { sort: 2 }));
layers.push(stnLabel("substn-l", "substn", 10.5, "#3c4043", 11.6, { filter: [["!", ["get", "dup"]]], sort: 3 }));
layers.push(stnLabel("ic-l", "ic", 10, "#8a5414", 11.8, { sort: 4 }));

const map = new maplibregl.Map({
  container: "plan-map", bounds: BOUNDS, fitBoundsOptions: { padding: 40 }, maxZoom: 19.5, minZoom: 8, renderWorldCopies: false, attributionControl: false,
  style: { version: 8, sources: { land: { type: "geojson", data: LAND, maxzoom: 20, tolerance: 0.2 }, rail: { type: "geojson", data: RAIL, maxzoom: 20, tolerance: 0.2 },
    "area-label": { type: "geojson", data: { type: "FeatureCollection", features: [] } } }, layers },
});
// ---- 見えている所に置く名前の計算
// 区域（経度・緯度の多角形）を画面の範囲で切り取り（Sutherland–Hodgman）、残った部分の中で縁からいちばん離れた点（格子で探す）に名前を置く。
// 見えている部分が画面の ratio より小さい区域・ズームが足りない区（ward はズーム 10.6 から）・市町村（ズーム 7 から）は出さない
const AREAS = LAND.features.filter(f => f.properties.k === "area");
const clip = (ring, w, s, e, n) => {
  let out = ring;
  const edges = [[p => p[0] >= w, (a, b) => [w, a[1] + (b[1] - a[1]) * (w - a[0]) / (b[0] - a[0])]], [p => p[0] <= e, (a, b) => [e, a[1] + (b[1] - a[1]) * (e - a[0]) / (b[0] - a[0])]],
                 [p => p[1] >= s, (a, b) => [a[0] + (b[0] - a[0]) * (s - a[1]) / (b[1] - a[1]), s]], [p => p[1] <= n, (a, b) => [a[0] + (b[0] - a[0]) * (n - a[1]) / (b[1] - a[1]), n]]];
  for (const [inside, cut] of edges) {
    const src = out; out = [];
    for (let i = 0; i < src.length; i++) {
      const a = src[i], b = src[(i + 1) % src.length], ia = inside(a), ib = inside(b);
      if (ia) out.push(a);
      if (ia !== ib) out.push(cut(a, b));
    }
    if (!out.length) break;
  }
  return out;
};
const areaOf = r => { let a = 0; for (let i = 0; i < r.length; i++) { const p = r[i], q = r[(i + 1) % r.length]; a += p[0] * q[1] - q[0] * p[1]; } return a / 2; };
const inRing = (r, x, y) => { let c = false; for (let i = 0, j = r.length - 1; i < r.length; j = i++) { const a = r[i], b = r[j]; if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c; } return c; };
const edgeDist = (r, x, y) => { let d = Infinity; for (let i = 0; i < r.length; i++) { const a = r[i], b = r[(i + 1) % r.length]; const dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy;
  const t = L ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L)) : 0; d = Math.min(d, Math.hypot(x - a[0] - dx * t, y - a[1] - dy * t)); } return d; };
function placeAreaLabels() {
  const b = map.getBounds(), z = map.getZoom();
  const w = b.getWest(), s = b.getSouth(), e = b.getEast(), n = b.getNorth(), view = (e - w) * (n - s);
  const out = [];
  for (const f of AREAS) {
    const lv = f.properties.level;
    if (lv === "ward" && z < 10.6) continue;
    if (lv === "ward" && z > 14.5) continue;
    let best = null;
    for (const poly of f.geometry.coordinates) {
      const r = clip(poly[0].slice(0, -1), w, s, e, n);
      if (r.length < 3) continue;
      const a = Math.abs(areaOf(r));
      if (a < view * (lv === "ward" ? 0.01 : 0.015)) continue;
      if (!best || a > best.a) best = { r, a };
    }
    if (!best) continue;
    let xs = best.r.map(p => p[0]), ys = best.r.map(p => p[1]);
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), pt = null, bd = -1;
    for (let k = 0; k < 2; k++) {          // 粗い格子で探してから、いちばん良い所のまわりを細かく
      const N = 14;
      for (let i = 0; i <= N; i++) for (let j = 0; j <= N; j++) {
        const x = x0 + (x1 - x0) * i / N, y = y0 + (y1 - y0) * j / N;
        if (!inRing(best.r, x, y)) continue;
        const d = edgeDist(best.r, x, y);
        if (d > bd) { bd = d; pt = [x, y]; }
      }
      if (!pt) break;
      const hx = (x1 - x0) / 14, hy = (y1 - y0) / 14; x0 = pt[0] - hx; x1 = pt[0] + hx; y0 = pt[1] - hy; y1 = pt[1] + hy;
    }
    if (pt) out.push({ type: "Feature", properties: { name: f.properties.name, level: lv }, geometry: { type: "Point", coordinates: pt } });
  }
  map.getSource("area-label").setData({ type: "FeatureCollection", features: out });
}
map.on("load", placeAreaLabels); map.on("moveend", placeAreaLabels);
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
map.on("load", () => { window.MAP_READY = true; });
map.on("error", e => { (window.MAP_ERRORS = window.MAP_ERRORS || []).push(String(e.error && e.error.message)); console.error(e.error); });
window.PLAN_MAP = map;
})();
