"""Stable programme identities and links, independent of admission year."""

import html
import json
import posixpath
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://cuhk-minor.coffeebreak.work"


@lru_cache(maxsize=1)
def programme_catalogue():
    routes = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    programmes = {}
    legacy = {}
    for kind, folder in [('majors', 'major_extraction/major_json'), ('minors', 'minor_extraction/minor_json')]:
        for source in sorted((ROOT / folder).glob('*/*.json')):
            year, stem = source.parent.name, source.stem
            if not re.fullmatch(r'\d{4}_\d{2}', year):
                continue
            if stem not in routes[kind]:
                raise ValueError(f'Add an explicit {kind} route for {stem} to programme_routes.json')
            data = json.loads(source.read_text(encoding='utf-8'))
            path = f'/{kind}/{routes[kind][stem]}'
            record = programmes.setdefault(path, {'kind': kind, 'path': path, 'years': {}})
            if year in record['years']:
                raise ValueError(f'Two sources map to {path} for {year}')
            record['years'][year] = {'stem': stem, 'data': data}
            schemes = data.get('requirement_schemes') or [{
                'id': 'standard-requirement', 'kind': 'standard', 'title': 'Standard Requirement', 'default': True,
                'parts': [data],
            }]
            default = next((s for s in schemes if s.get('kind') == 'standard'),
                           next((s for s in schemes if s.get('default')), schemes[0]))
            record['years'][year]['schemes'] = schemes
            record['years'][year]['default'] = default['id']
            base = f'/major/{year}/majors/{stem}' if kind == 'majors' else f'/{year}/minors/{stem}'
            for scheme in schemes if kind == 'majors' else [default]:
                old = base if scheme is default else base + '--' + scheme['id']
                target = path + '#' + urlencode({'year': year, **({'scheme': scheme['id']} if kind == 'majors' else {})})
                legacy[old] = target
                legacy[old + '.html'] = target
    # This retired filename was already an alias before this migration.
    alias = '/2025_26/minors/HB_Minor_Programme_in_Hong_Kong_Sign_Language'
    target = '/minors/hong-kong-sign-language#year=2025_26'
    for suffix in ('', '.html'):
        legacy.setdefault(alias + suffix, target)
    return programmes, legacy


@lru_cache(maxsize=100_000)
def rewrite_url(value, page_path, *, absolute=False):
    """Resolve old local links against their original document before moving it."""
    value = html.unescape(value)
    parts = urlsplit(value)
    if not Path(page_path).is_relative_to(ROOT / 'site'):
        return value
    if value.startswith('#') or parts.scheme and not value.startswith(ORIGIN + '/') or parts.netloc and not value.startswith(ORIGIN + '/'):
        return value
    path = unquote(parts.path)
    if not path:
        return value
    base = '/' + Path(page_path).relative_to(ROOT / 'site').as_posix()
    resolved = posixpath.normpath(path if path.startswith('/') else posixpath.join(posixpath.dirname(base), path))
    target = programme_catalogue()[1].get(resolved)
    if target:
        if parts.query:
            # Retain bookmarks from the earlier ?scheme= selector too.
            from urllib.parse import parse_qs
            requested = parse_qs(parts.query).get('scheme', [None])[0]
            if requested:
                target = target.split('#')[0] + '#' + urlencode({'year': resolved.split('/')[2], 'scheme': requested})
        return ORIGIN + target if parts.netloc else target
    if absolute and not parts.netloc:
        return resolved + ('/' if path.endswith('/') and resolved != '/' else '') + ('?' + parts.query if parts.query else '') + ('#' + parts.fragment if parts.fragment else '')
    return value


def rewrite_links(content, page_path, *, absolute=False):
    """Rewrite HTML attributes, search payloads and JSON-LD URLs consistently."""
    def attr(match):
        value = rewrite_url(match[2], page_path, absolute=absolute)
        return match[0] if value == html.unescape(match[2]) else match[1] + '="' + html.escape(value, quote=True) + '"'
    # JavaScript can contain HTML string fragments. Escaping their quote marks
    # changes string concatenation into literal text, so only rewrite real markup.
    chunks = re.split(r'(<script\b[^>]*>.*?</script>)', content, flags=re.S | re.I)
    content = ''.join(chunk if index % 2 else re.sub(r'\b(href|src|value|data-url)="([^"]*)"', attr, chunk)
                      for index, chunk in enumerate(chunks))
    def json_script(match):
        attrs, body = match[1], match[2]
        if not re.search(r'type=["\']application/(?:ld\+)?json["\']', attrs):
            return match[0]
        def walk(value):
            if isinstance(value, str):
                return rewrite_url(value, page_path, absolute=absolute) if '/' in value and not re.search(r'\s', value) else value
            if isinstance(value, list):
                return [walk(item) for item in value]
            if isinstance(value, dict):
                return {key: walk(item) for key, item in value.items()}
            return value
        return '<script' + attrs + '>' + json.dumps(walk(json.loads(body)), ensure_ascii=False).replace('<', '\\u003c') + '</script>'
    return re.sub(r'<script([^>]*)>(.*?)</script>', json_script, content, flags=re.S)
