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
for(const box of document.querySelectorAll("[data-youtube-id]")){
 const id=box.dataset.youtubeId,button=box.querySelector("[data-preview-button]"),status=box.querySelector("[data-preview-status]"),result=box.querySelector("[data-preview-result]");
 if(!/^[A-Za-z0-9_-]{11}$/.test(id)||!button||!status||!result)continue;
 const original="https://www.youtube.com/watch?v="+id;
 box.hidden=false;
 button.addEventListener("click",async()=>{
  if(button.disabled)return;
  button.disabled=true;status.textContent="Загружается официальное превью…";result.replaceChildren();
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);
  try{
   const endpoint=new URL("https://www.youtube.com/oembed");endpoint.searchParams.set("url",original);endpoint.searchParams.set("format","json");
   const response=await fetch(endpoint,{credentials:"omit",cache:"no-store",redirect:"error",referrerPolicy:"no-referrer",signal:controller.signal});
   if(!response.ok)throw Error("preview unavailable");
   const data=await response.json(),href=new URL(data.thumbnail_url);
   const allowedPath=new RegExp("^/vi(?:_webp)?/"+id+"/(?:default|mqdefault|hqdefault|sddefault|maxresdefault)\\.(?:jpg|webp)$");
   if(data.provider_name!=="YouTube"||data.type!=="video"||href.origin!=="https://i.ytimg.com"||href.username||href.password||href.search||href.hash||!allowedPath.test(href.pathname)||![data.thumbnail_width,data.thumbnail_height].every(n=>Number.isInteger(n)&&n>=70&&n<=4096)||data.thumbnail_width<120||typeof data.title!=="string"||!data.title||typeof data.author_name!=="string"||!data.author_name)throw Error("unexpected preview metadata");
   const figure=document.createElement("figure"),link=document.createElement("a"),img=document.createElement("img"),caption=document.createElement("figcaption");
   link.href=original;img.width=data.thumbnail_width;img.height=data.thumbnail_height;img.alt=data.title;img.referrerPolicy="no-referrer";img.decoding="async";
   caption.textContent="YouTube · "+data.author_name+" · "+data.title;link.append(img);figure.append(link,caption);
   await new Promise((ok,no)=>{const timeout=setTimeout(()=>{img.removeAttribute("src");no(Error("image timeout"))},10000);img.addEventListener("load",()=>{clearTimeout(timeout);ok()},{once:true});img.addEventListener("error",()=>{clearTimeout(timeout);no(Error("image unavailable"))},{once:true});img.src=data.thumbnail_url});
   result.append(figure);status.textContent="Официальное превью загружено.";button.textContent="Превью показано";
  }catch{status.textContent="Не удалось загрузить превью. Оригинальная ссылка остаётся доступной.";button.disabled=false;button.textContent="Повторить загрузку превью YouTube"}
  finally{clearTimeout(timer)}
 });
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
function refresh(){const q=(input?.value||"").toLocaleLowerCase("ru").trim();const visible=new Set();
for(const [i,row] of rows.entries()){const ok=(!sourceSelect?.value||row.dataset.source===sourceSelect.value)&&(!active||row.dataset.topic===active)&&(!kind||row.dataset.kind===kind||(kind==="video"&&row.hasAttribute("data-has-video")))&&(!q||(row.textContent+" "+[...row.querySelectorAll("time[datetime]")].map(t=>t.dateTime).join(" ")).toLocaleLowerCase("ru").includes(q));row.hidden=!ok;if(ok)visible.add(identity(row,i))}
for(const section of document.querySelectorAll("[data-section]"))section.hidden=!section.querySelector("[data-searchable]:not([hidden])");
for(const day of document.querySelectorAll("[data-feed-day]"))day.hidden=day.hasAttribute("data-feed-empty")?!!(active||kind||q):!day.querySelector("[data-searchable]:not([hidden])");
for(const front of document.querySelectorAll("[data-front]"))front.hidden=!front.querySelector("[data-section]:not([hidden])");
for(const link of sections){const target=document.getElementById(link.hash.slice(1));link.hidden=!target||target.hidden}
const shortcuts=document.querySelector(".section-nav");if(shortcuts)shortcuts.hidden=sections.every(link=>link.hidden);
if(topicCurrent)topicCurrent.textContent=active||"Все темы";if(count)count.textContent="Показано: "+visible.size+" из "+total;if(empty)empty.hidden=visible.size!==0||(!active&&!kind&&!q&&!!document.querySelector("[data-feed-empty]"));if(reset)reset.hidden=!active&&!kind&&!q&&!sourceSelect?.value}
for(const button of buttons)button.addEventListener("click",()=>{active=button.dataset.topic||"";for(const b of buttons)b.setAttribute("aria-pressed",String(b===button));refresh()});
for(const button of kindButtons)button.addEventListener("click",()=>{kind=button.dataset.kind||"";for(const b of kindButtons)b.setAttribute("aria-pressed",String(b===button));refresh()});
if(reset)reset.addEventListener("click",()=>{active="";kind="";for(const b of kindButtons)b.setAttribute("aria-pressed",String(!b.dataset.kind));for(const b of buttons)b.setAttribute("aria-pressed",String(!b.dataset.topic));if(input)input.value="";if(sourceSelect)sourceSelect.value="";refresh();(buttons[0]||input)?.focus()});
if(input)input.addEventListener("input",refresh);if(sourceSelect)sourceSelect.addEventListener("change",refresh);controls.hidden=false;refresh()
});
})();
