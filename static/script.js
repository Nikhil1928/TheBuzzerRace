document.addEventListener('DOMContentLoaded', () => {
  // --- DOM References ---
  const params = new URLSearchParams(window.location.search);
  const fromLogin = params.get("fromLogin");
  const questionElement = document.getElementById('question');
  const buzzButton = document.getElementById('buzzButton');
  const answerInput = document.getElementById('answerInput');
  const submitAnswer = document.getElementById('submitAnswer');
  const resultElement = document.getElementById('result');
  const scoreElement = document.getElementById('score');
  const questionNumberElement = document.getElementById('questionNumber');
  const leaderboardButton = document.getElementById('leaderboardButton');
  const changeDifficultyButton = document.getElementById('changeDifficultyButton');
  const summaryContainer = document.getElementById('summary-container');
  const exitButton = document.getElementById('exitButton');
  const summaryControls = document.getElementById('summary-controls');
  const timerElement = document.getElementById('timerDisplay');
  const allowedDifficultiesByLevel = {
    "Novice": ["novice", "intermediate", "advanced"],
    "Intermediate": ["intermediate", "advanced"],
    "Advanced": ["advanced"]
  };

  // --- Global Exposure ---
  window.summaryContainer = summaryContainer;
  window.exitButton = exitButton;
  window.leaderboardButton = leaderboardButton;
  window.changeDifficultyButton = changeDifficultyButton;

  // --- Utility Functions ---
  function getCSRFToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  function showScreen(screenId) {
    const screens = ['auth-screen', 'reset-screen', 'difficulty-screen', 'game', 'summary-controls'];
    screens.forEach(id => {
      const el = document.getElementById(id);
      if (el) {
        el.classList.remove('visible');
        el.classList.add('hidden');
      }
    });

    const target = document.getElementById(screenId);
    if (target) {
      target.classList.remove('hidden');
      target.classList.add('visible');
    } else {
      console.warn(`⚠️ Attempted to show non-existent screen: ${screenId}`);
    }
  }
  window.showScreen = showScreen; // Defined before assignment (for safety)

function disableButtonsByRegistrationLevel(userRegLevel) {
  const allDifficulties = ["novice", "intermediate", "advanced"];
  // Ensure allowedDifficultiesByLevel is accessible here (should be if global or in same scope)
  const allowedForThisUser = allowedDifficultiesByLevel[userRegLevel] || [];

  allDifficulties.forEach(diff => {
    const btn = document.getElementById(`diff-${diff}`); // Matches your HTML IDs
    if (btn) {
      if (!allowedForThisUser.includes(diff)) {
        btn.disabled = true;
        btn.style.opacity = "0.3"; // Visually indicate it's disabled
        btn.title = `Your registration level (${userRegLevel}) restricts playing ${diff}.`;
      } else {
        // If allowed by registration, ensure it's enabled (this function runs first)
        btn.disabled = false;
        btn.style.opacity = "1";
        btn.title = `Play ${diff} level.`; // Default/reset title
      }
    } else {
      console.warn(`Button for difficulty ID 'diff-${diff}' not found in HTML.`);
    }
  });
}

function disableButtonsForPlayedThisWeek(playedLevelsThisWeek) {
  playedLevelsThisWeek.forEach(level => {
    const lowerLevel = level.toLowerCase(); // Ensure consistency
    const btn = document.getElementById(`diff-${lowerLevel}`); // Matches your HTML IDs
    if (btn) {
      // Only disable if it's not *already* disabled by registration level.
      // The button being !btn.disabled means registration level allows it.
      if (!btn.disabled) {
        btn.disabled = true;
        btn.style.opacity = "0.5"; // Can use a slightly different opacity
        btn.title = "You've already completed this level this week.";
      }
    } else {
      console.warn(`Button for played level ID 'diff-${lowerLevel}' not found in HTML.`);
    }
  });
}
  // --- Session Fetch Logic ---
fetch('/session_user')
  .then(res => {
    if (!res.ok) {
      console.warn("⚠️ Session fetch failed or user not logged in — redirecting to login.");
      window.location.href = "/login"; // Or your actual login page route
      throw new Error("User not logged in, redirected."); // Stop promise chain
    }
    return res.json();
  })
  .then(userData => {
    if (!userData || !userData.user_id) { // Check for a valid user object
        console.warn("⚠️ Invalid or missing user data after session check, redirecting to login.");
        window.location.href = "/login"; // Or your actual login page route
        throw new Error("Invalid user data received, redirected.");
    }
    window.sessionUser = userData; // Store user data globally (or in your preferred way)
    window.sessionUserLevel = userData.level || "Novice"; // Default to Novice if level isn't set

    console.log("👤 User session loaded:", window.sessionUser);
    console.log("🎓 User registration level:", window.sessionUserLevel);

    // --- Stage 1: Disable buttons based on registration level FIRST ---
    disableButtonsByRegistrationLevel(window.sessionUserLevel);

    // --- Show the difficulty screen (users can see options, some might be disabled) ---
    // Ensure showScreen function is defined and works
    showScreen('difficulty-screen'); // Your HTML ID for difficulty selection

    // --- Stage 2: Fetch the current game week ---
    return fetch('/current_week'); // Your backend endpoint
  })
  .then(res => {
    if (!res) return; // Handles errors from previous .then blocks that threw
    if (!res.ok) {
      throw new Error(`Failed to fetch current week: ${res.status} ${res.statusText}`);
    }
    return res.json();
  })
  .then(weekData => {
    if (!weekData || typeof weekData.week === 'undefined') {
      throw new Error("Invalid or missing 'week' property in /current_week response");
    }
    gameCurrentWeek = weekData.week; // Store the fetched week globally
    console.log(`📅 Game is operating in Week: ${gameCurrentWeek}`);

    // --- Stage 3: Fetch played levels for THIS specific week ---
    return fetch(`/played_levels?week=${gameCurrentWeek}`); // Pass current week to backend
  })
  .then(res => {
    if (!res) return;
    if (!res.ok) {
      throw new Error(`Failed to fetch played levels: ${res.status} ${res.statusText}`);
    }
    return res.json();
  })
  .then(playedData => {
    if (!playedData) return;
    if (playedData.status === "success") {
      const playedThisWeek = playedData.played || [];
      // Optional: Log if backend's queried week differs from client's expectation (should match)
      if (playedData.week_queried !== gameCurrentWeek) {
          console.warn(`Mismatch: Backend queried played levels for week ${playedData.week_queried}, but client expected ${gameCurrentWeek}. Using data for ${playedData.week_queried}.`);
      }
      console.log(`🏅 Levels completed by user in week ${playedData.week_queried}:`, playedThisWeek);

      // --- Stage 4: Disable buttons based on levels played THIS WEEK ---
      // This will only affect buttons that were not already disabled by registration level.
      disableButtonsForPlayedThisWeek(playedThisWeek);
    } else {
      console.error("❌ Server reported failure fetching played levels:", playedData.message);
      // Non-critical error: Log it, but the game can proceed.
      // Buttons for weekly completion won't be disabled if this fails.
    }
  })
  .catch(err => {
    console.error("❌❌❌ CRITICAL ERROR in initial page setup (session/week/played_levels):", err.message);
    // Display a user-friendly error if possible, especially if essential data is missing.
    // For instance, if on difficulty screen, you could show an error message there.
    const difficultyScreenMessage = document.getElementById('difficulty-screen-message'); // You might need to add an element for this
    if (difficultyScreenMessage) {
        difficultyScreenMessage.textContent = "Error loading game settings: " + err.message + ". Please refresh or try again later.";
        difficultyScreenMessage.style.color = 'red';
    } else {
        alert("Error loading game settings: " + err.message + ". Please refresh or try again later.");
    }
    // Prevent game from starting if critical data (like user session or week) is missing.
    // The redirects in earlier .then blocks should handle login issues.
  });

  if (submitAnswer) {
    submitAnswer.disabled = false;
  }

  // --- Constants and Game State ---

  let currentDifficulty = '';
  let currentQuestions = [];
  let currentTiebreakers = [];
  let currentQuestionIndex = 0;
  let interval, buzzed = false, score = 0;
  let questionTimer, answerTimer, transitionTimer;
  let questionSummaries = [];
  let currentIndex = 0;
  let canBuzz = false;
  let inTiebreaker = false;
  let askedQuestionsIndices = [];
  let gameCurrentWeek = null;

  // --- Normalizers ---
  const sanitizeAnswer = str => str.replace(/[<>&"'`]/g, '').replace(/\s+/g, ' ').trim().toLowerCase();
  const normalize = str => str.toLowerCase().replace(/[^\w\s]|_/g, "").replace(/\s+/g, " ").trim();
  const normalizeNumber = str => {
    if (!str) return '';
    const cleaned = str.replace(/,/g, '').trim().toLowerCase();
    const parsed = Number(cleaned);
    return isNaN(parsed) ? '' : parsed.toString();
  };

  const levenshtein = (a, b) => {
    const dp = Array.from({ length: a.length + 1 }, () => Array(b.length + 1).fill(0));
    for (let i = 0; i <= a.length; i++) dp[i][0] = i;
    for (let j = 0; j <= b.length; j++) dp[0][j] = j;
    for (let i = 1; i <= a.length; i++) {
      for (let j = 1; j <= b.length; j++) {
        dp[i][j] = a[i - 1] === b[j - 1]
          ? dp[i - 1][j - 1]
          : Math.min(dp[i - 1][j - 1], dp[i][j - 1], dp[i - 1][j]) + 1;
      }
    }
    return dp[a.length][b.length];
  };

  const soundex = (str) => {
    const s = str.toLowerCase().replace(/[^a-z]/g, '');
    if (!s) return '';
    const first = s[0];
    const map = { b: 1, f: 1, p: 1, v: 1, c: 2, g: 2, j: 2, k: 2, q: 2, s: 2, x: 2, z: 2, d: 3, t: 3, l: 4, m: 5, n: 5, r: 6 };
    let result = first.toUpperCase(), last = map[first] || '';
    for (let i = 1; i < s.length && result.length < 4; i++) {
      const code = map[s[i]] || '';
      if (code !== last && code !== '') {
        result += code;
        last = code;
      }
    }
    return result.padEnd(4, '0');
  };

  // --- Fetch Questions (for a week and difficulty) ---
async function fetchQuestions(week, difficulty) {
  try {
    const res = await fetch(`/questions?week=${week}&difficulty=${difficulty}`);
    if (!res.ok) {
      console.error(`Failed to fetch questions: ${res.status} ${res.statusText}`);
      // Optionally, throw an error to be caught by setDifficulty's .catch
      throw new Error(`HTTP error ${res.status} while fetching questions.`);
    }
    return await res.json();
  } catch (e) {
    console.error('❌ Error in fetchQuestions:', e);
    // Return empty array or re-throw, depending on desired error handling
    return []; // Graceful handling: returns empty array, setDifficulty will handle it
  }
}

  // --- Game/Question Mechanics ---

  function finishQuestionRender() {
    const set = inTiebreaker ? currentTiebreakers : currentQuestions;
    const question = set[currentQuestionIndex];
    const words = question.question.split(' ');
    const remainingWords = words.slice(currentIndex);
    for (let i = 0; i < remainingWords.length; i++) {
      questionElement.textContent += remainingWords[i] + ' ';
    }
    currentIndex = words.length;
  }

// This function is called when a difficulty button is clicked
function setDifficulty(difficulty) {
  // Ensure window.sessionUserLevel is available (should be from the initial fetch)
  const userRegLevel = window.sessionUserLevel;
  const normalizedDifficulty = difficulty.toLowerCase(); // Standardize

  // --- CHECK 1: Is user's registration level allowed to play this difficulty? ---
  if (!userRegLevel || !allowedDifficultiesByLevel[userRegLevel]?.includes(normalizedDifficulty)) {
    alert(`Your current registration level (${userRegLevel}) does not permit playing the ${normalizedDifficulty} difficulty.`);
    return; // Stop execution
  }

  // --- CHECK 2: Has this specific difficulty button been disabled? ---
  const diffButton = document.getElementById(`diff-${normalizedDifficulty}`);
  if (diffButton && diffButton.disabled) {
      alert(diffButton.title || `The ${normalizedDifficulty} level is currently unavailable.`);
      return; // Stop execution
  }

  // --- If all checks pass, proceed to set up and start the game: ---
  currentDifficulty = normalizedDifficulty;
  showScreen('game');

  if (gameCurrentWeek === null) {
      console.error("❌ Critical: Current game week (gameCurrentWeek) is not set. Cannot fetch questions.");
      alert("Error: Important game information (week) is missing. Please refresh the page.");
      showScreen('difficulty-screen');
      return;
  }

  console.log(`🚀 Attempting to start game: Difficulty '${currentDifficulty}', Week '${gameCurrentWeek}'`);

  fetchQuestions(gameCurrentWeek, currentDifficulty)
    .then(qData => {
      if (!qData) {
          console.error(`❌ fetchQuestions returned undefined/null for ${currentDifficulty}, week ${gameCurrentWeek}.`);
          const questionElem = document.getElementById('question');
          if(questionElem) questionElem.textContent = "Failed to load questions. Please try selecting difficulty again or refresh.";
          setTimeout(() => showScreen('difficulty-screen'), 3000);
          return;
      }
      if (qData.length === 0) {
          console.warn(`⚠️ No questions found/returned for week ${gameCurrentWeek}, difficulty ${currentDifficulty}.`);
          const questionElem = document.getElementById('question');
          if (questionElem) {
            questionElem.textContent = `No questions are currently available for the ${currentDifficulty} level in week ${gameCurrentWeek}. Please select another level or check back later.`;
          }
          const buzzBtn = document.getElementById('buzzButton');
          if (buzzBtn) buzzBtn.classList.add('hidden');
          setTimeout(() => {
            if (document.getElementById('game')?.classList.contains('visible') && (!currentQuestions || currentQuestions.length === 0)) {
                showScreen('difficulty-screen');
            }
          }, 7000);
          return;
      }

      currentQuestions = qData.filter(q => q.series === 'main');
      currentTiebreakers = qData.filter(q => q.series === 'tiebreaker');
      currentQuestionIndex = 0;
      score = 0;
      inTiebreaker = false;
      questionSummaries = [];
      askedQuestionsIndices = [];

      const scoreElem = document.getElementById('score');
      if (scoreElem) scoreElem.textContent = `Score: ${score.toFixed(1)}`;
      else console.warn("DOM element for score ('score') not found.");

      displayQuestion();
    })
    .catch(err => {
        console.error(`❌❌ Error during fetchQuestions or processing for difficulty ${currentDifficulty}:`, err);
        alert(`An error occurred while loading questions for ${currentDifficulty}: ${err.message}. Please try again or select a different level.`);
        showScreen('difficulty-screen');
    });
}

  window.setDifficulty = setDifficulty; // Expose for buttons

  function displayQuestion() {
    if (!questionElement || !submitAnswer || !buzzButton || !answerInput || !questionNumberElement) {
      console.error('🚫 Game screen not fully rendered yet.');
      return;
    }
    clearAllTimers();
    buzzed = false;
    canBuzz = true;
    resultElement.textContent = '';
    answerInput.value = '';

    const set = inTiebreaker ? currentTiebreakers : currentQuestions;

    if (!set.length) {
      questionElement.textContent = "⚠️ No questions available.";
      buzzButton.classList.add('hidden');
      submitAnswer.classList.add('hidden');
      return;
    }

    const question = set[currentQuestionIndex];
    const words = question.question.split(' ');

    currentIndex = 0;
    questionElement.textContent = '';
    const label = inTiebreaker ? 'Tiebreaker' : 'Question';
    questionNumberElement.textContent = `${label} ${currentQuestionIndex + 1} of ${set.length}`;
    askedQuestionsIndices.push(currentQuestionIndex + (inTiebreaker ? currentQuestions.length : 0));

    document.querySelector('.answer-section')?.classList.add('hidden');
    buzzButton.classList.remove('hidden');
    submitAnswer.disabled = false;
    answerInput.disabled = false;
    answerInput.classList.add('hidden');
    submitAnswer.classList.add('hidden');

    interval = setInterval(() => {
      if (currentIndex < words.length) {
        questionElement.textContent += words[currentIndex++] + ' ';
      } else {
        clearInterval(interval);
        startQuestionTimer();
      }
    }, 343);
  }

  function startQuestionTimer() {
    let timeLeft = 5;
    timerElement.classList.add('timer');
    timerElement.textContent = `Time to buzz: ${timeLeft}s`;
    questionTimer = setInterval(() => {
      timeLeft--;
      timerElement.textContent = `Time to buzz: ${timeLeft}s`;
      if (timeLeft <= 0) {
        clearInterval(questionTimer);
        timerElement.textContent = '';
        canBuzz = false;
        buzzButton.classList.add('hidden');
        resultElement.textContent = "⏰ Time's up!";
        const set = inTiebreaker ? currentTiebreakers : currentQuestions;
        const question = set[currentQuestionIndex];
        const words = question.question.split(' ');
        const buzzIndex = Math.min(currentIndex - 1, words.length - 1);
        const buzzwordContext = getBuzzwordContext(buzzIndex, question.question);

        questionSummaries[currentQuestionIndex + (inTiebreaker ? currentQuestions.length : 0)] = {
          buzzwordContext,
          buzzIndex,
          playerAnswer: 'Unanswered'
        };
        finishQuestionRender();
        showCorrectAnswer();
      }
    }, 1000);
  }

  function getBuzzwordContext(buzzIndex, fullText) {
    const words = fullText.split(' ');
    if (buzzIndex < 0 || buzzIndex >= words.length) return '';

    const boldWord = `<strong>${words[buzzIndex]}</strong>`;
    const before = buzzIndex > 0 ? words[buzzIndex - 1] : '';
    const after = buzzIndex < words.length - 1 ? words[buzzIndex + 1] : '';

    if (buzzIndex === 0) {
      return `${boldWord} ${after}`.trim();
    } else if (buzzIndex === words.length - 1) {
      return `${before} ${boldWord}`.trim();
    } else {
      return `${before} ${boldWord} ${after}`.trim();
    }
  }

  function handleBuzz() {
    if (canBuzz && !buzzed) {
      buzzed = true;
      clearAllTimers();

      const set = inTiebreaker ? currentTiebreakers : currentQuestions;
      const question = set[currentQuestionIndex];
      const words = question.question.split(' ');
      const buzzIndex = Math.min(currentIndex - 1, words.length - 1);
      const buzzwordContext = getBuzzwordContext(buzzIndex, question.question);

      questionSummaries[currentQuestionIndex + (inTiebreaker ? currentQuestions.length : 0)] = {
        buzzwordContext,
        buzzIndex,
        playerAnswer: ''
      };

      document.querySelector('.answer-section')?.classList.remove('hidden');
      answerInput.classList.remove('hidden');
      answerInput.disabled = false;
      submitAnswer.classList.remove('hidden');
      buzzButton.classList.add('hidden');
      answerInput.focus();

      startAnswerTimer();
    }
  }

  function startAnswerTimer() {
    let timeLeft = 8;
    timerElement.classList.add('timer');
    timerElement.textContent = `Time to answer: ${timeLeft}s`;
    answerTimer = setInterval(() => {
      timeLeft--;
      timerElement.textContent = `Time to answer: ${timeLeft}s`;
      if (timeLeft <= 0) {
        clearInterval(answerTimer);
        timerElement.textContent = '';
        canBuzz = false;
        answerInput.disabled = true;
        submitAnswer.disabled = true;
        document.querySelector('.answer-section')?.classList.add('hidden');
        const set = inTiebreaker ? currentTiebreakers : currentQuestions;
        const question = set[currentQuestionIndex];
        const words = question.question.split(' ');
        const buzzIndex = Math.min(currentIndex - 1, words.length - 1);
        const buzzwordContext = getBuzzwordContext(buzzIndex, question.question);

        questionSummaries[currentQuestionIndex + (inTiebreaker ? currentQuestions.length : 0)] = {
          buzzwordContext,
          buzzIndex,
          playerAnswer: 'Unanswered'
        };
        finishQuestionRender();
        resultElement.textContent = "⏰ Time's up!";
        showCorrectAnswer();
      }
    }, 1000);
  }

function parseAnswerline(input) {
  const tokens = [];
  const groupRegex = /\{([^}]+)\}|(\S+)/g;
  let match;

  while ((match = groupRegex.exec(input)) !== null) {
    if (match[1]) {
      const group = match[1];
      const splitByDoubleSlash = group.includes('//')
        ? group.split('//').map(s => s.trim())
        : group.split('/').map(s => s.trim());

      const expanded = splitByDoubleSlash.map(opt =>
        opt.replace(/^\((.*?)\)$/, '$1').trim() // strip optional ()
      );

      tokens.push(expanded);
    } else if (match[2]) {
      tokens.push([match[2].toLowerCase()]);
    }
  }

  return tokens;
}

function generateAnswerPermutations(tokenGroups) {
  const results = [];

  function backtrack(index = 0, path = []) {
    if (index === tokenGroups.length) {
      results.push(path.join(' '));
      return;
    }

    for (const option of tokenGroups[index]) {
      backtrack(index + 1, [...path, option.toLowerCase()]);
    }
  }

  backtrack();
  return results;
}

  function showCorrectAnswer() {
    const set = inTiebreaker ? currentTiebreakers : currentQuestions;
    const question = set[currentQuestionIndex];
    const correct = question.answer;
    resultElement.textContent += ` The correct answer is "${correct}".`;
    startTransitionTimer();
  }

  function moveToNextQuestion() {
    console.log("➡️ Moving to next question or summary");
    const set = inTiebreaker ? currentTiebreakers : currentQuestions;
    currentQuestionIndex++;
    if (currentQuestionIndex < set.length) {
      displayQuestion();
    } else if (!inTiebreaker) {
      inTiebreaker = true;
      currentQuestionIndex = 0;
      displayQuestion();
    } else {
      console.log("✅ All done — calling displaySummary()");
      displaySummary();
    }
  }

  function startTransitionTimer() {
    let timeLeft = 5;
    timerElement.classList.add('timer');
    console.log(`⏭️ Transition check: inTiebreaker=${inTiebreaker}, currentQuestionIndex=${currentQuestionIndex}`);
    const mainDone = !inTiebreaker && currentQuestionIndex + 1 >= currentQuestions.length;
    const tieDone = inTiebreaker && currentQuestionIndex + 1 >= currentTiebreakers.length;

    let label = 'Next question';

    if (mainDone) {
      label = 'Tiebreakers';
    } else if (tieDone) {
      label = 'Summary page';
    }

    timerElement.textContent = `${label} in: ${timeLeft}s`;

    transitionTimer = setInterval(() => {
      timeLeft--;
      timerElement.textContent = `${label} in: ${timeLeft}s`;
      if (timeLeft <= 0) {
        clearInterval(transitionTimer);
        timerElement.textContent = '';
        moveToNextQuestion();
      }
    }, 1000);
  }

  // --- Scoring ---
  function calculateScore(isCorrect, buzzIndex, questionLength) {
    if (!isCorrect) return 0;
    if (inTiebreaker) return 0.1;
    if (!questionLength || questionLength === 0) return 10;

    const buzzPercent = (buzzIndex / questionLength) * 100;
    let bonus = 0;
    if (buzzPercent <= 25) bonus = 5;
    else if (buzzPercent <= 50) bonus = 3;
    else if (buzzPercent <= 75) bonus = 1;

    return 10 + bonus;
  }

//--- Function to handle answer checking ---
function extractRequiredOptional(answer) {
  console.log("1. Original answer:", answer);

  // Remove any surrounding quotes if present
  answer = answer.replace(/^["'](.*)["']$/, '$1');
  console.log("2. After removing quotes:", answer);

  // Analyze the string character by character
  console.log("3. String length:", answer.length);
  console.log("4. Character codes:");
  for (let i = 0; i < answer.length; i++) {
    console.log(`   Char at ${i}: '${answer[i]}' - Code: ${answer.charCodeAt(i)}`);
  }

  // Try using different regex for finding parentheses
  const regexStandard = /$$([^)]+)$$/;
  const regexUnicode = /[$$\uFF08]([^$$\uFF09]+)[\)\uFF09]/; // Includes Unicode parentheses
  const regexAny = /[$$$$\{\uFF08]([^$$$$\}\uFF09]+)[\)\]\}\uFF09]/; // Very broad

  const matchStandard = answer.match(regexStandard);
  const matchUnicode = answer.match(regexUnicode);
  const matchAny = answer.match(regexAny);

  console.log("5. Standard regex match:", matchStandard);
  console.log("6. Unicode regex match:", matchUnicode);
  console.log("7. Any brackets regex match:", matchAny);

  // Manual search for parentheses
  const openIndex = answer.indexOf('(');
  const closeIndex = answer.indexOf(')');
  console.log("8. Manual search - open paren at:", openIndex, "close paren at:", closeIndex);

  if (openIndex >= 0 && closeIndex > openIndex) {
    // Found parentheses manually
    const fullMatch = answer.substring(openIndex, closeIndex + 1);
    const optionalPart = answer.substring(openIndex + 1, closeIndex).trim();
    const requiredPart = (answer.substring(0, openIndex) + answer.substring(closeIndex + 1)).trim();

    console.log("9. Manually extracted parts:", {
      fullMatch,
      optionalPart,
      requiredPart
    });

    if (requiredPart === '') {
      return { required: optionalPart, optional: null };
    }

    return { required: requiredPart, optional: optionalPart };
  }

  console.log("10. No parentheses found using any method");
  return { required: answer, optional: null };
}

