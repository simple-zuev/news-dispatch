#!/usr/bin/env python3
"""Offline public edition renderer. No remote IO or clock-dependent freshness."""
from __future__ import annotations
import argparse
import hashlib
from source_topics import title_topic
import html
import ipaddress
import json
import re
import shutil
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from render_site import DISPATCH_DIR, load_dispatch, markdown_to_html

ROOT = Path(__file__).resolve().parents[1]
LABELS = {"announcement": "Анонс", "release": "Релиз", "beta": "Бета", "publication": "Публикация", "reported": "Сообщение источника", "confirmed": "Подтверждено", "proposal": "Проект"}
MODES = {"pilot": "Пилот · выборочная проверка", "reviewed": "Редакционный выпуск", "no-news": "Нет отобранных событий"}
def iso(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("invalid ISO date")
    return value
def keys(obj, required, optional=()):
    if not isinstance(obj, dict) or set(required)-obj.keys() or obj.keys()-set(required)-set(optional):
        raise ValueError("invalid fields")
def plain(s):
    if not isinstance(s, str) or not s.strip() or len(s)>1000 or any(ord(c)<32 for c in s):
        raise ValueError("invalid text")
    return s
def url(s):
    u=urlsplit(plain(s))
    host=(u.hostname or "").rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("use public DNS source, not a literal IP")
    if u.scheme != "https" or u.username or u.password or u.port not in {None,443} or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]+",host) or host.endswith((".local",".lan",".localhost",".internal",".test",".invalid",".example")) or u.fragment:
        raise ValueError("public canonical HTTPS URL required")
    # Keep only familiar public selectors, not arbitrary credential-bearing queries.
    public_selectors={"id","p","page","v","l","lang","article","newsid","appid"}
    if any(k.lower() not in public_selectors or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}",v) for k,v in parse_qsl(u.query,keep_blank_values=True)) or (u.query and not parse_qsl(u.query)):
        raise ValueError("unsupported public URL query; use canonical source link")
    return s
ASSET_DIR=ROOT/"site"/"edition-assets"
def media_link(value,extensions):
    plain(value)
    if value.startswith("https://"):
        return url(value)
    suffix="|".join(re.escape(x) for x in extensions)
    if not re.fullmatch(r"edition-assets/media/[a-z0-9][a-z0-9._-]{0,80}\.(?:"+suffix+r")",value):
        raise ValueError("use a vetted local media asset or public HTTPS link")
    path=ROOT/"site"/value
    if not path.is_file() or path.is_symlink() or path.stat().st_size>2*1024*1024:
        raise ValueError("missing, unsafe or oversized media asset")
    if path.suffix==".svg":
        raw=path.read_text(encoding="utf-8")
        if "<!DOCTYPE" in raw.upper() or "<!ENTITY" in raw.upper():
            raise ValueError("SVG entities are not permitted")
        tree=ET.fromstring(raw)
        allowed={"svg","g","rect","path","text","line","circle","ellipse","polyline","polygon"}
        for node in tree.iter():
            if node.tag.rsplit("}",1)[-1] not in allowed or any(
                k.rsplit("}",1)[-1].lower().startswith(("on","href")) or "url(" in v.lower()
                for k,v in node.attrib.items()):
                raise ValueError("only simple original SVG illustrations permitted")
    return value
def validate_image(image):
    keys(image,["url","alt","source","credit","width","height"],["license"])
    media_link(image["url"],("png","webp","jpg","jpeg","svg"))
    plain(image["alt"]);plain(image["credit"]);url(image["source"])
    for dim in ("width","height"):
        if type(image[dim]) is not int or not 1<=image[dim]<=4096:
            raise ValueError("image dimensions invalid")
    if "license" in image: media_link(image["license"],("txt",))
def validate_visual(visual):
    if not isinstance(visual,dict):
        raise ValueError("invalid native visual")
    kind=visual.get("kind")
    common=["kind","title","source","note"]
    if kind=="metric":
        keys(visual,common+["value","baseline"])
        plain(visual["value"]);plain(visual["baseline"])
    elif kind=="comparison":
        keys(visual,common+["unit","items"])
        plain(visual["unit"])
        items=visual["items"]
        if not isinstance(items,list) or not 2<=len(items)<=4:
            raise ValueError("comparison requires 2–4 values")
        for item in items:
            keys(item,["label","value"]);plain(item["label"])
            if type(item["value"]) is not int or not 1<=item["value"]<=10**12:
                raise ValueError("comparison values must be positive integers")
    elif kind=="flow":
        keys(visual,common+["steps"])
        steps=visual["steps"]
        if not isinstance(steps,list) or not 2<=len(steps)<=4:
            raise ValueError("flow requires 2–4 steps")
        for step in steps:
            keys(step,["label","text"]);plain(step["label"]);plain(step["text"])
    else:
        raise ValueError("unsupported visual kind")
    plain(visual["title"]);plain(visual["note"]);url(visual["source"])
def validate_media(media):
    keys(media,[],["image","video","visual"])
    if not media: raise ValueError("empty media object")
    if "image" in media:
        validate_image(media["image"])
        if media["image"]["url"].startswith("https://"):
            raise ValueError("editorial photography requires a vetted local asset; external CDN only for verified video thumbnails")
    if "visual" in media:
        if "image" in media: raise ValueError("choose a native visual or an image, not both")
        validate_visual(media["visual"])
    if "video" in media:
        video=media["video"]
        keys(video,["url","label"],["thumbnail","duration_seconds"])
        url(video["url"]);plain(video["label"])
        if "thumbnail" in video:
            thumb=video["thumbnail"];validate_image(thumb)
            if thumb["url"].startswith("https://"):
                vid=youtube_id(video["url"]);parsed=urlsplit(thumb["url"])
                if not vid or parsed.netloc!="i.ytimg.com" or parsed.query or parsed.fragment or not re.fullmatch(r"/vi(?:_webp)?/"+vid+r"/(?:default|mqdefault|hqdefault|sddefault|maxresdefault)\.(?:jpg|webp)",parsed.path) or thumb["source"]!=video["url"]:
                    raise ValueError("external video thumbnail must match verified canonical YouTube id and original source")
        if "duration_seconds" in video and (type(video["duration_seconds"]) is not int or not 1<=video["duration_seconds"]<=86400):
            raise ValueError("video duration must be verified integer seconds")
