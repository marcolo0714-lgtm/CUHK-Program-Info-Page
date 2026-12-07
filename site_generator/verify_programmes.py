"""Verify consolidated requirements, canonical routes and migration coverage."""

from hashlib import sha256
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

try:
    from .programme_routes import ROOT, ORIGIN, programme_catalogue
except ImportError:
    from programme_routes import ROOT, ORIGIN, programme_catalogue


def requirements_digest(panel):
    """Fingerprint requirements and course overviews, excluding lazy detail cells."""
    parts = []
    for text in panel.find_all(string=True):
        if any(parent.name in {'script', 'style'} or parent.has_attr('data-course-detail') or
               set(parent.get('class', [])) & {'col-t1-schedule', 'col-t2-schedule', 'col-prereq', 'col-minors'}
               for parent in text.parents if getattr(parent, 'attrs', None) is not None):
            continue
        value = ' '.join(str(text).split())
        if value:
            parts.append(value)
    return sha256('\n'.join(parts).encode('utf-8')).hexdigest()


def verify_programmes(site=None):
    site = Path(site or ROOT / 'site')
    catalogue, legacy = programme_catalogue()
    expected_files = {record['path'].lstrip('/') + '.html' for record in catalogue.values()}
    actual_files = {path.relative_to(site).as_posix() for kind in ('majors', 'minors') for path in (site / kind).glob('*.html')}
    if expected_files != actual_files:
        raise RuntimeError(f'Programme pages mismatch: missing {expected_files - actual_files}; unexpected {actual_files - expected_files}')
    panel_count = 0
    for route, record in catalogue.items():
        path = site / (route.lstrip('/') + '.html')
        soup = BeautifulSoup(path.read_text(encoding='utf-8'), 'lxml')
        def require(condition, message):
            if not condition:
                raise RuntimeError(f'{path}: {message}')
        require(soup.find('link', rel='canonical')['href'] == ORIGIN + route, 'incorrect canonical')
        panels = soup.select('section.programme-panel')
        expected = {(year, s['id'] if record['kind'] == 'majors' else '')
                    for year, entry in record['years'].items()
                    for s in (entry['schemes'] if record['kind'] == 'majors' else [entry['schemes'][0]])}
        actual = {(p['data-year'], p['data-scheme']) for p in panels}
        require(len(panels) == len(expected) and actual == expected, 'missing or duplicated admission year / scheme')
        ids = [tag['id'] for tag in soup.select('[id]')]
        require(len(ids) == len(set(ids)), 'duplicate element IDs')
        for panel in panels:
            require(not panel.has_attr('hidden'), 'requirements must remain readable without JavaScript')
            require(panel.get('data-requirements-sha256') == requirements_digest(panel),
                    f'requirements/course content changed in {panel["data-year"]} / {panel["data-scheme"]}')
        panel_count += len(panels)
    cloudflare = {line.split()[0]: line.split()[1] for line in (site / '_redirects').read_text(encoding='utf-8').splitlines() if line and not line.startswith('#')}
    vercel = {rule['source']: rule['destination'] for rule in json.loads((site / 'vercel.json').read_text(encoding='utf-8'))['redirects']}
    for old in legacy:
        if old in cloudflare or re.sub(r'([()+*?:{}])', r'\\\1', old) in vercel:
            raise RuntimeError(f'Retired URL still redirects: {old}')
        if old.endswith('.html') and (site / old.lstrip('/')).exists():
            raise RuntimeError(f'Retired document still exists: {old}')
    if not (site / '404.html').exists():
        raise RuntimeError('Missing 404 page: retired URLs could fall back to the homepage')
    locations = {element.text for element in ET.parse(site / 'sitemap.xml').iter('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')}
    if any(ORIGIN + route not in locations for route in catalogue) or any(
        '/minors/' in url and not urlsplit(url).path.startswith('/minors/') or
        '/major/' in url and '/majors/' in url for url in locations
    ):
        raise RuntimeError('Sitemap does not consistently list consolidated programme pages')
    # Only sitemap documents and the two home entry points / error response may remain.
    allowed = {urlsplit(url).path.lstrip('/') + ('index.html' if urlsplit(url).path.endswith('/') else '.html') for url in locations}
    allowed.update({'index.html', 'major/index.html', '404.html'})
    unexpected = {p.relative_to(site).as_posix() for p in site.rglob('*.html')} - allowed
    if unexpected:
        raise RuntimeError(f'Unexpected content pages outside sitemap: {sorted(unexpected)}')
    print(f'Programme integrity: OK ({len(catalogue)} programmes, {panel_count} year/scheme panels, {len(legacy)} retired URLs)')


if __name__ == '__main__':
    verify_programmes()
