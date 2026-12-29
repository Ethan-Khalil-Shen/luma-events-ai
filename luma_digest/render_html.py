"""Self-contained local HTML page (no network, no external files; opens from Finder).

Read-only: no sign-up or personal-data fields. 想去 / 不感兴趣 marks stay in this browser
(localStorage); 「复制我的反馈」 produces the same text as the Kimi card page, which
`python3 -m luma_digest feedback` reads back.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from .config import recorded_region
from .view import page_view

# __TITLE__, __REGION__, __TRANSIT__ and __DATA__ are filled in by render().
PAGE = r"""<!DOCTYPE html>
<html lang="zh-Hans">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>__TITLE__</title>
<style>
:root{--bg:#f7f7f5;--card:#fff;--text:#1d1d1f;--muted:#6e6e73;--faint:#9a9aa0;--line:#e3e3e0;--accent:#2f5bd3;--ok:#1f8a4c;--warn:#b26b00;--bad:#c0392b;--chip:#f0f0ee}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--card:#1f1f22;--text:#ececef;--muted:#a1a1a8;--faint:#77777e;--line:#333338;--accent:#7ea2ff;--ok:#4cc38a;--warn:#f0a840;--bad:#ff6b5e;--chip:#2a2a2e}}
:root{--cash:#8a5300;--cashbg:#fff0c2}
@media (prefers-color-scheme:dark){:root{--cash:#ffcf5a;--cashbg:#3b3011}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB",sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 18px 96px}
h1{font-size:24px;margin:0 0 4px}
h2{font-size:19px;margin:0}
.sub{color:var(--muted);font-size:13px}
.metrics{display:flex;flex-wrap:wrap;gap:10px;margin:14px 0}
.metric{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 14px;min-width:110px}
.metric b{display:block;font-size:22px}
.metric span{color:var(--muted);font-size:12px}
.note{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:8px;padding:10px 14px;margin:10px 0;font-size:13.5px}
.note.warn{border-left-color:var(--warn)}
details.sec{margin:22px 0}
details.sec>summary{cursor:pointer;list-style:none;display:flex;align-items:baseline;gap:10px;padding:6px 0;border-bottom:1px solid var(--line)}
details.sec>summary::-webkit-details-marker{display:none}
details.sec>summary::before{content:"▸";color:var(--faint)}
details.sec[open]>summary::before{content:"▾"}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px;margin-top:12px}
.grid.big{grid-template-columns:repeat(auto-fill,minmax(420px,1fr))}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px;min-width:0}
.card.pick{border-color:var(--accent)}
.row{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center}
.when{color:var(--muted);font-size:13px}
.stars{font-size:13px;letter-spacing:1px}
.title{font-size:16.5px;font-weight:600;color:var(--text);text-decoration:none}
.title:hover{text-decoration:underline}
.en{color:var(--faint);font-size:12.5px;margin-top:2px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{background:var(--chip);border-radius:999px;padding:1px 9px;font-size:12px;color:var(--muted)}
.chip.acc{color:var(--accent);font-weight:600}
.chip.ok{color:var(--ok);font-weight:600}.chip.warn{color:var(--warn);font-weight:600}.chip.bad{color:var(--bad);font-weight:600}
.chip.cash{background:var(--cashbg);color:var(--cash);font-weight:700;font-size:12.5px;padding:1px 10px}
.facts>.k.cash,.facts>.v.cash{color:var(--cash);font-weight:600}
.facts>.v.cash{background:var(--cashbg);border-radius:6px;padding:2px 8px}
.tbl tr.cash td{color:var(--cash);font-weight:600}
.metric.cash{background:var(--cashbg)}
.metric.cash b,.metric.cash span{color:var(--cash)}
.small{color:var(--faint);font-size:12.5px}
.facts{font-size:13.5px;display:grid;grid-template-columns:auto minmax(0,1fr);gap:5px 10px;align-items:start}
.facts>.k{white-space:nowrap}
.facts>.v.muted{color:var(--muted)}
.k{color:var(--faint)}
.vlist{margin:0;padding-left:16px}
.vlist li{margin:1px 0}
.tbl{border-collapse:collapse;width:100%;font-size:13px}
.tbl th{text-align:left;color:var(--faint);font-weight:500;padding:0 8px 3px 0;border-bottom:1px solid var(--line)}
.tbl td{padding:4px 8px 4px 0;border-bottom:1px solid var(--line);vertical-align:top}
.tbl tr:last-child td{border-bottom:none}
.tbl.guests td.c0{width:40%}
.tbl.agenda td.c0{width:7.5em;white-space:nowrap;color:var(--muted);font-variant-numeric:tabular-nums}
.tbl.kv td.c0{width:7.5em;color:var(--faint)}
.para{margin:0 0 6px}
.btns{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
button{font:inherit;font-size:13px;border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:8px;padding:4px 10px;cursor:pointer}
button.on{background:var(--accent);border-color:var(--accent);color:#fff}
button.link{border:none;background:none;color:var(--accent);padding:4px 2px}
.detail{border-top:1px dashed var(--line);padding-top:8px;display:grid;gap:8px;font-size:13.5px}
.ph{font-weight:600;font-size:13px}
ul{margin:4px 0 0;padding-left:18px}
.filters{display:flex;flex-wrap:wrap;gap:10px;align-items:end;margin:12px 0}
.filters label{display:flex;flex-direction:column;font-size:12px;color:var(--muted);gap:2px}
select{font:inherit;font-size:13px;padding:3px 6px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--text)}
.day{margin-top:18px}
.day h3{font-size:15px;margin:0;display:flex;gap:10px;align-items:baseline}
.bar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);padding:10px 18px;display:flex;gap:10px;justify-content:center;flex-wrap:wrap;align-items:center;z-index:5}
textarea{width:100%;min-height:160px;font:12.5px/1.5 ui-monospace,Menlo,monospace;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--text);padding:8px}
.lowlist li{margin-bottom:4px}
a{color:var(--accent)}
</style>
</head>
<body>
<main id="app"></main>
<div class="bar" id="bar"></div>
<script type="application/json" id="data">__DATA__</script>
<script>
"use strict";
const D = JSON.parse(document.getElementById("data").textContent);
const EVENTS = D.page.EVENTS, PICKS = D.page.PICKS, MORE = D.page.MORE, M = D.meta;
const FORMS = ["讲座/分享","圆桌","Demo 展示","社交酒会","社交聚会","晚宴","工作坊","黑客松/比赛","线上"];
const STATES = ["免费直接报","免费需审核","收费","需解锁码","已满可候补","已满"];
const byU = {}; EVENTS.forEach(e => byU[e.u] = e);
const KEY = "luma-digest-marks-v1";
let marks = {}; try { marks = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { marks = {}; }
const selected = {}; const opened = {};
const SEC = {picks: true, committed: true, more: false, all: false, low: false};
function sec(key, title, sub){
  return h("details", {class: "sec", id: "sec-" + key, open: SEC[key], ontoggle: ev => { SEC[key] = ev.target.open; }},
    h("summary", {}, h("h2", {}, title), sub ? h("span", {class: "sub"}, sub) : null));
}
function save(){ try { localStorage.setItem(KEY, JSON.stringify(marks)); } catch (e) {} }
function h(tag, attrs, ...kids){
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v; else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of kids.flat()) { if (c === null || c === undefined || c === false) continue; el.append(c instanceof Node ? c : document.createTextNode(String(c))); }
  return el;
}
function stars(n){ return "★".repeat(n) + "☆".repeat(5 - n); }
function dayLabel(iso){ return Number(iso.slice(5,7)) + "月" + Number(iso.slice(8,10)) + "日"; }
function whenText(e){ return dayLabel(e.d) + " " + e.w + "  " + e.s + "–" + (e.nx ? "次日 " : "") + e.e; }
function link(u){ return "https://luma.com/" + encodeURIComponent(u); }
function stateBadge(s){ return s === "免费直接报" ? "免费直报" : s === "免费需审核" ? "需审核" : s; }
function stateClass(s){ return s === "免费直接报" ? "ok" : (s === "免费需审核" || s === "需解锁码") ? "acc" : s === "已满可候补" ? "warn" : s === "已满" ? "bad" : ""; }
function copyEvents(list){ return list.map(e => e.z + "（" + e.n + "）\n" + whenText(e) + "\n" + link(e.u)).join("\n\n"); }
function feedbackText(){
  const want = EVENTS.filter(e => marks[e.u] === "want"), no = EVENTS.filter(e => marks[e.u] === "no");
  return ["想去（" + want.length + "）", want.length ? copyEvents(want) : "（还没有）", "", "不感兴趣（" + no.length + "）", no.length ? copyEvents(no) : "（还没有）"].join("\n");
}
function vlist(items){  // parallel items: one per line, top to bottom
  items = (items || []).filter(x => x !== null && x !== undefined && x !== "");
  if (!items.length) return h("span", {}, "未注明");
  if (items.length === 1) return h("span", {}, items[0]);
  return h("ul", {class: "vlist"}, items.map(t => h("li", {}, t)));
}
function table(cls, heads, rows, rowCls){
  return h("table", {class: "tbl " + cls},
    heads ? h("thead", {}, h("tr", {}, heads.map(x => h("th", {}, x)))) : null,
    h("tbody", {}, rows.map(r => h("tr", {class: rowCls ? rowCls(r) : ""}, r.map((c, i) => h("td", {class: i === 0 ? "c0" : ""}, Array.isArray(c) ? vlist(c) : c))))));
}
function kv(label, value, cls){ return [h("div", {class: "k " + (cls || "")}, label), h("div", {class: "v " + (cls || "")}, value)]; }
function prizeOf(e){ return (M.view[e.u] || {}).prize || {}; }
function block(title, content){ return h("div", {}, h("div", {class: "ph"}, title), content); }
function paras(text){ return String(text || "未注明").split(/\n+/).filter(p => p.trim()).map(p => h("p", {class: "para"}, p)); }
function collapse(u, id){
  opened[u] = false; render();
  const el = document.getElementById(id);  // keep the card in view after the details close
  if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({block: "start"});
}
function card(e, opt){
  opt = opt || {};
  const V = M.view[e.u] || {};
  const mk = marks[e.u] || "";
  const id = "c-" + (opt.key || "x") + "-" + e.u;
  const box = h("div", {class: "card" + (opt.pick ? " pick" : ""), id: id});
  box.append(h("div", {class: "row"},
    h("label", {class: "when"}, h("input", {type: "checkbox", checked: !!selected[e.u], onchange: () => { selected[e.u] = !selected[e.u]; renderBar(); }, "aria-label": "选择 " + e.z}), " ", whenText(e),
      e.nw ? h("span", {class: "chip acc", style: "margin-left:6px"}, "新增") : null,
      M.liked.indexOf(e.u) >= 0 ? h("span", {class: "chip ok", style: "margin-left:6px"}, "你标过想去") : null),
    h("span", {class: "stars", title: "匹配度"}, "匹配度 " + stars(e.rs))));
  box.append(h("div", {}, h("a", {class: "title", href: link(e.u), target: "_blank", rel: "noreferrer"}, e.z), h("div", {class: "en"}, e.n)));
  const P = V.prize || {};
  const prizeChip = P.label ? h("span", {class: "chip" + (P.kind === "cash" ? " cash" : "")}, P.label) : null;
  box.append(h("div", {class: "chips"}, prizeChip, e.tg.filter(t => t.indexOf("现金奖") !== 0).map(t => h("span", {class: "chip acc"}, t)), e.f.map(t => h("span", {class: "chip"}, t)),
    h("span", {class: "chip " + stateClass(e.st)}, stateBadge(e.st)),
    e.c && e.f.indexOf("黑客松/比赛") < 0 ? h("span", {class: "chip acc"}, "比赛") : null));
  if (e.sd) box.append(h("div", {class: "small"}, e.sd));
  const guests = V.guests && V.guests.length ? table("guests", ["姓名", "职位"], V.guests) : "未注明";
  box.append(h("div", {class: "facts"},
    P.kind === "cash" ? kv("现金奖", vlist(P.items), "cash") : null,
    V.warn && V.warn.length ? kv("注意", vlist(V.warn), "muted") : null,
    V.notes && V.notes.length ? kv("提示", vlist(V.notes), "muted") : null,
    kv("场地", V.venue || e.v), __TRANSIT__kv("餐饮", vlist(V.food || [e.fd])),
    kv("嘉宾", guests), kv("推荐", vlist(V.why || [e.wy]), "muted")));
  if (opt.alts && opt.alts.length) {
    box.append(h("div", {}, h("div", {class: "ph"}, "同时段备选"), h("ul", {}, opt.alts.map(a => h("li", {},
      h("a", {href: link(a.u), target: "_blank", rel: "noreferrer"}, a.z), h("span", {class: "small"}, "  " + a.s + "–" + a.e + "　" + stateBadge(a.st)),
      h("div", {class: "small"}, a.note))))));
  }
  box.append(h("div", {class: "btns"},
    h("button", {class: mk === "want" ? "on" : "", onclick: () => { marks[e.u] = mk === "want" ? "" : "want"; save(); render(); }}, mk === "want" ? "已标想去" : "想去"),
    h("button", {class: mk === "no" ? "on" : "", onclick: () => { marks[e.u] = mk === "no" ? "" : "no"; save(); render(); }}, mk === "no" ? "已标不感兴趣" : "不感兴趣"),
    h("button", {class: "link", onclick: () => { opened[e.u] = !opened[e.u]; render(); }}, opened[e.u] ? "收起详情" : "展开详情")));
  if (opened[e.u]) {
    const d = h("div", {class: "detail"});
    d.append(block("详细介绍", paras(e.ji)));
    d.append(block("议程", V.agenda && V.agenda.length ? table("agenda", null, V.agenda) : (V.agenda_note || "未注明")));
    const bg = [];
    if (V.bg && V.bg.length) bg.push(table("guests", ["姓名", "背景"], V.bg));
    if (V.bg_notes && V.bg_notes.length) bg.push(vlist(V.bg_notes));
    d.append(block("嘉宾背景", bg.length ? bg : "未注明"));
    if (V.hosts) d.append(block("主办方与赞助商", table("kv", null, V.hosts)));
    if (V.audience) d.append(block("人数与适合人群", table("kv", null, V.audience)));
    const q = h("div", {}, h("div", {class: "ph"}, "报名问卷（姓名、邮箱为 Luma 默认项，未列出）"));
    if (!e.qa.length) q.append(h("div", {}, "无额外问题" + (e.ph ? "；" + e.ph : "")));
    else {
      const opts = V.qopts || [];
      q.append(h("ul", {class: "vlist"}, e.qa.map((x, i) => h("li", {}, x.z + (x.r ? "（必填）" : "（选填）"),
        h("div", {class: "small"}, "原文：" + x.e),
        opts[i] && opts[i].length ? h("div", {class: "small"}, "选项：", h("ul", {class: "vlist"}, opts[i].map(o => h("li", {}, o)))) : null))));
      if (e.ph) q.append(h("div", {class: "small"}, e.ph));
    }
    d.append(q);
    if (e.c && V.comp && V.comp.length) d.append(block("比赛信息", table("kv", null, V.comp, r => r[0] === "奖金" && P.kind === "cash" ? "cash" : "")));
    d.append(h("div", {class: "btns"}, h("button", {onclick: () => collapse(e.u, id)}, "收起详情")));
    box.append(d);
  }
  return box;
}
const F = {from: "", to: "", form: "", state: "", star: 0, onlyNew: false, prize: "", sort: "time"};
function sel(label, value, options, onchange){
  return h("label", {}, label, h("select", {onchange: ev => onchange(ev.target.value)}, options.map(([v, t]) => h("option", {value: v, selected: String(v) === String(value)}, t))));
}
function render(){
  const app = document.getElementById("app"); app.textContent = "";
  const dates = [...new Set(EVENTS.map(e => e.d))];
  if (!F.from) F.from = dates.find(d => d >= M.today) || dates[0] || "";
  if (!F.to) F.to = dates[dates.length - 1] || "";
  app.append(h("h1", {}, M.title));
  app.append(h("div", {class: "sub"}, "生成于 " + M.generated_at.replace("T", " ").slice(0, 16) + "（__REGION__时间）　·　数据来自 luma.com 公开页面"));
  const nCash = EVENTS.filter(e => prizeOf(e).kind === "cash").length;
  app.append(h("div", {class: "metrics"}, [[EVENTS.length, "AI 活动"], [PICKS.length, "今晚精选"], [MORE.length, "其他值得考虑"], [M.counts.new, "新增"], [M.low.length, "相关度低（另列）"]].map(([v, t]) => h("div", {class: "metric"}, h("b", {}, v), h("span", {}, t))),
    h("div", {class: "metric cash", title: "点一下，在「全部活动」里只看有现金奖的", style: "cursor:pointer", onclick: () => { F.prize = "cash"; SEC.all = true; render(); const s = document.getElementById("sec-all"); if (s) s.scrollIntoView({block: "start"}); }}, h("b", {}, nCash), h("span", {}, "有现金奖"))));
  if (M.warnings.length) app.append(h("div", {class: "note warn"}, h("b", {}, "这次运行的提示："), h("ul", {}, M.warnings.map(w => h("li", {}, w)))));
  const s1 = sec("picks", "今晚精选", "");
  s1.append(h("div", {class: "grid big"}, PICKS.map(p => byU[p.u] ? card(byU[p.u], {pick: true, key: "picks", alts: p.alts}) : null)));
  app.append(s1);
  if (M.committed.length) {
    const sc = sec("committed", "你已标想去", "精选会避开这些时间");
    sc.append(h("ul", {}, M.committed.map(c => h("li", {}, h("a", {href: link(c.slug), target: "_blank", rel: "noreferrer"}, c.title || c.slug), h("span", {class: "small"}, "  " + c.start_iso.replace("T", " ").slice(0, 16))))));
    app.append(sc);
  }
  const s2 = sec("more", "其他值得考虑", MORE.length + " 场，按日期");
  s2.append(h("div", {class: "grid"}, MORE.map(u => byU[u] ? card(byU[u], {key: "more"}) : null)));
  app.append(s2);
  const s3 = sec("all", "全部活动", EVENTS.length + " 场");
  const upd = (k, v) => { F[k] = v; SEC.all = true; render(); };
  s3.append(h("div", {class: "filters"},
    sel("开始日期", F.from, dates.map(d => [d, dayLabel(d)]), v => upd("from", v)),
    sel("结束日期", F.to, dates.map(d => [d, dayLabel(d)]), v => upd("to", v)),
    sel("活动形式", F.form, [["", "全部形式"]].concat(FORMS.map(x => [x, x])), v => upd("form", v)),
    sel("报名状态", F.state, [["", "全部状态"]].concat(STATES.map(x => [x, x])), v => upd("state", v)),
    sel("匹配度", F.star, [[0, "全部"], [5, "仅 5 星"], [4, "4 星及以上"], [3, "3 星及以上"], [2, "2 星及以上"]], v => upd("star", Number(v))),
    sel("新增", F.onlyNew ? "1" : "", [["", "全部活动"], ["1", "仅看新增"]], v => upd("onlyNew", v === "1")),
    sel("奖金", F.prize, [["", "全部"], ["cash", "有现金奖"], ["any", "有奖品（含非现金）"]], v => upd("prize", v)),
    sel("排序", F.sort, [["time", "按开始时间"], ["star", "按匹配度（高→低）"]], v => upd("sort", v)),
    h("button", {onclick: () => { Object.assign(F, {from: "", to: "", form: "", state: "", star: 0, onlyNew: false, prize: "", sort: "time"}); SEC.all = true; render(); }}, "重置筛选")));
  const a = F.from <= F.to ? F.from : F.to, b = F.from <= F.to ? F.to : F.from;
  const prizeOk = e => !F.prize || (F.prize === "cash" ? prizeOf(e).kind === "cash" : !!prizeOf(e).label);
  let rows = EVENTS.filter(e => e.d >= a && e.d <= b && (!F.form || e.f.indexOf(F.form) >= 0) && (!F.state || e.st === F.state) && e.rs >= F.star && (!F.onlyNew || e.nw) && prizeOk(e));
  if (F.sort === "star") rows = rows.slice().sort((x, y) => y.rs - x.rs || x.i - y.i);
  s3.append(h("div", {class: "sub"}, "当前显示 " + rows.length + " 场"));
  if (F.sort === "star") s3.append(h("div", {class: "grid"}, rows.map(e => card(e, {key: "all"}))));
  else {
    const days = {}; rows.forEach(e => (days[e.d] = days[e.d] || []).push(e));
    Object.keys(days).sort().forEach(d => { const g = h("div", {class: "day"}, h("h3", {}, dayLabel(d) + " " + days[d][0].w, h("span", {class: "sub"}, days[d].length + " 场"))); g.append(h("div", {class: "grid"}, days[d].map(e => card(e, {key: "all"})))); s3.append(g); });
  }
  app.append(s3);
  if (M.low.length) {
    const s4 = sec("low", "AI 相关度低的活动", M.low.length + " 场，只在 Luma 的 AI 分类里、内容几乎不提 AI，未做详细整理");
    s4.append(h("ul", {class: "lowlist"}, M.low.map(l => h("li", {}, h("span", {class: "small"}, dayLabel(l.date) + " " + l.weekday + " " + l.start + "　"), h("a", {href: link(l.slug), target: "_blank", rel: "noreferrer"}, l.title_en), h("span", {class: "small"}, "　" + l.state + "　" + (l.ai_evidence || []).join("；"))))));
    app.append(s4);
  }
  const out = h("div", {id: "copybox"}); app.append(out);
  renderBar();
}
function showCopy(text, label){
  const box = document.getElementById("copybox"); box.textContent = "";
  const ta = h("textarea", {readonly: true}); ta.value = text;
  box.append(h("div", {class: "note"}, label), ta);
  const done = () => { box.firstChild.textContent = label + "（已复制到剪贴板）"; };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, () => { ta.select(); });
  else { ta.select(); try { if (document.execCommand("copy")) done(); } catch (e) {} }
  ta.scrollIntoView({behavior: "smooth", block: "center"});
}
function renderBar(){
  const bar = document.getElementById("bar"); bar.textContent = "";
  const nSel = Object.keys(selected).filter(k => selected[k]).length;
  const nWant = EVENTS.filter(e => marks[e.u] === "want").length, nNo = EVENTS.filter(e => marks[e.u] === "no").length;
  bar.append(h("span", {class: "sub"}, "已选 " + nSel + " · 想去 " + nWant + " · 不感兴趣 " + nNo),
    h("button", {onclick: () => { for (const k in selected) delete selected[k]; render(); }}, "清除已选"),
    h("button", {disabled: nSel === 0, onclick: () => showCopy(copyEvents(EVENTS.filter(e => selected[e.u])), "已选活动")}, "复制已选"),
    h("button", {class: "on", disabled: nWant + nNo === 0, onclick: () => showCopy(feedbackText(), "我的反馈：发给助手，或保存成文本后运行 python3 -m luma_digest feedback 文件名")}, "复制我的反馈"));
}
render();
</script>
</body>
</html>
"""


def _safe_json(obj: Any) -> str:
    # "<" only ever appears inside JSON strings, where < is a valid escape; this keeps
    # event text such as "</script>" or "<!--" from ending the data block early.
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return s.replace("<", "\\u003c")


def render(digest: Dict[str, Any], page: Dict[str, Any]) -> str:
    date = digest["generated_at"][:10]
    region, travel = recorded_region(digest)
    title = "%s AI 活动 · 未来两周（%s）" % (region, date)
    meta = {
        "title": title,
        "today": date,
        "generated_at": digest["generated_at"],
        "counts": digest["counts"],
        "warnings": digest["warnings"],
        "low": digest["low_relevance"],
        "committed": digest["committed"],
        "liked": [e["slug"] for e in digest["events"] if e.get("liked")],
        "view": page_view(digest["events"]),  # display pieces: short venue/time, tables, one item per line
    }
    html = PAGE.replace("__TITLE__", title.replace("&", "&amp;").replace("<", "&lt;"))
    html = html.replace("__REGION__", _safe_json(region)[1:-1])  # inside a string of the script
    html = html.replace("__TRANSIT__", 'kv("交通", V.transit || e.tr), ' if travel else "")
    return html.replace("__DATA__", _safe_json({"page": page, "meta": meta}))  # last: event text is not a template
