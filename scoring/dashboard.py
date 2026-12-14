"""Dashboard HTML một file (không cần mạng): KPI, biểu đồ AI vs chấm chéo, bảng chi tiết từng nhóm."""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import pandas as pd


def _clean(v):
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
        return None if isinstance(v, float) and math.isnan(v) else v
    return v


def build(path: Path, cfg: dict, merged: pd.DataFrame, summary: dict, groups: pd.DataFrame,
          peer_stats: dict | None):
    crits = [{"key": c["key"], "name": c["name"], "max": c["max"], "pt": float(c.get("points", c["max"] / 10))} for c in cfg["rubric"]["criteria"]]
    g = groups.set_index("group_id")
    rows = []
    for r in merged.to_dict("records"):
        gid = r["Group_ID"]
        info = g.loc[gid] if gid in g.index else {}
        rows.append({k: _clean(v) for k, v in {
            **{k: r.get(k) for k in r if not str(k).startswith("S_")},
            "video_url": info.get("video_url", "") if len(info) else "",
            "class_label": info.get("class_label", "") if len(info) else "",
            "members": info.get("members", "") if len(info) else "",
            "note": info.get("note", "") if len(info) else "",
        }.items()})
    data = {"course": cfg["course"], "assignment": cfg["assignment"], "criteria": crits, "rows": rows,
            "summary": summary, "peer": peer_stats or {}, "model": cfg["ai"]["model"],
            "generated": datetime.now().strftime("%d/%m/%Y %H:%M")}
    html = TEMPLATE.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False, default=str))
    path.write_text(html, encoding="utf-8")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kết quả chấm bài</title>
<style>
.viz-root{color-scheme:light;--bg:#f6f7f9;--surface-1:#fff;--text-primary:#191919;--text-secondary:#666;--grid:#e7e7e7;--axis:#c2c2c2;
 --border:rgba(11,11,11,.10);--series-1:#257de0;--series-2:#f47230;--critical:#dc3c3d;--good:#006c10;--chip:#eef3fb}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--bg:#111;--surface-1:#191919;--text-primary:#efefef;
 --text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);--series-1:#338ced;--series-2:#e76624;--good:#53c556;--chip:#222a36}}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.viz-root{background:var(--bg);color:var(--text-primary);min-height:100vh;padding:28px clamp(14px,3vw,40px)}
header h1{font-size:22px;margin:0 0 2px}header p{margin:0;color:var(--text-secondary)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:22px 0}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.tile .v{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}.tile .l{color:var(--text-secondary);font-size:12.5px}
.tile .s{color:var(--text-secondary);font-size:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:14px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:16px 18px;position:relative}
.card h2{font-size:15px;margin:0 0 2px}.card .sub{color:var(--text-secondary);font-size:12.5px;margin:0 0 8px}
.legend{display:flex;gap:14px;font-size:12.5px;color:var(--text-secondary);flex-wrap:wrap}.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
svg text{fill:var(--text-secondary);font-size:11px}svg .val{fill:var(--text-primary)}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);border-radius:8px;padding:8px 10px;font-size:12.5px;box-shadow:0 4px 18px rgba(0,0,0,.14);display:none;z-index:9;max-width:280px}
.toolbar{display:flex;gap:10px;align-items:center;margin:22px 0 10px;flex-wrap:wrap}
.toolbar input,.toolbar select{background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);border-radius:8px;padding:7px 10px;font:inherit}
table{width:100%;min-width:900px;border-collapse:collapse;background:var(--surface-1);border:1px solid var(--border);border-radius:12px;overflow:hidden;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}th{font-size:12px;color:var(--text-secondary);font-weight:600;cursor:pointer;user-select:none;position:sticky;top:0;background:var(--surface-1)}
td:first-child,th:first-child,td.l,th.l{text-align:left}tr.row{cursor:pointer}tr.row:hover{background:var(--chip)}
.flag{color:var(--critical);font-weight:600}.muted{color:var(--text-secondary)}a{color:var(--series-1)}
.lv{display:inline-block;min-width:18px;font-size:10.5px;color:var(--text-secondary);margin-left:3px}
.detail td{white-space:normal;text-align:left;background:var(--bg)}.detail .cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;padding:6px 2px}
.detail h4{margin:4px 0;font-size:12.5px;color:var(--text-secondary);text-transform:uppercase;letter-spacing:.03em}.detail p{margin:2px 0 8px;white-space:pre-line}
.chip{display:inline-block;background:var(--chip);border-radius:999px;padding:1px 9px;font-size:12px;margin:0 4px 4px 0}
.tblwrap{overflow-x:auto;border-radius:12px}.asp{margin:6px 0 12px}.asp p{margin:4px 0}.asp ul{margin:4px 0;padding-left:18px}.detail .cols{max-width:calc(100vw - 80px)}
.note{color:var(--text-secondary);font-size:12.5px;margin-top:18px}
</style></head>
<body><div class="viz-root">
<header><h1 id="title"></h1><p id="subtitle"></p></header>
<section class="tiles" id="tiles"></section>
<section class="grid" id="charts"></section>
<div class="toolbar"><input id="q" placeholder="Tìm mã nhóm, chủ đề…" size="28">
 <select id="filter"><option value="">Tất cả nhóm</option><option value="flag">⚠ Cần xem lại</option><option value="noai">Chưa chấm được bằng AI</option><option value="nopeer">Không có phiếu chấm chéo</option></select>
 <span class="muted" id="count"></span></div>
