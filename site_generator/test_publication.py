"""Regression checks for crawlable pages, lazy details and meaningful dates."""

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from site_generator import publication, site_metadata


def test_local_navigation_uses_real_files_without_changing_hosted_urls():
    harness = r"""
const vm = require('vm'), assert = require('assert');
function link(base, target) {
    const context = {location:new URL(base), URL, window:{}, document:{baseURI:base,addEventListener(){}}};
    vm.createContext(context);
    vm.runInContext(SCRIPT, context);
    return context.window.publicationLink(target);
}
assert.equal(link('file:///C:/repo/site/2026_27/index.html', 'minors/Physics'), 'file:///C:/repo/site/2026_27/minors/Physics.html');
assert.equal(link('http://localhost:8765/site/major/2026_27/index.html', 'majors/B.Sc._in_Physics?a=b#courses'), 'http://localhost:8765/site/major/2026_27/majors/B.Sc._in_Physics.html?a=b#courses');
assert.equal(link('http://127.0.0.1:8765/2026_27/minors/Physics.html', '../'), 'http://127.0.0.1:8765/2026_27/index.html');
assert.equal(link('http://localhost:8765/2026_27/index.html', 'checker'), 'http://localhost:8765/2026_27/checker.html');
assert.equal(link('https://cuhk-minor.coffeebreak.work/2026_27/', 'minors/Physics'), 'minors/Physics');
assert.equal(link('file:///C:/repo/site/2026_27/index.html', 'https://example.com/'), 'https://example.com/');
assert.equal(link('file:///C:/repo/site/2026_27/index.html', '#courses'), '#courses');
"""
    subprocess.run(["node", "-e", "const SCRIPT=" + json.dumps(publication.LOCAL_SCRIPT) + ";" + harness], check=True)


def test_deferred_details_load_from_scripts_and_allow_retry():
    harness = r"""
const assert = require('assert');
let attempts=0, cells=[], messages=[], retry, restored='', applied=0;
const cell={dataset:{courseDetail:'row'},set outerHTML(value){restored=value;cells=[];}};
cells=[cell];
const container={open:true,dataset:{},querySelectorAll:()=>cells,querySelector:()=>messages[0],
 addEventListener(){},append:message=>messages.push(message)};
global.window={applyTableSettings:()=>applied++};
global.document={getElementById:()=>({dataset:{src:'../assets/details.js',fallback:'fallback.html'}}),
 querySelectorAll:selector=>selector==='details.course-details'?[container]:[],
 createElement:tag=>({remove(){messages=[];},addEventListener:(event,fn)=>{retry=fn;},append(){}}),
 head:{append(script){attempts++;queueMicrotask(()=>{if(attempts===1)script.onerror();
 else{script.courseDetails={row:'<td>Monday</td>'};script.onload();}});}}};
"""
    checks = r"""
setTimeout(async()=>{
 try{
  assert.equal(cell.textContent,'Unavailable');assert.equal(messages.length,1);
  retry();await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(restored,'<td>Monday</td>');assert.equal(applied,1);assert.equal(attempts,2);
 }catch(error){console.error(error);process.exitCode=1;}
},0);
"""
    subprocess.run(["node", "-e", harness + publication.DETAIL_SCRIPT + checks], check=True)


def test_canonical_links_preserve_dotted_programmes_and_query_strings():
    assert publication.canonical_link("../majors/B.Sc._in_Physics.html?scheme=senior#a") == "../majors/B.Sc._in_Physics?scheme=senior#a"
    assert publication.canonical_link("../index.html") == "../"
    assert publication.canonical_link("https://example.com/about.html") == "https://example.com/about.html"


def test_lazy_details_keep_crawlable_courses_and_complete_fallback(tmp_path):
    source = """<html><head><style>td { padding:9px; }</style></head><body>
    <h1>Physics requirements</h1><details class="course-details">
    <summary>Show courses</summary><table style="--course-code-width:10%">
    <tr><td class="col-code">PHYS 1001</td><td class="col-title">Mechanics</td>
    <td class="col-t1-schedule">Monday 10:30</td><td class="col-t2-schedule">—</td>
    <td class="col-prereq">Prerequisite: PHYS 1000</td><td class="col-minors"><a href="../../../2026_27/minors/Physics">Physics</a></td></tr></table></details>
    <a href="../minors/Physics.html">Physics minor</a>
    <script>window.ready = true;</script></body></html>"""
    path = tmp_path / "major/2026_27/majors/Physics.html"
    with patch.object(publication, "SITE", tmp_path):
        result = publication.prepare_page(source, path)
    assert "PHYS 1001" in result and "Mechanics" in result
    assert "Prerequisite: PHYS 1000" not in result
    soup = BeautifulSoup(result, "html.parser")
    source_node = soup.find(id="course-detail-source")
    script = (path.parent / source_node["data-src"]).resolve().read_text(encoding="utf-8")
    payload = json.loads(script.removeprefix("document.currentScript.courseDetails=").removesuffix(";"))
    assert len(payload) == 1
    assert "Prerequisite: PHYS 1000" in next(iter(payload.values()))
    assert "Monday 10:30" in next(iter(payload.values()))
    fallback = (path.parent / source_node["data-fallback"]).resolve().read_text(encoding="utf-8")
    assert "Prerequisite: PHYS 1000" in fallback and "Monday 10:30" in fallback
    assert 'content="noindex,follow"' in fallback
    assert 'href="../../2026_27/minors/Physics"' in fallback
    assert soup.find("a", string="Physics minor")["href"] == "../minors/Physics"
    assert soup.find("script", src=True) is not None
    for element in soup.select('script[src], link[rel="stylesheet"]'):
        reference = element.get("src", element.get("href"))
        assert not reference.startswith("/"), reference
        assert (path.parent / reference).resolve().is_file(), reference


