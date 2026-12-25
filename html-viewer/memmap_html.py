#!/usr/bin/env python3
"""memmap_html.py - build an interactive viewer from memmap.py map files.

    memmap_html.py sorcerer.yaml                      writes sorcerer.html
    memmap_html.py *.yaml mame/*.yaml -o maps.html    many maps in one page

The result is a single HTML file that needs no server and no network.
docs/format.md describes the format. Needs memmap.py, either beside this file or
in ../svg-renderer as in the repository.
"""
import argparse
import glob
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "memmap.py").is_file():
    sys.path.insert(0, str(HERE.parent / "svg-renderer"))
try:
    import memmap
    from memmap import MapError
except ModuleNotFoundError as e:
    if e.name != "memmap":
        raise
    sys.exit("error: memmap.py not found; put it beside memmap_html.py or "
             "keep it in ../svg-renderer")


def one_line(text):
    return None if text is None else " ".join(str(text).split())


def shift_text(text, by, digits):
    """Move the addresses in 'MIRRORS OF 0000-0FFF' along with its block."""
    return re.sub(r"\b[0-9A-F]{%d}\b" % digits,
                  lambda m: f"{int(m[0], 16) + by:0{digits}X}", text)


def block_data(b, col, index):
    d = {"lo": b.lo, "hi": b.hi, "label": one_line(b.label)}
    if b.cells:
        d["cells"] = [one_line(c) for c in b.cells]
    if b.style != "solid":
        d["style"] = b.style
    if b.fill:
        d["fill"] = b.fill
    if b.note:
        d["note"] = str(b.note)
    if b.description:
        d["desc"] = str(b.description).strip()
    links = []
    for ref in b.to:
        name, _, rng = str(ref).partition("@")
        t = col.fig.find(name, b.where)
        lo, hi = (memmap.parse_range(rng, t.base, b.where) if rng
                  else (b.lo, b.hi))
        links.append({"c": index[t.id], "lo": lo, "hi": hi})
    if links:
        d["to"] = links
    return d


def split_entries(d, window):
    """'ENTRIES 3-14 (12 MORE)' drawn as one block becomes 12 choices."""
    m = re.match(r"ENTRIES (\d+)-(\d+)\b", d["label"] or "")
    size = d["hi"] - d["lo"] + 1
    if not m or size == window or size % window:
        return [d]
    a, b = int(m[1]), int(m[2])
    if size // window != b - a + 1:
        return [d]
    return [{"lo": d["lo"] + i * window, "hi": d["lo"] + (i + 1) * window - 1,
             "label": f"ENTRY {a + i}"} for i in range(b - a + 1)]


