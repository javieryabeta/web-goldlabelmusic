"""Genera press-data.json a partir del archivo público de Gold Label Press."""
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://goldlabelpress.substack.com"
TAGS = {"artistas", "lanzamientos", "videoclips", "actualidad"}


def get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "GoldLabelPressPublisher/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def build():
    posts = []
    cursor = ""
    seen = set()
    for _ in range(100):
        query = {"sort": "new", "limit": "25"}
        if cursor:
            query["cursor"] = cursor
        data = get_json(BASE + "/api/v1/archive?" + urllib.parse.urlencode(query))
        batch = data if isinstance(data, list) else data.get("posts")
        if not isinstance(batch, list):
            raise ValueError("Formato de archivo inesperado")
        posts.extend(batch)
        cursor = "" if isinstance(data, list) else (data.get("nextCursor") or "")
        if not cursor:
            break
        if cursor in seen:
            raise ValueError("Cursor repetido")
        seen.add(cursor)
    else:
        raise ValueError("Se alcanzó el límite de páginas")

    result = []
    used = set()
    for post in posts:
        if post.get("type") == "podcast" or post.get("podcast_url"):
            continue
        tags = []
        for tag in post.get("postTags") or []:
            value = tag if isinstance(tag, str) else (tag.get("slug") or tag.get("name") or "")
            value = value.strip().lower()
            if value in TAGS and value not in tags:
                tags.append(value)
        slug = post.get("slug") or ""
        if not tags or not slug or slug in used:
            continue
        used.add(slug)
        body = post.get("body_html") or ""
        if not body:
            detail = get_json(BASE + "/api/v1/posts/" + urllib.parse.quote(slug, safe=""))
            body = detail.get("body_html") or ""
        date = post.get("post_date") or ""
        result.append({
            "title": post.get("title") or "Sin título",
            "link": post.get("canonical_url") or BASE + "/p/" + slug,
            "pubDate": date,
            "periodKey": date[:7] if re.match(r"^\d{4}-\d{2}", date) else "",
            "excerpt": post.get("description") or post.get("subtitle") or "",
            "image": post.get("cover_image") or "",
            "contentHtml": body,
            "categories": tags,
            "isAudio": False,
        })
    if not result:
        raise ValueError("No se recibieron artículos con las etiquetas esperadas")
    return result


def main():
    destination = Path(sys.argv[1] if len(sys.argv) > 1 else "press-data.json")
    items = build()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"Generados {len(items)} artículos en {destination}")


if __name__ == "__main__":
    main()
