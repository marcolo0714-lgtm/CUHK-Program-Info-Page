"""Shared metadata and discovery-file helpers for the combined site."""

from __future__ import annotations

import html
import json
from hashlib import sha256
from html.parser import HTMLParser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape


SITE_ORIGIN = "https://cuhk-minor.coffeebreak.work"
SITE_NAME = "CUHK Programme Information"
COURSE_SCHEDULE_DATE_FILE = Path(__file__).with_name(
    "course_schedule_updated_on.txt"
)
FRESHNESS_FILE = Path(__file__).with_name("site_tempdata") / "page_freshness.json"


class PageMeaning(HTMLParser):
    """Track content changes independently of shared script and style hashes."""

    def __init__(self):
        super().__init__()
        self.ignored = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1
        if self.ignored:
            return
        values = dict(attrs)
        for key in ("href", "content", "data-src", "class"):
            value = values.get(key)
            if value and "/assets/shared/" not in "/" + value and not (
                "/assets/course-details/" in "/" + value and value.endswith(".html")
            ):
                self.parts.append(key + "=" + value)

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.ignored = max(0, self.ignored - 1)

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(" ".join(data.split()))


def page_freshness(page_files, site_root):
    previous = json.loads(FRESHNESS_FILE.read_text(encoding="utf-8")) if FRESHNESS_FILE.exists() else {}
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    dates = {}
    for path in page_files:
        key = path.relative_to(site_root).as_posix()
        entry = previous.get(key, {})
        raw = path.read_bytes()
        raw_hash = sha256(raw).hexdigest()
        if entry.get("raw_hash") == raw_hash:
            dates[_published_path(path, site_root)] = entry["updated"]
            continue
        parser = PageMeaning()
        parser.feed(raw.decode("utf-8"))
        fingerprint = sha256("\n".join(parser.parts).encode("utf-8")).hexdigest()
        updated = entry.get("updated", today) if entry.get("hash") == fingerprint else today
        previous[key] = {"hash": fingerprint, "raw_hash": raw_hash, "updated": updated}
        dates[_published_path(path, site_root)] = updated
    FRESHNESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = FRESHNESS_FILE.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(previous, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(FRESHNESS_FILE)
    finally:
        temporary.unlink(missing_ok=True)
    return dates


def course_schedule_update_date() -> str:
    """Return the saved course-schedule freshness date for page footers."""
    updated = date.fromisoformat(
        COURSE_SCHEDULE_DATE_FILE.read_text(encoding="utf-8").strip()
    )
    return f"{updated.year}/{updated.month}/{updated.day}"


def update_course_schedule_date() -> str:
    """Save today's Hong Kong date and return its footer representation."""
    today = datetime.now(timezone(timedelta(hours=8))).date()
    COURSE_SCHEDULE_DATE_FILE.write_text(
        today.isoformat() + "\n", encoding="utf-8"
    )
    return course_schedule_update_date()


def absolute_url(path: str) -> str:
    """Return an absolute canonical URL on the one public production origin."""
    normalized = "/" + path.lstrip("/")
    return SITE_ORIGIN + normalized


def seo_head(
    title: str,
    description: str,
    canonical_path: str,
    structured_data: dict | list | None = None,
) -> str:
    """Build non-visible search and sharing metadata for an HTML page."""
    canonical = absolute_url(canonical_path)
    title_attr = html.escape(title, quote=True)
    description_attr = html.escape(description, quote=True)
    canonical_attr = html.escape(canonical, quote=True)
    blocks = [
        f"<title>{title_attr}</title>",
        f'<meta name="description" content="{description_attr}">',
        '<meta name="robots" content="index,follow">',
        f'<link rel="canonical" href="{canonical_attr}">',
        f'<meta property="og:title" content="{title_attr}">',
        f'<meta property="og:description" content="{description_attr}">',
        f'<meta property="og:url" content="{canonical_attr}">',
        f'<meta property="og:site_name" content="{html.escape(SITE_NAME, quote=True)}">',
        '<meta property="og:type" content="website">',
        '<meta name="twitter:card" content="summary">',
    ]
    if structured_data:
        payload = json.dumps(
            structured_data, ensure_ascii=False, separators=(",", ":")
        )
        blocks.append(
            f'<script type="application/ld+json">'
            f'{payload.replace("</", "<\\/")}</script>'
        )
    return "\n".join(blocks)


def breadcrumb_data(items: list[tuple[str, str | None]]) -> dict:
    """Build schema.org BreadcrumbList data from (label, path) pairs."""
    elements = []
    for position, (name, path) in enumerate(items, start=1):
        item = {
            "@type": "ListItem",
            "position": position,
            "name": name,
        }
        if path is not None:
            item["item"] = absolute_url(path)
        elements.append(item)
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": elements,
    }


