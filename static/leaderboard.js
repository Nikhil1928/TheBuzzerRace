document.addEventListener('DOMContentLoaded', async () => {
  const homeBtn = document.getElementById('homeBtn');
  const weekSelector = document.getElementById('weekSelector');
  const container = document.getElementById('leaderboard-container');
  const columns = container ? container.innerHTML : '';

  homeBtn?.addEventListener('click', () => {
    window.location.href = "/";
  });

  const renderEntries = (entries, containerId) => {
    const target = document.getElementById(containerId);
    if (!target) return;
    target.innerHTML = '';

    if (entries.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'leaderboard-entry leaderboard-empty';
      empty.textContent = 'No scores yet';
      target.appendChild(empty);
      return;
    }

    let currentRank = 1;
    let previousScore = null;
    entries.forEach((entry, i) => {
      const score = Number(entry.score) || 0;
      if (score !== previousScore) currentRank = i + 1;
      const div = document.createElement('div');
      div.className = 'leaderboard-entry';
      div.textContent = `${currentRank}. ${entry.username}: ${score.toFixed(1)}`;
      target.appendChild(div);
      previousScore = score;
    });
  };

  const fetchAndRenderLeaderboard = async (week) => {
    try {
      const response = await fetch(`/leaderboard?week=${encodeURIComponent(week)}`);
      if (!response.ok) throw new Error('Failed to fetch leaderboard');
      const data = await response.json();
      if (container && !document.getElementById('novice-entries')) container.innerHTML = columns;
      const scores = data.scores || {};
      renderEntries(scores.novice || [], 'novice-entries');
      renderEntries(scores.intermediate || [], 'intermediate-entries');
      renderEntries(scores.advanced || [], 'advanced-entries');
    } catch (err) {
      if (container) container.textContent = "⚠️ Unable to load leaderboard at this time.";
      console.error('Error fetching leaderboard:', err);
    }
  };

  // Ask the server which weeks exist so the week always matches the game's clock.
  let weeks = [];
  let currentWeek = null;
  try {
    const res = await fetch('/leaderboard_weeks');
    const data = await res.json();
    weeks = data.weeks || [];
    currentWeek = data.current_week;
  } catch (err) {
    console.error('Error fetching weeks:', err);
  }

  if (weekSelector && weeks.length) {
    weeks.forEach(w => {
      const option = document.createElement('option');
      option.value = w;
      option.textContent = w === currentWeek ? `Week ${w} (this week)` : `Week ${w}`;
      weekSelector.appendChild(option);
    });
    weekSelector.value = String(currentWeek);
    weekSelector.addEventListener('change', () => fetchAndRenderLeaderboard(weekSelector.value));
  }
  await fetchAndRenderLeaderboard(currentWeek || '');
});
