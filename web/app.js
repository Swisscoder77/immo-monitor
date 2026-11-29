/* Immo-Monitor – Karte und Statistik. Liest data/listings.geojson, data/stats.json, data/meta.json. */
{
const CAT = {APARTMENT:"Wohnung",HOUSE:"Haus",ROOM:"Zimmer/WG",COMMERCIAL:"Gewerbe",PARKING:"Parkplatz",PLOT:"Bauland",OTHER:"Andere"};
const OFF = {RENT:"Miete",SALE:"Kauf"};
// Kennzahl für die Farbe: CHF/m² wo die Fläche aussagekräftig ist, sonst der Preis
const BY_M2 = new Set(["APARTMENT","HOUSE","COMMERCIAL","OTHER"]);
const COLORS = ["#1f9d8a","#8cc084","#f0b429","#f07c3c","#e0115f"], NOVAL = "#64748b";
const NEW_DAYS = 7;   // so lange gilt ein Inserat als «neu» (dunkler Rand)
const metric = p => BY_M2.has(p.c) ? p.pm : p.p;
const unit = (o,c) => BY_M2.has(c) ? (o==="RENT" ? "CHF/m² u. Jahr" : "CHF/m²") : (o==="RENT" ? "CHF/Monat" : "CHF");
const fmtN = v => v == null ? "–" : v >= 1e6 ? (v/1e6).toFixed(v >= 1e7 ? 0 : 1).replace(".", ",") + " Mio" : Math.round(v).toLocaleString("de-CH").replace(/[’’]/g, "'");
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const chf = v => v == null ? "–" : "CHF " + Math.round(v).toLocaleString("de-CH").replace(/[’’]/g, "'");
const short = v => v == null ? "–" : v >= 1e6 ? (v/1e6).toFixed(2).replace(".", ",") + " Mio." : chf(v);
const median = a => { if (!a.length) return null; const s=[...a].sort((x,y)=>x-y), m=s.length>>1; return s.length%2 ? s[m] : (s[m-1]+s[m])/2; };
const dateCH = d => d ? d.slice(8,10)+"."+d.slice(5,7)+"."+d.slice(0,4) : "";
const $ = id => document.getElementById(id);

const S = { all: [], shown: [], stats: null, meta: null, latest: null, sort: "new", breaks: {} };
const daysAgo = n => S.latest ? new Date(new Date(S.latest) - n*864e5).toISOString().slice(0,10) : null;

// ---------- Preisklassen: Quintile je Angebot + Objektart über alle Daten (fix, unabhängig vom Filter) ----------
function nice(v) { if (!v) return v; const e = Math.pow(10, Math.floor(Math.log10(v)) - 1); return Math.round(v / e) * e; }
function computeBreaks() {
  const vals = {};
  for (const x of S.all) { const p = x.properties, v = metric(p);
    if (v > 0) (vals[p.o+"|"+p.c] ||= []).push(v);
    if (p.p > 0) (vals[p.o+"|"+p.c+"|p"] ||= []).push(p.p); }   // Ersatz, wenn die Fläche fehlt
  S.breaks = {};
  for (const [k, v] of Object.entries(vals)) {
    v.sort((a,b) => a-b);
    S.breaks[k] = { n: v.length, b: [.2,.4,.6,.8].map(q => nice(v[Math.min(v.length-1, Math.floor(q*v.length))])) };
  }
}
function cls(p) {
  const v = metric(p), br = S.breaks[p.o+"|"+p.c];
  if (v > 0 && br) return br.b.filter(b => v >= b).length;
  // ohne m²-Angabe: Preisklasse nach Preis innerhalb der Objektart
  const bp = S.breaks[p.o+"|"+p.c+"|p"];
  if (p.p > 0 && bp) return bp.b.filter(b => p.p >= b).length;
  return -1;
}
const form = $("filters");

// ---------- Karte ----------
const map = new maplibregl.Map({
  container: "map",
  style: "https://tiles.openfreemap.org/styles/positron",
  center: [8.60, 47.33], zoom: 9.2,
  customAttribution: "Inserate: Flatfox u.a. · Gemeinden: swisstopo",
});
map.addControl(new maplibregl.NavigationControl({showCompass:false}), "top-right");
const ready = new Promise(r => map.on("load", r));

const clsColor = ["match", ["get","cls"], 0,COLORS[0], 1,COLORS[1], 2,COLORS[2], 3,COLORS[3], 4,COLORS[4], NOVAL];
const clsHex = c => COLORS[c] || NOVAL;
const countable = [">=",["get","cls"],0];

async function initLayers() {
  await ready;
  map.addSource("l", {type:"geojson", data:{type:"FeatureCollection",features:[]}, cluster:true, clusterMaxZoom:14, clusterRadius:42,
    // Cluster-Farbe = mittlere Preisklasse der Inserate darin
    clusterProperties:{cs:["+",["case",countable,["get","cls"],0]], cn:["+",["case",countable,1,0]]}});
  map.addLayer({id:"clusters", type:"circle", source:"l", filter:["has","point_count"], paint:{
    "circle-color":["case",["==",["get","cn"],0],"#94a3b8",
      ["interpolate",["linear"],["/",["get","cs"],["get","cn"]],0,COLORS[0],1,COLORS[1],2,COLORS[2],3,COLORS[3],4,COLORS[4]]],
    "circle-opacity":.88, "circle-stroke-color":"#fff", "circle-stroke-width":2,
    "circle-radius":["step",["get","point_count"],14,25,19,100,25,500,32]}});
  map.addLayer({id:"cluster-count", type:"symbol", source:"l", filter:["has","point_count"], layout:{
    "text-field":["get","point_count_abbreviated"], "text-size":12, "text-font":["Noto Sans Bold"]},
    paint:{"text-color":"#fff", "text-halo-color":"#0b1f4b", "text-halo-width":1.2}});
  // aktiv = gefüllt, entfernt = blasser Ring in der Preisfarbe, neu = dunkler Rand
  map.addLayer({id:"pts", type:"circle", source:"l", filter:["!",["has","point_count"]],
    layout:{"circle-sort-key":["case",["==",["get","rm"],1],0,["==",["get","nw"],1],2,1]}, paint:{
    "circle-color":clsColor, "circle-opacity":["case",["==",["get","rm"],1],.35,.92],
    "circle-radius":["interpolate",["linear"],["zoom"],9,4,14,8],
    "circle-stroke-color":["case",["==",["get","nw"],1],"#0b1f4b",["==",["get","rm"],1],clsColor,"#fff"],
    "circle-stroke-width":["case",["==",["get","nw"],1],2.5,["==",["get","rm"],1],1.8,1]}});
  map.on("click","clusters", async e => {
    const f = map.queryRenderedFeatures(e.point,{layers:["clusters"]})[0];
    const z = await map.getSource("l").getClusterExpansionZoom(f.properties.cluster_id);
    map.easeTo({center:f.geometry.coordinates, zoom:z});
  });
  map.on("click","pts", e => openPopup(e.features[0].properties.id));
  for (const l of ["clusters","pts"]) {
    map.on("mouseenter", l, () => map.getCanvas().style.cursor = "pointer");
    map.on("mouseleave", l, () => map.getCanvas().style.cursor = "");
  }
  map.on("moveend", renderList);
}

// ---------- Filter ----------
function filters() {
  const f = Object.fromEntries(new FormData(form));
  delete f.cat;
  f.cats = [...form.querySelectorAll("input[name=cat]:checked")].map(e => e.value);
  f.active = form.active.checked; f.removed = form.removed.checked; f.dups = form.dups.checked;
  f.rdays = form.rdays.value;
  return f;
}
function apply() {
  const f = filters(), num = v => v === "" || v == null ? null : +v;
  const rmin=num(f.rmin), rmax=num(f.rmax), pmax=num(f.pmax), days=num(f.days), rdays=num(f.rdays);
  const since = days ? daysAgo(days-1) : null, rmSince = rdays ? daysAgo(rdays-1) : null, newSince = daysAgo(NEW_DAYS-1);
  const cats = new Set(f.cats), g = (f.g||"").trim().toLowerCase();
  form.rdays.disabled = !f.removed;
  S.shown = S.all.filter(x => { const p = x.properties;
    if (p.x ? !f.removed : !f.active) return false;
    if (p.x && rmSince && p.x < rmSince) return false;
    if (!f.dups && p.d) return false;
    if (p.o !== f.o) return false;
    if (!cats.has(p.c)) return false;
    if (f.k && p.k !== f.k) return false;
    if (g && !(p.g||"").toLowerCase().includes(g)) return false;
    if (rmin != null && !(p.r >= rmin)) return false;
    if (rmax != null && !(p.r <= rmax)) return false;
    if (pmax != null && !(p.p <= pmax)) return false;
    if (since && p.f < since) return false;
    if (p.x && cls(p) < 0) return false;   // entfernte ohne jede Preisangabe: keine Aussage, nicht grau zeigen
    return true; });
  for (const x of S.shown) { const p = x.properties;
    p.cls = cls(p); p.rm = p.x ? 1 : 0; p.nw = !p.x && newSince && p.f >= newSince ? 1 : 0;
    p.drop = p.h ? (p.h[p.h.length-1][1] - p.h[0][1]) / p.h[0][1] : 0; }
  const src = map.getSource("l");
  if (src) src.setData({type:"FeatureCollection", features:S.shown});
  renderSummary(f); renderLegend(f); renderList(); if (!$("viewStats").hidden) renderStats();
  try { localStorage.setItem("immoFilters2", JSON.stringify(f)); } catch {}
}
form.addEventListener("input", apply);
form.addEventListener("reset", () => setTimeout(apply));
$("sort").addEventListener("change", e => { S.sort = e.target.value; renderList(); });

function renderSummary(f) {
  const ps = S.shown.map(x => x.properties), act = ps.filter(p => !p.x);
  const loc = n => n.toLocaleString("de-CH").replace(/[’’]/g, "'");
  let html = `<div class="top"><div><b>${loc(act.length)}</b><span>aktiv</span></div>` +
    `<div><b>${loc(act.filter(p => p.nw).length)}</b><span>neu (${NEW_DAYS} Tage)</span></div>` +
    `<div><b>${loc(ps.length - act.length)}</b><span>entfernt angezeigt</span></div></div>`;
  // Kennzahlen je Objektart getrennt – die Einheiten sind nicht vergleichbar
  const rows = f.cats.map(c => {
    const a = act.filter(p => p.c === c), r = ps.filter(p => p.x && p.c === c);
    if (!a.length && !r.length) return "";
    const med = l => fmtN(median(l.map(metric).filter(v => v > 0)));
    return `<tr><td>${esc(CAT[c])}</td><td>${a.length}</td><td>${a.filter(p => p.nw).length}</td>
      <td>${esc(med(a))}</td><td>${f.removed ? esc(med(r)) : "–"}</td></tr>`;
  }).join("");
  if (rows) html += `<table class="sumtab"><thead><tr><th>Objektart</th><th>aktiv</th><th>neu</th><th>Median aktiv</th>
    <th>Median entfernt</th></tr></thead><tbody>${rows}</tbody></table>`;
  $("sum").innerHTML = html;
}

function renderLegend(f) {
  const rows = f.cats.map(c => {
    const br = S.breaks[f.o+"|"+c]; if (!br) return "";
    const lab = i => i === 0 ? "< " + fmtN(br.b[0]) : "≥ " + fmtN(br.b[i-1]);
    return `<div class="row"><b>${esc(CAT[c])}<small>${esc(unit(f.o, c))}</small></b>` +
      COLORS.map((col, i) => `<span title="${esc(lab(i))}"><i style="background:${col}"></i>${esc(lab(i))}</span>`).join("") + `</div>`;
  }).join("");
  $("legend").innerHTML = (rows || `<p class="hint">Keine Daten für die gewählten Objektarten.</p>`) +
    `<div class="sym"><span><i style="background:${COLORS[2]}"></i>aktiv</span>` +
    `<span><i style="background:${COLORS[2]}59;border:1.5px solid ${COLORS[2]}"></i>entfernt</span>` +
    `<span><i style="background:${COLORS[2]};border:2.5px solid #0b1f4b"></i>neu (${NEW_DAYS} T.)</span>` +
    `<span><i style="background:${NOVAL}"></i>ohne Angabe</span></div>`;
}

function renderList() {
  const b = map.getBounds ? map.getBounds() : null;
  let items = S.shown.filter(x => !b || b.contains(x.geometry.coordinates)).map(x => x.properties);
  const by = {new:(a,b)=>(b.f||"").localeCompare(a.f||""), cheap:(a,b)=>(a.p??1e12)-(b.p??1e12),
              pm:(a,b)=>(a.pm??1e12)-(b.pm??1e12), drop:(a,b)=>a.drop-b.drop}[S.sort];
  items.sort(by);
  const n = items.length; items = items.slice(0, 150);
  $("list").innerHTML = items.map(p => `<li tabindex="0" data-id="${esc(p.id)}">
    <span class="dot" style="${p.x ? `border:2px solid ${clsHex(p.cls)};background:${clsHex(p.cls)}59` : `background:${clsHex(p.cls)}`}"></span>
    <span><span class="t">${esc(p.t || CAT[p.c] || "Inserat")}</span>
      <span class="m">${esc([p.r && p.r+" Zi.", p.a && p.a+" m²", p.g || p.ci].filter(Boolean).join(" · "))}
      ${p.nw?'<span class="tag new">neu</span>':""}${p.drop<0?'<span class="tag down">'+Math.round(p.drop*100)+' %</span>':""}${p.x?'<span class="tag gone">weg</span>':""}</span></span>
    <span class="p">${esc(short(p.p))}<small>${p.pm?esc(chf(p.pm))+"/m²":""}</small></span></li>`).join("")
    + (n > 150 ? `<li class="m" style="display:block;cursor:default">… ${n-150} weitere – Karte zoomen oder Filter setzen</li>` : "")
    + (n === 0 ? `<li class="m" style="display:block;cursor:default">Keine Inserate im Ausschnitt.</li>` : "");
}
$("list").addEventListener("click", e => { const li = e.target.closest("li[data-id]"); if (li) openPopup(li.dataset.id, true); });
$("list").addEventListener("keydown", e => { if (e.key === "Enter") { const li = e.target.closest("li[data-id]"); if (li) openPopup(li.dataset.id, true); }});

// ---------- Popup ----------
let popup;
function spark(h) {
  if (!h || h.length < 2) return "";
  const W=240,H=50, ps=h.map(x=>x[1]), mn=Math.min(...ps), mx=Math.max(...ps), t0=+new Date(h[0][0]), t1=+new Date(h[h.length-1][0])||t0+1;
  const pts = h.map(([d,v]) => [((+new Date(d)-t0)/(t1-t0||1))*(W-8)+4, mx===mn?H/2:H-6-((v-mn)/(mx-mn))*(H-12)]);
  const path = pts.map((p,i)=> (i? "H"+p[0].toFixed(1)+"V" : "M"+p[0].toFixed(1)+",") + p[1].toFixed(1)).join("");
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-label="Preisverlauf"><path d="${path}" fill="none" stroke="#e0115f" stroke-width="2"/></svg>
    <div class="m">${h.map(([d,v])=>esc(dateCH(d))+": "+esc(short(v))).join("<br>")}</div>`;
}
function openPopup(id, fly) {
  const x = S.all.find(f => f.properties.id === id); if (!x) return;
  const p = x.properties;
  if (fly) map.flyTo({center:x.geometry.coordinates, zoom:Math.max(map.getZoom(), 15)});
  popup?.remove();
  const html = `<div class="pop"><h3>${esc(p.t || CAT[p.c])}</h3>
    <div class="m">${esc([p.z, p.ci].filter(Boolean).join(" "))}${p.g && p.g!==p.ci?" · Gemeinde "+esc(p.g):""}</div>
    <dl><dt>${esc(OFF[p.o]||p.o)}</dt><dd>${esc(short(p.p))}${p.o==="RENT"?" /Mt.":""}</dd>
    ${p.pm?`<dt>pro m²${p.o==="RENT"?" u. Jahr":""}</dt><dd>${esc(chf(p.pm))}</dd>`:""}
    ${p.cls>=0?`<dt>Preisklasse ${esc(CAT[p.c])}</dt><dd><span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:${clsHex(p.cls)}"></span> ${p.cls+1} von 5</dd>`:""}
    ${p.r?`<dt>Zimmer</dt><dd>${esc(p.r)}</dd>`:""}${p.a?`<dt>Fläche</dt><dd>${esc(p.a)} m²</dd>`:""}
    ${p.y?`<dt>Baujahr</dt><dd>${esc(p.y)}</dd>`:""}
    <dt>Erstmals gesehen</dt><dd>${esc(dateCH(p.f))}</dd>
    ${p.x?`<dt>Entfernt am</dt><dd>${esc(dateCH(p.x))}</dd>`:`<dt>Zuletzt gesehen</dt><dd>${esc(dateCH(p.l))}</dd>`}
    <dt>Quelle</dt><dd>${esc(p.s)}</dd>${p.ag?`<dt>Anbieter</dt><dd>${esc(p.ag)}</dd>`:""}</dl>
    ${spark(p.h)}
    ${p.d?`<p class="m">Duplikat von ${esc(p.d)}</p>`:""}
    ${/^https?:\/\//.test(p.u||"")?`<a href="${esc(p.u)}" target="_blank" rel="noopener">Zum Inserat ↗</a>`:""}</div>`;
  popup = new maplibregl.Popup({maxWidth:"320px"}).setLngLat(x.geometry.coordinates).setHTML(html).addTo(map);
}

// ---------- Statistik ----------
function lineChart(svg, series, fmt) {
  const draw = () => {
    const W=svg.clientWidth, H=svg.clientHeight, m={l:52,r:10,t:10,b:24};
    const pts = series.flatMap(s => s.data);
    if (pts.length < 2) { svg.innerHTML = `<text x="10" y="24" font-size="13" fill="currentColor">Noch zu wenige Tage für einen Verlauf.</text>`; return; }
    const ts = pts.map(p=>+new Date(p[0])), vs = pts.map(p=>p[1]);
    const t0=Math.min(...ts), t1=Math.max(...ts), v0=Math.min(...vs)*.97, v1=Math.max(...vs)*1.03;
    const X=t=>m.l+(t-t0)/(t1-t0||1)*(W-m.l-m.r), Y=v=>H-m.b-(v-v0)/(v1-v0||1)*(H-m.t-m.b);
    let s = "";
    for (let i=0;i<=3;i++){ const v=v0+(v1-v0)*i/3; s+=`<line x1="${m.l}" x2="${W-m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${m.l-6}" y="${Y(v)+4}" font-size="11" text-anchor="end" fill="var(--mute)">${esc(fmt(v))}</text>`; }
    for (const t of [t0,t1]) s+=`<text x="${X(t)}" y="${H-6}" font-size="11" text-anchor="${t===t0?"start":"end"}" fill="var(--mute)">${esc(dateCH(new Date(t).toISOString()))}</text>`;
    for (const se of series) { if (!se.data.length) continue;
      s+=`<path d="M${se.data.map(p=>X(+new Date(p[0])).toFixed(1)+","+Y(p[1]).toFixed(1)).join("L")}" fill="none" stroke="${se.color}" stroke-width="2.2"/>`;
      const l=se.data[se.data.length-1]; s+=`<text x="${X(+new Date(l[0]))-4}" y="${Y(l[1])-6}" font-size="11" font-weight="700" text-anchor="end" fill="${se.color}">${esc(se.name)}</text>`; }
    svg.innerHTML = s;
  };
  draw(); (svg._ro ||= new ResizeObserver(draw)).observe(svg); svg._draw = draw;
}
function renderStats() {
  if (!S.stats) return;
  const f = filters(), o = f.o, c = $("statCat").value, key = BY_M2.has(c) ? "median_price_m2" : "median_price";
  $("statsHint").textContent = `${OFF[o]} · ${CAT[c]} · ${unit(o, c)} · Median aller aktiven Inserate pro Tag`;
  const rows = S.stats.canton_daily.filter(r => r.offer_type===o && r.category===c);
  const ser = k => rows.filter(r=>r.kanton===k && r[key]).map(r=>[r.date, r[key]]);
  const ks = f.k ? [f.k] : ["ZG","ZH"], col = {ZG:"#e0115f", ZH:"#0b1f4b"};
  lineChart($("chart"), ks.map(k=>({name:k, color:col[k], data:ser(k)})), fmtN);
  const agg = {}; for (const r of rows) if (!f.k || r.kanton===f.k) {
    const a = agg[r.date] ||= [0,0]; a[0]+=r.n_new||0; a[1]+=r.n_removed||0; }
  const days = Object.keys(agg).sort();
  lineChart($("chart2"), [{name:"neu", color:"#1f9d8a", data:days.map(d=>[d,agg[d][0]])},{name:"weg", color:"#9ca3af", data:days.map(d=>[d,agg[d][1]])}], v=>Math.round(v));
  $("gemUnit").textContent = "Median " + unit(o, c);
  const gm = S.stats.gemeinde_monthly, last = gm.length ? gm[gm.length-1].month : null;
  const gr = gm.filter(r => r.month===last && r.offer_type===o && r.category===c && (!f.k||r.kanton===f.k)).sort((a,b)=>(b[key]||0)-(a[key]||0));
  $("gemTable").tBodies[0].innerHTML = gr.map(r=>`<tr><td>${esc(r.gemeinde)} <span class="m">${esc(r.kanton)}</span></td><td>${esc(r.n_active)}</td><td>${esc(fmtN(r[key]))}</td></tr>`).join("") || `<tr><td colspan="3">Keine Daten</td></tr>`;
  $("domTable").tBodies[0].innerHTML = S.stats.days_on_market.filter(r=>(!f.k||r.kanton===f.k) && r.offer_type===o).map(r=>`<tr><td>${esc(r.kanton)}</td><td>${esc(CAT[r.category]||r.category)}</td><td>${esc(r.avg_days)}</td><td>${esc(r.n)}</td></tr>`).join("") || `<tr><td colspan="4">Noch keine entfernten Inserate</td></tr>`;
}
$("statCat").addEventListener("change", renderStats);
function tab(stats) {
  $("tabList").setAttribute("aria-selected", !stats); $("tabStats").setAttribute("aria-selected", stats);
  $("viewList").hidden = stats; $("viewStats").hidden = !stats; if (stats) renderStats();
}
$("tabList").onclick = () => tab(false); $("tabStats").onclick = () => tab(true);

// ---------- Laden ----------
(async () => {
  try { const saved = JSON.parse(localStorage.getItem("immoFilters2") || "null");
    if (saved) for (const [k,v] of Object.entries(saved)) {
      if (k === "cats") { for (const el of form.querySelectorAll("input[name=cat]")) el.checked = v.includes(el.value); continue; }
      const el = form.elements[k]; if (!el || !el.tagName) continue;
      if (el.type === "checkbox") el.checked = !!v;
      else if (el.tagName !== "SELECT" || [...el.options].some(o => o.value === v)) el.value = v;
    }
  } catch {}
  const get = async u => { const r = await fetch(u, {cache:"no-cache"}); if (!r.ok) throw new Error(u+": "+r.status); return r.json(); };
  const layers = initLayers();
  try {
    const [gj, st, meta] = await Promise.all([get("data/listings.geojson"), get("data/stats.json"), get("data/meta.json")]);
    S.all = gj.features; S.stats = st; S.meta = meta; S.latest = meta.latest_data;
    for (const x of S.all) if (!CAT[x.properties.c]) x.properties.c = "OTHER";
    computeBreaks();
    $("stand").textContent = `Stand ${dateCH(meta.latest_data)} · ${meta.active.toLocaleString("de-CH")} aktive Inserate · Quellen: ${meta.sources.join(", ")}`;
    $("demo").hidden = !meta.demo;
    $("gemList").innerHTML = [...new Set(S.all.map(x=>x.properties.g).filter(Boolean))].sort().map(g=>`<option value="${esc(g)}">`).join("");
    const r = meta.runs[0];
    $("foot").innerHTML = r ? `Letzter Lauf: ${esc(r.source)}, ${esc((r.finished||r.started||"").slice(0,16).replace("T"," "))} UTC · ${esc(r.fetched)} gelesen, ${esc(r.new)} neu, ${esc(r.removed)} entfernt${r.complete?"":" · <b>unvollständig</b>"}<br>Karte © OpenStreetMap-Mitwirkende, OpenFreeMap.` : "";
  } catch (e) {
    $("stand").textContent = "Keine Daten gefunden. Zuerst «python -m immo run» oder «python -m immo demo» und danach «python -m immo export» ausführen.";
    console.error(e);
  }
  apply();               // Liste und Legende sofort, unabhängig von der Karte
  await layers; apply();
})();
}
