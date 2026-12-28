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
function prepareImages(root){for(const img of root.querySelectorAll('.media-figure img, .video-cover img')){
 if(img.dataset.previewChecked)continue;img.dataset.previewChecked='1';
 const unavailable=()=>{if(img.hidden)return;img.hidden=true;const video=!!img.closest('.feed-video-cover,.video-cover'), note=document.createElement('span');note.className=video?'video-neutral':'image-neutral';note.textContent=video?'Миниатюра недоступна · открыть оригинал':'Изображение недоступно'+(img.alt?' · '+img.alt:'');img.after(note)};
 img.addEventListener('error',unavailable,{once:true});if(img.complete&&!img.naturalWidth)unavailable();
}}
prepareImages(document);
const controls=document.querySelector("[data-controls]");if(!controls)return;
const paged=document.querySelector("[data-paged-feed]");if(paged){initPaged(controls,paged,prepareImages);return;}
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

// Progressive, searchable day fragments. Only the visible batch enters the
// DOM; the search index contains plain metadata and no private source state.
async function initPaged(controls,body,prepareImages){
  const url=new URL(body.dataset.index,location.href), mode=body.dataset.view;
  const topicButtons=[...controls.querySelectorAll('button[data-topic]')],kindButtons=[...controls.querySelectorAll('button[data-kind]')];
  const input=controls.querySelector('input[type=search]'), source=controls.querySelector('[data-source-select]'), period=controls.querySelector('[data-period]'), compact=controls.querySelector('[data-compact]');
  const reset=controls.querySelector('[data-reset]'), current=controls.querySelector('[data-topic-current]'), counter=controls.querySelector('[data-result-count]'), empty=document.querySelector('[data-empty]'), loadRow=document.querySelector('[data-load-row]'), more=document.querySelector('[data-load-more]'), pageStatus=document.querySelector('[data-page-status]');
  const safeParams=new Set(['topic','format','q','source','period']);let active='',kind='',max=0,seq=0,index,all=[],cache=new Map();let recovery='',searchTimer;
  const normalize=x=>(x||'').toLocaleLowerCase('ru').replace(/ё/g,'е').trim();
  const topicMatch=(row,t)=>!t||row.topic.includes(t),kindMatch=(row,k)=>!k||row.kind===k||(k==='video'&&row.video);
  function readParams(){const p=new URLSearchParams(location.search);active=topicButtons.some(b=>b.dataset.topic===p.get('topic'))?p.get('topic'):'';kind=kindButtons.some(b=>b.dataset.kind===p.get('format'))?p.get('format'):'';if(input)input.value=(p.get('q')||'').slice(0,240);if(source)source.value=[...source.options].some(o=>o.value===p.get('source'))?p.get('source'):'';if(period)period.value=['1','7','30','90'].includes(p.get('period'))?p.get('period'):'90';}
  function saveParams(){const u=new URL(location.href);for(const k of safeParams)u.searchParams.delete(k);if(active)u.searchParams.set('topic',active);if(kind)u.searchParams.set('format',kind);if(input?.value.trim())u.searchParams.set('q',input.value.trim().slice(0,240));if(source?.value)u.searchParams.set('source',source.value);if(period?.value&&period.value!=='90')u.searchParams.set('period',period.value);history.replaceState(null,'',u);}
  // Native disclosure keeps topics discoverable without consuming the initial screen.
  const panel=controls.querySelector('.feed-topic-panel'), heading=panel?.querySelector('.feed-topic-heading'), rail=panel?.querySelector('.feed-topics');
  if(panel&&heading&&rail){const disclosure=document.createElement('details'), summary=document.createElement('summary');disclosure.className='feed-topic-panel';summary.append(...heading.childNodes);disclosure.append(summary,rail);panel.replaceWith(disclosure);}
  // Compact preferences are independent in editorial and metadata views.
  const compactKey='news-dispatch-compact-'+mode;let compactNote;
  if(compact){compact.textContent='Компактно';compact.setAttribute('aria-label','Компактный режим');if(mode==='feed'){compactNote=document.createElement('span');compactNote.className='compact-note';compactNote.textContent='Изображения скрыты';compact.after(compactNote);}}
  function applyCompact(v){document.documentElement.classList.toggle('reader-compact',v);compact?.setAttribute('aria-pressed',String(v));if(compactNote)compactNote.hidden=!v;try{localStorage.setItem(compactKey,v?'1':'0')}catch{}}
  let c=false;try{c=localStorage.getItem(compactKey)==='1'}catch{}applyCompact(c);compact?.addEventListener('click',()=>applyCompact(!document.documentElement.classList.contains('reader-compact')));
  // One bounded same-origin request per day; rejected promises never poison the cache.
  async function boundedJSON(url,description){
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),12000);
    try{const r=await fetch(url,{credentials:'same-origin',signal:controller.signal});
      if(!r.ok)throw Error(description+' HTTP '+r.status);return await r.json();}
    finally{clearTimeout(timer);}
  }
  async function getDay(day){if(cache.has(day.date))return cache.get(day.date);const u=new URL('../'+day.path,url);if(u.origin!==location.origin)throw Error('wrong fragment origin');const task=boundedJSON(u,'fragment').then(data=>{if(data.date!==day.date||!data.cards||typeof data.cards!=='object')throw Error('invalid day fragment');return data.cards});cache.set(day.date,task);try{return await task}catch(error){cache.delete(day.date);throw error}}
  function chips(buttons,field,selected,candidates,matches){for(const b of buttons){const v=b.dataset[field]||'',n=candidates.filter(r=>matches(r,v)).length;const span=b.querySelector('.chip-count');if(span)span.textContent=n;b.disabled=!!v&&v!==selected&&n===0;b.setAttribute('aria-pressed',String(v===selected));}}
  function dateMatch(row){const days=Number(period?.value||90),anchor=Date.parse(index.latest+'T00:00:00Z'),dt=Date.parse(row.day.date+'T00:00:00Z');return dt>=anchor-(days-1)*86400000&&dt<=anchor;}
  async function refresh({extend=false,write=true}={}){clearTimeout(searchTimer);if(!index)return;if(!extend)max=index.pageSize;const generation=++seq;if(write)saveParams();const q=normalize(input?.value);const words=q.split(/\s+/).filter(Boolean);const base=all.filter(r=>dateMatch(r)&&(!source?.value||r.source===source.value)&&words.every(w=>r.normalized.includes(w)));const filtered=base.filter(r=>topicMatch(r,active)&&kindMatch(r,kind));const visible=filtered.slice(0,max);const focusMore=extend&&document.activeElement===more;const previousCount=body.querySelectorAll('article').length;
    chips(topicButtons,'topic',active,base.filter(r=>kindMatch(r,kind)),topicMatch);chips(kindButtons,'kind',kind,base.filter(r=>topicMatch(r,active)),kindMatch);if(current)current.textContent=active||'Все темы';if(reset)reset.hidden=!active&&!kind&&!q&&!source?.value&&period?.value==='90';if(more)more.disabled=true;if(pageStatus)pageStatus.textContent='Загрузка…';
    const grouped=new Map();for(const row of visible){if(!grouped.has(row.day))grouped.set(row.day,[]);grouped.get(row.day).push(row)}
    try{if(mode==='feed'&&!active&&!kind&&!q&&!source?.value){const tail=visible.at(-1)?.day?.date||index.latest;for(const day of index.days.filter(d=>d.empty&&dateMatch({day:d})&&d.date>=tail))if(!grouped.has(day))grouped.set(day,[]);}
      const ordered=[...grouped].sort((a,b)=>b[0].date.localeCompare(a[0].date));const fragments=await Promise.all(ordered.map(async([day,rows])=>({day,rows,cards:rows.length?await getDay(day):{}})));if(generation!==seq)return;
      const open=new Set([...body.querySelectorAll('article[id] details[open]')].map(e=>e.closest('article').id));const next=document.createDocumentFragment();for(const {day,rows,cards} of fragments){const section=document.createElement('section');section.className='feed-day';section.dataset.feedDay='';section.innerHTML=day.head;if(!rows.length&&day.empty){section.innerHTML+='<p class="feed-scope">При проверенном охвате значимых событий не отобрано; это не утверждение об отсутствии новостей вообще.</p>';next.append(section);continue;}const grid=document.createElement('div');grid.className=index.grid;for(const row of rows){const html=cards[row.id];if(typeof html!=='string')throw Error('missing card '+row.id);const t=document.createElement('template');t.innerHTML=html;const card=t.content.firstElementChild;if(!card||card.id!==row.id||card.tagName!=='ARTICLE')throw Error('invalid rendered card');if(open.has(row.id))card.querySelector('details')?.setAttribute('open','');grid.append(card)}section.append(grid);next.append(section)}
      recovery='';body.replaceChildren(next);prepareImages(body);if(counter)counter.textContent=`Показано: ${visible.length} из ${filtered.length}`+(filtered.length!==all.length?` · всего ${all.length}`:'');if(empty)empty.hidden=visible.length!==0||!!body.children.length;if(loadRow)loadRow.hidden=visible.length>=filtered.length;if(pageStatus)pageStatus.textContent='';if(more){more.disabled=false;more.textContent=`Показать ещё ${Math.min(index.pageSize,Math.max(0,filtered.length-visible.length))}`;}
      if(focusMore){const firstNew=body.querySelectorAll('article')[previousCount]?.querySelector('h3');if(firstNew){firstNew.tabIndex=-1;firstNew.focus();}}
    }catch(error){if(generation!==seq)return;const stale=/fragment HTTP 404|invalid day fragment|missing card |invalid rendered card/.test(error?.message||'');recovery=stale?'reload':'retry';if(pageStatus)pageStatus.textContent=stale?'Выпуск обновился. Обновите ленту, фильтры сохранятся.':'Не удалось загрузить часть ленты. Попробуйте ещё раз.';if(loadRow)loadRow.hidden=false;if(more){more.disabled=false;more.textContent=stale?'Обновить ленту':'Повторить';}if(counter)counter.textContent='Показана последняя доступная часть';}
  }
  try{index=await boundedJSON(url,'index');if(!Array.isArray(index.days)||!Number.isInteger(index.pageSize)||!['feed-grid','source-grid'].includes(index.grid))throw Error('invalid index');all=index.days.flatMap(day=>day.rows.map(row=>({...row,day,normalized:normalize(row.search)})));readParams();controls.hidden=false;
    for(const b of topicButtons)b.addEventListener('click',()=>{active=b.dataset.topic||'';refresh()});for(const b of kindButtons)b.addEventListener('click',()=>{kind=b.dataset.kind||'';refresh()});input?.addEventListener('input',()=>{clearTimeout(searchTimer);seq++;searchTimer=setTimeout(()=>refresh(),160)});source?.addEventListener('change',()=>refresh());period?.addEventListener('change',()=>refresh());more?.addEventListener('click',()=>{if(recovery==='reload'){location.reload();return;}if(!recovery)max+=index.pageSize;refresh({extend:true})});reset?.addEventListener('click',()=>{active='';kind='';if(input)input.value='';if(source)source.value='';if(period)period.value='90';refresh();input?.focus()});window.addEventListener('popstate',()=>{readParams();refresh({write:false})});
    await refresh({write:false});
  }catch(error){controls.hidden=true;const note=document.createElement('p');note.className='feed-scope';note.textContent='Показана первая часть ленты. Не удалось загрузить поисковый индекс; полный выпуск доступен через архив.';body.before(note);}
}
