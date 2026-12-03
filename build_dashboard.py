#!/usr/bin/env python3
"""Build a self-contained dashboard.html from data/status.json and data/<ST>_master.csv.
Layers mirror the GIS map: Not Yet Determined / Determined (built) / Determined (no build date) / Hazard."""
import csv, json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
KEEP = ["ASN", "STATUS_LABEL", "STATE", "COUNTY", "CASE_LATITUDE", "CASE_LONGITUDE", "AGL_HEIGHT",
        "BUILT_DATE", "SUBMITTED_DATE", "FIRST_SEEN", "LAST_UPDATED"]
STALE_DAYS = 10  # red banner if the last successful pull is older than this

try:
    status = json.loads((DATA / "status.json").read_text(encoding="utf-8"))
except (FileNotFoundError, ValueError):
    status = {}
FAA_CASE_URL = "https://oeaaa.faa.gov/oeaaa/asn-display/asn-case-display-page.html?asn="

# Optional lookup exported from your GIS layer: data/enrichment*.csv with columns
# ASN, RepName, SprName, FWSStatus, ExpDate (header names are case-insensitive, extras ignored).
enrich = {}
for p in sorted(DATA.glob("enrichment*.csv")):
    with p.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            if r.get("asn"):
                enrich[r["asn"]] = r


def build_row(r):
    row = {k: r.get(k, "") for k in KEEP}
    e = enrich.get(row["ASN"], {})
    row.update(SPONSOR=e.get("sprname", ""), REP=e.get("repname", ""), FWS=e.get("fwsstatus", ""), EXP=e.get("expdate", ""))
    return row


states = {}
for p in sorted(DATA.glob("*_master.csv")):
    with p.open(newline="", encoding="utf-8") as f:
        states[p.name.split("_")[0]] = [build_row(r) for r in csv.DictReader(f)]

# Optional: your own CFE boundary polygons, drawn on the map. Embedded in dashboard.html at build time,
# so do not publish that file anywhere public. Set CFE_PATH = None to leave them out.
CFE_PATH = HERE.parent / "DTC AOIs" / "CFE Boundaries.geojson"
cfe = None
if CFE_PATH and CFE_PATH.exists():
    g = json.loads(CFE_PATH.read_text(encoding="utf-8"))
    cfe = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": f["geometry"],
         "properties": {k: f["properties"].get(k) for k in ("name", "type", "status", "acres")}}
        for f in g["features"] if f.get("geometry")]}

payload = json.dumps({"status": status, "states": states, "staleDays": STALE_DAYS, "caseUrl": FAA_CASE_URL,
                      "enriched": bool(enrich), "cfe": cfe}).replace("</", "<\\/")
html = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>FAA Turbine Tracker</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css">
<style>
:root{--bg:#fff;--fg:#1c2330;--mut:#667085;--card:#f4f6f9;--line:#dde2ea;--ok:#127a3f;--bad:#b42318;--warn:#a15c00}
@media (prefers-color-scheme:dark){:root{--bg:#12161d;--fg:#e6e9ef;--mut:#98a2b3;--card:#1b212b;--line:#2c3441;--ok:#4cc38a;--bad:#ff8a80;--warn:#f5b042}}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:16px}
h1{font-size:20px;margin:0 0 12px}h2{font-size:15px;margin:22px 0 8px}
.banner{padding:10px 14px;border-radius:8px;margin-bottom:8px;font-weight:600}
.banner.ok{background:color-mix(in srgb,var(--ok) 15%,transparent);color:var(--ok)}
.banner.bad{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}
.banner.warn{background:color-mix(in srgb,var(--warn) 15%,transparent);color:var(--warn)}
details{color:var(--mut);margin-bottom:6px}summary{cursor:pointer}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
th{color:var(--mut);font-weight:600;font-size:12px}
select{background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:5px 8px}
.layers{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.layer{display:flex;align-items:center;gap:8px;background:var(--card);border-radius:8px;padding:8px 12px;cursor:pointer;user-select:none}
.layer b{font-size:16px}.dot{width:12px;height:12px;border-radius:50%;display:inline-block}
#map{height:520px;border-radius:8px;border:1px solid var(--line)}
.scroll{overflow-x:auto}.note{color:var(--mut);font-size:12px;margin-top:6px}
</style></head><body><main>
<h1>FAA wind turbine tracker</h1>
<div class="note" id="asof" style="margin:-6px 0 10px"></div>
<div id="banners"></div>
<details><summary>Pull details</summary><div id="statusTable" class="scroll"></div></details>
<div>State <select id="sel"></select></div>
<div class="layers" id="layers"></div>
<div id="map"></div><div class="note" id="note"></div>
<h2>New or changed in the last 30 days</h2><div class="scroll" id="recent"></div>
</main>
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js"></script>
<script>
const D=__PAYLOAD__;
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const days=t=>t?(Date.now()-new Date(t))/864e5:Infinity;
const link=a=>`<a href="${D.caseUrl}${encodeURIComponent(a)}" target="_blank" rel="noopener">${esc(a)}</a>`;
// Same four layers as the GIS map. Terminated/withdrawn/expired cases are left out.
const CATS={notdet:['Not Yet Determined','#2f6fdb'],built:['Determined, with Build Date','#5dbb2f'],
  nobuild:['Determined, No Build Date','#f79009'],haz:['Determined Hazard','#9333ea']};
const cat=r=>{const s=(r.STATUS_LABEL||'').toLowerCase();
  if(/terminat|withdraw|expire/.test(s))return null;
  if(s.includes('no hazard'))return (r.BUILT_DATE&&r.BUILT_DATE!=='-')?'built':'nobuild';
  if(s.includes('hazard'))return 'haz';
  return /studying|reevaluat|comment|progress|pending|additional|review/.test(s)?'notdet':null};
const on={notdet:true,built:true,nobuild:true,haz:true};
function banners(){
  let h='';const names=Object.keys(D.status);
  if(!names.length)h='<div class="banner warn">No pulls recorded yet - run run_all.py once.</div>';
  names.forEach(s=>{const e=D.status[s];
    if(!e.ok)h+=`<div class="banner bad">${s}: last pull FAILED (${esc(e.last_run)}) - ${esc((e.error||'').slice(0,200))}</div>`;
    else if(days(e.last_success)>D.staleDays)h+=`<div class="banner bad">${s}: data is ${Math.floor(days(e.last_success))} days old</div>`;
    else if(e.warning)h+=`<div class="banner warn">${s}: ${esc(e.warning)}</div>`;});
  if(names.length&&!h)h='<div class="banner ok">All pulls succeeded and data is current.</div>';
  const last=names.map(s=>D.status[s].last_success).filter(Boolean).sort();
  if(last.length)$('asof').textContent='FAA data as of '+last[0].replace('T',' ')+' (oldest state). This page is a snapshot; it only changes when the pull is re-run.';
  $('banners').innerHTML=h;
  $('statusTable').innerHTML='<table><tr><th>State</th><th>Last run</th><th>Last success</th><th>Result</th><th>Pulled</th><th>New/changed</th><th>Total</th></tr>'+
   names.map(s=>{const e=D.status[s];return `<tr><td>${s}</td><td>${esc(e.last_run)}</td><td>${esc(e.last_success||'never')}</td><td style="color:var(--${e.ok?'ok':'bad'})">${e.ok?'OK':'FAILED'}</td><td>${e.pulled??''}</td><td>${e.changed??''}</td><td>${e.total??''}</td></tr>`}).join('')+'</table>';
}
const sel=$('sel');sel.add(new Option('All states','ALL'));Object.keys(D.states).forEach(s=>sel.add(new Option(s,s)));
let map,layer,cfeLayer,cfeOn=true,goHome=()=>{};
function render(){
  const st=sel.value,all=st==='ALL'?Object.entries(D.states).flatMap(([s,a])=>a.map(r=>({...r,STATE:s}))):(D.states[st]||[]);
  const counts={notdet:0,built:0,nobuild:0,haz:0};let hidden=0;
  all.forEach(r=>{const c=cat(r);if(c)counts[c]++;else hidden++});
  $('layers').innerHTML=Object.keys(CATS).map(k=>`<label class="layer"><input type="checkbox" data-k="${k}" ${on[k]?'checked':''}>
    <span class="dot" style="background:${CATS[k][1]}"></span>${CATS[k][0]} <b>${counts[k]}</b></label>`).join('')+
    (D.cfe?`<label class="layer"><input type="checkbox" data-k="cfe" ${cfeOn?'checked':''}><span class="dot" style="border:2px solid #fff;outline:1px solid #555;box-sizing:border-box"></span>CFE boundaries <b>${D.cfe.features.length}</b></label>`:'');
  document.querySelectorAll('#layers input').forEach(i=>i.onchange=()=>{if(i.dataset.k==='cfe')cfeOn=i.checked;else on[i.dataset.k]=i.checked;render()});
  $('note').textContent=hidden?`${hidden} terminated / withdrawn / expired cases are not shown.`:'';
  const rows=all.filter(r=>{const c=cat(r);return c&&on[c]});
  const recent=rows.filter(r=>days(r.LAST_UPDATED)<=30||days(r.FIRST_SEEN)<=30).sort((a,b)=>b.LAST_UPDATED.localeCompare(a.LAST_UPDATED));
  $('recent').innerHTML='<table><tr><th>Case</th><th>State</th><th>County</th><th>Layer</th><th>Status</th><th>AGL ft</th><th>Submitted</th>'+(D.enriched?'<th>Sponsor</th><th>Rep</th>':'')+'</tr>'+
   recent.slice(0,100).map(r=>`<tr><td>${link(r.ASN)}</td><td>${esc(r.STATE)}</td><td>${esc(r.COUNTY)}</td><td><span class="dot" style="background:${CATS[cat(r)][1]}"></span> ${CATS[cat(r)][0]}</td><td>${esc(r.STATUS_LABEL)}</td><td>${esc(r.AGL_HEIGHT)}</td><td>${esc(r.SUBMITTED_DATE)}</td>${D.enriched?`<td>${esc(r.SPONSOR)}</td><td>${esc(r.REP)}</td>`:''}</tr>`).join('')+'</table>'+
   (recent.length>100?`<div class="note">Showing 100 of ${recent.length}.</div>`:'');
  if(typeof L==='undefined')return;
  if(!map){map=L.map('map');
    const Home=L.Control.extend({options:{position:'topleft'},onAdd(){const b=L.DomUtil.create('a','leaflet-bar');b.href='#';b.title='Home: show all points';
      b.innerHTML='&#8962;';b.style.cssText='display:block;width:30px;height:30px;line-height:30px;text-align:center;font-size:20px;background:#fff;color:#222;text-decoration:none;border-radius:4px';
      L.DomEvent.disableClickPropagation(b);b.onclick=e=>{e.preventDefault();goHome()};return b}});
    map.addControl(new Home());
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',{maxZoom:17,attribution:'Tiles &copy; Esri'}).addTo(map);
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',{maxZoom:17}).addTo(map)}
  if(layer)layer.remove();
  if(cfeLayer){cfeLayer.remove();cfeLayer=null}
  // CFE polygons go in first so the turbine points sit on top and stay clickable
  if(D.cfe&&cfeOn)cfeLayer=L.geoJSON(D.cfe,{style:{color:'#fff',weight:2.5,fillColor:'#fff',fillOpacity:.1},
    onEachFeature:(f,l)=>{const p=f.properties;l.bindTooltip(esc(p.name),{sticky:true});
      l.bindPopup(`<b>${esc(p.name)}</b><br>${esc(p.type)} - ${esc(p.status)}<br>${Math.round(+p.acres||0).toLocaleString()} acres`)}}).addTo(map);
  const pts=rows.filter(r=>+r.CASE_LATITUDE&&+r.CASE_LONGITUDE);
  layer=L.layerGroup(pts.map(r=>L.circleMarker([+r.CASE_LATITUDE,+r.CASE_LONGITUDE],{radius:4,color:'#222',weight:.5,fillColor:CATS[cat(r)][1],fillOpacity:.9})
    .bindPopup(`<b>${link(r.ASN)}</b><br>${esc(r.STATUS_LABEL)}<br>${esc(r.COUNTY)} Co., ${esc(r.STATE)} - ${esc(r.AGL_HEIGHT)} ft AGL<br>Submitted ${esc(r.SUBMITTED_DATE)}`+
      (r.SPONSOR?`<br>Sponsor: ${esc(r.SPONSOR)}`:'')+(r.REP?`<br>Rep: ${esc(r.REP)}`:'')+(r.FWS?`<br>FWS: ${esc(r.FWS)}`:'')+(r.EXP?`<br>Expires: ${esc(r.EXP)}`:'')))).addTo(map);
  goHome=()=>{const b=pts.length?L.latLngBounds(pts.map(r=>[+r.CASE_LATITUDE,+r.CASE_LONGITUDE])):null;
    if(cfeLayer){const cb=cfeLayer.getBounds();if(b)b.extend(cb);else return map.fitBounds(cb.pad(.1))}
    if(b)map.fitBounds(b.pad(.05));else map.setView([35,-103],6)};
  if(!render.fitted||sel.value!==render.st){goHome();render.fitted=true;render.st=sel.value}
}
banners();sel.onchange=render;render();
</script></body></html>""".replace("__PAYLOAD__", payload)
(HERE / "dashboard.html").write_text(html, encoding="utf-8")
print(f"dashboard.html built: {sum(len(v) for v in states.values())} cases, {len(status)} state(s)")
