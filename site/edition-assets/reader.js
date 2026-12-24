(()=>{"use strict";
const key="news-dispatch-theme";const values=new Set(["system","light","dark"]);
function savedTheme(){try{const v=localStorage.getItem(key);return values.has(v)?v:"system"}catch{return"system"}}
function applyTheme(v){if(v==="system")delete document.documentElement.dataset.theme;else document.documentElement.dataset.theme=v;try{localStorage.setItem(key,v)}catch{}}
applyTheme(savedTheme());
document.addEventListener("DOMContentLoaded",()=>{const sel=document.getElementById("theme");if(sel){sel.value=savedTheme();sel.addEventListener("change",()=>applyTheme(sel.value))}
const controls=document.querySelector("[data-controls]");if(!controls)return;
const rows=[...document.querySelectorAll("[data-searchable]")];const buttons=[...controls.querySelectorAll("[data-topic]")];const input=controls.querySelector("input[type=search]");const count=document.querySelector("[data-result-count]");const empty=document.querySelector("[data-empty]");let active="";
function identity(row,i){return row.dataset.event||"archive-"+i}
const total=new Set(rows.map(identity)).size;
function refresh(){const q=(input?.value||"").toLocaleLowerCase("ru").trim();const visible=new Set();
for(const [i,row] of rows.entries()){const ok=(!active||row.dataset.topic===active)&&(!q||row.textContent.toLocaleLowerCase("ru").includes(q));row.hidden=!ok;if(ok)visible.add(identity(row,i))}
for(const section of document.querySelectorAll("[data-section]"))section.hidden=!section.querySelector("[data-searchable]:not([hidden])");
for(const front of document.querySelectorAll("[data-front]"))front.hidden=!front.querySelector("[data-section]:not([hidden])");
if(count)count.textContent="Показано: "+visible.size+" из "+total;if(empty)empty.hidden=visible.size!==0}
for(const button of buttons)button.addEventListener("click",()=>{active=button.dataset.topic||"";for(const b of buttons)b.setAttribute("aria-pressed",String(b===button));refresh()});
if(input)input.addEventListener("input",refresh);controls.hidden=false;refresh()
});
})();
