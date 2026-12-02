document.addEventListener('DOMContentLoaded', () => {
  // --- DOM References ---
  const questionElement = document.getElementById('question');
  const startButton = document.getElementById('startButton');
  const buzzButton = document.getElementById('buzzButton');
  const answerInput = document.getElementById('answerInput');
  const submitAnswer = document.getElementById('submitAnswer');
  const answerRow = document.getElementById('answer-row');
  const nextButton = document.getElementById('nextButton');
  const resultElement = document.getElementById('result');
  const scoreElement = document.getElementById('score');
  const levelLabel = document.getElementById('level-label');
  const questionNumberElement = document.getElementById('questionNumber');
  const timerFill = document.getElementById('timer-fill');
  const timerText = document.getElementById('timer-text');
  const timerSeconds = document.getElementById('timer-seconds');
  const gameCard = document.getElementById('game-card');
  const summary = document.getElementById('summary');
  const difficultyMessage = document.getElementById('difficulty-screen-message');
  const weekLine = document.getElementById('week-line');

  const allowedDifficultiesByLevel = {
    "Novice": ["novice", "intermediate", "advanced"],
    "Intermediate": ["intermediate", "advanced"],
    "Advanced": ["advanced"]
  };
  const ALL_DIFFICULTIES = ["novice", "intermediate", "advanced"];
  const WORD_INTERVAL_MS = 343; // keep in step with WORD_INTERVAL in appbackend.py
  const BUZZ_SECONDS = 5;
  const ANSWER_SECONDS = 8;

  // --- Game State ---
  let gameCurrentWeek = null;
  let gameId = null;
  let mainCount = 0;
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

  function el(tag, text, className) {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (className) e.className = className;
    return e;
  }

  const capitalise = s => s.charAt(0).toUpperCase() + s.slice(1);

  function showDifficultyMessage(text, isError = false) {
    difficultyMessage.textContent = text;
    difficultyMessage.classList.toggle('error', isError);
  }

  function showScreen(screenId) {
    ['difficulty-screen', 'game'].forEach(id => document.getElementById(id).classList.add('hidden'));
    document.getElementById(screenId).classList.remove('hidden');
  }

  function setScore(score) {
    scoreElement.textContent = `Score ${Number(score).toFixed(1)}`;
  }

  // Only one control shows at a time: start, buzz, answer box or next.
  function showControl(which) {
    startButton.classList.toggle('hidden', which !== 'start');
    buzzButton.classList.toggle('hidden', which !== 'buzz');
    answerRow.classList.toggle('hidden', which !== 'answer');
    nextButton.classList.toggle('hidden', which !== 'next');
  }

  function setResult(kind, headline, detail) {
    resultElement.className = 'result' + (kind ? ` is-${kind}` : '');
    resultElement.textContent = headline || '';
    if (detail) resultElement.appendChild(el('span', detail, 'detail'));
    questionElement.classList.remove('is-correct', 'is-wrong');
    if (kind) questionElement.classList.add(`is-${kind}`);
  }

  // --- Timer bar ---
  function resetTimer(label = '') {
    clearInterval(countdown);
    timerFill.style.transition = 'none';
    timerFill.style.width = '0%';
    timerFill.classList.remove('is-answer');
    timerText.textContent = label;
    timerSeconds.textContent = '';
  }

  // Drains the bar over `seconds`, then calls onDone().
  function startCountdown(seconds, label, onDone, isAnswer = false) {
    clearInterval(countdown);
    let left = seconds;
    timerText.textContent = label;
    timerSeconds.textContent = `${left}s`;
    timerFill.classList.toggle('is-answer', isAnswer);
    timerFill.style.transition = 'none';
    timerFill.style.width = '100%';
    void timerFill.offsetWidth; // start the transition from full
    timerFill.style.transition = `width ${seconds}s linear`;
    timerFill.style.width = '0%';
    countdown = setInterval(() => {
      left--;
      timerSeconds.textContent = `${Math.max(left, 0)}s`;
      if (left <= 0) {
        clearInterval(countdown);
        onDone();
      }
    }, 1000);
  }

  // Fills the bar as the question is read.
  function startReadingBar(totalMs) {
    timerText.textContent = 'Reading';
    timerSeconds.textContent = '';
    timerFill.classList.remove('is-answer');
    timerFill.style.transition = 'none';
    timerFill.style.width = '0%';
    void timerFill.offsetWidth;
    timerFill.style.transition = `width ${totalMs / 1000}s linear`;
    timerFill.style.width = '100%';
  }

  function freezeBar() {
    timerFill.style.width = getComputedStyle(timerFill).width;
    timerFill.style.transition = 'none';
  }

  function clearAllTimers() {
    clearInterval(interval);
    clearInterval(countdown);
  }

  // --- Level picker ---
  function setLevel(diff, enabled, status) {
    const btn = document.getElementById(`diff-${diff}`);
    btn.disabled = !enabled;
    btn.querySelector('.level-status').textContent = status;
  }

  function setUpDifficultyButtons(userRegLevel, availableThisWeek, playedThisWeek) {
    const allowed = allowedDifficultiesByLevel[userRegLevel] || [];
    ALL_DIFFICULTIES.forEach(diff => {
      if (!allowed.includes(diff)) setLevel(diff, false, `Not open to ${userRegLevel} players`);
      else if (playedThisWeek.includes(diff)) setLevel(diff, false, 'Played this week');
      else if (!availableThisWeek.includes(diff)) setLevel(diff, false, 'No questions yet');
      else setLevel(diff, true, 'Play');
    });

    const playable = allowed.filter(d => availableThisWeek.includes(d));
    const remaining = playable.filter(d => !playedThisWeek.includes(d));
    if (playable.length === 0) {
      showDifficultyMessage("This week's questions aren't out yet. Check back soon.");
    } else if (remaining.length === 0) {
      showDifficultyMessage("You've played every level open to you this week. New questions arrive on Monday.");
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
      document.getElementById('greeting').textContent = `Welcome back, ${userData.username}!`;

      const weekRes = await fetch('/current_week');
      if (!weekRes.ok) throw new Error(`couldn't get the current week (${weekRes.status})`);
      const weekData = await weekRes.json();
      gameCurrentWeek = weekData.week;
      weekLine.textContent = `It's week ${gameCurrentWeek}. Pick a level to play. Each one can be played once a week.`;

      const playedRes = await fetch(`/played_levels?week=${gameCurrentWeek}`);
      const playedData = playedRes.ok ? await playedRes.json() : { played: [] };

      setUpDifficultyButtons(level, weekData.available || [], playedData.played || []);
      showScreen('difficulty-screen');
    } catch (err) {
      console.error("Error loading game settings:", err);
      showScreen('difficulty-screen');
      ALL_DIFFICULTIES.forEach(d => setLevel(d, false, 'Unavailable'));
      showDifficultyMessage(`The game couldn't load (${err.message}). Refresh the page to try again.`, true);
    }
  }

  async function setDifficulty(difficulty) {
    const btn = document.getElementById(`diff-${difficulty}`);
    if (!btn || btn.disabled || gameCurrentWeek === null) return;
    ALL_DIFFICULTIES.forEach(d => { document.getElementById(`diff-${d}`).disabled = true; });
    btn.querySelector('.level-status').textContent = 'Starting…';

    try {
      const game = await postJSON('/game/start', { difficulty });
      gameId = game.game_id;
      mainCount = game.main_count;
      tiebreakerCount = game.tiebreaker_count;
      levelLabel.textContent = `${capitalise(difficulty)} level`;
      summary.classList.add('hidden');
      gameCard.classList.remove('hidden');
      setScore(game.score);
      questionElement.textContent = '';
      resetTimer();

      const next = game.answered + 1;
      const inTiebreakers = next > mainCount;
      questionNumberElement.textContent = inTiebreakers
        ? `Tiebreaker ${next - mainCount} of ${tiebreakerCount}`
        : `Question ${next} of ${mainCount}`;
      startButton.textContent = inTiebreakers ? `Start tiebreaker ${next - mainCount}` : `Start question ${next}`;
      setResult(null, game.answered > 0
        ? `Picking up where you left off (${game.answered} question${game.answered === 1 ? '' : 's'} done).`
        : 'Take your time. The question starts when you press the button.');
      showControl('start');
      showScreen('game');
      startButton.focus();
    } catch (err) {
      await initialise();
      showDifficultyMessage(`The game couldn't start: ${err.message}.`, true);
    }
  }

  // --- Questions ---
  function showConnectionError(err) {
    clearAllTimers();
    resetTimer();
    showControl('none');
    setResult('wrong', 'Connection problem.', `${err.message}. Your progress is saved, so refresh the page to carry on.`);
  }

  async function nextQuestion() {
    clearAllTimers();
    showControl('none');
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
    setResult(null, '');
    questionNumberElement.textContent = `${question.tiebreaker ? 'Tiebreaker' : 'Question'} ${question.number} of ${question.of}`;

    showControl('buzz');
    buzzButton.focus();
    startReadingBar(words.length * WORD_INTERVAL_MS);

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
    freezeBar();

    const buzzIndex = Math.max(0, Math.min(currentIndex - 1, words.length - 1));
    buzzRequest = postJSON('/game/buzz', { game_id: gameId, buzz_index: buzzIndex });

    showControl('answer');
    answerInput.disabled = false;
    submitAnswer.disabled = false;
    answerInput.focus();
    startCountdown(ANSWER_SECONDS, 'Time to answer', () => timeUp(), true);
  }

  async function handleSubmitAnswer() {
    if (!answering) return;
    answering = false;
    clearAllTimers();
    submitAnswer.disabled = true;
    answerInput.disabled = true;
    showControl('none');
    resetTimer('Checking');
    showRestOfQuestion();

    try {
      const buzz = await buzzRequest;
      if (buzz.late) {
        endQuestion('wrong', 'Too late to buzz.', buzz);
        return;
      }
      const data = await postJSON('/game/answer', { game_id: gameId, answer: answerInput.value });
      setScore(data.score);
      if (data.correct) {
        endQuestion('correct', `Correct! +${Number(data.points).toFixed(1)} points`, data);
      } else {
        endQuestion('wrong', data.late ? "Time's up." : 'Not quite.', data);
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
    showControl('none');
    showRestOfQuestion();
    try {
      if (buzzRequest) await buzzRequest.catch(() => {});
      const data = await postJSON('/game/skip', { game_id: gameId });
      endQuestion('wrong', "Time's up.", data);
    } catch (err) {
      showConnectionError(err);
    }
  }

  function endQuestion(kind, headline, data) {
    resetTimer();
    setResult(kind, headline, `Answer: ${data.correct_answer}`);
    const isLast = question.number >= question.of;
    let label = 'Next question';
    if (isLast) label = (!question.tiebreaker && tiebreakerCount > 0) ? 'Start the tiebreakers' : 'See my results';
    nextButton.textContent = label;
    showControl('next');
    nextButton.focus();
  }

  // --- Summary ---
  function buzzContext(text, buzzIndex) {
    const w = text.split(' ');
    const p = el('p', null, 'ctx');
    if (buzzIndex == null || buzzIndex < 0 || buzzIndex >= w.length) {
      p.textContent = 'No buzz';
      return p;
    }
    p.append('Buzzed at: ' + (buzzIndex > 0 ? '…' + w[buzzIndex - 1] + ' ' : ''));
    p.appendChild(el('strong', w[buzzIndex]));
    if (buzzIndex < w.length - 1) p.append(' ' + w[buzzIndex + 1] + '…');
    return p;
  }

  function displaySummary(data) {
    clearAllTimers();
    resetTimer();
    gameCard.classList.add('hidden');
    summary.innerHTML = '';

    const top = el('div', null, 'summary-top');
    const left = el('div');
    left.appendChild(el('h1', 'Nice playing!'));
    left.appendChild(el('p', 'Your score is on the leaderboard.', 'muted'));
    top.appendChild(left);
    top.appendChild(el('div', Number(data.score).toFixed(1), 'final-score'));
    summary.appendChild(top);

    const list = el('ol', null, 'summary-list');
    let mainN = 0, tbN = 0;
    data.results.forEach(r => {
      const n = r.tiebreaker ? `T${++tbN}` : String(++mainN);
      const li = el('li');
      li.appendChild(el('span', n, 'num'));
      const body = el('div');
      const said = (!r.answer || r.answer === 'Unanswered') ? 'no answer' : `you said: ${r.answer}`;
      body.appendChild(el('div', r.correct ? r.correct_answer : `${r.correct_answer} (${said})`));
      li.appendChild(body);
      li.appendChild(el('span', r.correct ? `+${Number(r.points).toFixed(1)}` : '0', 'points' + (r.correct ? '' : ' zero')));
      li.appendChild(buzzContext(r.question, r.buzz_index));
      list.appendChild(li);
    });
    summary.appendChild(list);

    const actions = el('div', null, 'summary-actions');
    const again = el('button', 'Choose another level', 'btn');
    again.type = 'button';
    again.addEventListener('click', () => {
      summary.classList.add('hidden');
      gameCard.classList.remove('hidden');
      initialise();
    });
    const board = el('a', 'See the leaderboard', 'btn btn-quiet');
    board.href = '/leaderboard_page';
    actions.appendChild(again);
    actions.appendChild(board);
    summary.appendChild(actions);
    summary.classList.remove('hidden');
  }

  // --- Event handlers ---
  startButton.addEventListener('click', nextQuestion);
  nextButton.addEventListener('click', nextQuestion);
  buzzButton.addEventListener('click', handleBuzz);
  submitAnswer.addEventListener('click', handleSubmitAnswer);

  document.addEventListener('keydown', (e) => {
    if (e.repeat) return;
    if (document.activeElement === answerInput) {
      if (e.key === 'Enter') {
        e.preventDefault();
        handleSubmitAnswer();
      }
      return;
    }
    if (canBuzz && (e.key === ' ' || e.key === 'Enter')) {
      e.preventDefault(); // stops the focused button also getting "clicked"
      handleBuzz();
    }
  });

  ALL_DIFFICULTIES.forEach(level => {
    document.getElementById(`diff-${level}`).addEventListener('click', () => setDifficulty(level));
  });

  initialise();
});
