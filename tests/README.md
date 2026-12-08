# Tests

Run these from the repo root. They use throwaway databases and never touch `quiz.db`.

```
pip install flask flask-wtf flask-limiter flask-talisman flask-mail python-dotenv itsdangerous playwright
python tests/test_app.py          # unit tests: game rules, scoring, answer checking, admin tools, emails
pip install python-docx pydantic pytest
python -m pytest tests/practice   # practice rounds: .docx reader, editing, buzzes, standings
```

Browser tests (need Playwright and Chromium: `playwright install chromium`):

```
python tests/run_server.py &      # local test server on http://127.0.0.1:5055 with sample questions
python tests/e2e_full.py          # plays through sign-up, login, rounds, leaderboard
```

The local test server uses small rounds (2 main questions + 1 tiebreaker) so the browser
tests run quickly; `test_app.py` checks the real round sizes (10 + 5, and 5 per category).
No email is sent by either: `test_app.py` captures messages, and the test server has no mail login.
