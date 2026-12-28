const KEY = 'live/manifest.json';
const hashRE=/^[a-f0-9]{64}$/;
const dateRE=/^\d{4}-\d{2}-\d{2}$/;
const decode=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0));
const sha=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
async function expand(bytes){const reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();const parts=[];let total=0;try{for(;;){const {done,value}=await reader.read();if(done)break;total+=value.length;if(total>16*1024*1024)throw Error('expanded file exceeds 16 MiB');parts.push(value);}}finally{await reader.cancel();}const out=new Uint8Array(total);let at=0;for(const part of parts){out.set(part,at);at+=part.length;}return out;}
const contentType=path=>path.endsWith('.json')?'application/json; charset=utf-8':path.endsWith('.html')?'text/html; charset=utf-8':path.endsWith('.css')?'text/css; charset=utf-8':path.endsWith('.js')?'application/javascript; charset=utf-8':path.endsWith('.webp')?'image/webp':path.endsWith('.png')?'image/png':/\.jpe?g$/.test(path)?'image/jpeg':path.endsWith('.svg')?'image/svg+xml':'text/plain; charset=utf-8';
function routeOK(p){return /^(?:index\.html|today\.html|dispatches\.html|(?:digests|news|sources)\/index\.html|sources\/\d{4}-\d{2}-\d{2}\.html|reader-data\/(?:feed|sources)(?:-index|\/\d{4}-\d{2}-\d{2})\.json|editions\/\d{4}-\d{2}-\d{2}\.html|dispatches\/[a-z0-9-]+\.html|edition-assets\/(?:reader\.(?:css|js)|media\/[a-z0-9][a-z0-9._-]{0,80}\.(?:webp|png|jpe?g|svg|txt)))$/.test(p)}
async function state(env){const o=await env.ARCHIVE.get(KEY);return o?{manifest:await o.json(),etag:o.etag}:{manifest:BOOT,etag:null};}
async function blob(env,h){if(!hashRE.test(h))throw Error('invalid hash');if(Object.hasOwn(BOOT_BLOBS,h))return decode(BOOT_BLOBS[h]);const o=await env.ARCHIVE.get('blob/'+h);if(!o)throw Error('missing blob '+h);return new Uint8Array(await o.arrayBuffer());}
async function available(env,h){return Object.hasOwn(BOOT_BLOBS,h)||!!(await env.ARCHIVE.head('blob/'+h));}
const parseArchive=async(env,h)=>JSON.parse(new TextDecoder().decode(await blob(env,h)));
function object(v){return v!==null&&typeof v==='object'&&!Array.isArray(v);}
// Catch malformed or mismatched renderer outputs before switching the public
// pointer. Python remains the editorial/schema gate; the worker checks the
// artifact contract, including all reader routes referenced by a changed index.
async function validateRoute(env,path,h,manifest){
 const bytes=await blob(env,h);
 if(path.endsWith('.html')){
   const html=new TextDecoder().decode(bytes);
   if(!/^<!doctype html>/i.test(html)||!/<html\b/i.test(html)||!/<\/html>\s*$/i.test(html))throw Error('invalid HTML '+path);
   if(path==='index.html'||path==='sources/index.html'){
     const expected=path==='index.html'?'reader-data/feed-index.json':'reader-data/sources-index.json';
     if(html.includes('data-paged-feed')&&!Object.hasOwn(manifest.routes,expected))throw Error('missing reader index '+expected);
   }
 }else if(path.startsWith('reader-data/')){
   let value;try{value=JSON.parse(new TextDecoder().decode(bytes));}catch{throw Error('invalid reader JSON '+path);}
   if(path.endsWith('-index.json')){
     const kind=path.includes('/feed-')?'feed':'sources',grid=kind==='feed'?'feed-grid':'source-grid';
     if(!object(value)||value.latest!==manifest.date||value.grid!==grid||!Number.isInteger(value.pageSize)||value.pageSize<1||value.pageSize>150||!Array.isArray(value.days))throw Error('invalid reader index '+path);
     const days=new Set();
     for(const day of value.days){const expected=`reader-data/${kind}/${day?.date}.json`;
       if(!object(day)||!dateRE.test(day.date)||days.has(day.date)||day.date>manifest.date||day.path!==expected||!Object.hasOwn(manifest.routes,expected)||typeof day.head!=='string'||!Array.isArray(day.rows))throw Error('invalid reader index day '+path);
       days.add(day.date);
       const ids=new Set();for(const row of day.rows){if(!object(row)||typeof row.id!=='string'||!(/^[a-z0-9][a-z0-9-]{0,100}$/).test(row.id)||ids.has(row.id)||typeof row.search!=='string'||!Array.isArray(row.topic))throw Error('invalid reader index row '+path);ids.add(row.id);}
     }
   }else{
     const dt=path.slice(-15,-5);
     if(!object(value)||value.date!==dt||!object(value.cards)||Object.values(value.cards).some(card=>typeof card!=='string'||!card.startsWith('<article ')||!card.endsWith('</article>')))throw Error('invalid reader fragment '+path);
   }
   return value;
 }
}
const ok=v=>({content:[{type:'text',text:typeof v==='string'?v:JSON.stringify(v)}]});
const bad=e=>({...ok(String(e?.message||e)),isError:true});
const schema=(properties,required=Object.keys(properties))=>({type:'object',properties,required,additionalProperties:false});
const str={type:'string'};
const tools=[
 {name:'get_snapshot',description:'Read the exact published date, manifest and revision (ETag); no mutation.',inputSchema:schema({})},
 {name:'get_archive',description:'Read the canonical published editorial JSON; use as input for the next daily run.',inputSchema:schema({})},
 {name:'stage_blob',description:'Stage a content-addressed file from the verified offline renderer; not visible until commit. Reusing the same hash is harmless.',inputSchema:schema({sha256:str,base64:str,encoding:{type:'string',enum:['raw','gzip']}},['sha256','base64'])},
 {name:'publish_snapshot',description:'Atomically publish a complete validated snapshot, preserving all historical editions. presentation_only permits layout-only refresh of the same archive and date. Expected revision from get_snapshot; no retries on mismatch.',inputSchema:schema({expected_etag:{type:['string','null']},date:str,archive:str,routes:{type:'object',additionalProperties:{type:'string'}},presentation_only:{type:'boolean'}},['expected_etag','date','archive','routes'])}
];
// Owner explicitly requested the expansion of the 28 December discovery lane.
// This is an exact one-way content-addressed migration, not a general same-date edit mode.
function approvedSourceExpansion(old,next){
 return old.date==='2026-12-28'&&next.date===old.date&&next.presentation_only!==true&&
 old.archive==='f6c3a38bd0b31021a64d39859b04bca8724faa057959dd6de1e6f5c1688f9b23'&&
 next.archive==='fd9bb902ae1bffa88132d289a9d6e889c8e069b7566a4ee0b50a9ddd7b07d965';
}
async function call(env,name,a){
 if(name==='get_snapshot')return ok(await state(env));
 if(name==='get_archive'){const s=await state(env);return ok(new TextDecoder().decode(await blob(env,s.manifest.archive)));}
 if(name==='stage_blob'){
   if(!hashRE.test(a.sha256)||typeof a.base64!=='string'||a.base64.length>2796204)throw Error('invalid upload');
   if(!['raw','gzip',undefined].includes(a.encoding))throw Error('invalid encoding');const encoded=decode(a.base64);if(encoded.length>2097152)throw Error('oversized transport');const b=a.encoding==='gzip'?await expand(encoded):encoded;if(await sha(b)!==a.sha256)throw Error('hash mismatch');
   if(!await available(env,a.sha256))await env.ARCHIVE.put('blob/'+a.sha256,b);
   return ok({sha256:a.sha256,bytes:b.length,available:await available(env,a.sha256)});
 }
 if(name==='publish_snapshot'){
   const old=await state(env);if(old.etag!==a.expected_etag)throw Error('revision changed; read state again');
   if(!dateRE.test(a.date)||!hashRE.test(a.archive)||!a.routes||typeof a.routes!=='object'||Array.isArray(a.routes))throw Error('invalid manifest');
   let pairs=Object.entries(a.routes);if(pairs.length>2200||pairs.some(([p,h])=>!routeOK(p)||!hashRE.test(h)))throw Error('invalid routes');
   for(const p of [...Object.keys(old.manifest.routes).filter(p=>!p.startsWith('reader-data/')),'index.html','sources/index.html','editions/'+a.date+'.html'])if(!Object.hasOwn(a.routes,p))throw Error('missing preserved route '+p);
   // Only the exact existing archive is accepted for initial migration; subsequent snapshots append one untouched edition.
   const prev=await parseArchive(env,old.manifest.archive), next=await parseArchive(env,a.archive);
   const before=prev.editions, after=next.editions;if(!Array.isArray(before)||!Array.isArray(after)||!after.length)throw Error('invalid editorial archive');
   if(a.presentation_only===true&&a.date!==old.manifest.date)throw Error('presentation cannot advance date');
   if(a.date===old.manifest.date){if(!approvedSourceExpansion(old.manifest,a)&&(a.archive!==old.manifest.archive||(a.presentation_only!==true&&JSON.stringify(a.routes)!==JSON.stringify(old.manifest.routes))))throw Error('same-date mutation forbidden');}
   else {
     const moscow=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
     if(a.date<=old.manifest.date||a.date!==moscow||after.length!==before.length+1||JSON.stringify(after.slice(0,before.length))!==JSON.stringify(before)||after.at(-1).date!==a.date||!['reviewed','no-news'].includes(after.at(-1).mode))throw Error('archive must append one reviewed current-day edition');
   }
   // Blob check in bounded parallel batches, deduplicating reused assets.
   const hashes=[...new Set([a.archive,...pairs.map(([,h])=>h)])];for(let i=0;i<hashes.length;i+=20){const chunk=hashes.slice(i,i+20);const results=await Promise.all(chunk.map(h=>available(env,h)));if(results.some(x=>!x))throw Error('snapshot has missing blobs');}
   const manifest={date:a.date,archive:a.archive,routes:a.routes};
   const essential=new Set(['index.html','sources/index.html','reader-data/feed-index.json','reader-data/sources-index.json']);
   const changed=pairs.filter(([p,h])=>essential.has(p)||(old.manifest.routes[p]!==h&&(p.endsWith('.html')||p.startsWith('reader-data/'))));
   const checked=new Map();
   for(let i=0;i<changed.length;i+=20)await Promise.all(changed.slice(i,i+20).map(async([p,h])=>{const data=await validateRoute(env,p,h,manifest);if(data)checked.set(p,data);}));
   // Cross-check card IDs whenever a fragment changed, or when the index gained
   // different IDs while reusing an existing fragment. Do not fetch every
   // unchanged fragment on every daily commit.
   for(const kind of ['feed','sources']){
     const path=`reader-data/${kind}-index.json`,index=checked.get(path);if(!index)continue;
     const priorHash=old.manifest.routes[path];
     const prior=priorHash&&priorHash!==manifest.routes[path]?await parseArchive(env,priorHash):index;
     const priorDays=new Map((prior.days||[]).map(day=>[day.path,JSON.stringify(day.rows.map(row=>row.id).sort())]));
     const pending=[];
     for(const day of index.days){const ids=JSON.stringify(day.rows.map(row=>row.id).sort());
       if(checked.has(day.path)||!priorHash||priorDays.get(day.path)!==ids)pending.push([day.path,ids]);
     }
     for(let i=0;i<pending.length;i+=20)await Promise.all(pending.slice(i,i+20).map(async([p,ids])=>{const fragment=checked.get(p)||await validateRoute(env,p,manifest.routes[p],manifest);if(JSON.stringify(Object.keys(fragment.cards).sort())!==ids)throw Error('reader index and fragment disagree '+p);}));
   }
   const condition=old.etag?{etagMatches:old.etag}:{etagDoesNotMatch:'*'};
   const put=await env.ARCHIVE.put(KEY,JSON.stringify(manifest),{onlyIf:condition,httpMetadata:{contentType:'application/json'}});
   if(!put)throw Error('concurrent publication; reread state');
   const verified=await state(env);if(verified.etag!==put.etag||JSON.stringify(verified.manifest)!==JSON.stringify(manifest))throw Error('publication readback mismatch');
   return ok({date:a.date,etag:put.etag,route_count:pairs.length,archive:a.archive});
 }
 throw Error('unknown tool');
}
export default {async fetch(req,env){
 const u=new URL(req.url);
 if(u.pathname==='/mcp'){
   if(req.method!=='POST')return new Response('Method not allowed',{status:405});
   // Site gateway supplies authenticated user identity; never authorize write based on JSON arguments.
   let msg;try{msg=await req.json();}catch{return new Response('Invalid JSON',{status:400});}
   if(msg.method==='tools/call'){
     const owner=typeof env.SITES_OWNER_EMAIL==='string'?env.SITES_OWNER_EMAIL.trim().toLowerCase():'';
     if(!owner || req.headers.get('oai-authenticated-user-email')?.toLowerCase()!==owner)return new Response('Forbidden',{status:403});
   }
   let result;try{if(msg.method==='server/discover')result={supportedVersions:['2026-07-28'],capabilities:{tools:{}}};else if(msg.method==='tools/list')result={tools};else if(msg.method==='tools/call')result=await call(env,msg.params?.name,msg.params?.arguments??{});else return Response.json({jsonrpc:'2.0',id:msg.id,error:{code:-32601,message:'Method not found'}});}catch(e){result=bad(e);}
   return Response.json({jsonrpc:'2.0',id:msg.id,result});
 }
 if(!['GET','HEAD'].includes(req.method))return new Response('Method not allowed',{status:405});
 if(u.pathname==='/data/editions.json'){try{const s=await state(env),b=await blob(env,s.manifest.archive);return new Response(req.method==='HEAD'?null:b,{headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-cache','X-News-Edition':s.manifest.date,'X-Content-Type-Options':'nosniff'}});}catch{return new Response('Archive temporarily unavailable',{status:503});}}
 let path=u.pathname.slice(1);if(u.pathname.endsWith('/'))path+='index.html';if(!routeOK(path))return new Response('Not found',{status:404});
 try{const s=await state(env),h=s.manifest.routes[path];if(!h)return new Response('Not found',{status:404});const b=await blob(env,h);return new Response(req.method==='HEAD'?null:b,{headers:{'Content-Type':contentType(path),'Cache-Control':'no-cache','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','X-News-Edition':s.manifest.date,'ETag':'"'+h+'"'}});}catch{return new Response('News Dispatch temporarily unavailable',{status:503});}
}};
