document.addEventListener('DOMContentLoaded', () => {
  const LEVELS = ['novice', 'intermediate', 'advanced'];
  const CAT_SHORT = { mythology: 'Myth', history: 'Hist', language: 'Lang', literature: 'Lit' };
  const CAT_NAME = { mythology: 'Mythology', history: 'History', language: 'Language', literature: 'Literature' };
  const catTotal = c => Object.values(c.categories || {}).reduce((a, b) => a + b, 0);
  const catList = (cats, names) => Object.entries(cats || {}).map(([k, v]) => `${names[k] || k} ${v}`).join(', ');
  const weekInput = document.getElementById('week-input');
  const weekDate = document.getElementById('week-date');
  const pasteBox = document.getElementById('paste-box');
  const fileInput = document.getElementById('file-input');
  const replaceBox = document.getElementById('replace-box');
  const checkBtn = document.getElementById('check-btn');
  const saveBtn = document.getElementById('save-btn');
  const message = document.getElementById('message');
  const problemsList = document.getElementById('problems');
  const preview = document.getElementById('preview');
  const saveSummary = document.getElementById('save-summary');
  const viewer = document.getElementById('viewer');
  let weeks = [];
  let currentWeek = null;
  let checkedText = null;   // what was last checked successfully

  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';

  async function api(url, body) {
    const opts = body === undefined ? {} : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: JSON.stringify(body)
    };
    const res = await fetch(url, opts);
    if (res.status === 401) { window.location.href = '/login'; throw new Error('Please log in again.'); }
    let data = {};
    try { data = await res.json(); } catch (e) { /* non-JSON */ }
    if (!res.ok && !data.problems) throw new Error(data.message || `Server error ${res.status}`);
    return data;
  }

  function el(tag, text, className) {
    const e = document.createElement(tag);
    if (text !== undefined && text !== null) e.textContent = text;
    if (className) e.className = className;
    return e;
  }

  // One line saying whether a level is ready to play, from the server's "short" list.
  // In the weeks table (tag 'div') each need goes on its own line, counting down as questions are added.
  function statusLine(short, tag = 'div') {
    if (!short.length) return el(tag, 'Ready', 'status-ready');
    if (tag !== 'div') return el(tag, `Needs: ${short.join('; ')}`, 'status-short');
    const box = el('div', null, 'status-short');
    box.appendChild(el('div', 'Needs:'));
    short.forEach(s => box.appendChild(el('div', s, 'need')));
    return box;
  }

  function setMessage(text, kind = '') {
    message.textContent = text;
    message.className = 'message ' + kind;
  }

  // --- Needs attention: reported rulings and unconfirmed accounts ---
  const attentionMessage = document.getElementById('attention-message');

  function setAttentionMessage(text, kind = '') {
    attentionMessage.textContent = text;
    attentionMessage.className = 'message ' + kind;
  }

  function actionButton(label, className, onClick) {
    const b = el('button', label, className);
    b.type = 'button';
    b.addEventListener('click', async () => {
      b.disabled = true;
      try { await onClick(); } catch (e) { setAttentionMessage(e.message, 'error'); b.disabled = false; }
    });
    return b;
  }

  function reportItem(r) {
    const li = el('li');
    const where = `Week ${r.week}, ${r.difficulty}${r.category ? ', ' + (CAT_NAME[r.category] || r.category) : ''}`;
    li.appendChild(el('div', `${r.username}, ${where}`, 'attention-head'));
    li.appendChild(Fmt.render(el('div', null, 'attention-question'), r.question));
    [['They answered: ', r.given_answer], ['Answer key: ', r.correct_answer]].forEach(([label, value]) => {
      const line = el('div');
      line.appendChild(el('span', label, 'muted'));
      line.appendChild(Fmt.render(el('strong'), value));
      li.appendChild(line);
    });
    if (r.note) li.appendChild(el('div', `Their note: ${r.note}`, 'muted'));
    const buttons = el('div', null, 'buttons');
    buttons.appendChild(actionButton('Accept: give the points', 'btn', async () => {
      const d = await api('/admin/reports/resolve', { id: r.id, accept: true });
      setAttentionMessage(`Accepted. ${r.username} gets ${d.points} points.`, 'ok');
      loadAttention();
    }));
    buttons.appendChild(actionButton('Reject', 'btn btn-quiet', async () => {
      await api('/admin/reports/resolve', { id: r.id, accept: false });
      setAttentionMessage('Rejected.', 'ok');
      loadAttention();
    }));
    li.appendChild(buttons);
    return li;
  }

  function accountItem(u) {
    const li = el('li', null, 'attention-row');
    const when = u.created_at ? `signed up ${new Date(u.created_at.replace(' ', 'T') + 'Z').toLocaleString()}` : 'sign-up date unknown';
    li.appendChild(el('div', `${u.username} (${u.level}), ${u.email}, ${when}`));
    if (u.email_error) {
      const failed = new Date(u.email_error.replace(' ', 'T') + 'Z').toLocaleString();
      li.appendChild(el('div', `Confirmation email failed to send (${failed}). Resend it, or confirm the account yourself.`, 'warn'));
    }
    const buttons = el('div', null, 'buttons');
    buttons.appendChild(actionButton('Confirm account', 'btn', async () => {
      await api('/admin/accounts/confirm', { id: u.id });
      setAttentionMessage(`${u.username} can log in now.`, 'ok');
      loadAttention();
    }));
    buttons.appendChild(actionButton('Resend email', 'btn btn-quiet', async () => {
      await api('/admin/accounts/resend', { id: u.id });
      setAttentionMessage(`Sent a new confirmation email to ${u.email}.`, 'ok');
      loadAttention();
    }));
    li.appendChild(buttons);
    return li;
  }

  async function loadAttention() {
    const data = await api('/admin/attention');
    const reportsList = document.getElementById('reports-list');
    const accountsList = document.getElementById('accounts-list');
    const olderList = document.getElementById('older-accounts-list');
    const older = document.getElementById('older-accounts');
    reportsList.innerHTML = ''; accountsList.innerHTML = ''; olderList.innerHTML = '';
    data.reports.forEach(r => reportsList.appendChild(reportItem(r)));
    const dated = data.unconfirmed.filter(u => u.created_at || u.email_error);
    const undated = data.unconfirmed.filter(u => !u.created_at && !u.email_error);
    dated.forEach(u => accountsList.appendChild(accountItem(u)));
    undated.forEach(u => olderList.appendChild(accountItem(u)));
    older.querySelector('summary').textContent = `${undated.length} older unconfirmed account${undated.length === 1 ? '' : 's'}`;
    older.classList.toggle('hidden', !undated.length);
    document.getElementById('reports-block').classList.toggle('hidden', !data.reports.length);
    document.getElementById('accounts-block').classList.toggle('hidden', !data.unconfirmed.length);
    document.getElementById('attention-empty').classList.toggle('hidden', !!(data.reports.length || data.unconfirmed.length));
  }
  loadAttention().catch(e => setAttentionMessage(e.message, 'error'));

  // --- Weeks table ---
  async function loadWeeks() {
    const data = await api('/admin/questions/overview');
    weeks = data.weeks;
    currentWeek = data.current_week;
    document.getElementById('current-week').textContent = currentWeek;
    if (!weekInput.value) {
      // Suggest the first week from now on that has nothing loaded yet.
      const empty = weeks.filter(w => w.week >= currentWeek && LEVELS.every(l => w.levels[l].main === 0)).map(w => w.week);
      weekInput.value = empty.length ? Math.min(...empty) : currentWeek;
    }
    showWeekDate();

    const tbody = document.querySelector('#weeks-table tbody');
    tbody.innerHTML = '';
    weeks.forEach(w => {
      const tr = el('tr');
      if (w.week === currentWeek) tr.className = 'current';
      const label = w.week === currentWeek ? `${w.week} (now)` : (w.week === currentWeek + 1 ? `${w.week} (next)` : String(w.week));
      tr.appendChild(el('td', label));
      tr.appendChild(el('td', w.starts));
      LEVELS.forEach(level => {
        const c = w.levels[level];
        const td = el('td');
        if (c.main === 0 && c.tiebreaker === 0 && catTotal(c) === 0) {
          td.appendChild(el('span', w.week >= currentWeek ? 'none yet' : '—', w.week >= currentWeek ? 'missing' : 'muted'));
          if (w.week >= currentWeek) td.appendChild(statusLine(c.short));
        } else {
          td.appendChild(el('span', `${c.main} + ${c.tiebreaker} tb`));
          if (catTotal(c)) td.appendChild(el('div', catList(c.categories, CAT_SHORT), 'cell-cats'));
          const view = el('button', 'View', 'link');
          view.type = 'button';
          view.addEventListener('click', () => viewQuestions(w.week, level));
          const del = el('button', 'Delete', 'link danger');
          del.type = 'button';
          del.addEventListener('click', () => deleteQuestions(w.week, level, c));
          td.appendChild(view);
          td.appendChild(del);
          if (w.week >= currentWeek) td.appendChild(statusLine(c.short));
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
  }

  function showWeekDate() {
    const w = Number(weekInput.value);
    const match = weeks.find(x => x.week === w);
    if (!w) { weekDate.textContent = ''; return; }
    // Week 1 began Monday 7 April 2025.
    const start = new Date(Date.UTC(2025, 3, 7) + (w - 1) * 7 * 86400000);
    const when = match ? match.starts : start.toUTCString().slice(0, 16);
    let note = '';
    if (currentWeek) note = w === currentWeek ? ' (this week)' : w < currentWeek ? ' (already over)' : '';
    weekDate.textContent = `starts ${when}${note}`;
  }

  // --- Viewing and editing saved questions ---
  let viewing = null;   // {week, level} shown in the viewer
  const viewerMsg = document.getElementById('viewer-message');
  const SERIES_NAME = { main: 'Main', tiebreaker: 'Tiebreaker', extra: 'Category only' };
  const CATS_AT = { novice: ['mythology', 'history', 'language'], intermediate: ['mythology', 'history', 'language'],
                    advanced: ['mythology', 'history', 'language', 'literature'] };
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  function setViewerMessage(text, kind) { viewerMsg.textContent = text || ''; viewerMsg.className = 'message' + (kind ? ' ' + kind : ''); }

  function questionView(q) {
    const li = el('li');
    li.dataset.id = q.id;
    if (q.series === 'tiebreaker') li.appendChild(el('span', 'Tiebreaker', 'tag'));
    if (q.series === 'extra') li.appendChild(el('span', 'Category only', 'tag tag-quiet'));
    if (q.category) li.appendChild(el('span', CAT_NAME[q.category] || q.category, 'tag tag-cat'));
    if (q.strict) li.appendChild(el('span', 'Strict', 'tag tag-quiet'));
    li.appendChild(Fmt.render(el('span'), q.question));
    li.appendChild(Fmt.render(el('div', null, 'answer'), `Answer: ${q.answer}`));
    const actions = el('div', '', 'q-actions');
    const edit = el('button', 'Edit', 'link');
    edit.type = 'button';
    edit.addEventListener('click', () => li.replaceWith(questionForm(q)));
    const del = el('button', 'Delete', 'link danger');
    del.type = 'button';
    del.addEventListener('click', () => deleteOne(q));
    actions.append(edit, del);
    li.appendChild(actions);
    return li;
  }

  function field(labelText, input) {
    const wrap = el('label', '', 'q-field');
    wrap.appendChild(el('span', labelText, 'q-label'));
    wrap.appendChild(input);
    return wrap;
  }

  function select(options, value) {
    const s = el('select', '', 'input');
    options.forEach(([v, text]) => {
      const o = el('option', text);
      o.value = v;
      if (v === value) o.selected = true;
      s.appendChild(o);
    });
    return s;
  }

  function questionForm(q) {
    const li = el('li', '', 'q-editing');
    li.dataset.id = q.id;
    const question = el('textarea', '', 'input');
    question.rows = 3;
    question.value = q.question;
    const answer = el('input', '', 'input');
    answer.value = q.answer;
    const level = select(LEVELS.map(l => [l, cap(l)]), viewing.level);
    const series = select(Object.entries(SERIES_NAME), q.series);
    const category = el('select', '', 'input');
    const fillCats = () => {
      const keep = category.value || q.category || '';
      category.innerHTML = '';
      [['', 'None']].concat(CATS_AT[level.value].map(c => [c, CAT_NAME[c]])).forEach(([v, t]) => {
        const o = el('option', t);
        o.value = v;
        if (v === keep) o.selected = true;
        category.appendChild(o);
      });
    };
    fillCats();
    level.addEventListener('change', fillCats);
    const week = el('input', '', 'input');
    week.type = 'number';
    week.min = '1';
    week.value = viewing.week;

    // Strict: exact spelling. Unticked: small vowel slips and alike-sounding consonants are forgiven.
    const strict = el('input');
    strict.type = 'checkbox';
    strict.checked = !!q.strict;
    const strictField = el('label', '', 'q-check');
    strictField.append(strict, el('span', ' Strict: no typos (macrons, case and i/j, u/v still ignored)'));

    const grid = el('div', '', 'q-grid');
    grid.append(field('Level', level), field('Type', series), field('Category', category), field('Week', week));
    const err = el('div', '', 'message');
    const save = el('button', 'Save', 'btn btn-small');
    save.type = 'button';
    const cancel = el('button', 'Cancel', 'btn btn-small btn-quiet');
    cancel.type = 'button';
    cancel.addEventListener('click', () => li.replaceWith(questionView(q)));
    save.addEventListener('click', async () => {
      save.disabled = true;
      err.textContent = '';
      try {
        const data = await api('/admin/questions/update', {
          id: q.id, question: question.value, answer: answer.value, difficulty: level.value,
          series: series.value, category: category.value, week: week.value, strict: strict.checked
        });
        if (data.status !== 'success') throw new Error(data.message || 'Not saved.');
        const moved = data.question.week !== viewing.week || data.question.difficulty !== viewing.level;
        const where = l => `week ${l.week} ${l.difficulty}: ${l.short.length ? l.short.join('; ') : 'ready'}`;
        const sent = (data.announced || []).map(a => ` 📣 Emailed ${a.sent} ${cap(a.difficulty)} player${a.sent === 1 ? '' : 's'} that week ${a.week} is up.`).join('');
        setViewerMessage((moved ? `✅ Moved to week ${data.question.week} ${data.question.difficulty}. ` : '✅ Saved. ') +
          'Now ' + data.levels.map(where).join(' · ') + '.' + sent, 'ok');
        await viewQuestions(viewing.week, viewing.level, true);
        await loadWeeks();
      } catch (e) {
        err.textContent = e.message;
        err.className = 'message error';
        save.disabled = false;
      }
    });
    const buttons = el('div', '', 'q-actions');
    buttons.append(save, cancel);
    li.append(field('Question', question), field('Answer', answer), grid, strictField, err, buttons);
    setTimeout(() => question.focus(), 0);
    return li;
  }

  async function deleteOne(q) {
    if (!window.confirm(`Delete this question from week ${viewing.week} ${viewing.level}?\n\n${q.question.slice(0, 160)}`)) return;
    try {
      const data = await api('/admin/questions/delete_one', { id: q.id });
      if (data.status !== 'success') throw new Error(data.message || 'Not deleted.');
      setViewerMessage('Deleted one question.', 'ok');
      await viewQuestions(viewing.week, viewing.level, true);
      await loadWeeks();
    } catch (e) {
      setViewerMessage(e.message, 'error');
    }
  }

  async function viewQuestions(week, level, keepMessage) {
    const data = await api(`/admin/questions/list?week=${week}&difficulty=${level}`);
    viewing = { week, level };
    if (!keepMessage) setViewerMessage('');
    document.getElementById('viewer-title').textContent = `Week ${week}, ${level} (${data.questions.length} question${data.questions.length === 1 ? '' : 's'})`;
    const list = document.getElementById('viewer-list');
    list.innerHTML = '';
    data.questions.forEach(q => list.appendChild(questionView(q)));
    if (!data.questions.length) list.appendChild(el('li', 'No questions left here.', 'muted'));
    if (!keepMessage) {
      viewer.classList.remove('hidden');
      viewer.scrollIntoView({ behavior: 'smooth' });
    }
  }

  document.getElementById('viewer-close').addEventListener('click', () => viewer.classList.add('hidden'));

  async function deleteQuestions(week, level, counts) {
    if (!window.confirm(`Delete every ${level} question for week ${week}, including its category rounds? This can't be undone.`)) return;
    try {
      const data = await api('/admin/questions/delete', { week, difficulty: level });
      setMessage(`Deleted ${data.deleted} questions from week ${week} ${level}.`, 'ok');
      viewer.classList.add('hidden');
      await loadWeeks();
    } catch (err) {
      setMessage(err.message, 'error');
    }
  }

  // --- Add a batch ---
  function invalidate() {
    checkedText = null;
    saveBtn.disabled = true;
  }

  weekInput.addEventListener('input', () => { showWeekDate(); invalidate(); });
  pasteBox.addEventListener('input', invalidate);
  // Pasting from a spreadsheet or Word keeps italics and bold, as *italic*, **bold**, ***both***.
  pasteBox.addEventListener('paste', e => {
    const text = Fmt.fromClipboard(e.clipboardData && e.clipboardData.getData('text/html'));
    if (!text || !/\*/.test(text)) return;          // nothing formatted: let the browser paste as usual
    e.preventDefault();
    const { selectionStart: a, selectionEnd: b, value } = pasteBox;
    pasteBox.value = value.slice(0, a) + text + value.slice(b);
    pasteBox.selectionStart = pasteBox.selectionEnd = a + text.length;
    invalidate();
  });
  replaceBox.addEventListener('change', invalidate);

  fileInput.addEventListener('change', async () => {
    const file = fileInput.files[0];
    if (!file) return;
    pasteBox.value = await file.text();
    invalidate();
    check();
  });

  function payload() {
    return { week: Number(weekInput.value) || null, text: pasteBox.value, replace: replaceBox.checked };
  }

  async function check() {
    problemsList.innerHTML = '';
    saveSummary.innerHTML = '';
    saveSummary.classList.add('hidden');
    preview.classList.add('hidden');
    invalidate();
    setMessage('Checking…');
    let data;
    try {
      data = await api('/admin/questions/preview', payload());
    } catch (err) {
      setMessage(err.message, 'error');
      return;
    }
    data.problems.forEach(p => problemsList.appendChild(el('li', p)));
    const long = data.long || [];
    long.forEach(p => problemsList.appendChild(el('li', `Long question ${p}`, 'warn')));

    const groups = document.getElementById('groups');
    groups.innerHTML = '';
    let warnings = long.length;
    // One block per week and level: what's being added, what's already saved, what's still missing.
    const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
    const cap = w => w.charAt(0).toUpperCase() + w.slice(1);
    data.groups.forEach(g => {
      const li = el('li', null, 'group');
      li.appendChild(el('div', null, 'group-head')).append(
        el('strong', `Week ${g.week} ${cap(g.difficulty)}`), el('span', ` (starts ${g.starts})`, 'muted'));

      const kinds = [];
      if (g.main) kinds.push(`${g.main} main`);
      if (g.tiebreaker) kinds.push(plural(g.tiebreaker, 'tiebreaker'));
      const catOnly = g.total - g.main - g.tiebreaker;  // category questions outside the full round
      if (catOnly > 0) kinds.push(`${catOnly} category-only`);
      const cats = Object.keys(g.categories || {}).length ? `; counts toward ${catList(g.categories, CAT_NAME)}` : '';
      li.appendChild(el('div', `Adding: ${plural(g.total, 'question')} (${kinds.join(', ')}${cats})`));

      const had = g.already_loaded.total;  // a question can be both main and in a category: don't add those up
      if (had) {
        if (replaceBox.checked) warnings++;  // deleting saved questions deserves a second look
        li.appendChild(replaceBox.checked
          ? el('div', `Already saved: ${plural(had, 'question')}. These will be deleted and replaced by the new ones.`, 'warn')
          : el('div', `Already saved: ${plural(had, 'question')}. The new ones are added to these (tick "Replace" to swap them out instead).`, 'note'));
      } else {
        li.appendChild(el('div', 'Already saved: none yet.', 'note'));
      }

      const after = g.after_save.short;
      li.appendChild(after.length
        ? el('div', `Still needed after this: ${after.join(' · ')}`, 'status-short')
        : el('div', 'After this: ready, every round complete.', 'status-ready'));
      groups.appendChild(li);
    });

    const tbody = document.querySelector('#rows-table tbody');
    tbody.innerHTML = '';
    data.rows.forEach((r, i) => {
      const tr = el('tr');
      [i + 1, r.week, r.difficulty, r.series, r.category ? CAT_NAME[r.category] : ''].forEach(v => tr.appendChild(el('td', String(v))));
      [r.question, r.answer].forEach(v => tr.appendChild(Fmt.render(el('td'), v)));
      if (long.some(p => p.startsWith(`#${i + 1}:`))) tr.classList.add('row-long');
      tbody.appendChild(tr);
    });
    if (data.rows.length) preview.classList.remove('hidden');

    if (data.problems.length) {
      setMessage(`${data.problems.length} problem${data.problems.length === 1 ? '' : 's'} to fix before saving.`, 'error');
    } else if (data.rows.length) {
      checkedText = JSON.stringify(payload());
      saveBtn.disabled = false;
      setMessage(`${data.rows.length === 1 ? '1 question looks' : `${data.rows.length} questions look`} good${warnings ? ' (see the notes)' : ''}. Click Save to add ${data.rows.length === 1 ? 'it' : 'them'}.`, warnings ? 'warn' : 'ok');
    } else {
      setMessage('No questions found.', 'error');
    }
  }

  checkBtn.addEventListener('click', check);

  saveBtn.addEventListener('click', async () => {
    if (checkedText !== JSON.stringify(payload())) { check(); return; }
    saveBtn.disabled = true;
    setMessage('Saving…');
    try {
      const data = await api('/admin/questions/save', payload());
      if (data.status !== 'success') {
        setMessage(data.message || 'Not saved.', 'error');
        (data.problems || []).forEach(p => problemsList.appendChild(el('li', p)));
        return;
      }
      // A level of this week that's now complete emails its players straight away.
      const sentNote = (data.announced || []).map(a => {
        const lvl = a.difficulty.charAt(0).toUpperCase() + a.difficulty.slice(1);
        return ` 📣 Emailed ${a.sent} ${lvl} player${a.sent === 1 ? '' : 's'} that week ${a.week} is up` +
          (a.failed ? ` (${a.failed} couldn't be sent)` : '') + '.';
      }).join('');
      setMessage(`✅ Saved ${data.saved} questions.${sentNote}`, 'ok');
      // Stays on screen until the next Check, so it's clear what each level still needs.
      saveSummary.innerHTML = '';
      (data.levels || []).forEach(l => {
        const li = el('li');
        li.appendChild(el('strong', `Week ${l.week} ${l.difficulty}: `));
        li.appendChild(statusLine(l.short, 'span'));
        saveSummary.appendChild(li);
      });
      saveSummary.classList.toggle('hidden', !saveSummary.children.length);
      pasteBox.value = '';
      fileInput.value = '';
      replaceBox.checked = false;
      preview.classList.add('hidden');
      weekInput.value = '';
      invalidate();
      await loadWeeks();
    } catch (err) {
      setMessage(err.message, 'error');
      saveBtn.disabled = false;
    }
  });

  loadWeeks().catch(err => setMessage(err.message, 'error'));
});
