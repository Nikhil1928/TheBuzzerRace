/* Moderating a practice: click the buzz word, mark the player right (10) or a neg (0, counted),
 * and tick who helped on the bonus (+5). Everything is saved on the server as it happens. */
document.addEventListener('DOMContentLoaded', () => {
  const { api, el, fill, say } = window.PR;
  const $ = id => document.getElementById(id);
  const sid = $('play').dataset.sessionId;
  const msg = $('play-message');
  const pop = $('buzz-pop');
  let st = null;          // {session, players, teams, events}
  let round = null;       // {title, questions, categories}
  let cur = 0;            // index into round.questions
  let popUnit = null;

  const q = () => round.questions[cur];
  // 10 -> "10", 2.5 -> "2.5", 1.666 -> "1.67"
  const pts = x => String(Math.round((x || 0) * 100) / 100);
  // .742 the way NAQT prints celerity
  const cel = x => (x >= 0.9995 ? '1.000' : x.toFixed(3).replace(/^0/, ''));
  const player = id => st.players.find(p => p.id === id);
  const eventsHere = () => st.events.filter(e => e.item_uid === q().uid);

  async function send(url, body) {
    try {
      const next = await api(url, body);
      st = Object.assign(st || {}, next);
      say(msg, '');
      render();
      return true;
    } catch (e) { say(msg, e.message, 'error'); return false; }
  }
  const event = body => send(`/practice/api/sessions/${sid}/events`, body);

  // ── question ─────────────────────────────────────────────
  function goTo(i, save = true) {
    if (!round.questions.length) return;
    cur = Math.max(0, Math.min(round.questions.length - 1, i));
    closePop();
    render();
    window.scrollTo({ top: 0 });
    if (save) api(`/practice/api/sessions/${sid}/update`, { current_uid: q().uid }).catch(() => {});
  }

  // buzzes by buzz point (0-based): an event's position is its buzz point + 1
  function unitMarks() {
    const marks = {};
    for (const e of eventsHere()) {
      if (e.kind === 'bonus' || !e.position) continue;
      (marks[e.position - 1] = marks[e.position - 1] || []).push(e);
    }
    return marks;
  }

  function renderQuestion() {
    const item = q();
    const marks = unitMarks();
    const here = eventsHere();
    const buzzes = here.filter(e => e.kind !== 'bonus');
    const helped = new Set(here.filter(e => e.kind === 'bonus').map(e => e.player_id));
    const tu = item.tossup;

    const tossup = tu ? el('div', { class: 'pr-tu' },
      el('p', { class: 'pr-reader' },
        el('span', { class: 'pr-qnum' }, `${item.number}.`), ' ',
        tu.words.map((w, i) => [w.br ? el('br') : (i ? ' ' : ''),
          // a word is one piece, or several when it was split into more than one buzz point
          w.pieces.map(pc => {
            if (pc.unit === null) return el('span', { class: 'pr-word is-setup', html: pc.html });
            const m = marks[pc.unit] || [];
            const cls = ['pr-word'];
            if (m.some(e => e.kind === 'correct')) cls.push('is-correct');
            else if (m.length) cls.push('is-neg');
            if (w.pieces.length > 1) cls.push('is-piece');
            const who = m.map(e => `${player(e.player_id)?.name || '?'} ${e.kind === 'correct' ? '✓' : '✗'}`).join(', ');
            return el('button', { type: 'button', class: cls.join(' '), html: pc.html, title: who || null, dataset: { unit: pc.unit } });
          })])),
      el('p', { class: 'pr-answerline', html: tu.answer || '<em>No answer</em>' })) : el('p', { class: 'muted' }, 'This question has no toss-up.');

    const log = buzzes.length ? el('ul', { class: 'pr-buzz-log' }, buzzes.map(e => {
      const p = player(e.player_id);
      return el('li', { class: e.kind === 'correct' ? 'is-correct' : 'is-neg' },
        el('strong', {}, p ? p.name : 'Removed player'), e.kind === 'correct' ? ' got it (+10)' : ' negged',
        e.position ? el('span', { class: 'muted' }, ` at buzz point ${e.position}${e.celerity != null ? ` · celerity ${cel(e.celerity)}` : ''}`) : null, ' ',
        el('button', { type: 'button', class: 'link', onclick: () => event({ action: 'remove', id: e.id }) }, 'Undo'));
    })) : null;

    const helpersOf = uid => here.filter(e => e.kind === 'bonus' && (e.part || item.bonuses[0]?.uid) === uid).map(e => e.player_id);
    const bonuses = item.bonuses.length ? el('div', { class: 'pr-bonus-read' },
      item.bonuses.map(b => {
        const worth = b.label === 'B1&2' ? 10 : 5;
        const who = new Set(helpersOf(b.uid));
        const share = who.size ? worth / who.size : worth;
        return el('div', { class: 'pr-bonus-block' },
          el('p', { class: 'pr-reader pr-reader-bonus' }, el('span', { class: 'pr-qnum' }, b.label === 'B1&2' ? 'B1 & B2:' : `${b.label}:`), ' ', el('span', { html: b.html })),
          el('p', { class: 'pr-answerline', html: b.answer || '' }),
          st.players.length ? el('div', { class: 'pr-helped' },
            el('span', { class: 'pr-small' }, el('strong', {}, `Helped on ${b.label === 'B1&2' ? 'B1 & B2' : b.label}`),
              ` (${worth}${who.size > 1 ? `, ${pts(share)} each` : ''}): `),
            st.players.map(p => el('button', {
              type: 'button', class: 'pr-chip' + (who.has(p.id) ? ' is-on' : ''), 'aria-pressed': who.has(p.id) ? 'true' : 'false',
              dataset: who.has(p.id) ? { share: '+' + pts(share) } : {},
              onclick: () => event({ action: 'add', kind: 'bonus', item_uid: item.uid, player_id: p.id, part: b.uid })
            }, p.name))) : null);
      })) : null;

    fill($('question'), 
      item.note_before ? el('p', { class: 'pr-note' }, item.note_before) : null,
      item.preludes.map(p => el('p', { class: 'pr-prelude', html: p })),
      tossup, log, bonuses,
      item.note_after ? el('p', { class: 'pr-note' }, item.note_after) : null,
      el('div', { class: 'pr-qnav pr-qnav-bottom' },
        el('button', { type: 'button', class: 'btn btn-quiet', disabled: cur === 0 ? true : null, onclick: () => goTo(cur - 1) }, '← Previous'),
        el('span', { class: 'pr-spacer' }),
        cur < round.questions.length - 1
          ? el('button', { type: 'button', class: 'btn', onclick: () => goTo(cur + 1) }, 'Next question →')
          : el('a', { class: 'btn', href: `/practice/sessions/${sid}/standings` }, 'Finish: see standings')));
  }

  function renderNav() {
    const jump = $('jump-q');
    const done = new Set(st.events.filter(e => e.kind === 'correct').map(e => e.item_uid));
    fill(jump, ...round.questions.map((x, i) => el('option', { value: i, selected: i === cur ? true : null },
      `Question ${x.number} of ${round.questions.length}${done.has(x.uid) ? ' ✓' : ''}`)));
    $('prev-q').disabled = cur === 0;
    $('next-q').disabled = cur === round.questions.length - 1;
    const cat = $('q-category');
    const item = q();
    fill(cat, el('option', { value: '' }, 'No category'),
      [...new Set([...round.categories, item.category].filter(Boolean))].map(c => el('option', { value: c, selected: c === item.category ? true : null }, c)));
    cat.classList.toggle('is-empty', !item.category);
  }

  // ── scores and players ───────────────────────────────────
  function renderScores() {
    const ps = [...st.players].sort((a, b) => (b.points || 0) - (a.points || 0) || (b.correct || 0) - (a.correct || 0) || a.name.localeCompare(b.name));
    fill($('scoreboard'), ...ps.map(p => el('li', {},
      el('span', { class: 'pr-score-name' }, p.name, p.team ? el('span', { class: 'pr-team' }, p.team) : null),
      el('span', { class: 'pr-score-detail' }, `${p.correct || 0}✓ ${p.negs || 0}✗${p.bonus ? ` ${p.bonus}b` : ''}`),
      el('span', { class: 'pr-score-pts' }, pts(p.points)))));
    $('no-players').classList.toggle('hidden', st.players.length > 0);
    fill($('team-scores'), st.teams.length ? el('div', { class: 'pr-teams' }, el('h3', {}, 'Teams'),
      el('ol', { class: 'pr-score-list' }, st.teams.map(t => el('li', {}, el('span', { class: 'pr-score-name' }, t.name), el('span'), el('span', { class: 'pr-score-pts' }, pts(t.points)))))) : '');

    fill($('team-names'), ...[...new Set(st.players.map(p => p.team).filter(Boolean))].map(t => el('option', { value: t })));
    fill($('roster'), ...st.players.map(p => el('li', {},
      el('span', { class: 'pr-score-name' }, p.name, p.team ? el('span', { class: 'pr-team' }, p.team) : null),
      el('button', {
        type: 'button', class: 'link', onclick: () => {
          const name = window.prompt('Name', p.name);
          if (name === null) return;
          const team = window.prompt('Team (leave blank for solo)', p.team || '');
          if (team === null) return;
          send(`/practice/api/sessions/${sid}/players`, { action: 'edit', id: p.id, name, team });
        }
      }, 'Edit'),
      el('button', {
        type: 'button', class: 'link danger', onclick: () => {
          if (window.confirm(`Remove ${p.name}? Their buzzes in this practice are deleted too.`)) send(`/practice/api/sessions/${sid}/players`, { action: 'remove', id: p.id });
        }
      }, 'Remove'))));
  }

  function render() {
    if (!round.questions.length) { fill($('question'), el('p', { class: 'muted' }, 'This round has no questions.')); return; }
    renderNav();
    renderQuestion();
    renderScores();
  }

  // ── the buzz box ─────────────────────────────────────────
  const unitButtons = u => document.querySelectorAll(`#question .pr-word[data-unit="${u}"]`);
  function closePop() { pop.classList.add('hidden'); popUnit = null; document.querySelectorAll('.pr-word.is-open').forEach(w => w.classList.remove('is-open')); }

  function openPop(btn) {
    const unit = Number(btn.dataset.unit);
    popUnit = unit;
    document.querySelectorAll('.pr-word.is-open').forEach(w => w.classList.remove('is-open'));
    unitButtons(unit).forEach(b => b.classList.add('is-open'));
    const item = q();
    const here = eventsHere().filter(e => e.kind !== 'bonus');
    const status = new Map(here.map(e => [e.player_id, e.kind]));
    const text = [...unitButtons(unit)].map(b => b.textContent).join(' ').replace(/ ([—–…,;:.!?])/g, '$1');
    fill(pop, 
      el('div', { class: 'pr-pop-head' }, el('strong', {}, `Buzz on “${text}”`), el('button', { type: 'button', class: 'pr-pop-close', 'aria-label': 'Close', onclick: closePop }, '×')),
      st.players.length ? el('table', { class: 'pr-pop-table' }, st.players.map((p, i) => el('tr', {},
        el('td', { class: 'pr-pop-name' }, i < 9 ? el('kbd', {}, i + 1) : null, ' ', p.name,
          status.get(p.id) === 'correct' ? el('span', { class: 'pr-tag-ok' }, ' got it') : status.get(p.id) === 'neg' ? el('span', { class: 'pr-tag-neg' }, ' negged') : null),
        el('td', {}, el('button', { type: 'button', class: 'pr-mark pr-mark-ok', onclick: () => mark(p.id, 'correct') }, '✓ Right')),
        el('td', {}, el('button', { type: 'button', class: 'pr-mark pr-mark-neg', onclick: () => mark(p.id, 'neg') }, '✗ Neg'))))) :
        el('p', { class: 'muted' }, 'Add players on the right first.'),
      st.players.length ? el('p', { class: 'pr-small muted' }, 'Keys: number = right, Shift + number = neg, Esc = close.') : null);
    pop.classList.remove('hidden');
    const r = btn.getBoundingClientRect();
    const w = Math.min(340, window.innerWidth - 16);
    pop.style.width = w + 'px';
    pop.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + window.scrollX + 'px';
    pop.style.top = r.bottom + window.scrollY + 8 + 'px';
  }

  async function mark(pid, kind) {
    const unit = popUnit;
    closePop();
    await event({ action: 'add', kind, item_uid: q().uid, player_id: pid, unit });
  }

  $('question').addEventListener('click', (e) => {
    const btn = e.target.closest('button.pr-word');
    if (!btn) return;
    e.stopPropagation();
    if (popUnit === Number(btn.dataset.unit) && !pop.classList.contains('hidden')) closePop(); else openPop(btn);
  });
  // joined words light up together, so it's clear they're one buzz point
  $('question').addEventListener('mouseover', (e) => {
    const btn = e.target.closest('button.pr-word');
    document.querySelectorAll('.pr-word.is-hover').forEach(b => b.classList.remove('is-hover'));
    if (btn) unitButtons(btn.dataset.unit).forEach(b => b.classList.add('is-hover'));
  });
  document.addEventListener('click', (e) => { if (!pop.contains(e.target) && !e.target.closest('button.pr-word')) closePop(); });

  document.addEventListener('keydown', (e) => {
    const typing = e.target.closest('input, textarea, select, [contenteditable="true"]');
    if (typing) return;
    if (!pop.classList.contains('hidden')) {
      if (e.key === 'Escape') { closePop(); return; }
      const n = parseInt(e.code.startsWith('Digit') ? e.code.slice(5) : e.key, 10);
      if (n >= 1 && n <= 9 && st.players[n - 1]) { e.preventDefault(); mark(st.players[n - 1].id, e.shiftKey ? 'neg' : 'correct'); }
      return;
    }
    if (e.key === 'ArrowRight') { e.preventDefault(); goTo(cur + 1); }
    if (e.key === 'ArrowLeft') { e.preventDefault(); goTo(cur - 1); }
  });

  $('prev-q').addEventListener('click', () => goTo(cur - 1));
  $('next-q').addEventListener('click', () => goTo(cur + 1));
  $('jump-q').addEventListener('change', (e) => goTo(Number(e.target.value)));
  $('q-category').addEventListener('change', async (e) => {
    try {
      const r = await api(`/practice/api/rounds/${st.session.round_id}/op`, { op: 'set_category', params: { uid: q().uid, category: e.target.value || null } });
      round = r;
      render();
    } catch (err) { say(msg, err.message, 'error'); }
  });

  $('add-player').addEventListener('submit', async (e) => {
    e.preventDefault();
    const ok = await send(`/practice/api/sessions/${sid}/players`, { action: 'add', name: $('player-name').value, team: $('player-team').value });
    if (ok) { $('player-name').value = ''; $('player-name').focus(); }
  });

  (async () => {
    try {
      const data = await api(`/practice/api/sessions/${sid}`);
      round = data.round;
      delete data.round;
      st = data;
      $('round-title').textContent = round.title;
      const at = round.questions.findIndex(x => x.uid === st.session.current_uid);
      goTo(at >= 0 ? at : 0, false);
    } catch (e) { say(msg, e.message, 'error'); }
  })();
});
