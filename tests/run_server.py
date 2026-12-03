import os, sys, sqlite3, tempfile
from unittest import mock
from werkzeug.security import generate_password_hash
tmp = tempfile.mkdtemp(); DB = os.path.join(tmp, "quiz.db"); os.environ["QUIZ_DB_PATH"] = DB
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repo root
con = sqlite3.connect(DB)
con.executescript("""
CREATE TABLE "scores" ("user_id" INTEGER, "username" TEXT, "score" INTEGER, "difficulty" TEXT, week TEXT);
CREATE TABLE "users" ("id" INTEGER, "username" TEXT, "password_hash" TEXT, "level" TEXT, "email" TEXT,
  "email_verified" INTEGER DEFAULT 0, "reset_token" TEXT, "reset_token_expiry" TEXT, PRIMARY KEY("id" AUTOINCREMENT));
CREATE TABLE "questions" ("question" TEXT, "answer" TEXT, "difficulty" TEXT, "week" INTEGER, "series" TEXT);
""")
import appbackend as ab
W = ab.get_current_week()
con.execute("INSERT INTO users (username,password_hash,level,email,email_verified) VALUES ('tester',?,'Novice','t@x.com',1)", (generate_password_hash("secret1"),))
# novice: 2 main + 1 tiebreaker ; intermediate: 2 main, NO tiebreakers (used to hang)
con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES ('This capital of France is home to the <Eiffel> Tower','Paris','novice',?,'main')", (W,))
con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES ('This planet is the third from the Sun','{Earth/Terra}','novice',?,'main')", (W,))
con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES ('Two plus two','4','novice',?,'tiebreaker')", (W,))
con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES ('Largest ocean','Pacific (Ocean)','intermediate',?,'main')", (W,))
con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES ('Smallest prime','2','intermediate',?,'main')", (W,))
con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES ('Three times three','9','intermediate',?,'tiebreaker')", (W,))
for u, sc, d in [("quizwhiz", 41.1, "novice"), ("maya_r", 38.0, "novice"), ("tester", 0, "skip"), ("buzzbee", 33.0, "novice"), ("leo22", 33.0, "novice"), ("anika", 47.0, "intermediate"), ("sam_k", 29.1, "intermediate"), ("prof_q", 52.1, "advanced")]:
    if d != "skip":
        con.execute("INSERT INTO scores (user_id, username, score, difficulty, week) VALUES (?,?,?,?,?)", (99, u, sc, d, W))
for i in range(8):
    con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES (?,?,?,?,?)", (f"Advanced placeholder question number {i} about something", "Answer", "advanced", W + 1, "main"))
myth = [("Who stole fire from the gods and gave it to humans?", "Prometheus"), ("Who was the Roman queen of the gods?", "Juno"),
        ("Which hero performed twelve labours?", "{Hercules/Heracles}"), ("Who was the Roman god of the sea?", "Neptune"),
        ("Which goddess was born from sea foam?", "Venus")]
hist = [("Who was the legendary first king of Rome?", "Romulus"), ("In what year was Rome traditionally founded?", "753 BC"),
        ("Which general crossed the Alps with elephants?", "Hannibal"), ("Who was the first Roman emperor?", "Augustus"),
        ("Which river did Caesar cross in 49 BC?", "Rubicon")]
for q, a in myth:
    con.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)", (q, a, "novice", W, "extra", "mythology"))
for q, a in hist:
    con.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)", (q, a, "novice", W, "extra", "history"))
for u, sc, cat in [("quizwhiz", 75.0, "mythology"), ("maya_r", 61.0, "mythology"), ("leo22", 52.0, "history")]:
    con.execute("INSERT INTO scores (user_id, username, score, difficulty, week, category) VALUES (?,?,?,?,?,?)", (98, u, sc, "novice", W, cat))
con.commit()
ab.app.config.update(SESSION_COOKIE_SECURE=False)
ab.app.config["WTF_CSRF_SSL_STRICT"] = False
# Talisman forces https; turn that off for the local test server
for f in ab.app.before_request_funcs.get(None, []):
    pass
import flask_talisman
ab.app.extensions = getattr(ab.app, "extensions", {})
ab.app.before_request_funcs[None] = [f for f in ab.app.before_request_funcs[None] if "talisman" not in repr(f).lower() and "force_https" not in getattr(f, "__name__", "")]
ab.ADMIN_USER_IDS = {1}
# The browser tests use tiny sample rounds (2 main questions + 1 tiebreaker), so let rounds open
# at that size here. test_app.py checks the real sizes (10 + 5, and 5 per category).
ab.FULL_MAIN, ab.FULL_TIEBREAKERS = 2, 1
ab.app.run(port=5055)
