(()=>{"use strict";
const key="news-dispatch-theme";const values=new Set(["system","light","dark"]);
function savedTheme(){try{const v=localStorage.getItem(key);return values.has(v)?v:"system"}catch{return"system"}}
function applyTheme(v){if(v==="system")delete document.documentElement.dataset.theme;else document.documentElement.dataset.theme=v;try{localStorage.setItem(key,v)}catch{}}
applyTheme(savedTheme());
document.addEventListener("DOMContentLoaded",()=>{const sel=document.getElementById("theme");if(sel){sel.value=savedTheme();sel.addEventListener("change",()=>applyTheme(sel.value))}
for(const track of document.querySelectorAll(".video-track")){
 const actions=track.parentElement.querySelector(".scroll-actions");if(!actions)continue;
 const left=actions.querySelector('[data-scroll="-1"]'),right=actions.querySelector('[data-scroll="1"]');
 function update(){const max=track.scrollWidth-track.clientWidth;actions.hidden=max<2;left.disabled=track.scrollLeft<2;right.disabled=track.scrollLeft>=max-2}
 for(const btn of [left,right])btn.addEventListener("click",()=>{const item=track.querySelector(".video-item:not([hidden])");if(item)track.scrollBy({left:Number(btn.dataset.scroll)*(item.getBoundingClientRect().width+parseFloat(getComputedStyle(track).columnGap)),behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth"})});
 track.addEventListener("scroll",update,{passive:true});new ResizeObserver(update).observe(track);new MutationObserver(update).observe(track,{subtree:true,attributes:true,attributeFilter:["hidden"]});update()
}
// Missing provider image never replaces the link to the original video.
for(const img of document.querySelectorAll('img[src^="https://i.ytimg.com/vi"]')){
 const unavailable=()=>{if(img.hidden)return;img.hidden=true;const note=document.createElement("span");note.className="video-neutral";note.textContent="Миниатюра недоступна · открыть оригинал";img.after(note)};
 img.addEventListener("error",unavailable,{once:true});if(img.complete&&!img.naturalWidth)unavailable();
}
const controls=document.querySelector("[data-controls]");if(!controls)return;
const filters=controls.querySelector(".filters");
if(filters){const wrap=filters.parentElement,left=wrap.querySelector('[data-filter-scroll="-1"]'),right=wrap.querySelector('[data-filter-scroll="1"]');
 function updateFilters(){const max=filters.scrollWidth-filters.clientWidth;left.hidden=right.hidden=max<2;left.disabled=filters.scrollLeft<2;right.disabled=filters.scrollLeft>=max-2}
 for(const btn of [left,right])btn.addEventListener("click",()=>filters.scrollBy({left:Number(btn.dataset.filterScroll)*Math.max(100,filters.clientWidth*.75),behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth"}));
 filters.addEventListener("scroll",updateFilters,{passive:true});new ResizeObserver(updateFilters).observe(filters);updateFilters()
}
const rows=[...document.querySelectorAll("[data-searchable]")];const buttons=[...controls.querySelectorAll("[data-topic]")];const input=controls.querySelector("input[type=search]");const count=document.querySelector("[data-result-count]");const empty=document.querySelector("[data-empty]");const reset=controls.querySelector("[data-reset]");const sections=[...document.querySelectorAll(".section-nav a")];const topicCurrent=controls.querySelector("[data-topic-current]");const kindButtons=[...controls.querySelectorAll("button[data-kind]")];const sourceSelect=controls.querySelector("[data-source-select]");let active="",kind="";
function identity(row,i){return row.dataset.event||"archive-"+i}
const total=new Set(rows.map(identity)).size;
function matchesTopic(row,t){return !t||(row.dataset.topics||row.dataset.topic||"").split("|").includes(t)}
function matchesKind(row,k){return !k||row.dataset.kind===k||(k==="video"&&row.hasAttribute("data-has-video"))}
function updateChips(chips,field,selected,candidates,matches){
 for(const button of chips){const span=button.querySelector(".chip-count");if(!span)continue;
 const value=button.dataset[field]||"",n=new Set(candidates.filter(({row})=>matches(row,value)).map(({id})=>id)).size;
 span.textContent=n;button.disabled=!!value&&value!==selected&&!n}
}
function refresh(){const q=(input?.value||"").toLocaleLowerCase("ru").trim();const visible=new Set();const candidates=[];
for(const [i,row] of rows.entries()){
 const id=identity(row,i);
 const base=(!sourceSelect?.value||row.dataset.source===sourceSelect.value)&&(!q||(row.textContent+" "+[...row.querySelectorAll("time[datetime]")].map(t=>t.dateTime).join(" ")).toLocaleLowerCase("ru").includes(q));
 if(base)candidates.push({row,id});const ok=base&&matchesTopic(row,active)&&matchesKind(row,kind);row.hidden=!ok;if(ok)visible.add(id)
}
updateChips(buttons,"topic",active,candidates.filter(({row})=>matchesKind(row,kind)),matchesTopic);
updateChips(kindButtons,"kind",kind,candidates.filter(({row})=>matchesTopic(row,active)),matchesKind);
for(const section of document.querySelectorAll("[data-section]"))section.hidden=!section.querySelector("[data-searchable]:not([hidden])");
for(const day of document.querySelectorAll("[data-feed-day]"))day.hidden=day.hasAttribute("data-feed-empty")?!!(active||kind||q||sourceSelect?.value):!day.querySelector("[data-searchable]:not([hidden])");
for(const front of document.querySelectorAll("[data-front]"))front.hidden=!front.querySelector("[data-section]:not([hidden])");
for(const link of sections){const target=document.getElementById(link.hash.slice(1));link.hidden=!target||target.hidden}
const shortcuts=document.querySelector(".section-nav");if(shortcuts)shortcuts.hidden=sections.every(link=>link.hidden);
if(topicCurrent)topicCurrent.textContent=active||"Все темы";if(count)count.textContent="Показано: "+visible.size+" из "+total;if(empty)empty.hidden=visible.size!==0||(!active&&!kind&&!q&&!sourceSelect?.value&&!!document.querySelector("[data-feed-empty]"));if(reset)reset.hidden=!active&&!kind&&!q&&!sourceSelect?.value}
for(const button of buttons)button.addEventListener("click",()=>{active=button.dataset.topic||"";for(const b of buttons)b.setAttribute("aria-pressed",String(b===button));refresh()});
for(const button of kindButtons)button.addEventListener("click",()=>{kind=button.dataset.kind||"";for(const b of kindButtons)b.setAttribute("aria-pressed",String(b===button));refresh()});
if(reset)reset.addEventListener("click",()=>{active="";kind="";for(const b of kindButtons)b.setAttribute("aria-pressed",String(!b.dataset.kind));for(const b of buttons)b.setAttribute("aria-pressed",String(!b.dataset.topic));if(input)input.value="";if(sourceSelect)sourceSelect.value="";refresh();const rail=controls.querySelector(".feed-topics");if(rail)rail.scrollLeft=0;(input||kindButtons[0]||buttons[0])?.focus()});
if(input)input.addEventListener("input",refresh);if(sourceSelect)sourceSelect.addEventListener("change",refresh);controls.hidden=false;refresh()
});
})();
