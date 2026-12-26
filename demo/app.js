'use strict';
const STORAGE_KEY = 'bellhaven-synthetic-decisions-v1';
const labels = { reparent: 'Change parent', chow_create: 'Ownership: new account', chow_link: 'Ownership: link accounts', create: 'New account', needs_review: 'Flag for review', duplicate: 'Duplicate', update: 'Fix details' };
const filters = { pending: 'To review', approved: 'Approved', rejected: 'Rejected' };
const byId = id => document.getElementById(id);
const make = (tag, text = '', className = '') => {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className)
        node.className = className;
    return node;
};
let data, decisions = {}, currentFilter = 'pending', selectedKey = '';
function readDecisions() {
    try {
        const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
        return Object.fromEntries(data.proposals.filter(p => ['approved', 'rejected'].includes(saved?.[p.key]?.status)).map(p => [p.key, saved[p.key]]));
    }
    catch {
        return {};
    }
}
function save() { try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(decisions));
}
catch { /* Session memory still works. */ } }
const statusOf = proposal => decisions[proposal.key]?.status || 'pending';
function rowsTable(headers, rows, classes = []) {
    const table = make('table'), head = make('thead'), tr = make('tr');
    headers.forEach(text => { const th = make('th', text); th.scope = 'col'; tr.append(th); });
    head.append(tr);
    table.append(head);
    const body = make('tbody');
    rows.forEach(row => {
        const line = make('tr');
        row.forEach((text, index) => { const cell = make(index === 0 ? 'th' : 'td', text ?? '—', classes[index]); if (index === 0)
            cell.scope = 'row'; line.append(cell); });
        body.append(line);
    });
    table.append(body);
    const wrapper = make('div', '', 'table-scroll');
    wrapper.append(table);
    return wrapper;
}
function announce(message) { byId('status').textContent = message; }
function select(p) { selectedKey = p.key; render(); }
function render() {
    const counts = Object.fromEntries(Object.keys(filters).map(f => [f, data.proposals.filter(p => statusOf(p) === f).length]));
    byId('locations').textContent = data.locations.length;
    byId('matched').textContent = data.locations.filter(l => l.outcome === 'Match').length;
    byId('pending').textContent = counts.pending;
    byId('decided').textContent = counts.approved + counts.rejected;
    byId('filters').replaceChildren();
    Object.entries(filters).forEach(([key, label]) => {
        const button = make('button', `${label} (${counts[key]})`, 'filter');
        button.setAttribute('aria-pressed', String(key === currentFilter));
        button.onclick = () => { currentFilter = key; selectedKey = ''; render(); byId('filters').querySelector('[aria-pressed=true]').focus(); };
        byId('filters').append(button);
    });
    const queue = data.proposals.filter(p => statusOf(p) === currentFilter);
    const selected = queue.find(p => p.key === selectedKey) || queue[0];
    selectedKey = selected?.key || '';
    byId('proposal-list').replaceChildren();
    queue.forEach(p => {
        const button = make('button', '', 'queue-item');
        button.setAttribute('aria-current', String(p.key === selectedKey));
        const badge = make('span', labels[p.kind], 'tag');
        badge.dataset.kind = p.kind;
        button.append(badge, make('strong', p.title), make('small', p.tag));
        button.onclick = () => { select(p); byId('proposal-list').querySelector('[aria-current=true]').focus(); };
        byId('proposal-list').append(button);
    });
    if (!queue.length)
        byId('proposal-list').append(make('p', 'No proposals here.', 'empty'));
    byId('detail').replaceChildren();
    if (selected)
        renderDetail(selected);
    else
        byId('detail').append(make('h2', 'Nothing to review here'), make('p', 'Choose another queue or reset the demo.', 'empty'));
}
function renderDetail(p) {
    const detail = byId('detail');
    const badge = make('span', labels[p.kind], 'tag');
    badge.dataset.kind = p.kind;
    detail.append(badge, make('span', filters[statusOf(p)], 'status-pill'), make('h2', p.title), make('p', p.summary, 'summary'));
    if (p.sop) {
        const billing = make('div', '', 'note ' + (p.sop.hold ? '' : 'safe-note'));
        const money = amount => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(amount);
        billing.append(make('strong', p.sop.hold ? 'Billing hold · preserve ownership history' : 'Billing check · direct change allowed'), make('div', `Lifetime revenue ${money(p.sop.lifetime_revenue)} · Open AR ${money(p.sop.outstanding_ar)}`), make('div', p.sop.action));
        detail.append(billing);
    }
    if (p.caution)
        detail.append(make('p', p.caution, 'note'));
    detail.append(make('h3', 'Proposed changes'), rowsTable(['Account / field', 'Current', 'Proposed'], p.changes.map(c => [`${c.target} · ${c.label}`, c.before, c.after]), ['', 'before', 'after']));
    detail.append(make('h3', 'Match evidence'));
    const evidence = make('ul', '', 'evidence');
    p.reasons.forEach(reason => evidence.append(make('li', reason)));
    detail.append(evidence);
    const comparison = make('details');
    comparison.append(make('summary', 'Compare website and CRM fields'), rowsTable(['Field', ...p.comparison.columns], p.comparison.rows.map(r => [r.label, ...r.cells.map(c => c.text || '—')])));
    detail.append(comparison);
    if (p.ruled_out.length) {
        const others = make('details');
        others.append(make('summary', 'Accounts ruled out'), rowsTable(['Account', 'Parent', 'Why excluded'], p.ruled_out.map(a => [a.name, a.parent, a.why])));
        detail.append(others);
    }
    if (p.requires)
        detail.append(make('p', `Dependency: surviving account ${p.requires.name} must be under ${p.requires.parent}.`, 'surface-note'));
    const decision = decisions[p.key];
    if (decision) {
        if (decision.reason)
            detail.append(make('p', `Rejection reason: ${decision.reason}`, 'stated-reason'));
        const actions = make('div', '', 'actions');
        const reopen = make('button', 'Return to review');
        reopen.onclick = () => {
            delete decisions[p.key];
            save();
            currentFilter = 'pending';
            selectedKey = p.key;
            render();
            byId('proposal-list').querySelector('[aria-current=true]').focus();
            announce(`${p.title} returned to review.`);
        };
        actions.append(reopen);
        detail.append(actions);
        return;
    }
    const label = make('label', 'Rejection note (optional)', 'reason');
    const note = make('input');
    note.type = 'text';
    note.maxLength = 240;
    label.append(note);
    detail.append(label);
    const actions = make('div', '', 'actions');
    const approve = make('button', 'Approve (simulate)', 'primary');
    const reject = make('button', 'Reject');
    approve.onclick = () => decide(p, 'approved');
    reject.onclick = () => decide(p, 'rejected', note.value.trim());
    actions.append(approve, reject);
    detail.append(actions);
}
function decide(p, status, reason = '') { decisions[p.key] = { status, reason }; save(); selectedKey = ''; render(); announce(`${p.title} ${status} in this simulation.`); const next = byId('proposal-list').querySelector('[aria-current=true]'); (next || byId('filters').querySelector('[aria-pressed=true]')).focus(); }
async function init() {
    try {
        const response = await fetch('./data.json');
        if (!response.ok)
            throw Error('Data could not load');
        data = await response.json();
        if (!data.synthetic)
            throw Error('Invalid demo dataset');
        decisions = readDecisions();
        render();
        byId('location-table').append(rowsTable(['Location', 'Address', 'Outcome', 'CRM record'], data.locations.map(r => [r.location.name, `${r.location.street}, ${r.location.city}`, r.outcome, r.account?.name || 'No account'])));
        byId('reset').onclick = () => { decisions = {}; save(); currentFilter = 'pending'; selectedKey = ''; render(); announce('Demo decisions reset.'); };
    }
    catch {
        byId('detail').replaceChildren(make('p', 'Unable to load demo data. Serve this folder over HTTP and refresh.', 'feedback'));
    }
}
init();
