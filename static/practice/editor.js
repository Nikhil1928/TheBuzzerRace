/* Round editor: fix what the .docx reader got wrong, set categories and where buzzing starts.
 * Every change is one janus edit operation sent to /practice/api/rounds/<id>/op. */
document.addEventListener('DOMContentLoaded', () => {
  const { api, el, fill, say } = window.PR;
  const $ = id => document.getElementById(id);
  const rid = $('editor').dataset.roundId;
  const saveState = $('save-state');
  const msg = $('editor-message');
  let round = null;
  let editingBuzz = null;      // uid of the toss-up whose buzz points are open
  let picked = null;           // word index chosen in that panel
  let pending = 0;

  function status(text) { saveState.textContent = text; }

  async function op(name, params, rerender = true) {
    pending++;
    status('Saving…');
    try {
      round = await api(`/practice/api/rounds/${rid}/op`, { op: name, params });
      say(msg, '');
      if (rerender) render(); else renderIssues();
      status(--pending ? 'Saving…' : 'All changes saved');
      return true;
    } catch (e) {
      pending--;
      status('Not saved');
      say(msg, e.message, 'error');
      return false;
    }
  }

  // ── formatted text fields ──────────────────────────────
  function cleanHtml(node) {
    // keep b/i/u/br only; the server sanitizes too, this just keeps the comparison honest
    return node.innerHTML.replace(/&nbsp;/g, ' ').trim();
  }

  function editable(html, label, onSave, extraClass) {
    const box = el('div', {
      class: 'pr-editable' + (extraClass ? ' ' + extraClass : ''), contenteditable: 'true', role: 'textbox',
      'aria-label': label, spellcheck: 'false', html: html || ''
    });
    let start = box.innerHTML;
    box.addEventListener('focus', () => { start = box.innerHTML; });
    box.addEventListener('blur', () => { if (box.innerHTML !== start) { start = box.innerHTML; onSave(cleanHtml(box)); } });
    box.addEventListener('paste', (e) => {       // paste as plain text so Word/Docs styling doesn't come along
      e.preventDefault();
      const text = (e.clipboardData || window.clipboardData).getData('text/plain');
      document.execCommand('insertText', false, text.replace(/\s*\n\s*/g, ' '));
    });
    box.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && box.classList.contains('pr-one-line')) { e.preventDefault(); box.blur(); }
    });
    return box;
  }

  function toolbar() {
    const b = (cmd, label, title) => el('button', {
      type: 'button', class: 'pr-fmt pr-fmt-' + cmd, title, 'aria-label': title,
      onmousedown: (e) => { e.preventDefault(); document.execCommand(cmd); }
    }, label);
    return el('span', { class: 'pr-toolbar' }, b('bold', 'B', 'Bold'), b('italic', 'I', 'Italic'), b('underline', 'U', 'Underline'));
  }

  // ── issues ─────────────────────────────────────────────
  function findingsFor(uid) { return round.findings.filter(f => f.uid === uid); }

  function issueList(list) {
    return el('ul', { class: 'pr-issue-list' }, list.map(f => el('li', { class: 'pr-issue-' + (f.level || 'warn') }, f.msg)));
  }

  function renderIssues() {
    const box = $('issues');
    const errors = round.findings.filter(f => f.level === 'error');
    const others = round.findings.filter(f => f.level !== 'error');
    const notes = round.parse_notes || [];
    const nocat = round.questions.filter(q => !q.category).length;
    const parts = [];
    const link = (uid) => {
      const q = round.questions.find(x => x.uid === uid);
      return q ? el('a', { href: '#q-' + uid, class: 'pr-jump' }, `Q${q.number}`) : null;
    };
    const section = (title, list, cls, getMsg) => list.length ? el('details', { class: 'pr-issue-group ' + cls, open: cls === 'is-error' ? true : null },
      el('summary', {}, title),
      el('ul', {}, list.map(f => el('li', {}, link(f.uid), link(f.uid) ? ' ' : '', getMsg(f))))) : null;
    parts.push(section(`${errors.length} problem${errors.length === 1 ? '' : 's'} to fix`, errors, 'is-error', f => f.msg));
    parts.push(section(`${notes.length} thing${notes.length === 1 ? '' : 's'} the reader guessed`, notes, 'is-note', f => `${f.where}: ${f.msg}`));
    parts.push(section(`${others.length} style note${others.length === 1 ? '' : 's'}`, others, 'is-warn', f => f.msg));
    if (nocat) parts.push(el('p', { class: 'warn pr-nocat' }, `${nocat} question${nocat === 1 ? ' has' : 's have'} no category yet.`));
    if (!errors.length && !notes.length && !others.length && !nocat) parts.push(el('p', { class: 'status-ready' }, 'No problems found.'));
    fill(box, ...parts.filter(Boolean));
    document.querySelectorAll('.pr-card').forEach(card => {
      const slot = card.querySelector('.pr-card-issues');
      const list = findingsFor(card.dataset.uid);
      fill(slot, list.length ? issueList(list) : '');
    });
  }

  // ── question cards ─────────────────────────────────────
  // ── buzz points: where buzzing starts, joined words, split words, skipped words ──
  function buzzPanel(q) {
    const tu = q.tossup;
    const words = tu.words;
    const groupOf = i => tu.groups.find(([a, z]) => a <= i && i <= z);
    const joinedToNext = i => { const g = groupOf(i); return !!g && g[1] > i; };
    const isSplit = i => (tu.splits[String(i)] || []).length > 0;
    const sel = picked !== null && picked < words.length ? picked : null;

    const wordsLine = el('p', { class: 'pr-reader pr-reader-small pr-buzz-words' }, words.map((w, i) => [
      w.br ? el('br') : (i ? el('span', { class: 'pr-gap' + (joinedToNext(i - 1) ? ' is-joined' : '') }, ' ') : ''),
      el('button', {
        type: 'button', 'aria-pressed': sel === i ? 'true' : 'false',
        class: 'pr-bw' + (sel === i ? ' is-picked' : '') + (i < tu.preamble ? ' is-setup' : '') + (tu.mute.includes(i) ? ' is-skipped' : ''),
        onclick: () => { picked = sel === i ? null : i; render(); }
      }, w.pieces.map(pc => el('span', {
        class: 'pr-bw-piece' + (pc.unit === null ? '' : pc.unit % 2 ? ' u-odd' : ' u-even'),
        title: pc.unit === null ? 'Not a buzz point' : `Buzz point ${pc.unit + 1}`, html: pc.html
      })))
    ]));

    let actions;
    if (sel === null) {
      actions = el('p', { class: 'pr-small muted' }, 'Click a word to change it.');
    } else {
      const w = words[sel];
      const before = sel < tu.preamble;
      const btn = (label, fn, extra) => el('button', { type: 'button', class: 'btn btn-small ' + (extra || 'btn-quiet'), onclick: fn }, label);
      actions = el('div', { class: 'pr-buzz-actions' },
        el('strong', {}, `“${w.text}”`),
        sel !== tu.preamble ? btn('Buzzing starts here', () => op('set_start', { uid: q.uid, word_index: sel })) : el('span', { class: 'pr-small muted' }, 'Buzzing starts here.'),
        sel < words.length - 1 && !before ? btn(joinedToNext(sel) ? `Unjoin from “${words[sel + 1].text}”` : `Join with “${words[sel + 1].text}”`,
          () => op('toggle_merge_next', { uid: q.uid, word_index: sel })) : null,
        !before && w.text.length > 1 ? btn(isSplit(sel) ? 'Change split…' : 'Split this word…', () => splitWord(q, sel)) : null,
        !before && isSplit(sel) ? btn('Unsplit', () => op('remove_split', { uid: q.uid, word_index: sel })) : null,
        !before ? btn(tu.mute.includes(sel) ? 'Let players buzz here' : 'Skip this word', () => op('toggle_mute', { uid: q.uid, word_index: sel })) : null);
    }

    return el('div', { class: 'pr-buzz-panel' },
      el('div', { class: 'pr-row' },
        el('strong', {}, `${tu.buzzable} buzz point${tu.buzzable === 1 ? '' : 's'}`),
        el('span', { class: 'pr-small muted' }, 'Shading marks each buzz point. Grey words are setup; struck-out words are skipped.'),
        el('span', { class: 'pr-spacer' }),
        (tu.groups.length || Object.keys(tu.splits).length || tu.mute.length) ? el('button', {
          type: 'button', class: 'link', onclick: () => {
            if (window.confirm('Undo every join, split and skip on this toss-up?')) op('reset_units', { uid: q.uid });
          }
        }, 'Reset joins, splits and skips') : null,
        el('button', { type: 'button', class: 'btn btn-small', onclick: () => { editingBuzz = null; picked = null; render(); } }, 'Done')),
      wordsLine, actions);
  }

  async function splitWord(q, i) {
    const w = q.tossup.words[i].text;
    const now = q.tossup.splits[String(i)] || [];
    let shown = w;
    [...now].sort((a, b) => b - a).forEach(o => { shown = shown.slice(0, o) + '|' + shown.slice(o); });
    const typed = window.prompt(`Put a | where each buzz point should end, e.g. Rōmu|lus.\nWord: ${w}`, now.length ? shown : w);
    if (typed === null) return;
    if (typed.replace(/\|/g, '') !== w) { say(msg, 'Only add | marks; keep the letters of the word the same.', 'error'); return; }
    const offsets = [];
    let pos = 0;
    for (const ch of typed) { if (ch === '|') offsets.push(pos); else pos++; }
    const good = [...new Set(offsets)].filter(o => o > 0 && o < w.length);
    if (now.length && !(await op('remove_split', { uid: q.uid, word_index: i }, false))) return;
    for (const o of good) if (!(await op('add_split', { uid: q.uid, word_index: i, offset: o }, false))) return;
    render();
  }

  function bonusBlock(q, b) {
    let label = b.label, html = b.html, answer = b.answer;
    const save = () => op('edit_bonus_html', { uid: b.uid, label, html, answer_html: answer }, false);
    return el('div', { class: 'pr-bonus' },
      el('div', { class: 'pr-row' },
        el('select', {
          class: 'input pr-select-small', 'aria-label': 'Bonus label',
          onchange: (e) => { label = e.target.value; op('edit_bonus_html', { uid: b.uid, label, html, answer_html: answer }); }
        }, ['B1', 'B2', 'B1&2'].map(l => el('option', { value: l, selected: l === b.label ? true : null }, l))),
        toolbar(),
        el('button', {
          type: 'button', class: 'link danger', onclick: () => {
            if (window.confirm(`Delete ${b.label} from question ${q.number}?`)) op('delete_bonus', { uid: b.uid });
          }
        }, 'Delete bonus')),
      editable(b.html, `${b.label} text`, (h) => { html = h; save(); }),
      el('div', { class: 'pr-answer-row' }, el('span', { class: 'pr-answer-label' }, 'Answer'),
        editable(b.answer, `${b.label} answer`, (h) => { answer = h; save(); }, 'pr-one-line pr-answer')));
  }

  function card(q, idx, total) {
    const tu = q.tossup;
    let html = tu ? tu.html : '', answer = tu ? tu.answer : '';
    const saveTu = () => op('edit_tossup_html', { uid: q.uid, html, answer_html: answer }, false);

    return el('section', { class: 'panel pr-card', id: 'q-' + q.uid, dataset: { uid: q.uid } },
      el('div', { class: 'pr-card-head' },
        el('h2', {}, `Question ${q.number ?? ''}`),
        el('select', {
          class: 'input pr-select-small pr-cat' + (q.category ? '' : ' is-empty'), 'aria-label': 'Category',
          onchange: (e) => op('set_category', { uid: q.uid, category: e.target.value || null })
        }, el('option', { value: '' }, 'Category…'),
          [...new Set([...round.categories, q.category].filter(Boolean))].map(c => el('option', { value: c, selected: c === q.category ? true : null }, c))),
        el('span', { class: 'pr-spacer' }),
        el('button', { type: 'button', class: 'btn btn-small btn-quiet', title: 'Move up', 'aria-label': 'Move up', disabled: idx === 0 ? true : null, onclick: () => op('move_item', { uid: q.uid, direction: 'up' }) }, '↑'),
        el('button', { type: 'button', class: 'btn btn-small btn-quiet', title: 'Move down', 'aria-label': 'Move down', disabled: idx === total - 1 ? true : null, onclick: () => op('move_item', { uid: q.uid, direction: 'down' }) }, '↓'),
        el('button', { type: 'button', class: 'btn btn-small btn-quiet', onclick: () => op('add_question', { after_uid: q.uid }) }, '+ Question after'),
        el('button', {
          type: 'button', class: 'link danger', onclick: () => {
            if (window.confirm(`Delete question ${q.number}? Scores already recorded on it stop counting.`)) op('delete_item', { uid: q.uid });
          }
        }, 'Delete')),
      el('div', { class: 'pr-card-issues' }),
      q.preludes.map(p => el('p', { class: 'pr-prelude', html: p })),
      tu ? el('div', { class: 'pr-tossup' },
        el('div', { class: 'pr-row' }, el('span', { class: 'pr-part' }, 'Toss-up'), toolbar(),
          el('span', { class: 'pr-spacer' }),
          el('span', { class: 'pr-small muted' }, (tu.preamble ? `Buzzing starts at “${tu.words[tu.preamble]?.text || ''}”` : 'Buzzing starts at the first word') +
            ` · ${tu.buzzable} buzz point${tu.buzzable === 1 ? '' : 's'}`),
          el('button', { type: 'button', class: 'link', onclick: () => { editingBuzz = editingBuzz === q.uid ? null : q.uid; picked = null; render(); } },
            editingBuzz === q.uid ? 'Close buzz points' : 'Edit buzz points')),
        editingBuzz === q.uid ? buzzPanel(q) : editable(tu.html, `Question ${q.number} toss-up`, (h) => { html = h; saveTu(); }),
        el('div', { class: 'pr-answer-row' }, el('span', { class: 'pr-answer-label' }, 'Answer'),
          editable(tu.answer, `Question ${q.number} answer`, (h) => { answer = h; saveTu(); }, 'pr-one-line pr-answer'))) : null,
      el('div', { class: 'pr-bonuses' },
        q.bonuses.map(b => bonusBlock(q, b)),
        q.bonuses.length < 2 ? el('button', {
          type: 'button', class: 'btn btn-small btn-quiet',
          onclick: () => op('add_bonus', { question_uid: q.uid, label: q.bonuses.length ? 'B2' : 'B1' })
        }, '+ Bonus') : null));
  }

  function render() {
    const y = window.scrollY;
    const t = $('round-title');
    if (document.activeElement !== t) t.value = round.title || '';
    const qs = round.questions;
    fill($('questions'), ...qs.map((q, i) => card(q, i, qs.length)),
      el('div', { class: 'pr-add-end' }, el('button', { type: 'button', class: 'btn btn-on-blue', onclick: () => op('add_question', {}) }, '+ Add a question at the end')));
    renderIssues();
    window.scrollTo(0, y);
  }

  $('round-title').addEventListener('change', (e) => {
    const v = e.target.value.trim();
    if (v) op('set_title', { title: v }, false);
  });

  $('round-tournament').addEventListener('change', async (e) => {
    try { await api(`/practice/api/rounds/${rid}/meta`, { tournament: e.target.value }); status('All changes saved'); }
    catch (err) { say(msg, err.message, 'error'); }
  });

  $('round-division').addEventListener('change', async (e) => {
    try { await api(`/practice/api/rounds/${rid}/meta`, { division: Number(e.target.value) }); window.location.reload(); }
    catch (err) { say(msg, err.message, 'error'); }
  });

  window.addEventListener('beforeunload', (e) => {
    if (pending || document.activeElement?.isContentEditable) { e.preventDefault(); e.returnValue = ''; }
  });

  (async () => {
    try { round = await api(`/practice/api/rounds/${rid}`); render(); status(''); }
    catch (e) { say(msg, e.message, 'error'); }
  })();
});
