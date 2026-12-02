document.addEventListener('DOMContentLoaded', async () => {
  const weekSelector = document.getElementById('weekSelector');
  const roundSelector = document.getElementById('roundSelector');
  const container = document.getElementById('leaderboard-container');
  let me = null;

  function el(tag, text, className) {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (className) e.className = className;
    return e;
  }

  function renderEntries(entries, listId) {
    const list = document.getElementById(listId);
    if (!list) return;
    list.innerHTML = '';
    if (entries === null) {
      list.appendChild(el('li', 'Literature is an advanced-only round.', 'not-offered'));
      return;
    }
    if (entries.length === 0) {
      list.appendChild(el('li', 'No scores yet', 'empty'));
      return;
    }
    let rank = 1;
    let previous = null;
    entries.forEach((entry, i) => {
      const score = Number(entry.score) || 0;
      if (score !== previous) rank = i + 1;
      previous = score;
      const li = el('li', null, entry.username === me ? 'me' : '');
      li.appendChild(el('span', String(rank), `rank${rank <= 3 ? ' r' + rank : ''}`));
      li.appendChild(el('span', entry.username, 'name'));
      li.appendChild(el('span', score.toFixed(1), 'pts'));
      list.appendChild(li);
    });
  }

  async function show() {
    const week = weekSelector.value || currentWeek || '';
    const category = roundSelector.value;
    try {
      const response = await fetch(`/leaderboard?week=${encodeURIComponent(week)}&category=${encodeURIComponent(category)}`);
      if (!response.ok) throw new Error('Failed to fetch leaderboard');
      const scores = (await response.json()).scores || {};
      ['novice', 'intermediate', 'advanced'].forEach(d =>
        renderEntries(scores[d] === undefined ? [] : scores[d], `${d}-entries`));
    } catch (err) {
      console.error('Error fetching leaderboard:', err);
      container.textContent = "The leaderboard couldn't be loaded. Refresh the page to try again.";
    }
  }

  let weeks = [];
  let currentWeek = null;
  try {
    const [weeksRes, userRes] = await Promise.all([fetch('/leaderboard_weeks'), fetch('/session_user')]);
    const data = await weeksRes.json();
    weeks = data.weeks || [];
    currentWeek = data.current_week;
    me = (await userRes.json()).username || null;
  } catch (err) {
    console.error('Error loading weeks:', err);
  }

  weeks.forEach(w => {
    weekSelector.appendChild(new Option(w === currentWeek ? `Week ${w} (this week)` : `Week ${w}`, w));
  });
  if (currentWeek) weekSelector.value = String(currentWeek);
  weekSelector.addEventListener('change', show);
  roundSelector.addEventListener('change', show);
  await show();
});