def _published_path(path: Path, site_root: Path) -> str:
    relative = path.relative_to(site_root).as_posix()
    if relative.endswith("/index.html"):
        return "/" + relative[: -len("index.html")]
    if relative.endswith(".html"):
        return "/" + relative[: -len(".html")]
    return "/" + relative


def _year_directories(parent: Path) -> list[str]:
    if not parent.exists():
        return []
    return sorted(
        directory.name
        for directory in parent.iterdir()
        if directory.is_dir()
        and "_" in directory.name
        and (directory / "index.html").exists()
    )


def write_discovery_files(site_root: Path) -> None:
    """Generate sitemap.xml, robots.txt, and Cloudflare Pages redirects."""
    minor_years = _year_directories(site_root)
    major_years = _year_directories(site_root / "major")
    if not minor_years:
        return

    page_files: list[Path] = []
    for year in minor_years:
        year_dir = site_root / year
        page_files.extend(
            path
            for path in (year_dir / "index.html", year_dir / "checker.html")
            if path.exists()
        )

    for year in major_years:
        year_dir = site_root / "major" / year
        page_files.append(year_dir / "index.html")


    for kind in ('majors', 'minors'):
        page_files.extend(sorted((site_root / kind).glob('*.html')))

    urls = sorted(
        {absolute_url(_published_path(path, site_root)) for path in page_files}
    )
    dates = page_freshness(page_files, site_root)
    sitemap = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    sitemap.extend(
        f"  <url><loc>{xml_escape(url)}</loc><lastmod>{dates[url[len(SITE_ORIGIN):]]}</lastmod></url>"
        for url in urls
    )
    sitemap.append("</urlset>")
    (site_root / "sitemap.xml").write_text(
        "\n".join(sitemap) + "\n", encoding="utf-8"
    )

    (site_root / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\n"
        f"Sitemap: {absolute_url('/sitemap.xml')}\n",
        encoding="utf-8",
    )

    latest_minor = minor_years[-1]
    redirects = [f"/ /{latest_minor}/ 301"]
    if major_years:
        redirects.append(f"/major /major/{major_years[-1]}/ 301")
        redirects.append(f"/major/ /major/{major_years[-1]}/ 301")
    try:
        from .programme_routes import programme_catalogue
    except ImportError:
        from programme_routes import programme_catalogue
    _, legacy = programme_catalogue()
    redirects.extend(f'{old} {target} 308' for old, target in sorted(legacy.items()))
    redirects.extend(
        f'/{path.relative_to(site_root).as_posix()} {_published_path(path, site_root)} 308'
        for path in page_files
    )
    redirects.append('/index.html /' + latest_minor + '/ 308')
    if major_years:
        redirects.append('/major/index.html /major/' + major_years[-1] + '/ 308')
    if len(redirects) > 2000 or any(len(rule) > 1000 for rule in redirects):
        raise ValueError('Generated redirects exceed Cloudflare Pages static-rule limits')
    (site_root / '_redirects').write_text('\n'.join(redirects) + '\n', encoding='utf-8')
    config_path = Path(__file__).resolve().parents[1] / 'vercel.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    config['cleanUrls'] = True
    config['redirects'] = [
        {'source': '/', 'destination': f'/{latest_minor}/', 'permanent': True},
        *([{'source': path, 'destination': f'/major/{major_years[-1]}/', 'permanent': True}
           for path in ['/major', '/major/']] if major_years else []),
    ]
    # Explicit clean and .html rules avoid normalization chains. Vercel allows
    # 2,048 configuration redirects; Cloudflare's separate limit is checked above.
    import re
    for old, target in sorted(legacy.items()):
        escaped = re.sub(r'([()+*?:{}])', r'\\\1', old)
        config['redirects'].append({
            'source': escaped,
            'destination': target,
            'permanent': True,
        })
    if len(config['redirects']) > 2048:
        raise ValueError('Generated redirects exceed the Vercel configuration limit')
    config_text = json.dumps(config, indent=2) + "\n"
    config_path.write_text(config_text, encoding="utf-8")
    (site_root / "vercel.json").write_text(config_text, encoding="utf-8")
    (site_root / "_headers").write_text(
        "/assets/*\n  Cache-Control: public, max-age=31536000, immutable\n",
        encoding="utf-8",
    )
