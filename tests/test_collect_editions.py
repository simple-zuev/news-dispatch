from dataclasses import replace
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
from pathlib import Path
import tempfile
import threading
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import collect_editions as c
NOW=datetime(2026,12,24,8,tzinfo=timezone.utc)
RSS=b"""<rss><channel><item><title>Bank news</title><link>https://example.com/a?utm_source=feed&amp;id=1</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>Bank announcement</description></item><item><title>Old news</title><link>https://example.com/old</link><pubDate>Fri, 20 Nov 2026 12:00:00 GMT</pubDate></item><item><title>No date</title><link>https://example.com/undated</link></item><item><title>Future</title><link>https://example.com/future</link><pubDate>Fri, 25 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>"""
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("If-None-Match")=='"stable"':
            self.send_response(304);self.end_headers();return
        self.send_response(200);self.send_header("ETag",'"stable"');self.send_header("Last-Modified","Wed, 23 Dec 2026 22:30:00 GMT");self.end_headers();self.wfile.write(RSS)
class Tests(unittest.TestCase):
    def setUp(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        self.feed=replace(feeds[0],min_relevance_score=0,include_keywords=(),exclude_keywords=())
    def test_conditional_and_absolute_date(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                feed=replace(self.feed,url=f"http://127.0.0.1:{server.server_port}/feed")
                state,first=c.fetch(feed,{},NOW)
                self.assertEqual(first["status"],"200")
                self.assertEqual(first["undated"],1)
                self.assertEqual(len(state["items"]),2)
                state2,second=c.fetch(feed,state,NOW)
                self.assertEqual(second["status"],"304")
                self.assertEqual(second["bytes"],0)
                self.assertEqual(state,state2)
                selected,nfresh,ngroups=c.shortlist(state["items"],NOW,36,25)
                self.assertEqual((len(selected),nfresh,ngroups),(1,1,1))
                self.assertEqual(selected[0]["event"]["url"],"https://example.com/a?id=1")
                self.assertEqual(c.shortlist(state["items"],NOW+timedelta(days=3),36,25)[0],[])
                self.assertEqual(c.shortlist(state["items"],NOW,36,25,seen={"https://example.com/a?id=1":"2026-12-23"})[0],[])
            finally: server.shutdown();t.join()
    def test_url_event_groups(self):
        rows,_=c.parse(self.feed,RSS,NOW)
        item=rows[0]; same=dict(item); same["url"]="https://example.net/same";same["publisher_id"]="other";same["feed_id"]="other"
        group,nfresh,ngroups=c.shortlist([item,item,same],NOW,36,25)
        self.assertEqual((nfresh,ngroups),(3,1))
        self.assertEqual(len(group[0]["sources"]),2)
        other=dict(same,title="Bank news 2.0");self.assertEqual(c.shortlist([item,other],NOW,36,25)[2],2)
        self.assertEqual(len(c.shortlist([item],NOW,36,25,seen={item["url"]:"2026-12-22"})[0]),1)
    def test_single_publisher_cap_not_quota(self):
        rows,_=c.parse(self.feed,RSS,NOW);item=rows[0]
        many=[dict(item,title=f"Separate topic {i}",url=f"https://example.com/{i}") for i in range(10)]
        groups,n,g=c.shortlist(many,NOW,36,25);self.assertEqual((len(groups),n,g),(3,10,10))
    def test_shortlist_preserves_eligible_niche_stream(self):
        rows,_=c.parse(self.feed,RSS,NOW);item=rows[0]
        noisy=[dict(item,title=f"Separate AI update {i}",url=f"https://example.com/ai-{i:02}",publisher_id=f"ai-paper-{i//4}",stream="ai",score=20) for i in range(40)]
        watch=dict(item,title="Watch release",url="https://example.net/watch",publisher_id="watch-editor",stream="watches",score=3)
        edc=dict(item,title="EDC article",url="https://example.net/edc",publisher_id="edc-editor",stream="gear-style-edc",score=2)
        travel=dict(item,title="Trail report",url="https://example.org/trail",publisher_id="travel-editor",stream="travel-outdoors",score=1)
        candidates=noisy+[watch,edc,travel,watch]
        selected,nfresh,ngroups=c.shortlist(candidates,NOW,36,25)
        actual=[g["event"] for g in selected]
        self.assertEqual((len(actual),nfresh,ngroups),(25,44,43))
        self.assertIn(watch["url"],[r["url"] for r in actual])
        self.assertIn(travel["url"],[r["url"] for r in actual])
        self.assertIn(edc["url"],[r["url"] for r in actual])
        self.assertEqual(len({r["url"] for r in actual}),25)
        self.assertTrue(all(sum(r["publisher_id"]==p for r in actual)<=3 for p in {r["publisher_id"] for r in actual}))
        self.assertEqual(c.shortlist(list(reversed(candidates)),NOW,36,25)[0],selected)
        self.assertEqual({g["event"]["stream"] for g in c.shortlist(candidates,NOW,36,2)[0]},{"ai","watches"})
    def test_public_artifact_projection(self):
        rows,_=c.parse(self.feed,RSS,NOW);item=rows[0]
        item["excerpt"]=" ".join(["word"]*50)
        item["private_context"]="DO NOT COPY"
        bad=dict(item,url="https://example.com?token=secret")
        data={"checked_at":NOW.isoformat(),"lookback_hours":36,"coverage":{"configured":2,"200":1,"304":0,"failed":1,"bytes":100,"fresh":2,"groups":2,"sources":[{"private":"not exported"}]},"candidates":[{"event":item,"sources":[item,bad]},{"event":bad,"sources":[bad]}]}
        artifact=c.artifact_projection(data)
        self.assertEqual(len(artifact["candidates"]),1)
        self.assertEqual(artifact["omitted_noncanonical_urls"],1)
        self.assertEqual(len(artifact["candidates"][0]["sources"]),1)
        self.assertLessEqual(len(artifact["candidates"][0]["event"]["excerpt"].split()),20)
        self.assertNotIn("DO NOT COPY",str(artifact))
        self.assertNotIn("token=secret",str(artifact))
        self.assertNotIn("not exported",str(artifact))
    def test_windows_1251_and_ad_filter(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        feed=next(f for f in feeds if f.id=="4pda-news")
        rss=(
            '<?xml version="1.0" encoding="windows-1251"?>'
            '<rss><channel>'
            '<item><title>Обновление прошивки для смартфона</title><link>https://example.com/update</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>Безопасность и производительность.</description></item>'
            '<item><title>Реклама: смартфон по промокоду</title><link>https://example.com/ad</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>Промокод</description></item>'
            '</channel></rss>'
        ).encode("cp1251")
        rows,undated=c.parse(feed,rss,NOW)
        self.assertEqual(undated,0)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["title"],"Обновление прошивки для смартфона")
        self.assertIn("Безопасность",rows[0]["excerpt"])
    def test_new_specialized_topic_routing(self):
        for topic in ("gaming","culture","design-living","travel-outdoors","health-science","watches"):
            self.assertIn(topic,c.radar.STREAMS)
            feed=replace(self.feed,stream=topic)
            self.assertEqual(c.radar.classify(feed,"AI agent OpenAI applied in context","technology research"),topic)
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        watch=next(f for f in feeds if f.id=="worn-and-wound")
        edc=next(f for f in feeds if f.id=="everydaycarry-edc")
        self.assertEqual(watch.stream,"watches")
        self.assertEqual(edc.stream,"gear-style-edc")
        self.assertEqual(c.radar.classify(watch,"AI agents and a chronograph","Watchmaking research"),"watches")
        self.assertGreaterEqual(c.radar.relevance_score(watch,"Mechanical watch release","Automatic watch movement and chronograph"),watch.min_relevance_score)
        self.assertLess(c.radar.relevance_score(watch,"Backpack material design","Gear collaboration and new collection"),watch.min_relevance_score)
    def test_failed_feed_no_new_rows(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            port=server.server_port
        feed=replace(self.feed,url=f"http://127.0.0.1:{port}/failed")
        state,info=c.fetch(feed,{},NOW,timeout=.1)
        self.assertEqual(info["status"],"failed")
        self.assertEqual(info["items"],0)
if __name__=="__main__": unittest.main()