def validate(data):
    keys(data, ["editions"])
    eds=data["editions"]
    if not isinstance(eds,list) or not eds: raise ValueError("editions required")
    dates=set()
    for ed in eds:
        keys(ed, ["date","mode","scope","events"], ["weekly_summary","source_links"])
        dt=iso(ed["date"]); plain(ed["scope"])
        if dt in dates or ed["mode"] not in MODES: raise ValueError("duplicate issue or invalid mode")
        dates.add(dt)
        if "weekly_summary" in ed: plain(ed["weekly_summary"])
        # Source links preserve the complete eligible discovery index, never reviewed assertions.
        source_links=ed.get("source_links",[])
        if not isinstance(source_links,list):
            raise ValueError("invalid source links")
        source_urls=set()
        for link in source_links:
            keys(link,["url","source_name","source_date","title","stream"])
            canonical=url(link["url"])
            if canonical in source_urls or iso(link["source_date"])>dt:
                raise ValueError("duplicate or future source link")
            source_urls.add(canonical)
            if link["stream"] not in SOURCE_STREAM_TOPICS:
                raise ValueError("unknown source stream")
            plain(link["source_name"]);plain(link["title"])
            if len(link["source_name"])>120 or len(link["title"])>240:
                raise ValueError("source link metadata exceeds bounds")
        events=ed["events"]
        if not isinstance(events,list) or (not events)!=(ed["mode"]=="no-news"): raise ValueError("empty edition must explicitly be no-news")
        ids=set(); urls=set()
        for event in events:
            keys(event, ["id","date","topic","title","status","what","why","sources"], ["next","media","kind","topic_tags"])
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", plain(event["id"])) or event["id"] in ids: raise ValueError("invalid or duplicate event id")
            ids.add(event["id"])
            if iso(event["date"])>dt or event["status"] not in LABELS: raise ValueError("event date/status invalid")
            for k in ("topic","title","what","why"): plain(event[k])
            if "next" in event: plain(event["next"])
            tags=event.get("topic_tags",[])
            if not isinstance(tags,list) or len(tags)>2 or any(not isinstance(t,str) or t not in FEED_TOPICS for t in tags) or len(set(tags))!=len(tags):
                raise ValueError("invalid secondary topic tags")
            if "media" in event: validate_media(event["media"])
            kind=event.get("kind","news")
            if kind not in {"news","reading","video"} or (kind=="video" and "video" not in event.get("media",{})):
                raise ValueError("invalid event kind or missing video link")
            if not isinstance(event["sources"],list) or not event["sources"]: raise ValueError("sources required")
            for source in event["sources"]:
                keys(source,["name","url"]); plain(source["name"]); link=url(source["url"])
                if link in urls: raise ValueError("duplicate source within edition")
                urls.add(link)
            if "visual" in event.get("media",{}) and event["media"]["visual"]["source"] not in {source["url"] for source in event["sources"]}:
                raise ValueError("native visual source must match an event source")
    return sorted(eds,key=lambda ed:ed["date"],reverse=True)
def e(s): return html.escape(str(s),quote=True)
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
ICONS = {
    "news": '<path d="M4 5h16v15H4zM8 9h8M8 13h8M8 17h5"/>',
    "archive": '<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v11h14V9M10 13h4"/>',
    "theme": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "read": '<path d="M12 6C8 3 5 4 3 5v15c3-2 6-2 9 0 3-2 6-2 9 0V5c-2-1-5-2-9 1zm0 0v14"/>',
    "video": '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3z"/>',
    "external": '<path d="M13 5h6v6M19 5l-9 9M10 5H5v14h14v-5"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/>',
    "chevron": '<path d="m9 6 6 6-6 6"/>',
    "left": '<path d="m14 6-6 6 6 6"/>',
    "play": '<path d="m9 5 12 7-12 7z" fill="currentColor" stroke="none"/>',
    "spark": '<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z"/>',
}
def icon(name):
    return f'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{ICONS[name]}</svg>'
def date_label(value):
    dt=date.fromisoformat(value)
    return f"{dt.day} {MONTHS[dt.month-1]} {dt.year}"
def time_tag(value):
    return f'<time datetime="{e(value)}">{date_label(value)}</time>'
