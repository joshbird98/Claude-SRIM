"""Self-contained HTML report for the STRATA vs SRIM comparison (no external files).

Charts are drawn in the browser as inline SVG from the embedded JSON, with hover
tooltips; every number shown in a chart is also in a table or in comparison.csv.
"""

from __future__ import annotations

import html
import json

_CSS = r"""
.viz-root{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;
 --grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--series-1:#257de0;--series-2:#f47230;--wash:rgba(37,125,224,.10);
 --good:#0aac23;--warning:#fbb315;--critical:#dc3c3d;--good-text:#006c10}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-1:#191919;
 --page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);
 --series-1:#338ced;--series-2:#e76624;--wash:rgba(51,140,237,.12);--good-text:#53c556}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;
 --text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);--series-1:#338ced;--series-2:#e76624;
 --wash:rgba(51,140,237,.12);--good-text:#53c556}
*{box-sizing:border-box}
body{margin:0}
.viz-root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--page);color:var(--text-primary);
 line-height:1.45;padding:24px 16px 64px}
.wrap{max-width:1180px;margin:0 auto}
h1{font-size:26px;margin:0 0 4px;font-weight:600}
h2{font-size:19px;margin:36px 0 8px;font-weight:600}
h3{font-size:15px;margin:18px 0 6px;font-weight:600}
p,li{font-size:14px}
.sub{color:var(--text-secondary);font-size:13px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:14px 16px;margin:10px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.tile .label{font-size:12px;color:var(--text-secondary)}
.tile .value{font-size:26px;font-weight:600;margin-top:2px}
.tile .note{font-size:12px;color:var(--text-secondary)}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:5px 8px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}
th{font-weight:600;color:var(--text-secondary);font-size:12px}
td.l,th.l{text-align:left;white-space:normal}
td{font-variant-numeric:tabular-nums}
.st{display:inline-flex;align-items:center;gap:4px;font-size:12px}
.st i{font-style:normal;display:inline-block;width:16px;height:16px;border-radius:8px;color:#fff;font-size:11px;
 line-height:16px;text-align:center;font-weight:700}
.st.good i{background:var(--good)} .st.warning i{background:var(--warning);color:#0b0b0b} .st.critical i{background:var(--critical)}
details{margin:6px 0}
summary{cursor:pointer;font-size:14px;padding:6px 0}
summary .sub{margin-left:6px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px}
.chart{position:relative}
.chart .ctitle{font-size:13px;font-weight:600;margin:2px 0 0}
.chart .csub{font-size:12px;color:var(--text-secondary);margin:0 0 4px}
.legend{display:flex;gap:14px;font-size:12px;color:var(--text-secondary);margin:2px 0 4px;flex-wrap:wrap}
.legend span{display:inline-flex;align-items:center;gap:6px}
.legend svg{overflow:visible}
svg text{fill:var(--text-secondary);font-size:11px;font-family:inherit}
.gridline{stroke:var(--grid);stroke-width:1}
.axisline{stroke:var(--axis);stroke-width:1}
.s1{stroke:var(--series-1)} .s2{stroke:var(--series-2)}
.f1{fill:var(--series-1)} .f2{fill:var(--series-2)}
.line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.band{fill:var(--wash);stroke:none}
.cross{stroke:var(--axis);stroke-width:1}
.dot{stroke:var(--surface-1);stroke-width:2}
.whisk{stroke:var(--series-1);stroke-width:1}
.zero{stroke:var(--text-secondary);stroke-width:1}
.rowhit{fill:transparent}
.rowhit:hover{fill:var(--wash)}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);
 border-radius:8px;padding:8px 10px;font-size:12px;box-shadow:0 4px 14px rgba(0,0,0,.12);display:none;z-index:10;max-width:320px}
.tip .t{color:var(--text-secondary);margin-bottom:4px}
.tip .r{display:flex;align-items:center;gap:8px;margin:2px 0}
.tip .r b{font-weight:600;font-variant-numeric:tabular-nums}
.tip .r span{color:var(--text-secondary)}
.note-box{border-left:3px solid var(--axis);padding:4px 12px;margin:8px 0;color:var(--text-primary)}
code{font-size:12.5px}
"""

