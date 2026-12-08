/* Round editor: fix what the .docx reader got wrong, set categories and where buzzing starts.
 * Every change is one janus edit operation sent to /practice/api/rounds/<id>/op. */
document.addEventListener('DOMContentLoaded', () => {
  const { api, el, fill, say } = window.PR;
  const $ = id => document.getElementById(id);
  const rid = $('editor').dataset.roundId;
  const saveState = $('save-state');
  const msg = $('editor-message');
  let round = null;
  let pickingStart = null;     // uid of the question whose start is being picked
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
  function startPicker(q) {
    const words = q.tossup.words;
    return el('div', { class: 'pr-start-picker' },
      el('p', { class: 'pr-small' }, el('strong', {}, 'Click the first word players can buzz on. '),
        'Words before it (like “Listen carefully to the following passage”) are greyed and don’t count toward buzz points.'),
      el('p', { class: 'pr-reader pr-reader-small' }, words.map((w, i) => [
        w.br ? el('br') : (i ? ' ' : ''),
        el('button', {
          type: 'button', class: 'pr-word' + (i < q.tossup.preamble ? ' is-setup' : '') + (i === q.tossup.preamble ? ' is-start' : ''),
          html: w.html, onclick: () => { pickingStart = null; op('set_start', { uid: q.uid, word_index: i }); }
        })
      ])),
      el('button', { type: 'button', class: 'btn btn-small btn-quiet', onclick: () => { pickingStart = null; render(); } }, 'Cancel'));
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
    const setupWords = tu ? tu.words.slice(0, tu.preamble).map(w => w.text).join(' ') : '';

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
          el('span', { class: 'pr-small muted' }, tu.preamble ? `Buzzing starts at “${tu.words[tu.preamble]?.text || ''}” (setup: ${setupWords.length > 60 ? setupWords.slice(0, 60) + '…' : setupWords})` : 'Buzzing starts at the first word'),
          el('button', { type: 'button', class: 'link', onclick: () => { pickingStart = q.uid; render(); } }, 'Change')),
        pickingStart === q.uid ? startPicker(q) : editable(tu.html, `Question ${q.number} toss-up`, (h) => { html = h; saveTu(); }),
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