def page(title,body,prefix="",current=""):
    home=' aria-current="page"' if current=="home" else ""
    archive=' aria-current="page"' if current=="archive" else ""
    raw=' aria-current="page"' if current=="sources" else ""
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://i.ytimg.com; connect-src 'self'; frame-src 'none'; object-src 'none'; base-uri 'self'">
<title>{e(title)} — News Dispatch</title><link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2032%2032%22%3E%3Crect%20width%3D%2232%22%20height%3D%2232%22%20rx%3D%224%22%20fill%3D%22%23873d32%22%2F%3E%3Ctext%20x%3D%2216%22%20y%3D%2221%22%20text-anchor%3D%22middle%22%20fill%3D%22%23fffdf9%22%20font-family%3D%22system-ui%2Csans-serif%22%20font-weight%3D%22800%22%20font-size%3D%2215%22%3END%3C%2Ftext%3E%3C%2Fsvg%3E"><link rel="stylesheet" href="{prefix}edition-assets/reader.css">
<script src="{prefix}edition-assets/reader.js"></script></head><body>
<a class="skip" href="#content">К содержанию</a>
<header class="masthead"><div class="shell masthead-inner">
<a class="brand" href="{prefix}index.html"><span class="brand-mark" aria-hidden="true">ND</span>News Dispatch</a>
<nav class="navigation" aria-label="Навигация">
<a href="{prefix}index.html"{home}>{icon("news")}Лента</a><a href="{prefix}sources/index.html"{raw} aria-label="Из источников">Источники</a><a href="{prefix}dispatches.html"{archive}>{icon("archive")}Архив</a>
<label class="theme">{icon("theme")}<span class="theme-label">Тема</span><select id="theme" aria-label="Цветовая тема"><option value="system">Система</option><option value="light">Светлая</option><option value="dark">Тёмная</option></select></label>
</nav></div></header>
<main id="content" class="shell">{body}</main>
<footer class="site-footer"><div class="shell"><details class="coverage"><summary>О ленте и приватности</summary><p>Источники приведены к каждому событию. Новость, заявление источника и редакционная оценка различаются. Миниатюры YouTube загружаются с CDN провайдера при прокрутке; провайдер получает сетевые данные запроса. <a href="https://www.youtube.com/t/terms">Условия YouTube</a> · <a href="https://policies.google.com/privacy">Конфиденциальность Google</a>. Видео открывается по ссылке, не воспроизводится в ленте.</p></details></div></footer>
</body></html>"""
def relative(value,prefix):
    return value if value.startswith("https://") else prefix+value
def credit_caption(image,prefix,known=()):
    # Credits and license remain visible. A reference already reachable in
    # the card's source/Video link does not need a second clickable target.
    source_link=f' · <a href="{e(image["source"])}">Источник изображения</a>' if image["source"] not in known else ""
    license_link=f' · <a href="{e(relative(image["license"],prefix))}">Лицензия</a>' if "license" in image else ""
    return e(image["credit"])+source_link+license_link
def figure(image,prefix,lead=False,known=()):
    lazy="" if lead else ' loading="lazy"'
    return f'<figure class="media-figure" style="--media-ratio:{image["width"]/image["height"]:.6f}"><img src="{e(relative(image["url"],prefix))}" alt="{e(image["alt"])}" width="{image["width"]}" height="{image["height"]}"{lazy} decoding="async" referrerpolicy="no-referrer"><figcaption>{credit_caption(image,prefix,known)}</figcaption></figure>'
def native_visual(visual,known=()):
    kind=visual["kind"]
    if kind=="metric":
        body=f'<p class="metric-value">{e(visual["value"])}</p><p class="metric-baseline">{e(visual["baseline"])}</p>'
    elif kind=="comparison":
        maximum=max(item["value"] for item in visual["items"])
        def display_value(value):
            if visual["unit"]=="×1000":
                return f"{value//1000},{value%1000:03d}"
            return format(value,",").replace(",",chr(8239))+" "+visual["unit"]
        body='<ul class="comparison-values">'+''.join(
            f'<li><div class="comparison-label"><span>{e(item["label"])}</span><strong>{e(display_value(item["value"]))}</strong></div><div class="comparison-track" aria-hidden="true"><span style="width:{item["value"]/maximum*100:.6f}%"></span></div></li>'
            for item in visual["items"])+'</ul>'
    else:
        body='<ol class="visual-flow">'+''.join(f'<li><strong>{e(step["label"])}</strong><span>{e(step["text"])}</span></li>' for step in visual["steps"])+'</ol>'
    source_link=f' <a href="{e(visual["source"])}">Первоисточник</a>' if visual["source"] not in known else ""
    return f'<figure class="data-visual" data-visual-kind="{kind}"><p class="visual-title">{e(visual["title"])}</p>{body}<figcaption>{e(visual["note"])}{source_link}</figcaption></figure>'
def event_visual(ev,prefix,lead=False):
    media=ev.get("media",{})
    if "visual" in media: return native_visual(media["visual"],source_urls(ev))
    if "image" in media: return figure(media["image"],prefix,lead,source_urls(ev))
    return ""
def filter_topic(topic):
    if topic=="ИИ" or topic.startswith("ИИ "): return "ИИ"
    return {"Архитектура и дизайн":"Дизайн и быт","История и культура":"Культура","Кино":"Культура","Музыкальная культура":"Культура","Развлечения":"Культура","Москва и культура":"Москва","Наука и культура":"Наука"}.get(topic,topic)
def controls(topics,archive=False):
    buttons="" if archive else '<div class="filter-wrap"><div class="filters" role="group" aria-label="Темы"><button type="button" aria-pressed="true" data-topic="">'+icon("grid")+'Все темы</button>'+''.join(f'<button type="button" aria-pressed="false" data-topic="{e(topic)}">{e(topic)}</button>' for topic in topics)+'</div><button class="filter-scroll" type="button" data-filter-scroll="-1" aria-label="Предыдущие темы" hidden>'+icon("left")+'</button><button class="filter-scroll" type="button" data-filter-scroll="1" aria-label="Следующие темы" hidden>'+icon("chevron")+'</button></div>'
    label="Поиск по архиву" if archive else "Поиск по выпуску"
    return f'<div class="toolbar" data-controls hidden>{buttons}<label class="search">{icon("search")}<span class="search-label">Поиск</span><input type="search" placeholder="Найти…" aria-label="{label}" autocomplete="off"></label><div class="filter-status"><p class="result-count" data-result-count aria-live="polite"></p><button class="reset-filter" type="button" data-reset hidden>Сбросить фильтры</button></div></div>'
def meta(ev):
    return f'<p class="card-meta"><span class="topic">{e(ev["topic"])}</span>{time_tag(ev["date"])}<span class="status" data-status="{ev["status"]}">{e(LABELS[ev["status"]])}</span></p>'
def source_urls(ev):
    return {item["url"] for item in ev["sources"]}
def video_source_name(ev,video):
    return " · ".join(dict.fromkeys(source["name"] for source in ev["sources"] if source["url"]==video["url"] and source["name"].casefold() not in video["label"].casefold()))
def sources(ev,exclude=()):
    seen=set(exclude)
    links=[]
    for source in ev["sources"]:
        if source["url"] in seen: continue
        seen.add(source["url"])
        links.append(f'<a href="{e(source["url"])}">{e(source["name"])} {icon("external")}</a>')
    return f'<p class="sources" aria-label="Источники">{"".join(links)}</p>' if links else ""
READER_CONTEXT = {'astra-63': ('Новый релиз даёт повод заново сравнить качество и стоимость реальных рабочих задач, а не '
              'только результаты тестов поставщика.',
              ''),
 'capcom-playtesting': ('Интересный пример работы над игровым опытом: проверка не только технической '
                        'исправности, но и того, насколько понятно, удобно и увлекательно играть. Это '
                        'объяснение продюсера, а не независимое доказательство причин коммерческого успеха '
                        'Capcom.',
                        'Продюсер говорит о проверке не только технической исправности, но и понятности, '
                        'удобства и увлекательности игры. Это не независимое доказательство причин '
                        'коммерческого успеха Capcom.'),
 'cbr-jetlend-restriction': ('Для участников рынка важно отличать ограничение новых операций от заявления о '
                             'прекращении всех существующих договоров или деятельности компании.',
                             'Ограничение касается новых операций, а не прекращения всех существующих '
                             'договоров или деятельности компании.'),
 'elliptic-temporal-leakage-reading': ('Это наглядный пример того, что сильный бенчмарк без правильного '
                                       'разделения обучающих и будущих данных не доказывает полезность '
                                       'модели в эксплуатации. Работа исследует академический набор данных, '
                                       'а не эффективность коммерческих систем в целом.',
                                       'Работа показывает, что оценка без временного разделения данных может '
                                       'завышать качество модели в эксплуатации. Исследован академический '
                                       'набор данных, а не коммерческие системы в целом.'),
 'faderfox-christa': ('Инженерный подход интересен для живой работы с большим количеством параметров без '
                      'переключения между банками. Габариты 336×210×55 мм, масса 2 кг, цена производителя '
                      '1000 евро с НДС: это нишевый студийный контроллер, а не компактный бюджетный '
                      'аксессуар.',
                      'Контроллер рассчитан на работу с большим количеством параметров без переключения '
                      'между банками. Габариты 336×210×55 мм, масса 2 кг, цена производителя 1000 евро с '
                      'НДС.'),
 'figure-the-loop-reading': ('Интересен подход к контролируемым физическим экспериментам: группы машин можно '
                             'сравнивать при разных алгоритмах и условиях. Это ещё не доказательство '
                             'универсальной домашней робототехники, заявленного масштаба бытовых продаж или '
                             'способности работать без наблюдения.',
                             'Группы роботов можно сравнивать при разных алгоритмах и условиях. Это ещё не '
                             'доказательство универсальной домашней робототехники, масштаба бытовых продаж '
                             'или способности работать без наблюдения.'),
 'fluidu1-118': ('Практическая ценность в том, что GPU штатного принтера используется для быстрого '
                 'интерактивного просмотра траекторий и более отзывчивого интерфейса. Это отдельная модель и '
                 'стороннее ПО; результаты нельзя автоматически переносить на другие принтеры.',
                 'GPU штатного принтера используется для быстрого интерактивного просмотра траекторий и '
                 'более отзывчивого интерфейса. Это отдельная модель и стороннее ПО; результаты нельзя '
                 'автоматически переносить на другие принтеры.'),
 'hbm4e-8high-production': ('Это следующий этап развития памяти для вычислительных ускорителей: '
                            'производитель заявляет скорость более 16 Гбит/с на контакт и более чем 20% '
                            'прироста энергоэффективности относительно HBM4. Показатели самой памяти не '
                            'равны приросту всей системы; независимых тестов готовых ускорителей пока нет.',
                            'Производитель заявляет скорость более 16 Гбит/с на контакт и более чем 20% '
                            'прироста энергоэффективности относительно HBM4. Показатели самой памяти не '
                            'равны приросту всей системы; независимых тестов готовых ускорителей пока нет.'),
 'iss-cooling-spare-pump': ('Охлаждающий контур пока не восстановлен полностью: необходимо подключить четыре '
                            'магистрали теплоносителя. NASA планирует этот этап не ранее 29 декабря. Это '
                            'хороший пример ремонта сложной системы поэтапно с проверками между операциями.',
                            'Охлаждающий контур пока не восстановлен полностью: необходимо подключить четыре '
                            'магистрали теплоносителя. NASA планирует этот этап не ранее 29 декабря.'),
 'meloman-36-20261223': ('Лёгкое развлекательное шоу о знании популярных песен.', ''),
 'millet-starry-night-apod': ('Редкий повод посмотреть на реальный исторический пейзаж и связь наблюдений '
                              'ночного неба с живописью, а не на искусственную иллюстрацию.',
                              ''),
 'minaev-literature-20261221': ('История литературы через людей и их эпоху, а не только через перечень '
                                'произведений.',
                                ''),
 'nothing-iphone-duo-video': ('Интересно как взгляд производителя на конкурирующий дизайн смартфона и '
                              'сценарии использования большого экрана. Это мнение участника рынка, не '
                              'независимый лабораторный тест.',
                              'Это взгляд конкурирующего производителя смартфонов, а не независимый '
                              'лабораторный тест.'),
 'oswald-disney-trailer': ('Интересный пример возвращения раннего персонажа студии в современный гибридный '
                           'формат. Трейлер позволяет оценить визуальный подход, но не качество ещё не '
                           'вышедшего сериала.',
                           'Трейлер показывает визуальный подход, но не позволяет судить о качестве ещё не '
                           'вышедшего сериала.'),
 'p2s-beta': ('Изменения затрагивают надёжность печати, но бета ещё не является стабильным обновлением.',
              'Изменения затрагивают надёжность печати; это бета, не стабильное обновление.'),
 'parivas-additive-watches': ('Дизайн наглядно показывает, как технология изготовления влияет на форму '
                              'изделия: геометрия становится частью конструктивного замысла, а не способом '
                              'воспроизвести обычный фрезерованный корпус.',
                              ''),
 'retroid-flip-3-preview': ('Компактный форм-фактор интересен для ретроигр и потоковой передачи с ПК. Это '
                            'предварительный разбор, а не установленный результат тестов производительности, '
                            'автономности и совместимости. Отправки заявлены с конца января.',
                            'Это предварительный разбор, а не результаты тестов производительности, '
                            'автономности и совместимости. Отправки заявлены с конца января.'),
 'riba-rammed-earth-2026': ('Пример того, как ограничения участка, повторное использование материала и '
                            'архитектурная выразительность складываются в одну конструктивную идею. На '
                            'странице RIBA есть план и фотографии.',
                            'На странице RIBA есть план и фотографии.'),
 'samsung-qd-oled-ces-2027': ('Наиболее практичное направление — возможность переключаться между чёткостью '
                              'картинки и высокой частотой, а для работы — повышение плотности пикселей и '
                              'улучшение антибликового покрытия. 1100 Гц не означает 4K при такой частоте: '
                              'разрешение зависит от режима. Это анонс панелей, не готовые мониторы с '
                              'независимыми тестами.',
                              '1100 Гц не означает 4K при такой частоте: разрешение зависит от режима. Для '
                              'работы заявлены более высокая плотность пикселей и улучшенное антибликовое '
                              'покрытие. Это анонс панелей, не готовые мониторы с независимыми тестами.'),
 'winpopbit-legacy-windows': ('Это инженерный эксперимент для ретрооборудования, а не официальная поддержка '
                              'Microsoft. Модификации ядра, заменяемые библиотеки и будущие обновления могут '
                              'нарушить загрузку и совместимость приложений. На современном совместимом ПК '
                              'пользы нет.',
                              'Это эксперимент для ретрооборудования, а не официальная поддержка Microsoft. '
                              'Модификации ядра, заменяемые библиотеки и будущие обновления могут нарушить '
                              'загрузку и совместимость приложений. На современном совместимом ПК пользы '
                              'нет.')}

def value_text(ev):
    # Only reviewed, exact-text matches are condensed. Unknown or revised
    # records retain all their evidence, claims and uncertainty by default.
    pair=READER_CONTEXT.get(ev["id"])
    if pair and ev["why"]==pair[0]: return pair[1]
    if ev["why"].strip()==ev["what"].strip(): return ""
    return ev["why"]
def value_paragraph(ev,cls=""):
    value=value_text(ev)
    return f'<p class="{cls}">{e(value)}</p>' if value else ""
def details(ev,include_what=False,include_image=False,prefix="",include_title=False,include_sources=False,include_why=True):
    title=f'<p>{e(ev["title"])}</p>' if include_title else ""
    what=f'<p>{e(ev["what"])}</p>' if include_what else ""
    next_line=f'<p>{e(ev["next"])}</p>' if ev.get("next") else ""
    image=event_visual(ev,prefix) if include_image else ""
    source_links=sources(ev) if include_sources else ""
    why=value_paragraph(ev,"detail-context") if include_why else ""
    contents=title+what+image+why+next_line+source_links
    return f'<details class="story-details"><summary>Подробнее</summary><div>{contents}</div></details>' if contents else ""
def next_detail(ev):
    return f'<details class="story-details"><summary>Дальше</summary><div><p>{e(ev["next"])}</p></div></details>' if ev.get("next") else ""
def entry_attr(ev,dom_id=None):
    return f'id="{e(dom_id or ev["id"])}" data-searchable data-event="{e(ev["id"])}" data-topic="{e(filter_topic(ev["topic"]))}"'
def lead_story(ev,prefix):
    media=ev.get("media",{})
    photo=figure(media["image"],prefix,lead=True,known=source_urls(ev)) if "image" in media else ""
    diagram=native_visual(media["visual"],source_urls(ev)) if "visual" in media else ""
    return f'<article class="lead-story" {entry_attr(ev)}><span class="lead-label">{icon("spark")}Главная история</span>{meta(ev)}<h2>{e(ev["title"])}</h2>{photo}<p class="lead-deck">{e(ev["what"])}</p>{value_paragraph(ev,"lead-why")}{diagram}{next_detail(ev)}{sources(ev)}</article>'
def news_item(ev,prefix):
    media=ev.get("media",{})
    photo=figure(media["image"],prefix,known=source_urls(ev)) if "image" in media else ""
    diagram=native_visual(media["visual"],source_urls(ev)) if "visual" in media else ""
    # Show the vetted photo immediately; diagrams need factual context first.
    return f'<article class="news-item" {entry_attr(ev)}>{meta(ev)}<h3>{e(ev["title"])}</h3>{photo}<p class="news-deck">{e(ev["what"])}</p>{diagram}{details(ev,prefix=prefix)}{sources(ev)}</article>'
def reading_item(ev,prefix):
    media=ev.get("media",{})
    photo=figure(media["image"],prefix,known=source_urls(ev)) if "image" in media else ""
    diagram=native_visual(media["visual"],source_urls(ev)) if "visual" in media else ""
    return f'<article class="reading-item" {entry_attr(ev)}>{meta(ev)}<h3>{e(ev["title"])}</h3>{photo}<p>{e(ev["what"])}</p>{value_paragraph(ev,"reading-why")}{diagram}{next_detail(ev)}{sources(ev)}</article>'
def duration_label(seconds):
    if seconds is None: return ""
    hours,remain=divmod(seconds,3600);minutes,secs=divmod(remain,60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
def youtube_id(url):
    parsed=urlsplit(url);params=parse_qsl(parsed.query)
    if parsed.scheme!="https" or parsed.netloc!="www.youtube.com" or parsed.path!="/watch" or len(params)!=1 or params[0][0]!="v" or not re.fullmatch(r"[A-Za-z0-9_-]{11}",params[0][1]):
        return None
    return params[0][1]
def linked_video_thumbnail(video,cover,prefix,known=()):
    # Thumbnail is not another anchor to the same URL. The visible CTA stays
    # usable even in compact mode and also gives keyboard/screen-reader access.
    return f'<figure class="media-figure feed-video-thumb" style="--media-ratio:{cover["width"]/cover["height"]:.6f}"><img src="{e(relative(cover["url"],prefix))}" alt="{e(cover["alt"])}" width="{cover["width"]}" height="{cover["height"]}" loading="lazy" decoding="async" referrerpolicy="no-referrer"><figcaption>{credit_caption(cover,prefix,set(known)|{video["url"]})}</figcaption></figure>'
def video_item(ev,prefix):
    media=ev["media"];video=media["video"]
    own=ev.get("kind","news")=="video"
    cover=video.get("thumbnail") or (media.get("image") if own else None)
    if cover:
        visual=f'<div class="video-cover"><img src="{e(relative(cover["url"],prefix))}" alt="{e(cover["alt"])}" width="{cover["width"]}" height="{cover["height"]}" loading="lazy" decoding="async" referrerpolicy="no-referrer"></div>'
        credit=f'<p class="video-credit">{credit_caption(cover,prefix,source_urls(ev)|{video["url"]})}</p>'
    else:
        visual=credit=""
    duration=duration_label(video.get("duration_seconds"))
    badge=f'<span class="video-duration" aria-label="Длительность {e(duration)}">{e(duration)}</span>' if duration else ""
    heading=ev["title"] if own else video["label"]
    publisher=video_source_name(ev,video)
    if publisher and not (cover and cover["source"]==video["url"]): credit+=f'<p class="video-credit">{e(publisher)}</p>'
    dom_id=ev["id"] if own else "video-"+ev["id"]
    supplemental=own and ("visual" in media or bool(cover and media.get("image") and cover["url"]!=media["image"]["url"]))
    context=f'<p class="video-context">{e(ev["what"])}</p>{value_paragraph(ev,"detail-context")}{details(ev,include_image=supplemental,prefix=prefix,include_why=False)}' if own else f'<p class="video-context">{e(ev["title"])}</p>'
    return f'<article class="video-item" {entry_attr(ev,dom_id)}>{visual}{meta(ev)}<h3><a href="{e(video["url"])}">{icon("play")}{e(heading)}</a>{badge}</h3>{context}{credit}{sources(ev,exclude={video["url"]})}</article>'
def edition(ed,prefix=""):
    topics=list(dict.fromkeys(filter_topic(ev["topic"]) for ev in ed["events"]))
    weekly=f'<details class="weekly reader-weekly edition-weekly"><summary>Итоги недели</summary><p>{e(ed["weekly_summary"])}</p></details>' if "weekly_summary" in ed else ""
    news=[ev for ev in ed["events"] if ev.get("kind","news")=="news"]
    reading=[ev for ev in ed["events"] if ev.get("kind","news")=="reading"]
    videos=[ev for ev in ed["events"] if "video" in ev.get("media",{})]
    links=[]
    if news: links.append(f'<a href="#news">{icon("news")}Новости</a>')
    if videos: links.append(f'<a href="#videos">{icon("video")}Видео</a>')
    if reading: links.append(f'<a href="#reading">{icon("read")}Почитать</a>')
    shortcuts=f'<nav class="section-nav" aria-label="Разделы выпуска">{"".join(links)}</nav>' if links else ""
    head=f'<section class="edition-header"><p class="eyebrow"><span class="mode">{e(MODES[ed["mode"]])}</span> {time_tag(ed["date"])}</p><div class="heading-row"><h1>Главное в выпуске</h1></div><details class="coverage"><summary>Охват выпуска и актуальность</summary><p>{e(ed["scope"])}</p><p class="freshness">Дата выпуска фиксирована; после неё сведения не обновлялись.</p></details>{shortcuts}</section>'
    if not ed["events"]:
        return head+weekly+'<p class="empty">При указанном охвате значимых событий не отобрано. Это не утверждение об отсутствии новостей вообще.</p>'
    front=""
    if news:
        lead=f'<section class="lead-section" data-section>{lead_story(news[0],prefix)}</section>'
        brief=f'<section class="news-section" data-section><div class="section-heading"><h2>{icon("news")}Новости</h2><span>кратко</span></div><div class="news-list">{"".join(news_item(ev,prefix) for ev in news[1:])}</div></section>' if len(news)>1 else ""
        front=f'<div class="front-grid" id="news" data-front>{"".join([lead,brief])}</div>'
    watch=""
    if videos:
        watch=f'<section class="magazine-section" id="videos" data-section><div class="section-heading"><h2>{icon("video")}Смотреть</h2><div class="section-actions"><span>Видео от источников</span><div class="scroll-actions" hidden><button type="button" data-scroll="-1" aria-label="Предыдущие видео">{icon("left")}</button><button type="button" data-scroll="1" aria-label="Следующие видео">{icon("chevron")}</button></div></div></div><div class="video-track" role="region" aria-label="Подборка видео, горизонтальная прокрутка" tabindex="0" data-count="{len(videos)}">{"".join(video_item(ev,prefix) for ev in videos)}</div></section>'
    read=""
    if reading:
        read=f'<section class="magazine-section" id="reading" data-section><div class="section-heading"><h2>{icon("read")}Почитать и узнать</h2><span>Исследования · идеи · опыт</span></div><div class="reading-grid">{"".join(reading_item(ev,prefix) for ev in reading)}</div></section>'
    return head+weekly+controls(topics)+front+watch+read+'<p class="empty" data-empty hidden>По этому запросу событий не найдено.</p>'
# Stable editorial navigation, independent of the current issue or source volume.
FEED_TOPICS = (
    "ИИ", "Техника и ПК", "3D-печать", "Домашние системы", "Финансы",
    "Цифровые активы", "Часы", "EDC и стиль", "Дизайн и быт", "Москва",
    "Музыка и DJ", "Наука", "Игры", "Культура", "Путешествия",
    "Здоровье", "Скидки и предложения", "Другое",
)
SOURCE_STREAM_TOPICS = {
    "finance":"Финансы", "crypto-finance":"Цифровые активы",
    "ai":"ИИ", "tech-hardware-software":"Техника и ПК",
    "gear-style-edc":"EDC и стиль","watches":"Часы",
    "design-living":"Дизайн и быт","moscow-city":"Москва",
    "dj-audio-creative":"Музыка и DJ","science-discovery":"Наука",
    "gaming":"Игры","culture":"Культура","travel-outdoors":"Путешествия",
    "health-science":"Здоровье","general":"Другое",
    "3d-printing":"3D-печать","home-lab":"Домашние системы",
}
def feed_topic(event):
    topic=event["topic"]
    t=topic.casefold()
    # Existing combined label appeared on both watches and pocket equipment.
    if t=="часы и edc":
        title=event["title"].casefold()
        return "Часы" if any(word in title for word in ("час","циферблат","watch")) else "EDC и стиль"
    if any(w in t for w in ("скидк","предложен","распродаж")): return "Скидки и предложения"
    if "3d" in t or "печать" in t or "fdm" in t: return "3D-печать"
    if "домашн" in t or "home lab" in t or "сеть" in t or "сети" in t: return "Домашние системы"
    if t=="ии" or t.startswith("ии ") or "искусственн" in t: return "ИИ"
    if any(w in t for w in ("крипт","цифровые активы","блокчейн")): return "Цифровые активы"
    if any(w in t for w in ("финанс","экономик","регулирован","бизнес")): return "Финансы"
    if "часы" in t or "часов" in t or "watch" in t: return "Часы"
    if any(w in t for w in ("edc","одежд","стиль","аксессуар")): return "EDC и стиль"
    if any(w in t for w in ("москва","город")): return "Москва"
    if any(w in t for w in ("музык","аудио","dj")): return "Музыка и DJ"
    if any(w in t for w in ("игры","игров","гейм")): return "Игры"
    if any(w in t for w in ("дизайн","архитектур","быт","интерьер","ремонт")): return "Дизайн и быт"
    if any(w in t for w in ("здоров","медицин")): return "Здоровье"
    if any(w in t for w in ("наук","космос","физик")): return "Наука"
    if any(w in t for w in ("путешеств","туризм","outdoor")): return "Путешествия"
    if any(w in t for w in ("культур","кино","истори","развлеч")): return "Культура"
    if any(w in t for w in ("пк","техник","технолог","желез","систем","софт","программ","платформ","гаджет","linux","windows","macos")): return "Техника и ПК"
    return "Другое"
def feed_topics(event):
    return tuple(dict.fromkeys((feed_topic(event), *event.get("topic_tags",[]))))
def rolling_issues(eds):
    reviewed=[ed for ed in eds if ed["mode"] in ("reviewed","no-news")]
    if not reviewed: return []
    anchor=date.fromisoformat(reviewed[0]["date"])
    cutoff=anchor-timedelta(days=89)
    return [ed for ed in reviewed if cutoff<=date.fromisoformat(ed["date"])<=anchor]
def rolling_controls(events):
    counts={topic:sum(topic in feed_topics(ev) for ev in events) for topic in FEED_TOPICS}
    def chip(topic,label,count,active=False):
        unavailable=' disabled' if not count and topic else ''
        return f'<button type="button" aria-pressed="{str(active).lower()}" data-topic="{e(topic)}"{unavailable}>{e(label)} <span class="chip-count">{count}</span></button>'
    chips=chip("","Все темы",len(events),True)+"".join(chip(t,t,counts[t]) for t in FEED_TOPICS)
    kinds=(("","Все"),("news","Новости"),("reading","Почитать"),("video","Видео"))
    def kind_count(k):
        return sum(not k or ev.get("kind","news")==k or (k=="video" and "video" in ev.get("media",{})) for ev in events)
    kind_buttons="".join(f'<button type="button" data-kind="{k}" aria-pressed="{str(not k).lower()}">{label} <span class="chip-count">{kind_count(k)}</span></button>' for k,label in kinds)
    return f'<div class="feed-controls" data-controls hidden><div class="feed-tools"><div class="kind-filters" role="group" aria-label="Формат">{kind_buttons}</div><label class="search">{icon("search")}<span class="search-label">Поиск</span><input type="search" placeholder="Поиск по ленте…" aria-label="Поиск по ленте" autocomplete="off"></label></div><div class="feed-topic-panel"><div class="feed-topic-heading"><span>Темы</span><span class="topic-current" data-topic-current>Все темы</span></div><div class="feed-topics" role="group" aria-label="Темы ленты">{chips}</div></div><div class="filter-status"><p class="result-count" data-result-count aria-live="polite"></p><button class="reset-filter" type="button" data-reset hidden>Сбросить фильтры</button></div></div>'
def rolling_card(ev,issue_date):
    k=ev.get("kind","news")
    uid=f'{issue_date}-{ev["id"]}'
    has_video=" data-has-video" if "video" in ev.get("media",{}) else ""
    attr=f'id="{e(uid)}" data-searchable data-event="{e(uid)}" data-topic="{e(feed_topic(ev))}" data-kind="{k}" data-topics="{e("|".join(feed_topics(ev)))}"{has_video}'
    fmt={"news":"","reading":"Почитать","video":"Видео"}[k]
    format_label=f'<span class="feed-format">{fmt}</span>' if fmt and not ev["title"].casefold().startswith(fmt.casefold()+":") else ""
    status=ev["status"]
    badge=f'<span class="status" data-status="{status}">{e(LABELS[status])}</span>' if status in {"announcement","beta","reported","proposal"} else ""
    card_meta=f'<p class="card-meta">{format_label}<span class="topic">{e(ev["topic"])}</span>{time_tag(ev["date"])}{badge}</p>'
    media=ev.get("media",{})
    video=media.get("video")
    photo=media.get("image")
    cover=video.get("thumbnail") if video else None
    # Prefer the verified thumbnail. A photo used as the sole video cover must
    # be shown once; a distinct editorial image remains available in details.
    video_image=cover or (photo if k=="video" else None)
    if video_image:
        preview=linked_video_thumbnail(video,video_image,"",source_urls(ev))
    elif photo:
        preview=figure(photo,"",known=source_urls(ev))
    else:
        preview=""
    media_top=f'<div class="feed-media">{preview}</div>' if preview else ""
    diagram=f'<div class="feed-media">{native_visual(media["visual"],source_urls(ev))}</div>' if "visual" in media else ""
    video_link=""
    if video:
        duration=duration_label(video.get("duration_seconds"))
        publisher=video_source_name(ev,video)
        # Keep the destination accessible even when compact mode hides imagery.
        video_link=f'<a class="feed-video-link" href="{e(video["url"])}">{icon("play")}{e(video["label"])}{(" · "+e(duration)) if duration else ""}{(" · "+e(publisher)) if publisher and not (video_image and video_image["source"]==video["url"]) else ""}</a>'
    title=e(ev["title"])
    why=value_paragraph(ev,"feed-why")
    secondary_photo=bool(cover and photo and cover["url"]!=photo["url"])
    more=details(ev,include_image=secondary_photo,include_why=False) if ev.get("next") or secondary_photo else ""
    refs=sources(ev,exclude={video["url"]} if video else ())
    return f'<article class="feed-card" {attr}>{card_meta}<h3>{title}</h3>{media_top}{video_link}<p class="feed-deck">{e(ev["what"])}</p>{why}{diagram}{more}{refs}</article>'
# Index is metadata only; per-day files hold trusted renderer output. The live
# page initially contains a fixed number of cards, not the entire 90-day DOM.
FEED_PAGE_SIZE=12
SOURCE_PAGE_SIZE=30

def paging_options():
    return '<div class="reading-tools"><label><span class="period-caption">Период</span> <select data-period aria-label="Период"><option value="90">90 дней</option><option value="30">30 дней</option><option value="7">7 дней</option><option value="1">Последний выпуск</option></select></label><button type="button" class="compact-toggle" data-compact aria-pressed="false">Компактно</button></div>'

def day_html(head, cards, grid, flag=""):
    body=f'<div class="{grid}">{"".join(cards)}</div>' if cards else '<p class="feed-scope">При проверенном охвате значимых событий не отобрано; это не утверждение об отсутствии новостей вообще.</p>'
    return f'<section class="feed-day" data-feed-day{flag}>{head}{body}</section>'

def write_json(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")

def paged_body(days,limit,grid,index_url,latest,out,kind):
    # Full index holds searchable metadata and headings; only requested day
    # fragments are retrieved by the client. A no-JS reader can use the issue archive.
    remaining=limit;initial=[];meta=[]
    for day in days:
        dt=day['date']; entries=day['rows']; rel=f'reader-data/{kind}/{dt}.json'
        if out is not None: write_json(out/rel,{'date':dt,'cards':{r['id']:card for r,card in entries}})
        meta.append({'date':dt,'head':day['head'],'path':rel,'rows':[r for r,_ in entries],'empty':not entries})
        if remaining>0 and entries:
            cards=[card for _,card in entries[:remaining]];remaining-=len(cards)
            initial.append(day_html(day['head'],cards,grid))
        elif remaining>0 and not entries and kind=='feed':initial.append(day_html(day['head'],[],grid,' data-feed-empty'))
    if out is not None: write_json(out/f'reader-data/{kind}-index.json',{'latest':latest,'pageSize':limit,'grid':grid,'days':meta})
    return f'<div data-paged-feed data-index="{e(index_url)}" data-view="{kind}" data-feed-body>{"".join(initial)}</div><p class="empty" data-empty hidden>По этому запросу ничего не найдено.</p><div class="load-row" data-load-row hidden><button type="button" data-load-more>Показать ещё</button><span data-page-status aria-live="polite"></span></div>'

def rolling_feed(eds,out=None):
    issues=rolling_issues(eds)
    if not issues:return edition(eds[0])
    all_events=[ev for ed in issues for ev in ed["events"]]
    latest=issues[0]["date"];oldest=issues[-1]["date"]
    scope=f'С {date_label(oldest)}.'
    heading=f'<section class="feed-heading"><div class="feed-heading-row"><h1>Лента новостей</h1><details class="coverage reader-about"><summary>О ленте</summary><p>{e(scope)} Поиск и фильтры по опубликованным материалам за 90 дней. <a href="dispatches.html">Исторический архив отдельно</a>.</p></details></div></section>'
    days=[]
    for ed in issues:
        dt=ed['date'];weekly=f'<details class="weekly reader-weekly"><summary>Итоги недели</summary><p>{e(ed["weekly_summary"])}</p></details>' if "weekly_summary" in ed else ""
        head=f'<div class="feed-day-head"><h2>{time_tag(dt)}</h2><div class="day-links">{weekly}<details class="coverage"><summary>О выпуске</summary><p>{e(ed["scope"])}</p></details><a href="editions/{e(dt)}.html" aria-label="Весь выпуск">Выпуск</a></div></div>'
        rows=[]
        for ev in ed['events']:
            uid=f'{dt}-{ev["id"]}'
            search=' '.join((ev['title'],ev['what'],ev['why'],ev.get('next',''),ev['topic'],ev['date'],date_label(ev['date']),*(s['name'] for s in ev['sources'])))
            rows.append(({'id':uid,'topic':list(feed_topics(ev)),'kind':ev.get('kind','news'),'video':'video' in ev.get('media',{}),'search':search},rolling_card(ev,dt)))
        days.append({'date':dt,'head':head,'rows':rows})
    controls=rolling_controls(all_events).replace('<div class="feed-topic-panel">','<div class="reader-options"><div class="feed-topic-panel">',1).replace('<div class="filter-status">',paging_options()+'</div><div class="filter-status">')
    body=paged_body(days,FEED_PAGE_SIZE,'feed-grid','reader-data/feed-index.json',latest,out,'feed')
    return heading+controls+body+'<noscript><p>Остальные выпуски доступны через <a href="dispatches.html">архив</a>.</p></noscript>'

def source_topic(row):
    # Do not mutate historical JSON; the displayed facet is reclassified from
    # its actual title rather than the publisher’s default topical channel.
    return SOURCE_STREAM_TOPICS[title_topic(row['title'],row['stream'],row['source_name'])]

def source_card(row, uid):
    tag=source_topic(row)
    return f'<article class="source-card" id="{e(uid)}" data-searchable data-source="{e(row["source_name"])}" data-topic="{e(tag)}"><p class="card-meta"><span class="topic">{e(tag)}</span>{e(row["source_name"])} {time_tag(row["source_date"])}</p><h3><a href="{e(row["url"])}">{e(row["title"])} {icon("external")}</a></h3></article>'

def source_entries(links):
    entries=[]
    for row in sorted(links,key=lambda x:(x["source_date"],source_topic(x)!="Другое"),reverse=True):
        uid='source-'+hashlib.sha256(row['url'].encode()).hexdigest()[:24]
        tag=source_topic(row)
        entries.append(({'id':uid,'topic':[tag],'source':row['source_name'],'search':' '.join((row['title'],row['source_name'],row['source_date'],date_label(row['source_date']),tag))},source_card(row,uid)))
    return entries

def source_feed(eds,out=None):
    issues=rolling_issues(eds);seen=set();grouped=[]
    for ed in issues:
        links=[]
        # Collector already orders within each day by full source timestamp.
        for row in ed.get('source_links',[]):
            if row['url'] in seen:continue
            seen.add(row['url']);links.append(row)
        if links:grouped.append((ed['date'],links))
    rows=[row for _,links in grouped for row in links]
    desc='<p class="feed-scope">Свежие ссылки на публикации. Заголовки источников без редакционной проверки. <a href="../index.html">Проверенные материалы</a>.</p>'
    heading='<section class="feed-heading"><h1>Из источников</h1>'+desc+'</section>'
    # Preserve complete dated collections independently of the rolling window
    # and cross-day discovery deduplication. Older routes remain publishable.
    if out is not None:
        for ed in eds:
            links=ed.get('source_links',[])
            if ed['mode']=='pilot' or not links:continue
            day=ed['date'];entries=source_entries(links)
            dated_heading='<section class="feed-heading"><h1>Из источников</h1><p class="feed-scope">Заголовки источников за выбранный день. <a href="index.html">Все источники</a>.</p></section>'
            head=f'<div class="feed-day-head"><h2>{time_tag(day)}</h2><a href="../editions/{day}.html">Выпуск</a></div>'
            (out/'sources'/f'{day}.html').write_text(page('Источники '+day,dated_heading+day_html(head,[card for _,card in entries],'source-grid'),'../',current='sources'),encoding='utf-8')
    if not rows:return heading+'<p class="empty">Широкая лента ещё не наполнена. Ссылки появятся после следующего сбора с новым форматом; предыдущие выпуски не восстановлены задним числом.</p>'
    domains=sorted({row['source_name'] for row in rows},key=str.casefold)
    counts={topic:sum(source_topic(row)==topic for row in rows) for topic in FEED_TOPICS}
    def chip(topic,label,count,active=False):
        unavailable=' disabled' if not count and topic else ''
        return f'<button type="button" aria-pressed="{str(active).lower()}" data-topic="{e(topic)}"{unavailable}>{e(label)} <span class="chip-count">{count}</span></button>'
    chips=chip('','Все темы',len(rows),True)+''.join(chip(t,t,counts[t]) for t in FEED_TOPICS)
    opts='<option value="">Все источники</option>'+''.join(f'<option value="{e(x)}">{e(x)}</option>' for x in domains)
    controls=f'<div class="feed-controls" data-controls hidden><div class="feed-tools"><label class="source-select-label">Источник <select data-source-select aria-label="Источник">{opts}</select></label><label class="search">{icon("search")}<span class="search-label">Поиск</span><input type="search" placeholder="Поиск по источникам…" aria-label="Поиск по источникам" autocomplete="off"></label></div><div class="reader-options"><div class="feed-topic-panel"><div class="feed-topic-heading"><span>Темы</span><span class="topic-current" data-topic-current>Все темы</span></div><div class="feed-topics" role="group" aria-label="Темы источников">{chips}</div></div>{paging_options()}</div><div class="filter-status"><p class="result-count" data-result-count aria-live="polite"></p><button class="reset-filter" type="button" data-reset hidden>Сбросить фильтры</button></div></div>'
    days=[]
    full_counts={ed['date']:len(ed.get('source_links',[])) for ed in issues}
    for day,links in grouped:
        entries=source_entries(links)
        head=f'<div class="feed-day-head"><h2>{time_tag(day)}</h2><a href="{day}.html">Все ссылки · {full_counts[day]}</a></div>'
        days.append({'date':day,'head':head,'rows':entries})
    latest=issues[0]['date']
    fallback='<noscript><p>Все дни: '+ ' · '.join(f'<a href="{day}.html">{e(date_label(day))}</a>' for day,_ in grouped)+'</p></noscript>'
    return heading+controls+paged_body(days,SOURCE_PAGE_SIZE,'source-grid','../reader-data/sources-index.json',latest,out,'sources')+fallback
def copy_assets(eds,out):
    dst=out/"edition-assets";dst.mkdir(exist_ok=True)
    for name in ("reader.css","reader.js"):
        shutil.copyfile(ASSET_DIR/name,dst/name)
    def copy(value):
        if not value.startswith("https://"):
            target=out/value;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/"site"/value,target)
    for ed in eds:
        for ev in ed["events"]:
            media=ev.get("media",{})
            images=[media["image"]] if "image" in media else []
            if "video" in media and "thumbnail" in media["video"]: images.append(media["video"]["thumbnail"])
            for image in images:
                copy(image["url"])
                if "license" in image: copy(image["license"])
def build(eds,out):
    out.mkdir(parents=True,exist_ok=True)
    (out/"dispatches").mkdir(exist_ok=True)
    (out/"editions").mkdir(exist_ok=True)
    (out/".nojekyll").touch()
    copy_assets(eds,out)
    (out/"index.html").write_text(page("Лента",rolling_feed(eds,out),current="home"),encoding="utf-8")
    newlinks=[]
    for ed in eds:
        path=f'editions/{ed["date"]}.html'
        (out/path).write_text(page(ed["date"],edition(ed,"../"),"../",current="home"),encoding="utf-8")
        source_link=f' · <a href="sources/{ed["date"]}.html">Источники ({len(ed["source_links"])})</a>' if ed['mode']!='pilot' and ed.get('source_links') else ''
        newlinks.append(f'<li class="archive-item" data-searchable>{time_tag(ed["date"])}<a href="{path}">{e(MODES[ed["mode"]])} · {len(ed["events"])} событий</a>{source_link}</li>')
    oldlinks=[]
    historical=(load_dispatch(path) for path in DISPATCH_DIR.rglob("*.md"))
    for dis in sorted((dis for dis in historical if dis is not None),key=lambda dis:(dis.date,dis.output_name),reverse=True):
        name=dis.output_name
        content=f'<section class="secondary"><p class="eyebrow">Исторический выпуск · {time_tag(dis.date)} (архив до 30.10.2026)</p><p class="archive-warning"><strong>Исторический материал:</strong> редакционная перепроверка не проведена; возможны неточности. Не считать текущей новостью или подтверждённым выводом.</p><h1 class="page-heading">{e(dis.title)}</h1><div class="legacy-body">{markdown_to_html(dis.body)}</div></section>'
        (out/"dispatches"/name).write_text(page(dis.title,content,"../",current="archive"),encoding="utf-8")
        oldlinks.append(f'<li class="archive-item" data-searchable>{time_tag(dis.date)}<a href="dispatches/{e(name)}">{e(dis.title)}</a></li>')
    archive='<section class="secondary"><h1 class="page-heading">Архив выпусков</h1>'+controls([],archive=True)+'<section class="archive-section"><h2>Новый формат</h2><ul class="archive-list">'+ "".join(newlinks)+'</ul></section><section class="archive-section"><h2>Исторические публикации</h2><p class="archive-warning">До 30.10.2026. Сохранены опубликованные материалы без повторного сбора старых лент. Это исторические материалы; их редакционная перепроверка не проведена, возможны смысловые ошибки.</p><ul class="archive-list">'+"".join(oldlinks)+'</ul></section><p class="empty" data-empty hidden>По этому запросу выпусков не найдено.</p></section>'
    (out/"dispatches.html").write_text(page("Архив",archive,current="archive"),encoding="utf-8")
    for route,target in [("today.html","index.html"),("news/index.html","../index.html"),("digests/index.html","../dispatches.html")]:
        p=out/route;p.parent.mkdir(exist_ok=True)
        p.write_text(page("Раздел перенесён",f'<section class="secondary"><h1 class="page-heading">Раздел перенесён</h1><p><a href="{target}">Перейти к выпуску или архиву</a></p></section>',"../" if "/" in route else ""),encoding="utf-8")
    (out/"sources").mkdir(exist_ok=True)
    (out/"sources"/"index.html").write_text(page("Из источников",source_feed(eds,out),"../",current="sources"),encoding="utf-8")
    print(f"Built {len(eds)} editions, {len(oldlinks)} historical published dispatches")
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--data",type=Path,default=ROOT/"data/editions.json")
    parser.add_argument("--output",type=Path,default=ROOT/"dist")
    parser.add_argument("--publish",action="store_true",help="Refuse pilot-only data for deployment")
    args=parser.parse_args()
    eds=validate(json.loads(args.data.read_text(encoding="utf-8")))
    if args.publish and eds[0]["mode"]=="pilot": raise SystemExit("Pilot edition is not approved for publication")
    build(eds,args.output)
if __name__=="__main__": main()
