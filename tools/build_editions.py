#!/usr/bin/env python3
"""Offline public edition renderer. No remote IO or clock-dependent freshness."""
from __future__ import annotations
import argparse
import html
import ipaddress
import json
import re
import shutil
import xml.etree.ElementTree as ET
from datetime import date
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
def validate_media(media):
    keys(media,[],["image","video"])
    if not media: raise ValueError("empty media object")
    if "image" in media: validate_image(media["image"])
    if "video" in media:
        video=media["video"]
        keys(video,["url","label"],["thumbnail"])
        url(video["url"]);plain(video["label"])
        if "thumbnail" in video: validate_image(video["thumbnail"])
def validate(data):
    keys(data, ["editions"])
    eds=data["editions"]
    if not isinstance(eds,list) or not eds: raise ValueError("editions required")
    dates=set()
    for ed in eds:
        keys(ed, ["date","mode","scope","events"], ["weekly_summary"])
        dt=iso(ed["date"]); plain(ed["scope"])
        if dt in dates or ed["mode"] not in MODES: raise ValueError("duplicate issue or invalid mode")
        dates.add(dt)
        if "weekly_summary" in ed: plain(ed["weekly_summary"])
        events=ed["events"]
        if not isinstance(events,list) or (not events)!=(ed["mode"]=="no-news"): raise ValueError("empty edition must explicitly be no-news")
        ids=set(); urls=set()
        for event in events:
            keys(event, ["id","date","topic","title","status","what","why","sources"], ["next","media"])
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", plain(event["id"])) or event["id"] in ids: raise ValueError("invalid or duplicate event id")
            ids.add(event["id"])
            if iso(event["date"])>dt or event["status"] not in LABELS: raise ValueError("event date/status invalid")
            for k in ("topic","title","what","why"): plain(event[k])
            if "next" in event: plain(event["next"])
            if "media" in event: validate_media(event["media"])
            if not isinstance(event["sources"],list) or not event["sources"]: raise ValueError("sources required")
            for source in event["sources"]:
                keys(source,["name","url"]); plain(source["name"]); link=url(source["url"])
                if link in urls: raise ValueError("duplicate source within edition")
                urls.add(link)
    return sorted(eds,key=lambda ed:ed["date"],reverse=True)
