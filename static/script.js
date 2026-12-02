document.addEventListener('DOMContentLoaded', () => {
  // --- DOM References ---
  const questionElement = document.getElementById('question');
  const buzzButton = document.getElementById('buzzButton');
  const answerInput = document.getElementById('answerInput');
  const submitAnswer = document.getElementById('submitAnswer');
  const resultElement = document.getElementById('result');
  const scoreElement = document.getElementById('score');
  const questionNumberElement = document.getElementById('questionNumber');
  const timerElement = document.getElementById('timerDisplay');
  const answerSection = document.querySelector('.answer-section');
  const gameCard = document.querySelector('#game .game-card');
  const difficultyMessage = document.getElementById('difficulty-screen-message');
  const logoutBtn = document.getElementById('logoutBtn');

  const allowedDifficultiesByLevel = {
    "Novice": ["novice", "intermediate", "advanced"],
    "Intermediate": ["intermediate", "advanced"],
    "Advanced": ["advanced"]
  };
  const ALL_DIFFICULTIES = ["novice", "intermediate", "advanced"];
  const WORD_INTERVAL_MS = 343; // keep in step with WORD_INTERVAL in appbackend.py
  const BUZZ_SECONDS = 5;
  const ANSWER_SECONDS = 8;
  const TRANSITION_SECONDS = 5;

  // --- Game State ---
  let gameCurrentWeek = null;
  let gameId = null;
  let tiebreakerCount = 0;
  let question = null;       // { text, tiebreaker, number, of }
  let words = [];
  let currentIndex = 0;      // words shown so far
  let interval, countdown;
  let canBuzz = false;
  let answering = false;
  let buzzRequest = null;

  // --- Utilities ---
  function getCSRFToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  async function postJSON(url, body) {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCSRFToken() },
      body: JSON.stringify(body)
    });
    if (res.status === 401) {
      window.location.href = '/login';
      throw new Error('not logged in');
    }
    let data = {};
    try { data = await res.json(); } catch (e) { /* non-JSON */ }
    if (!res.ok) throw new Error(data.message || `server error ${res.status}`);
    return data;
  }

  function escapeHTML(str) {
    return String(str ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  function showDifficultyMessage(text, isError = false) {
    if (!difficultyMessage) return;
    difficultyMessage.textContent = text;
    difficultyMessage.classList.toggle('error', isError);
  }

  function showScreen(screenId) {
    ['difficulty-screen', 'game'].forEach(id => {
      const el = document.getElementById(id);
      el?.classList.remove('visible');
      el?.classList.add('hidden');
    });
    const target = document.getElementById(screenId);
    target?.classList.remove('hidden');
    target?.classList.add('visible');
  }

  function setScore(score, earned) {
    scoreElement.textContent = `Score: ${Number(score).toFixed(1)}` + (earned ? ` (+${Number(earned).toFixed(1)})` : '');
  }

  // Runs onTick(secondsLeft) every second, then onDone().
  function startCountdown(seconds, label, onDone) {
    clearInterval(countdown);
    let left = seconds;
    timerElement.textContent = `${label}: ${left}s`;
    countdown = setInterval(() => {
      left--;
      timerElement.textContent = `${label}: ${left}s`;
      if (left <= 0) {
        clearInterval(countdown);
        timerElement.textContent = '';
        onDone();
      }
    }, 1000);
  }

  function clearAllTimers() {
    clearInterval(interval);
    clearInterval(countdown);
  }

  // --- Difficulty screen ---
  function disableButton(diff, title, opacity) {
    const btn = document.getElementById(`diff-${diff}`);
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    btn.style.opacity = opacity;
    btn.title = title;
  }

  function setUpDifficultyButtons(userRegLevel, availableThisWeek, playedThisWeek) {
    const allowed = allowedDifficultiesByLevel[userRegLevel] || [];
    ALL_DIFFICULTIES.forEach(diff => {
      const btn = document.getElementById(`diff-${diff}`);
      if (btn) {
        btn.disabled = false;
        btn.style.opacity = "1";
        btn.title = `Play ${diff} level.`;
      }
    });
    ALL_DIFFICULTIES.forEach(diff => {
      if (!allowed.includes(diff)) disableButton(diff, `Your registration level (${userRegLevel}) can't play ${diff}.`, "0.3");
    });
    playedThisWeek.forEach(diff => disableButton(diff.toLowerCase(), "You've already completed this level this week.", "0.5"));
    ALL_DIFFICULTIES.forEach(diff => {
      if (!availableThisWeek.includes(diff)) disableButton(diff, "No questions for this level this week yet.", "0.3");
    });

    const playable = allowed.filter(d => availableThisWeek.includes(d));
    const remaining = playable.filter(d => !playedThisWeek.includes(d));
    if (playable.length === 0) {
      showDifficultyMessage(`This week's questions (week ${gameCurrentWeek}) aren't out yet. Check back soon!`);
    } else if (remaining.length === 0) {
      showDifficultyMessage("You've played every level available to you this week. See how you did on the leaderboard!");
    } else {
      showDifficultyMessage('');
    }
  }

  async function initialise() {
    try {
      const sessionRes = await fetch('/session_user');
      const userData = sessionRes.ok ? await sessionRes.json() : null;
      if (!userData || !userData.user_id) {
        window.location.href = "/login";
        return;
      }
      const level = userData.level || "Novice";

      const weekRes = await fetch('/current_week');
      if (!weekRes.ok) throw new Error(`couldn't get the current week (${weekRes.status})`);
      const weekData = await weekRes.json();
      gameCurrentWeek = weekData.week;

      const playedRes = await fetch(`/played_levels?week=${gameCurrentWeek}`);
      const playedData = playedRes.ok ? await playedRes.json() : { played: [] };

      setUpDifficultyButtons(level, weekData.available || [], playedData.played || []);
      showScreen('difficulty-screen');
    } catch (err) {
      console.error("Error loading game settings:", err);
      showScreen('difficulty-screen');
      ALL_DIFFICULTIES.forEach(d => disableButton(d, "Unavailable", "0.3"));
      showDifficultyMessage(`Error loading the game: ${err.message}. Please refresh the page.`, true);
    }
  }

  async function setDifficulty(difficulty) {
    const btn = document.getElementById(`diff-${difficulty}`);
    if (!btn || btn.disabled || gameCurrentWeek === null) return;
    ALL_DIFFICULTIES.forEach(d => { const b = document.getElementById(`diff-${d}`); if (b) b.disabled = true; });

    try {
      const game = await postJSON('/game/start', { difficulty });
      gameId = game.game_id;
      tiebreakerCount = game.tiebreaker_count;
      setScore(game.score);
      showScreen('game');
      if (game.answered > 0) {
        resultElement.textContent = `Picking up where you left off (${game.answered} question${game.answered === 1 ? '' : 's'} done).`;
      }
      nextQuestion();
    } catch (err) {
      await initialise();
      showDifficultyMessage(`Couldn't start the game: ${err.message}.`, true);
    }
  }

  // --- Questions ---
  function showConnectionError(err) {
    clearAllTimers();
    questionElement.textContent = `Connection problem: ${err.message}. Your progress is saved. Refresh the page to carry on.`;
    buzzButton.classList.add('hidden');
    answerSection?.classList.add('hidden');
  }

  async function nextQuestion() {
    clearAllTimers();
    let data;
    try {
      data = await postJSON('/game/next', { game_id: gameId });
    } catch (err) {
      showConnectionError(err);
      return;
    }
    if (data.done) {
      displaySummary(data);
      return;
    }
    question = data;
    displayQuestion();
  }

  function displayQuestion() {
    canBuzz = true;
    answering = false;
    buzzRequest = null;
    words = question.text.split(' ');
    currentIndex = 0;
    questionElement.textContent = '';
    answerInput.value = '';
    if (!resultElement.textContent.startsWith('Picking up')) resultElement.textContent = '';
    questionNumberElement.textContent = `${question.tiebreaker ? 'Tiebreaker' : 'Question'} ${question.number} of ${question.of}`;

    answerSection?.classList.add('hidden');
    buzzButton.classList.remove('hidden');

    interval = setInterval(() => {
      if (currentIndex < words.length) {
        questionElement.textContent += words[currentIndex++] + ' ';
      } else {
        clearInterval(interval);
        startCountdown(BUZZ_SECONDS, 'Time to buzz', () => timeUp());
      }
    }, WORD_INTERVAL_MS);
  }

  function showRestOfQuestion() {
    questionElement.textContent += words.slice(currentIndex).join(' ');
    currentIndex = words.length;
  }

  function handleBuzz() {
    if (!canBuzz) return;
    canBuzz = false;
    answering = true;
    clearAllTimers();
    resultElement.textContent = '';

    const buzzIndex = Math.max(0, Math.min(currentIndex - 1, words.length - 1));
    buzzRequest = postJSON('/game/buzz', { game_id: gameId, buzz_index: buzzIndex });

    buzzButton.classList.add('hidden');
    answerSection?.classList.remove('hidden');
    answerInput.disabled = false;
    submitAnswer.disabled = false;
    answerInput.focus();
    startCountdown(ANSWER_SECONDS, 'Time to answer', () => timeUp());
  }

  async function handleSubmitAnswer() {
    if (!answering) return;
    answering = false;
    clearAllTimers();
    submitAnswer.disabled = true;
    answerInput.disabled = true;
    answerSection?.classList.add('hidden');
    showRestOfQuestion();

    try {
      const buzz = await buzzRequest;
      if (buzz.late) {
        endQuestion("⏰ Too late to buzz.", buzz);
        return;
      }
      const data = await postJSON('/game/answer', { game_id: gameId, answer: answerInput.value });
      if (data.correct) {
        setScore(data.score, data.points);
        endQuestion("✅ Correct!", data);
      } else {
        endQuestion(data.late ? "⏰ Time's up!" : "❌ Incorrect.", data);
      }
    } catch (err) {
      showConnectionError(err);
    }
  }

  // Buzz or answer timer ran out.
  async function timeUp() {
    canBuzz = false;
    answering = false;
    clearAllTimers();
    buzzButton.classList.add('hidden');
    answerSection?.classList.add('hidden');
    showRestOfQuestion();
    try {
      if (buzzRequest) await buzzRequest.catch(() => {});
      const data = await postJSON('/game/skip', { game_id: gameId });
      endQuestion("⏰ Time's up!", data);
    } catch (err) {
      showConnectionError(err);
    }
  }

  function endQuestion(message, data) {
    resultElement.textContent = `${message} The correct answer is "${data.correct_answer}".`;
    const isLast = question.number >= question.of;
    let label = 'Next question';
    if (isLast) label = (!question.tiebreaker && tiebreakerCount > 0) ? 'Tiebreakers' : 'Summary page';
    startCountdown(TRANSITION_SECONDS, `${label} in`, () => nextQuestion());
  }

  // --- Summary ---
  function buzzContext(text, buzzIndex) {
    const w = text.split(' ');
    if (buzzIndex == null || buzzIndex < 0 || buzzIndex >= w.length) return '';
    const parts = [];
    if (buzzIndex > 0) parts.push(escapeHTML(w[buzzIndex - 1]));
    parts.push(`<strong>${escapeHTML(w[buzzIndex])}</strong>`);
    if (buzzIndex < w.length - 1) parts.push(escapeHTML(w[buzzIndex + 1]));
    return parts.join(' ');
  }

  function displaySummary(data) {
    clearAllTimers();
    gameCard.classList.add('hidden');

    const card = document.createElement('div');
    card.className = 'quiz-summary-card';
    card.innerHTML = `
      <h2>Quiz Summary</h2>
      <div id="final-score">Final Score: ${Number(data.score).toFixed(1)}</div>
      <div id="score-save-status">Score saved to the leaderboard.</div>`;

    const list = document.createElement('div');
    list.className = 'summary-results';
    let mainN = 0, tbN = 0;
    data.results.forEach(r => {
      const n = r.tiebreaker ? ++tbN : ++mainN;
      const bonus = (!r.tiebreaker && r.correct) ? r.points - 10 : 0;
      const ctx = buzzContext(r.question, r.buzz_index);
      const item = document.createElement('div');
      item.className = 'summary-item';
      item.innerHTML = `
        <strong>${r.tiebreaker ? 'Tiebreaker' : 'Question'} ${n}:</strong><br>
        ${ctx ? `• Buzzword Context: "${ctx}"<br>` : '• Buzzword Context: (none — no buzz)<br>'}
        • Your Answer: "${escapeHTML(r.answer)}" ${r.correct ? '✅' : ''}<br>
        • Correct Answer: "${escapeHTML(r.correct_answer)}"<br>
        ${bonus > 0 ? `• Bonus Points: +${bonus}<br>` : ''}`;
      list.appendChild(item);
    });

    const buttons = document.createElement('div');
    buttons.className = 'summary-buttons';
    [['Exit', '/'], ['Leaderboard', '/leaderboard_page'], ['Change Difficulty', '/game']].forEach(([text, href]) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn';
      b.textContent = text;
      b.addEventListener('click', () => { window.location.href = href; });
      buttons.appendChild(b);
    });

    card.appendChild(list);
    card.appendChild(buttons);
    document.getElementById('game').appendChild(card);
  }

  // --- Event handlers ---
  buzzButton.addEventListener('click', handleBuzz);
  submitAnswer.addEventListener('click', handleSubmitAnswer);

  document.addEventListener('keydown', (e) => {
    if (document.activeElement === answerInput) {
      if (e.key === 'Enter') {
        e.preventDefault();
        handleSubmitAnswer();
      }
      return;
    }
    if (canBuzz && (e.key === ' ' || e.key === 'Enter')) {
      e.preventDefault(); // stops a focused button also getting "clicked"
      handleBuzz();
    }
  });

  ALL_DIFFICULTIES.forEach(level => {
    document.getElementById(`diff-${level}`)?.addEventListener('click', () => setDifficulty(level));
  });

  logoutBtn?.addEventListener('click', async () => {
    try {
      await fetch('/logout', { method: 'POST', headers: { 'X-CSRFToken': getCSRFToken() } });
    } finally {
      window.location.href = '/';
    }
  });

  initialise();
});
