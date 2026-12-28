#!/usr/bin/env python3
"""One cheap RSS pass: cached conditional GET -> dated candidates -> shortlist.
No LLM, no full article requests, no publishing. Existing source registry reused.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import time
import json
import re
from collections import Counter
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
FIRST_WORKERS=8
RETRY_WORKERS=4
FIRST_TIMEOUT=8
RETRY_TIMEOUT=16
USER_AGENT="NewsDispatchDailyRadar/1.0 (+https://github.com/simple-zuev/news-dispatch)"
OFFER_REVIEW_LIMIT=20
SPECIALIZED_FEED_STREAMS={"bambu-lab-blog":"3d-printing","prusa-blog":"3d-printing","home-assistant-blog":"home-lab","openwrt-announcements":"home-lab","tailscale-changelog":"home-lab","3dprintingindustry":"3d-printing","3dprint-com":"3d-printing","servethehome":"home-lab"}
EDITION_STREAMS=radar.STREAMS|set(SPECIALIZED_FEED_STREAMS.values())
# A bounded initial route, not a generic bypass of advertising exclusions.
OFFER_PUBLISHERS={"3dnews":"3dnews.ru","ixbt-news":"ixbt.com","dtf-games":"dtf.ru"}
OFFER_SIGNAL=re.compile(r"\b(?:скидк\w*|распродаж\w*|подешевел\w*|снижени\w* цен\w*|discount\w*|price drop|sale)\b",re.I)
OFFER_PRICE=re.compile(r"\d\s*%|\d[\d\s.,]*\s*(?:₽|руб\.?|тенге|₸|€|\$|USD|EUR|RUB|KZT)|(?:€|\$|₽|₸)\s*\d",re.I)
OFFER_AD=re.compile(r"\b(?:реклама|партн[её]рск\w* материал\w*|промокод\w*|розыгрыш\w*|affiliate|sponsored|advertisement|coupon|giveaway|gift guide)\b",re.I)
def offer_review_signal(feed,title,summary,link):
    domain=OFFER_PUBLISHERS.get(feed.id)
    if not domain: return False
    try: public_url(link)
    except (ValueError,TypeError): return False
    host=urlsplit(link).hostname or ""
    if host not in {domain,"www."+domain}: return False
    return bool(OFFER_SIGNAL.search(title) and OFFER_PRICE.search(title+" "+summary) and not OFFER_AD.search(title+" "+summary))
def canonical(url):
    try:
        p=urlsplit(url)
        if p.scheme not in {"https","http"} or not p.hostname or p.username or p.password:
            return ""
        host=p.hostname.lower()
        q=sorted((k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in {"fbclid","gclid","mc_cid","mc_eid"}
                 and not (host in {"dtf.ru","www.dtf.ru"} and k=="from" and v=="rss"))
        # Verified publisher-specific canonicalization, not a general HTTPS or query bypass.
        scheme="https" if p.scheme=="http" and host in {"fda.gov","www.fda.gov"} and p.port is None else p.scheme.lower()
        return urlunsplit((scheme,p.netloc.lower(),p.path or "/",urlencode(q),""))
    except ValueError:
        return ""
# Broad technology publishers cover AI releases that do not contain their
# handset/component-centric inclusion terms. A provider name alone is not
# sufficient: require a specific release action close to model terminology.
AI_PROVIDER=re.compile(r"\b(?:openai|deepseek|anthropic|gemini|claude|qwen|moonshot|kimi|minimax|mistral|xai|grok|llama|zhipu|glm)\b",re.I)
AI_RELEASE_ACTION=r"(?:выпустил\w*|представил\w*|анонсировал\w*|запустил\w*|релиз\w*|releas(?:e|ed|es)|launch(?:ed|es)?|announc(?:ed|es)|introduc(?:ed|es))"
AI_MODEL_TERM=r"(?:модел\w*|llms?|large language models?|(?:ai|language|reasoning) models?|gpt|(?:gemini|claude|qwen|kimi|glm|grok|llama)[ -]*(?:v?\d+|opus|sonnet|haiku))"
AI_MODEL_RELEASE=re.compile(r"\b(?:"+AI_RELEASE_ACTION+r"\b.{0,60}\b"+AI_MODEL_TERM+r"|"+AI_MODEL_TERM+r"\b.{0,60}\b"+AI_RELEASE_ACTION+r")\b",re.I)
AI_COMMERCIAL_ONLY=re.compile(r"\b(?:тариф\w*|подписк\w*|pricing|subscription\w*)\b",re.I)
def ai_release_signal(feed,title,summary):
    if feed.stream!="tech-hardware-software" or feed.id in SPECIALIZED_FEED_STREAMS:
        return False
    if OFFER_AD.search(title+" "+summary) or AI_COMMERCIAL_ONLY.search(title):
        return False
    if radar.count_phrases(radar.normalized_haystack(title,summary),feed.exclude_keywords):
        return False
    return bool(AI_PROVIDER.search(title) and AI_MODEL_RELEASE.search(title))
def feed_stream(feed):
    # The same routing applies to editor selection, source links and diagnostics.
    return SPECIALIZED_FEED_STREAMS.get(feed.id,feed.stream)
# Recover specific topics mentioned by general technology publishers, also
# for public rows retained from the existing conditional cache. Do not route
# unrelated stories on generic technology keywords or publisher name alone.
from source_topics import title_topic

def specific_topic(row):
    official=SPECIALIZED_FEED_STREAMS.get(row.get("feed_id"))
    if official: return official
    return title_topic(row.get("title",""),row.get("stream"),row.get("source_name",""))

def public_candidate(row):
    try: public_url(row["url"])
    except (ValueError,TypeError): return False
    return True
def parse_with_stats(feed,body,now,public_rows=None):
    rows=[]
    offers=[]
    stats={"undated":0,"filtered":0,"invalid":0,"future":0,"public_excluded":0,"public_noncanonical":0}
    for node in radar.feed_nodes(ET.fromstring(body)):
        title=radar.clean_text(radar.text_of(node,("title",)),240)
        url=canonical(radar.clean_text(radar.link_of(node),1000))
        kind,raw_date=next(((key,value) for key in ("pubDate","published","date","updated") if (value:=radar.text_of(node,(key,)))),("",""))
        dt=radar.parse_date(raw_date,None)
        if not title or not url:
            stats["invalid"]+=1
            continue
        if dt is None:
            stats["undated"]+=1
            continue
        if dt>now+timedelta(minutes=5):
            stats["future"]+=1
            continue
        summary=radar.clean_text(radar.text_of(node,("description","summary","content")),300)
        if offer_review_signal(feed,title,summary,url):
            offers.append({"title":title,"url":url,"published":dt.isoformat(),"date_kind":kind,"feed_id":feed.id,"source_name":feed.title,"stream":"deals"})
        rel=radar.relevance_score(feed,title,summary)
        ai_release=ai_release_signal(feed,title,summary)
        stream=SPECIALIZED_FEED_STREAMS.get(feed.id) or ("ai" if ai_release else radar.classify(feed,title,summary))
        row={"title":title,"url":url,"published":dt.isoformat(),"date_kind":kind,"excerpt":summary,"feed_id":feed.id,"publisher_id":feed.publisher_id,"source_name":feed.title,"source_class":feed.source_class,"stream":stream}
        # The discovery lane keeps source editorial links even if they fail our
        # personalization threshold. Explicit source exclusions and ad rules
        # still apply; neither missing relevance nor popularity implies spam.
        excluded=radar.count_phrases(radar.normalized_haystack(title,summary),feed.exclude_keywords)
        if excluded or OFFER_AD.search(title+" "+summary):
            stats["public_excluded"]+=1
        elif not public_candidate(row):
            stats["public_noncanonical"]+=1
        elif public_rows is not None:
            public_rows.append({key:row[key] for key in ("title","url","published","feed_id","source_name","stream")})
        if rel<feed.min_relevance_score and not ai_release:
            stats["filtered"]+=1
            continue
        rows.append(dict(row,score=radar.item_score(feed,title,summary,dt,now)))
    return rows,offers,stats

def parse(feed,body,now):
    rows,_,stats=parse_with_stats(feed,body,now)
    return rows,stats["undated"]
def fetch(feed,prior,now,timeout=FIRST_TIMEOUT):
    headers={"User-Agent":USER_AGENT}
    started=time.monotonic(); phase="connect"; received=0
    fingerprint=hashlib.sha256(("v6-verified-publisher-canonicalization:"+repr(feed)).encode()).hexdigest()
    if prior.get("url")==feed.url and prior.get("fingerprint")==fingerprint and isinstance(prior.get("items"),list) and isinstance(prior.get("public_items"),list):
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
                    phase="body"
                    expected=response.headers.get("Content-Length")
                    expected=int(expected) if expected and expected.isdecimal() and not response.headers.get("Transfer-Encoding") else None
                    if expected is not None and expected>MAX_BYTES: raise ValueError("feed exceeds response cap")
                    # An idle socket timeout alone allows a server to drip bytes indefinitely.
                    # Check elapsed time per chunk; one blocking read can extend the deadline
                    # by at most the socket timeout (plus platform DNS/connect behavior).
                    chunks=[]
                    while True:
                        if time.monotonic()-started>2*timeout: raise TimeoutError("feed elapsed budget")
                        chunk=response.read1(min(65536,MAX_BYTES+1-received))
                        if not chunk: break
                        chunks.append(chunk);received+=len(chunk)
                        if received>MAX_BYTES: raise ValueError("feed exceeds response cap")
                    if expected is not None and received!=expected: raise http.client.IncompleteRead(b"",expected-received)
                    body=b"".join(chunks);phase="parse"
                    public_rows=[]
                    rows,offers,stats=parse_with_stats(feed,body,now,public_rows)
                    state={"url":feed.url,"fingerprint":fingerprint,"etag":response.headers.get("ETag"),"last_modified":response.headers.get("Last-Modified"),"items":rows,"public_items":public_rows,"offers":offers,**stats}
                    return state,{"feed":feed.id,"status":"200","items":len(rows),"public_items":len(public_rows),"offer_signals":len(offers),**stats,"bytes":len(body)}
            except urllib.error.HTTPError as error:
                if error.code==304 and prior.get("url")==feed.url and prior.get("fingerprint")==fingerprint and "items" in prior and "public_items" in prior:
                    error.close()
                    return prior,{"feed":feed.id,"status":"304","items":len(prior["items"]),"public_items":len(prior.get("public_items",[])),"offer_signals":len(prior.get("offers",[])),**{k:prior.get(k,0) for k in ("undated","filtered","invalid","future","public_excluded","public_noncanonical")},"bytes":0}
                error.close()
                raise
            except urllib.error.URLError as error:
                if isinstance(error.reason,ssl.SSLCertVerificationError) and i+1<len(contexts): continue
                raise
    except (OSError,ValueError,ET.ParseError,urllib.error.URLError,http.client.HTTPException) as error:
        # Never use partial bodies or cached failed-feed rows. Only transport
        # interruptions are retryable, not an HTTP denial or an invalid feed.
        root=getattr(error,"reason",error)
        retryable=isinstance(root,(TimeoutError,ConnectionResetError,ConnectionAbortedError,http.client.IncompleteRead,http.client.RemoteDisconnected))
        info={"feed":feed.id,"status":"failed","error":type(error).__name__,"phase":phase,"received_bytes":received,"retryable":retryable,"items":0,"bytes":0}
        if isinstance(error,urllib.error.HTTPError): info["http_status"]=error.code
        return prior,info
    return prior,{"feed":feed.id,"status":"failed","error":"TLS","items":0,"bytes":0}

def fetch_queued(feeds,cache,now,timeout=FIRST_TIMEOUT):
    # Stable input order, work-conserving healthy queue, then a smaller recovery
    # wave for interrupted transfers only. One final outcome per source.
    started=time.monotonic()
    def attempt(feed,seconds,queued):
        began=time.monotonic()
        result,info=fetch(feed,cache.get(feed.id,{}),now,seconds)
        return result,dict(info,queue_ms=round((began-queued)*1000),elapsed_ms=round((time.monotonic()-began)*1000),attempts=1)
    with ThreadPoolExecutor(max_workers=FIRST_WORKERS) as pool:
        results=list(pool.map(lambda f:attempt(f,timeout,started),feeds))
    recover=[(i,feed) for i,feed in enumerate(feeds) if results[i][1].get("retryable") and results[i][1]["status"]=="failed"]
    if recover:
        queued=time.monotonic()
        with ThreadPoolExecutor(max_workers=RETRY_WORKERS) as pool:
            retried=list(pool.map(lambda pair:attempt(pair[1],max(timeout,RETRY_TIMEOUT),queued),recover))
        for (i,_),(state,info) in zip(recover,retried):
            initial=results[i][1]
            results[i]=(state,dict(info,attempts=2,first_error=initial.get("error"),first_phase=initial.get("phase"),first_received_bytes=initial.get("received_bytes",0),
                queue_ms=initial["queue_ms"]+info["queue_ms"],elapsed_ms=initial["elapsed_ms"]+info["elapsed_ms"]))
    return results

def observed_health(feed,prior,state,info,now):
    """Record only observed checks in the existing cache, never infer an older success."""
    previous=prior.get("health",{}) if prior.get("url")==feed.url else {}
    if not isinstance(previous,dict): previous={}
    last=previous.get("last_success_at")
    try:
        parsed=datetime.fromisoformat(last)
        last=parsed.isoformat() if parsed.tzinfo is not None and parsed<=now else None
    except (TypeError,ValueError): last=None
    count=previous.get("observed_consecutive_failures",0)
    if type(count) is not int or count<0: count=0
    if info["status"] in {"200","304"}:
        last,count=now.isoformat(),0
    else:
        count+=1
    health={"last_success_at":last,"observed_consecutive_failures":count}
    return dict(state,url=feed.url,health=health),dict(info,**health)
def original_title(row):
    return " ".join(unicodedata.normalize("NFC",row["title"]).casefold().split())
def same_event(a,b):
    return a["stream"]==b["stream"] and a["published"][:10]==b["published"][:10] and a["publisher_id"]!=b["publisher_id"] and original_title(a)==original_title(b)
def group_fresh(rows,now,hours,seen=None):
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
    return fresh,groups

def select_groups(groups,limit):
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
    return selected

def shortlist(rows,now,hours,limit,seen=None):
    fresh,groups=group_fresh(rows,now,hours,seen)
    return select_groups(groups,limit),len(fresh),len(groups)
def read_json(path,default):
    if not path.exists(): return default
    return json.loads(path.read_text(encoding="utf-8"))
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
def fresh_public_rows(rows,now,hours,seen):
    # No editorial event clustering or publisher cap: distinct canonical
    # publisher links are independently useful for discovery.
    cutoff=now-timedelta(hours=hours)
    eligible=[]
    for row in rows:
        try: dt=datetime.fromisoformat(row["published"])
        except (ValueError,TypeError): continue
        if cutoff<=dt<=now+timedelta(minutes=5) and (row["url"] not in seen or row["published"][:10]>seen[row["url"]]):
            eligible.append(row)
    return eligible
def collect(feeds_path,cache_path,output_path,now,hours=36,limit=25,timeout=8):
    feeds,defaults=radar.load_config(feeds_path)
    cache=read_json(cache_path,{})
    # Prior editions are the published source memory; rejected/unfinished candidates remain eligible.
    seen={}; seen_links={}
    for ed in read_json(ROOT/"data/editions.json",{"editions":[]})["editions"]:
        if ed["mode"]=="pilot": continue
        for link in ed.get("source_links",[]):
            key=canonical(link["url"]);seen_links[key]=max(seen_links.get(key,""),link["source_date"])
        for ev in ed["events"]:
            for source in ev["sources"]:
                key=canonical(source["url"]);seen[key]=max(seen.get(key,""),ev["date"])
    collection_started=time.monotonic()
    results=fetch_queued(feeds,cache,now,timeout)
    fetch_elapsed_ms=round((time.monotonic()-collection_started)*1000)
    results=[observed_health(feed,cache.get(feed.id,{}),*result,now) for feed,result in zip(feeds,results)]
    state={feed.id:result[0] for feed,result in zip(feeds,results)}
    coverage=[r[1] for r in results]
    rows=[dict(row,stream=specific_topic(row),score=radar.item_score(feed,row["title"],row["excerpt"],datetime.fromisoformat(row["published"]),now)) for feed,(new,info) in zip(feeds,results) if info["status"] in {"200","304"} for row in new.get("items",[])]
    print_status={kind:sum(c["status"]==kind for c in coverage) for kind in ("200","304","failed")}
    fresh,groups=group_fresh(rows,now,hours,seen)
    # Do not let a noncanonical high-ranking representative consume an
    # editorial slot or hide its safe corroborating source.
    publishable=[]
    for group in groups:
        records=[row for row in group["sources"] if public_candidate(row)]
        if records:
            publishable.append(dict(group,representative=records[0],sources=records))
    publishable.sort(key=lambda group:(-group["representative"]["rank"],group["representative"]["url"]))
    selected=select_groups(publishable,limit)
    nfresh,ngroups=len(fresh),len(groups)
    public_rows=[row for new,info in results if info["status"] in {"200","304"} for row in new.get("public_items",[])]
    public_fresh=fresh_public_rows(public_rows,now,hours,seen_links)
    public_counts=Counter(row["feed_id"] for row in public_fresh)
    fresh_counts=Counter(row["feed_id"] for row in fresh)
    group_counts=Counter(group["representative"]["stream"] for group in groups)
    for feed,info in zip(feeds,coverage):
        info.update(stream=feed_stream(feed),fresh=fresh_counts[feed.id],public_fresh=public_counts[feed.id])
    offers=[row for new,info in results if info["status"] in {"200","304"} for row in new.get("offers",[]) if now-timedelta(hours=hours)<=datetime.fromisoformat(row["published"])<=now+timedelta(minutes=5) and (row["url"] not in seen or row["published"][:10]>seen[row["url"]])]
    save(cache_path,state)
    save(output_path,{"checked_at":now.isoformat(),"lookback_hours":hours,"coverage":{"configured":len(feeds),"fetch_elapsed_ms":fetch_elapsed_ms,**print_status,"bytes":sum(c.get("bytes",0) for c in coverage),"fresh":nfresh,"groups":ngroups,"public_fresh":len(public_fresh),"editorial_public_groups":len(publishable),"sources":coverage,"groups_by_stream":dict(group_counts)},"candidates":selected,"source_groups":public_fresh,"offers":offers})
    print(json.dumps({"coverage":print_status,"fresh":nfresh,"groups":ngroups,"candidates":len(selected)}))
def groups_to_records(groups):
    records=[]
    for group in groups:
        # Unpublishable representative (e.g. private query) must not suppress a safe corroborating link.
        for row in [group["representative"],*group["sources"]]:
            try: public_url(row["url"])
            except (ValueError,TypeError): continue
            records.append(row);break
    return records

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
    def public_link(row):
        try: link=public_url(row["url"])
        except (ValueError,TypeError): return None
        stream=row.get("stream")
        if stream not in EDITION_STREAMS and stream!="deals": return None
        return {"title":row["title"][:240],"url":link,"source_name":row["source_name"][:120],"source_date":row["published"][:10],"stream":specific_topic(row)}
    links=[]; seen_urls=set(); valid_link_count=0
    for row in sorted(data.get("source_groups",[]),key=lambda row:(datetime.fromisoformat(row["published"]),row["url"]),reverse=True):
        item=public_link(row)
        if item:
            valid_link_count+=1
            if item["url"] not in seen_urls:
                links.append(item);seen_urls.add(item["url"])
    # The source-links limit is independent of the editorial shortlist and publisher cap.
    offers=[]; seen_urls=set()
    for row in sorted(data.get("offers",[]),key=lambda row:(row["published"],row["url"]),reverse=True):
        item=public_link(row)
        if item and item["url"] not in seen_urls:
            offers.append(item);seen_urls.add(item["url"])
    source_outcomes=[]; stream_outcomes={}
    for info in coverage.get("sources",[]):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,80}",info.get("feed","")) or info.get("status") not in {"200","304","failed"} or info.get("stream") not in EDITION_STREAMS: continue
        item={"feed":info["feed"],"stream":info["stream"],"status":info["status"],**{key:(info.get(key,0) if info["status"]!="failed" else None) for key in ("items","filtered","undated","invalid","future","fresh","offer_signals","public_items","public_fresh","public_excluded","public_noncanonical")}}
        last=info.get("last_success_at")
        try:
            parsed=datetime.fromisoformat(last)
            item["last_success_at"]=parsed.isoformat() if parsed.tzinfo is not None else None
        except (TypeError,ValueError): item["last_success_at"]=None
        count=info.get("observed_consecutive_failures")
        item["observed_consecutive_failures"]=count if type(count) is int and count>=0 else None
        source_outcomes.append(item)
        group=stream_outcomes.setdefault(item["stream"],{"configured":0,"200":0,"304":0,"failed":0,"items":0,"filtered":0,"fresh":0,"offer_signals":0,"public_items":0,"public_fresh":0,"public_excluded":0,"public_noncanonical":0})
        group["configured"]+=1;group[item["status"]]+=1
        for key in ("items","filtered","fresh","offer_signals","public_items","public_fresh","public_excluded","public_noncanonical"): group[key]+=item[key] or 0
    for stream,count in coverage.get("groups_by_stream",{}).items():
        if stream in EDITION_STREAMS: stream_outcomes.setdefault(stream,{})["groups"]=count
    for group in stream_outcomes.values(): group.setdefault("groups",0)
    return {"checked_at":data["checked_at"],"lookback_hours":data["lookback_hours"],"status":"candidate_shortlist_not_editorially_verified","coverage":{**{key:coverage[key] for key in ("configured","200","304","failed","bytes","fresh","groups")},"sources":source_outcomes,"streams":stream_outcomes,"public_fresh":coverage.get("public_fresh",coverage["groups"]),"editorial_public_groups":coverage.get("editorial_public_groups",coverage["groups"])},"omitted_noncanonical_urls":len(data["candidates"])-len(compact),"candidates":compact,"source_links":links,"source_links_eligible":len(links),"source_links_unavailable":max(0,coverage.get("public_fresh",coverage["groups"])-valid_link_count),"source_links_omitted":0,"offer_candidates":offers[:OFFER_REVIEW_LIMIT],"offer_candidates_eligible":len(offers)}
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