<div class="tblwrap"><table id="tbl"><thead></thead><tbody></tbody></table></div>
<p class="note" id="foot"></p>
<div class="tip" id="tip"></div>
</div>
<script>
const D=/*DATA*/null;
const $=s=>document.querySelector(s), fmt=(v,d=1)=>v==null||v===''?'–':(+v).toFixed(d), esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const dur=s=>s?`${Math.floor(s/60)}:${String(Math.round(s%60)).padStart(2,'0')}`:'–';
const rows=D.rows, hasAI=rows.some(r=>r.AI_scaled_100!=null), hasPeer=rows.some(r=>r.G_final_100!=null);
$('#title').textContent=D.assignment; $('#subtitle').textContent=`${D.course} · cập nhật ${D.generated}`+(hasAI?` · AI: ${D.model}`:'');
const tip=$('#tip'); function showTip(e,html){tip.innerHTML=html;tip.style.display='block';const x=Math.min(e.clientX+14,innerWidth-300);tip.style.left=x+'px';tip.style.top=(e.clientY+14)+'px'} function hideTip(){tip.style.display='none'}
const mean=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
// ---------- tiles
const S=D.summary||{}, P=S.G_peer_100||{}, ai=rows.map(r=>r.AI_scaled_100).filter(v=>v!=null), pf=rows.map(r=>r.G_final_100).filter(v=>v!=null);
const tiles=[['Số nhóm',rows.length,''],hasAI&&['Đã chấm bằng AI',ai.length,`${rows.length-ai.length} nhóm cần xử lý tay`],
 hasAI&&['Điểm AI trung bình',fmt(mean(ai)/10,2),'thang 10'],hasPeer&&['Điểm chấm chéo TB (G_final)',fmt(mean(pf)/10,2),'thang 10'],
 P.pearson!=null&&['Tương quan AI – chấm chéo',fmt(P.pearson,2),`Spearman ${fmt(P.spearman,2)} · ${S.n} nhóm`],
 P.mae!=null&&['Lệch trung bình',fmt(P.mae/10,2),`AI ${P.bias>=0?'cao':'thấp'} hơn ${fmt(Math.abs(P.bias)/10,2)} điểm (thang 10)`],
 S.flagged!=null&&['⚠ Cần xem lại',S.flagged,'lệch ≥ 1,5 điểm (thang 10)'],
 D.peer.clean&&['Phiếu chấm chéo hợp lệ',D.peer.clean,`/ ${D.peer.raw} phiếu gốc`]].filter(Boolean);
