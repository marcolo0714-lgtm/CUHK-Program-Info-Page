"""Assemble all years/schemes using the existing, carefully formatted renderers."""

from contextlib import contextmanager
import html
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from bs4 import BeautifulSoup

try:
    from .programme_routes import ROOT, ORIGIN, programme_catalogue, rewrite_links
    from .site_metadata import seo_head, breadcrumb_data
except ImportError:
    from programme_routes import ROOT, ORIGIN, programme_catalogue, rewrite_links
    from site_metadata import seo_head, breadcrumb_data

_collector = None


def queue_detail(path, content):
    if _collector is None:
        return False
    key = '/' + Path(path).relative_to(ROOT / 'site').as_posix()
    if key not in programme_catalogue()[1]:
        return False
    destination = Path(_collector[0]) / f'{len(_collector[1])}.html'
    destination.write_text(rewrite_links(content, path, absolute=True), encoding='utf-8')
    _collector[1][key] = destination
    return True


@contextmanager
def collect_programmes(kind):
    """Keep intermediate HTML outside the deploy directory and publish atomically."""
    global _collector
    with TemporaryDirectory(prefix='cuhk-programmes-') as temporary:
        _collector = (temporary, {})
        try:
            yield
            publish_programmes(kind, _collector[1])
        finally:
            _collector = None


