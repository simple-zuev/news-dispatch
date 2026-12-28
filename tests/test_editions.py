import copy
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.request import urlopen
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from build_editions import validate, build

class EditionTests(unittest.TestCase):
    def setUp(self):
        # Contract fixture, independent of next real editorial edition.
        self.data={"editions":[{"date":"2026-12-24","mode":"pilot","scope":"Выборочный тестовый охват. Не является новостью.","events":[{"id":"fixture","date":"2026-12-23","topic":"Тест","title":"Fixture event","status":"announcement","what":"Тестовый факт.","why":"Тестовая оценка.","sources":[{"name":"Fixture source","url":"https://example.com/article"}]}]}]}
    def test_pilot_truthful(self):
        ed=validate(self.data)[0]
        self.assertEqual(ed["mode"],"pilot")
        self.assertIn("scope",ed)
        self.assertTrue(validate(json.loads((ROOT/"data/editions.json").read_text())))
    def test_youtube_preview_visible_lazy_and_tied_to_original(self):
        data=copy.deepcopy(self.data);ed=data["editions"][0];ed["mode"]="reviewed"
        ev=ed["events"][0];ev["kind"]="video"
        original="https://www.youtube.com/watch?v=zoafLkiEZB8"
        image={"url":"https://i.ytimg.com/vi/zoafLkiEZB8/hqdefault.jpg","source":original,"alt":"Тест","credit":"YouTube · Канал","width":480,"height":360}
        ev["media"]={"video":{"url":original,"label":"Смотреть оригинал","thumbnail":image}}
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);build(validate(data),out)
            for path in (out/"index.html",out/"editions/2026-12-24.html"):
                h=path.read_text();self.assertIn('src="https://i.ytimg.com/vi/zoafLkiEZB8/hqdefault.jpg"',h)
                self.assertIn('loading="lazy" decoding="async" referrerpolicy="no-referrer"',h)
                self.assertIn(f'href="{original}"',h);self.assertNotIn('data-youtube-id=',h)
                self.assertNotIn('<iframe',h);self.assertNotIn('<video',h);self.assertIn("frame-src 'none'",h)
                self.assertIn('https://policies.google.com/privacy',h)
            self.assertNotIn('/oembed',(out/"edition-assets/reader.js").read_text())
            for field,value in (("url","https://i.ytimg.com/vi/WRONG000001/hqdefault.jpg"),("url","https://example.com/image.jpg"),("source","https://example.com/watch")):
                bad=copy.deepcopy(data);bad["editions"][0]["events"][0]["media"]["video"]["thumbnail"][field]=value
                with self.assertRaises(ValueError):validate(bad)
            ev["media"]["video"].pop("thumbnail")
            build(validate(data),out);h=(out/"index.html").read_text();self.assertNotIn('src="https://i.ytimg.com',h);self.assertIn(f'href="{original}"',h)
    def test_photographs_precede_text_in_feed_and_daily_articles(self):
        data=copy.deepcopy(self.data);ed=data["editions"][0];ed["mode"]="reviewed"
        image={"url":"edition-assets/media/gaia.webp","source":"https://example.com/image","alt":"Тест","credit":"Источник","width":800,"height":420}
        for kind,name in (("news","fixture"),("news","brief"),("reading","reading")):
            item=copy.deepcopy(ed["events"][0])
            item.update(id=name,kind=kind,sources=[{"name":"Fixture","url":f"https://example.com/{name}"}],media={"image":image})
            if name=="fixture": ed["events"][0]=item
            else: ed["events"].append(item)
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);build(validate(data),out)
            for path,prefix in ((out/"index.html","2026-12-24-"),(out/"editions/2026-12-24.html","")):
                h=path.read_text()
                for name in ("fixture","brief","reading"):
                    card=h.split(f'id="{prefix}{name}"',1)[1].split('</article>',1)[0]
                    self.assertLess(card.index('<img '),card.index("Тестовый факт."))
                    self.assertEqual(card.count('<img '),1)
                    self.assertEqual(card.count("Источник изображения"),1)
                    self.assertNotIn("<details",card[:card.index("<img ")])

    def test_video_cover_and_direct_link_are_not_hidden_after_prose(self):
        data=copy.deepcopy(self.data);ed=data["editions"][0];ed["mode"]="reviewed"
        ev=ed["events"][0];ev["kind"]="video"
        original="https://www.youtube.com/watch?v=zoafLkiEZB8"
        image={"url":"edition-assets/media/astra-limits.svg","source":original,"alt":"Тест","credit":"YouTube · Канал","width":480,"height":360}
        ev["media"]={"image":image,"video":{"url":original,"label":"Смотреть оригинал","thumbnail":image,"duration_seconds":120}}
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);build(validate(data),out)
            feed=(out/"index.html").read_text().split('id="2026-12-24-fixture"',1)[1].split('</article>',1)[0]
            self.assertLess(feed.index('<img '),feed.index("Тестовый факт."))
            self.assertEqual(feed.count('<img '),1)
            media_block=feed.split('<div class="feed-media">',1)[1].split('</div>',1)[0]
            self.assertNotIn('class="feed-video-link"',media_block)
            self.assertIn(f'class="feed-video-link" href="{original}"',feed)
            self.assertLess(feed.index('class="feed-video-link"'),feed.index("Тестовый факт."))
            self.assertEqual(feed.count(f'href="{original}"'),1)
            self.assertEqual(feed.count("YouTube · Канал"),1)
            self.assertIn("2:00",feed)
            daily=(out/"editions/2026-12-24.html").read_text()
            self.assertEqual(daily.count('<img '),1)
            self.assertNotIn("<iframe",feed);self.assertNotIn("<video",feed)
            # Even without a preview, the explicit direct link is usable, including compact view.
            ev["media"].pop("image");ev["media"]["video"].pop("thumbnail")
            build(validate(data),out)
            feed=(out/"index.html").read_text().split('id="2026-12-24-fixture"',1)[1].split('</article>',1)[0]
            self.assertNotIn('<div class="feed-media">',feed)
            self.assertIn(f'class="feed-video-link" href="{original}"',feed)

    def test_native_visual_keeps_factual_context_before_it(self):
        data=copy.deepcopy(self.data);ed=data["editions"][0];ed["mode"]="reviewed"
        ev=ed["events"][0];ev["kind"]="reading"
        ev["media"]={"visual":{"title":"Фактические данные","source":ev["sources"][0]["url"],"note":"По заявлению источника","kind":"metric","value":"3×","baseline":"Базовый уровень"}}
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);build(validate(data),out)
            for path in (out/"index.html",out/"editions/2026-12-24.html"):
                h=path.read_text()
                self.assertLess(h.index("Тестовый факт."),h.index('data-visual-kind="metric"'))
                self.assertEqual(h.count('href="https://example.com/article"'),1)
                self.assertIn("По заявлению источника",h)
    def test_archive_reader_references_unique_and_context_reviewed(self):
        from build_editions import rolling_card, value_text, READER_CONTEXT, e
        for issue in validate(json.loads((ROOT/"data/editions.json").read_text())):
            for ev in issue["events"]:
                with self.subTest(event=ev["id"]):
                    card=rolling_card(ev,issue["date"])
                    self.assertIn(e(ev["what"]),card)
                    self.assertNotIn("Почему важно.",card)
                    for source in ev["sources"]:
                        self.assertEqual(card.count(f'href="{e(source["url"])}"'),1)
                    if "video" in ev.get("media",{}):
                        self.assertEqual(card.count(f'href="{e(ev["media"]["video"]["url"])}"'),1)
                    value=value_text(ev)
                    if value: self.assertIn(e(value),card)
                    if ev["id"] in READER_CONTEXT:
                        revised={**ev,"why":"Новые данные и существенные оговорки."}
                        self.assertEqual(value_text(revised),revised["why"])

    def test_bad_records(self):
        for mutation in (
            lambda ed: ed["events"][0].update(date="2099-01-01"),
            lambda ed: ed["events"][0].update(sources=[]),
            lambda ed: ed["events"][0]["sources"][0].update(url="https://foo.local/private"),
            lambda ed: ed["events"][0]["sources"][0].update(url="https://192.168.0.1/admin"),
            lambda ed: ed["events"][0]["sources"][0].update(url="https://127.1/admin"),
            lambda ed: ed["events"][0]["sources"][0].update(url="https://public.example.com?client_id=abc"),
            lambda ed: ed["events"][0]["sources"][0].update(url="https://example.com?token=xxx"),
            lambda ed: ed["events"].append(copy.deepcopy(ed["events"][0])),
            lambda ed: ed.update(events=[]),
            lambda ed: ed.update(private_context="DO NOT PUBLISH"),
        ):
            d=copy.deepcopy(self.data);mutation(d["editions"][0])
            with self.assertRaises(ValueError): validate(d)
    def test_vetted_media_and_video_links(self):
        media={"image":{"url":"edition-assets/media/astra-limits.svg","source":"https://example.com/image","alt":"Тестовая диаграмма","credit":"Источник / редакция","width":800,"height":420},"video":{"url":"https://example.com/video","label":"Смотреть оригинал"}}
        ed=copy.deepcopy(self.data);ed["editions"][0]["events"][0]["media"]=media
        with tempfile.TemporaryDirectory() as d:
            build(validate(ed),Path(d))
            result=(Path(d)/"index.html").read_text()
            self.assertTrue((Path(d)/"edition-assets/media/astra-limits.svg").is_file())
            self.assertTrue((Path(d)/"edition-assets/reader.css").is_file())
            self.assertIn('alt="Тестовая диаграмма"',result)
            self.assertIn("Источник / редакция",result)
            self.assertIn('href="https://example.com/video"',result)
            self.assertNotIn("<iframe",result)
            self.assertNotIn("<video",result)
        for key,value in (("url","../private.png"),("url","https://127.0.0.1/image"),("alt",""),("source","http://example.com"),("width",0)):
            bad=copy.deepcopy(ed);bad["editions"][0]["events"][0]["media"]["image"][key]=value
            with self.assertRaises(ValueError): validate(bad)
        bad=copy.deepcopy(ed);bad["editions"][0]["events"][0]["media"]["video"]["url"]="javascript:alert(1)"
        with self.assertRaises(ValueError): validate(bad)
    def test_editorial_photo_cannot_pass_validation_if_csp_blocks_it(self):
        data=copy.deepcopy(self.data)
        data["editions"][0]["events"][0]["media"]={"image":{"url":"https://example.com/image.jpg","source":"https://example.com/article","alt":"Тест","credit":"Источник","width":800,"height":420}}
        with self.assertRaises(ValueError):validate(data)
    def test_magazine_kinds_and_duration(self):
        data=copy.deepcopy(self.data);events=data["editions"][0]["events"];base=events[0]
        def make(id,kind):
            item=copy.deepcopy(base);item.update(id=id,kind=kind,title=f"Fixture {kind}",sources=[{"name":"Fixture","url":f"https://example.com/{id}"}]);return item
        brief=make("brief","news");reading=make("reading","reading")
        video=make("watch","video");video["media"]={"video":{"url":"https://example.com/watch","label":"Original video","duration_seconds":3769}}
        attached=make("attached","news");attached["media"]={"video":{"url":"https://example.com/attached-video","label":"Related video"}}
        events.extend([brief,reading,video,attached])
        with tempfile.TemporaryDirectory() as d:
            build(validate(data),Path(d))
            result=(Path(d)/"index.html").read_text()
            self.assertIn('class="lead-story" id="fixture"',result)
            self.assertIn('<time datetime="2026-12-23">23 декабря 2026</time>', result)
            self.assertIn('class="icon"',result)
            self.assertIn('aria-hidden="true" focusable="false"',result)
            self.assertIn('aria-label="Следующие видео"',result)
            self.assertIn('class="news-item" id="brief"',result)
            brief_html=result.split('class="news-item" id="brief"',1)[1].split('</article>',1)[0]
            self.assertEqual(brief_html.count("Тестовый факт."),1)
            self.assertIn('data-reset hidden',result)
            self.assertIn('class="front-grid" id="news" data-front',result)
            self.assertIn('class="reading-item" id="reading"',result)
            self.assertIn('class="video-item" id="watch"',result)
            self.assertIn('class="video-item" id="video-attached"',result)
            self.assertIn('data-event="attached"',result)
            self.assertEqual(result.count("video-duration"),1)
            self.assertIn("1:02:49",result)
            self.assertNotIn("<iframe",result)
            self.assertNotIn("<video",result)
        for invalid in ("other",None):
            bad=copy.deepcopy(data);bad["editions"][0]["events"][0]["kind"]=invalid
            with self.assertRaises(ValueError): validate(bad)
        bad=copy.deepcopy(data);bad["editions"][0]["events"][3].pop("media")
        with self.assertRaises(ValueError): validate(bad)
        for value in (0,-1,True,"36"):
            bad=copy.deepcopy(data);bad["editions"][0]["events"][3]["media"]["video"]["duration_seconds"]=value
            with self.assertRaises(ValueError): validate(bad)
    def test_native_visuals(self):
        source="https://example.com/article"
        common={"title":"Фактические данные", "source":source, "note":"По заявлению источника"}
        variants=[
            dict(common,kind="metric",value="3×",baseline="Базовый уровень = 100%"),
            dict(common,kind="comparison",unit="млн ₽",items=[{"label":"A","value":1000},{"label":"B","value":500}]),
            dict(common,kind="flow",steps=[{"label":"Вход","text":"Описание"},{"label":"Проверка","text":"Ревью"}]),
        ]
        for visual in variants:
            draft=copy.deepcopy(self.data)
            draft["editions"][0]["events"][0]["media"]={"visual":visual}
            with tempfile.TemporaryDirectory() as d:
                build(validate(draft),Path(d))
                result=(Path(d)/"index.html").read_text()
                self.assertIn(f'data-visual-kind="{visual["kind"]}"',result)
                self.assertEqual(result.count('href="https://example.com/article"'),1)
                self.assertIn("По заявлению источника",result)
                self.assertIn('href="https://example.com/article"',result)
                if visual["kind"]=="comparison":
                    self.assertIn('style="width:100.000000%"',result)
                    self.assertIn('style="width:50.000000%"',result)
                    self.assertIn('500 млн ₽',result)
            for mutation in ({"source":"https://example.com/other"},{"kind":"unknown"},{"html":"<script>"}):
                bad=copy.deepcopy(draft)
                bad["editions"][0]["events"][0]["media"]["visual"].update(mutation)
                with self.assertRaises(ValueError): validate(bad)
        bad=copy.deepcopy(self.data)
        visual=dict(variants[1])
        visual["items"]=[{"label":"A","value":True},{"label":"B","value":1}]
        bad["editions"][0]["events"][0]["media"]={"visual":visual}
        with self.assertRaises(ValueError): validate(bad)
    def test_no_news(self):
        ed={"date":"2026-12-24","mode":"no-news","scope":"Ограниченный обзор источников.","events":[],"weekly_summary":"Вывод недели из опубликованных выпусков."}
        with tempfile.TemporaryDirectory() as d:
            build(validate({"editions":[ed]}),Path(d))
            html=(Path(d)/"index.html").read_text()
            self.assertIn("не утверждение об отсутствии новостей",html)
            self.assertNotIn("<article",html)
            self.assertIn("Итоги недели",html)
    def test_live_entry_and_archive(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"news-dispatch";build(validate(self.data),out)
            handler=functools.partial(SimpleHTTPRequestHandler,directory=d)
            with ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                try:
                    base=f"http://127.0.0.1:{server.server_port}/news-dispatch/"
                    for path, phrase in [("","Пилот"),("today.html","Раздел перенесён"),("editions/2026-12-24.html","Fixture event"),("dispatches.html","перепроверка не проведена")]:
                        with urlopen(base+path,timeout=3) as response:
                            self.assertEqual(response.status,200)
                            self.assertIn(phrase,response.read().decode())
                    # All historical pages remain physically present, marked and separate.
                    for page in (out/"dispatches").glob("*.html"):
                        self.assertIn("редакционная перепроверка не проведена",page.read_text())
                    self.assertGreater(len(list((out/"dispatches").glob("*.html"))),0)
                finally: server.shutdown();thread.join()
    def test_historical_archive_sorted_by_date_and_name(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d); build(validate(self.data),out)
            archive=(out/"dispatches.html").read_text()
            items=re.findall(r'<li class="archive-item" data-searchable><time datetime="([^"]+)">[^<]+</time><a href="dispatches/([^"]+)">',archive)
            self.assertGreater(len(items),1)
            self.assertEqual(items,sorted(items,reverse=True))
    def test_rolling_feed_90_days_and_stable_topics(self):
        def ed(day, id, topic="ИИ", kind="news", mode="reviewed"):
            item=copy.deepcopy(self.data["editions"][0]["events"][0])
            item.update(id=id,date=day,topic=topic, title=id,sources=[{"name":"Fixture","url":f"https://example.com/{id}"}],kind=kind)
            return {"date":day,"mode":mode,"scope":"Проверенный охват","events":[item]}
        data={"editions":[ed("2026-12-26","newest"),ed("2026-12-25","yesterday","Часы", "reading"),ed("2026-09-28","boundary"),ed("2026-09-27","outside"),ed("2026-12-27","pilot",mode="pilot")]}
        with tempfile.TemporaryDirectory() as d:
            build(validate(data),Path(d))
            result=(Path(d)/"index.html").read_text()
            # Anchor is latest published, not a local clock or newer pilot.
            self.assertIn("26 декабря 2026",result)
            self.assertIn('data-event="2026-09-28-boundary"',result)
            self.assertNotIn('data-event="2026-09-27-outside"',result)
            self.assertNotIn('data-event="2026-12-27-pilot"',result)
            self.assertEqual(result.count("data-feed-day>"),3)
            self.assertIn('data-topic="Скидки и предложения" disabled',result)
            self.assertIn('data-topic="Часы">Часы <span class="chip-count">1',result)
            self.assertIn('data-kind="reading"',result)
            self.assertIn('data-event="2026-12-25-yesterday"',result)
            self.assertLess(result.index('data-event="2026-12-26-newest"'),result.index('data-event="2026-12-25-yesterday"'))
            self.assertIn("Исторический архив отдельно",result)
            self.assertTrue((Path(d)/"editions/2026-09-27.html").is_file())
    def test_reader_keeps_details_out_of_initial_reading_path(self):
        d=copy.deepcopy(self.data);ed=d["editions"][0];ed["mode"]="reviewed"
        ed["weekly_summary"]="Текст недельного обзора";ed["scope"]="Служебное уточнение охвата"
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);build(validate(d),out)
            result=(out/"index.html").read_text()
            self.assertIn('<details class="weekly reader-weekly">',result)
            self.assertIn('Текст недельного обзора',result)
            self.assertNotIn('<p class="feed-format">Новость</p>',result)
            self.assertIn('<summary>О выпуске</summary>',result)
            self.assertNotIn('окно до 90 дней наполняется',result)
            self.assertIn('Служебное уточнение охвата',result)
            self.assertIn('Тестовый факт.',result)

    def test_scaled_comparison_displays_actual_decimal_values(self):
        from build_editions import native_visual
        visual={"kind":"comparison","title":"F1","source":"https://example.com/a","note":"Оценка F1","unit":"×1000",
                "items":[{"label":"A","value":846},{"label":"B","value":291}]}
        result=native_visual(visual)
        self.assertIn("0,846",result)
        self.assertIn("0,291",result)
        self.assertNotIn("846 ×1000",result)

    def test_rolling_real_editions_keep_every_item_once(self):
        eds=validate(json.loads((ROOT/"data/editions.json").read_text()))
        from build_editions import rolling_issues,feed_topic
        with tempfile.TemporaryDirectory() as d:
            build(eds,Path(d)); result=(Path(d)/"index.html").read_text()
            index=json.loads((Path(d)/"reader-data/feed-index.json").read_text())
            indexed=[row["id"] for day in index["days"] for row in day["rows"]]
            expected=[f'{ed["date"]}-{ev["id"]}' for ed in rolling_issues(eds) for ev in ed["events"]]
            self.assertEqual(indexed,expected)
            self.assertEqual(result.count('data-event="'),min(12,len(expected)))
            for ed in rolling_issues(eds):
                fragment=json.loads((Path(d)/f'reader-data/feed/{ed["date"]}.json').read_text())["cards"]
                for event in ed["events"]:
                    uid=f'{ed["date"]}-{event["id"]}'
                    self.assertEqual(fragment[uid].count(f'data-event="{uid}"'),1)
                    self.assertIn(__import__("html").escape(event["title"],quote=True),fragment[uid])
            self.assertEqual(feed_topic({"topic":"Часы и EDC","title":"Карманный фонарь"}),"EDC и стиль")
            self.assertEqual(feed_topic({"topic":"Часы и EDC","title":"Часы года"}),"Часы")
    def test_multi_topic_facets_and_direct_titles(self):
        from build_editions import feed_topics, rolling_controls, rolling_card
        eds=validate(json.loads((ROOT/"data/editions.json").read_text()))
        items=[e for ed in eds for e in ed["events"]]
        by_id={e["id"]:e for e in items}
        for id,topics in {
            "cbr-cfa-project":("Финансы","Цифровые активы"),
            "speldosa-free-holiday":("Скидки и предложения","Музыка и DJ"),
            "steam-winter-sale-2026-active":("Скидки и предложения","Игры"),
            "parivas-additive-watches":("Часы","3D-печать")
        }.items():
            self.assertEqual(feed_topics(by_id[id]),topics)
            self.assertIn('data-topics="'+"|".join(topics)+'"',rolling_card(by_id[id],"2026-12-26"))
        # The exact-count assertions are a retained regression fixture for the
        # original 24–26 December corpus, not a cap on future real news.
        fixture_items=[e for ed in eds if "2026-12-24"<=ed["date"]<="2026-12-26" for e in ed["events"]]
        controls=rolling_controls(fixture_items)
        self.assertIn('data-topic="3D-печать">3D-печать <span class="chip-count">2',controls)
        self.assertIn('data-kind="video" aria-pressed="false">Видео <span class="chip-count">6',controls)
        self.assertNotIn('<details class="feed-topic-panel">',controls)
        for id in ("cbr-cfa-project","nothing-iphone-duo-video"):
            card=rolling_card(by_id[id],"2026-12-26")
            self.assertIn("<h3>",card)
            for source in by_id[id]["sources"]: self.assertEqual(card.count(f'href="{source["url"]}"'),1)
        for tags in (["bad"],["ИИ","ИИ"],["ИИ","Часы","Игры"],[{}],"ИИ"):
            data=copy.deepcopy(self.data);data["editions"][0]["events"][0]["topic_tags"]=tags
            with self.assertRaises(ValueError):validate(data)
    def test_source_pagination_and_semantic_city_label(self):
        rows=[{"url":f"https://example.com/{i}","source_name":"Test city","source_date":"2026-12-27","title":f"Новость Москвы {i}","stream":"moscow-city"} for i in range(485)]
        rows.append({"url":"https://example.com/other","source_name":"Test city","source_date":"2026-12-27","title":"ДТП в Хабаровском крае","stream":"moscow-city"})
        d={"editions":[{"date":"2026-12-27","mode":"no-news","scope":"Проверенный охват","events":[],"source_links":rows}]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);build(validate(d),root)
            html=(root/"sources/index.html").read_text();self.assertEqual(html.count('class="source-card"'),30)
            index=json.loads((root/"reader-data/sources-index.json").read_text());self.assertEqual(len(index["days"][0]["rows"]),486)
            frag=json.loads((root/"reader-data/sources/2026-12-27.json").read_text())["cards"]
            other=next(x for x in frag.values() if "Хабаровском" in x);self.assertIn('data-topic="Другое"',other)
            self.assertEqual((root/"sources/2026-12-27.html").read_text().count('class="source-card"'),486)
    def test_source_links_optional_complete_and_separate(self):
        def link(id,day="2026-12-24",publisher="Test publisher",stream="ai"):
            return {"url":f"https://example.com/{id}","source_name":publisher,"source_date":day,"title":id,"stream":stream}
        def issue(day, links):
            return {"date":day,"mode":"no-news","scope":"Проверенный охват","events":[],"source_links":links}
        data={"editions":[issue("2026-12-26",[link("newest"),link("duplicate")]),issue("2026-12-25",[link("older",publisher="Other",stream="gaming"),link("duplicate")]),issue("2026-09-27",[link("expired","2026-09-27")])]}
        with tempfile.TemporaryDirectory() as d:
            build(validate(data),Path(d)); root=Path(d)
            page=(root/"sources/index.html").read_text()
            self.assertIn("Заголовки источников без редакционной проверки",page)
            self.assertIn('href="https://example.com/newest"',page)
            self.assertIn('href="https://example.com/older"',page)
            self.assertEqual(page.count('href="https://example.com/duplicate"'),1)
            self.assertNotIn('href="https://example.com/expired"',page)
            self.assertIn('data-source="Other" data-topic="Игры"',page)
            self.assertIn('data-source-select',page)
            self.assertIn('data-topic="Скидки и предложения" disabled',page)
            self.assertNotIn('https://example.com/newest',(root/"index.html").read_text())
        for mutation in (lambda row:row.update(stream="not-a-stream"),lambda row:row.update(source_date="2099-01-01"),lambda row:row.update(url="https://192.168.1.1/private"),lambda row:row.update(excerpt="do not publish"),lambda row:row.update(title="x"*241)):
            bad=copy.deepcopy(data);mutation(bad["editions"][0]["source_links"][0])
            with self.assertRaises(ValueError):validate(bad)
        expanded=copy.deepcopy(data);expanded["editions"][0]["source_links"]=[link(str(i)) for i in range(486)]
        self.assertEqual(len(validate(expanded)[0]["source_links"]),486)
        bad=copy.deepcopy(data);bad["editions"][0]["source_links"]*=2
        with self.assertRaises(ValueError):validate(bad)
        with tempfile.TemporaryDirectory() as d:
            build(validate(self.data),Path(d))
            result=(Path(d)/"sources/index.html").read_text()
            self.assertIn("Широкая лента ещё не наполнена",result)
            self.assertNotIn("data-searchable",result)
    def test_dated_source_routes_survive_window_and_complete_deduplication(self):
        def link(id,day):
            return {"url":f"https://example.com/{id}","source_name":"Test publisher","source_date":day,"title":id,"stream":"ai"}
        def issue(day,ids):
            return {"date":day,"mode":"no-news","scope":"Проверенный охват","events":[],"source_links":[link(id,day) for id in ids]}
        data={"editions":[issue("2026-09-26",["expired"]),issue("2026-12-25",["repeat"]),issue("2026-12-26",["repeat","unique"]),issue("2026-12-27",["repeat","latest"])]}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);build(validate(data),root)
            for ed in data['editions']:
                path=f'sources/{ed["date"]}.html'
                dated=(root/path).read_text()
                self.assertEqual(dated.count('class="source-card"'),len(ed['source_links']))
                for row in ed['source_links']:self.assertIn(f'href="{row["url"]}"',dated)
                self.assertIn(f'href="{path}"',(root/'dispatches.html').read_text())
            index=json.loads((root/'reader-data/sources-index.json').read_text())
            self.assertEqual([x['date'] for x in index['days']],["2026-12-27","2026-12-26"])
            self.assertEqual([len(x['rows']) for x in index['days']],[2,1])
            self.assertIn('Все ссылки · 2',index['days'][1]['head'])
            self.assertFalse((root/'reader-data/sources/2026-09-26.json').exists())
    def test_pilot_refuses_publish(self):
        with tempfile.TemporaryDirectory() as d:
            data=Path(d)/"fixture.json";data.write_text(json.dumps(self.data))
            result=subprocess.run([sys.executable,str(ROOT/"tools/build_editions.py"),"--publish","--data",str(data),"--output",d],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("not approved",result.stderr)
if __name__=="__main__": unittest.main()