def test_freshness_ignores_shared_asset_changes_but_tracks_requirements(tmp_path):
    page = tmp_path / "index.html"
    state = tmp_path / "freshness.json"
    page.write_text('<html><head><link href="/assets/shared/first.css"></head><body><h1>Take 6 units</h1></body></html>', encoding="utf-8")
    with patch.object(site_metadata, "FRESHNESS_FILE", state):
        site_metadata.page_freshness([page], tmp_path)
        previous = json.loads(state.read_text(encoding="utf-8"))
        previous["index.html"]["updated"] = "2020-01-01"
        state.write_text(json.dumps(previous), encoding="utf-8")
        page.write_text(page.read_text(encoding="utf-8").replace("first.css", "second.css"), encoding="utf-8")
        assert site_metadata.page_freshness([page], tmp_path)["/index"] == "2020-01-01"
        page.write_text(page.read_text(encoding="utf-8").replace("6 units", "9 units"), encoding="utf-8")
        assert site_metadata.page_freshness([page], tmp_path)["/index"] != "2020-01-01"


def test_asset_cleanup_preserves_json_and_nested_fallback_dependencies(tmp_path):
    with patch.object(publication, "SITE", tmp_path):
        details = publication.asset('{"row":"<td>Monday</td>"}', ".json", "course-details")
        css = publication.asset("td { color: black; }", ".css")
        fallback = publication.asset(f'<link href="{css}">', ".html", "course-details")
        obsolete = publication.asset("obsolete", ".js")
    (tmp_path / "index.html").write_text(
        f'<div data-src="{details}" data-fallback="{fallback}"></div>', encoding="utf-8"
    )
    publication.prune_assets(tmp_path)
    assert (tmp_path / details.lstrip("/")).exists()
    assert (tmp_path / fallback.lstrip("/")).exists()
    assert (tmp_path / css.lstrip("/")).exists()
    assert not (tmp_path / obsolete.lstrip("/")).exists()


def test_freshness_tracks_checker_data_version(tmp_path):
    page = tmp_path / "checker.html"
    state = tmp_path / "freshness.json"
    page.write_text('<head><meta name="checker-data-version" content="before"></head>', encoding="utf-8")
    with patch.object(site_metadata, "FRESHNESS_FILE", state):
        site_metadata.page_freshness([page], tmp_path)
        saved = json.loads(state.read_text(encoding="utf-8"))
        saved["checker.html"]["updated"] = "2020-01-01"
        state.write_text(json.dumps(saved), encoding="utf-8")
        page.write_text(page.read_text(encoding="utf-8").replace("before", "after"), encoding="utf-8")
        assert site_metadata.page_freshness([page], tmp_path)["/checker"] != "2020-01-01"


def test_consolidated_programmes_preserve_every_year_scheme_and_redirect():
    from site_generator.verify_programmes import verify_programmes
    verify_programmes()


def test_programme_routes_merge_years_without_merging_distinct_degrees():
    from site_generator.programme_routes import programme_catalogue, rewrite_url
    catalogue, legacy = programme_catalogue()
    assert '/majors/computer-science' in catalogue
    assert len(catalogue['/majors/computer-science']['years']) == 3
    assert legacy['/2025_26/minors/HB_Minor_Programme_in_Hong_Kong_Sign_Language'] == legacy['/2025_26/minors/Hong_Kong_Sign_Language']
    assert len([r for r in catalogue if 'early-childhood-education' in r]) == 2
    root = Path(__file__).resolve().parents[1]
    assert rewrite_url('minors/Computer_Science.html', root / 'site/2025_26/index.html') == '/minors/computer-science#year=2025_26'
    assert rewrite_url('../majors/B.Sc._in_Computer_Science.html?scheme=senior-entry', root / 'site/major/2025_26/majors/example.html') == '/majors/computer-science#year=2025_26&scheme=senior-entry'


def test_requirement_fingerprint_detects_missing_and_changed_course_rows():
    from site_generator.verify_programmes import requirements_digest
    panel = BeautifulSoup('<section><h2>Required courses</h2><p>Complete 6 units.</p><table><tr><td class="col-code">CSCI 1001</td><td class="col-title">Computing</td><td class="col-prereq">Original prerequisite</td></tr></table></section>', 'lxml').section
    original = requirements_digest(panel)
    panel.select_one('.col-prereq').string = 'Deferred prerequisite'
    assert requirements_digest(panel) == original
    panel.select_one('.col-title').string = 'Wrong title'
    assert requirements_digest(panel) != original
    panel.select_one('.col-title').string = 'Computing'
    panel.tr.decompose()
    assert requirements_digest(panel) != original


def test_route_rewriting_preserves_javascript_html_concatenation():
    from site_generator.programme_routes import rewrite_links
    root = Path(__file__).resolve().parents[1]
    script = "<script>html += '<a href=\"' + programmeUrl + '\">View requirements</a>';</script>"
    markup = script + '<a href="minors/Computer_Science.html">Computer Science</a>'
    result = rewrite_links(markup, root / 'site/2025_26/checker.html')
    assert script in result
    assert '/minors/computer-science#year=2025_26' in result