// Place these outside to avoid redefinition per click
function wordsEquiv(w1, w2) {
  return soundex(w1) === soundex(w2) ||
    levenshtein(w1, w2) <= Math.floor(w2.length * 0.25);
}
function arrayEquiv(arr1, arr2) {
  if (arr1.length !== arr2.length) return false;
  for (let i = 0; i < arr1.length; ++i) {
    if (!wordsEquiv(arr1[i], arr2[i])) return false;
  }
  return true;
}

if (submitAnswer) {
  submitAnswer.addEventListener('click', () => {
    // ... (clear timers, disable inputs, etc. - your existing code here is fine) ...
    clearInterval(answerTimer);
    finishQuestionRender();
    submitAnswer.disabled = true;
    answerInput.disabled = true;
    document.querySelector('.answer-section')?.classList.add('hidden');

    const set = inTiebreaker ? currentTiebreakers : currentQuestions;
    const question = set[currentQuestionIndex];
    const userAnswerRaw = answerInput.value; // Keep raw for summary
    const correctAnswerFromDB = question.answer; // Original DB answer for display

    const summaryIndex = currentQuestionIndex + (inTiebreaker ? currentQuestions.length : 0);
    if (!questionSummaries[summaryIndex]) {
      // Initialize if not present (e.g., if buzz happened but no answer submitted yet)
      const words = question.question.split(' ');
      const buzzIndex = Math.min(currentIndex - 1, words.length - 1); // Recalculate/get buzzIndex
      const buzzwordContext = getBuzzwordContext(buzzIndex, question.question);
      questionSummaries[summaryIndex] = { buzzwordContext, buzzIndex, playerAnswer: '' };
    }
    questionSummaries[summaryIndex].playerAnswer = userAnswerRaw; // Store raw user answer

    // --- NEW Parsing and Comparison Logic ---
// Parse the correct answer format from DB
const { required, optional } = extractRequiredOptional(correctAnswerFromDB.toLowerCase());

// Normalize the user's answer
const normalizedUserAnswer = normalize(userAnswerRaw);
const userWords = normalizedUserAnswer.split(" ").filter(Boolean);

// Normalize the required and optional parts
const normalizedRequired = normalize(required);
const requiredWords = normalizedRequired.split(" ").filter(Boolean);

let isCorrect = false;

// Handle numeric answers
const isNumericAnswer = /^[\d.,eE+-]+$/.test(normalizedRequired) && optional === null;
if (isNumericAnswer) {
  isCorrect = normalizeNumber(userAnswerRaw) === normalizeNumber(required);
}
// Check if user's answer matches just the required part
else if (arrayEquiv(userWords, requiredWords)) {
  isCorrect = true;
}
// Check combinations with optional parts
else if (optional) {
  const normalizedOptional = normalize(optional);
  const optionalWords = normalizedOptional.split(" ").filter(Boolean);

  // Try required+optional
  const combinedReqOpt = requiredWords.concat(optionalWords);
  if (arrayEquiv(userWords, combinedReqOpt)) {
    isCorrect = true;
  }

  // Try optional+required
  const combinedOptReq = optionalWords.concat(requiredWords);
  if (!isCorrect && arrayEquiv(userWords, combinedOptReq)) {
    isCorrect = true;
  }

  // Check if user provided only the optional part when it's substantial
  if (!isCorrect && optionalWords.length > 0) {
    // If user's answer is just the optional part
    if (arrayEquiv(userWords, optionalWords)) {
      isCorrect = true;
    }
  }
}

    // --- Scoring and Result Display ---
    if (isCorrect) {
      resultElement.textContent = "✅ Correct!";
      const questionLength = question.question.split(' ').length; // Or a more relevant length
      const actualBuzzIndex = questionSummaries[summaryIndex]?.buzzIndex ?? questionLength;
      const earned = calculateScore(true, actualBuzzIndex, questionLength);
      score += earned;
      if(scoreElement) scoreElement.textContent = `Score: ${score.toFixed(1)} (+${earned.toFixed(1)})`;
    } else {
        console.log("INCORRECT ANSWER!");
      if(resultElement) resultElement.textContent = `❌ Incorrect. The correct answer is: "${correctAnswerFromDB}"`;
    }

    if(answerInput) answerInput.classList.add('hidden');
    if(submitAnswer) submitAnswer.classList.add('hidden');
    startTransitionTimer(); // Ensure this is called
  });
}

  // --- Score Submission ---
  async function submitScore(username, score) {
    if (!currentDifficulty || score == null) {
      console.warn("🚫 submitScore aborted: invalid difficulty or score", { currentDifficulty, score });
      showScreen('difficulty-screen');
      return;
    }

    console.log("[SUBMIT] Sending score:", { username, score, difficulty: currentDifficulty });
    console.log("[CSRF] Token used:", getCSRFToken());

    try {
      const res = await fetch('/submit_score', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCSRFToken() // ✅ Make sure your backend expects X-CSRFToken not X-CSRF-Token
        },
        body: JSON.stringify({ username, score, difficulty: currentDifficulty })
      });

      const text = await res.text();
      let data;
      try {
        data = JSON.parse(text);
      } catch (jsonErr) {
        console.error('❌ Non-JSON response from server:', text);
        return;
      }

      if (!res.ok) {
        console.error('❌ Score submission failed:', data.message || res.statusText);
      }
    } catch (e) {
      console.error('❌ Error submitting score:', e);
    }
  }

  // --- Summary Display ---
  function displaySummary() {
    clearAllTimers();

    const gameDiv = document.getElementById('game');
    gameDiv.innerHTML = ''; // Clear previous game content

    const summaryCard = document.createElement('div');
    summaryCard.className = 'quiz-summary-card';

    const summaryTitle = document.createElement('h2');
    summaryTitle.textContent = "Quiz Summary";
    summaryCard.appendChild(summaryTitle);

    const finalScore = document.createElement('div');
    finalScore.id = 'final-score';
    finalScore.textContent = `Final Score: ${score.toFixed(1)}`;
    summaryCard.appendChild(finalScore);

    const resultContainer = document.createElement('div');
    resultContainer.id = 'result';

    // Build each question summary
    askedQuestionsIndices.forEach((index) => {
      const isTiebreaker = index >= currentQuestions.length;
      const questionSet = isTiebreaker ? currentTiebreakers : currentQuestions;
      const questionIndex = isTiebreaker ? index - currentQuestions.length : index;
      const question = questionSet[questionIndex];
      const summary = questionSummaries[index] || { buzzwordContext: '', playerAnswer: 'Unanswered' };

      const summaryItem = document.createElement('div');
      summaryItem.className = 'summary-item';

      let bonus = 0;
      const buzzIndex = summary.buzzIndex ?? question.question.split(' ').length;
      const buzzPercent = (buzzIndex / question.question.split(' ').length) * 100;
      if (!isTiebreaker) {
        if (buzzPercent <= 25) bonus = 5;
        else if (buzzPercent <= 50) bonus = 3;
        else if (buzzPercent <= 75) bonus = 1;
      }

      summaryItem.innerHTML = `
        <strong>${isTiebreaker ? 'Tiebreaker' : 'Question'} ${questionIndex + 1}:</strong><br>
        ${summary.buzzwordContext ? `• Buzzword Context: "${summary.buzzwordContext}"<br>` : '• Buzzword Context: (none — no buzz)<br>'}
        • Your Answer: "${summary.playerAnswer}"<br>
        • Correct Answer: "${question.answer}"<br>
        ${!isTiebreaker && bonus > 0 ? `• Bonus Points: +${bonus}<br>` : ''}
      `;
      resultContainer.appendChild(summaryItem);
    });

    // Buttons
    const buttonContainer = document.createElement('div');
    buttonContainer.style.marginTop = '30px';
    buttonContainer.style.textAlign = 'center';

    const exitBtn = document.createElement('button');
    exitBtn.textContent = 'Exit';
    exitBtn.className = 'btn';
    exitBtn.addEventListener('click', () => window.location.href = "/");

    const leaderboardBtn = document.createElement('button');
    leaderboardBtn.textContent = 'Leaderboard';
    leaderboardBtn.className = 'btn';
    leaderboardBtn.addEventListener('click', () => window.location.href = "/leaderboard_page");

    const changeBtn = document.createElement('button');
    changeBtn.textContent = 'Change Difficulty';
    changeBtn.className = 'btn';
    changeBtn.addEventListener('click', () => {
      document.getElementById('game')?.classList.add('hidden');
      document.getElementById('difficulty-screen')?.classList.remove('hidden');
    });

    buttonContainer.appendChild(exitBtn);
    buttonContainer.appendChild(leaderboardBtn);
    buttonContainer.appendChild(changeBtn);

    summaryCard.appendChild(resultContainer);
    summaryCard.appendChild(buttonContainer);

    if (window.sessionUser?.username) {
      submitScore(window.sessionUser.username, score);
    }

    gameDiv.appendChild(summaryCard);
    gameDiv.classList.remove('hidden');
    gameDiv.classList.add('visible');
  }

  function clearAllTimers() {
    clearInterval(interval);
    clearInterval(questionTimer);
    clearInterval(answerTimer);
    clearInterval(transitionTimer);
  }

  // Event handlers and navigation
  if (buzzButton) {
    buzzButton.addEventListener('click', handleBuzz);
  }

  document.addEventListener('keydown', (e) => {
    if (canBuzz && !buzzed && [' ', 'Enter'].includes(e.key) && document.activeElement !== answerInput) {
      handleBuzz();
    } else if (buzzed && e.key === 'Enter' && document.activeElement === answerInput) {
      submitAnswer?.click();
    }
  });

  exitButton?.addEventListener('click', () => {
    window.location.href = "/";
  });

  changeDifficultyButton?.addEventListener('click', () => {
    document.getElementById('game')?.classList.add('hidden');
    document.getElementById('difficulty-screen')?.classList.remove('hidden');
  });

  leaderboardButton?.addEventListener('click', () => {
    window.location.href = '/leaderboard_page';
  });

  window.setDifficulty = setDifficulty; // For external access

  ["novice", "intermediate", "advanced"].forEach(level => {
    const btn = document.getElementById(`diff-${level}`);
    if (btn) {
      btn.addEventListener("click", () => {
        setDifficulty(level);
      });
    }
  });
});