def write_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '.tmp')
    try:
        temporary.write_text(content, encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def publish_programmes(kind, sources):
    try:
        from .publication import prepare_page
    except ImportError:
        from publication import prepare_page
    catalogue, legacy = programme_catalogue()
    expected = set()
    panel_count = 0
    for route, record in catalogue.items():
        if record['kind'] != kind:
            continue
        base = None
        panels, templates = [], []
        latest = max(record['years'])
        for year, entry in sorted(record['years'].items(), reverse=True):
            stem = entry['stem']
            old_base = f'/major/{year}/majors/{stem}' if kind == 'majors' else f'/{year}/minors/{stem}'
            schemes = entry['schemes'] if kind == 'majors' else [entry['schemes'][0]]
            for scheme in schemes:
                scheme_id = scheme['id'] if kind == 'majors' else ''
                default = kind == 'minors' or scheme_id == entry['default']
                old = old_base + ('' if default else '--' + scheme_id) + '.html'
                if old not in sources:
                    raise ValueError(f'Missing rendered requirements: {old}')
                document = BeautifulSoup(sources[old].read_text(encoding='utf-8'), 'lxml')
                inner = document.select_one('.content-inner')
                if inner is None:
                    raise ValueError(f'Missing requirement container: {old}')
                if base is None and default:
                    base = document
                if default:
                    nav = document.select_one('.page-nav')
                    sidebar = document.select_one('.sidebar > nav')
                    templates.append(f'<template data-programme-navigation="{year}"><nav class="page-nav">{nav.decode_contents() if nav else ""}</nav><nav class="programme-sidebar">{sidebar.decode_contents() if sidebar else ""}</nav></template>')
                heading = inner.find('h1')
                if not heading:
                    raise ValueError(f'Missing programme heading: {old}')
                heading.name = 'h2'
                heading['class'] = ['programme-heading']
                for tag in heading.select('[id]'):
                    del tag['id']
                admission = inner.select_one('.admit-year')
                panel = document.new_tag('section', attrs={
                    'class': ['programme-panel'],
                    'id': f'requirements-{year}-{scheme_id or "minor"}',
                    'data-year': year, 'data-scheme': scheme_id,
                    'data-label': scheme['title'] if kind == 'majors' else 'Minor Requirements',
                    'data-default': str(default).lower(),
                })
                panel.append(heading.extract())
                if admission:
                    panel.append(admission.extract())
                if kind == 'majors':
                    requirement = inner.select_one('section.requirement-scheme')
                    if not requirement:
                        raise ValueError(f'Missing requirement scheme: {old}')
                    requirement.attrs.pop('hidden', None)
                    panel.append(requirement.extract())
                else:
                    for child in list(inner.children):
                        if getattr(child, 'name', None) and child is not admission and not any(c in child.get('class', []) for c in ['top-bar', 'title-row', 'site-footer']):
                            panel.append(child.extract())
                # Explanatory-note anchors are local to their year and scheme.
                prefix = panel['id'] + '-'
                identifiers = {tag['id']: prefix + tag['id'] for tag in panel.select('[id]')}
                for tag in panel.select('[id]'):
                    tag['id'] = identifiers[tag['id']]
                for tag in panel.select('[href^="#"]'):
                    key = tag['href'][1:]
                    if key in identifiers:
                        tag['href'] = '#' + identifiers[key]
                for tag in panel.select('[aria-controls], [aria-labelledby], label[for]'):
                    for attribute in ('aria-controls', 'aria-labelledby', 'for'):
                        if tag.has_attr(attribute):
                            tag[attribute] = ' '.join(identifiers.get(key, key) for key in tag[attribute].split())
                try:
                    from .verify_programmes import requirements_digest
                except ImportError:
                    from verify_programmes import requirements_digest
                panel['data-requirements-sha256'] = requirements_digest(panel)
                panels.append(panel)
                panel_count += 1
        if base is None:
            raise ValueError(f'No default requirement found for {route}')
        title = record['years'][latest]['data']['title']
        inner = base.select_one('.content-inner')
        top = inner.select_one('.top-bar').extract()
        footer = inner.select_one('.site-footer').extract()
        controls = top.select_one('.bar-controls')
        for selector in controls.select('select'):
            selector.decompose()
        years = ''.join(f'<option value="{year}">{year.replace("_", "–")}</option>' for year in sorted(record['years'], reverse=True))
        controls.insert(0, BeautifulSoup(f'<select id="programmeYear" data-programme-state class="bar-year-select year-select programme-selector" aria-label="Admission year">{years}</select>', 'lxml').select_one('select'))
        navigation = top.select_one('.page-nav')
        if navigation:
            navigation['id'] = 'programmePagination'
        inner.clear()
        inner.append(top)
        picker = '<div class="requirement-scheme-picker programme-selector" id="programmeSchemePicker"><label for="programmeScheme">Requirement scheme</label><select id="programmeScheme" data-programme-state aria-label="Requirement scheme"></select></div>' if kind == 'majors' else ''
        label = 'Major' if kind == 'majors' else 'Minor'
        introduction = f'<h1 id="programmeTitle">{html.escape(title)} — CUHK {label} Requirements</h1>'
        markup = picker + introduction + '<p id="programmeSelectionNotice" role="status" hidden></p><noscript><p>JavaScript is disabled. All admission years and study schemes are shown below, newest first.</p></noscript>'
        inner.append(BeautifulSoup(markup, 'lxml').body)
        # Unwrap the parser's fragment body, retaining only one real document body.
        inner.body.unwrap()
        for panel in panels:
            inner.append(panel)
        for template in BeautifulSoup(''.join(templates), 'lxml').select('template'):
            inner.append(template)
        inner.append(footer)
        for meta in base.head.select('title, meta[name="description"], meta[name="robots"], link[rel="canonical"], meta[property^="og:"], meta[name="twitter:card"], script[type="application/ld+json"]'):
            meta.decompose()
        index = f'/major/{latest}/' if kind == 'majors' else f'/{latest}/'
        metadata = seo_head(
            f'{title} {label} Requirements — All Admission Years | CUHK',
            f'Explore CUHK {title} {label.lower()} requirements for all available admission years' + (', including standard, senior-entry and other available study schemes.' if kind == 'majors' else '.') + ' View courses, units, term availability and teaching schedules.',
            route, breadcrumb_data([(f'CUHK {label} Programmes', index), (title, route)]),
        )
        for tag in list(BeautifulSoup(metadata, 'lxml').head.contents):
            base.head.append(tag)
        style = base.new_tag('style')
        style.string = PROGRAMME_CSS
        base.head.append(style)
        controller = base.new_tag('script')
        controller.string = PROGRAMME_SCRIPT
        base.body.append(controller)
        path = ROOT / 'site' / (route.lstrip('/') + '.html')
        # All original document-relative links have been resolved before merging.
        output = prepare_page(str(base), path)
        write_file(path, output)
        expected.add(path.name)
    directory = ROOT / 'site' / kind
    for stale in directory.glob('*.html'):
        if stale.name not in expected:
            stale.unlink()
    write_legacy_fallbacks(kind)
    print(f'Consolidated {panel_count} year/scheme requirements into {len(expected)} {kind} pages', flush=True)


def write_legacy_fallbacks(kind):
    """Regenerate local redirect documents independently of requirement rendering."""
    _, legacy = programme_catalogue()
    # Physical fallback documents preserve links during local/file browsing too.
    for old, target in legacy.items():
        if not old.endswith('.html') or not target.startswith('/' + kind + '/'):
            continue
        path = ROOT / 'site' / old.lstrip('/')
        from posixpath import relpath
        destination = relpath(target.split('#')[0] + '.html', '/' + path.parent.relative_to(ROOT / 'site').as_posix()) + '#' + target.split('#')[1]
        safe = html.escape(destination, quote=True)
        bookmark_script = ''
        if kind == 'majors':
            bookmark_script = '<script>(()=>{const scheme=new URLSearchParams(location.search).get("scheme");if(scheme){const url=new URL(' + json.dumps(destination) + ',location.href);const state=new URLSearchParams(url.hash.slice(1));state.set("scheme",scheme);url.hash=state.toString();location.replace(url.href);}})();</script>'
        stub = f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex,follow"><link rel="canonical" href="{ORIGIN}{target.split("#")[0]}">{bookmark_script}<meta http-equiv="refresh" content="0;url={safe}"><title>Programme page moved</title></head><body><p>This programme has moved. <a href="{safe}">Open programme requirements</a>.</p></body></html>'
        write_file(path, stub)



def refresh_selection_scripts():
    """Publish one shared selector runtime, including independently built pages."""
    try:
        from .publication import asset, relative_site_url
    except ImportError:
        from publication import asset, relative_site_url
    url = asset(PROGRAMME_SCRIPT, '.js')
    scripts = {}
    count = 0
    for route in programme_catalogue()[0]:
        path = ROOT / 'site' / (route.lstrip('/') + '.html')
        if not path.exists():
            continue
        content = path.read_text(encoding='utf-8')
        def replace(match):
            source = (path.parent / html.unescape(match[1])).resolve()
            if source not in scripts:
                scripts[source] = source.exists() and "const yearSelect = document.getElementById('programmeYear')" in source.read_text(encoding='utf-8')
            if scripts[source]:
                return f'<script src="{relative_site_url(url, path)}"></script>'
            return match[0]
        updated = re.sub(r'<script src="([^"]+)"></script>', replace, content)
        if updated != content:
            write_file(path, updated)
        count += 1
    print(f'Shared programme selector published for {count} pages', flush=True)


PROGRAMME_CSS = """
body:not(.programme-enhanced) .programme-selector { display:none; }
.programme-enhanced .programme-panel[hidden] { display:none; }
.programme-enhanced .programme-heading { display:none; }
#programmeSchemePicker[hidden] { display:none; }
.programme-panel { scroll-margin-top:9rem; }
#programmeSelectionNotice { padding:10px; border:1px solid var(--border); border-radius:6px; }
"""

PROGRAMME_SCRIPT = r"""
(() => {
    const panels = Array.from(document.querySelectorAll('.programme-panel'));
    const yearSelect = document.getElementById('programmeYear');
    if (!panels.length || !yearSelect) return;
    const schemeSelect = document.getElementById('programmeScheme');
    const notice = document.getElementById('programmeSelectionNotice');
    const years = Array.from(yearSelect.options).map(option => option.value);
    let current;
    function render(requestedYear, requestedScheme, announce) {
        const year = years.includes(requestedYear) ? requestedYear : years[0];
        const choices = panels.filter(panel => panel.dataset.year === year);
        const fallback = choices.find(panel => panel.dataset.default === 'true') || choices[0];
        const selected = choices.find(panel => panel.dataset.scheme === requestedScheme) || fallback;
        yearSelect.value = year;
        panels.forEach(panel => { panel.hidden = panel !== selected; });
        document.body.classList.add('programme-enhanced');
        if (schemeSelect) {
            schemeSelect.replaceChildren(...choices.map(panel => {
                const option = document.createElement('option');
                option.value = panel.dataset.scheme;
                option.textContent = panel.dataset.label;
                option.selected = panel === selected;
                return option;
            }));
            const picker = document.getElementById('programmeSchemePicker');
            picker.hidden = choices.length < 2;
            picker.style.display = choices.length < 2 ? 'none' : '';
        }
        notice.textContent = requestedYear && year !== requestedYear ? 'That admission year is unavailable. Showing ' + year.replace('_', '–') + '.' :
            announce && requestedScheme && selected.dataset.scheme !== requestedScheme ? 'That scheme is unavailable for this admission year. Showing ' + selected.dataset.label + '.' : '';
        notice.hidden = !notice.textContent;
        document.getElementById('programmeTitle').innerHTML = selected.querySelector('.programme-heading').innerHTML;
        const template = document.querySelector('template[data-programme-navigation="' + year + '"]');
        if (template) {
            document.getElementById('programmePagination').innerHTML = template.content.querySelector('.page-nav').innerHTML;
            document.querySelector('.sidebar > nav').innerHTML = template.content.querySelector('.programme-sidebar').innerHTML;
            if (!schemeSelect) {
                let closed = [];
                try { closed = JSON.parse(localStorage.getItem('sidebarCollapsed') || '[]'); } catch (_) {}
                document.querySelectorAll('.fac-group').forEach(group => { group.open = !closed.includes(group.dataset.fac); });
            }
        }
        const major = !!schemeSelect;
        const home = '../' + (major ? 'major/' : '') + year + '/';
        const homeLink = document.querySelector('.sidebar-home');
        if (homeLink) homeLink.href = window.publicationLink ? window.publicationLink(home) : home;
        const breadcrumb = document.querySelector('.top-bar .breadcrumb');
        if (breadcrumb) breadcrumb.textContent = selected.querySelector('.programme-heading').textContent.split(' — ')[0];
        current = selected;
        if (window.rewriteLocalPageLinks) window.rewriteLocalPageLinks(document);
        if (window.applyTableSettings) window.applyTableSettings();
    }
    function fromUrl() {
        const state = new URLSearchParams(location.hash.slice(1));
        const legacy = new URLSearchParams(location.search);
        render(state.get('year'), legacy.get('scheme') || state.get('scheme'), true);
        // Support links to an explanatory note in a currently hidden panel.
        if (location.hash && !state.has('year')) {
            const anchor = document.getElementById(decodeURIComponent(location.hash.slice(1)));
            const panel = anchor && anchor.closest('.programme-panel');
            if (panel) { render(panel.dataset.year, panel.dataset.scheme, false); anchor.scrollIntoView(); }
        }
    }
    function select(year, scheme) {
        render(year, scheme, true);
        const state = new URLSearchParams({year:current.dataset.year});
        if (schemeSelect) state.set('scheme', current.dataset.scheme);
        history.pushState(null, '', location.pathname + '#' + state.toString());
    }
    document.addEventListener('toggle', event => {
        if (event.target.matches('.fac-group')) {
            const closed = Array.from(document.querySelectorAll('.fac-group')).filter(group => !group.open).map(group => group.dataset.fac);
            localStorage.setItem('sidebarCollapsed', JSON.stringify(closed));
        }
    }, true);
    document.addEventListener('click', event => {
        if (event.target.closest('.sidebar a.active')) event.preventDefault();
    });
    yearSelect.addEventListener('change', () => select(yearSelect.value, current.dataset.scheme));
    if (schemeSelect) schemeSelect.addEventListener('change', () => select(yearSelect.value, schemeSelect.value));
    addEventListener('hashchange', fromUrl);
    addEventListener('popstate', fromUrl);
    fromUrl();
})();
"""