def e(s): return html.escape(str(s),quote=True)
def page(title,body,prefix="",current=""):
    home=' aria-current="page"' if current=="home" else ""
    archive=' aria-current="page"' if current=="archive" else ""
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} — News Dispatch</title><link rel="stylesheet" href="{prefix}edition-assets/reader.css">
<script src="{prefix}edition-assets/reader.js"></script></head><body>
<a class="skip" href="#content">К содержанию</a>
<header class="masthead"><div class="shell masthead-inner">
<a class="brand" href="{prefix}index.html"><span class="brand-mark" aria-hidden="true">ND</span>News Dispatch</a>
<nav class="navigation" aria-label="Навигация">
<a href="{prefix}index.html"{home}>Выпуск</a><a href="{prefix}dispatches.html"{archive}>Архив</a>
<label class="theme">Тема <select id="theme" aria-label="Цветовая тема"><option value="system">Система</option><option value="light">Светлая</option><option value="dark">Тёмная</option></select></label>
</nav></div></header>
<main id="content" class="shell">{body}</main>
<footer class="site-footer"><div class="shell"><p>Источники приведены к каждому событию. Новость, заявление источника и редакционная оценка различаются.</p></div></footer>
</body></html>"""
def relative(value,prefix):
    return value if value.startswith("https://") else prefix+value
def figure(image,prefix,lead=False):
    license_link=f' · <a href="{e(relative(image["license"],prefix))}">Лицензия</a>' if "license" in image else ""
    lazy="" if lead else ' loading="lazy"'
    return f'<figure class="media-figure"><img src="{e(relative(image["url"],prefix))}" alt="{e(image["alt"])}" width="{image["width"]}" height="{image["height"]}"{lazy} decoding="async" referrerpolicy="no-referrer"><figcaption>{e(image["credit"])} · <a href="{e(image["source"])}">Источник изображения</a>{license_link}</figcaption></figure>'
def event_media(ev,prefix,lead=False):
    media=ev.get("media",{})
    out=figure(media["image"],prefix,lead) if "image" in media else ""
    if "video" in media:
        video=media["video"]
        thumb=figure(video["thumbnail"],prefix,lead) if "thumbnail" in video else ""
        out+=thumb+f'<a class="video-link" href="{e(video["url"])}">{e(video["label"])} <span aria-hidden="true">↗</span></a>'
    return out
def filter_topic(topic):
    return "ИИ" if topic=="ИИ" or topic.startswith("ИИ ") else topic
def controls(topics,archive=False):
    buttons="" if archive else '<div class="filters" role="group" aria-label="Темы"><button type="button" aria-pressed="true" data-topic="">Все темы</button>'+''.join(f'<button type="button" aria-pressed="false" data-topic="{e(topic)}">{e(topic)}</button>' for topic in topics)+'</div>'
    label="Поиск по архиву" if archive else "Поиск по выпуску"
    return f'<div class="toolbar" data-controls hidden>{buttons}<label class="search"><span class="search-label">Поиск</span><input type="search" placeholder="Найти…" aria-label="{label}" autocomplete="off"></label></div><p class="result-count" data-result-count aria-live="polite"></p>'
def card(ev,prefix="",lead=False):
    links="".join(f'<a href="{e(s["url"])}">{e(s["name"])} ↗</a>' for s in ev["sources"])
    next_line=f'<div><h3>Что дальше</h3><p>{e(ev["next"])}</p></div>' if "next" in ev else ""
    what=f'<div class="card-what"><p class="lede">{e(ev["what"])}</p>'
    why=f'<div class="analysis-block"><h3>Почему важно</h3><p>{e(ev["why"])}</p></div>{next_line}'
    media=event_media(ev,prefix,lead)
    if lead:
        if media: content=f'<div class="lead-text">{what}{why}</div><div class="media-column">{media}</div></div>'
        else: content=f'<div class="lead-text">{what}</div><div class="card-what">{why}</div></div>'
    else: content=f'{media}{what}{why}</div>'
    badge='<span class="lead-label">Главное</span>' if lead else ""
    return f'<article class="card{" lead" if lead else ""}" id="{e(ev["id"])}" data-searchable data-topic="{e(filter_topic(ev["topic"]))}"><p class="card-meta">{badge}<span class="topic">{e(ev["topic"])}</span><time datetime="{ev["date"]}">{ev["date"]}</time><span class="status" data-status="{ev["status"]}">{e(LABELS[ev["status"]])}</span></p><h2 class="card-title">{e(ev["title"])}</h2>{content}<p class="sources"><strong>Источник:</strong>{links}</p></article>'
def edition(ed,prefix=""):
    topics=list(dict.fromkeys(filter_topic(ev["topic"]) for ev in ed["events"]))
    weekly=f'<section class="weekly"><h2>Итоги недели</h2><p>{e(ed["weekly_summary"])}</p></section>' if "weekly_summary" in ed else ""
    head=f'<section class="edition-header"><p class="eyebrow"><span class="mode">{e(MODES[ed["mode"]])}</span> <time datetime="{ed["date"]}">{ed["date"]}</time></p><div class="heading-row"><h1>Главное в выпуске</h1><p class="edition-count"><strong>{len(ed["events"])}</strong> событий</p></div><details class="coverage"><summary>Охват выпуска и актуальность</summary><p>{e(ed["scope"])}</p><p class="freshness">Дата выпуска фиксирована; после неё сведения не обновлялись.</p></details></section>'
    if not ed["events"]:
        return head+weekly+'<p class="empty">При указанном охвате значимых событий не отобрано. Это не утверждение об отсутствии новостей вообще.</p>'
    cards="".join(card(ev,prefix,i==0) for i,ev in enumerate(ed["events"]))
    return head+weekly+controls(topics)+f'<div class="card-grid">{cards}</div><p class="empty" data-empty hidden>По этому запросу событий не найдено.</p>'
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
    (out/"index.html").write_text(page("Последний выпуск",edition(eds[0]),current="home"),encoding="utf-8")
    newlinks=[]
    for ed in eds:
        path=f'editions/{ed["date"]}.html'
        (out/path).write_text(page(ed["date"],edition(ed,"../"),"../",current="home"),encoding="utf-8")
        newlinks.append(f'<li class="archive-item" data-searchable><time datetime="{ed["date"]}">{ed["date"]}</time><a href="{path}">{e(MODES[ed["mode"]])} · {len(ed["events"])} событий</a></li>')
    oldlinks=[]
    for path in sorted(DISPATCH_DIR.rglob("*.md"),reverse=True):
        dis=load_dispatch(path)
        if dis is None: continue
        name=dis.output_name
        content=f'<section class="secondary"><p class="eyebrow">Исторический выпуск · {e(dis.date)} (архив до 30.10.2026)</p><p class="archive-warning"><strong>Исторический материал:</strong> редакционная перепроверка не проведена; возможны неточности. Не считать текущей новостью или подтверждённым выводом.</p><h1 class="page-heading">{e(dis.title)}</h1><div class="legacy-body">{markdown_to_html(dis.body)}</div></section>'
        (out/"dispatches"/name).write_text(page(dis.title,content,"../",current="archive"),encoding="utf-8")
        oldlinks.append(f'<li class="archive-item" data-searchable><time>{e(dis.date)}</time><a href="dispatches/{e(name)}">{e(dis.title)}</a></li>')
    archive='<section class="secondary"><h1 class="page-heading">Архив выпусков</h1>'+controls([],archive=True)+'<section class="archive-section"><h2>Новый формат</h2><ul class="archive-list">'+ "".join(newlinks)+'</ul></section><section class="archive-section"><h2>Исторические публикации</h2><p class="archive-warning">До 30.10.2026. Сохранены опубликованные материалы без повторного сбора старых лент. Это исторические материалы; их редакционная перепроверка не проведена, возможны смысловые ошибки.</p><ul class="archive-list">'+"".join(oldlinks)+'</ul></section><p class="empty" data-empty hidden>По этому запросу выпусков не найдено.</p></section>'
    (out/"dispatches.html").write_text(page("Архив",archive,current="archive"),encoding="utf-8")
    for route,target in [("today.html","index.html"),("news/index.html","../index.html"),("digests/index.html","../dispatches.html"),("sources/index.html","../index.html")]:
        p=out/route;p.parent.mkdir(exist_ok=True)
        p.write_text(page("Раздел перенесён",f'<section class="secondary"><h1 class="page-heading">Раздел перенесён</h1><p><a href="{target}">Перейти к выпуску или архиву</a></p></section>',"../" if "/" in route else ""),encoding="utf-8")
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
