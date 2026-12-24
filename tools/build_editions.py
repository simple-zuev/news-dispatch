#!/usr/bin/env python3
"""Offline public edition renderer. No remote IO or clock-dependent freshness."""
from __future__ import annotations
import argparse
import html
import ipaddress
import json
import re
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
            keys(event, ["id","date","topic","title","status","what","why","sources"], ["next"])
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", plain(event["id"])) or event["id"] in ids: raise ValueError("invalid or duplicate event id")
            ids.add(event["id"])
            if iso(event["date"])>dt or event["status"] not in LABELS: raise ValueError("event date/status invalid")
            for k in ("topic","title","what","why"): plain(event[k])
            if "next" in event: plain(event["next"])
            if not isinstance(event["sources"],list) or not event["sources"]: raise ValueError("sources required")
            for source in event["sources"]:
                keys(source,["name","url"]); plain(source["name"]); link=url(source["url"])
                if link in urls: raise ValueError("duplicate source within edition")
                urls.add(link)
    return sorted(eds,key=lambda ed:ed["date"],reverse=True)
def e(s): return html.escape(str(s),quote=True)
CSS="""*{box-sizing:border-box}body{margin:0;background:#f8f6f1;color:#232c35;font:17px/1.6 system-ui,sans-serif}main,header,footer{max-width:780px;margin:auto;padding:20px 24px}header{border-bottom:1px solid #d5d8d5}nav{display:flex;gap:20px;flex-wrap:wrap;font-size:15px}a{color:#145c63;text-underline-offset:3px}h1{font-size:clamp(2rem,7vw,3rem);line-height:1.12;margin:.4em 0}h2{font-size:1.35rem;line-height:1.35;margin:.35em 0}p{margin:.5em 0}article{padding:25px 0;border-top:1px solid #d5d8d5}.meta{color:#53606b;font-size:.88rem}.status{background:#e8e4d8;border-radius:4px;padding:3px 8px}blockquote{margin:0;padding:0 12px;border-left:3px solid #9a7d48}footer{border-top:1px solid #d5d8d5;font-size:.88rem}li{margin:8px 0}a:focus-visible{outline:2px solid #145c63}"""
def page(title,body,prefix=""):
    return f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} — News Dispatch</title><style>{CSS}</style></head><body><header><nav aria-label="Навигация"><a href="{prefix}index.html">News Dispatch</a><a href="{prefix}dispatches.html">Архив</a></nav></header><main>{body}</main><footer>Источники приведены к каждому событию. Новость, заявление источника и редакционная оценка различаются.</footer></body></html>'
def card(ev):
    links=" · ".join(f'<a href="{e(s["url"])}">{e(s["name"])}</a>' for s in ev["sources"])
    next_line=f'<p><strong>Что дальше.</strong> {e(ev["next"])}</p>' if "next" in ev else ""
    return f'<article id="{e(ev["id"])}"><p class="meta">{e(ev["topic"])} · <time datetime="{ev["date"]}">{ev["date"]}</time> · <span class="status">{e(LABELS[ev["status"]])}</span></p><h2>{e(ev["title"])}</h2><p>{e(ev["what"])}</p><p><strong>Почему важно.</strong> {e(ev["why"])}</p>{next_line}<p class="meta">Источник: {links}</p></article>'
def edition(ed):
    cards="".join(card(ev) for ev in ed["events"]) or "<p>При указанном охвате значимых событий не отобрано. Это не утверждение об отсутствии новостей вообще.</p>"
    weekly=f'<section><h2>Итоги недели</h2><p>{e(ed["weekly_summary"])}</p></section>' if "weekly_summary" in ed else ""
    return f'<p class="meta">{e(MODES[ed["mode"]])} · <time datetime="{ed["date"]}">{ed["date"]}</time></p><h1>Что изменилось и почему это важно</h1><p>{e(ed["scope"])}</p><p class="meta">Дата выпуска фиксирована; после неё сведения не обновлялись.</p>{weekly}{cards}'
def build(eds,out):
    out.mkdir(parents=True,exist_ok=True)
    (out/"dispatches").mkdir(exist_ok=True)
    (out/"editions").mkdir(exist_ok=True)
    (out/".nojekyll").touch()
    (out/"index.html").write_text(page("Последний выпуск",edition(eds[0])),encoding="utf-8")
    newlinks=[]
    for ed in eds:
        path=f'editions/{ed["date"]}.html'
        (out/path).write_text(page(ed["date"],edition(ed),"../"),encoding="utf-8")
        newlinks.append(f'<li><a href="{path}">{ed["date"]} · {e(MODES[ed["mode"]])}</a></li>')
    oldlinks=[]
    for path in sorted(DISPATCH_DIR.rglob("*.md"),reverse=True):
        dis=load_dispatch(path)
        if dis is None: continue
        name=dis.output_name
        content=f'<p class="meta">Исторический выпуск · {e(dis.date)} (архив до 30.10.2026)</p><p><strong>Исторический материал:</strong> редакционная перепроверка не проведена; возможны неточности. Не считать текущей новостью или подтверждённым выводом.</p><h1>{e(dis.title)}</h1>{markdown_to_html(dis.body)}'
        (out/"dispatches"/name).write_text(page(dis.title,content,"../"),encoding="utf-8")
        oldlinks.append(f'<li><time>{e(dis.date)}</time> · <a href="dispatches/{e(name)}">{e(dis.title)}</a></li>')
    archive='<h1>Архив выпусков</h1><h2>Новый формат</h2><ul>'+"".join(newlinks)+'</ul><h2>Исторические публикации</h2><p>До 30.10.2026. Сохранены опубликованные материалы без повторного сбора старых лент. Это исторические материалы; их редакционная перепроверка не проведена, возможны смысловые ошибки.</p><ul>'+"".join(oldlinks)+'</ul>'
    (out/"dispatches.html").write_text(page("Архив",archive),encoding="utf-8")
    for route,target in [("today.html","index.html"),("news/index.html","../index.html"),("digests/index.html","../dispatches.html"),("sources/index.html","../index.html")]:
        p=out/route;p.parent.mkdir(exist_ok=True)
        p.write_text(page("Раздел перенесён",f'<h1>Раздел перенесён</h1><p><a href="{target}">Перейти к выпуску или архиву</a></p>',"../" if "/" in route else ""),encoding="utf-8")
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
