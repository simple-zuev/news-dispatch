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
        if self.path=="/unsolicited" or self.headers.get("If-None-Match")=='"stable"':
            self.send_response(304);self.end_headers();return
        self.send_response(200);self.send_header("ETag",'"stable"');self.send_header("Last-Modified","Wed, 23 Dec 2026 22:30:00 GMT");self.end_headers();self.wfile.write(RSS)
class Tests(unittest.TestCase):
    def setUp(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        self.feed=replace(feeds[0],min_relevance_score=0,include_keywords=(),exclude_keywords=())
    def test_verified_publisher_tracking_and_https_normalization(self):
        samples = [
            ("https://dtf.ru/gameindustry/123?from=rss&utm_source=rss", "https://dtf.ru/gameindustry/123"),
            ("https://dtf.ru/gameindustry/123?from=rss&id=1", "https://dtf.ru/gameindustry/123?id=1"),
            ("https://example.com/news?from=rss", "https://example.com/news?from=rss"),
            ("https://dtf.ru/news?from=private", "https://dtf.ru/news?from=private"),
            ("http://www.fda.gov/news-events/press-announcements/item", "https://www.fda.gov/news-events/press-announcements/item"),
            ("http://www.fda.gov:80/news", "http://www.fda.gov:80/news"),
            ("http://example.com/news", "http://example.com/news"),
        ]
        for original, expected in samples:
            with self.subTest(original=original): self.assertEqual(c.canonical(original), expected)
        self.assertFalse(c.public_candidate({"url":c.canonical("https://dtf.ru/news?from=rss&token=secret")}))

    def test_currency_alone_is_not_finance_topic(self):
        for title in ("Назад в прошлое за 4 доллара: представлена карта памяти microSD от Asus объемом всего 8 ГБ", "В Россию привезли Subaru Forester с мотором 2,5 л — 8,2 млн рублей"):
            self.assertEqual(c.specific_topic({"stream":"tech-hardware-software","title":title}),"tech-hardware-software")
        for title in ("Банк России снизил ключевую ставку", "Курс доллара вырос", "Рубль укрепился на торгах"):
            self.assertEqual(c.specific_topic({"stream":"tech-hardware-software","title":title}),"finance")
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
    def test_304_requires_matching_complete_public_cache(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                feed=replace(self.feed,url=f"http://127.0.0.1:{server.server_port}/feed")
                state,first=c.fetch(feed,{},NOW)
                self.assertEqual(first["status"],"200")
                self.assertIn("public_items",state)
                corrupted=dict(state)
                corrupted.pop("public_items")
                repaired,second=c.fetch(feed,corrupted,NOW)
                self.assertEqual(second["status"],"200")
                self.assertEqual(repaired["public_items"],state["public_items"])
                _,unsolicited=c.fetch(replace(feed,url=feed.url.replace("/feed","/unsolicited")),corrupted,NOW)
                self.assertEqual(unsolicited["status"],"failed")
                # An obsolete schema must not use validators or infer an empty lane.
                obsolete=dict(corrupted,fingerprint="obsolete")
                new,third=c.fetch(feed,obsolete,NOW)
                self.assertEqual(third["status"],"200")
                self.assertEqual(new["public_items"],state["public_items"])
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
    def test_broad_source_links_are_not_editorial_shortlist(self):
        rows,_=c.parse(self.feed,RSS,NOW);item=rows[0]
        many=[dict(item,title=f"Separate topic {i}",url=f"https://example.com/{i:03}",publisher_id="one") for i in range(146)]
        fresh,groups=c.group_fresh(many+[many[0]],NOW,36)
        selected=c.select_groups(groups,25)
        self.assertEqual((len(fresh),len(groups),len(selected)),(147,146,3))
        data={"checked_at":NOW.isoformat(),"lookback_hours":36,"coverage":{"configured":1,"200":1,"304":0,"failed":0,"bytes":0,"fresh":147,"groups":146,"sources":[]},"candidates":selected,"source_groups":c.groups_to_records(groups)}
        artifact=c.artifact_projection(data)
        self.assertEqual(len(artifact["source_links"]),146)
        self.assertEqual(len(artifact["candidates"]),3)
        self.assertEqual(set(artifact["source_links"][0]),{"title","url","source_name","source_date","stream"})
        self.assertEqual(artifact["source_links"][0]["source_date"],"2026-12-23")
        self.assertEqual(artifact["source_links"],c.artifact_projection(dict(data,source_groups=list(reversed(data["source_groups"]))))["source_links"])
        expanded=many+[dict(item,title=f"extra {i}",url=f"https://example.com/extra{i}") for i in range(10)]
        broad=c.artifact_projection(dict(data,source_groups=expanded))
        self.assertEqual((len(broad["source_links"]),broad["source_links_eligible"],broad["source_links_omitted"]),(156,156,0))
    def test_source_link_public_projection_and_coverage(self):
        rows,_=c.parse(self.feed,RSS,NOW);item=rows[0]
        bad=dict(item,url="https://example.com?token=secret",private_context="secret")
        coverage={"configured":2,"200":1,"304":0,"failed":1,"bytes":100,"fresh":1,"groups":1,"groups_by_stream":{item["stream"]:1},"sources":[{"feed":"published","stream":item["stream"],"status":"200","items":2,"fresh":1,"filtered":4,"private":"secret"},{"feed":"failed","stream":item["stream"],"status":"failed","error":"private secret"}]}
        artifact=c.artifact_projection({"checked_at":NOW.isoformat(),"lookback_hours":36,"coverage":coverage,"candidates":[],"source_groups":[item,bad,item]})
        self.assertEqual(len(artifact["source_links"]),1)
        self.assertNotIn("secret",str(artifact))
        self.assertEqual(artifact["coverage"]["sources"][1]["filtered"],None)
        self.assertEqual(artifact["coverage"]["streams"][item["stream"]]["filtered"],4)
        self.assertEqual(artifact["coverage"]["streams"][item["stream"]]["failed"],1)
        specific=dict(item,feed_id="bambu-lab-blog",source_name="B"*160)
        a=c.artifact_projection({"checked_at":NOW.isoformat(),"lookback_hours":36,"coverage":coverage,"candidates":[],"source_groups":[specific]})
        self.assertEqual(a["source_links"][0]["stream"],"3d-printing")
        self.assertEqual(len(a["source_links"][0]["source_name"]),120)
    def test_independent_public_lane_excludes_ads_private_urls_and_hard_noise(self):
        from unittest.mock import patch
        feed=replace(self.feed,min_relevance_score=.99,include_keywords=("rare keyword",),exclude_keywords=("sports",))
        items=[
            ("Unbiased source article","https://example.com/public","An interesting but unmatched topic"),
            ("Advertisement: coupon","https://example.com/ad","Sponsored"),
            ("Sport news","https://example.com/sport","Sports"),
            ("Private query","https://example.com/private?token=secret","Unmatched"),
        ]
        payload=("<rss><channel>"+"".join(
            f"<item><title>{title}</title><link>{url}</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>{desc}</description></item>"
            for title,url,desc in items)+"</channel></rss>").encode()
        public=[]
        editorial,offers,stats=c.parse_with_stats(feed,payload,NOW,public)
        self.assertEqual(editorial,[])
        self.assertEqual(offers,[])
        self.assertEqual(stats["filtered"],4)
        self.assertEqual(stats["public_excluded"],2)
        self.assertEqual(stats["public_noncanonical"],1)
        self.assertEqual([r["url"] for r in public],["https://example.com/public"])
        self.assertNotIn("excerpt",public[0])
        with tempfile.TemporaryDirectory() as directory:
            directory=Path(directory)
            cache=directory/"cache.json";out=directory/"out.json"
            state={"items":editorial,"public_items":public,"offers":offers}
            info={"feed":feed.id,"status":"200","items":0,"public_items":1,**stats,"bytes":len(payload)}
            with patch.object(c.radar,"load_config",return_value=([feed],{})), patch.object(c,"fetch",return_value=(state,info)) as fetch:
                c.collect(directory/"unused",cache,out,NOW)
                fetch.assert_called_once()
            artifact=c.artifact_projection(c.read_json(out,{}))
            self.assertEqual(artifact["candidates"],[])
            self.assertEqual([row["url"] for row in artifact["source_links"]],["https://example.com/public"])
            self.assertEqual(artifact["coverage"]["sources"][0]["public_fresh"],1)
            self.assertEqual(artifact["coverage"]["sources"][0]["filtered"],4)
            self.assertNotIn("secret",str(artifact))
    def test_specialized_routing_preserved_before_shortlist(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        generic=c.parse(self.feed,RSS,NOW)[0][0]
        rows=[]
        for fid,stream in (("bambu-lab-blog","3d-printing"),("home-assistant-blog","home-lab")):
            feed=replace(next(f for f in feeds if f.id==fid),min_relevance_score=0,include_keywords=(),exclude_keywords=())
            public=[]
            selected,_,_=c.parse_with_stats(feed,RSS.replace(b"example.com/a",fid.encode()+b".com/a"),NOW,public)
            self.assertEqual(selected[0]["stream"],stream)
            self.assertEqual(public[0]["stream"],stream)
            self.assertEqual(c.feed_stream(feed),stream)
            # Lowest ranking, still eligible through diversity pass.
            rows.append(dict(selected[0],score=0))
        many=[dict(generic,title=f"AI item {i}",stream="ai",publisher_id=f"ai-{i}",url=f"https://example.net/{i}",score=20) for i in range(30)]
        candidates,_,_=c.shortlist(many+rows,NOW,36,3)
        self.assertEqual({group["event"]["stream"] for group in candidates},{"ai","3d-printing","home-lab"})
    def test_broad_technology_ai_model_release_can_reach_editor(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        for fid,positive in (("4pda-news","DeepSeek выпустила новую языковую модель"),("ixbt-news","OpenAI выпустила новый GPT")):
            feed=next(f for f in feeds if f.id==fid)
            self.assertLess(c.radar.relevance_score(feed,positive,"Новая модель"),feed.min_relevance_score)
            items=[
                (positive,"Новая модель"),
                ("DeepSeek обсудили на конференции","Новая информация"),
                ("Реклама: "+positive,"Партнёрский материал"),
                ("OpenAI представила новый тариф на GPT","Коммерческая новость"),
            ]
            payload=("<rss><channel>"+"".join(
                f"<item><title>{title}</title><link>https://example.com/{i}</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>{desc}</description></item>"
                for i,(title,desc) in enumerate(items))+"</channel></rss>").encode()
            public=[]
            candidates,_,stats=c.parse_with_stats(feed,payload,NOW,public)
            self.assertEqual([(r["title"],r["stream"]) for r in candidates],[(positive,"ai")])
            self.assertEqual(stats["filtered"],3)
            self.assertEqual(public[0]["stream"],"ai")
            excluded=replace(feed,exclude_keywords=("модель","gpt"))
            self.assertFalse(c.ai_release_signal(excluded,positive,"Новая модель"))
            self.assertFalse(c.ai_release_signal(feed,"OpenAI и DeepSeek", "OpenAI выпустила модель"))
            self.assertFalse(c.ai_release_signal(feed,"Google announced a new Pixel model","Specs"))
            self.assertFalse(c.ai_release_signal(feed,"Google released Gemini app","App features"))
            self.assertTrue(c.ai_release_signal(feed,"Anthropic released Claude Opus 5.6","New model"))
            self.assertTrue(c.ai_release_signal(feed,"Google releases Gemini 3","New model"))
    def test_source_links_keep_all_and_prefer_actual_timestamp_not_url(self):
        base=c.parse(self.feed,RSS,NOW)[0][0]
        rows=[dict(base,url=f"https://example.com/z{i:03}",published="2026-12-24T05:00:00+00:00") for i in range(150)]
        last=dict(base,url="https://example.com/aaa",published="2026-12-24T07:59:00+00:00")
        rows.append(last)
        data={"checked_at":NOW.isoformat(),"lookback_hours":36,"coverage":{"configured":1,"200":1,"304":0,"failed":0,"bytes":0,"fresh":0,"groups":0,"public_fresh":151},"candidates":[],"source_groups":rows}
        artifact=c.artifact_projection(data)
        self.assertEqual(len(artifact["source_links"]),151)
        self.assertEqual(artifact["source_links"][0]["url"],last["url"])
        self.assertEqual(artifact["source_links_omitted"],0)
        self.assertEqual(artifact["source_links_unavailable"],0)
    def test_broad_lane_preserves_all_links_and_topics(self):
        base=c.parse(self.feed,RSS,NOW)[0][0]
        crowded=[dict(base,stream="moscow-city",title=f"Новость Москвы {i}",url=f"https://example.com/city{i:03}",published="2026-12-24T07:59:00+00:00") for i in range(160)]
        small=[dict(base,stream="watches",title="Watch design",url="https://example.com/watch",published="2026-12-23T12:00:00+00:00"),dict(base,stream="tech-hardware-software",title="Апгрейд: DOOM 3 портировали на трёхмерный принтер",url="https://example.com/printing",published="2026-12-23T13:00:00+00:00"),dict(base,stream="tech-hardware-software",title="Home Assistant: новая интеграция",url="https://example.com/ha",published="2026-12-23T14:00:00+00:00")]
        data={"checked_at":NOW.isoformat(),"lookback_hours":36,"coverage":{"configured":1,"200":1,"304":0,"failed":0,"bytes":0,"fresh":0,"groups":0,"public_fresh":163},"candidates":[],"source_groups":crowded+small}
        artifact=c.artifact_projection(data)
        self.assertEqual(len(artifact["source_links"]),163)
        self.assertEqual({r["stream"] for r in artifact["source_links"]},{"moscow-city","watches","3d-printing","home-lab"})
        self.assertEqual(artifact["source_links"],c.artifact_projection(dict(data,source_groups=list(reversed(data["source_groups"]))))["source_links"])
        self.assertEqual(artifact["source_links_omitted"],0)
        self.assertEqual(artifact["source_links"][0]["source_date"],"2026-12-24")
        self.assertEqual(artifact["source_links"][ -1]["source_date"],"2026-12-23")
    def test_city_publisher_does_not_imply_city_subject(self):
        self.assertEqual(c.specific_topic({"stream":"finance","source_name":"Коммерсантъ","title":"Губернатор рассказал о восстановительных работах в Дудинке"}),"general")
        self.assertEqual(c.specific_topic({"stream":"finance","source_name":"РБК","title":"Банк России снизил ключевую ставку"}),"finance")
        self.assertEqual(c.specific_topic({"stream":"moscow-city","title":"Школьник в Хабаровском крае угнал автомобиль"}),"general")
        self.assertEqual(c.specific_topic({"stream":"moscow-city","title":"Юлия Савичева призналась, что не любит фильмы о Гарри Поттере"}),"culture")
        self.assertEqual(c.specific_topic({"stream":"moscow-city","title":"Московские библиотеки откроют новые выставки"}),"moscow-city")
        self.assertEqual(c.specific_topic({"stream":"moscow-city","title":"У северных Курил произошло землетрясение"}),"science-discovery")
        self.assertEqual(c.specific_topic({"stream":"tech-hardware-software","title":"Энтузиаст превратил Xbox Series S в портативную консоль"}),"gaming")
    def test_offer_review_route_is_separate_and_narrow(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        feed=next(f for f in feeds if f.id=="3dnews")
        items=[
            ("Распродажа ноутбука: скидка 20%","https://3dnews.ru/news/123","Срок уточнить"),
            ("Реклама: скидка 50%","https://3dnews.ru/news/124","Партнёрский материал"),
            ("Распродажа: скидка 30%","https://example.com/redirect","Affiliate"),
            ("Распродажа ноутбука","https://3dnews.ru/news/125","Не указана скидка"),
            ("Скидка 20%","https://3dnews.ru/news/126?token=secret","Срок уточнить"),
        ]
        payload=("<rss><channel>"+"".join(f"<item><title>{title}</title><link>{url}</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>{desc}</description></item>" for title,url,desc in items)+"</channel></rss>").encode()
        news,offers,stats=c.parse_with_stats(feed,payload,NOW)
        self.assertEqual(news,[])
        self.assertEqual(stats["filtered"],5)
        self.assertEqual([o["url"] for o in offers],["https://3dnews.ru/news/123"])
        self.assertEqual(offers[0]["stream"],"deals")
        self.assertFalse(c.offer_review_signal(replace(feed,id="other"),items[0][0],items[0][2],items[0][1]))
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
    def test_ixbt_articles_shared_publisher_and_ad_exclusion(self):
        feeds,_=c.radar.load_config(ROOT/"sources/feeds.json")
        news=next(f for f in feeds if f.id=="ixbt-news")
        article=next(f for f in feeds if f.id=="ixbt-articles")
        self.assertEqual(news.publisher_id,article.publisher_id)
        self.assertEqual(news.url,"https://www.ixbt.com/export/news/rss.xml")
        self.assertEqual(article.url,"https://www.ixbt.com/export/articles/rss.xml")
        self.assertNotEqual(news.url,article.url)
        xml=("<rss><channel>"+"".join(
            f"<item><title>{title}</title><link>https://www.ixbt.com/review/{i}</link><pubDate>Wed, 23 Dec 2026 22:30:00 GMT</pubDate><description>Практическое тестирование</description></item>"
            for i,title in enumerate(("Обзор SSD","Обзор роутера","Обзор смартфона","Обзор ноутбука","Реклама: обзор ноутбука")))+"</channel></rss>").encode()
        rows,_,stats=c.parse_with_stats(article,xml,NOW)
        self.assertEqual((len(rows),stats["filtered"]),(4,1))
        news_item=dict(rows[0],feed_id=news.id,url="https://www.ixbt.com/news/a",title="New SSD release")
        selected,_,groups=c.shortlist(rows+[news_item],NOW,36,25)
        self.assertEqual((groups,len(selected)),(5,3))
    def test_observed_health_across_normal_collections(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            directory=Path(directory); cache=directory/"cache.json"; output=directory/"out.json"
            feed=self.feed; prior={}
            # Use normal collect and its persisted cache; never call an extra health endpoint.
            with patch.object(c.radar,"load_config",return_value=([feed],{})):
                for offset,status,expected_last,expected_count in (
                    (0,"failed",None,1), (1,"200",(NOW+timedelta(days=1)).isoformat(),0),
                    (2,"304",(NOW+timedelta(days=2)).isoformat(),0),
                    (3,"failed",(NOW+timedelta(days=2)).isoformat(),1),
                    (4,"failed",(NOW+timedelta(days=2)).isoformat(),2),
                    (5,"200",(NOW+timedelta(days=5)).isoformat(),0)):
                    ts=NOW+timedelta(days=offset)
                    def fake_fetch(_feed,prior,_now,_timeout):
                        return prior,{"feed":feed.id,"status":status,"items":0,"bytes":0}
                    with patch.object(c,"fetch",side_effect=fake_fetch) as check:
                        c.collect(directory/"unused.json",cache,output,ts)
                        check.assert_called_once()
                    data=c.read_json(output,{})
                    artifact=c.artifact_projection(data)
                    source=artifact["coverage"]["sources"][0]
                    self.assertEqual(source["last_success_at"],expected_last)
                    self.assertEqual(source["observed_consecutive_failures"],expected_count)
                    self.assertEqual(artifact["checked_at"],ts.isoformat())
                    if status=="failed":self.assertIsNone(source["fresh"])
            # A replaced URL must not inherit the previous endpoint's health evidence.
            prior=c.read_json(cache,{})[feed.id]
            changed=replace(feed,url="https://example.net/replaced")
            _,info=c.observed_health(changed,prior,{}, {"status":"failed"}, NOW+timedelta(days=6))
            self.assertEqual((info["last_success_at"],info["observed_consecutive_failures"]),(None,1))
    def test_queue_retries_only_transient_failures_once(self):
        from unittest.mock import patch
        feeds=[replace(self.feed,id=f"fixture-{i}") for i in range(4)]
        counts={}
        def fake_fetch(feed,prior,now,timeout):
            counts[feed.id]=counts.get(feed.id,0)+1
            if feed.id=="fixture-0" or (feed.id=="fixture-1" and counts[feed.id]==2):
                info={"feed":feed.id,"status":"200","items":0,"bytes":0}
            else:
                info={"feed":feed.id,"status":"failed","items":0,"bytes":0,
                      "retryable":feed.id in {"fixture-1","fixture-3"}}
            return {},info
        with patch.object(c,"fetch",side_effect=fake_fetch):
            results=c.fetch_queued(feeds,{},NOW,timeout=8)
        self.assertEqual(counts,{"fixture-0":1,"fixture-1":2,"fixture-2":1,"fixture-3":2})
        self.assertEqual([x[1]["status"] for x in results],["200","200","failed","failed"])
        self.assertEqual([x[1]["attempts"] for x in results],[1,2,1,2])
        self.assertTrue(all(x[1]["queue_ms"]>=0 and x[1]["elapsed_ms"]>=0 for x in results))

    def test_partial_http_body_is_not_a_valid_feed(self):
        class Partial(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200);self.send_header("Content-Length",str(len(RSS)+20))
                self.end_headers();self.wfile.write(RSS)
        with ThreadingHTTPServer(("127.0.0.1",0),Partial) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                feed=replace(self.feed,url=f"http://127.0.0.1:{server.server_port}/feed")
                state,info=c.fetch(feed,{},NOW)
                self.assertEqual(info["status"],"failed")
                self.assertTrue(info["retryable"])
                self.assertEqual(info["phase"],"body")
                self.assertEqual(info["received_bytes"],len(RSS))
                self.assertFalse(state.get("items"))
            finally: server.shutdown();t.join()

    def test_failed_feed_no_new_rows(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            port=server.server_port
        feed=replace(self.feed,url=f"http://127.0.0.1:{port}/failed")
        state,info=c.fetch(feed,{},NOW,timeout=.1)
        self.assertEqual(info["status"],"failed")
        self.assertEqual(info["items"],0)
class CollectionGuardTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,25,6,tzinfo=timezone.utc)
        self.sha="a"*40
        self.run={"id":21,"status":"completed","conclusion":"success","head_branch":"main",
                  "head_sha":self.sha,"event":"schedule",
                  "created_at":"2026-12-25T05:35:00Z","run_started_at":"2026-12-25T05:35:05Z"}
        self.artifact={"name":"edition-shortlist","expired":False,"size_in_bytes":4000,
                       "created_at":"2026-12-25T05:36:00Z","expires_at":"2026-12-27T05:36:00Z"}
    def decide(self,runs=None,artifact=None,editions=None,live_sha=None,now=None):
        import guard_edition_collection as g
        return g.skip_reason(now or self.now,editions or [],self.sha,live_sha or self.sha,22,
                             runs if runs is not None else [self.run],
                             lambda run_id: [artifact if artifact is not None else self.artifact])
    def test_prior_same_day_success_reuses_live_artifact(self):
        self.assertIn("21",self.decide())
    def test_no_matching_run_collector_proceeds(self):
        self.assertIsNone(self.decide(runs=[]))
    def test_published_edition_or_obsolete_commit_does_not_collect(self):
        self.assertIn("published",self.decide(editions=[{"date":"2026-12-25","mode":"reviewed"}]))
        self.assertIn("published",self.decide(editions=[{"date":"2026-12-25","mode":"no-news"}]))
        self.assertIn("obsolete",self.decide(live_sha="b"*40))
        self.assertIsNone(self.decide(runs=[],editions=[{"date":"2026-12-25","mode":"pilot"}]))
    def test_unqualified_runs_do_not_skip(self):
        for run in (dict(self.run,head_sha="b"*40),dict(self.run,conclusion="failure"),
                    dict(self.run,head_branch="other"),dict(self.run,event="push"),
                    dict(self.run,created_at="2026-12-24T05:35:00Z"),
                    dict(self.run,run_started_at="2026-12-24T05:35:00Z"),
                    dict(self.run,id=22),dict(self.run,status="queued",conclusion=None)):
            with self.subTest(run=run):
                self.assertIsNone(self.decide(runs=[run]))
    def test_stale_expired_or_missing_artifact_does_not_skip(self):
        import guard_edition_collection as g
        for artifact in (dict(self.artifact,expired=True),dict(self.artifact,size_in_bytes=0),
                         dict(self.artifact,expires_at="2026-12-25T05:40:00Z"),
                         dict(self.artifact,created_at="2026-12-24T05:36:00Z"),
                         dict(self.artifact,name="another-artifact")):
            with self.subTest(artifact=artifact):
                self.assertIsNone(self.decide(artifact=artifact))
        self.assertIsNone(g.skip_reason(self.now,[],self.sha,self.sha,22,[self.run],lambda run_id: []))
    def test_moscow_day_boundary(self):
        # 21:10 UTC on 24 Dec is already 25 Dec in Moscow.
        now=datetime(2026,12,24,21,30,tzinfo=timezone.utc)
        run=dict(self.run,created_at="2026-12-24T21:10:00Z",run_started_at="2026-12-24T21:10:01Z")
        artifact=dict(self.artifact,created_at="2026-12-24T21:12:00Z")
        self.assertIn("21",self.decide(runs=[run],artifact=artifact,now=now))
    def test_unsettled_prior_runner_fails_closed(self):
        with self.assertRaises(RuntimeError):
            self.decide(runs=[dict(self.run,status="in_progress",conclusion=None)])
    def test_cli_writes_skip_and_fails_closed_on_incomplete_api(self):
        import guard_edition_collection as g
        import io,json,os
        from unittest.mock import patch
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls,tz=None):
                return datetime(2026,12,25,6,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/"data").mkdir()
            (root/"data/editions.json").write_text('{"editions":[]}')
            output=root/"github_output"
            env={"GITHUB_REPOSITORY":"example/news-dispatch","GITHUB_SHA":self.sha,
                 "GITHUB_RUN_ID":"22","GH_TOKEN":"example-test-only","GITHUB_OUTPUT":str(output)}
            def answer(data):
                return io.BytesIO(json.dumps(data).encode())
            with patch.dict(os.environ,env),patch.object(g,"ROOT",root),patch.object(g,"datetime",FrozenDatetime),patch.object(g,"urlopen",side_effect=[
                answer({"object":{"sha":self.sha}}),
                answer({"total_count":1,"workflow_runs":[self.run]}),
                answer({"total_count":1,"artifacts":[self.artifact]}),
            ]) as api:
                g.main()
                self.assertEqual(output.read_text(),"collect=false\n")
                self.assertIn("actions/runs/21/artifacts",api.call_args.args[0].full_url)
            output.unlink()
            with patch.dict(os.environ,env),patch.object(g,"ROOT",root),patch.object(g,"datetime",FrozenDatetime),patch.object(g,"urlopen",side_effect=[
                answer({"object":{"sha":self.sha}}),
                answer({"total_count":2,"workflow_runs":[self.run]}),
            ]):
                with self.assertRaises(RuntimeError): g.main()
                self.assertFalse(output.exists())
if __name__=="__main__": unittest.main()