$('#tiles').innerHTML=tiles.map(([l,v,s])=>`<div class="tile"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join('');
// ---------- charts
const NS='http://www.w3.org/2000/svg';
function card(title,sub,legend){const c=document.createElement('div');c.className='card';c.innerHTML=`<h2>${title}</h2><p class="sub">${sub}</p>${legend?`<div class="legend">${legend}</div>`:''}`;$('#charts').appendChild(c);return c}
function svgEl(w,h){const s=document.createElementNS(NS,'svg');s.setAttribute('viewBox',`0 0 ${w} ${h}`);s.setAttribute('width','100%');s.setAttribute('role','img');return s}
function add(p,tag,attrs,text){const e=document.createElementNS(NS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);if(text!=null)e.textContent=text;p.appendChild(e);return e}
const L1='<span><i style="background:var(--series-1)"></i>AI</span>', L2='<span><i style="background:var(--series-2)"></i>Chấm chéo</span>';
// scatter AI vs peer
if(hasAI&&hasPeer){
 const c=card('Điểm AI so với điểm chấm chéo','Mỗi chấm là một nhóm (thang 10, tổng các tiêu chí). Nằm trên đường chéo = hai bên cho điểm bằng nhau.',
  '<span><i style="background:var(--series-1);border-radius:50%"></i>Nhóm</span><span><i style="background:var(--critical);border-radius:50%"></i>⚠ Lệch ≥ 1,5 điểm</span>');
 const pts=rows.filter(r=>r.AI_scaled_100!=null&&r.G_peer_100!=null), W=520,H=360,m={l:42,r:14,t:10,b:36};
 const vals=pts.flatMap(r=>[r.AI_scaled_100,r.G_peer_100]), lo=Math.max(0,Math.floor((Math.min(...vals)-5)/10)*10), hi=100;
 const x=v=>m.l+(v-lo)/(hi-lo)*(W-m.l-m.r), y=v=>H-m.b-(v-lo)/(hi-lo)*(H-m.t-m.b), s=svgEl(W,H);
 for(let v=lo;v<=hi;v+=10){add(s,'line',{x1:m.l,x2:W-m.r,y1:y(v),y2:y(v),stroke:'var(--grid)'});add(s,'text',{x:m.l-6,y:y(v)+4,'text-anchor':'end'},v/10);add(s,'text',{x:x(v),y:H-m.b+16,'text-anchor':'middle'},v/10)}
 add(s,'line',{x1:x(lo),y1:y(lo),x2:x(hi),y2:y(hi),stroke:'var(--axis)','stroke-dasharray':'4 4'});
 add(s,'text',{x:(W+m.l)/2,y:H-4,'text-anchor':'middle'},'Điểm AI');add(s,'text',{x:12,y:(H-m.b)/2,'text-anchor':'middle',transform:`rotate(-90 12 ${(H-m.b)/2})`},'Điểm chấm chéo (G_peer)');
 for(const r of pts){const f=!!r.Flag;const g=add(s,'circle',{cx:x(r.AI_scaled_100),cy:y(r.G_peer_100),r:f?6:5,fill:f?'var(--critical)':'var(--series-1)',stroke:'var(--surface-1)','stroke-width':2,'fill-opacity':.9,style:'cursor:pointer'});
  g.onmousemove=e=>showTip(e,`<b>${esc(r.Group_ID)}</b>${f?' <span class="flag">⚠ cần xem lại</span>':''}<br>AI: <b>${fmt(r.AI_10,1)}</b>/10 ${esc(r.AI_xep_loai||'')} · Chấm chéo: <b>${fmt(r.G_peer_100/10,1)}</b><br>G_final: ${fmt(r.G_final_100/10,2)} · ${r.Votes_Peer??0} phiếu chéo<br><span class="muted">${esc(r.Topic||'')}</span>`);
  g.onmouseleave=hideTip; g.onclick=()=>openRow(r.Group_ID)}
 c.appendChild(s)}
// criteria comparison (thang 10 theo rubric)
const lvl=f=>f<=.40?'Mức 1 (0–40%)':f<=.60?'Mức 2 (41–60%)':f<=.80?'Mức 3 (61–80%)':'Mức 4 (81–100%)';
if(hasAI){
 const c=card('Điểm trung bình từng tiêu chí','Theo điểm tối đa của rubric (Nội dung 3, Thuyết trình 2, Sản phẩm 3, Báo cáo 2; tổng 10). Vạch dọc là ranh giới các mức: 40% · 60% · 80% điểm tối đa.',hasPeer?L1+L2:'');
 const W=520,rowH=hasPeer?52:34,H=D.criteria.length*rowH+24,m={l:168,r:46},s=svgEl(W,H), x=v=>m.l+v/100*(W-m.l-m.r);
 [0,40,60,80,100].forEach(v=>{add(s,'line',{x1:x(v),x2:x(v),y1:0,y2:H-20,stroke:'var(--grid)'});add(s,'text',{x:x(v),y:H-6,'text-anchor':'middle'},v+'%')});
 D.criteria.forEach((cr,i)=>{const a=mean(rows.map(r=>r['AI_'+cr.key]).filter(v=>v!=null)), p=mean(rows.map(r=>r['Peer_'+cr.key]).filter(v=>v!=null));
  const y0=i*rowH+6; add(s,'text',{x:m.l-10,y:y0+(hasPeer?22:14),'text-anchor':'end',class:'val'},`${cr.name} (/${cr.pt})`);
  [[a,'var(--series-1)','AI'],hasPeer&&[p,'var(--series-2)','Chấm chéo']].filter(Boolean).forEach(([v,col,lab],j)=>{if(v==null)return;const yy=y0+j*20,w=x(v/cr.max*100)-m.l;
   const b=add(s,'path',{d:`M${m.l},${yy}h${Math.max(0,w-4)}a4,4 0 0 1 4,4v8a4,4 0 0 1 -4,4h${-Math.max(0,w-4)}z`,fill:col});
   add(s,'text',{x:m.l+w+5,y:yy+12,class:'val'},fmt(v/cr.max*cr.pt,2));b.onmousemove=e=>showTip(e,`<b>${cr.name}</b><br>${lab}: ${fmt(v/cr.max*cr.pt,2)}/${cr.pt} · ${lvl(v/cr.max)}<br>trên phiếu chấm: ${fmt(v,1)}/${cr.max}`);b.onmouseleave=hideTip})});
 c.appendChild(s)}
// distribution
{const c=card('Phân bố điểm các nhóm','Số nhóm theo từng khoảng điểm (thang 10).',hasAI&&hasPeer?L1+L2:'');
 const bins=[[0,5],[5,6],[6,7],[7,8],[8,9],[9,10.01]], cnt=a=>bins.map(([l,h])=>a.filter(v=>v/10>=l&&v/10<h).length);
 const series=[hasAI&&[cnt(ai),'var(--series-1)','AI'],hasPeer&&[cnt(pf),'var(--series-2)','Chấm chéo (G_final)']].filter(Boolean);
 const W=520,H=250,m={l:34,r:10,t:16,b:30},s=svgEl(W,H),mx=Math.max(1,...series.flatMap(x=>x[0])),bw=(W-m.l-m.r)/bins.length,y=v=>H-m.b-v/mx*(H-m.t-m.b);
 for(let k=0;k<=4;k++){const v=Math.round(mx*k/4);add(s,'line',{x1:m.l,x2:W-m.r,y1:y(v),y2:y(v),stroke:'var(--grid)'});add(s,'text',{x:m.l-6,y:y(v)+4,'text-anchor':'end'},v)}
 bins.forEach(([l,h],i)=>{add(s,'text',{x:m.l+bw*i+bw/2,y:H-10,'text-anchor':'middle'},i==0?'< 5':`${l}–${Math.round(h)}`);
  series.forEach(([cn,col,lab],j)=>{const w=(bw-14)/series.length,xx=m.l+bw*i+7+j*(w+2),hh=H-m.b-y(cn[i]);if(!cn[i])return;
   const b=add(s,'path',{d:`M${xx},${H-m.b}v${-Math.max(0,hh-4)}a4,4 0 0 1 4,-4h${w-8}a4,4 0 0 1 4,4v${Math.max(0,hh-4)}z`,fill:col});
   b.onmousemove=e=>showTip(e,`${lab}: <b>${cn[i]}</b> nhóm có điểm ${i==0?'dưới 5':l+' – '+Math.round(h)}`);b.onmouseleave=hideTip})});
 c.appendChild(s)}
// ---------- table
const cols=[['Group_ID','Nhóm','l'],['Duration','Thời lượng'],...(hasAI?D.criteria.map(c=>['AI_'+c.key,`${c.name} /${c.pt}`]):[]),
 ...(hasAI?[['AI_scaled_100','AI tổng /10']]:[]),...(hasPeer?[['Votes_Peer','Phiếu chéo'],['G_peer_100','Chéo /10'],['G_final_100','G_final /10']]:[]),
 ...(hasAI&&hasPeer?[['Diff_AI_vs_Peer','Lệch']]:[]),['Flag','','l']];
let sortK='Group_ID',sortDir=1,openId=null;
$('#tbl thead').innerHTML='<tr>'+cols.map(([k,l,c])=>`<th class="${c||''}" data-k="${k}">${l}</th>`).join('')+'</tr>';
document.querySelectorAll('th').forEach(th=>th.onclick=()=>{const k=th.dataset.k;sortDir=sortK===k?-sortDir:1;sortK=k;render()});
function cell(r,k){const v=r[k];if(k==='Group_ID')return `<b>${esc(v)}</b>`;if(k==='Duration'){const d=v;const bad=d&&(d<300||d>420);return d?`<span class="${bad?'flag':''}" title="${bad?'Ngoài 5–7 phút':''}">${dur(d)}</span>`:'<span class="muted">–</span>'}
 if(k==='Flag')return v?'<span class="flag">⚠ xem lại</span>':(r.AI_Status&&r.AI_Status!=='ok'?`<span class="muted">${esc(r.AI_Status)}</span>`:'');
 if(k.startsWith('AI_')&&D.criteria.some(c=>'AI_'+c.key===k)){const lv=r[k+'_level'];const cr=D.criteria.find(c=>'AI_'+c.key===k);return v==null?'<span class="muted">–</span>':`<span title="${esc(r[k+'_muc']||'')} · trên phiếu chấm ${fmt(v,1)}/${cr.max}">${fmt(r[k+'_diem'],1)}<span class="lv">M${lv}</span></span>`}
 if(k==='AI_scaled_100')return v==null?'<span class="muted">–</span>':`<b>${fmt(v/10,1)}</b> <span class="muted" style="font-size:12px">${esc((r.AI_xep_loai||'').replace(/ \(.*/,''))}</span>`;
 if(k==='G_peer_100'||k==='G_final_100')return v==null?'–':fmt(v/10,2);
 if(k==='Diff_AI_vs_Peer')return v==null?'–':`${v>0?'+':''}${fmt(v/10,2)}`; if(k==='Votes_Peer')return v??0; return fmt(v)}
function aspHtml(r,c){let a=[];try{a=JSON.parse(r['AI_'+c.key+'_asp']||'[]')}catch(e){}
 if(!a.length)return '';
 return (r['AI_'+c.key+'_ket_luan']?`<p><i>${esc(r['AI_'+c.key+'_ket_luan'])}</i></p>`:'')+a.map(x=>`<div class="asp"><b>${esc(x.aspect)} – Mức ${x.level}</b>: <span class="muted">“${esc(x.rubric_match||'')}”</span>
 <p>${esc(x.observed||'')}</p>${(x.evidence||[]).length?`<ul>${x.evidence.map(e=>`<li>${esc(e)}</li>`).join('')}</ul>`:''}${x.why_not_higher?`<p class="muted">Chưa đạt mức ${x.level+1}: ${esc(x.why_not_higher)}</p>`:''}</div>`).join('')}
function detail(r){const crit=D.criteria.map(c=>(r['AI_'+c.key+'_asp']&&r['AI_'+c.key+'_asp']!=='[]')?`<h4>${c.name} – ${r['AI_'+c.key+'_muc']?esc(r['AI_'+c.key+'_muc']):'mức –'}: ${fmt(r['AI_'+c.key+'_diem'],1)}/${c.pt} <span class="muted">(phiếu chấm ${fmt(r['AI_'+c.key],1)}/${c.max})</span></h4>${aspHtml(r,c)}`:r['AI_'+c.key+'_evidence']?`<h4>${c.name} – ${r['AI_'+c.key+'_muc']?esc(r['AI_'+c.key+'_muc']):'mức –'}: ${fmt(r['AI_'+c.key+'_diem'],1)}/${c.pt} <span class="muted">(phiếu chấm ${fmt(r['AI_'+c.key],1)}/${c.max})</span></h4><p>${esc(r['AI_'+c.key+'_evidence'])}</p>`:'').join('');
 return `<tr class="detail"><td colspan="${cols.length}"><div class="cols">
 <div><h4>Thông tin</h4><p>${r.video_url?`<a href="${esc(r.video_url)}" target="_blank" rel="noopener">Mở video ↗</a><br>`:''}${r.Topic?`<b>${esc(r.Topic)}</b><br>`:''}${r.Field?`Lĩnh vực: ${esc(r.Field)}<br>`:''}${r.members?`Thành viên: ${esc(r.members)}<br>`:''}${r.Report_Status?`Báo cáo: ${esc(r.Report_Status)}<br>`:''}${r.note?`Ghi chú: ${esc(r.note)}`:''}</p>
 ${r.Applications?`<h4>Ứng dụng được trình bày</h4><p>${esc(r.Applications).split('; ').map(a=>`<span class="chip">${a}</span>`).join('')}</p>`:''}
 ${r.Issues?`<h4 class="flag">⚠ Cần giảng viên lưu ý</h4><p>${esc(r.Issues)}</p>`:''}${r.AI_Error?`<h4 class="flag">Lỗi chấm AI</h4><p>${esc(r.AI_Error)}</p>`:''}
 ${hasPeer?`<h4>Chấm chéo</h4><p>${r.Votes_Self??0} phiếu tự chấm (TB ${fmt(r.G_self_100)}), ${r.Votes_Peer??0} phiếu chéo (TB cắt tỉa ${fmt(r.G_peer_100)}, σ ${fmt(r.Sigma_p_100)})<br>G_final = ${fmt(r.G_final_100)} → <b>${fmt(r.G_final,2)}</b>/10 ${r.Note?`<br><span class="flag">${esc(r.Note)}</span>`:''}</p>`:''}</div>
 <div><h4>Ưu điểm</h4><p>${esc(r.Strengths||'–')}</p><h4>Hạn chế</h4><p>${esc(r.Weaknesses||'–')}</p><h4>Góp ý hoàn thiện</h4><p>${esc(r.Suggestions||'–')}</p></div>
 <div>${crit||'<p class="muted">Chưa có chấm AI.</p>'}</div></div></td></tr>`}
function render(){const q=$('#q').value.toLowerCase(),f=$('#filter').value;
 let rs=rows.filter(r=>(!q||`${r.Group_ID} ${r.Topic||''} ${r.Field||''}`.toLowerCase().includes(q))&&(!f||(f==='flag'&&r.Flag)||(f==='noai'&&r.AI_scaled_100==null)||(f==='nopeer'&&!r.Votes_Peer)));
 rs.sort((a,b)=>{const x=a[sortK],y=b[sortK];if(x==null)return 1;if(y==null)return -1;return (x>y?1:x<y?-1:0)*sortDir});
 $('#count').textContent=`${rs.length} nhóm`;
 $('#tbl tbody').innerHTML=rs.map(r=>`<tr class="row" data-id="${esc(r.Group_ID)}">${cols.map(([k,,c])=>`<td class="${c||''}">${cell(r,k)}</td>`).join('')}</tr>${openId===r.Group_ID?detail(r):''}`).join('');
 document.querySelectorAll('tr.row').forEach(tr=>tr.onclick=()=>{openId=openId===tr.dataset.id?null:tr.dataset.id;render()})}
function openRow(id){openId=id;$('#q').value='';$('#filter').value='';render();document.querySelector(`tr[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({behavior:'smooth',block:'center'})}
$('#q').oninput=render;$('#filter').onchange=render;render();
$('#foot').innerHTML='Bấm vào một dòng để xem dẫn chứng (có mốc thời gian) và nhận xét của AI. M1–M4 = mức trong rubric. '+
 'Điểm AI chỉ để tham khảo/đối chiếu; giảng viên chốt điểm cuối cùng. '+(D.peer.raw?`Chấm chéo: ${D.peer.raw} phiếu gốc → ${D.peer.clean} hợp lệ (loại: ${D.peer.identity} định danh/mã nhóm, ${D.peer.logic} sai loại phiếu, ${D.peer.product} sai thời lượng, ${D.peer.duplicate} trùng).`:'');
</script></body></html>"""