_JS = r"""
(function(){
const DATA = JSON.parse(document.getElementById('report-data').textContent);
const NS = 'http://www.w3.org/2000/svg';
function S(tag, attrs, parent){const e=document.createElementNS(NS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);if(parent)parent.appendChild(e);return e;}
function H(tag, cls, parent, text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;if(parent)parent.appendChild(e);return e;}
function fmt(v, d){ if(v===null||v===undefined||!isFinite(v)) return '–'; const a=Math.abs(v);
  if(a!==0&&(a<1e-3||a>=1e6)) return v.toExponential(2);
  const digits = d!==undefined?d:(a>=1000?0:a>=100?1:a>=10?2:3); return v.toLocaleString('en-US',{maximumFractionDigits:digits,minimumFractionDigits:0}); }
function pct(v){ if(v===null||v===undefined||!isFinite(v)) return '–'; const s=(v*100).toFixed(Math.abs(v)<0.1?1:0); return (v>0?'+':'')+s+'%'; }
function nice(min,max,n){ if(!(isFinite(min)&&isFinite(max))||min===max){max=min+1;}
  const span=max-min, step0=span/Math.max(1,n), mag=Math.pow(10,Math.floor(Math.log10(step0))), r=step0/mag;
  const step=(r<1.5?1:r<3?2:r<7?5:10)*mag; const lo=Math.floor(min/step)*step, hi=Math.ceil(max/step)*step; const t=[];
  for(let v=lo; v<=hi+step*1e-6; v+=step) t.push(+v.toPrecision(12)); return t; }
function tickfmt(v){ const a=Math.abs(v); if(a>=1e4) return (v/1e3).toLocaleString('en-US',{maximumFractionDigits:1})+'K';
  if(a!==0&&a<1e-3) return v.toExponential(0); return v.toLocaleString('en-US',{maximumFractionDigits:4}); }

// ---------------------------------------------------------------- tooltip
const tip = H('div','tip',document.querySelector('.viz-root'));
function showTip(ev, title, rows){ tip.replaceChildren(); H('div','t',tip,title);
  for(const r of rows){ const d=H('div','r',tip); if(r.cls){const k=S('svg',{width:14,height:4},d); S('line',{x1:0,y1:2,x2:14,y2:2,class:'line '+r.cls},k);} H('b','',d,r.value); H('span','',d,r.label); }
  tip.style.display='block'; const pad=14; let x=ev.clientX+pad, y=ev.clientY+pad; const w=tip.offsetWidth, h=tip.offsetHeight;
  if(x+w>window.innerWidth-8) x=ev.clientX-w-pad; if(y+h>window.innerHeight-8) y=ev.clientY-h-pad; tip.style.left=x+'px'; tip.style.top=y+'px'; }
function hideTip(){ tip.style.display='none'; }

// ---------------------------------------------------------------- line chart (two series)
function innerW(host){ const cs=getComputedStyle(host); return host.getBoundingClientRect().width-parseFloat(cs.paddingLeft||0)-parseFloat(cs.paddingRight||0); }
function shortLabel(c){ let t=c.title.replace(/\s*\(.*?\)\s*/g,' ').replace(/->/g,'→').trim(); let s=c.id+' '+t; return s.length>27? s.slice(0,26)+'…' : s; }
function legend(host, items){ const lg=H('div','legend',host); for(const it of items){ const s=H('span','',lg);
  const k=S('svg',{width:16,height:4},s); S('line',{x1:0,y1:2,x2:16,y2:2,class:'line '+it.cls},k); H('span','',s,it.name);} }
function lineChart(host, spec){
  // spec: {title, sub, x:[], xLabel, series:[{name, cls, y:[]}], yLabel, logx}
  host.replaceChildren(); H('div','ctitle',host,spec.title); if(spec.sub) H('div','csub',host,spec.sub);
  legend(host, spec.series.map(s=>({name:s.name, cls:s.cls})));
  const W=Math.max(280, innerW(host)), Hh=200, m={l:52,r:22,t:8,b:34};
  const svg=S('svg',{width:W,height:Hh,role:'img','aria-label':spec.title},host);
  const xs=spec.x, lx=spec.logx?(v=>Math.log10(v)):(v=>v);
  let ymax=0; for(const s of spec.series) for(const v of s.y) if(v!==null&&isFinite(v)) ymax=Math.max(ymax,v);
  const yt=nice(0, ymax||1, 4); const y1=yt[yt.length-1];
  const x0=lx(xs[0]), x1=lx(xs[xs.length-1]);
  const X=v=>m.l+(lx(v)-x0)/(x1-x0||1)*(W-m.l-m.r), Y=v=>Hh-m.b-(v/y1)*(Hh-m.t-m.b);
  for(const t of yt){ S('line',{x1:m.l,x2:W-m.r,y1:Y(t),y2:Y(t),class:t===0?'axisline':'gridline'},svg);
    const tx=S('text',{x:m.l-6,y:Y(t)+4,'text-anchor':'end'},svg); tx.textContent=tickfmt(t); }
  const xt = spec.logx ? (()=>{const a=[];for(let e=Math.ceil(x0);e<=Math.floor(x1);e++)a.push(Math.pow(10,e));return a;})() : nice(xs[0], xs[xs.length-1], 5).filter(v=>v>=xs[0]-1e-9&&v<=xs[xs.length-1]+1e-9);
  for(const t of xt){ const tx=S('text',{x:X(t),y:Hh-m.b+16,'text-anchor':'middle'},svg); tx.textContent=tickfmt(t); }
  const xl=S('text',{x:(m.l+W-m.r)/2,y:Hh-4,'text-anchor':'middle'},svg); xl.textContent=spec.xLabel||'';
  for(const s of spec.series){ let d=''; s.y.forEach((v,i)=>{ if(v===null||!isFinite(v)) return; d+=(d?'L':'M')+X(xs[i]).toFixed(1)+','+Y(v).toFixed(1); });
    S('path',{d, class:'line '+s.cls},svg); }
  const cross=S('line',{y1:m.t,y2:Hh-m.b,class:'cross',visibility:'hidden'},svg);
  const hit=S('rect',{x:m.l,y:m.t,width:W-m.l-m.r,height:Hh-m.t-m.b,fill:'transparent'},svg);
  hit.addEventListener('pointermove',ev=>{ const r=svg.getBoundingClientRect(); const px=ev.clientX-r.left;
    let bi=0,bd=1e9; xs.forEach((v,i)=>{const d=Math.abs(X(v)-px); if(d<bd){bd=d;bi=i;}});
    cross.setAttribute('x1',X(xs[bi])); cross.setAttribute('x2',X(xs[bi])); cross.setAttribute('visibility','visible');
    showTip(ev, (spec.xLabel||'x')+' '+fmt(xs[bi]), spec.series.map(s=>({value:fmt(s.y[bi]), label:s.name, cls:s.cls}))); });
  hit.addEventListener('pointerleave',()=>{cross.setAttribute('visibility','hidden'); hideTip();});
  if(spec.yLabel){ const yl=H('div','csub',host,spec.yLabel); yl.style.marginTop='-2px'; }
}

// ---------------------------------------------------------------- dot plot of relative differences
function dotPlot(host, spec){
  // spec: {title, sub, rows:[{label, rel, lo, hi, tip:[...]}], clamp}
  host.replaceChildren(); H('div','ctitle',host,spec.title); if(spec.sub) H('div','csub',host,spec.sub);
  const rows=spec.rows; const rowH=16, m={l:172,r:18,t:6,b:30}; const W=Math.max(300, innerW(host)), Hh=m.t+m.b+rowH*rows.length;
  const svg=S('svg',{width:W,height:Hh,role:'img','aria-label':spec.title},host);
  let ext=0.02; for(const r of rows){ for(const v of [r.rel,r.lo,r.hi]) if(v!==null&&isFinite(v)) ext=Math.max(ext,Math.abs(v)); }
  ext=Math.min(ext, spec.clamp||1.0); const t=nice(-ext*100, ext*100, Math.max(2, Math.floor((W-m.l-m.r)/70))); const a=t[0]/100, b=t[t.length-1]/100;
  const X=v=>m.l+(Math.max(a,Math.min(b,v))-a)/(b-a)*(W-m.l-m.r);
  for(const tv of t){ const v=tv/100; S('line',{x1:X(v),x2:X(v),y1:m.t,y2:Hh-m.b,class:v===0?'zero':'gridline'},svg);
    const tx=S('text',{x:X(v),y:Hh-m.b+15,'text-anchor':'middle'},svg); tx.textContent=(tv>0?'+':'')+tickfmt(tv)+'%'; }
  const xl=S('text',{x:(m.l+W-m.r)/2,y:Hh-3,'text-anchor':'middle'},svg); xl.textContent='STRATA − SRIM (relative)';
  rows.forEach((r,i)=>{ const yc=m.t+rowH*i+rowH/2;
    const lab=S('text',{x:m.l-8,y:yc+4,'text-anchor':'end'},svg); lab.textContent=r.label;
    if(r.lo!==null&&r.hi!==null&&isFinite(r.lo)&&isFinite(r.hi)) S('line',{x1:X(r.lo),x2:X(r.hi),y1:yc,y2:yc,class:'whisk'},svg);
    if(r.rel!==null&&isFinite(r.rel)){ S('circle',{cx:X(r.rel),cy:yc,r:4,class:'dot f1'},svg);
      if(r.rel<a||r.rel>b){ const tx=S('text',{x:r.rel<a?X(a)+8:X(b)-8,y:yc-6,'text-anchor':r.rel<a?'start':'end'},svg); tx.textContent=pct(r.rel); } }
    const hit=S('rect',{x:0,y:yc-rowH/2,width:W,height:rowH,class:'rowhit'},svg);
    hit.addEventListener('pointermove',ev=>showTip(ev,r.label,r.tip)); hit.addEventListener('pointerleave',hideTip); });
}

// ---------------------------------------------------------------- status badge
const ST={good:['✓','agrees'],warning:['!','close'],critical:['✗','differs']};
function badge(parent, st){ if(!st){H('span','',parent,'–');return;} const s=H('span','st '+st,parent); H('i','',s,ST[st][0]); H('span','',s,ST[st][1]); }

// ---------------------------------------------------------------- summary tiles
(function(){
  const host=document.getElementById('tiles'); let n={good:0,warning:0,critical:0};
  for(const c of DATA.cases) for(const r of c.rows) if(r.status) n[r.status]++;
  const tot=n.good+n.warning+n.critical;
  const items=[['Reference cases',DATA.cases.length,'run with SRIM’s own TRIM.IN and ion count'],
    ['Comparisons that agree',tot?Math.round(100*n.good/tot)+'%':'–',n.good+' of '+tot+' within statistics or 1%'],
    ['Close',n.warning,'within the metric’s tolerance'],['Differ',n.critical,'outside tolerance (see notes)']];
  const st=DATA.stopping.tables; if(st.length){ const mx=Math.max(...st.map(t=>t.se_table_max_dev_pct||0)); const ml=Math.max(...st.map(t=>t.se_low_max_dev_pct||0));
    items.push(['Electronic stopping tables',st.length,'max deviation '+fmt(mx,2)+'% (table range), '+fmt(ml,2)+'% (below 1 keV/u)']); }
  for(const [l,v,nt] of items){ const t=H('div','card tile',host); H('div','label',t,l); H('div','value',t,String(v)); H('div','note',t,nt); }
})();

// ---------------------------------------------------------------- overview dot plots
const KEYS=[['range','Projected range Rp'],['straggling','Range straggling ΔRp'],['lateral_range','Lateral range'],['vacancies','Vacancies per ion'],['ioniz_total_pct','Ionisation, total'],['phonons_total_pct','Phonons, total'],
  ['sputter_yield','Sputtering yield'],['backscattered','Backscattered fraction (cases with ≥0.5%)']];
function overview(){ const host=document.getElementById('overview'); host.replaceChildren(); const todo=[];
  for(const [key,title] of KEYS){ const rows=[]; for(const c of DATA.cases){ const r=c.rows.find(q=>q.key===key); if(!r||r.rel===null) continue;
      if(key==='backscattered' && r.srim<0.005) continue;  // relative differences of rare events are not meaningful
      const sig=Math.hypot(r.srim_se||0,r.strata_se||0)/Math.abs(r.srim||1);
      rows.push({label:shortLabel(c), rel:r.rel, lo:r.rel-2*sig, hi:r.rel+2*sig,
        tip:[{value:c.title,label:''},{value:fmt(r.srim),label:'SRIM'},{value:fmt(r.strata),label:'STRATA'},{value:pct(r.rel),label:'difference'},{value:(r.z===null?'–':fmt(r.z,1)),label:'difference ÷ combined error'}]}); }
    if(!rows.length) continue; const d=H('div','card chart',host);
    todo.push([d,{title, sub:'dots: STRATA relative to SRIM; whiskers: ±2 combined standard errors', rows, clamp:key==='backscattered'?2.0:1.0}]); }
  for(const [d,spec] of todo) dotPlot(d,spec); }

// ---------------------------------------------------------------- per-group tables
function groupTables(){ const host=document.getElementById('groups'); host.replaceChildren();
  const cols={R:[['range','Rp'],['straggling','ΔRp'],['lateral_straggling','Lat. strag.'],['backscattered','Backsc.'],['vacancies','Vacancies'],['knock_ons','Knock-ons']],
    D:[['range','Rp'],['vacancies','Vacancies'],['replacements','Replac.'],['ioniz_recoils_pct','Ion. rec.'],['phonons_recoils_pct','Phon. rec.'],['sputter_yield','Sputter']],
    S:[['range','Rp'],['backscattered','Backsc.'],['vacancies','Vacancies'],['ioniz_recoils_pct','Ion. rec.'],['sputter_yield','Sputter'],['sputter_mean_energy_eV','Sput. E']]};
  for(const g of ['R','D','S']){ const cs=DATA.cases.filter(c=>c.group===g); if(!cs.length) continue;
    H('h3','',host,DATA.groups[g]||g); const card=H('div','card',host); const tb=H('table','',card); const hr=H('tr','',H('thead','',tb));
    H('th','l',hr,'Case'); for(const [,lab] of cols[g]) H('th','',hr,lab); H('th','',hr,'SRIM s'); H('th','',hr,'STRATA s');
    const body=H('tbody','',tb);
    for(const c of cs){ const tr=H('tr','',body); const td=H('td','l',tr); const a=H('a','',td,c.id+' '+c.title); a.href='#case-'+c.id;
      for(const [key] of cols[g]){ const r=c.rows.find(q=>q.key===key); const cell=H('td','',tr);
        if(!r){cell.textContent='–';continue;} const w=H('div','',cell); w.style.display='flex'; w.style.justifyContent='flex-end'; w.style.gap='6px';
        H('span','',w,pct(r.rel)); badge(w,r.status); }
      H('td','',tr,(c.srim_seconds&&c.srim_seconds>5000)?'invalid*':fmt(c.srim_seconds,1)); H('td','',tr,fmt(c.strata_seconds,1)); }
    if(cs.some(c=>c.srim_seconds>5000)){ H('div','sub',card,'* SRIM timing invalid: the computer slept during these runs.'); } } }

// ---------------------------------------------------------------- per-case details
function caseDetails(){ const host=document.getElementById('cases'); host.replaceChildren();
  for(const c of DATA.cases){ const det=H('details','card',host); det.id='case-'+c.id; const sm=H('summary','',det);
    H('b','',sm,c.id+' '+c.title); H('span','sub',sm,c.mode+' mode · '+c.ions_srim.toLocaleString()+' ions (SRIM) / '+c.ions_strata.toLocaleString()+' (STRATA)');
    let drawn=false; det.addEventListener('toggle',()=>{ if(!det.open||drawn) return; drawn=true;
      const tb=H('table','',det); const hr=H('tr','',H('thead','',tb)); for(const h of ['Quantity','Unit','SRIM','±','STRATA','±','Difference','Diff./error','']) H('th',h==='Quantity'?'l':'',hr,h);
      const body=H('tbody','',tb); for(const r of c.rows){ const tr=H('tr','',body); H('td','l',tr,r.label); H('td','',tr,r.unit); H('td','',tr,fmt(r.srim)); H('td','',tr,fmt(r.srim_se));
        H('td','',tr,fmt(r.strata)); H('td','',tr,fmt(r.strata_se)); H('td','',tr,pct(r.rel)); H('td','',tr,r.z===null?'–':fmt(r.z,1)); badge(H('td','',tr),r.status); }
      const grid=H('div','grid2',det); grid.style.marginTop='10px'; const todo=[];
      for(const p of c.profiles){ todo.push([H('div','card chart',grid),{title:p.label, sub:'shape agreement '+fmt(100*(p.overlap||0),1)+'% · area STRATA/SRIM '+fmt(p.area_ratio,3), x:p.depth, xLabel:'Depth (Å)',
          series:[{name:'SRIM',cls:'s1',y:p.srim},{name:'STRATA',cls:'s2',y:p.strata}], yLabel:p.unit}]); }
      for(const sp of c.spectra){ todo.push([H('div','card chart',grid),{title:sp.label, x:sp.x, xLabel:'Energy ('+sp.xunit+')', series:[{name:'SRIM',cls:'s1',y:sp.srim},{name:'STRATA',cls:'s2',y:sp.strata}], yLabel:sp.unit}]); }
      for(const [h,spec] of todo) lineChart(h,spec);
    }); } }

// ---------------------------------------------------------------- stopping
function stoppingSection(){ const st=DATA.stopping; const host=document.getElementById('stopping'); host.replaceChildren(); if(!st.tables.length){H('p','',host,'No SR Module tables found.');return;}
  const ch=H('div','card chart',host); const c=st.curve; const W=Math.max(300,innerW(ch));
  H('div','ctitle',ch,'Electronic stopping: STRATA ÷ SRIM SR Module, all '+st.tables.length+' tables'); H('div','csub',ch,'line: median ratio; shaded band: lowest to highest ratio across tables');
  const Hh=210,m={l:52,r:22,t:8,b:34}; const svg=S('svg',{width:W,height:Hh,role:'img','aria-label':'stopping ratio'},ch);
  const xs=c.eu, lx=v=>Math.log10(v); const x0=lx(xs[0]), x1=lx(xs[xs.length-1]);
  let lo=1,hi=1; c.lo.forEach(v=>{if(v!==null)lo=Math.min(lo,v)}); c.hi.forEach(v=>{if(v!==null)hi=Math.max(hi,v)}); lo=Math.min(lo,0.98); hi=Math.max(hi,1.02);
  const yt=nice(lo,hi,4); const ya=yt[0], yb=yt[yt.length-1];
  const X=v=>m.l+(lx(v)-x0)/(x1-x0)*(W-m.l-m.r), Y=v=>Hh-m.b-(v-ya)/(yb-ya)*(Hh-m.t-m.b);
  for(const t of yt){ S('line',{x1:m.l,x2:W-m.r,y1:Y(t),y2:Y(t),class:Math.abs(t-1)<1e-9?'zero':'gridline'},svg); const tx=S('text',{x:m.l-6,y:Y(t)+4,'text-anchor':'end'},svg); tx.textContent=t.toFixed(3); }
  for(let e=Math.ceil(x0);e<=Math.floor(x1);e++){ const tx=S('text',{x:X(Math.pow(10,e)),y:Hh-m.b+16,'text-anchor':'middle'},svg); tx.textContent=tickfmt(Math.pow(10,e)); }
  const xl=S('text',{x:(m.l+W-m.r)/2,y:Hh-4,'text-anchor':'middle'},svg); xl.textContent='Energy (keV per atomic mass unit)';
  let up='',dn=''; const pts=[]; xs.forEach((v,i)=>{ if(c.lo[i]===null||c.hi[i]===null) return; pts.push(i); });
  if(pts.length){ let d='M'+pts.map(i=>X(xs[i]).toFixed(1)+','+Y(c.hi[i]).toFixed(1)).join('L')+'L'+pts.slice().reverse().map(i=>X(xs[i]).toFixed(1)+','+Y(c.lo[i]).toFixed(1)).join('L')+'Z'; S('path',{d,class:'band'},svg);
    S('path',{d:'M'+pts.map(i=>X(xs[i]).toFixed(1)+','+Y(c.med[i]).toFixed(1)).join('L'),class:'line s1'},svg); }
  const cross=S('line',{y1:m.t,y2:Hh-m.b,class:'cross',visibility:'hidden'},svg); const hit=S('rect',{x:m.l,y:m.t,width:W-m.l-m.r,height:Hh-m.t-m.b,fill:'transparent'},svg);
  hit.addEventListener('pointermove',ev=>{ const r=svg.getBoundingClientRect(); const px=ev.clientX-r.left; let bi=pts[0],bd=1e9; for(const i of pts){const d=Math.abs(X(xs[i])-px); if(d<bd){bd=d;bi=i;}}
    cross.setAttribute('x1',X(xs[bi])); cross.setAttribute('x2',X(xs[bi])); cross.setAttribute('visibility','visible');
    showTip(ev, fmt(xs[bi])+' keV/u', [{value:fmt(c.med[bi],4),label:'median ratio',cls:'s1'},{value:fmt(c.lo[bi],4)+' – '+fmt(c.hi[bi],4),label:'range across tables'}]); });
  hit.addEventListener('pointerleave',()=>{cross.setAttribute('visibility','hidden');hideTip();});
  const det=H('details','card',host); H('summary','',det,'All '+st.tables.length+' stopping tables (largest deviation first)');
  const tb=H('table','',det); const hr=H('tr','',H('thead','',tb)); for(const h of ['Ion in target','Electronic, ≥1 keV/u (max %)','Electronic, <1 keV/u (max %)','Nuclear vs ZBL universal (max %)']) H('th',h.startsWith('Ion')?'l':'',hr,h);
  const body=H('tbody','',tb); const rows=st.tables.slice().sort((p,q)=>Math.max(q.se_table_max_dev_pct||0,q.se_low_max_dev_pct||0)-Math.max(p.se_table_max_dev_pct||0,p.se_low_max_dev_pct||0));
  for(const t of rows){ const tr=H('tr','',body); H('td','l',tr,t.id); H('td','',tr,fmt(t.se_table_max_dev_pct,2)); H('td','',tr,fmt(t.se_low_max_dev_pct,2)); H('td','',tr,(t.sn_dev_at_max_pct>0?'+':'')+fmt(t.sn_dev_at_max_pct,1)); } }

function renderAll(){ overview(); groupTables(); stoppingSection(); }
renderAll(); caseDetails();
let rt=null; window.addEventListener('resize',()=>{clearTimeout(rt); rt=setTimeout(renderAll,200);});
})();
"""


