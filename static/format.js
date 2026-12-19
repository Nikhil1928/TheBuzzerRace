// Italics and bold in questions and answers.
//   *italic*   **bold**   ***bold italic***   \* for a real asterisk
// Fmt.words(text) splits a question into words, each a list of runs {text, b, i}, the same words
// the server counts (answer_check.word_count). Fmt.render(el, text) shows formatted text.
// Fmt.fromClipboard(html) turns italic and bold in pasted spreadsheet or Word cells into markers.
(function () {
  'use strict';

  // [{text, b, i}] runs for the whole text, markers removed.
  function runs(text) {
    const out = [];
    let b = false;
    let i = false;
    let buf = '';
    const flush = () => {
      if (buf) out.push({ text: buf, b, i });
      buf = '';
    };
    const s = String(text == null ? '' : text);
    for (let k = 0; k < s.length; k++) {
      if (s[k] === '\\' && s[k + 1] === '*') {
        buf += '*';
        k++;
        continue;
      }
      if (s[k] !== '*') {
        buf += s[k];
        continue;
      }
      let n = 1;
      while (s[k + n] === '*') n++;
      k += n - 1;
      flush();
      if (n >= 3) { b = !b; i = !i; } else if (n === 2) { b = !b; } else { i = !i; }
    }
    flush();
    return out;
  }

  // Words (split on whitespace), each a list of runs.
  function words(text) {
    const result = [];
    let cur = [];
    runs(text).forEach(r => {
      r.text.split(/(\s+)/).forEach(part => {
        if (!part) return;
        if (/^\s+$/.test(part)) {
          if (cur.length) result.push(cur);
          cur = [];
        } else {
          cur.push({ text: part, b: r.b, i: r.i });
        }
      });
    });
    if (cur.length) result.push(cur);
    return result;
  }

  function plain(text) {
    return runs(text).map(r => r.text).join('');
  }

  function runNode(r) {
    if (!r.b && !r.i) return document.createTextNode(r.text);
    const span = document.createElement('span');
    span.className = (r.b ? 'fmt-b' : '') + (r.i ? ' fmt-i' : '');
    span.textContent = r.text;
    return span;
  }

  // Append one word (from words()) to an element.
  function appendWord(el, word) {
    word.forEach(r => el.appendChild(runNode(r)));
  }

  // Replace an element's contents with formatted text.
  function render(el, text) {
    el.textContent = '';
    runs(text).forEach(r => el.appendChild(runNode(r)));
    return el;
  }

  // ── Pasting from Google Sheets, Excel or Word ─────────────────────────
  // Read the clipboard's HTML without rendering it: italic/bold come from <i>/<em>/<b>/<strong>,
  // style="font-style/font-weight" and (Excel) class rules in its <style> block.
  function classRules(doc) {
    const rules = {};
    doc.querySelectorAll('style').forEach(st => {
      const re = /\.([\w-]+)\s*\{([^}]*)\}/g;
      let m;
      while ((m = re.exec(st.textContent))) rules[m[1]] = (rules[m[1]] || '') + ';' + m[2];
    });
    return rules;
  }

  function styleOf(css) {
    const out = {};
    const fs = /(?:^|[;\s"'])font-style\s*:\s*([\w-]+)/i.exec(css || '');
    if (fs) out.i = /italic|oblique/i.test(fs[1]);
    const fw = /(?:^|[;\s"'])font-weight\s*:\s*([\w-]+)/i.exec(css || '');
    if (fw) out.b = /bold/i.test(fw[1]) || (parseInt(fw[1], 10) || 0) >= 600;
    return out;
  }

  function nodeStyle(node, rules) {
    // nearest setting wins, walking out from the text
    let b;
    let i;
    for (let e = node.parentElement; e && (b === undefined || i === undefined); e = e.parentElement) {
      const tag = e.tagName.toLowerCase();
      const own = styleOf(e.getAttribute('style'));
      (e.getAttribute('class') || '').split(/\s+/).forEach(c => {
        const r = styleOf(rules[c]);
        if (own.b === undefined && r.b !== undefined) own.b = r.b;
        if (own.i === undefined && r.i !== undefined) own.i = r.i;
      });
      if (tag === 'b' || tag === 'strong') own.b = own.b === undefined ? true : own.b;
      if (tag === 'i' || tag === 'em') own.i = own.i === undefined ? true : own.i;
      if (b === undefined && own.b !== undefined) b = own.b;
      if (i === undefined && own.i !== undefined) i = own.i;
    }
    return { b: !!b, i: !!i };
  }

  function escapeStars(t) {
    return t.replace(/\*/g, '\\*');
  }

  // Runs -> text with markers, keeping spaces outside them ("*Aeneid* " not "*Aeneid *").
  function marked(list) {
    const merged = [];
    list.forEach(r => {
      const last = merged[merged.length - 1];
      if (last && last.b === r.b && last.i === r.i) last.text += r.text;
      else merged.push({ ...r });
    });
    return merged.map(r => {
      const t = escapeStars(r.text);
      if ((!r.b && !r.i) || !t.trim()) return t;
      const mark = r.b && r.i ? '***' : r.b ? '**' : '*';
      const lead = t.match(/^\s*/)[0];
      const trail = t.match(/\s*$/)[0];
      return lead + mark + t.trim() + mark + trail;
    }).join('');
  }

  function cellText(cell, rules) {
    const list = [];
    const walk = n => {
      if (n.nodeType === 3) {
        list.push({ text: n.nodeValue.replace(/\s+/g, ' '), ...nodeStyle(n, rules) });
      } else if (n.nodeType === 1) {
        const tag = n.tagName.toLowerCase();
        if (tag === 'style' || tag === 'script' || tag === 'head') return;
        if (tag === 'br') { list.push({ text: ' ', b: false, i: false }); return; }
        n.childNodes.forEach(walk);
        if (tag === 'p' || tag === 'div') list.push({ text: ' ', b: false, i: false });
      }
    };
    walk(cell);
    return marked(list).replace(/\s+/g, ' ').trim();
  }

  // Clipboard HTML -> rows of tab-separated cells with markers, or null if there's nothing to keep.
  function fromClipboard(html) {
    if (!html) return null;
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const rules = classRules(doc);
    const rows = doc.querySelectorAll('tr');
    let lines;
    if (rows.length) {
      lines = Array.from(rows).map(tr => Array.from(tr.querySelectorAll('td, th')).map(td => cellText(td, rules)).join('\t'));
    } else {
      const blocks = doc.body.querySelectorAll('p, li, div:not(:has(p, div, li))');
      lines = blocks.length ? Array.from(blocks).map(p => cellText(p, rules)) : [cellText(doc.body, rules)];
    }
    lines = lines.filter(l => l.replace(/\t/g, '').trim());
    return lines.length ? lines.join('\n') : null;
  }

  window.Fmt = { runs, words, plain, render, appendWord, fromClipboard };
})();
