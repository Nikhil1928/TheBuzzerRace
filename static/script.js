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
    Fmt.render(resultElement, headline || '');
    if (detail) resultElement.appendChild(Fmt.render(el('span', null, 'detail'), detail));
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

  // --- Round picker ---
  const LEVEL_NAMES = { novice: 'Novice', intermediate: 'Intermediate', advanced: 'Advanced' };
  const CATEGORY_NAMES = { mythology: 'Mythology', history: 'History', language: 'Language', literature: 'Literature' };
  const STATUS_TEXT = {
    open: null,
    in_progress: 'Continue',
    played: 'Played',
    locked: 'Closed',
    no_questions: 'Not out yet',
    not_allowed: 'Not open to you'
  };

  function roundButton(difficulty, category, info) {
    const isFull = category === null;
    const b = el('button', null, isFull ? 'round-full' : 'round-chip');
    b.type = 'button';
    const name = isFull ? 'Full round' : CATEGORY_NAMES[category];
    b.appendChild(el('span', name, 'round-name'));
    const note = STATUS_TEXT[info.status];
    if (isFull) {
      b.appendChild(el('span', note || '10 questions + tiebreakers', 'round-note'));
    } else if (note) {
      b.appendChild(el('span', note, 'round-note'));
    }
    const playable = info.status === 'open' || info.status === 'in_progress';
    b.disabled = !playable;
    b.dataset.status = info.status;
    if (playable) b.addEventListener('click', () => setDifficulty(difficulty, category, b));
    return b;
  }

  function levelNote(level) {
    const anyCat = level.categories.some(c => ['played', 'in_progress'].includes(c.status));
    if (level.full.status === 'not_allowed') return 'Not open at your registration level.';
    if (['played', 'in_progress'].includes(level.full.status)) return "You've played the full round, so this level's category rounds are closed this week.";
    if (anyCat) return "You've started category rounds, so this level's full round is closed this week. Other categories are still open.";
    return '';
  }

  // When category buttons wrap, size their block to the first row so that row starts right
  // after the label and the wrapped button sits centred under it.
  // A wrapped row of category buttons lines up under the row above: when it can sit exactly
  // under a button (e.g. 3 above, 1 below) it shares that button's left edge; otherwise it is
  // centred in the gap between two buttons. On phones (one per row) they all share one edge.
  function fitChipLists() {
    document.querySelectorAll('.chip-list').forEach(list => {
      list.style.maxWidth = '';
      const chips = [...list.children];
      chips.forEach(c => { c.style.marginLeft = ''; });
      if (chips.length < 2 || !list.offsetParent) return;
      if (getComputedStyle(list).flexDirection === 'column') return;  // phones: CSS stacks them
      const toRows = () => {
        const rows = [];
        chips.forEach(c => {
          const r = rows[rows.length - 1];
          if (r && r[0].offsetTop === c.offsetTop) r.push(c); else rows.push([c]);
        });
        return rows;
      };
      const span = row => row[row.length - 1].offsetLeft + row[row.length - 1].offsetWidth - row[0].offsetLeft;
      let rows = toRows();
      if (rows.length < 2) return;
      const width = span(rows[0]);
      list.style.maxWidth = Math.ceil(width) + 1 + 'px';
      rows = toRows();  // narrowing the box can move later buttons onto new lines
      const first = rows[0], base = first[0].offsetLeft;
      rows.slice(1).forEach(row => {
        const own = span(row), spare = first.length - row.length;
        let left = (width - own) / 2;
        if (spare > 0 && spare % 2 === 0) {
          const snap = first[spare / 2].offsetLeft - base;
          if (snap + own <= width) left = snap;
        }
        if (left > 0.5) row[0].style.marginLeft = Math.floor(left) + 'px';
      });
    });
  }
  let fitTimer;
  window.addEventListener('resize', () => { clearTimeout(fitTimer); fitTimer = setTimeout(fitChipLists, 100); });
  // The page font can arrive after the buttons are first laid out; measure again once it has.
  if (document.fonts) {
    document.fonts.ready.then(fitChipLists);
    document.fonts.addEventListener('loadingdone', fitChipLists);
  }

  function renderLevels(levels) {
    const box = document.getElementById('levels');
    box.innerHTML = '';
    let anyOpen = false, anyQuestions = false;
    levels.forEach(level => {
      const card = el('section', null, 'level-card');
      card.dataset.level = level.difficulty;
      if (level.full.status === 'not_allowed') card.classList.add('is-off');
      const head = el('div', null, 'level-head');
      head.appendChild(el('h2', LEVEL_NAMES[level.difficulty], 'level-name'));
      card.appendChild(head);
      card.appendChild(roundButton(level.difficulty, null, level.full));
      // Quick-5 categories, in alphabetical order, beside the label. A button that wraps
      // lines up under the row above it (see fitChipLists).
      const row = el('div', null, 'chip-row');
      row.appendChild(el('span', 'Or a quick 5:', 'chip-label'));
      const list = el('div', null, 'chip-list');
      [...level.categories]
        .sort((a, b) => CATEGORY_NAMES[a.category].localeCompare(CATEGORY_NAMES[b.category]))
        .forEach(c => list.appendChild(roundButton(level.difficulty, c.category, c)));
      row.appendChild(list);
      card.appendChild(row);
      const note = levelNote(level);
      if (note) card.appendChild(el('p', note, 'level-note'));
      box.appendChild(card);
      const rounds = [level.full, ...level.categories];
      if (rounds.some(r => ['open', 'in_progress'].includes(r.status))) anyOpen = true;
      if (level.full.status !== 'not_allowed' && rounds.some(r => r.count > 0)) anyQuestions = true;
    });
    if (!anyQuestions) {
      showDifficultyMessage("This week's questions aren't out yet. Check back soon.");
    } else if (!anyOpen) {
      showDifficultyMessage("You've played everything open to you this week. New questions arrive on Monday.");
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
      document.getElementById('greeting').textContent = `Welcome back, ${userData.username}!`;

      const res = await fetch('/round_status');
      if (res.status === 401) { window.location.href = '/login'; return; }
      if (!res.ok) throw new Error(`couldn't load this week's rounds (${res.status})`);
      const data = await res.json();
      gameCurrentWeek = data.week;
      weekLine.textContent = `It's week ${gameCurrentWeek}. Play the full round, or pick quick 5-question categories instead. Each can be played once a week. If you play a category round, you can't play the full round, and if you play the full round, you can't play the category rounds.`;
      renderLevels(data.levels);
      showScreen('difficulty-screen');
      fitChipLists();
    } catch (err) {
      console.error("Error loading game settings:", err);
      showScreen('difficulty-screen');
      document.getElementById('levels').innerHTML = '';
      showDifficultyMessage(`The game couldn't load (${err.message}). Refresh the page to try again.`, true);
    }
  }

  async function setDifficulty(difficulty, category, button) {
    if (gameCurrentWeek === null) return;
    document.querySelectorAll('#levels button').forEach(b => { b.disabled = true; });
    if (button) button.querySelector('.round-name').textContent = 'Starting…';

    try {
      const game = await postJSON('/game/start', { difficulty, category });
      gameId = game.game_id;
      mainCount = game.main_count;
      tiebreakerCount = game.tiebreaker_count;
      levelLabel.textContent = category
        ? `${capitalise(difficulty)} level, ${CATEGORY_NAMES[category]}`
        : `${capitalise(difficulty)} level, full round`;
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
      showDifficultyMessage(`The round couldn't start: ${err.message}.`, true);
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
    words = Fmt.words(question.text);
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
        Fmt.appendWord(questionElement, words[currentIndex++]);
        questionElement.append(' ');
      } else {
        clearInterval(interval);
        startCountdown(BUZZ_SECONDS, 'Time to buzz', () => timeUp());
      }
    }, WORD_INTERVAL_MS);
  }

  function showRestOfQuestion() {
    words.slice(currentIndex).forEach(w => {
      Fmt.appendWord(questionElement, w);
      questionElement.append(' ');
    });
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
      if (data.prompt) {
        showPrompt(data.prompt, data.seconds);
        return;
      }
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

  // One more try: their answer stays in the box so they can add to it.
  function showPrompt(text, seconds) {
    answering = true;
    setResult('prompt', `Prompt: ${text}`);
    showControl('answer');
    answerInput.disabled = false;
    submitAnswer.disabled = false;
    answerInput.focus();
    const end = answerInput.value.length;
    answerInput.setSelectionRange(end, end);
    startCountdown(seconds, 'Time to answer', () => timeUp(), true);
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
    const w = Fmt.words(text);
    const p = el('p', null, 'ctx');
    if (buzzIndex == null || buzzIndex < 0 || buzzIndex >= w.length) {
      p.textContent = 'No buzz';
      return p;
    }
    p.append('Buzzed at: ');
    if (buzzIndex > 0) {
      p.append('…');
      Fmt.appendWord(p, w[buzzIndex - 1]);
      p.append(' ');
    }
    const strong = el('strong');
    Fmt.appendWord(strong, w[buzzIndex]);
    p.appendChild(strong);
    if (buzzIndex < w.length - 1) {
      p.append(' ');
      Fmt.appendWord(p, w[buzzIndex + 1]);
      p.append('…');
    }
    return p;
  }

  // "Report ruling" under an answer marked wrong: an optional note, then it goes to the admin.
  function reportControl(index) {
    const wrap = el('div', null, 'report');
    const open = el('button', 'Think you were right? Report this ruling', 'link-button');
    open.type = 'button';
    open.addEventListener('click', () => {
      wrap.innerHTML = '';
      const note = el('input', null, 'input report-note');
      note.type = 'text';
      note.maxLength = 300;
      note.placeholder = 'Why was your answer right? (optional)';
      note.setAttribute('aria-label', 'Why was your answer right?');
      const send = el('button', 'Send report', 'btn btn-quiet btn-small');
      send.type = 'button';
      send.addEventListener('click', async () => {
        send.disabled = true;
        try {
          const res = await fetch('/game/report', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCSRFToken() },
            body: JSON.stringify({ game_id: gameId, index, note: note.value })
          });
          const d = await res.json().catch(() => ({}));
          wrap.innerHTML = '';
          wrap.appendChild(el('span', res.ok ? 'Reported. If your answer was right, your score will be updated.'
                                             : (d.message || "Couldn't send the report. Please try again."), 'muted'));
        } catch (e) {
          send.disabled = false;
        }
      });
      wrap.appendChild(note);
      wrap.appendChild(send);
      note.focus();
    });
    wrap.appendChild(open);
    return wrap;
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
      body.appendChild(Fmt.render(el('div'), r.correct ? r.correct_answer : `${r.correct_answer} (${said.replace(/\*/g, '\\*')})`));
      li.appendChild(body);
      li.appendChild(el('span', r.correct ? `+${Number(r.points).toFixed(1)}` : '0', 'points' + (r.correct ? '' : ' zero')));
      li.appendChild(buzzContext(r.question, r.buzz_index));
      if (r.reportable) li.appendChild(reportControl(r.index));
      list.appendChild(li);
    });
    summary.appendChild(list);

    const actions = el('div', null, 'summary-actions');
    const again = el('button', 'Choose another round', 'btn');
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

  initialise();
});
