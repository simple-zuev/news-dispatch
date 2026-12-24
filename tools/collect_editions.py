#!/usr/bin/env python3
"""One cheap RSS pass: cached conditional GET -> dated candidates -> shortlist.
No LLM, no full article requests, no publishing. Existing source registry reused.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import ssl
import unicodedata
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import xml.etree.ElementTree as ET
import daily_radar as radar
from build_editions import url as public_url

ROOT=Path(__file__).resolve().parents[1]
MAX_BYTES=2*1024*1024
def canonical(url):
    try:
        p=urlsplit(url)
        if p.scheme not in {"https","http"} or not p.hostname or p.username or p.password:
            return ""
        q=sorted((k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith("utm_") and k.lower() not in {"fbclid","gclid","mc_cid","mc_eid"})
        return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or "/",urlencode(q),""))
    except ValueError:
        return ""
def parse(feed,body,now):
    rows=[]
    undated=0
    for node in radar.feed_nodes(ET.fromstring(body)):
        title=radar.clean_text(radar.text_of(node,("title",)),240)
        url=canonical(radar.clean_text(radar.link_of(node),1000))
        kind,raw_date=next(((key,value) for key in ("pubDate","published","date","updated") if (value:=radar.text_of(node,(key,)))),("",""))
        dt=radar.parse_date(raw_date,None)
        if not title or not url: continue
        if dt is None:
            undated+=1
            continue
        if dt>now+timedelta(minutes=5): continue
        summary=radar.clean_text(radar.text_of(node,("description","summary","content")),300)
        rel=radar.relevance_score(feed,title,summary)
        if rel<feed.min_relevance_score: continue
        rows.append({"title":title,"url":url,"published":dt.isoformat(),"date_kind":kind,"excerpt":summary,"feed_id":feed.id,"publisher_id":feed.publisher_id,"source_name":feed.title,"source_class":feed.source_class,"stream":radar.classify(feed,title,summary),"score":radar.item_score(feed,title,summary,dt,now)})
    return rows,undated
def fetch(feed,prior,now,timeout=8):
    headers={"User-Agent":radar.USER_AGENT}
    fingerprint=hashlib.sha256(("v2-date-kind:"+repr(feed)).encode()).hexdigest()
    if prior.get("url")==feed.url and prior.get("fingerprint")==fingerprint:
        if prior.get("etag"): headers["If-None-Match"]=prior["etag"]
        if prior.get("last_modified"): headers["If-Modified-Since"]=prior["last_modified"]
    else: prior={}
    request=urllib.request.Request(feed.url,headers=headers)
    # No bypassing certificate verification, no article fetching.
    try:
        contexts=radar.ssl_contexts()
        for i,context in enumerate(contexts):
            try:
                with urllib.request.urlopen(request,timeout=timeout,context=context) as response:
                    body=response.read(MAX_BYTES+1)
                    if len(body)>MAX_BYTES: raise ValueError("feed exceeds response cap")
                    rows,undated=parse(feed,body,now)
                    state={"url":feed.url,"fingerprint":fingerprint,"etag":response.headers.get("ETag"),"last_modified":response.headers.get("Last-Modified"),"items":rows,"undated":undated}
                    return state,{"feed":feed.id,"status":"200","items":len(rows),"undated":undated,"bytes":len(body)}
            except urllib.error.HTTPError as error:
                if error.code==304 and "items" in prior:
                    error.close()
                    return prior,{"feed":feed.id,"status":"304","items":len(prior["items"]),"undated":prior.get("undated",0),"bytes":0}
                raise
            except urllib.error.URLError as error:
                if isinstance(error.reason,ssl.SSLCertVerificationError) and i+1<len(contexts): continue
                raise
    except (OSError,ValueError,ET.ParseError,urllib.error.URLError) as error:
        # Keep validators for the next conditional fetch, never publish cached failed-feed rows.
        return prior,{"feed":feed.id,"status":"failed","error":type(error).__name__,"items":0,"bytes":0}
    return prior,{"feed":feed.id,"status":"failed","error":"TLS","items":0,"bytes":0}
def original_title(row):
    return " ".join(unicodedata.normalize("NFC",row["title"]).casefold().split())
def same_event(a,b):
    return a["stream"]==b["stream"] and a["published"][:10]==b["published"][:10] and a["publisher_id"]!=b["publisher_id"] and original_title(a)==original_title(b)
def shortlist(rows,now,hours,limit,seen=None):
    cutoff=now-timedelta(hours=hours)
    seen=seen or {}
    fresh=[]
    for row in rows:
        try: dt=datetime.fromisoformat(row["published"])
        except (ValueError,TypeError): continue
        if not cutoff<=dt<=now+timedelta(minutes=5) or (row["url"] in seen and row["published"][:10]<=seen[row["url"]]): continue
        # Recompute freshness at collection even on 304; keep source relevance score.
        row=dict(row)
        revision="announce type: replace" in row.get("excerpt","").lower()
        row["rank"]=float(row["score"])+max(0,1-(now-dt).total_seconds()/(hours*3600))-(2.0 if revision else 0.0)
        fresh.append(row)
    groups=[]
    for row in sorted(fresh,key=lambda r:(-r["rank"],r["url"],r["publisher_id"],r["feed_id"],original_title(r),r["published"])):
        match=next((group for group in groups if row["url"] in group["urls"] or same_event(group["representative"],row)),None)
        if match is None:
            groups.append({"representative":row,"sources":[row],"urls":{row["url"]}})
        elif row["url"] not in match["urls"] and len(match["sources"])<3:
            match["sources"].append(row);match["urls"].add(row["url"])
    # Preserve the strongest eligible candidate per covered stream before
    # allowing high-volume streams to fill the remaining editorial shortlist.
    # This is not a publication quota and never relaxes the publisher cap.
    chosen=set(); counts={}; covered=set()
    for diverse_only in (True,False):
        for i,group in enumerate(groups):
            if len(chosen)>=limit: break
            event=group["representative"]
            publisher=event["publisher_id"];stream=event["stream"]
            if i in chosen or counts.get(publisher,0)>=3 or (diverse_only and stream in covered):
                continue
            chosen.add(i);covered.add(stream)
            counts[publisher]=counts.get(publisher,0)+1
    selected=[{"event":groups[i]["representative"],"sources":groups[i]["sources"]} for i in sorted(chosen)]
    return selected,len(fresh),len(groups)
def read_json(path,default):
    if not path.exists(): return default
    return json.loads(path.read_text(encoding="utf-8"))
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
def collect(feeds_path,cache_path,output_path,now,hours=36,limit=25,timeout=8):
    feeds,defaults=radar.load_config(feeds_path)
    cache=read_json(cache_path,{})
    # Prior editions are the published source memory; rejected/unfinished candidates remain eligible.
    seen={}
    for ed in read_json(ROOT/"data/editions.json",{"editions":[]})["editions"]:
        if ed["mode"]=="pilot": continue
        for ev in ed["events"]:
            for source in ev["sources"]:
                key=canonical(source["url"]);seen[key]=max(seen.get(key,""),ev["date"])
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda f:fetch(f,cache.get(f.id,{}),now,timeout),feeds))
    state={feed.id:result[0] for feed,result in zip(feeds,results)}
    coverage=[r[1] for r in results]
    rows=[dict(row,score=radar.item_score(feed,row["title"],row["excerpt"],datetime.fromisoformat(row["published"]),now)) for feed,(new,info) in zip(feeds,results) if info["status"] in {"200","304"} for row in new.get("items",[])]
    print_status={kind:sum(c["status"]==kind for c in coverage) for kind in ("200","304","failed")}
    selected,nfresh,ngroups=shortlist(rows,now,hours,limit,seen)
    save(cache_path,state)
    save(output_path,{"checked_at":now.isoformat(),"lookback_hours":hours,"coverage":{"configured":len(feeds),**print_status,"bytes":sum(c.get("bytes",0) for c in coverage),"fresh":nfresh,"groups":ngroups,"sources":coverage},"candidates":selected})
    print(json.dumps({"coverage":print_status,"fresh":nfresh,"groups":ngroups,"candidates":len(selected)}))
def artifact_projection(data):
    """Bounded public RSS metadata for the editor; not a publishable edition."""
    def source(row):
        try: link=public_url(row["url"])
        except (ValueError,TypeError): return None
        excerpt=" ".join(row.get("excerpt","").split()[:20])[:180]
        return {"title":row["title"][:240],"url":link,"source_name":row["source_name"][:160],"source_class":row["source_class"],"source_date":row["published"],"date_kind":row.get("date_kind","unknown"),"excerpt":excerpt}
    coverage=data["coverage"]
    compact=[]
    for group in data["candidates"]:
        event=source(group["event"])
        if event is None: continue
        evidence=[item for row in group["sources"] if (item:=source(row)) is not None]
        compact.append({"event":event,"stream":group["event"]["stream"],"sources":evidence})
    return {"checked_at":data["checked_at"],"lookback_hours":data["lookback_hours"],"status":"candidate_shortlist_not_editorially_verified","coverage":{key:coverage[key] for key in ("configured","200","304","failed","bytes","fresh","groups")},"omitted_noncanonical_urls":len(data["candidates"])-len(compact),"candidates":compact}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--feeds",type=Path,default=ROOT/"sources/feeds.json")
    parser.add_argument("--cache",type=Path,default=ROOT/".cache/edition-feeds.json")
    parser.add_argument("--output",type=Path,default=ROOT/".cache/edition-shortlist.json")
    parser.add_argument("--artifact",type=Path,help="Optional bounded public-safe shortlist artifact; never publish it")
    parser.add_argument("--hours",type=int,default=36)
    parser.add_argument("--limit",type=int,choices=range(1,31),default=25)
    args=parser.parse_args()
    if not 1<=args.hours<=72: parser.error("hours must be 1..72")
    collect(args.feeds,args.cache,args.output,datetime.now(timezone.utc),args.hours,args.limit)
    if args.artifact: save(args.artifact,artifact_projection(read_json(args.output,{})))
if __name__=="__main__": main()
