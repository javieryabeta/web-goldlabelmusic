"""Construye el catálogo de Gold Label Press a partir del RSS público."""
import argparse
import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import urlopen

FEED = "https://goldlabelpress.substack.com/feed"
PREVIOUS = "https://www.goldlabelmusic.com/press-data.json"


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower())
                   if unicodedata.category(c) != "Mn")


class ContentInfo(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.image = ""

    def handle_data(self, data):
        self.text.append(data)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "img" and not self.image:
            self.image = a.get("src") or a.get("data-src") or ""


def inspect_html(value):
    parser = ContentInfo()
    parser.feed(value or "")
    return " ".join(" ".join(parser.text).split()), parser.image


RULES = {
    "videoclips": [
        r"\bvideoclips?\b", r"\bvideo musical\b", r"\bvideo oficial\b",
        r"\bcast de rodaje\b", r"\bentre bastidores del rodaje\b",
    ],
    "lanzamientos": [
        r"\blanzamiento[s]?\b", r"\b(?:lanza|lanzan|estrena|estrenan)\b",
        r"\b(?:nuevo|nueva) (?:single|sencillo|album|cancion|tema|ep)\b",
        r"\bdisponible en (?:plataformas|spotify)\b", r"\bestreno[s]?\b",
    ],
    "artistas": [
        r"\bbiografia\b", r"\btrayectoria\b", r"\brecorrido artistico\b",
        r"\bcarrera (?:artistica|musical)\b", r"\bentrevista[s]?\b",
        r"\b(?:cantante|interprete|pianista|compositor|compositora)\b",
        r"\bformacion (?:artistica|escenica|musical)\b",
    ],
    "actualidad": [
        r"\b(?:industria|mercado|festival|premios|congreso|iniciativa)\b",
        r"\b(?:sello discografico|podcasthon|noticia[s]?)\b",
    ],
}


def classify(title, excerpt):
    title, excerpt = normalize(title), normalize(excerpt)
    scores = {}
    for category, patterns in RULES.items():
        scores[category] = sum(
            3 * bool(re.search(pattern, title)) + bool(re.search(pattern, excerpt))
            for pattern in patterns
        )
    # En empates se conserva el orden de RULES.
    best = max(scores, key=scores.get)
    return best if scores[best] else "actualidad"


def date_key(value):
    try:
        return parsedate_to_datetime(value).strftime("%Y-%m")
    except (ValueError, TypeError, OverflowError):
        match = re.match(r"^(\d{4}-\d{2})", value or "")
        return match.group(1) if match else ""


def sort_date(item):
    value = item.get("pubDate") or ""
    try:
        date = parsedate_to_datetime(value)
    except (ValueError, TypeError, OverflowError):
        try:
            date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return ""
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return date.astimezone(timezone.utc).isoformat()


def parse_feed(raw):
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ValueError("La respuesta no es un RSS válido")
    result = []
    for item in channel.findall("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or urlparse(link).scheme not in ("http", "https"):
            continue
        enclosure = item.find("enclosure")
        if enclosure is not None and enclosure.get("type", "").startswith("audio/"):
            continue
        if enclosure is not None and re.search(r"\.mp3(?:\?|$)", enclosure.get("url", ""), re.I):
            continue
        description = item.findtext("description") or ""
        content = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or description
        excerpt, _ = inspect_html(description)
        _, image = inspect_html(content)
        if enclosure is not None and enclosure.get("type", "").startswith("image/"):
            image = enclosure.get("url") or image
        date = item.findtext("pubDate") or ""
        result.append({
            "title": html.unescape(title), "link": link, "pubDate": date,
            "periodKey": date_key(date), "excerpt": excerpt[:420],
            "contentHtml": content, "image": image,
            "categories": [classify(title, excerpt)], "isAudio": False,
        })
    if not result:
        raise ValueError("El RSS no contiene artículos utilizables")
    return result


def read_snapshot(path):
    source = Path(path).read_text(encoding="utf-8-sig")
    match = re.search(r"const\s+PRESS_SNAPSHOT\s*=\s*", source)
    if not match:
        return []
    return json.JSONDecoder().raw_decode(source[match.end():])[0]


def read_previous(url):
    try:
        with urlopen(url, timeout=30) as response:
            data = json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return []
        raise
    if not isinstance(data, list):
        raise ValueError("La copia publicada tiene un formato inesperado")
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--feed-file")
    parser.add_argument("--previous-url")
    parser.add_argument("--previous-file")
    parser.add_argument("--require-previous", action="store_true")
    parser.add_argument("--html", default="press.html")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.feed_file:
        raw = Path(args.feed_file).read_bytes()
    else:
        with urlopen(FEED, timeout=45) as response:
            raw = response.read()
    new = parse_feed(raw)
    old = read_snapshot(args.html)
    if args.previous_file:
        old += json.loads(Path(args.previous_file).read_text(encoding="utf-8"))
    if args.previous_url:
        published = read_previous(args.previous_url)
        if args.require_previous and not published:
            print("Aún no hay catálogo publicado. Ejecuta primero una publicación manual.")
            return 3
        old += published
    by_link = {}
    for item in old:
        if item.get("link"):
            by_link[item["link"].rstrip("/")] = item
    for item in new:
        key = item["link"].rstrip("/")
        previous = by_link.get(key, {})
        if previous.get("categories"):
            item["categories"] = previous["categories"]
        for field in ("contentHtml", "image", "excerpt"):
            if not item.get(field) and previous.get(field):
                item[field] = previous[field]
        by_link[key] = item
    items = sorted(by_link.values(),
                   key=sort_date,
                   reverse=True)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"Catálogo preparado: {len(items)} artículos")
    for category in RULES:
        print(category, sum(category in item.get("categories", []) for item in items))
    print("Ejemplos recientes:")
    for item in items[:8]:
        print(" | ".join(item.get("categories", [])), "-", item.get("title", ""))


if __name__ == "__main__":
    raise SystemExit(main())

