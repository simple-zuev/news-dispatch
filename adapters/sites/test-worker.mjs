import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const worker=(await import('data:text/javascript;base64,'+Buffer.from(await readFile(process.argv[2])).toString('base64'))).default;
import { createHash } from 'node:crypto';
import { gzipSync } from 'node:zlib';
import { spawnSync } from 'node:child_process';
const map=new Map();let seq=0;
const env={SITES_OWNER_EMAIL:'owner@example.invalid',ARCHIVE:{async get(k){const o=map.get(k);return o?{etag:o.etag,async json(){return JSON.parse(o.data)},async arrayBuffer(){return Uint8Array.from(o.data).buffer}}:null},async head(k){return map.get(k)||null},async put(k,data,opts){const old=map.get(k);if(opts?.onlyIf?.etagMatches&&old?.etag!==opts.onlyIf.etagMatches)return null;if(opts?.onlyIf?.etagDoesNotMatch==='*'&&old)return null;const item={etag:String(++seq),data};map.set(k,item);return item}}};
const req=(path,method='GET',body,owner=true)=>new Request('https://news-dispatch.test'+path,{method,headers:owner?{'oai-authenticated-user-email':'owner@example.invalid'}:{},body:body?JSON.stringify(body):undefined});
async function rpc(name,args={},owner=true){const r=await worker.fetch(req('/mcp','POST',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}},owner),env);if(!owner){assert.equal(r.status,403);return}const v=(await r.json()).result;return{error:v.isError===true,text:v.content[0].text};}
let initial=JSON.parse((await rpc('get_snapshot')).text);assert.equal(initial.manifest.date,'2026-12-26');assert.equal(initial.etag,null);
for(const p of Object.keys(initial.manifest.routes)){const r=await worker.fetch(req('/'+p),env);assert.equal(r.status,200,p);const b=Buffer.from(await r.arrayBuffer());assert.equal(createHash('sha256').update(b).digest('hex'),initial.manifest.routes[p],p);}
assert.equal((await worker.fetch(req('/'),env)).status,200);assert.equal((await worker.fetch(req('/sources/'),env)).status,200);const raw=await worker.fetch(req('/data/editions.json'),env);assert.equal(raw.status,200);assert.equal(createHash('sha256').update(Buffer.from(await raw.arrayBuffer())).digest('hex'),initial.manifest.archive);await rpc('get_archive',{},false);await rpc('stage_blob',{},false);
const configuredOwner=env.SITES_OWNER_EMAIL; delete env.SITES_OWNER_EMAIL;
assert.equal((await worker.fetch(req('/mcp','POST',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'get_archive'}}),env)).status,403);
env.SITES_OWNER_EMAIL=configuredOwner;
const before=(await rpc('get_archive')).text;assert.equal(JSON.parse(before).editions.reduce((n,e)=>n+e.events.length,0),35);
let b=Buffer.from('test');let h=createHash('sha256').update(b).digest('hex');assert.equal((await rpc('stage_blob',{sha256:'0'.repeat(64),base64:b.toString('base64')})).error,true);assert.equal((await rpc('stage_blob',{sha256:h,base64:b.toString('base64')})).error,false);const large=Buffer.alloc(3*1024*1024,65),largeHash=createHash('sha256').update(large).digest('hex');assert.equal((await rpc('stage_blob',{sha256:largeHash,base64:gzipSync(large).toString('base64'),encoding:'gzip'})).error,false);
assert.equal((await rpc('publish_snapshot',{expected_etag:null,date:initial.manifest.date,archive:initial.manifest.archive,routes:{'index.html':h}})).error,true);
let pub=await rpc('publish_snapshot',{expected_etag:null,...initial.manifest});assert.equal(pub.error,false,pub.text);let published=JSON.parse(pub.text);assert.equal(published.date,'2026-12-26');assert.equal((await rpc('publish_snapshot',{expected_etag:null,...initial.manifest})).error,true);assert.equal((await rpc('get_archive')).text,before);
const same={expected_etag:published.etag,date:initial.manifest.date,archive:initial.manifest.archive,routes:{...initial.manifest.routes,'index.html':h,'reader-data/feed-index.json':h,'sources/2026-12-26.html':h}};
assert.equal((await rpc('publish_snapshot',same)).error,true);
assert.equal((await rpc('publish_snapshot',{...same,presentation_only:true,archive:h})).error,true);
assert.equal((await rpc('publish_snapshot',{...same,presentation_only:true,date:'2026-12-27'})).error,true);
await rpc('publish_snapshot',{...same,presentation_only:true},false);
assert.equal((await rpc('publish_snapshot',{...same,presentation_only:true})).error,true,'reject staged garbage before switching pointer');
async function stage(data){const b=Buffer.from(data),hash=createHash('sha256').update(b).digest('hex');assert.equal((await rpc('stage_blob',{sha256:hash,base64:b.toString('base64')})).error,false);return hash;}
// Render the committed editorial fixture with the actual current Python
// renderer. The in-memory path sink keeps this test isolated from dist/live.
const rendered=spawnSync('python',['-c',String.raw`
import sys,json,os
sys.path.insert(0,'tools')
import build_editions as b
class Out:
 def __init__(self,path='',files=None):self.path=path;self.files=files if files is not None else {}
 def __truediv__(self,s):return Out((self.path+'/' if self.path else '')+str(s),self.files)
 @property
 def parent(self):return self
 def mkdir(self,*a,**kw):pass
 def write_text(self,data,*a,**kw):self.files[self.path]=data
out=Out();ed=b.validate(json.load(open(os.environ['NEWS_TEST_ARCHIVE'])))
out.files['index.html']=b.page('Лента',b.rolling_feed(ed,out),current='home')
print(json.dumps(out.files,ensure_ascii=False))
`],{encoding:'utf8',env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'},maxBuffer:8*1024*1024});
assert.equal(rendered.status,0,rendered.stderr);
const renderedRoutes={...initial.manifest.routes};
for(const [path,data] of Object.entries(JSON.parse(rendered.stdout)))renderedRoutes[path]=await stage(data);
const fragmentPath='reader-data/feed/2026-12-26.json';
const valid={...same,presentation_only:true,routes:renderedRoutes};
const missingFragment={...valid,routes:{...valid.routes}};delete missingFragment.routes[fragmentPath];
assert.equal((await rpc('publish_snapshot',missingFragment)).error,true,'reject missing reader fragment');
const malformedFragment={...valid,routes:{...valid.routes,[fragmentPath]:h}};
assert.equal((await rpc('publish_snapshot',malformedFragment)).error,true,'reject malformed reader fragment');
const mismatched=await stage(JSON.stringify({date:initial.manifest.date,cards:{fixture:'<article id="fixture">Fixture</article>'}}));
assert.equal((await rpc('publish_snapshot',{...valid,routes:{...valid.routes,[fragmentPath]:mismatched}})).error,true,'reject reader index/card mismatch');
assert.equal(JSON.parse((await rpc('get_snapshot')).text).etag,published.etag,'failed candidates cannot change the current pointer');
const presentation=await rpc('publish_snapshot',valid);assert.equal(presentation.error,false,presentation.text);
const index=await worker.fetch(req('/reader-data/feed-index.json'),env);assert.equal(index.status,200);assert.match(index.headers.get('content-type'),/application\/json/);
assert.equal((await rpc('get_archive')).text,before);
assert.equal(JSON.parse((await rpc('get_snapshot')).text).manifest.archive,initial.manifest.archive);
const missingFromCurrent={...valid,expected_etag:JSON.parse(presentation.text).etag,routes:{...valid.routes}};delete missingFromCurrent.routes[fragmentPath];
assert.equal((await rpc('publish_snapshot',missingFromCurrent)).error,true,'unchanged index must not lose an old referenced fragment');
assert.equal((await rpc('publish_snapshot',{...same,presentation_only:true})).error,true);
console.log('PASS fixture routes, 35 events, owner-only writer, blob hash, archive preservation, atomic CAS and publication readback');
