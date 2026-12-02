document.addEventListener('DOMContentLoaded', () => {
  const LEVELS = ['novice', 'intermediate', 'advanced'];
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

  function setMessage(text, kind = '') {
    message.textContent = text;
    message.className = 'message ' + kind;
  }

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
        if (c.main === 0 && c.tiebreaker === 0) {
          td.appendChild(el('span', w.week >= currentWeek ? 'none yet' : '—', w.week >= currentWeek ? 'missing' : 'muted'));
        } else {
          td.appendChild(el('span', `${c.main} + ${c.tiebreaker} tb`));
          const view = el('button', 'View', 'link');
          view.type = 'button';
          view.addEventListener('click', () => viewQuestions(w.week, level));
          const del = el('button', 'Delete', 'link danger');
          del.type = 'button';
          del.addEventListener('click', () => deleteQuestions(w.week, level, c));
          td.appendChild(view);
          td.appendChild(del);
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

  async function viewQuestions(week, level) {
    const data = await api(`/admin/questions/list?week=${week}&difficulty=${level}`);
    document.getElementById('viewer-title').textContent = `Week ${week} · ${level}`;
    const list = document.getElementById('viewer-list');
    list.innerHTML = '';
    data.questions.forEach(q => {
      const li = el('li');
      if (q.series === 'tiebreaker') li.appendChild(el('span', 'Tiebreaker ', 'tag'));
      li.appendChild(el('span', q.question));
      li.appendChild(el('div', `Answer: ${q.answer}`, 'answer'));
      list.appendChild(li);
    });
    viewer.classList.remove('hidden');
    viewer.scrollIntoView({ behavior: 'smooth' });
  }

  document.getElementById('viewer-close').addEventListener('click', () => viewer.classList.add('hidden'));

  async function deleteQuestions(week, level, counts) {
    const total = counts.main + counts.tiebreaker;
    if (!window.confirm(`Delete all ${total} ${level} questions for week ${week}? This can't be undone.`)) return;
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

    const groups = document.getElementById('groups');
    groups.innerHTML = '';
    let warnings = 0;
    data.groups.forEach(g => {
      const li = el('li');
      li.appendChild(el('strong', `Week ${g.week} ${g.difficulty}`));
      li.appendChild(el('span', ` (starts ${g.starts}): ${g.main} main + ${g.tiebreaker} tiebreaker`));
      const had = g.already_loaded.main + g.already_loaded.tiebreaker;
      if (had) {
        const note = replaceBox.checked
          ? ` — will replace the ${had} already loaded`
          : ` — ${had} already loaded; these will be added on top (tick "Replace" to swap them)`;
        li.appendChild(el('span', note, replaceBox.checked ? 'note' : 'warn'));
        if (!replaceBox.checked) warnings++;
      }
      if (g.main === 0) {
        li.appendChild(el('span', ' — no main questions, so this level won\'t be playable', 'warn'));
        warnings++;
      }
      groups.appendChild(li);
    });

    const tbody = document.querySelector('#rows-table tbody');
    tbody.innerHTML = '';
    data.rows.forEach((r, i) => {
      const tr = el('tr');
      [i + 1, r.week, r.difficulty, r.series, r.question, r.answer].forEach(v => tr.appendChild(el('td', String(v))));
      tbody.appendChild(tr);
    });
    if (data.rows.length) preview.classList.remove('hidden');

    if (data.problems.length) {
      setMessage(`${data.problems.length} problem${data.problems.length === 1 ? '' : 's'} to fix before saving.`, 'error');
    } else if (data.rows.length) {
      checkedText = JSON.stringify(payload());
      saveBtn.disabled = false;
      setMessage(`${data.rows.length} questions look good${warnings ? ' (see the notes below)' : ''}. Click Save to add them.`, warnings ? 'warn' : 'ok');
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
      setMessage(`✅ Saved ${data.saved} questions.`, 'ok');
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
