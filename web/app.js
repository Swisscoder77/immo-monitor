/* Immo-Monitor – Karte und Statistik. Liest data/listings.geojson, data/stats.json, data/meta.json. */
{
const CAT = {APARTMENT:"Wohnung",HOUSE:"Haus",ROOM:"Zimmer/WG",COMMERCIAL:"Gewerbe",PARKING:"Parkplatz",PLOT:"Bauland",OTHER:"Andere"};
const OFF = {RENT:"Miete",SALE:"Kauf"};
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const chf = v => v == null ? "–" : "CHF " + Math.round(v).toLocaleString("de-CH").replace(/[’’]/g, "'");
const short = v => v == null ? "–" : v >= 1e6 ? (v/1e6).toFixed(2).replace(".", ",") + " Mio." : chf(v);
const median = a => { if (!a.length) return null; const s=[...a].sort((x,y)=>x-y), m=s.length>>1; return s.length%2 ? s[m] : (s[m-1]+s[m])/2; };
const dateCH = d => d ? d.slice(8,10)+"."+d.slice(5,7)+"."+d.slice(0,4) : "";
const $ = id => document.getElementById(id);

const S = { all: [], shown: [], stats: null, meta: null, latest: null, sort: "new" };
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

function relColor() {
  return ["case", ["==", ["get","rm"], 1], "#9ca3af",
    ["==", ["get","rel"], -1], "#64748b",
    ["interpolate", ["linear"], ["get","rel"], 0.7, "#1f9d8a", 1, "#f0b429", 1.3, "#e0115f"]];
}
function relHex(rel, removed) {
  if (removed) return "#9ca3af"; if (rel < 0) return "#64748b";
  const t = Math.max(0, Math.min(1, (rel - 0.7) / 0.6)), lerp=(a,b,u)=>a.map((x,i)=>Math.round(x+(b[i]-x)*u));
  const c = t < .5 ? lerp([31,157,138],[240,180,41],t*2) : lerp([240,180,41],[224,17,95],(t-.5)*2);
  return `rgb(${c.join(",")})`;
}

async function initLayers() {
  await ready;
  map.addSource("l", {type:"geojson", data:{type:"FeatureCollection",features:[]}, cluster:true, clusterMaxZoom:14, clusterRadius:42});
  map.addLayer({id:"clusters", type:"circle", source:"l", filter:["has","point_count"], paint:{
    "circle-color":"#0b1f4b", "circle-opacity":.82, "circle-stroke-color":"#fff", "circle-stroke-width":2,
    "circle-radius":["step",["get","point_count"],14,25,19,100,25,500,32]}});
  map.addLayer({id:"cluster-count", type:"symbol", source:"l", filter:["has","point_count"], layout:{
    "text-field":["get","point_count_abbreviated"], "text-size":12, "text-font":["Noto Sans Bold"]}, paint:{"text-color":"#fff"}});
  map.addLayer({id:"pts", type:"circle", source:"l", filter:["!",["has","point_count"]], paint:{
    "circle-color":relColor(), "circle-radius":["interpolate",["linear"],["zoom"],9,4,14,8],
    "circle-stroke-color":["case",["==",["get","nw"],1],"#0b1f4b","#fff"], "circle-stroke-width":["case",["==",["get","nw"],1],2.5,1.2]}});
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
  f.removed = form.removed.checked; f.dups = form.dups.checked;
  return f;
}
function apply() {
  const f = filters(), num = v => v === "" || v == null ? null : +v;
  const rmin=num(f.rmin), rmax=num(f.rmax), pmax=num(f.pmax), days=num(f.days);
  const since = days && S.latest ? new Date(new Date(S.latest) - (days-1)*864e5).toISOString().slice(0,10) : null;
  const g = (f.g||"").trim().toLowerCase();
  S.shown = S.all.filter(x => { const p = x.properties;
    if (!f.removed && p.x) return false;
    if (!f.dups && p.d) return false;
    if (f.k && p.k !== f.k) return false;
    if (f.o && p.o !== f.o) return false;
    if (f.c && p.c !== f.c) return false;
    if (g && !(p.g||"").toLowerCase().includes(g)) return false;
    if (rmin != null && !(p.r >= rmin)) return false;
    if (rmax != null && !(p.r <= rmax)) return false;
    if (pmax != null && !(p.p <= pmax)) return false;
    if (since && p.f < since) return false;
    return true; });
  // Relativer Preis zum Median der Auswahl, getrennt nach Miete/Kauf und Objektart
  const groups = {};
  for (const x of S.shown) { const p=x.properties; if (p.pm && !p.x) (groups[p.o+p.c] ||= []).push(p.pm); }
  const med = Object.fromEntries(Object.entries(groups).map(([k,v]) => [k, median(v)]));
  for (const x of S.shown) { const p=x.properties, m=med[p.o+p.c];
    p.rel = p.pm && m ? +(p.pm/m).toFixed(3) : -1; p.rm = p.x ? 1 : 0; p.nw = p.f === S.latest ? 1 : 0;
    p.drop = p.h ? (p.h[p.h.length-1][1] - p.h[0][1]) / p.h[0][1] : 0; }
  const src = map.getSource("l");
  if (src) src.setData({type:"FeatureCollection", features:S.shown});
  renderSummary(); renderList(); if (!$("viewStats").hidden) renderStats();
  try { localStorage.setItem("immoFilters", JSON.stringify(f)); } catch {}
}
form.addEventListener("input", apply);
form.addEventListener("reset", () => setTimeout(apply));
$("sort").addEventListener("change", e => { S.sort = e.target.value; renderList(); });

function renderSummary() {
  const act = S.shown.filter(x => !x.properties.x).map(x => x.properties);
  const neu = act.filter(p => p.f === S.latest).length;
  $("sum").innerHTML =
    `<div><b>${act.length.toLocaleString("de-CH")}</b><span>aktiv · ${neu} neu heute</span></div>` +
    `<div><b>${esc(short(median(act.map(p=>p.p).filter(Boolean))))}</b><span>Median Preis</span></div>` +
    `<div><b>${esc(chf(median(act.map(p=>p.pm).filter(Boolean))))}</b><span>Median /m²${act.every(p=>p.o==="RENT")?" u. Jahr":""}</span></div>`;
}

function renderList() {
  const b = map.getBounds ? map.getBounds() : null;
  let items = S.shown.filter(x => !b || b.contains(x.geometry.coordinates)).map(x => x.properties);
  const by = {new:(a,b)=>(b.f||"").localeCompare(a.f||""), cheap:(a,b)=>(a.p??1e12)-(b.p??1e12),
              pm:(a,b)=>(a.pm??1e12)-(b.pm??1e12), drop:(a,b)=>a.drop-b.drop}[S.sort];
  items.sort(by);
  const n = items.length; items = items.slice(0, 150);
  $("list").innerHTML = items.map(p => `<li tabindex="0" data-id="${esc(p.id)}">
    <span class="dot" style="background:${relHex(p.rel, p.x)}"></span>
    <span><span class="t">${esc(p.t || CAT[p.c] || "Inserat")}</span>
      <span class="m">${esc([p.r && p.r+" Zi.", p.a && p.a+" m²", p.g || p.ci].filter(Boolean).join(" · "))}
      ${p.f===S.latest?'<span class="tag new">neu</span>':""}${p.drop<0?'<span class="tag down">'+Math.round(p.drop*100)+' %</span>':""}${p.x?'<span class="tag gone">weg</span>':""}</span></span>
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
    ${p.rel>0?`<dt>vs. Median Auswahl</dt><dd>${(p.rel>=1?"+":"")+Math.round((p.rel-1)*100)} %</dd>`:""}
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
  const f = filters(), o = f.o || "RENT", c = f.c || "APARTMENT";
  $("statsHint").textContent = `${OFF[o]} · ${CAT[c]} · ${o==="RENT"?"CHF/m² und Jahr":"CHF/m²"} · Median aller aktiven Inserate pro Tag`;
  const rows = S.stats.canton_daily.filter(r => r.offer_type===o && r.category===c);
  const ser = k => rows.filter(r=>r.kanton===k && r.median_price_m2).map(r=>[r.date, r.median_price_m2]);
  const ks = f.k ? [f.k] : ["ZG","ZH"], col = {ZG:"#e0115f", ZH:"#0b1f4b"};
  lineChart($("chart"), ks.map(k=>({name:k, color:col[k], data:ser(k)})), v=>Math.round(v).toLocaleString("de-CH").replace(/[’’]/g,"'"));
  const agg = {}; for (const r of S.stats.canton_daily) if ((!f.k||r.kanton===f.k) && r.offer_type===o && (!f.c||r.category===f.c)) {
    const a = agg[r.date] ||= [0,0]; a[0]+=r.n_new||0; a[1]+=r.n_removed||0; }
  const days = Object.keys(agg).sort();
  lineChart($("chart2"), [{name:"neu", color:"#1f9d8a", data:days.map(d=>[d,agg[d][0]])},{name:"weg", color:"#9ca3af", data:days.map(d=>[d,agg[d][1]])}], v=>Math.round(v));
  const gm = S.stats.gemeinde_monthly, last = gm.length ? gm[gm.length-1].month : null;
  const gr = gm.filter(r => r.month===last && r.offer_type===o && r.category===c && (!f.k||r.kanton===f.k)).sort((a,b)=>(b.median_price_m2||0)-(a.median_price_m2||0));
  $("gemTable").tBodies[0].innerHTML = gr.map(r=>`<tr><td>${esc(r.gemeinde)} <span class="m">${esc(r.kanton)}</span></td><td>${esc(r.n_active)}</td><td>${esc(chf(r.median_price_m2))}</td></tr>`).join("") || `<tr><td colspan="3">Keine Daten</td></tr>`;
  $("domTable").tBodies[0].innerHTML = S.stats.days_on_market.filter(r=>!f.k||r.kanton===f.k).map(r=>`<tr><td>${esc(r.kanton)}</td><td>${esc(OFF[r.offer_type]||r.offer_type)}</td><td>${esc(CAT[r.category]||r.category)}</td><td>${esc(r.avg_days)}</td><td>${esc(r.n)}</td></tr>`).join("") || `<tr><td colspan="5">Noch keine entfernten Inserate</td></tr>`;
}
function tab(stats) {
  $("tabList").setAttribute("aria-selected", !stats); $("tabStats").setAttribute("aria-selected", stats);
  $("viewList").hidden = stats; $("viewStats").hidden = !stats; if (stats) renderStats();
}
$("tabList").onclick = () => tab(false); $("tabStats").onclick = () => tab(true);

// ---------- Laden ----------
(async () => {
  try { const saved = JSON.parse(localStorage.getItem("immoFilters") || "null");
    if (saved) for (const [k,v] of Object.entries(saved)) { const el = form.elements[k]; if (!el) continue; if (el.type==="checkbox") el.checked=!!v; else el.value=v; }
  } catch {}
  const get = async u => { const r = await fetch(u, {cache:"no-cache"}); if (!r.ok) throw new Error(u+": "+r.status); return r.json(); };
  const layers = initLayers();
  try {
    const [gj, st, meta] = await Promise.all([get("data/listings.geojson"), get("data/stats.json"), get("data/meta.json")]);
    S.all = gj.features; S.stats = st; S.meta = meta; S.latest = meta.latest_data;
    $("stand").textContent = `Stand ${dateCH(meta.latest_data)} · ${meta.active.toLocaleString("de-CH")} aktive Inserate · Quellen: ${meta.sources.join(", ")}`;
    $("demo").hidden = !meta.demo;
    $("gemList").innerHTML = [...new Set(S.all.map(x=>x.properties.g).filter(Boolean))].sort().map(g=>`<option value="${esc(g)}">`).join("");
    const r = meta.runs[0];
    $("foot").innerHTML = r ? `Letzter Lauf: ${esc(r.source)}, ${esc((r.finished||r.started||"").slice(0,16).replace("T"," "))} UTC · ${esc(r.fetched)} gelesen, ${esc(r.new)} neu, ${esc(r.removed)} entfernt${r.complete?"":" · <b>unvollständig</b>"}<br>Karte © OpenStreetMap-Mitwirkende, OpenFreeMap.` : "";
  } catch (e) {
    $("stand").textContent = "Keine Daten gefunden. Zuerst «python -m immo run» oder «python -m immo demo» und danach «python -m immo export» ausführen.";
    console.error(e);
  }
  await layers; apply();
})();
}