def figure_data(spec, n, machine, sources, stem):
    fig = memmap.Figure(spec, n)
    index = {c.id: i for i, c in enumerate(fig.columns)}
    group_of = {}
    for g in fig.groups:
        for name in memmap.as_list(g.get("columns")):
            group_of[str(name)] = one_line(g.get("label"))
    cols = []
    for c in fig.columns:
        targets, arrows = [], False
        for z in c.zooms:
            t = fig.find(z["target"], c.where)
            if z["range"]:
                lo, hi = memmap.parse_range(z["range"], t.base, c.where)
                targets.append({"c": index[t.id], "lo": lo, "hi": hi})
            else:
                arrows = True
                off = memmap.parse_addr(z["offset"], c.base, c.where)
                targets.append({"c": index[t.id], "off": off})
        head = one_line(c.heading)
        name = one_line(c.spec.get("name")) or head or c.id
        d = {"id": c.id, "name": name, "head": head, "space": c.space,
             "bits": c.bits, "base": c.base, "lo": c.lo, "hi": c.hi,
             "blocks": [block_data(b, c, index) for b in c.blocks],
             "silent": c.gaps == "none",
             "heads": c.cells or None, "gap": one_line(c.gap_label),
             "group": group_of.get(c.id), "footer": one_line(c.footer),
             "desc": c.spec.get("description"),
             "notes": [{"lo": a, "hi": b, "text": one_line(t)}
                       for a, b, t in c.notes]}
        if arrows or c.inset_in and not targets:
            d["role"] = "legend"          # another drawing of the same blocks
            if c.inset_in and not targets:
                targets = [{"c": index[c.inset_in], "off": a["offset"]}
                           for a in c.addr.values()]
        elif not targets:
            d["role"] = "root"
        else:
            t = fig.columns[targets[0]["c"]]
            same = (t.space, t.bits) == (c.space, c.bits)
            if "bank" in c.spec:
                d["role"], d["sw"] = "bank", one_line(c.spec["bank"])
            elif "option" in c.spec:
                d["role"], d["sw"] = "option", one_line(c.spec["option"])
            elif same:
                d["role"] = "inside"
            elif c.space == "memory":
                d["role"], d["sw"] = "bank", head or c.id
            else:
                d["role"] = "fields"
        d["targets"] = targets
        cols.append(d)

    # several same-space sections of one range are choices, not details
    seen = {}
    for d in cols:
        if d["role"] == "inside":
            seen.setdefault((d["targets"][0]["c"], d["targets"][0]["lo"],
                             d["targets"][0]["hi"]), []).append(d)
    for (c, lo, hi), group in seen.items():
        if len(group) > 1:
            t = cols[c]
            hit = [b["label"] for b in t["blocks"]
                   if (b["lo"], b["hi"]) == (lo, hi) and b["label"]]
            for d in group:
                d["role"], d["sw"] = "option", hit[0] if hit else "SECTION"

    # blocks drawn too thin to label take their text from the detail drawing
    def same_space(a, b):
        return (a["space"], a["bits"]) == (b["space"], b["bits"])
    for i, d in enumerate(cols):
        for b in d["blocks"]:
            if b["label"] or b.get("cells"):
                continue
            for o in cols:
                offs = {t["off"] for t in o["targets"]
                        if t["c"] == i and "off" in t}
                if o is not d and same_space(o, d) and o["role"] == "root":
                    offs.add(0)
                for x in o["blocks"]:
                    if any((x["lo"] + f, x["hi"] + f) == (b["lo"], b["hi"])
                           for f in offs) and (x["label"] or x.get("cells")):
                        for k in ("label", "cells", "note", "desc"):
                            if x.get(k) and not b.get(k):
                                b[k] = x[k]
        for b in d["blocks"]:
            for n_ in d["notes"]:
                if n_["lo"] <= b["hi"] and n_["hi"] >= b["lo"]:
                    b.setdefault("marks", []).append(n_["text"])

    # a section also explains the same block in sibling columns
    for d in cols:
        if d["role"] != "inside":
            continue
        for t in list(d["targets"]):
            base = [b for b in cols[t["c"]]["blocks"]
                    if (b["lo"], b["hi"]) == (t["lo"], t["hi"])]
            for i, o in enumerate(cols):
                if (i != t["c"] and o is not d and base and base[0]["label"]
                        and o["role"] != "legend" and same_space(o, d)
                        and not any(x["c"] == i for x in d["targets"])
                        and any((b["lo"], b["hi"], b["label"]) ==
                                (t["lo"], t["hi"], base[0]["label"])
                                for b in o["blocks"])):
                    d["targets"].append({"c": i, "lo": t["lo"], "hi": t["hi"]})

    # the same choices offered at other addresses
    for c, d in zip(fig.columns, list(cols)):
        for name, rng in (c.spec.get("same_at") or {}).items():
            lo, hi = memmap.parse_range(rng, c.base, c.where)
            by, digits = lo - d["lo"], max(1, -(-d["bits"] // 4))
            twin = dict(d, id=f"{d['id']}@{name}", sw=one_line(name),
                        lo=lo, hi=hi, blocks=[], notes=[])
            for b in d["blocks"]:
                x = dict(b, lo=b["lo"] + by, hi=b["hi"] + by)
                if b.get("style") == "hatched" and b["label"]:
                    x["label"] = shift_text(b["label"], by, digits)
                x.pop("note", None)
                twin["blocks"].append(x)
            twin["targets"] = [{"c": t["c"], "lo": lo, "hi": hi}
                               for t in d["targets"]]
            cols.append(twin)

    for d in cols:
        if d["role"] == "bank":
            w = d["targets"][0]["hi"] - d["targets"][0]["lo"] + 1
            d["entries"] = [e for b in d["blocks"] for e in split_entries(b, w)
                            if (b.get("label") or "") != "AND SO ON"]
            d["entries"].sort(key=lambda b: [
                int(x) for x in re.findall(r"\d+", b["label"] or "0")[:1]])
    if not any(d["role"] == "root" for d in cols):
        raise MapError(f"{fig.where}: every column is a zoom of another one")
    ident = f"{stem}/{fig.id or n + 1}"
    title = one_line(fig.title) or fig.id or stem
    return {"id": ident, "machine": machine or title, "title": title,
            "desc": spec.get("description"),
            "sources": sources, "cols": cols}


def collect(files):
    maps, used = [], {}
    for name in files:
        try:
            specs, doc = memmap.load(name)
            stem = Path(name).stem
            used[stem] = used.get(stem, 0) + 1
            if used[stem] > 1:
                stem += f"-{used[stem]}"
            for n, spec in enumerate(specs):
                maps.append(figure_data(
                    spec, n, one_line(doc.get("machine")),
                    [str(s) for s in memmap.as_list(doc.get("sources"))],
                    stem))
        except (MapError, OSError, json.JSONDecodeError) as e:
            raise MapError(f"{name}: {e}")
    return maps


PAGE = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@TITLE@</title>
<style>
:root{--paper:#fdfdfb;--ink:#16181b;--soft:#5f656d;--rule:#c9ccd0;--desk:#eceded;
--mark:#ffe27a;--markink:#16181b;--link:#cfe3ff;--diff:#e4572e;--field:#fff}
:root.dark{--paper:#1d2024;--ink:#e9eaec;--soft:#a0a6ae;--rule:#454b53;--desk:#141619;
--mark:#8a6d10;--markink:#fff;--link:#27456d;--diff:#ff8a66;--field:#262a2f}
*{box-sizing:border-box}
[hidden]{display:none!important}
html,body{height:100%;margin:0}
body{display:flex;flex-direction:column;background:var(--desk);color:var(--ink);
font:14px/1.4 Helvetica,Arial,"Liberation Sans",sans-serif}
button,select,input{font:inherit;color:inherit;background:var(--field);
border:1px solid var(--rule);border-radius:4px;padding:5px 9px;min-height:32px}
button{cursor:pointer}
button:hover,select:hover{border-color:var(--soft)}
button[aria-pressed=true]{background:var(--ink);color:var(--paper);border-color:var(--ink)}
button:disabled{opacity:.4;cursor:default}
:focus-visible{outline:2px solid #2f7de1;outline-offset:1px}
.mono,.r{font-family:ui-monospace,"SF Mono",Menlo,Consolas,"Liberation Mono",monospace;
font-variant-numeric:tabular-nums}
header{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;padding:10px 14px;
background:var(--paper);border-bottom:1px solid var(--rule)}
#map{max-width:min(440px,60vw);font-weight:bold}
.seg{display:inline-flex}.seg button{border-radius:0;margin-left:-1px}
.seg button:first-child{border-radius:4px 0 0 4px;margin-left:0}
.seg button:last-child{border-radius:0 4px 4px 0}
.find{position:relative;margin-left:auto}
.find input{width:230px}
#hits{position:absolute;right:0;top:36px;width:min(480px,92vw);max-height:60vh;overflow:auto;
background:var(--paper);border:1px solid var(--soft);border-radius:4px;z-index:20;
box-shadow:0 6px 24px #0003}
#hits button{display:block;width:100%;border:0;border-radius:0;text-align:left;
border-bottom:1px solid var(--rule);background:none}
#hits button.on,#hits button:hover{background:var(--link)}
#hits small{display:block;color:var(--soft)}
#hits p{margin:0;padding:10px;color:var(--soft)}
#bar{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;padding:7px 14px;
border-bottom:1px solid var(--rule);background:var(--paper)}
#bar .lab{color:var(--soft)}
#bar button,#bar select{min-height:28px;padding:3px 8px}
#cols,#crumbs{display:flex;flex-wrap:wrap;gap:4px;align-items:center}
#cols button{max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#crumbs{margin-left:auto}
main{flex:1;display:flex;min-height:0}
#stage{flex:1;overflow:auto;padding:14px;min-width:0}
#grid{display:grid;gap:0 26px;justify-content:start;grid-template-rows:auto auto}
.ph{grid-row:1;padding-bottom:10px}
.ph h2{font-size:15px;margin:0;line-height:1.25;overflow-wrap:anywhere}
.ph p{margin:1px 0 0;color:var(--soft);font-size:12.5px}
.ph .tools{float:right;display:flex;gap:3px;margin-left:8px}
.ph .tools button{min-height:26px;min-width:26px;padding:0 6px}
.fold{clear:right;margin-top:5px;font-size:12.5px}.fold summary{cursor:pointer}
.sw{clear:right;display:flex;align-items:center;gap:6px;margin-top:5px;font-size:12.5px}
.sw span{flex:1;min-width:0;overflow-wrap:anywhere}
.sw select{min-height:26px;padding:1px 4px;max-width:58%}
.sw.set select{background:var(--mark);color:var(--markink)}
.pb{grid-row:2;position:relative;overflow:hidden}
.b{position:absolute;overflow:hidden;border:1.5px solid var(--ink);background:var(--paper);
cursor:pointer;padding:0;display:flex;align-items:center;justify-content:center;
text-align:center;font-weight:bold;font-size:12.5px;line-height:1.18}
.anim .b,.anim .r{transition:top .26s ease,height .26s ease,left .2s ease}
.b.gap{border-style:dashed;font-weight:normal;color:var(--soft);background:none}
.b.dashed{border-style:dashed}
.b.hatched{background:repeating-linear-gradient(135deg,var(--paper) 0 5px,var(--rule) 5px 6px)}
.b.hatched .t{background:var(--paper);padding:1px 5px}
.b:hover{box-shadow:inset 0 0 0 1.5px var(--soft)}
.b.linked{background:var(--link)}
.b.sel{background:var(--mark);color:var(--markink)}
.b.sel .t{background:none}
.b.diff{box-shadow:inset 5px 0 0 var(--diff)}
.b .t{padding:0 6px;overflow-wrap:anywhere}
.b small{display:block;font-weight:normal;font-size:11.5px}
.b .cell{flex:1;align-self:stretch;display:flex;align-items:center;justify-content:center;
padding:0 5px;min-width:0;overflow-wrap:anywhere}
.b .cell+.cell{border-left:1px solid var(--ink)}
.b .cell.no{font-weight:normal;color:var(--soft)}
.b .more{position:absolute;right:0;top:0;bottom:0;width:26px;border:0;border-radius:0;
min-height:0;padding:0;background:none;font-size:15px}
.b .more:hover{background:var(--link);color:var(--ink)}
.b.has .t,.b.has .cell:nth-last-child(2){padding-right:26px}
.b.open{justify-content:flex-start;align-items:flex-start}
.b.open>.lane{width:24px;height:100%;display:flex;align-items:center;justify-content:center;
overflow:hidden;font-size:11.5px}
.b.open>.lane i{writing-mode:vertical-rl;transform:rotate(180deg);font-style:normal;white-space:nowrap}
.r{position:absolute;left:0;font-size:11.5px;line-height:14px;height:14px;text-align:right;
white-space:nowrap;pointer-events:none}
.hair{position:absolute;left:0;right:0;height:0;border-top:1px solid #2f7de166;pointer-events:none;z-index:5}
.hair b{position:absolute;left:0;top:1px;background:#2f7de1;color:#fff;font-size:11px;padding:0 4px;line-height:15px}
aside{width:350px;overflow:auto;background:var(--paper);border-left:1px solid var(--rule);
padding:16px 18px;overflow-wrap:anywhere}
aside h2{font-size:17px;margin:0 0 2px;line-height:1.25}
aside h3{font-size:13px;margin:18px 0 6px}
aside p{margin:6px 0;white-space:pre-line}
aside .src{font-size:12px;background:var(--desk);padding:8px;border-radius:4px;white-space:pre-wrap;margin:8px 0}
aside .where{font-size:15px}
aside table{border-collapse:collapse;width:100%;font-size:13px}
aside td,aside th{border-bottom:1px solid var(--rule);padding:5px 6px 5px 0;text-align:left;vertical-align:top}
aside th{font-weight:normal;color:var(--soft);white-space:nowrap}
aside tr.go{cursor:pointer}aside tr.go:hover{background:var(--link)}
aside tr.on{background:var(--mark);color:var(--markink)}
aside .act{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}
aside a{color:inherit}
.soft{color:var(--soft)}
@media(max-width:820px){main{flex-direction:column}aside{width:auto;max-height:44%;border-left:0;
border-top:1px solid var(--rule)}#stage{padding:10px}.find{margin-left:0;flex:1}.find input{width:100%}
#crumbs{margin-left:0}}
@media(prefers-reduced-motion:reduce){.anim .b,.anim .r{transition:none}}
</style>
</head>
<body>
<header>
<select id="map" aria-label="Map"></select>
<span class="seg" role="group" aria-label="Block heights">
<button id="fit" title="Every block tall enough to read">Readable</button>
<button id="scale" title="Heights follow size">To scale</button></span>
<button id="flip" title="Put address 0 at the top or the bottom">Flip</button>
<button id="theme">Dark</button>
<div class="find"><input id="q" type="search" placeholder="Find a name or address"
 aria-label="Find a name or address" autocomplete="off"><div id="hits" hidden></div></div>
</header>
<div id="bar">
<span class="lab">Show</span><span id="cols"></span>
<select id="add" aria-label="Add a column to compare"></select>
<button id="link" title="Zooming one column zooms every column with the same address space">Zoom together</button>
<button id="diff">Mark differences</button>
<span id="crumbs"></span>
</div>
<main><div id="stage"><div id="grid"></div></div><aside id="info" aria-live="polite"></aside></main>
<script id="data" type="application/json">@DATA@</script>
<script>
"use strict";
const MAPS=JSON.parse(document.getElementById("data").textContent);
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;
  if(text!=null)e.textContent=text;return e};
const S={m:0,panes:[],mode:"fit",flip:false,link:true,diff:false,sel:null,view:{},open:new Set()};
let groups=[],anim=false;

/* ---------- the model: a column plus its switch settings -> segments ---------- */
const col=p=>MAPS[p.m].cols[p.c];
const fmt=(a,c)=>c.base===10?String(a):a.toString(16).toUpperCase().padStart(Math.max(1,Math.ceil(c.bits/4)),"0");
const rng=(lo,hi,c)=>lo===hi?fmt(lo,c):c.base===10?fmt(hi,c)+"–"+fmt(lo,c):fmt(lo,c)+"–"+fmt(hi,c);
function bytes(n,c){
  if(c.space==="bits")return n+(n===1?" bit":" bits");
  const u=c.space==="ports"?"port":"byte";
  if(u==="byte"&&n>=1048576&&n%1048576===0)return n/1048576+"M";
  if(u==="byte"&&n>=1024&&n%1024===0)return n/1024+"K";
  return n.toLocaleString()+" "+u+(n===1?"":"s");
}
function paint(list,seg){
  const out=[];
  for(const s of list){
    if(s.hi<seg.lo||s.lo>seg.hi){out.push(s);continue}
    if(s.lo<seg.lo)out.push({...s,hi:seg.lo-1,kids:clip(s.kids,s.lo,seg.lo-1)});
    if(s.hi>seg.hi)out.push({...s,lo:seg.hi+1,kids:clip(s.kids,seg.hi+1,s.hi)});
  }
  out.push(seg);return out.sort((a,b)=>a.lo-b.lo);
}
function clip(list,lo,hi){
  return list&&list.filter(s=>s.hi>=lo&&s.lo<=hi).map(s=>({...s,lo:Math.max(lo,s.lo),hi:Math.min(hi,s.hi),
    kids:clip(s.kids,Math.max(lo,s.lo),Math.min(hi,s.hi))}));
}
function build(m,ci,sw,found,seen){
  const cols=MAPS[m].cols,c=cols[ci];let segs=[];
  if(seen.includes(ci))return segs;
  seen=[...seen,ci];
  const order=c.blocks.filter(b=>b.style==="dashed").concat(c.blocks.filter(b=>b.style!=="dashed"));
  for(const b of c.blocks)segs=paint(segs,{lo:b.lo,hi:b.hi,b,c:ci});
  cols.forEach((d,di)=>{
    for(const t of d.targets){
      if(t.c!==ci||t.lo==null)continue;
      if(d.role==="option"){
        let f=found.find(x=>x.name===d.sw);
        if(!f)found.push(f={name:d.sw,kind:"option",lo:t.lo,hi:t.hi,on:ci,choices:[]});
        f.choices.push({v:d.id,text:d.name,c:di});
        if(sw[d.sw]===d.id){
          let v=build(m,di,sw,found,seen);
          // a named gap is part of the choice; otherwise what was there shows through
          if(d.gap&&d.gap!=="UNCHANGED")v=withGaps(v,t.lo,t.hi,d);
          for(const s of clip(v,t.lo,t.hi))segs=paint(segs,{...s,via:d.sw});
        }
      }else if(d.role==="bank"){
        let f=found.find(x=>x.name===d.sw);
        if(!f)found.push(f={name:d.sw,kind:"bank",lo:t.lo,hi:t.hi,on:ci,choices:[]});
        if(!f.choices.some(x=>x.c===di))
          d.entries.forEach((e,i)=>f.choices.push({v:d.id+":"+i,text:e.label||rng(e.lo,e.hi,d),c:di,e}));
        const pick=f.choices.find(x=>x.v===sw[d.sw]);
        segs=segs.flatMap(s=>{
          if(s.hi<t.lo||s.lo>t.hi)return[s];
          const parts=[];
          for(const[a,b]of[[s.lo,Math.min(s.hi,t.lo-1)],[Math.max(s.lo,t.lo),Math.min(s.hi,t.hi)],[Math.max(s.lo,t.hi+1),s.hi]])
            if(a<=b)parts.push({...s,lo:a,hi:b,kids:clip(s.kids,a,b)});
          return parts.map(x=>x.lo>=t.lo&&x.hi<=t.hi?{...x,bank:d.sw,pick,base:t.lo}:x);
        });
      }else if(d.role==="inside"){
        const kids=build(m,di,sw,found,seen);
        const hit=segs.find(s=>s.lo<=t.lo&&s.hi>=t.hi&&s.b.lo===t.lo&&s.b.hi===t.hi);
        if(hit&&kids.length===1&&kids[0].lo===t.lo&&kids[0].hi===t.hi)
          segs=segs.map(s=>s===hit?kids[0]:s);      // nothing to open
        else if(hit)hit.kids=kids,hit.sect=di;
        else segs=paint(segs,{lo:t.lo,hi:t.hi,b:{lo:t.lo,hi:t.hi,label:d.name},c:ci,kids,sect:di});
      }
    }
  });
  return segs;
}
function withGaps(segs,lo,hi,c){
  const out=[];let at=lo;
  for(const s of segs){
    if(s.lo>at)out.push({lo:at,hi:s.lo-1,gap:true,mute:c.silent,b:{label:c.gap||""},c:s.c});
    out.push(s.kids?{...s,kids:withGaps(s.kids,s.lo,s.hi,MAPS_C(s))}:s);at=s.hi+1;
  }
  if(at<=hi)out.push({lo:at,hi,gap:true,mute:c.silent,b:{label:c.gap||""}});
  return out;
}
let curMap=0;const MAPS_C=s=>s.sect!=null?MAPS[curMap].cols[s.sect]:{gap:""};
function compose(p){
  const c=col(p),found=[];curMap=p.m;
  p.tree=withGaps(build(p.m,p.c,p.sw,found,[]),c.lo,c.hi,c);
  p.switches=found.filter(f=>f.kind==="bank"||f.choices.length);
}
function deepest(list,a){for(const s of list)if(s.lo<=a&&s.hi>=a)return s.kids?deepest(s.kids,a)||s:s;return null}
function each(list,f,d=0){for(const s of list){f(s,d);if(s.kids)each(s.kids,f,d+1)}}
const nameOf=s=>s.gap?s.b.label||(s.mute?"Not covered":"Not used"):s.b.label||(s.b.cells?[...new Set(s.b.cells.filter(Boolean))].join(" / "):"Unnamed");
const sig=s=>(s.gap?"-":nameOf(s).toUpperCase()+"|"+(s.b.style||""))+(s.pick?"|"+s.pick.v:"");

/* ---------- layout: one address axis for each group of columns ---------- */
const keyOf=(p,i)=>S.link?col(p).space+":"+col(p).bits+(col(p).role==="bank"?":"+p.m+":"+p.c:""):"pane"+i;
function range(g){const v=S.view[g.key];return v&&v.length?v[v.length-1]:[g.lo,g.hi]}
function isOpen(g,s){
  const id=g.key+"|"+s.lo+"-"+s.hi;
  if(S.open.has(id))return true;if(S.open.has("!"+id))return false;
  const[lo,hi]=range(g),a=Math.max(lo,s.lo),b=Math.min(hi,s.hi);
  if((b-a+1)/(hi-lo+1)>.6&&(S.view[g.key]||[]).length)return true;
  if(S.mode!=="scale")return false;
  let n=0;each(s.kids,()=>n++);
  return (s.hi-s.lo+1)/(hi-lo+1)*g.H>=n*22;
}
function leaves(g,list,lo,hi,d=0,out=[]){
  for(const s of list){
    if(s.hi<lo||s.lo>hi)continue;
    const open=!!s.kids&&isOpen(g,s);
    out.push({s,d,open,lo:Math.max(lo,s.lo),hi:Math.min(hi,s.hi)});
    if(open)leaves(g,s.kids,lo,hi,d+1,out);
  }
  return out;
}
function need(x,w){
  if(x.s.gap)return 22;
  const chars=t=>Math.max(1,Math.ceil((t||"").length*7.9/Math.max(40,w)));
  let n=x.s.b.cells?Math.max(...x.s.b.cells.map(t=>{
      const k=x.s.b.cells.length;return Math.max(1,Math.ceil((t||"").length*8.2/Math.max(30,w/k-12)))})):chars(x.s.b.label);
  if(x.s.bank)n+=1;
  return Math.max(28,n*15+12);
}
function layout(g){
  const[lo,hi]=range(g);
  g.items=g.panes.map(p=>leaves(g,p.tree,lo,hi));
  const cutset=new Set([lo,hi+1]);
  for(const it of g.items)for(const x of it)if(!x.open){cutset.add(x.lo);cutset.add(x.hi+1)}
  const cuts=[...cutset].sort((a,b)=>a-b),n=cuts.length-1,at=new Map(cuts.map((c,i)=>[c,i]));
  let h=[];
  if(S.mode==="scale"){
    for(let i=0;i<n;i++)h.push((cuts[i+1]-cuts[i])/(hi-lo+1)*g.H);
  }else{
    h=new Array(n).fill(0);const gapOnly=new Array(n).fill(true);
    const all=g.items.flatMap((it,k)=>it.filter(x=>!x.open).map(x=>({x,w:g.w-24*x.d-(x.s.kids?26:0)})));
    all.sort((a,b)=>(at.get(a.x.hi+1)-at.get(a.x.lo))-(at.get(b.x.hi+1)-at.get(b.x.lo)));
    for(const{x,w}of all){
      const a=at.get(x.lo),b=at.get(x.hi+1);let sum=0;
      for(let i=a;i<b;i++){sum+=h[i];if(!x.s.gap)gapOnly[i]=false}
      const lack=need(x,w)-sum;
      if(lack>0)for(let i=a;i<b;i++)h[i]+=lack/(b-a);
    }
    const total=h.reduce((a,b)=>a+b,0),spare=g.H-total;
    if(spare>0){
      const wt=h.map((_,i)=>(cuts[i+1]-cuts[i])*(gapOnly[i]?.3:1)),sum=wt.reduce((a,b)=>a+b,0);
      h=h.map((v,i)=>v+spare*wt[i]/sum);
    }
  }
  const pos=[0];for(const v of h)pos.push(pos[pos.length-1]+v);
  g.cuts=cuts;g.pos=pos;g.total=pos[n];
  g.y=a=>{let i=at.get(a);let y;if(i!=null)y=pos[i];else{
      i=Math.max(0,cuts.findIndex(c=>c>a)-1);
      y=pos[i]+(a-cuts[i])/(cuts[i+1]-cuts[i])*(pos[i+1]-pos[i])}
    return S.flip?y:g.total-y};
  g.addr=y=>{if(!S.flip)y=g.total-y;y=Math.min(Math.max(y,0),g.total-.01);
    let i=pos.findIndex(v=>v>y)-1;if(i<0)i=n-1;
    return Math.min(cuts[i+1]-1,Math.floor(cuts[i]+(y-pos[i])/(pos[i+1]-pos[i]||1)*(cuts[i+1]-cuts[i])))};
}

/* ---------- drawing ---------- */
function render(){
  S.panes.forEach(compose);
  groups=[];
  S.panes.forEach((p,i)=>{
    const key=keyOf(p,i),c=col(p);let g=groups.find(x=>x.key===key);
    if(!g)groups.push(g={key,panes:[],lo:c.lo,hi:c.hi});
    g.panes.push(p);g.lo=Math.min(g.lo,c.lo);g.hi=Math.max(g.hi,c.hi);p.g=g;
  });
  markDiffs();drawHeads();
  const stage=$("stage"),n=S.panes.length;
  const wide=Math.max(230,Math.min(n>1?360:470,(stage.clientWidth-28-26*(n-1))/n));
  $("grid").style.gridTemplateColumns=`repeat(${n},${wide}px)`;
  const headH=Math.max(...S.panes.map(p=>p.head.offsetHeight));
  const H=Math.max(320,stage.clientHeight-headH-32);
  for(const g of groups){
    g.gut=8+Math.max(...g.panes.map(p=>{const c=col(p);return rng(c.lo,c.hi||1,c).length*7+4}));
    g.H=H;g.w=wide-g.gut;layout(g);
    g.panes.forEach((p,k)=>drawBody(p,g,g.items[k],wide));
  }
  drawBar();drawInfo();save();
  if(anim){anim=false}
}
function drawHeads(){
  const grid=$("grid"),multi=new Set(S.panes.map(p=>p.m)).size>1;
  for(const e of[...grid.children])if(!S.panes.some(p=>p.head===e||p.body===e))e.remove();
  S.panes.forEach((p,i)=>{
    if(!p.head){p.head=el("div","ph");p.body=el("div","pb");p.els=new Map();
      grid.append(p.head,p.body);bindBody(p)}
    p.head.style.gridColumn=p.body.style.gridColumn=i+1;
    const c=col(p),h=p.head,busy=h.contains(document.activeElement)?document.activeElement.dataset.sw:null;
    h.textContent="";
    const tools=el("div","tools"),dup=el("button","","+");dup.title=dup.ariaLabel="Show this column again beside itself, to compare settings";
    dup.onclick=()=>{S.panes.splice(i+1,0,{m:p.m,c:p.c,sw:{...p.sw}});render()};tools.append(dup);
    if(S.panes.length>1){const x=el("button","","×");x.title=x.ariaLabel="Remove this column";
      x.onclick=()=>{S.panes.splice(i,1);if(S.sel)S.sel=null;render()};tools.append(x)}
    h.append(tools,el("h2","",paneName(p)));
    h.append(el("p","",[multi?MAPS[p.m].title:null,c.group&&c.group!==c.name?c.group:null].filter(Boolean).join(". ")));
    let host=h;
    if(p.switches.length>4){
      const n=p.switches.filter(s=>p.sw[s.name]).length,d=el("details","fold");d.open=!!p.fold;
      d.append(el("summary","",p.switches.length+" banks and switches, "+(n?n+" set":"none set")));
      d.ontoggle=()=>{if(!!p.fold!==d.open){p.fold=d.open;render()}};h.append(d);host=d}
    for(const s of p.switches){
      const row=el("label","sw"+(p.sw[s.name]?" set":""));row.append(el("span","",s.name+" "));
      const sel=el("select");sel.dataset.sw=s.name;
      sel.append(new Option(s.kind==="bank"?"any entry":"not selected",""));
      for(const o of s.choices)sel.append(new Option(o.text,o.v));
      sel.value=p.sw[s.name]||"";
      sel.onchange=()=>{setSwitch(p,s.name,sel.value)};
      row.append(sel);host.append(row);if(busy===s.name)sel.focus({preventScroll:true});
    }
  });
}
function paneName(p){const c=col(p);return c.name.length<=2&&c.group?c.name+". "+c.group:c.name}
function setSwitch(p,name,v){if(v)p.sw[name]=v;else delete p.sw[name];render()}
function drawBody(p,g,items,wide){
  const body=p.body,c=col(p),old=p.els,now=new Map(),gut=g.gut;
  body.classList.toggle("anim",anim);body.style.height=Math.ceil(g.total)+2+"px";
  const links=linkedRanges(p);
  const uses={};
  for(const x of items){
    const s=x.s,gapless=s.gap&&!nameOf(s);
    let id=x.d+":"+x.lo+"-"+x.hi+(x.open?"o":"")+(s.gap?"g":"");
    if(uses[id])continue;uses[id]=1;
    let e=old.get(id),r=old.get("r"+id);
    if(!e){e=el("div","b");e.tabIndex=-1;body.append(e);r=el("div","r");body.append(r)}
    old.delete(id);old.delete("r"+id);now.set(id,e);now.set("r"+id,r);
    const y1=g.y(x.lo),y2=g.y(x.hi+1),top=Math.min(y1,y2),h=Math.abs(y2-y1);
    e.style.top=top+"px";e.style.height=h+1.5+"px";e.style.left=gut+24*x.d+"px";
    e.style.width=wide-gut-24*x.d+"px";e.style.zIndex=x.d;
    const sel=S.sel&&S.panes[S.sel.p]===p&&S.sel.lo===s.lo&&S.sel.hi===s.hi&&S.sel.d===x.d;
    e.className="b"+(s.gap?" gap":"")+(s.b.style?" "+s.b.style:"")+(s.kids?" has":"")+(x.open?" open":"")
      +(sel?" sel":"")+(!sel&&!x.open&&links.some(l=>l[0]<=s.hi&&l[1]>=s.lo)?" linked":"")+(S.diff&&s.diff&&!x.open?" diff":"");
    e.style.background=s.b.fill&&!sel&&CSS.supports("color",s.b.fill)?s.b.fill:"";
    e.style.color=s.b.fill&&!sel&&CSS.supports("color",s.b.fill)?"#111":"";
    e.seg=x;e.textContent="";
    e.setAttribute("role","button");e.setAttribute("aria-label",rng(s.lo,s.hi,c)+" "+nameOf(s));
    e.tabIndex=sel?0:-1;
    if(x.open){
      const lane=el("div","lane");if(h>60)lane.append(el("i","",nameOf(s)));e.append(lane);
      const b=el("button","more","−");b.style.cssText="left:0;right:auto;bottom:auto;width:22px;height:22px";
      b.title=b.ariaLabel="Close "+nameOf(s);b.onclick=ev=>{ev.stopPropagation();toggle(g,s)};
      if(h>=22)e.append(b);
    }else if(h>=11){
      const small=h<18;e.style.fontSize=small?"10px":"";
      if(s.b.cells&&!s.gap&&!s.pick){
        const heads=MAPS[p.m].cols[s.c].heads||[];
        s.b.cells.forEach((t,i)=>{const q=el("div","cell"+(t?"":" no"),t||"—");
          if(heads[i])q.title=heads[i]+": "+(t||"nothing");e.append(q)});
      }else{
        const t=el("div","t",s.gap?s.b.label:nameOf(s));
        if(s.bank&&h>=34)t.append(el("small","",s.pick?bankText(p,s):"any entry"));
        e.append(t);
      }
      if(s.kids&&h>=18){const b=el("button","more","+");b.title=b.ariaLabel="Open "+nameOf(s)+" in place";
        b.onclick=ev=>{ev.stopPropagation();toggle(g,s)};e.append(b)}
    }
    e.title=rng(s.lo,s.hi,c)+"  "+nameOf(s);
    r.textContent=!x.open&&h>=11?rng(s.lo,s.hi,c):"";
    r.style.top=top+h/2-7+"px";r.style.width=gut-6+"px";
  }
  for(const e of old.values())e.remove();
  p.els=now;
}
function bankText(p,s){
  const d=MAPS[p.m].cols[s.pick.c],o=s.lo-s.base,e=s.pick.e;
  return s.pick.text.toLowerCase()+": "+d.name+" "+rng(Math.min(e.hi,e.lo+o),Math.min(e.hi,e.lo+o+s.hi-s.lo),d);
}
function selected(){
  if(!S.sel)return null;const p=S.panes[S.sel.p];if(!p||!p.tree)return null;
  let hit=null;each(p.tree,(s,d)=>{if(s.lo===S.sel.lo&&s.hi===S.sel.hi&&d===S.sel.d)hit=s});
  if(!hit){hit=deepest(p.tree,S.sel.lo);if(hit)each(p.tree,(s,d)=>{if(s===hit)S.sel={p:S.sel.p,lo:s.lo,hi:s.hi,d}})}
  return hit;
}
function linkedRanges(p){
  const s=selected(),out=[];if(!s)return out;const from=S.panes[S.sel.p];
  if(p!==from&&p.g===from.g)out.push([s.lo,s.hi]);
  for(const t of s.b.to||[])if(p.m===from.m&&p.c===t.c)out.push([t.lo,t.hi]);
  if(s.pick&&p.m===from.m&&p.c===s.pick.c)out.push([s.pick.e.lo,s.pick.e.hi]);
  if(p!==from&&p.m===from.m)for(const x of p.tree)for(const t of x.b.to||[])
    if(t.c===from.c&&t.lo<=s.hi&&t.hi>=s.lo)out.push([x.lo,x.hi]);
  return out;
}

/* ---------- differences ---------- */
let diffs=[];
function markDiffs(){
  diffs=[];
  for(const g of groups){
    if(g.panes.length<2)continue;
    const lo=Math.max(...g.panes.map(p=>col(p).lo)),hi=Math.min(...g.panes.map(p=>col(p).hi));
    if(lo>hi)continue;
    const cuts=new Set([lo]);
    for(const p of g.panes)each(p.tree,s=>{if(s.lo>lo&&s.lo<=hi)cuts.add(s.lo);if(s.hi+1>lo&&s.hi+1<=hi)cuts.add(s.hi+1)});
    const cs=[...cuts].sort((a,b)=>a-b);let last=null;
    cs.forEach((a,i)=>{
      const b=i+1<cs.length?cs[i+1]-1:hi,at=g.panes.map(p=>deepest(p.tree,a));
      if(at.some(s=>s&&s.mute)){last=null;return}
      if(new Set(at.map(s=>s?sig(s):"-")).size<2){last=null;return}
      at.forEach(s=>{if(s)s.diff=true});
      g.panes.forEach(p=>each(p.tree,s=>{if(s.kids&&s.lo<=a&&s.hi>=a)s.diff=true}));
      const names=at.map(s=>s?nameOf(s)+(s.pick?" ("+s.pick.text.toLowerCase()+")":""):"Not used"),k=names.join("\n");
      if(last&&last.k===k)last.hi=b;else diffs.push(last={lo:a,hi:b,names,k,g});
    });
  }
}

/* ---------- actions ---------- */
function toggle(g,s){
  const id=g.key+"|"+s.lo+"-"+s.hi,was=isOpen(g,s);
  S.open.delete(id);S.open.delete("!"+id);
  g.H=g.H||600;if(isOpen(g,s)===was)S.open.add(was?"!"+id:id);
  anim=true;render();
}
function select(p,s,d){S.sel={p:S.panes.indexOf(p),lo:s.lo,hi:s.hi,d};render()}
function zoom(g,lo,hi,replace){
  const v=S.view[g.key]=S.view[g.key]||[],cur=range(g);
  lo=Math.max(g.lo,lo);hi=Math.min(g.hi,hi);if(lo>hi||(cur[0]===lo&&cur[1]===hi))return;
  if(lo===g.lo&&hi===g.hi)v.length=0;
  else if(replace&&v.length)v[v.length-1]=[lo,hi];
  else{while(v.length&&!(v[v.length-1][0]<=lo&&v[v.length-1][1]>=hi))v.pop();
    v.push([lo,hi])}
  anim=!replace;render();$("stage").scrollTop=0;
}
function bindBody(p){
  const b=p.body;
  b.addEventListener("click",ev=>{const e=ev.target.closest(".b");if(e&&e.seg){select(p,e.seg.s,e.seg.d)}});
  b.addEventListener("dblclick",ev=>{const e=ev.target.closest(".b");
    if(e&&e.seg&&!ev.target.closest(".more"))zoom(p.g,e.seg.s.lo,e.seg.s.hi)});
  b.addEventListener("wheel",ev=>{
    if(!(ev.ctrlKey||ev.metaKey))return;ev.preventDefault();
    const g=p.g,[lo,hi]=range(g),a=g.addr(ev.clientY-b.getBoundingClientRect().top);
    const f=ev.deltaY<0?.8:1.25,span=hi-lo+1,n=Math.max(4,Math.round(span*f)),t=(a-lo)/span;
    if(n>=g.hi-g.lo+1){if(S.view[g.key]){S.view[g.key].length=0;render()}return}
    let x=Math.round(a-t*n);x=Math.min(Math.max(g.lo,x),g.hi-n+1);
    if(n!==span)zoom(g,x,x+n-1,true);
  },{passive:false});
  b.addEventListener("mousemove",ev=>{
    const g=p.g,y=ev.clientY-b.getBoundingClientRect().top;
    if(y<0||y>g.total)return;
    const a=g.addr(y),many=g.panes.length>1;
    for(const q of S.panes){
      if(q.g!==g){if(q.hair)q.hair.remove();continue}
      if(!q.hair){q.hair=el("div","hair");q.hair.append(el("b","mono"))}
      if(q.hair.parentNode!==q.body)q.body.append(q.hair);
      q.hair.style.top=y+"px";q.hair.firstChild.textContent=q===p||many?fmt(a,col(q)):"";
      q.hair.firstChild.style.top=y>g.total-17?"-16px":"1px";
    }
  });
  b.addEventListener("mouseleave",()=>S.panes.forEach(q=>q.hair&&q.hair.remove()));
}
function show(m,cs,keep){
  S.m=m;const same=new Map(S.panes.map(p=>[p.m+":"+p.c,p]));
  S.panes=cs.map(c=>keep&&same.get(m+":"+c)||{m,c,sw:{}});
  S.sel=null;if(!keep){S.view={};S.open.clear()}render();
}
const roots=m=>MAPS[m].cols.map((c,i)=>c.role==="root"?i:-1).filter(i=>i>=0);
/* bring any block of any column into view, setting switches on the way */
function reveal(m,ci,lo,hi){
  const cols=MAPS[m].cols,sw={};let c=ci,box=[lo,hi],sect=null,hop=0;
  while(cols[c].role!=="root"&&hop++<12){
    const d=cols[c],t=d.targets[0];if(!t)break;
    if(t.lo==null){lo+=t.off;hi+=t.off;box=[lo,hi];c=t.c;continue}
    if(d.role==="option")sw[d.sw]=d.id;
    if(d.role==="bank"){const i=d.entries.findIndex(e=>e.lo<=lo&&e.hi>=lo);
      if(i>=0)sw[d.sw]=d.id+":"+i;lo=t.lo;hi=t.hi}
    if(d.role==="fields"){lo=t.lo;hi=t.hi}
    if(d.role==="inside"&&!sect)sect=[t.lo,t.hi];
    c=t.c;
  }
  let p=S.panes.find(p=>p.m===m&&p.c===c);
  if(!p){S.m=m;p={m,c,sw:{}};if(S.panes.length>1&&S.panes.some(q=>q.m===m))S.panes.push(p);
    else{S.panes=[p];S.view={}}}
  Object.assign(p.sw,sw);S.sel=null;render();
  const g=p.g;S.view[g.key]=sect?[sect]:[];
  compose(p);const s=deepest(p.tree,lo);let d=0;each(p.tree,(x,k)=>{if(x===s)d=k});
  if(s)S.sel={p:S.panes.indexOf(p),lo:s.lo,hi:s.hi,d};
  render();const e=p.body.querySelector(".sel");if(e)e.scrollIntoView({block:"nearest"});
}

/* ---------- bars ---------- */
function drawBar(){
  $("map").value=S.m;
  $("fit").ariaPressed=S.mode==="fit";$("scale").ariaPressed=S.mode==="scale";
  $("link").ariaPressed=S.link;$("diff").ariaPressed=S.diff;
  const many=S.panes.length>1,canDiff=groups.some(g=>g.panes.length>1);
  $("link").hidden=!many;$("diff").hidden=!many;$("diff").disabled=!canDiff;
  $("diff").title=canDiff?"Mark every place where the columns are not the same":"The columns shown have different address spaces";
  const box=$("cols");box.textContent="";
  roots(S.m).forEach(i=>{
    const on=S.panes.filter(p=>p.m===S.m&&p.c===i),b=el("button","",paneName({m:S.m,c:i}));
    b.ariaPressed=on.length>0;b.title=b.textContent;
    b.onclick=()=>{if(on.length){if(S.panes.length>on.length)S.panes=S.panes.filter(p=>!on.includes(p))}
      else{const at=S.panes.findIndex(p=>p.m===S.m&&p.c>i);S.panes.splice(at<0?S.panes.length:at,0,{m:S.m,c:i,sw:{}})}
      S.sel=null;render()};
    box.append(b)});
  const add=$("add");add.textContent="";add.append(new Option("Add a column…",""));
  const rest=MAPS[S.m].cols.map((c,i)=>[c,i]).filter(([c])=>c.role!=="root"&&c.role!=="legend");
  if(rest.length){const o=el("optgroup");o.label="Sections and banks of this map";
    for(const[c,i]of rest)o.append(new Option((c.sw&&c.role==="option"?c.sw+" = ":c.role==="bank"?c.sw+": ":"")+c.name,S.m+":"+i));add.append(o)}
  MAPS.forEach((m,k)=>{if(k===S.m)return;const o=el("optgroup");o.label=m.title;
    for(const i of roots(k))o.append(new Option(paneName({m:k,c:i}),k+":"+i));add.append(o)});
  const cr=$("crumbs");cr.textContent="";
  const g=S.sel&&S.panes[S.sel.p]?S.panes[S.sel.p].g:groups.find(g=>(S.view[g.key]||[]).length)||groups[0];
  const c=col(g.panes[0]),v=S.view[g.key]||[];
  if(v.length){
    cr.append(el("span","lab","Zoomed to"));
    [[g.lo,g.hi],...v].forEach(([lo,hi],i,a)=>{
      if(i)cr.append(el("span","soft","›"));
      const b=el("button","mono",i?rng(lo,hi,c):"All");if(i===a.length-1)b.ariaPressed=true;
      b.onclick=()=>{v.length=i;anim=true;render()};cr.append(b)});
  }
}

/* ---------- the information panel ---------- */
function rich(node,text){
  for(const part of String(text).split(/(https?:\/\/[^\s)]+)/)){
    if(/^https?:/.test(part)){const a=el("a","",part);a.href=part;a.target="_blank";a.rel="noopener";node.append(a)}
    else node.append(part)}
  return node;
}
function describe(box,text){
  if(!text)return;
  const lines=String(text).split("\n"),src=lines.filter(l=>/^[\w.+-]+\.(cpp|h|ipp):\d+  /.test(l));
  const rest=lines.filter(l=>!src.includes(l)).join("\n").trim();
  if(rest)box.append(rich(el("p"),rest));
  if(src.length){box.append(el("h3","","In the MAME source"));for(const l of src)box.append(el("div","src mono",l))}
}
function rows(box,title,list){
  if(!list.length)return;box.append(el("h3","",title));const t=el("table");
  for(const x of list){const r=el("tr",(x.go?"go":"")+(x.on?" on":""));r.append(el("td","mono",x.a),el("td","",x.b));
    if(x.go){r.tabIndex=0;r.onclick=x.go;r.onkeydown=e=>{if(e.key==="Enter")x.go()}}t.append(r)}
  box.append(t);
}
function drawInfo(){
  const box=$("info"),s=selected();box.textContent="";
  if(!s){overview(box);return}
  const p=S.panes[S.sel.p],m=MAPS[p.m],c=col(p),b=s.b,g=p.g;
  box.append(el("h2","",nameOf(s)));
  const w=el("div","where mono",rng(s.lo,s.hi,c));box.append(w);
  box.append(el("div","soft",bytes(s.hi-s.lo+1,c)+(S.panes.length>1?", in "+paneName(p):"")));
  const act=el("div","act"),btn=(t,f)=>{const x=el("button","",t);x.onclick=f;act.append(x)};
  const[vl,vh]=range(g);
  if(!(vl===s.lo&&vh===s.hi))btn(g.panes.length>1?"Zoom all to this":"Zoom to this",()=>zoom(g,s.lo,s.hi));
  if((S.view[g.key]||[]).length)btn("Zoom out",()=>{S.view[g.key].pop();anim=true;render()});
  if(s.kids)btn(isOpen(g,s)?"Close in place":"Open in place",()=>toggle(g,s));
  if(b.cells&&!s.gap){const heads=m.cols[s.c].heads||[],t=el("table");
    b.cells.forEach((x,i)=>{const r=el("tr");r.append(el("th","",heads[i]||""),el("td","",x||"Nothing"));t.append(r)});box.append(t)}
  box.append(act);
  if(!s.gap)describe(box,b.desc);
  for(const n of[b.note,...(b.marks||[])])if(n&&!s.gap)box.append(rich(el("p"),n));
  if(s.gap)box.append(el("p","soft",s.mute?"The source for this column does not say what is here.":"Nothing is mapped at these addresses."));
  if(s.via)box.append(el("p","",`Here because ${s.via} is set to ${(p.switches.find(x=>x.name===s.via)?.choices.find(o=>o.v===p.sw[s.via])||{}).text}.`));
  if(s.sect!=null&&m.cols[s.sect].desc)describe(box,m.cols[s.sect].desc);
  // switches that act on these addresses
  for(const f of p.switches)if(f.lo<=s.hi&&f.hi>=s.lo){
    const d=f.choices[0]&&m.cols[f.choices[0].c];if(d&&d.desc)describe(box,d.desc);
    rows(box,f.kind==="bank"?"Choose what "+f.name+" shows here":"Choose a setting of "+f.name,f.choices.map(o=>{
      const q=m.cols[o.c];
      return{a:o.text,b:o.e?q.name+" "+rng(o.e.lo,o.e.hi,q):[...new Set(q.blocks.map(x=>nameOf({b:x})))].join(", "),
        on:p.sw[f.name]===o.v,go:()=>setSwitch(p,f.name,p.sw[f.name]===o.v?"":o.v)}}))}
  if(s.kids)rows(box,"Inside",[...s.kids].reverse().filter(k=>!k.gap).map(k=>({a:rng(k.lo,k.hi,c),b:nameOf(k),
    go:()=>{let d=S.sel.d+1;if(!isOpen(g,s))S.open.add(g.key+"|"+s.lo+"-"+s.hi),S.open.delete("!"+g.key+"|"+s.lo+"-"+s.hi);
      S.sel={p:S.sel.p,lo:k.lo,hi:k.hi,d};anim=true;render();scrollSel()}})));
  // bit fields and other sections with their own numbering
  m.cols.forEach(d=>{if(d.role==="fields"&&d.targets.some(t=>t.c===s.c&&t.lo<=s.hi&&t.hi>=s.lo)){
    box.append(el("h3","",d.name));if(d.desc)describe(box,d.desc);const t=el("table");
    if(d.heads){const r=el("tr");r.append(el("th","",""),...d.heads.map(h=>el("th","",h)));t.append(r)}
    for(const x of[...d.blocks].sort((a,b)=>b.lo-a.lo)){const r=el("tr");r.append(el("td","mono",rng(x.lo,x.hi,d)));
      if(x.cells)for(const y of x.cells)r.append(el("td","",y||"—"));
      else{const q=el("td","",x.label);q.colSpan=(d.heads||[0]).length;r.append(q)}t.append(r)}
    box.append(t)}});
  rows(box,"Leads to",(b.to||[]).map(t=>({a:rng(t.lo,t.hi,m.cols[t.c]),b:m.cols[t.c].name,
    go:()=>{let q=S.panes.find(q=>q.m===p.m&&q.c===t.c);
      if(!q){q={m:p.m,c:t.c,sw:{}};S.panes.splice(S.sel.p+1,0,q)}
      compose(q);const x=deepest(q.tree,t.lo);S.sel=null;render();if(x){let d=0;each(q.tree,(y,k)=>{if(y.lo===x.lo&&y.hi===x.hi)d=k});
        S.sel={p:S.panes.indexOf(q),lo:x.lo,hi:x.hi,d};render();scrollSel()}}})));
  const others=g.panes.filter(q=>q!==p);
  rows(box,"The same addresses elsewhere",others.map(q=>{
    const names=[];each(q.tree,x=>{if(!x.kids&&x.lo<=s.hi&&x.hi>=s.lo){const n=nameOf(x)+(x.pick?" ("+x.pick.text.toLowerCase()+")":"");if(!names.includes(n))names.push(n)}});
    return{a:paneName(q),b:names.length>6?names.slice(0,6).join(", ")+` and ${names.length-6} more`:names.join(", ")||"Outside this column"}}));
}
function overview(box){
  const m=MAPS[S.m];box.append(el("h2","",m.title));describe(box,m.desc);
  for(const p of S.panes){const c=col(p);if(!c.desc)continue;
    box.append(el("h3","",paneName(p)));describe(box,c.desc)}
  if(diffs.length&&S.diff){
    const list=diffs.slice(0,60).map(d=>({a:rng(d.lo,d.hi,col(d.g.panes[0])),b:d.names.join(" vs "),
      go:()=>{const p=d.g.panes[0],s=deepest(p.tree,d.lo);let k=0;each(p.tree,(x,i)=>{if(x===s)k=i});
        select(p,s,k);scrollSel()}}));
    rows(box,diffs.length+" difference"+(diffs.length>1?"s":""),list);
    if(diffs.length>60)box.append(el("p","soft","The first 60 are listed."));
  }else if(S.diff&&S.panes.length>1&&groups.some(g=>g.panes.length>1))box.append(el("p","","These columns show the same thing everywhere."));
  const t=el("p","soft");
  t.textContent="Click a block to read about it. Double-click to zoom in.\n+ opens a block in place. "+
    (S.panes.some(p=>p.switches.length)?"The menus above a column set its banks and switches.":"")+
    "\nArrow keys move, Enter zooms in, Esc goes back, / finds. Ctrl and the wheel zoom freely.";
  box.append(t);
  if(m.sources.length){box.append(el("h3","","Sources"));for(const s of m.sources)box.append(rich(el("p"),s))}
}
function scrollSel(){const e=document.querySelector(".b.sel");if(e)e.scrollIntoView({block:"nearest"})}

/* ---------- finding ---------- */
let hits=[],hot=0;
function find(q){
  q=q.trim();hits=[];hot=0;if(!q){$("hits").hidden=true;return}
  const m=q.match(/^(?:\$|0x)?([0-9a-f]{1,8})h?$/i);
  if(m){const a=parseInt(m[1],16);
    S.panes.forEach(p=>{const c=col(p);if(c.base!==10&&a>=c.lo&&a<=c.hi){const s=deepest(p.tree,a);
      if(s)hits.push({t:fmt(a,c)+"  "+nameOf(s),u:"Address in "+paneName(p),go:()=>{let d=0;each(p.tree,(x,i)=>{if(x===s)d=i});
        let top=p.tree.find(x=>x.lo<=a&&x.hi>=a);S.sel={p:S.panes.indexOf(p),lo:s.lo,hi:s.hi,d};
        S.view[p.g.key]=[];if(d>0&&top)S.open.add(p.g.key+"|"+top.lo+"-"+top.hi);
        each(p.tree,(x,i)=>{if(x.kids&&x.lo<=a&&x.hi>=a){S.open.add(p.g.key+"|"+x.lo+"-"+x.hi);S.open.delete("!"+p.g.key+"|"+x.lo+"-"+x.hi)}});
        render();scrollSel()}})}})}
  const w=q.toLowerCase().split(/\s+/),order=[S.m,...MAPS.keys()].filter((x,i,a)=>a.indexOf(x)===i);
  outer:for(const k of order)for(const[ci,c]of MAPS[k].cols.entries()){
    if(c.role==="legend")continue;
    for(const b of c.blocks){
      const t=[b.label,...(b.cells||[]),b.note,b.desc].filter(Boolean).join(" ").toLowerCase();
      if(w.every(x=>t.includes(x))){hits.push({t:rng(b.lo,b.hi,c)+"  "+nameOf({b}),
        u:MAPS[k].title+", "+(c.sw?c.sw+" ":"")+c.name,go:()=>reveal(k,ci,b.lo,b.hi)});if(hits.length>=60)break outer}}}
  const box=$("hits");box.hidden=false;box.textContent="";
  if(!hits.length)box.append(el("p","","Nothing found in any map"));
  hits.forEach((h,i)=>{const b=el("button",i?"":"on");b.append(el("span","mono",h.t),el("small","",h.u));
    b.onmousedown=e=>{e.preventDefault();pick(i)};box.append(b)});
}
function pick(i){const h=hits[i];if(!h)return;$("hits").hidden=true;$("q").blur();h.go()}

/* ---------- state in the address bar ---------- */
function save(){
  const g=S.panes.map(p=>[MAPS[p.m].id,MAPS[p.m].cols[p.c].id,p.sw]);
  const o={p:g,mode:S.mode,flip:S.flip,link:S.link,diff:S.diff,v:S.view};
  try{history.replaceState(null,"","#"+encodeURIComponent(JSON.stringify(o)))}catch(e){}
}
function restore(){
  try{
    const o=JSON.parse(decodeURIComponent(location.hash.slice(1)));
    const ps=o.p.map(([m,c,sw])=>{const k=MAPS.findIndex(x=>x.id===m);if(k<0)return null;
      const i=MAPS[k].cols.findIndex(x=>x.id===c);return i<0?null:{m:k,c:i,sw:sw||{}}}).filter(Boolean);
    if(!ps.length)return false;
    S.panes=ps;S.m=ps[0].m;S.mode=o.mode==="scale"?"scale":"fit";S.flip=!!o.flip;S.link=o.link!==false;S.diff=!!o.diff;
    for(const[k,v]of Object.entries(o.v||{}))if(Array.isArray(v))S.view[k]=v.filter(r=>r.length===2&&r[0]<=r[1]);
    return true;
  }catch(e){return false}
}

/* ---------- wiring ---------- */
(function(){
  const sel=$("map"),by=new Map();
  MAPS.forEach((m,i)=>{if(!by.has(m.machine))by.set(m.machine,[]);by.get(m.machine).push([m,i])});
  for(const[name,list]of by){
    if(list.length===1){sel.append(new Option(list[0][0].title,list[0][1]));continue}
    const o=el("optgroup");o.label=name;for(const[m,i]of list)o.append(new Option(m.title,i));sel.append(o)}
  sel.onchange=()=>show(+sel.value,[roots(+sel.value)[0]]);
  $("add").onchange=e=>{const v=e.target.value;if(!v)return;const[m,c]=v.split(":").map(Number);
    S.panes.push({m,c,sw:{}});render();$("stage").scrollLeft=1e6};
  $("fit").onclick=()=>{S.mode="fit";anim=true;render()};
  $("scale").onclick=()=>{S.mode="scale";anim=true;render()};
  $("flip").onclick=()=>{S.flip=!S.flip;anim=true;render()};
  $("link").onclick=()=>{S.link=!S.link;S.view={};render()};
  $("diff").onclick=()=>{S.diff=!S.diff;if(S.diff)S.sel=null;render()};
  const dark=on=>{document.documentElement.classList.toggle("dark",on);$("theme").textContent=on?"Light":"Dark"};
  let want=matchMedia("(prefers-color-scheme: dark)").matches;
  try{const t=localStorage.getItem("memmap-theme");if(t)want=t==="dark"}catch(e){}
  dark(want);
  $("theme").onclick=()=>{const on=!document.documentElement.classList.contains("dark");dark(on);
    try{localStorage.setItem("memmap-theme",on?"dark":"light")}catch(e){}};
  const q=$("q");q.oninput=()=>find(q.value);q.onfocus=()=>{if(q.value)find(q.value)};
  q.onblur=()=>{$("hits").hidden=true};
  q.onkeydown=e=>{const n=hits.length;
    if(e.key==="Enter")pick(hot);else if(e.key==="Escape"){q.value="";q.blur()}
    else if((e.key==="ArrowDown"||e.key==="ArrowUp")&&n){e.preventDefault();hot=(hot+(e.key==="ArrowDown"?1:n-1))%n;
      [...$("hits").children].forEach((b,i)=>{b.classList.toggle("on",i===hot);if(i===hot)b.scrollIntoView({block:"nearest"})})}
    e.stopPropagation()};
  document.addEventListener("keydown",e=>{
    if(/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)||e.ctrlKey||e.metaKey||e.altKey)return;
    if(e.key==="/"){e.preventDefault();q.focus();q.select();return}
    if(e.key==="Escape"){
      const g=S.sel?S.panes[S.sel.p].g:groups.find(g=>(S.view[g.key]||[]).length);
      if(g&&(S.view[g.key]||[]).length){S.view[g.key].pop();anim=true;render()}else if(S.sel){S.sel=null;render()}return}
    const s=selected();
    if(e.key==="Enter"&&s&&!e.target.closest("button,tr")){zoom(S.panes[S.sel.p].g,s.lo,s.hi);return}
    if(/^Arrow/.test(e.key)){
      e.preventDefault();let i=S.sel?S.sel.p:0;
      if(!s){const g=S.panes[0].g,x=g.items[0].filter(x=>!x.open),y=x[S.flip?0:x.length-1];if(y)select(S.panes[0],y.s,y.d);scrollSel();return}
      if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
        i=(i+(e.key==="ArrowRight"?1:S.panes.length-1))%S.panes.length;const p=S.panes[i],a=p.g===S.panes[S.sel.p].g?s.lo:col(p).lo;
        const x=p.g.items[p.g.panes.indexOf(p)].filter(x=>!x.open).find(x=>x.lo<=a&&x.hi>=a);if(x)select(p,x.s,x.d)}
      else{const p=S.panes[i],x=p.g.items[p.g.panes.indexOf(p)].filter(x=>!x.open);
        let k=x.findIndex(y=>y.s.lo===s.lo&&y.d===S.sel.d);if(k<0)k=x.findIndex(y=>y.lo>=s.lo);
        k+=(e.key==="ArrowUp")!==S.flip?1:-1;if(x[k])select(p,x[k].s,x[k].d)}
      scrollSel()}
  });
  let t;addEventListener("resize",()=>{clearTimeout(t);t=setTimeout(render,120)});
  if(restore())render();else show(0,[roots(0)[0]]);
})();
</script>
</body>
</html>
'''


def page(maps, title):
    data = json.dumps(maps, ensure_ascii=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace("\u2028", "\\u2028")
    title = title.replace("&", "&amp;").replace("<", "&lt;")
    return PAGE.replace("@TITLE@", title, 1).replace("@DATA@", data, 1)


def expand(names):
    """Expand wildcards here, because Windows shells do not."""
    out = []
    for n in names:
        out += (sorted(glob.glob(n)) or [n]) if glob.has_magic(n) \
            and not Path(n).exists() else [n]
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Build an interactive HTML viewer from map files.")
    ap.add_argument("files", nargs="+", help="YAML or JSON map files")
    ap.add_argument("-o", "--output", help="HTML file to write (default: the "
                    "first input's name)")
    ap.add_argument("-t", "--title", help="title of the page")
    a = ap.parse_args()
    files = expand(a.files)
    out = Path(a.output) if a.output else Path(Path(files[0]).stem + ".html")
    try:
        maps = collect(files)
        title = a.title or (maps[0]["machine"] + " Memory Map"
                            if len({m["machine"] for m in maps}) == 1
                            else "Memory Maps")
        out.write_text(page(maps, title), encoding="utf-8")
    except (MapError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{out}: {len(maps)} maps, {out.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
