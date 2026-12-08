/* Shared helpers for the practice pages. */
window.PR = (function () {
  'use strict';
  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';

  async function api(url, body, isForm) {
    const opts = body === undefined ? {} : {
      method: 'POST',
      headers: isForm ? { 'X-CSRFToken': csrf() } : { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: isForm ? body : JSON.stringify(body)
    };
    let res;
    try {
      res = await fetch(url, opts);
    } catch (e) {
      throw new Error('Couldn’t reach the site. Check your connection and try again.');
    }
    if (res.status === 401) { window.location.href = '/login'; throw new Error('Please log in again.'); }
    let data = {};
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok) throw new Error(data.message || `Something went wrong (error ${res.status}).`);
    return data;
  }

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k === 'html') e.innerHTML = v;   // only ever server-sanitized question HTML
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (k === 'dataset') Object.assign(e.dataset, v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      e.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return e;
  }

  // like node.replaceChildren, but skips null / false entries and flattens arrays
  function fill(node, ...kids) {
    node.replaceChildren(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false && k !== ''));
  }

  function say(node, text, kind) {
    if (!node) return;
    node.textContent = text || '';
    node.className = 'message' + (kind ? ' ' + kind : '');
  }

  function when(utc) {
    if (!utc) return '';
    const d = new Date(utc.replace(' ', 'T') + 'Z');
    return isNaN(d) ? utc : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  }

  return { api, el, fill, say, when };
})();