def render_report(report: dict, notes_html: str = "") -> str:
    data = json.dumps(report, separators=(",", ":")).replace("</", "<\\/")
    title = "STRATA vs SRIM-2013 validation report"
    m = report.get("machine", {})
    notes = notes_html or report.get("notes_html", "")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><style>{_CSS}</style></head>
<body><div class="viz-root"><div class="wrap">
<h1>{html.escape(title)}</h1>
<div class="sub">Generated {html.escape(report.get('generated', ''))} · STRATA {html.escape(report.get('strata_version', ''))} ·
SRIM runs: {html.escape(m.get('srim', ''))} · STRATA runs: {html.escape(m.get('strata', ''))}</div>
<div class="tiles" id="tiles"></div>
<div class="card"><b>How to read this report.</b> Every reference case was run in SRIM-2013 and then in STRATA from the
same <code>TRIM.IN</code> file with the same number of ions. For each quantity the difference is compared with the combined
statistical error of the two runs. <span class="st good"><i>✓</i><span>agrees</span></span> means the difference is within two
combined standard errors or below 1%; <span class="st warning"><i>!</i><span>close</span></span> means it is within the
tolerance listed for that quantity; <span class="st critical"><i>✗</i><span>differs</span></span> means it is outside it.
All numbers are also in <code>comparison.csv</code> and <code>comparison.json</code> next to this file.</div>
<h2>Known differences and what they mean</h2>
<div class="card">{notes}</div>
<h2>Overview</h2>
<div class="grid2" id="overview"></div>
<h2>Results by group</h2>
<div id="groups"></div>
<h2>Electronic and nuclear stopping</h2>
<div id="stopping"></div>
<h2>Case details</h2>
<p class="sub">Open a case for every compared number and the depth profiles (hover a chart to read values).</p>
<div id="cases"></div>
</div></div>
<script id="report-data" type="application/json">{data}</script>
<script>{_JS}</script>
</body></html>"""
