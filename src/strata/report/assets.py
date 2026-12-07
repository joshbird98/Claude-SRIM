"""CSS and JavaScript for STRATA's self-contained HTML reports.

Charts are drawn in the browser as inline SVG from JSON embedded in the page, so a
report is a single file that works offline. Colours follow a validated palette
(categorical order fixed, ordinal ramp for ordered sweeps), every chart has a hover
layer, and every value shown in a chart is also in a table or a CSV file.
"""

CSS = r"""
.viz-root{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;
 --grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--wash:rgba(37,125,224,.08);
 --cat-1:#257de0;--cat-2:#f47230;--cat-3:#00b894;--cat-4:#f2a600;--cat-5:#ee7fac;--cat-6:#008a17;--cat-7:#6a4ce2;--cat-8:#ec4647;
 --ord-lo:#84b9f3;--ord-hi:#0f4a96;--warning:#fbb315;--link:#1b64be}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-1:#191919;
 --page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);
 --wash:rgba(51,140,237,.10);--cat-1:#338ced;--cat-2:#e76624;--cat-3:#00a888;--cat-4:#d28e05;--cat-5:#e24d8b;--cat-6:#0aac23;
 --cat-7:#9887ef;--cat-8:#eb6263;--ord-lo:#1757ac;--ord-hi:#9dc8f7;--link:#6aabf1}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;
 --text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);--wash:rgba(51,140,237,.10);
 --cat-1:#338ced;--cat-2:#e76624;--cat-3:#00a888;--cat-4:#d28e05;--cat-5:#e24d8b;--cat-6:#0aac23;--cat-7:#9887ef;--cat-8:#eb6263;
 --ord-lo:#1757ac;--ord-hi:#9dc8f7;--link:#6aabf1}
*{box-sizing:border-box} body{margin:0}
.viz-root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--page);color:var(--text-primary);
 line-height:1.45;padding:24px 16px 64px;min-height:100vh}
.wrap{max-width:1180px;margin:0 auto}
h1{font-size:26px;margin:0 0 4px;font-weight:600} h2{font-size:19px;margin:32px 0 8px;font-weight:600}
h3{font-size:15px;margin:16px 0 6px;font-weight:600} p,li{font-size:14px}
a{color:var(--link)}
.sub{color:var(--text-secondary);font-size:13px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:14px 16px;margin:10px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:10px;margin:14px 0}
.tile{margin:0}.tile .label{font-size:12px;color:var(--text-secondary)}
.tile .value{font-size:26px;font-weight:600;margin-top:2px;white-space:nowrap}
.tile .value.long{font-size:20px}
.tile .note{font-size:12px;color:var(--text-secondary)}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px}
.chart{position:relative;margin:0} .ctitle{font-size:13px;font-weight:600;margin:2px 0 0} .csub{font-size:12px;color:var(--text-secondary);margin:0 0 4px}
.legend{display:flex;gap:6px 14px;font-size:12px;color:var(--text-secondary);margin:2px 0 4px;flex-wrap:wrap}
.legend span{display:inline-flex;align-items:center;gap:6px}
svg text{fill:var(--text-secondary);font-size:11px;font-family:inherit}
.gridline{stroke:var(--grid);stroke-width:1} .axisline{stroke:var(--axis);stroke-width:1}
.line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.cross{stroke:var(--axis);stroke-width:1} .vline{stroke:var(--axis);stroke-width:1}
.marker{stroke:var(--surface-1);stroke-width:2}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:5px 8px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}
th{font-weight:600;color:var(--text-secondary);font-size:12px} td.l,th.l{text-align:left;white-space:normal}
td{font-variant-numeric:tabular-nums}
.tablewrap{overflow-x:auto}
.warn{border-left:3px solid var(--warning);padding:4px 12px;margin:6px 0;font-size:14px}
.seg{display:flex;gap:2px;height:28px;margin:8px 0 6px}
.seg div{border-radius:4px;color:#fff;font-size:12px;line-height:28px;padding:0 6px;overflow:hidden;white-space:nowrap;min-width:2px}
.seg div.dark-ink{color:#0b0b0b}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);
 border-radius:8px;padding:8px 10px;font-size:12px;box-shadow:0 4px 14px rgba(0,0,0,.12);display:none;z-index:10;max-width:340px}
.tip .t{color:var(--text-secondary);margin-bottom:4px}
.tip .r{display:flex;align-items:center;gap:8px;margin:2px 0} .tip .r b{font-weight:600;font-variant-numeric:tabular-nums}
.tip .r span{color:var(--text-secondary)}
code{font-size:12.5px}
"""

