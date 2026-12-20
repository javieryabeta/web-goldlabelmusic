"""Genera press-data.json desde el CSV publicado por Google Sheets."""
import argparse
import csv
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

CATEGORIES = ("artistas", "lanzamientos", "videoclips", "actualidad")
FIELDS = ("slug", "title", "published", "excerpt", "image", "contentHtml")
BASE = "https://goldlabelpress.substack.com/p/"


def snapshot(path):
    html = Path(path).read_text(encoding="utf-8-sig")
    match = re.search(r"const\s+PRESS_SNAPSHOT\s*=\s*", html)
    if not match:
        raise ValueError("No se encontró PRESS_SNAPSHOT en press.html")
    return json.JSONDecoder().raw_decode(html[match.end():])[0]


def parse_date(value):
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))


def read_sheet(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames or not set(FIELDS).issubset(reader.fieldnames):
        raise ValueError("El CSV debe incluir las seis columnas de Gold Label Press.")
    items = {}
    for row in reader:
        slug = (row["slug"] or "").strip().lower()
        if not slug:
            continue
        match = re.fullmatch(r"(artistas|lanzamientos|videoclips|actualidad)-[a-z0-9-]+", slug)
        if not match:
            raise ValueError("URL sin prefijo reconocido: " + slug)
        title = (row["title"] or "").strip()
        content = (row["contentHtml"] or "").strip()
        if not title or not content:
            raise ValueError("Falta título o contenido: " + slug)
        date = parse_date(row["published"] or "")
        items[slug] = {
            "title": title, "link": BASE + slug, "pubDate": date.isoformat(),
            "periodKey": date.strftime("%Y-%m"), "excerpt": (row["excerpt"] or "").strip(),
            "image": (row["image"] or "").strip(), "contentHtml": content,
            "categories": [match.group(1)], "isAudio": False,
        }
    return list(items.values())


def date_key(item):
    try:
        date = parse_date(item.get("pubDate") or "")
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.timestamp()
    except (ValueError, TypeError):
        return 0


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url")
    source.add_argument("--csv-file")
    parser.add_argument("--html", default="press.html")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.csv_file:
        text = Path(args.csv_file).read_text(encoding="utf-8-sig")
    else:
        with urlopen(args.url, timeout=60) as response:
            text = response.read().decode("utf-8-sig")
    incoming = read_sheet(text)
    if not incoming:
        raise ValueError("El CSV está vacío. Se cancela la publicación.")
    catalog = {p["link"].rstrip("/"): p for p in snapshot(args.html)}
    catalog.update({p["link"].rstrip("/"): p for p in incoming})
    result = sorted(catalog.values(), key=date_key, reverse=True)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print(f"Hoja: {len(incoming)} artículos. Catálogo: {len(result)}.")
    for category in CATEGORIES:
        print(category, sum(category in p.get("categories", []) for p in result))


if __name__ == "__main__":
    main()
