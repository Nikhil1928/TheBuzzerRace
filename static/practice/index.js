document.addEventListener('DOMContentLoaded', () => {
  const { api, el, fill, say, when } = window.PR;
  const $ = id => document.getElementById(id);
  const listMsg = $('list-message');
  const dialog = $('start-dialog');
  const did = $('division').dataset.divisionId;
  const openKey = g => `practice:open:${did}:${g}`;
  const isOpen = g => { try { return localStorage.getItem(openKey(g)) === '1'; } catch (e) { return false; } };
  const setOpen = (g, v) => { try { v ? localStorage.setItem(openKey(g), '1') : localStorage.removeItem(openKey(g)); } catch (e) { /* private mode */ } };
  let groupNames = [];
  let startRound = null;

  async function load() {
    let data;
    try { data = await api(`/practice/api/overview?division=${did}`); } catch (e) { say(listMsg, e.message, 'error'); return; }
    const table = $('rounds-table');
    table.querySelectorAll('tbody').forEach(t => t.remove());
    const groups = new Map();
    for (const r of data.rounds) {
      const g = r.tournament || '';
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(r);
    }
    const names = [...groups.keys()].filter(Boolean).sort((a, b) => a.localeCompare(b));
    if (groups.has('')) names.push('');
    groupNames = names;
    for (const g of names) {
      const rows = groups.get(g);
      const body = el('tbody', { class: 'pr-group-body' });
      if (g) {
        // a tournament folds into one line: name, size, and anything to fix
        const open = isOpen(g);
        const qs = rows.reduce((n, r) => n + r.questions, 0);
        const errs = rows.reduce((n, r) => n + r.errors, 0);
        const head = el('tr', { class: 'pr-group-head' + (open ? ' is-open' : '') }, el('td', { colspan: 5 },
          el('button', { type: 'button', class: 'pr-group-toggle', 'aria-expanded': open ? 'true' : 'false',
            onclick: () => { setOpen(g, !isOpen(g)); load(); } },
            el('span', { class: 'pr-caret', 'aria-hidden': 'true' }, open ? '▾' : '▸'), ' ',
            el('strong', {}, g), el('span', { class: 'muted' }, ` · ${rows.length} round${rows.length === 1 ? '' : 's'} · ${qs} questions`),
            errs ? el('span', { class: 'missing' }, ` · ${errs} problem${errs === 1 ? '' : 's'} to fix`) : null)));
        body.append(head);
        if (open) for (const r of rows) body.append(roundRow(r));
      } else {
        if (names.length > 1) body.append(el('tr', { class: 'pr-group-head pr-group-plain' }, el('td', { colspan: 5 }, el('strong', {}, 'Other rounds'),
          el('span', { class: 'muted' }, ` · ${rows.length}`))));
        for (const r of rows) body.append(roundRow(r));
      }
      table.append(body);
    }
    const anyClosed = names.some(g => g && !isOpen(g));
    $('toggle-all').textContent = anyClosed ? 'Open all' : 'Close all';
    $('toggle-all').classList.toggle('hidden', !names.some(Boolean));
    fill($('tournament-names'), names.filter(Boolean).map(n => el('option', { value: n })));
    $('rounds-table').classList.toggle('hidden', !data.rounds.length);
    $('rounds-empty').classList.toggle('hidden', !!data.rounds.length);

    const sb = $('sessions-table').querySelector('tbody');
    fill(sb, ...data.sessions.map(s => el('tr', {},
      el('td', {}, el('a', { href: `/practice/sessions/${s.id}` }, s.name)),
      el('td', {}, s.round_title, s.tournament ? el('div', { class: 'pr-small muted', text: s.tournament }) : null),
      el('td', { text: s.players }),
      el('td', { text: when(s.created_at) }),
      el('td', { class: 'pr-actions' },
        el('a', { class: 'btn btn-small', href: `/practice/sessions/${s.id}` }, 'Open'),
        el('a', { class: 'btn btn-small btn-quiet', href: `/practice/sessions/${s.id}/standings` }, 'Standings'),
        el('button', { class: 'link danger', type: 'button', onclick: () => delSession(s) }, 'Delete'))
    )));
    $('sessions-table').classList.toggle('hidden', !data.sessions.length);
    $('sessions-empty').classList.toggle('hidden', !!data.sessions.length);
  }

  function roundRow(r) {
    return el('tr', {},
      el('td', {}, el('a', { href: `/practice/rounds/${r.id}/edit` }, r.title), r.filename ? el('div', { class: 'pr-small muted', text: r.filename }) : null),
      el('td', { text: r.questions }),
      el('td', {}, r.errors ? el('span', { class: 'missing', text: `${r.errors} problem${r.errors === 1 ? '' : 's'}` }) : null,
        r.errors && r.warnings ? ', ' : '', r.warnings ? el('span', { class: 'warn', text: `${r.warnings} style note${r.warnings === 1 ? '' : 's'}` }) : null,
        !r.errors && !r.warnings ? el('span', { class: 'status-ready', text: 'Looks good' }) : null),
      el('td', { text: when(r.updated_at) }),
      el('td', { class: 'pr-actions' },
        el('button', { class: 'btn btn-small', type: 'button', onclick: () => openStart(r) }, 'Start practice'),
        el('a', { class: 'btn btn-small btn-quiet', href: `/practice/rounds/${r.id}/edit` }, 'Edit'),
        el('button', { class: 'link danger', type: 'button', onclick: () => delRound(r) }, 'Delete')));
  }

  $('toggle-all').addEventListener('click', () => {
    const anyClosed = groupNames.some(g => g && !isOpen(g));
    groupNames.filter(Boolean).forEach(g => setOpen(g, anyClosed));
    load();
  });

  function openStart(r) {
    startRound = r;
    $('start-round-name').textContent = r.title;
    $('start-name').value = 'Practice ' + new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
    dialog.showModal();
    $('start-name').select();
  }
  $('start-cancel').addEventListener('click', () => dialog.close());
  $('start-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const r = await api('/practice/api/sessions', { round_id: startRound.id, name: $('start-name').value, copy_players: $('start-copy').checked });
      window.location.href = r.url;
    } catch (err) { dialog.close(); say(listMsg, err.message, 'error'); }
  });

  async function delRound(r) {
    if (!window.confirm(`Delete “${r.title}”? Its practices and their scores are deleted too. This can’t be undone.`)) return;
    try { await api(`/practice/api/rounds/${r.id}/delete`, {}); say(listMsg, 'Round deleted.', 'ok'); load(); }
    catch (e) { say(listMsg, e.message, 'error'); }
  }
  async function delSession(s) {
    if (!window.confirm(`Delete “${s.name}” and all of its scores? This can’t be undone.`)) return;
    try { await api(`/practice/api/sessions/${s.id}/delete`, {}); say(listMsg, 'Practice deleted.', 'ok'); load(); }
    catch (e) { say(listMsg, e.message, 'error'); }
  }

  $('upload-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const msg = $('upload-message');
    const btn = $('upload-btn');
    const n = $('upload-file').files.length;
    btn.disabled = true;
    $('upload-results').classList.add('hidden');
    say(msg, n > 1 ? `Reading ${n} files…` : 'Reading the file…');
    try {
      const r = await api('/practice/api/rounds', new FormData(e.target), true);
      if (r.rounds.length === 1 && !r.errors.length) { window.location.href = r.edit_url; return; }
      r.rounds.forEach(x => x.tournament && setOpen(x.tournament, true));
      say(msg, `Read ${r.rounds.length} round${r.rounds.length === 1 ? '' : 's'}. Check each one before you play it.`, r.errors.length ? 'warn' : 'ok');
      fill($('upload-results'),
        r.rounds.map(x => el('li', {}, el('a', { href: x.edit_url }, x.title), el('span', { class: 'muted' }, ` · ${x.questions} questions`))),
        r.errors.map(t => el('li', { class: 'missing' }, t)));
      $('upload-results').classList.remove('hidden');
      e.target.reset();
      load();
    } catch (err) {
      say(msg, err.message, 'error');
    }
    btn.disabled = false;
  });

  load();
});