JS = r"""
(function(){
const D = JSON.parse(document.getElementById('report-data').textContent);
const ROOT = document.querySelector('.viz-root');
const NS = 'http://www.w3.org/2000/svg';
function S(tag, attrs, parent){const e=document.createElementNS(NS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);if(parent)parent.appendChild(e);return e;}
function H(tag, cls, parent, text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined&&text!==null)e.textContent=text;if(parent)parent.appendChild(e);return e;}
function fmt(v, sig){ if(v===null||v===undefined||!isFinite(v)) return '–'; const a=Math.abs(v); if(a===0) return '0';
  if(a<1e-3||a>=1e6) return v.toExponential(2); const d=sig!==undefined?sig:(a>=1000?0:a>=100?1:a>=10?2:3);
  return v.toLocaleString('en-US',{maximumFractionDigits:d}); }
function nice(min,max,n){ if(!(isFinite(min)&&isFinite(max))||min===max){max=min+1;}
  const span=max-min, step0=span/Math.max(1,n), mag=Math.pow(10,Math.floor(Math.log10(step0))), r=step0/mag;
  const step=(r<1.5?1:r<3?2:r<7?5:10)*mag; const lo=Math.floor(min/step+1e-9)*step, hi=Math.ceil(max/step-1e-9)*step; const t=[];
  for(let v=lo; v<=hi+step*1e-6; v+=step) t.push(+v.toPrecision(12)); return t; }
function sci(v){ return v.toExponential(2).replace('e+','e').replace(/\.?0+e/,'e'); }
function tickfmt(v){ const a=Math.abs(v); if(a>=1e5||(a!==0&&a<1e-3)) return sci(v); if(a>=1e4) return (v/1e3).toLocaleString('en-US',{maximumFractionDigits:1})+'K';
  return v.toLocaleString('en-US',{maximumFractionDigits:4}); }
function innerW(host){ const cs=getComputedStyle(host); return host.getBoundingClientRect().width-parseFloat(cs.paddingLeft||0)-parseFloat(cs.paddingRight||0); }
function cssVar(n){ return getComputedStyle(ROOT).getPropertyValue(n).trim(); }
function hex2rgb(h){ h=h.replace('#',''); return [0,2,4].map(i=>parseInt(h.substr(i,2),16)); }
function catColor(i){ return 'var(--cat-'+(1+Math.min(i,7))+')'; }
function ordColor(t){ const a=hex2rgb(cssVar('--ord-lo')), b=hex2rgb(cssVar('--ord-hi')); const c=a.map((v,i)=>Math.round(v+(b[i]-v)*t)); return 'rgb('+c.join(',')+')'; }

// ------------------------------------------------------------ tooltip
const tip = H('div','tip',ROOT);
function showTip(ev, title, rows){ tip.replaceChildren(); if(title) H('div','t',tip,title);
  for(const r of rows){ const d=H('div','r',tip); if(r.color){ const k=S('svg',{width:14,height:4},d); const l=S('line',{x1:0,y1:2,x2:14,y2:2,class:'line'},k); l.style.stroke=r.color; }
    H('b','',d,r.value); if(r.label) H('span','',d,r.label); }
  tip.style.display='block'; const pad=14; let x=ev.clientX+pad, y=ev.clientY+pad; const w=tip.offsetWidth, h=tip.offsetHeight;
  if(x+w>window.innerWidth-8) x=ev.clientX-w-pad; if(y+h>window.innerHeight-8) y=ev.clientY-h-pad; tip.style.left=x+'px'; tip.style.top=y+'px'; }
function hideTip(){ tip.style.display='none'; }

// ------------------------------------------------------------ line chart
function legend(host, items){ if(items.length<2) return; const lg=H('div','legend',host); for(const it of items){ const s=H('span','',lg);
  const k=S('svg',{width:16,height:4},s); const l=S('line',{x1:0,y1:2,x2:16,y2:2,class:'line'},k); l.style.stroke=it.color; H('span','',s,it.name);} }
function lineChart(host, spec){
  host.replaceChildren(); H('div','ctitle',host,spec.title); if(spec.sub) H('div','csub',host,spec.sub);
  legend(host, spec.series.map(s=>({name:s.name,color:s.color})));
  const W=Math.max(280, innerW(host)), Hh=spec.height||220, m={l:58,r:22,t:10,b:36};
  const svg=S('svg',{width:W,height:Hh,role:'img','aria-label':spec.title},host);
  const logx=!!spec.logx; const lx=v=>logx?Math.log10(v):v;
  let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;
  for(const s of spec.series){ s.x.forEach((xv,i)=>{ const yv=s.y[i]; if(yv===null||!isFinite(yv)||!isFinite(xv)||(logx&&xv<=0)) return;
    xmin=Math.min(xmin,xv); xmax=Math.max(xmax,xv); ymin=Math.min(ymin,yv); ymax=Math.max(ymax,yv); }); }
  if(!isFinite(xmin)){ H('div','csub',host,'No data.'); svg.remove(); return; }
  if(spec.xmin!==undefined) xmin=spec.xmin; if(spec.xmax!==undefined) xmax=spec.xmax;
  if(xmin===xmax){ xmin=logx?xmin/2:xmin-1; xmax=logx?xmax*2:xmax+1; }
  const y0=(ymin>=0||spec.zeroBased)?0:ymin; const yt=nice(Math.min(0,y0), ymax>0?ymax:1, 4); const ya=yt[0], yb=yt[yt.length-1];
  const x0=lx(xmin), x1=lx(xmax);
  const X=v=>m.l+(lx(v)-x0)/(x1-x0||1)*(W-m.l-m.r), Y=v=>Hh-m.b-(v-ya)/(yb-ya||1)*(Hh-m.t-m.b);
  for(const t of yt){ S('line',{x1:m.l,x2:W-m.r,y1:Y(t),y2:Y(t),class:t===0?'axisline':'gridline'},svg);
    const tx=S('text',{x:m.l-6,y:Y(t)+4,'text-anchor':'end'},svg); tx.textContent=tickfmt(t); }
  let xt; if(logx){ xt=[]; for(let e=Math.floor(x0);e<=Math.ceil(x1);e++){ for(const k of [1,2,5]){ const v=k*Math.pow(10,e); if(lx(v)>=x0-1e-9&&lx(v)<=x1+1e-9) xt.push(v);} } if(xt.length>7) xt=xt.filter(v=>Math.abs(Math.log10(v)-Math.round(Math.log10(v)))<1e-9); }
  else { xt=nice(xmin,xmax,Math.max(2,Math.floor((W-m.l-m.r)/80))).filter(v=>v>=xmin-1e-9&&v<=xmax+1e-9); }
  for(const t of xt){ const tx=S('text',{x:X(t),y:Hh-m.b+16,'text-anchor':'middle'},svg); tx.textContent=tickfmt(t); }
  const xl=S('text',{x:(m.l+W-m.r)/2,y:Hh-4,'text-anchor':'middle'},svg); xl.textContent=spec.xLabel||'';
  for(const v of (spec.vlines||[])){ if(v.x<xmin||v.x>xmax) continue; S('line',{x1:X(v.x),x2:X(v.x),y1:m.t,y2:Hh-m.b,class:'vline'},svg);
    if(v.label){ const tx=S('text',{x:X(v.x)+4,y:m.t+10},svg); tx.textContent=v.label; } }
  for(const s of spec.series){ let d=''; s.x.forEach((xv,i)=>{ const yv=s.y[i]; if(yv===null||!isFinite(yv)||(logx&&xv<=0)){ return; } d+=(d?'L':'M')+X(xv).toFixed(1)+','+Y(yv).toFixed(1); });
    const p=S('path',{d,class:'line'},svg); p.style.stroke=s.color;
    if(s.markers) s.x.forEach((xv,i)=>{ const yv=s.y[i]; if(yv===null||!isFinite(yv)) return; const c=S('circle',{cx:X(xv),cy:Y(yv),r:4,class:'marker'},svg); c.style.fill=s.color; }); }
  const cross=S('line',{y1:m.t,y2:Hh-m.b,class:'cross',visibility:'hidden'},svg);
  const hit=S('rect',{x:m.l,y:m.t,width:W-m.l-m.r,height:Hh-m.t-m.b,fill:'transparent'},svg);
  hit.addEventListener('pointermove',ev=>{ const r=svg.getBoundingClientRect(); const px=ev.clientX-r.left; let best=null;
    for(const s of spec.series) s.x.forEach((xv,i)=>{ if(s.y[i]===null||!isFinite(s.y[i])) return; const d=Math.abs(X(xv)-px); if(!best||d<best.d) best={d,x:xv}; });
    if(!best) return; cross.setAttribute('x1',X(best.x)); cross.setAttribute('x2',X(best.x)); cross.setAttribute('visibility','visible');
    const rows=[]; for(const s of spec.series){ let bi=-1,bd=Infinity; s.x.forEach((xv,i)=>{ if(s.y[i]===null||!isFinite(s.y[i])) return; const d=Math.abs(X(xv)-X(best.x)); if(d<bd){bd=d;bi=i;} });
      if(bi>=0&&bd<6) rows.push({value:fmt(s.y[bi])+(spec.yUnitShort?' '+spec.yUnitShort:''),label:spec.series.length>1?s.name:'',color:s.color}); }
    showTip(ev,(spec.xLabel||'x')+': '+fmt(best.x),rows); });
  hit.addEventListener('pointerleave',()=>{cross.setAttribute('visibility','hidden');hideTip();});
  if(spec.yLabel) H('div','csub',host,spec.yLabel);
}

// ------------------------------------------------------------ segmented bar (energy partition)
function segBar(host, spec){
  host.replaceChildren(); H('div','ctitle',host,spec.title); if(spec.sub) H('div','csub',host,spec.sub);
  const parts=spec.parts.filter(p=>p.value>0); const tot=parts.reduce((a,p)=>a+p.value,0)||1;
  const bar=H('div','seg',host); bar.setAttribute('role','img'); bar.setAttribute('aria-label',spec.title+': '+parts.map(p=>p.name+' '+fmt(p.value,1)+'%').join(', '));
  parts.forEach((p,i)=>{ const b=H('div',i===3?'dark-ink':'',bar); b.style.flex=String(p.value/tot); b.style.background=catColor(i);
    const W=innerW(host)*(p.value/tot); const label=fmt(p.value,1)+'%'; if(W>label.length*7+12) b.textContent=label;
    b.addEventListener('pointermove',ev=>showTip(ev,p.name,[{value:fmt(p.value,2)+'%',label:'of the ion energy'}])); b.addEventListener('pointerleave',hideTip); });
  const lg=H('div','legend',host); parts.forEach((p,i)=>{ const s=H('span','',lg); const k=S('svg',{width:10,height:10},s); const r=S('rect',{width:10,height:10,rx:2},k); r.style.fill=catColor(i);
    H('span','',s,p.name+' '+fmt(p.value,1)+'%'); });
}

// ------------------------------------------------------------ tables
function table(host, head, rows, leftCols){ const wrap=H('div','tablewrap',host); const t=H('table','',wrap); const hr=H('tr','',H('thead','',t));
  head.forEach((h,i)=>H('th',(leftCols||[0]).includes(i)?'l':'',hr,h)); const b=H('tbody','',t);
  for(const r of rows){ const tr=H('tr','',b); r.forEach((c,i)=>{ const td=H('td',(leftCols||[0]).includes(i)?'l':'',tr);
    if(c&&typeof c==='object'&&c.href){ const a=H('a','',td,c.text); a.href=c.href; } else td.textContent=(typeof c==='number')?fmt(c):(c===null||c===undefined?'–':String(c)); }); }
  return t; }
function tiles(host, items){ const g=H('div','tiles',host); for(const it of items){ const t=H('div','card tile',g); H('div','label',t,it.label); H('div',String(it.value).length>11?'value long':'value',t,it.value); if(it.note) H('div','note',t,it.note); } }

// ------------------------------------------------------------ single run page
function renderRun(){ const host=document.getElementById('content'); host.replaceChildren();
  tiles(host, D.tiles);
  for(const w of D.warnings||[]) H('div','warn card',host,w);
  H('h2','',host,'Depth profiles'); const grid=H('div','grid2',host); const todo=[];
  const P=D.profiles; const vl=(D.layers||[]).slice(1).map(L=>({x:L.from_nm,label:L.name}));
  if(P.ion_series){ todo.push([H('div','card chart',grid),{title:P.conc?'Implanted concentration':'Implanted atoms', sub:P.conc?('fluence '+fmt(D.fluence_cm2)+' molecules/cm²'):'per molecule per unit fluence',
      series:P.ion_series.map((s,i)=>({name:s.name,x:P.depth_nm,y:s.y,color:catColor(i)})), xLabel:'Depth (nm)', yLabel:P.conc?'atoms/cm³':'(atoms/cm³)/(molecules/cm²)', vlines:vl}]); }
  else todo.push([H('div','card chart',grid),{title:P.conc?'Implanted concentration':'Ion distribution', sub:P.conc?('fluence '+fmt(D.fluence_cm2)+' ions/cm²'):'per unit fluence',
    series:[{name:'ions',x:P.depth_nm,y:P.conc||P.ions,color:catColor(0)}], xLabel:'Depth (nm)', yLabel:P.conc?'atoms/cm³':'(atoms/cm³)/(atoms/cm²)', vlines:vl}]);
  const vs=[{name:'all vacancies',x:P.depth_nm,y:P.dpa||P.vacancies,color:catColor(0)}];
  if(!P.dpa && P.vac_by_atom && Object.keys(P.vac_by_atom).length>1){ Object.entries(P.vac_by_atom).forEach(([k,v],i)=>vs.push({name:k,x:P.depth_nm,y:v,color:catColor(i+1)})); }
  todo.push([H('div','card chart',grid),{title:P.dpa?'Displacements per atom':'Vacancies', sub:P.dpa?'NRT-style dpa from the vacancy profile':(D.mode==='quick'?'Kinchin-Pease estimate':'full cascade'),
    series:vs, xLabel:'Depth (nm)', yLabel:P.dpa?'dpa':'vacancies/(Å·ion)', vlines:vl}]);
  todo.push([H('div','card chart',grid),{title:'Energy deposited', sub:'ions and recoils together', series:[{name:'ionisation',x:P.depth_nm,y:P.ionization,color:catColor(0)},{name:'phonons',x:P.depth_nm,y:P.phonons,color:catColor(1)}],
    xLabel:'Depth (nm)', yLabel:'eV/(Å·ion)', vlines:vl}]);
  if(P.recoils && Object.keys(P.recoils).length){ const rs=Object.entries(P.recoils).map(([k,v],i)=>({name:k,x:P.depth_nm,y:v,color:catColor(i)}));
    todo.push([H('div','card chart',grid),{title:'Recoils at rest', sub:'displaced target atoms', series:rs, xLabel:'Depth (nm)', yLabel:'(atoms/cm³)/(atoms/cm²)', vlines:vl}]); }
  for(const [h,s] of todo) lineChart(h,s);
  if(D.extra&&D.extra.length){ H('h2','',host,'Atoms of the same molecule'); const g3=H('div','grid2',host);
    for(const c of D.extra){ const e=H('div','card chart',g3); lineChart(e,Object.assign({},c,{series:c.series.map((s,i)=>Object.assign({color:catColor(i)},s))})); } }
  H('h2','',host,'Where the energy went'); const sc=H('div','card chart',host); segBar(sc,{title:D.molecular?'Share of the molecule energy':'Share of the ion energy',parts:D.partition});
  H('h2','',host,'Target'); const tc=H('div','card',host);
  table(tc,['Layer','From (nm)','To (nm)','Density (g/cm³)','Composition (atom %)','Ed / El / Es (eV)'],D.layers.map(L=>[L.name,L.from_nm,L.to_nm,L.density,L.composition,L.energies]),[0,4,5]);
  H('h2','',host,'Simulation settings'); const st=H('div','card',host); table(st,['Setting','Value'],D.settings,[0,1]);
  if(D.files&&D.files.length){ H('h2','',host,'Files in this folder'); const fc=H('div','card',host); const ul=H('ul','',fc); for(const f of D.files){ const li=H('li','',ul); const a=H('a','',li,f); a.href=f; } }
}

// ------------------------------------------------------------ batch page
function pval(p, v){ if(p==='ion.energy_keV') return fmt(v)+' keV'; if(p==='ion.angle_deg') return fmt(v)+'°'; return D.param_labels[p]+' '+(typeof v==='number'?fmt(v):v); }
function renderBatch(){ const host=document.getElementById('content'); host.replaceChildren();
  tiles(host, D.tiles);
  const runs=D.runs; const np=D.numeric_param, gp=D.group_param;
  const groups = gp ? [...new Set(runs.map(r=>String(r.params[gp])))] : [null];
  H('h2','',host,'Results across the batch'); const grid=H('div','grid2',host); const todo=[];
  for(const m of D.metrics){ if(!runs.some(r=>r.metrics[m.key]!==null&&r.metrics[m.key]!==undefined&&(m.key!=='sputter'||r.metrics[m.key]>0))) continue;
    if(m.key==='trans_pct'&&!runs.some(r=>(r.metrics.trans_pct||0)>=1)) continue;  // a stray ion or two is not worth a chart
    if(np){ const series=groups.slice(0,8).map((g,i)=>{ const rr=runs.filter(r=>g===null||String(r.params[gp])===g).slice().sort((a,b)=>a.params[np]-b.params[np]);
        return {name:g===null?m.label:(gp==='group'?g:pval(gp,g)),x:rr.map(r=>r.params[np]),y:rr.map(r=>r.metrics[m.key]),color:catColor(i),markers:true}; });
      const xs=runs.map(r=>r.params[np]).filter(v=>v>0); const logx=xs.length>2&&Math.max(...xs)/Math.min(...xs)>=20;
      todo.push([H('div','card chart',grid),{title:m.label, series, xLabel:D.param_labels[np], yLabel:m.unit, logx, height:230}]); }
    else { const series=[{name:m.label,x:runs.map((r,i)=>i+1),y:runs.map(r=>r.metrics[m.key]),color:catColor(0),markers:true}];
      todo.push([H('div','card chart',grid),{title:m.label, sub:'by run number (see the table below)', series, xLabel:'Run', yLabel:m.unit, height:230}]); } }
  for(const [h,s] of todo) lineChart(h,s);
  H('h2','',host,'Ion distributions'); const g2=H('div','grid2',host); const todo2=[];
  for(const g of groups.slice(0,8)){ let rr=runs.filter(r=>g===null||String(r.params[gp])===g); if(np) rr=rr.slice().sort((a,b)=>a.params[np]-b.params[np]);
    if(rr.length>10){ const k=(rr.length-1)/9; rr=Array.from({length:10},(_,i)=>rr[Math.round(i*k)]); }
    const series=rr.map((r,i)=>({name:np?pval(np,r.params[np]):r.label,x:r.profile.depth_nm,y:r.profile.ions,color:np?ordColor(rr.length>1?i/(rr.length-1):0.5):catColor(i)}));
    todo2.push([H('div','card chart',g2),{title:g===null?'Ion distribution':(gp==='group'?g:pval(gp,g)), sub:np?('lighter to darker: increasing '+D.param_labels[np]):'', series, xLabel:'Depth (nm)', yLabel:'(atoms/cm³)/(atoms/cm²)'}]); }
  for(const [h,s] of todo2) lineChart(h,s);
  H('h2','',host,'All runs'); const tc=H('div','card',host);
  const head=['Run'].concat(D.params.map(p=>D.param_labels[p])).concat(D.metrics.map(m=>m.label+(m.unit?' ('+m.unit+')':''))).concat(['Ions','Time (s)']);
  table(tc, head, runs.map(r=>[{text:r.id,href:r.report}].concat(D.params.map(p=>r.params[p])).concat(D.metrics.map(m=>r.metrics[m.key])).concat([r.ions,r.time_s])),[0]);
  H('div','sub',tc,'Click a run for its full report. The same table is in batch_summary.csv and batch_summary.xlsx.');
}

function render(){ if(D.kind==='batch') renderBatch(); else renderRun(); }
render();
let rt=null; window.addEventListener('resize',()=>{clearTimeout(rt); rt=setTimeout(render,200);});
if(window.matchMedia) window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',render);
})();
"""
