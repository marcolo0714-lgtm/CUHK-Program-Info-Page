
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
