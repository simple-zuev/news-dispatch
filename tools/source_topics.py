"""Conservative title routing for general publishers. No profile or network IO.
A publisher is provenance, not proof of the subject of every headline.
"""
import re

RULES=(
 ('3d-printing',r'\b(?:3[dд][ -]?(?:print(?:er|ing)?|принтер\w*|печат\w*|сканер\w*)|тр[её]хмерн\w*\s+принтер\w*|fdm|bambu lab|snapmaker|prusaslicer|orcaslicer)\b'),
 ('home-lab',r'\b(?:home assistant|home lab|homelab|openwrt|proxmox|tailscale|true ?nas|nas)\b'),
 ('moscow-city',r'\b(?:москв\w*|московск\w*|собянин\w*|вднх|мцд|мцк|москвич\w*|москульт\w*|москультура|мостранс\w*)\b'),
 ('ai',r'\b(?:искусственн\w+ интеллект\w*|нейросет\w*|языков\w+ модел\w*|llm|chatgpt|gemini|deepseek|claude|qwen|gpt[- ]?\d+)\b'),
 ('gaming',r'\b(?:steam|playstation|xbox|nintendo switch|steam deck|видеоигр\w*|игров\w+ консол\w*|компьютерн\w+ игр\w*)\b'),
 ('culture',r'\b(?:фильм\w*|сериал\w*|кинотеатр\w*|кинопремьер\w*|трейлер\w*|книжн\w+ фестивал\w*)\b'),
 ('health-science',r'\b(?:здравоохранени\w*|вакцин\w*|клиническ\w+ исследован\w*|медицинск\w+ исследован\w*)\b'),
 ('science-discovery',r'\b(?:телескоп\w*|астроном\w*|экзопланет\w*|землетрясени\w*|квантов\w+ физик\w*|nasa|космическ\w+ телескоп\w*)\b'),
 ('finance',r'\b(?:банк россии|фнс|инфляц\w*|банк\w*|кредит\w*|вклад\w*|курс\w* (?:рубл\w*|доллар\w*)|(?:рубл\w*|доллар\w*) (?:укреп\w*|ослаб\w*|вырос\w*|упал\w*)|бюджет\w*|экономик\w*|бирж\w*|финанс\w*|ключев\w+ ставк\w*|фондов\w+ рын\w*|налог\w*|облигац\w*)\b'),
 ('travel-outdoors',r'\b(?:турист\w*|турэксперт\w*|путешеств\w*|туризм\w*)\b'),
)
PATTERNS=tuple((topic,re.compile(pattern,re.I)) for topic,pattern in RULES)

def title_topic(title, default, source_name=""):
    """Only override broad groups, not specialized, explicitly curated feeds.
    Ambiguous or out-of-region city-publisher headlines are 'general'."""
    if default=='moscow-city' or (default=='finance' and source_name in {'Коммерсантъ','РБК'}):
        # Never use publisher name or the word 'capital' alone as geography.
        for stream, pattern in PATTERNS:
            if pattern.search(title):return stream
        return 'general'
    if default in {'tech-hardware-software','general'}:
        for stream, pattern in PATTERNS:
            if stream=='moscow-city' and default=='tech-hardware-software':continue
            if pattern.search(title):return stream
    return default
