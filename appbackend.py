from flask import Flask, render_template, jsonify, request, session, url_for, redirect, abort
from werkzeug.security import generate_password_hash, check_password_hash
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
from flask_mail import Mail, Message
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from dotenv import load_dotenv
from datetime import datetime, timedelta
import json
import math
import random
import secrets
import sqlite3
import sys
import time
import os
import re
import pytz

from answer_check import is_correct, is_strict, display_answer, prompt_for, word_count
from questions_io import (parse_questions, save_questions, summarize, empty_counts, shortfalls, combine, check_row,
                          CATEGORIES, CATEGORIES_BY_DIFFICULTY, length_warnings,
                          FULL_MAIN, FULL_TIEBREAKERS, CATEGORY_SIZE)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("QUIZ_DB_PATH", os.path.join(BASE_DIR, "quiz.db"))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def log(msg):
    print(msg, file=sys.stderr)


# ─────────────────────────────
# 🔐 Secret key
# ─────────────────────────────
# The secret key signs sessions, CSRF tokens, and email/reset links. It MUST be the
# same in every worker process and across reloads, otherwise people get logged out
# at random, score submissions fail the CSRF check, and emailed links stop working.
# Use SECRET_KEY from .env if set; otherwise create one once and keep it on disk.
def load_secret_key():
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(BASE_DIR, ".flask_secret_key")
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    with open(key_path) as f:
        key = f.read().strip()
    if not key:  # another worker is mid-write; fall back to reading again
        with open(key_path) as f:
            key = f.read().strip()
    return key


# ─────────────────────────────
# 🔐 Security + App Setup
# ─────────────────────────────
app = Flask(__name__)
app.secret_key = load_secret_key()
app.config.update({
    "SESSION_COOKIE_HTTPONLY": True,
    "SESSION_COOKIE_SECURE": True,
    "SESSION_COOKIE_SAMESITE": "Lax",
    "WTF_CSRF_TIME_LIMIT": None,  # token lives as long as the session
    # The mail provider is set in .env (MAIL_SERVER/MAIL_PORT); Mailgun stays the default.
    'MAIL_SERVER': os.environ.get("MAIL_SERVER", "smtp.mailgun.org"),
    'MAIL_PORT': int(os.environ.get("MAIL_PORT", "587")),
    'MAIL_USE_TLS': True,
    'MAIL_USERNAME': os.environ.get("MAIL_USERNAME"),
    'MAIL_PASSWORD': os.environ.get("MAIL_PASSWORD"),
    # Shown in inboxes as "The Buzzer Race <no-reply@thebuzzerrace.com>".
    'MAIL_DEFAULT_SENDER': (os.environ.get("MAIL_SENDER_NAME", "The Buzzer Race"),
                            os.environ.get("MAIL_DEFAULT_SENDER", "no-reply@thebuzzerrace.com"))
})

CST = pytz.timezone("US/Central")
START_DATE = CST.localize(datetime(2025, 4, 7, 0, 0, 0))
DIFFICULTIES = ("novice", "intermediate", "advanced")
LEVELS = ("Novice", "Intermediate", "Advanced")
ALLOWED_DIFFICULTIES_BY_LEVEL = {
    "Novice": {"novice", "intermediate", "advanced"},
    "Intermediate": {"intermediate", "advanced"},
    "Advanced": {"advanced"},
}
MIN_PASSWORD_LENGTH = 6
# Accounts that can open the Add questions page (/admin/questions), by user id.
# 18 = Nikhil. Override with ADMIN_USER_IDS=18,42 in .env.
ADMIN_USER_IDS = {int(x) for x in os.environ.get("ADMIN_USER_IDS", "18").split(",") if x.strip().isdigit()}

# Game timing (seconds). WORD_INTERVAL must match the reveal speed in static/script.js.
WORD_INTERVAL = 0.343
BUZZ_WINDOW = 5        # time to buzz after the last word appears
ANSWER_WINDOW = 8      # time to answer after buzzing
PROMPT_WINDOW = 5      # time to add to an answer after a prompt
GRACE = 3              # allowance for slow connections
BUZZ_SLACK_WORDS = 4   # how far before the server's own estimate a buzz may be claimed
MAIN_POINTS = 10
TIEBREAKER_POINTS = 0.1

mail = Mail(app)
csrf = CSRFProtect(app)
limiter = Limiter(key_func=get_remote_address, app=app)

Talisman(app, content_security_policy={
    'default-src': "'self'",
    'script-src': "'self'",
    'style-src': "'self' https://fonts.googleapis.com",
    'font-src': "'self' https://fonts.gstatic.com",
})

serializer = URLSafeTimedSerializer(app.secret_key)
app.permanent_session_lifetime = timedelta(days=30)  # stay logged in for 30 days of inactivity

# ─────────────────────────────
# 📂 DB & Validation
# ─────────────────────────────
# Words matched anywhere in a username (after undoing leetspeak).
BAD_WORDS_ANYWHERE = {"shit", "fuck", "bitch", "nigger", "nigga", "cunt", "retard",
                      "whore", "slut", "pussy", "nazi"}
# Short words that also occur inside ordinary words ("class", "skill", "grape",
# "Dickens"), so they only count as a whole part of the username, e.g. "big_ass".
BAD_WORDS_WHOLE = {"ass", "fag", "dick", "gay", "rape", "kill"}
LEET_REPLACEMENTS = {'@': 'a', '4': 'a', '1': 'i', '!': 'i', '3': 'e', '0': 'o',
                     '$': 's', '5': 's', '7': 't', '+': 't'}


def username_variants(text):
    """Lower-cased forms of a username to check: as typed, with leetspeak undone,
    and with 1/! read as 'l' instead of 'i'."""
    low = text.lower()
    de_leet = ''.join(LEET_REPLACEMENTS.get(c, c) for c in low)
    de_leet_l = de_leet.replace('i', 'l')
    alt = ''.join({'1': 'l', '!': 'l'}.get(c, LEET_REPLACEMENTS.get(c, c)) for c in low)
    return {low, de_leet, alt, de_leet_l}


def contains_bad_word(text):
    for form in username_variants(text):
        if any(bad in form for bad in BAD_WORDS_ANYWHERE):
            return True
        parts = [p for p in re.split(r"[_\W]+", form) if p]
        if any(p in BAD_WORDS_WHOLE for p in parts):
            return True
    return False


def is_valid_username(username):
    return bool(re.match(r"^[a-zA-Z0-9_]{3,28}$", username))


def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def send_email(subject, recipient, body):
    """Send an email; return True on success, False (and log) on failure."""
    try:
        msg = Message(subject, recipients=[recipient])
        msg.body = body
        mail.send(msg)
        return True
    except Exception as e:
        # When the mail server refuses a message, closing the connection afterwards can raise a
        # second, vaguer error ("Connection unexpectedly closed"); log the server's real reason too.
        first = e.__context__ or e.__cause__
        reason = f"{e!r}" + (f" after {first!r}" if first else "")
        log(f"Email to {recipient} failed: {reason}")
        return False


def send_confirmation_email(username, email):
    """Send the confirmation link. Whether it went out is recorded on the account
    (users.email_error holds when it last failed), so the admin page can flag it."""
    token = serializer.dumps(email, salt='email-confirm')
    confirm_url = url_for('confirm_email', token=token, _external=True)
    ok = send_email(
        "Confirm your Buzzer Race account", email,
        f"Salve {username},\n\n"
        f"Welcome to The Buzzer Race! Confirm your account here (the link works for 24 hours):\n"
        f"{confirm_url}\n\n"
        f"TBR"
    )
    db = get_db_connection()
    try:
        db.execute("UPDATE users SET email_error = ? WHERE LOWER(email) = ?",
                   (None if ok else utc_now_text(), email.lower()))
        db.commit()
    finally:
        db.close()
    return ok


def init_db():
    """Create the table that holds games in progress (questions and answers stay here)."""
    db = get_db_connection()
    db.execute("""
        CREATE TABLE IF NOT EXISTS games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            week INTEGER NOT NULL,
            difficulty TEXT NOT NULL,
            questions TEXT NOT NULL,
            main_count INTEGER NOT NULL,
            pos INTEGER NOT NULL DEFAULT -1,
            phase TEXT NOT NULL DEFAULT 'done',
            served_at REAL,
            buzz_at REAL,
            buzz_index INTEGER,
            results TEXT NOT NULL DEFAULT '[]',
            score REAL NOT NULL DEFAULT 0,
            finished INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS games_user_week ON games (user_id, week, difficulty)")
    # Prompts: which question was prompted (one prompt per question), until when, and the first answer.
    game_columns = [r[1] for r in db.execute("PRAGMA table_info(games)")]
    for col, kind in (("prompt_pos", "INTEGER"), ("prompt_until", "REAL"), ("prompt_answer", "TEXT")):
        if col not in game_columns:
            db.execute(f"ALTER TABLE games ADD COLUMN {col} {kind}")
    # Category rounds: NULL category means the full round (and all older data).
    for table in ("questions", "games", "scores"):
        columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
        if "category" not in columns:
            db.execute(f"ALTER TABLE {table} ADD COLUMN category TEXT")
    # Typo rule per question: 1 = strict (exact spelling); NULL = small typos forgiven.
    if "strict" not in [r[1] for r in db.execute("PRAGMA table_info(questions)")]:
        db.execute("ALTER TABLE questions ADD COLUMN strict INTEGER")
    # Players can report a ruling they think was wrong; the admin accepts or rejects it.
    db.execute("""
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER NOT NULL,
            question_index INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT,
            note TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            alerted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            resolved_at TEXT,
            UNIQUE (game_id, question_index)
        )
    """)
    # When each account was made (unknown for older accounts), and whether the admin
    # has been told it is still unconfirmed a day later.
    user_columns = [r[1] for r in db.execute("PRAGMA table_info(users)")]
    if "created_at" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN created_at TEXT")
    if "admin_alerted" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN admin_alerted INTEGER NOT NULL DEFAULT 0")
    if "email_error" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN email_error TEXT")
    # "Your level's questions are up" emails: players can turn them off (1 = on).
    if "level_emails" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN level_emails INTEGER NOT NULL DEFAULT 1")
    # One row per week and level once its players have been emailed, so it's announced only once.
    db.execute("""
        CREATE TABLE IF NOT EXISTS level_announcements (
            week INTEGER NOT NULL,
            difficulty TEXT NOT NULL,
            started_at TEXT NOT NULL,
            sent INTEGER NOT NULL DEFAULT 0,
            failed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (week, difficulty)
        )
    """)
    # Players whose "questions are up" email didn't go through; the hourly task tries them again.
    db.execute("""
        CREATE TABLE IF NOT EXISTS level_email_retries (
            week INTEGER NOT NULL,
            difficulty TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            tries INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (week, difficulty, user_id)
        )
    """)
    db.commit()
    db.close()


def get_current_week():
    now = datetime.now(CST)
    delta = now - START_DATE
    return max(1, (delta.days // 7) + 1)


def week_start(week):
    return (START_DATE + timedelta(days=7 * (week - 1))).date()


def is_admin():
    return session.get("user_id") in ADMIN_USER_IDS


def round_status(db, user_id, week, reg_level, difficulty):
    """What this player can do at one level this week.
    Rules: the full round (10 + tiebreakers) and the 5-question category rounds
    overlap, so starting either kind closes the other for that level and week.
    Category rounds can each be played once.
    A round only opens once all its questions are loaded (FULL_MAIN main questions and
    FULL_TIEBREAKERS tiebreakers, or CATEGORY_SIZE in a category), so a week can be filled in
    over several sittings without players seeing a half-written round."""
    allowed = reg_level not in ALLOWED_DIFFICULTIES_BY_LEVEL or difficulty in ALLOWED_DIFFICULTIES_BY_LEVEL[reg_level]
    series_counts = dict(db.execute(
        "SELECT series, COUNT(*) FROM questions WHERE week = ? AND LOWER(difficulty) = ? GROUP BY series",
        (week, difficulty)).fetchall())
    full_count = series_counts.get("main", 0)
    full_ready = full_count >= FULL_MAIN and series_counts.get("tiebreaker", 0) >= FULL_TIEBREAKERS
    cat_counts = dict(db.execute(
        "SELECT category, COUNT(*) FROM questions WHERE week = ? AND LOWER(difficulty) = ? "
        "AND category IS NOT NULL GROUP BY category", (week, difficulty)).fetchall())
    games = db.execute("SELECT category, finished FROM games WHERE user_id = ? AND week = ? AND difficulty = ?",
                       (user_id, week, difficulty)).fetchall()
    scores = db.execute("SELECT category FROM scores WHERE user_id = ? AND week = ? AND LOWER(difficulty) = ?",
                        (user_id, week, difficulty)).fetchall()
    played = {r["category"] for r in scores} | {g["category"] for g in games if g["finished"]}
    started = {g["category"] for g in games}
    any_category_started = any(c is not None for c in started | played)
    full_started = None in started or None in played

    def status(category, ready):
        if not allowed:
            return "not_allowed"
        if category in played:
            return "played"
        if category in started:
            return "in_progress"
        if category is None and any_category_started:
            return "locked"
        if category is not None and full_started:
            return "locked"
        return "open" if ready else "no_questions"

    return {
        "difficulty": difficulty,
        "full": {"status": status(None, full_ready), "count": full_count},
        "categories": [{"category": c, "status": status(c, cat_counts.get(c, 0) >= CATEGORY_SIZE), "count": cat_counts.get(c, 0)}
                       for c in CATEGORIES_BY_DIFFICULTY[difficulty]],
    }


def available_difficulties(db, week):
    """Levels with at least one complete round (full or category) this week."""
    out = []
    for d in DIFFICULTIES:
        series = dict(db.execute("SELECT series, COUNT(*) FROM questions WHERE week = ? AND LOWER(difficulty) = ? "
                                 "GROUP BY series", (week, d)).fetchall())
        cats = db.execute("SELECT COUNT(*) FROM questions WHERE week = ? AND LOWER(difficulty) = ? AND category IS NOT NULL "
                          "GROUP BY category HAVING COUNT(*) >= ?", (week, d, CATEGORY_SIZE)).fetchall()
        if (series.get("main", 0) >= FULL_MAIN and series.get("tiebreaker", 0) >= FULL_TIEBREAKERS) or cats:
            out.append(d)
    return out


# ─────────────────────────────
# 📣 "This week's questions are up" emails
# ─────────────────────────────
# A level's players are emailed once per week, when that level is ready (everything the admin
# page lists for it is loaded: shortfalls() is empty). Questions loaded ahead of time are announced
# at ANNOUNCE_TIME Eastern on the Monday the week starts (the hourly task notify_levels.py does this);
# a level finished during its week is announced as soon as the admin saves the last of it.
# Only players registered at that level hear about it, and anyone can unsubscribe.
ET = pytz.timezone("America/New_York")
ANNOUNCE_TIME = (6, 28)          # 6:28 a.m. Eastern; the hourly task runs at :28 past
SITE_URL = os.environ.get("SITE_URL", "https://www.thebuzzerrace.com").rstrip("/")
LEVEL_OF_DIFFICULTY = {d: d.capitalize() for d in DIFFICULTIES}


def announce_from(week):
    """The moment (Eastern) a week's announcements may go out: ANNOUNCE_TIME on its first day."""
    return ET.localize(datetime.combine(week_start(week), datetime.min.time()).replace(
        hour=ANNOUNCE_TIME[0], minute=ANNOUNCE_TIME[1]))


def level_ready(counts, difficulty):
    return counts is not None and counts.get("total", 0) > 0 and not shortfalls(counts, difficulty)


def unsubscribe_url(user_id):
    token = serializer.dumps(user_id, salt="level-emails")
    return f"{SITE_URL}/emails/unsubscribe/{token}"


def level_email(user, week, difficulty):
    level = LEVEL_OF_DIFFICULTY[difficulty]
    start = week_start(week)
    unsub = unsubscribe_url(user["id"])
    msg = Message(f"Week {week} {level} Questions are Live!", recipients=[user["email"]])
    msg.body = (
        f"Salve {user['username']},\n\n"
        f"This week's {level} questions are ready on The Buzzer Race "
        f"(week {week}, starting {start:%A, %B} {start.day})!\n\n"
        f"Play here: {SITE_URL}/game\n\n"
        f"You're getting this because you play The Buzzer Race at the {level} level.\n"
        f"Don't want these emails? Unsubscribe here: {unsub}\n\n"
        f"TBR"
    )
    # Lets Gmail, Outlook and Apple Mail show their own one-click "Unsubscribe" button.
    msg.extra_headers = {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    return msg


def announce_ready_levels(db, now=None, only=None):
    """Email every level of the current week that is ready and not yet announced.
    `only` limits it to some levels (the ones just saved). Returns [{difficulty, week, sent, failed}].
    Before announce_from(week) nothing goes out: the hourly task sends those at ANNOUNCE_TIME."""
    now = now or datetime.now(ET)
    week = max(1, ((now.astimezone(CST) - START_DATE).days // 7) + 1)
    if now < announce_from(week):
        return []
    counts = week_counts(db)
    done = []
    for d in DIFFICULTIES:
        if only is not None and d not in only:
            continue
        if not level_ready(counts.get((week, d)), d):
            continue
        # Claim the announcement first, so two saves (or a save and the hourly task) can't both send it.
        cur = db.execute("INSERT OR IGNORE INTO level_announcements (week, difficulty, started_at) VALUES (?, ?, ?)",
                         (week, d, utc_now_text()))
        db.commit()
        if cur.rowcount == 0:
            continue
        players = db.execute("SELECT id, username, email FROM users WHERE level = ? AND email_verified = 1 "
                             "AND level_emails = 1 AND email IS NOT NULL AND email <> ''",
                             (LEVEL_OF_DIFFICULTY[d],)).fetchall()
        sent, missed = send_level_emails(players, week, d)
        if players and sent == 0:
            # nothing went out: release the claim so the hourly task tries the whole level again
            db.execute("DELETE FROM level_announcements WHERE week = ? AND difficulty = ?", (week, d))
        else:
            db.execute("UPDATE level_announcements SET sent = ?, failed = ? WHERE week = ? AND difficulty = ?",
                       (sent, len(missed), week, d))
            db.executemany("INSERT OR IGNORE INTO level_email_retries (week, difficulty, user_id) VALUES (?, ?, ?)",
                           [(week, d, u["id"]) for u in missed])
        db.commit()
        failed = len(missed)
        log(f"Week {week} {d} is up: emailed {sent} player(s), {failed} failed")
        done.append({"week": week, "difficulty": d, "sent": sent, "failed": failed})
    if only is None:                              # hourly: retry earlier misses (not ones from this run)
        done += retry_level_emails(db, week, skip={x["difficulty"] for x in done})
    return done


# The mail provider takes at most 10 emails a second; stay well under it.
EMAIL_GAP = 0.25          # seconds between emails
EMAIL_TRIES = 3           # a refused email is tried again after a pause
MAX_RETRY_RUNS = 5        # hourly runs before a missed player is given up on


def send_level_emails(players, week, difficulty):
    """Send each player the email over one connection, slowly. Returns (number sent, players missed)."""
    sent, missed, handled = 0, [], 0
    try:
        with app.app_context():
            with mail.connect() as conn:
                for u in players:
                    if handled:
                        time.sleep(EMAIL_GAP)
                    for attempt in range(1, EMAIL_TRIES + 1):
                        try:
                            conn.send(level_email(u, week, difficulty))
                            sent += 1
                            break
                        except Exception as e:
                            if attempt == EMAIL_TRIES:
                                missed.append(u)
                                log(f"Week {week} {difficulty} email to {u['email']} failed: {e!r}")
                            else:
                                time.sleep(2 * attempt)
                    handled += 1
    except Exception as e:                        # couldn't reach (or lost) the mail server
        log(f"Week {week} {difficulty} emails: lost the mail server: {e!r}")
        missed += list(players[handled:])
    return sent, missed


def retry_level_emails(db, week, skip=()):
    """Hourly: try again the players of this week whose email didn't go through."""
    db.execute("DELETE FROM level_email_retries WHERE week <> ? OR tries > ?", (week, MAX_RETRY_RUNS))
    db.commit()
    done = []
    for d in DIFFICULTIES:
        if d in skip:
            continue
        players = db.execute("SELECT u.id, u.username, u.email FROM level_email_retries r JOIN users u ON u.id = r.user_id "
                             "WHERE r.week = ? AND r.difficulty = ? AND u.email_verified = 1 AND u.level_emails = 1 "
                             "AND u.email IS NOT NULL AND u.email <> ''", (week, d)).fetchall()
        if not players:
            continue
        sent, missed = send_level_emails(players, week, d)
        missed_ids = {u["id"] for u in missed}
        for u in players:
            if u["id"] in missed_ids:
                db.execute("UPDATE level_email_retries SET tries = tries + 1 WHERE week = ? AND difficulty = ? AND user_id = ?",
                           (week, d, u["id"]))
            else:
                db.execute("DELETE FROM level_email_retries WHERE week = ? AND difficulty = ? AND user_id = ?",
                           (week, d, u["id"]))
        db.execute("UPDATE level_announcements SET sent = sent + ?, failed = ? WHERE week = ? AND difficulty = ?",
                   (sent, len(missed), week, d))
        db.commit()
        log(f"Week {week} {d}: retried {len(players)} missed email(s), {sent} sent, {len(missed)} still failing")
        done.append({"week": week, "difficulty": d, "sent": sent, "failed": len(missed), "retry": True})
    return done


init_db()


# ─────────────────────────────
# 🌐 Routes
# ─────────────────────────────
@app.context_processor
def nav_context():
    """Values the shared top bar (templates/base.html) needs on every page."""
    return {
        "nav_username": session.get("username"),
        "nav_is_admin": is_admin(),
        "nav_year": datetime.now(CST).year,
    }


@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/game")
def game():
    if "user_id" not in session:
        return redirect(url_for("login_page"))
    return render_template("index.html")


# ─────────────────────────────
# 🎮 Game (questions and answers stay on the server)
# ─────────────────────────────
# Flow: /game/start → repeat [/game/next → (/game/buzz → /game/answer) or /game/skip]
# until /game/next says done. The correct answer is only sent back once a question
# is over, and the server works out the score itself.

def now():
    return time.time()


def utc_now_text():
    """UTC time in SQLite's CURRENT_TIMESTAMP format, so the two can be compared."""
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def points_for(question, buzz_index):
    if question["tb"]:
        return TIEBREAKER_POINTS
    return MAIN_POINTS + bonus_for(buzz_index or 0, word_count(question["q"]))


def bonus_for(buzz_index, word_count):
    if not word_count:
        return 0
    pct = buzz_index / word_count * 100
    if pct <= 25:
        return 5
    if pct <= 50:
        return 3
    if pct <= 75:
        return 1
    return 0


def load_game(db, game_id):
    if "user_id" not in session:
        return None, (jsonify({"status": "error", "message": "Not logged in"}), 401)
    game = db.execute("SELECT * FROM games WHERE id = ? AND user_id = ?",
                      (game_id, session["user_id"])).fetchone()
    if not game:
        return None, (jsonify({"status": "error", "message": "Game not found"}), 404)
    if game["finished"]:
        return None, (jsonify({"status": "error", "message": "This game is already over"}), 409)
    return game, None


def save_game(db, game_id, **fields):
    cols = ", ".join(f"{k} = ?" for k in fields)
    db.execute(f"UPDATE games SET {cols} WHERE id = ?", (*fields.values(), game_id))
    db.commit()


def resolve_current(db, game, answer=None, correct=False, points=0.0):
    """Close the current question and record the result."""
    results = json.loads(game["results"])
    while len(results) <= game["pos"]:
        results.append(None)
    results[game["pos"]] = {
        "answer": answer if answer else "Unanswered",
        "correct": correct,
        "points": points,
        "buzz_index": game["buzz_index"] if game["phase"] == "buzzed" else None,
    }
    score = round(game["score"] + points, 1)
    save_game(db, game["id"], phase="done", results=json.dumps(results), score=score)
    return score


def current_question(game):
    return json.loads(game["questions"])[game["pos"]]


def question_over_response(game_row_after, question, extra=None):
    body = {"status": "success", "correct_answer": display_answer(question["a"]), "score": game_row_after["score"]}
    body.update(extra or {})
    return jsonify(body)


def game_state(game):
    questions = json.loads(game["questions"])
    return {
        "status": "success",
        "game_id": game["id"],
        "difficulty": game["difficulty"],
        "category": game["category"],
        "week": game["week"],
        "main_count": game["main_count"],
        "tiebreaker_count": len(questions) - game["main_count"],
        "answered": game["pos"] + 1,
        "score": game["score"],
    }


@app.route("/game/start", methods=["POST"])
def game_start():
    if "user_id" not in session:
        return jsonify({"status": "error", "message": "Not logged in"}), 401
    data = json_body()
    difficulty = str(data.get("difficulty") or "").lower()
    category = str(data.get("category") or "").lower() or None
    level = session.get("level")
    if difficulty not in DIFFICULTIES:
        return jsonify({"status": "error", "message": "Invalid difficulty"}), 400
    if category is not None and category not in CATEGORIES_BY_DIFFICULTY[difficulty]:
        return jsonify({"status": "error", "message": "That category isn't offered at this level"}), 400

    user_id, week = session["user_id"], get_current_week()
    db = get_db_connection()
    try:
        info = round_status(db, user_id, week, level, difficulty)
        entry = info["full"] if category is None else next(c for c in info["categories"] if c["category"] == category)
        st = entry["status"]
        if st == "not_allowed":
            return jsonify({"status": "error", "message": "Your level can't play that difficulty"}), 403
        if st == "played":
            return jsonify({"status": "error", "message": "You've already played this round this week"}), 409
        if st == "locked":
            msg = ("You've played category rounds at this level this week, so the full round is closed."
                   if category is None else
                   "You've played the full round at this level this week, so category rounds are closed.")
            return jsonify({"status": "error", "message": msg}), 409

        if st == "in_progress":
            # Resuming (e.g. after a page refresh): the question that was showing counts as missed.
            game = db.execute("SELECT * FROM games WHERE user_id = ? AND week = ? AND difficulty = ? AND category IS ? "
                              "AND finished = 0 ORDER BY id DESC LIMIT 1",
                              (user_id, week, difficulty, category)).fetchone()
            if game["phase"] in ("reading", "buzzed"):
                resolve_current(db, game)
                game = db.execute("SELECT * FROM games WHERE id = ?", (game["id"],)).fetchone()
            return jsonify(game_state(game))

        if st == "no_questions":
            return jsonify({"status": "error", "message": "No questions for this round this week yet"}), 404

        if category is None:
            rows = db.execute("SELECT question, answer, series, category, strict FROM questions WHERE week = ? AND LOWER(difficulty) = ? "
                              "AND series IN ('main', 'tiebreaker')", (week, difficulty)).fetchall()
        else:
            rows = db.execute("SELECT question, answer, 'main' AS series, category, strict FROM questions WHERE week = ? "
                              "AND LOWER(difficulty) = ? AND category = ?",
                              (week, difficulty, category)).fetchall()
        main = [{"q": r["question"], "a": r["answer"], "tb": False, "s": is_strict(r["category"], r["strict"]),
                 "c": r["category"]} for r in rows if r["series"] == "main"]
        tbs = [{"q": r["question"], "a": r["answer"], "tb": True, "s": is_strict(r["category"], r["strict"]),
                "c": r["category"]} for r in rows if r["series"] == "tiebreaker"]
        random.shuffle(main)
        random.shuffle(tbs)
        # A round is always its set size; if extra questions were loaded by mistake, play a random set.
        main = main[:FULL_MAIN if category is None else CATEGORY_SIZE]
        tbs = tbs[:FULL_TIEBREAKERS]
        cur = db.execute(
            "INSERT INTO games (user_id, username, week, difficulty, category, questions, main_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, session.get("username"), week, difficulty, category, json.dumps(main + tbs), len(main)))
        db.commit()
        game = db.execute("SELECT * FROM games WHERE id = ?", (cur.lastrowid,)).fetchone()
        return jsonify(game_state(game))
    finally:
        db.close()


@app.route("/game/next", methods=["POST"])
def game_next():
    db = get_db_connection()
    try:
        game, err = load_game(db, json_body().get("game_id"))
        if err:
            return err
        if game["phase"] in ("reading", "buzzed"):
            resolve_current(db, game)
            game = db.execute("SELECT * FROM games WHERE id = ?", (game["id"],)).fetchone()

        questions = json.loads(game["questions"])
        pos = game["pos"] + 1
        if pos >= len(questions):
            # Game over: record the score once.
            cur = db.execute("UPDATE games SET finished = 1 WHERE id = ? AND finished = 0", (game["id"],))
            if cur.rowcount:
                db.execute("INSERT INTO scores (user_id, username, score, difficulty, week, category) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (game["user_id"], game["username"], game["score"], game["difficulty"], game["week"],
                            game["category"]))
            db.commit()
            results = json.loads(game["results"])
            summary = []
            for i, q in enumerate(questions):
                r = results[i] if i < len(results) and results[i] else {"answer": "Unanswered", "correct": False,
                                                                        "points": 0, "buzz_index": None}
                summary.append({"question": q["q"], "correct_answer": display_answer(q["a"]), "tiebreaker": q["tb"],
                                "index": i, "reportable": reportable(r), **r})
            return jsonify({"status": "success", "done": True, "score": game["score"], "results": summary})

        save_game(db, game["id"], pos=pos, phase="reading", served_at=now(), buzz_at=None, buzz_index=None)
        q = questions[pos]
        in_set = pos - game["main_count"] if q["tb"] else pos
        set_size = len(questions) - game["main_count"] if q["tb"] else game["main_count"]
        return jsonify({"status": "success", "done": False, "tiebreaker": q["tb"],
                        "number": in_set + 1, "of": set_size, "text": q["q"], "score": game["score"]})
    finally:
        db.close()


@app.route("/game/buzz", methods=["POST"])
def game_buzz():
    data = json_body()
    db = get_db_connection()
    try:
        game, err = load_game(db, data.get("game_id"))
        if err:
            return err
        if game["phase"] != "reading":
            return jsonify({"status": "error", "message": "Not accepting buzzes right now"}), 409
        q = current_question(game)
        words = word_count(q["q"])
        elapsed = now() - game["served_at"]
        if elapsed > words * WORD_INTERVAL + BUZZ_WINDOW + GRACE:
            resolve_current(db, game)
            game = db.execute("SELECT * FROM games WHERE id = ?", (game["id"],)).fetchone()
            return question_over_response(game, q, {"late": True})

        server_estimate = max(0, math.floor(elapsed / WORD_INTERVAL) - 1)
        try:
            claimed = int(data.get("buzz_index"))
        except (TypeError, ValueError):
            claimed = server_estimate
        buzz_index = min(words - 1, max(claimed, server_estimate - BUZZ_SLACK_WORDS, 0))
        save_game(db, game["id"], phase="buzzed", buzz_at=now(), buzz_index=buzz_index)
        return jsonify({"status": "success", "buzz_index": buzz_index})
    finally:
        db.close()


@app.route("/game/answer", methods=["POST"])
def game_answer():
    data = json_body()
    db = get_db_connection()
    try:
        game, err = load_game(db, data.get("game_id"))
        if err:
            return err
        if game["phase"] != "buzzed":
            return jsonify({"status": "error", "message": "Buzz first"}), 409
        q = current_question(game)
        answer = str(data.get("answer") or "")[:200]
        prompted = game["prompt_pos"] == game["pos"]
        deadline = game["prompt_until"] if prompted else game["buzz_at"] + ANSWER_WINDOW
        if now() > deadline + GRACE:
            score = resolve_current(db, game, answer=game["prompt_answer"] if prompted else None)
            return jsonify({"status": "success", "late": True, "correct": False, "points": 0,
                            "score": score, "correct_answer": display_answer(q["a"])})

        strict = q.get("s", False)
        if not prompted:
            shown = prompt_for(answer, q["a"], strict)
            if shown:          # one more try; a right answer then keeps the bonus from the buzz
                save_game(db, game["id"], prompt_pos=game["pos"], prompt_until=now() + PROMPT_WINDOW, prompt_answer=answer)
                return jsonify({"status": "success", "prompt": shown, "seconds": PROMPT_WINDOW})

        correct = is_correct(answer, q["a"], strict=strict)
        points = 0.0
        if correct:
            points = points_for(q, game["buzz_index"])
        score = resolve_current(db, game, answer=answer, correct=correct, points=points)
        return jsonify({"status": "success", "correct": correct, "points": points,
                        "score": score, "correct_answer": display_answer(q["a"])})
    finally:
        db.close()


@app.route("/game/skip", methods=["POST"])
def game_skip():
    """Called when the buzz or answer timer runs out."""
    db = get_db_connection()
    try:
        game, err = load_game(db, json_body().get("game_id"))
        if err:
            return err
        if game["pos"] < 0:
            return jsonify({"status": "error", "message": "No question yet"}), 409
        if game["phase"] in ("reading", "buzzed"):
            # ran out of time after a prompt: the first answer is what's recorded
            resolve_current(db, game, answer=game["prompt_answer"] if game["prompt_pos"] == game["pos"] else None)
            game = db.execute("SELECT * FROM games WHERE id = ?", (game["id"],)).fetchone()
        return question_over_response(game, current_question(game))
    finally:
        db.close()

def reportable(result):
    """A ruling can be reported if the player typed an answer and it was marked wrong."""
    return bool(result) and not result.get("correct") and result.get("answer") not in (None, "", "Unanswered")


@app.route("/game/report", methods=["POST"])
@limiter.limit("20 per hour")
def game_report():
    """Report a ruling the player thinks was wrong. Only finished games, only answers marked wrong."""
    if "user_id" not in session:
        return jsonify({"status": "error", "message": "Not logged in"}), 401
    data = json_body()
    try:
        game_id, index = int(data.get("game_id")), int(data.get("index"))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Invalid report"}), 400
    note = str(data.get("note") or "").strip()[:300]
    db = get_db_connection()
    try:
        game = db.execute("SELECT * FROM games WHERE id = ? AND user_id = ? AND finished = 1",
                          (game_id, session["user_id"])).fetchone()
        if not game:
            return jsonify({"status": "error", "message": "Game not found"}), 404
        results = json.loads(game["results"])
        if not (0 <= index < len(results)) or not reportable(results[index]):
            return jsonify({"status": "error", "message": "Only answers marked wrong can be reported"}), 400
        try:
            db.execute("INSERT INTO reports (game_id, question_index, user_id, username, note) VALUES (?, ?, ?, ?, ?)",
                       (game_id, index, session["user_id"], session.get("username"), note))
            db.commit()
        except sqlite3.IntegrityError:
            return jsonify({"status": "error", "message": "You've already reported this one"}), 409
        log(f"{session.get('username')} reported a ruling (game {game_id}, question {index + 1})")
        return jsonify({"status": "success"})
    finally:
        db.close()


# At these levels every category question is in the full round, so a full round also counts as a
# score in each category: what the player made on that category's questions, with tiebreakers
# scored as in a category round (10 plus the speed bonus) rather than 0.1.
FULL_ROUND_FEEDS_CATEGORIES = ("novice", "intermediate")


def full_round_category_scores(db, week, difficulty, category):
    """{username: points on `category` questions} from this week's finished full rounds at this level."""
    games = db.execute("SELECT username, questions, results FROM games WHERE week = ? AND LOWER(difficulty) = ? "
                       "AND category IS NULL AND finished = 1", (week, difficulty)).fetchall()
    if not games:
        return {}
    # Games dealt before questions carried their category: look it up by the question's wording.
    saved = {r["question"]: r["category"] for r in db.execute(
        "SELECT question, category FROM questions WHERE week = ? AND LOWER(difficulty) = ?", (week, difficulty))}
    out = {}
    for g in games:
        questions, results = json.loads(g["questions"]), json.loads(g["results"])
        points = 0.0
        for q, res in zip(questions, results):
            if (q["c"] if "c" in q else saved.get(q["q"])) != category or not res:
                continue
            if q.get("tb"):
                # a tiebreaker counts what it's worth in a category round, where it plays as a normal question
                points += points_for(dict(q, tb=False), res.get("buzz_index")) if res.get("correct") else 0
            else:
                points += res.get("points") or 0
        out[g["username"]] = max(out.get(g["username"], 0), round(points, 1))
    return out


@app.route("/leaderboard", methods=["GET"])
def leaderboard():
    current = get_current_week()
    week = request.args.get("week", type=int) or current
    week = min(max(week, 1), current)
    category = (request.args.get("category") or "").lower()
    category = category if category in CATEGORIES else None   # anything else means the full round
    db = get_db_connection()
    scores_by_difficulty = {}

    for diff in DIFFICULTIES:
        if category is not None and category not in CATEGORIES_BY_DIFFICULTY[diff]:
            scores_by_difficulty[diff] = None   # this category isn't offered at this level
            continue
        scores = db.execute("""
            SELECT username, ROUND(MAX(score), 1) as score
            FROM scores
            WHERE LOWER(difficulty) = ? AND week = ? AND category IS ?
            GROUP BY username
        """, (diff, week, category)).fetchall()
        best = {r["username"]: r["score"] for r in scores}
        if category is not None and diff in FULL_ROUND_FEEDS_CATEGORIES:
            for name, pts in full_round_category_scores(db, week, diff, category).items():
                best[name] = max(best.get(name, pts), pts)
        ranked = sorted(best.items(), key=lambda kv: -kv[1])[:10]
        scores_by_difficulty[diff] = [{"username": n, "score": sc} for n, sc in ranked]

    db.close()
    return jsonify({"week": week, "category": category, "scores": scores_by_difficulty})


@app.route("/leaderboard_weeks", methods=["GET"])
def leaderboard_weeks():
    """Current week plus every week that has at least one score, newest first."""
    current = get_current_week()
    db = get_db_connection()
    rows = db.execute("SELECT DISTINCT week FROM scores").fetchall()
    db.close()
    weeks = set()
    for r in rows:
        try:
            w = int(r["week"])
        except (TypeError, ValueError):
            continue
        if 1 <= w <= current:
            weeks.add(w)
    weeks.add(current)
    return jsonify({"current_week": current, "weeks": sorted(weeks, reverse=True)})


@app.route("/leaderboard_page")
def leaderboard_page():
    return render_template("leaderboard.html")


@app.route("/register_page", methods=["GET"])
def register_page():
    return render_template("register.html")


@app.route("/register", methods=["POST"])
@csrf.exempt
@limiter.limit("10 per minute")
def register():
    data = json_body()
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")
    level = data.get("level")
    email = str(data.get("email") or "").strip().lower()

    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(email) > 100:
        return jsonify({"status": "error", "message": "Invalid email address"}), 400
    if not is_valid_username(username):
        return jsonify({"status": "error", "message": "Username must be 3–28 letters, numbers or underscores"}), 400
    if len(password) < MIN_PASSWORD_LENGTH:
        return jsonify({"status": "error", "message": f"Password must be at least {MIN_PASSWORD_LENGTH} characters"}), 400
    if level not in LEVELS:
        return jsonify({"status": "error", "message": "Please choose a level"}), 400
    if contains_bad_word(username):
        return jsonify({"status": "error", "message": "Inappropriate username"}), 400

    db = get_db_connection()
    try:
        if db.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone():
            return jsonify({"status": "error", "message": "Username already exists"}), 400
        if db.execute("SELECT 1 FROM users WHERE LOWER(email) = ?", (email,)).fetchone():
            return jsonify({"status": "error", "message": "Email already in use"}), 400

        cur = db.execute(
            "INSERT INTO users (username, password_hash, level, email, created_at) VALUES (?, ?, ?, ?, ?)",
            (username, generate_password_hash(password), level, email, utc_now_text())
        )
        db.commit()

        if not send_confirmation_email(username, email):
            # Keep the account: it shows on the admin page flagged "email failed", where it can be
            # confirmed or the email resent, and logging in later sends a fresh link.
            return jsonify({"status": "success", "email_sent": False,
                            "message": "Your account is created, but we couldn't send the confirmation email "
                                       "just now. The site admin has been alerted. You can also log in later "
                                       "to get a new link."})

        return jsonify({"status": "success", "email_sent": True})
    except Exception as e:
        log(f"Registration failed: {e}")
        return jsonify({"status": "error", "message": "Registration failed. Please try again."}), 500
    finally:
        db.close()


@app.route("/confirm_email/<token>")
def confirm_email(token):
    try:
        email = serializer.loads(token, salt='email-confirm', max_age=86400)
    except (BadSignature, SignatureExpired):
        return ("This confirmation link has expired or is invalid. "
                "Log in with your username and password to get a new one."), 400
    db = get_db_connection()
    db.execute("UPDATE users SET email_verified = 1 WHERE LOWER(email) = ?", (email.lower(),))
    db.commit()
    db.close()
    return redirect(url_for('login_page', confirmed=1))


@app.route("/login")
def login_page():
    if "user_id" in session:
        return redirect(url_for("game"))
    return render_template("login.html")


@app.route("/login", methods=["POST"])
@csrf.exempt
@limiter.limit("5 per minute")
def login():
    data = json_body()
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")

    db = get_db_connection()
    user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    db.close()

    # Check the password first so nobody can probe which usernames exist.
    if not user or not user["password_hash"] or not check_password_hash(user["password_hash"], password):
        return jsonify({"status": "error", "message": "Invalid credentials"}), 401

    if not user["email_verified"]:
        sent = bool(user["email"]) and send_confirmation_email(user["username"], user["email"])
        msg = ("Please confirm your email first. We've sent you a new confirmation link."
               if sent else "Please confirm your email first.")
        return jsonify({"status": "error", "message": msg}), 403

    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["level"] = user["level"]
    return jsonify({"status": "success"})


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/request_reset", methods=["POST"])
@csrf.exempt
@limiter.limit("5 per minute")
def request_reset():
    email = str(json_body().get("email") or "").strip().lower()
    generic = {"status": "success",
               "message": "If an account uses that email, a reset link is on its way."}
    if not email:
        return jsonify({"status": "error", "message": "Please enter your email."}), 400

    db = get_db_connection()
    user = db.execute("SELECT username FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
    db.close()

    if user:
        token = serializer.dumps(email, salt='password-reset')
        reset_url = url_for('reset_page', token=token, _external=True)
        if not send_email("Reset your Buzzer Race password", email,
                          f"Salve {user['username']},\n\n"
                          f"Reset your password here (the link works for 1 hour):\n"
                          f"{reset_url}\n\n"
                          f"If you didn't ask to reset your password, you can ignore this email.\n\n"
                          f"TBR"):
            return jsonify({"status": "error",
                            "message": "We couldn't send the email. Please try again later."}), 502

    return jsonify(generic)


@app.route("/reset_page/<token>")
def reset_page(token):
    return render_template("reset.html")


@app.route("/reset_password/<token>", methods=["POST"])
@csrf.exempt
@limiter.limit("5 per minute")
def reset_password(token):
    try:
        email = serializer.loads(token, salt='password-reset', max_age=3600)
    except (BadSignature, SignatureExpired):
        return jsonify({"status": "error", "message": "Reset link invalid or expired"}), 400

    password = str(json_body().get("password") or "")
    if len(password) < MIN_PASSWORD_LENGTH:
        return jsonify({"status": "error",
                        "message": f"Password must be at least {MIN_PASSWORD_LENGTH} characters"}), 400

    db = get_db_connection()
    db.execute("UPDATE users SET password_hash = ? WHERE LOWER(email) = ?",
               (generate_password_hash(password), email.lower()))
    db.commit()
    db.close()

    return jsonify({"status": "success", "message": "Password reset successful. You can log in now."})


@app.route("/session_user", methods=["GET"])
def session_user():
    if "user_id" in session:
        return jsonify({
            "user_id": session["user_id"],
            "username": session["username"],
            "level": session.get("level")
        })
    return jsonify({"user_id": None, "username": None, "level": None}), 200


@app.route("/round_status", methods=["GET"])
def round_status_route():
    """Every round this player could play this week, and whether it's open."""
    if "user_id" not in session:
        return jsonify({"status": "error", "message": "Not logged in"}), 401
    week = get_current_week()
    db = get_db_connection()
    levels = [round_status(db, session["user_id"], week, session.get("level"), d) for d in DIFFICULTIES]
    db.close()
    return jsonify({"status": "success", "week": week, "levels": levels})


@app.route("/current_week", methods=["GET"])
def current_week():
    week = get_current_week()
    db = get_db_connection()
    available = available_difficulties(db, week)
    db.close()
    return jsonify({"week": week, "available": available})


# ─────────────────────────────
# 🛠️ Add questions (admin only)
# ─────────────────────────────
def admin_only():
    if "user_id" not in session:
        return jsonify({"status": "error", "message": "Not logged in"}), 401
    if not is_admin():
        abort(404)
    return None


def week_counts(db):
    """{(week, difficulty): {"main", "tiebreaker", "categories": {category: n}}} as in questions_io.summarize."""
    rows = db.execute("SELECT week, LOWER(difficulty) AS d, series, category, COUNT(*) AS n FROM questions "
                      "GROUP BY week, LOWER(difficulty), series, category").fetchall()
    counts = {}
    for r in rows:
        try:
            w = int(r["week"])
        except (TypeError, ValueError):
            continue
        c = counts.setdefault((w, r["d"]), empty_counts())
        c["total"] += r["n"]
        if r["series"] in ("main", "tiebreaker"):
            c[r["series"]] += r["n"]
        if r["category"]:
            c["categories"][r["category"]] = c["categories"].get(r["category"], 0) + r["n"]
    return counts


@app.route("/admin/questions")
def admin_questions_page():
    if "user_id" not in session:
        return redirect(url_for("login_page"))
    if not is_admin():
        abort(404)
    return render_template("admin.html")


@app.route("/admin/questions/overview")
def admin_overview():
    err = admin_only()
    if err:
        return err
    current = get_current_week()
    db = get_db_connection()
    counts = week_counts(db)
    db.close()
    weeks = sorted({w for w, _ in counts} | {current, current + 1}, reverse=True)
    return jsonify({
        "current_week": current,
        "weeks": [{
            "week": w,
            "starts": week_start(w).strftime("%a %d %b %Y"),
            "levels": {d: level_status(counts.get((w, d), empty_counts()), d) for d in DIFFICULTIES},
        } for w in weeks],
    })


def level_status(counts, difficulty):
    """Counts plus what's still missing ("short": [] means ready)."""
    return dict(counts, short=shortfalls(counts, difficulty))


def _parse_request():
    data = json_body()
    try:
        week = int(data.get("week"))
    except (TypeError, ValueError):
        week = None
    rows, problems = parse_questions(str(data.get("text") or ""), default_week=week)
    return data, rows, problems


@app.route("/admin/questions/preview", methods=["POST"])
def admin_preview():
    err = admin_only()
    if err:
        return err
    data, rows, problems = _parse_request()
    db = get_db_connection()
    existing = week_counts(db)
    db.close()
    replace = bool(data.get("replace"))
    groups = []
    for (w, d), c in sorted(summarize(rows).items()):
        before = existing.get((w, d), empty_counts())
        groups.append({
            "week": w, "difficulty": d, "starts": week_start(w).strftime("%a %d %b %Y"),
            "main": c["main"], "tiebreaker": c["tiebreaker"], "categories": c["categories"], "total": c["total"],
            "already_loaded": before,
            "after_save": level_status(combine(before, c, replace), d),
        })
    return jsonify({"status": "success", "rows": rows, "problems": problems, "groups": groups,
                    "long": length_warnings(rows)})


@app.route("/admin/questions/save", methods=["POST"])
def admin_save():
    err = admin_only()
    if err:
        return err
    data, rows, problems = _parse_request()
    if problems:
        return jsonify({"status": "error", "message": "Fix the problems listed first.", "problems": problems}), 400
    if not rows:
        return jsonify({"status": "error", "message": "No questions to save."}), 400
    db = get_db_connection()
    try:
        save_questions(db, rows, replace=bool(data.get("replace")))
        counts = week_counts(db)
        # Finishing a level of the current week emails its players right away.
        try:
            announced = announce_ready_levels(db, only={d for (_, d) in summarize(rows)})
        except Exception as e:                       # never let email trouble undo a save
            log(f"Level emails after save failed: {e!r}")
            announced = []
    finally:
        db.close()
    log(f"Admin {session.get('username')} saved {len(rows)} questions")
    levels = [dict(level_status(counts.get((w, d), empty_counts()), d), week=w, difficulty=d)
              for (w, d) in sorted(summarize(rows))]
    return jsonify({"status": "success", "saved": len(rows), "levels": levels, "announced": announced})


@app.route("/admin/questions/list")
def admin_list():
    err = admin_only()
    if err:
        return err
    week = request.args.get("week", type=int)
    difficulty = (request.args.get("difficulty") or "").lower()
    db = get_db_connection()
    rows = db.execute("SELECT rowid AS id, question, answer, series, category, strict FROM questions WHERE week = ? AND LOWER(difficulty) = ? "
                      "ORDER BY CASE series WHEN 'main' THEN 0 WHEN 'tiebreaker' THEN 1 ELSE 2 END, category, rowid",
                      (week, difficulty)).fetchall()
    db.close()
    return jsonify({"status": "success", "questions": [{**dict(r), "strict": is_strict(r["category"], r["strict"])}
                                                       for r in rows]})


@app.route("/admin/questions/delete", methods=["POST"])
def admin_delete():
    err = admin_only()
    if err:
        return err
    data = json_body()
    try:
        week = int(data.get("week"))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Invalid week"}), 400
    difficulty = str(data.get("difficulty") or "").lower()
    if difficulty not in DIFFICULTIES:
        return jsonify({"status": "error", "message": "Invalid level"}), 400
    db = get_db_connection()
    cur = db.execute("DELETE FROM questions WHERE week = ? AND LOWER(difficulty) = ?", (week, difficulty))
    db.commit()
    db.close()
    log(f"Admin {session.get('username')} deleted week {week} {difficulty} ({cur.rowcount} questions)")
    return jsonify({"status": "success", "deleted": cur.rowcount})


@app.route("/admin/questions/update", methods=["POST"])
def admin_update_question():
    """Change one saved question: its text, answer, level, type, category or week.
    Games already started keep the copy they were dealt, so this only affects games started later."""
    err = admin_only()
    if err:
        return err
    data = json_body()
    try:
        qid = int(data.get("id"))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Unknown question"}), 400
    row, problem = check_row({k: data.get(k) for k in ("question", "answer", "difficulty", "series", "category", "week", "strict")},
                             "This question")
    if problem:
        return jsonify({"status": "error", "message": problem}), 400
    db = get_db_connection()
    try:
        old = db.execute("SELECT week, LOWER(difficulty) AS difficulty FROM questions WHERE rowid = ?", (qid,)).fetchone()
        if not old:
            return jsonify({"status": "error", "message": "That question isn't saved any more. Reload the page."}), 404
        db.execute("UPDATE questions SET question = ?, answer = ?, difficulty = ?, week = ?, series = ?, category = ?, "
                   "strict = ? WHERE rowid = ?", (row["question"], row["answer"], row["difficulty"], row["week"],
                                                  row["series"], row["category"], row["strict"], qid))
        db.commit()
        counts = week_counts(db)
        try:                         # moving a question in can finish a level of this week
            announced = announce_ready_levels(db, only={row["difficulty"]})
        except Exception as e:
            log(f"Level emails after an edit failed: {e!r}")
            announced = []
    finally:
        db.close()
    log(f"Admin {session.get('username')} edited question {qid} (week {old['week']} {old['difficulty']} -> "
        f"week {row['week']} {row['difficulty']} {row['series']} {row['category'] or ''})")
    places = {(int(old["week"]), old["difficulty"]), (row["week"], row["difficulty"])}
    levels = [dict(level_status(counts.get(p, empty_counts()), p[1]), week=p[0], difficulty=p[1]) for p in sorted(places)]
    return jsonify({"status": "success", "question": dict(row, id=qid), "levels": levels, "announced": announced})


@app.route("/admin/questions/delete_one", methods=["POST"])
def admin_delete_question():
    err = admin_only()
    if err:
        return err
    try:
        qid = int(json_body().get("id"))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Unknown question"}), 400
    db = get_db_connection()
    try:
        cur = db.execute("DELETE FROM questions WHERE rowid = ?", (qid,))
        db.commit()
    finally:
        db.close()
    if not cur.rowcount:
        return jsonify({"status": "error", "message": "That question isn't saved any more. Reload the page."}), 404
    log(f"Admin {session.get('username')} deleted question {qid}")
    return jsonify({"status": "success"})


# ─────────────────────────────
# ✉️ Unsubscribing from the weekly emails (link in every email; no login needed)
# ─────────────────────────────
def _user_from_unsub_token(token):
    try:
        user_id = serializer.loads(token, salt="level-emails")
    except (BadSignature, SignatureExpired):
        return None
    db = get_db_connection()
    try:
        return db.execute("SELECT id, username, level, level_emails FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        db.close()


@app.route("/emails/unsubscribe/<token>", methods=["GET", "POST"])
@csrf.exempt          # the signed token is the proof; mail apps' one-click unsubscribe posts here without a form
@limiter.limit("30 per minute")
def emails_unsubscribe(token):
    """GET asks first (school email filters open links on their own); POST does it.
    action=resubscribe turns the emails back on."""
    user = _user_from_unsub_token(token)
    if user is None:
        return render_template("unsubscribe.html", state="bad", page="unsubscribe"), 404
    if request.method == "POST":
        on = 1 if request.form.get("action") == "resubscribe" else 0
        db = get_db_connection()
        try:
            db.execute("UPDATE users SET level_emails = ? WHERE id = ?", (on, user["id"]))
            db.commit()
        finally:
            db.close()
        log(f"{user['username']} {'re' if on else 'un'}subscribed from level emails")
        state = "on" if on else "off"
    else:
        state = "ask" if user["level_emails"] else "off"
    return render_template("unsubscribe.html", state=state, user=user, token=token, page="unsubscribe")


# ─────────────────────────────
# 🛠️ Reported rulings and unconfirmed accounts (admin only)
# ─────────────────────────────
def open_reports(db):
    rows = db.execute("SELECT r.*, g.questions, g.results, g.difficulty, g.category, g.week FROM reports r "
                      "JOIN games g ON g.id = r.game_id WHERE r.status = 'open' ORDER BY r.created_at").fetchall()
    out = []
    for r in rows:
        q = json.loads(r["questions"])[r["question_index"]]
        res = json.loads(r["results"])[r["question_index"]]
        out.append({"id": r["id"], "username": r["username"], "note": r["note"], "created_at": r["created_at"],
                    "week": r["week"], "difficulty": r["difficulty"], "category": r["category"],
                    "question": q["q"], "correct_answer": q["a"], "given_answer": res["answer"]})
    return out


def unconfirmed_accounts(db):
    rows = db.execute("SELECT id, username, email, level, created_at, email_error FROM users WHERE email_verified = 0 "
                      "ORDER BY email_error IS NULL, created_at IS NULL, created_at DESC").fetchall()
    return [dict(r) for r in rows]


@app.route("/admin/attention")
def admin_attention():
    err = admin_only()
    if err:
        return err
    db = get_db_connection()
    try:
        return jsonify({"status": "success", "reports": open_reports(db), "unconfirmed": unconfirmed_accounts(db)})
    finally:
        db.close()


@app.route("/admin/reports/resolve", methods=["POST"])
def admin_resolve_report():
    """Accept (the answer was right: give the points and fix the leaderboard) or reject a report."""
    err = admin_only()
    if err:
        return err
    data = json_body()
    accept = bool(data.get("accept"))
    db = get_db_connection()
    try:
        rep = db.execute("SELECT * FROM reports WHERE id = ? AND status = 'open'", (data.get("id"),)).fetchone()
        if not rep:
            return jsonify({"status": "error", "message": "That report was already handled"}), 404
        points = 0.0
        if accept:
            game = db.execute("SELECT * FROM games WHERE id = ?", (rep["game_id"],)).fetchone()
            results = json.loads(game["results"])
            q = json.loads(game["questions"])[rep["question_index"]]
            r = results[rep["question_index"]]
            points = points_for(q, r.get("buzz_index"))
            r.update(correct=True, points=points, accepted_on_report=True)
            score = round(game["score"] + points, 1)
            db.execute("UPDATE games SET results = ?, score = ? WHERE id = ?", (json.dumps(results), score, game["id"]))
            db.execute("UPDATE scores SET score = ? WHERE user_id = ? AND week = ? AND LOWER(difficulty) = ? "
                       "AND category IS ?", (score, game["user_id"], game["week"], game["difficulty"], game["category"]))
        db.execute("UPDATE reports SET status = ?, resolved_at = ? WHERE id = ?",
                   ("accepted" if accept else "rejected", utc_now_text(), rep["id"]))
        db.commit()
        log(f"Admin {session.get('username')} {'accepted' if accept else 'rejected'} report {rep['id']}")
        return jsonify({"status": "success", "points": points})
    finally:
        db.close()


@app.route("/admin/accounts/confirm", methods=["POST"])
def admin_confirm_account():
    err = admin_only()
    if err:
        return err
    db = get_db_connection()
    cur = db.execute("UPDATE users SET email_verified = 1 WHERE id = ? AND email_verified = 0", (json_body().get("id"),))
    db.commit()
    db.close()
    if not cur.rowcount:
        return jsonify({"status": "error", "message": "That account is already confirmed"}), 404
    log(f"Admin {session.get('username')} confirmed an account by hand")
    return jsonify({"status": "success"})


@app.route("/admin/accounts/resend", methods=["POST"])
@limiter.limit("30 per hour")
def admin_resend_confirmation():
    err = admin_only()
    if err:
        return err
    db = get_db_connection()
    user = db.execute("SELECT username, email FROM users WHERE id = ? AND email_verified = 0",
                      (json_body().get("id"),)).fetchone()
    db.close()
    if not user:
        return jsonify({"status": "error", "message": "That account is already confirmed"}), 404
    if not send_confirmation_email(user["username"], user["email"]):
        return jsonify({"status": "error", "message": "The email couldn't be sent. Try again later."}), 502
    return jsonify({"status": "success"})


@app.errorhandler(400)
def handle_bad_request(e):
    return jsonify({"status": "error", "message": getattr(e, "description", None) or "Bad request"}), 400


@app.errorhandler(429)
def handle_rate_limit(e):
    return jsonify({"status": "error", "message": "Too many attempts. Please wait a minute and try again."}), 429


# ─────────────────────────────
# 🎯 Practice rounds (admin only): practice/__init__.py
# ─────────────────────────────
from practice import init_practice  # noqa: E402
init_practice(app, is_admin, get_db_connection)


if __name__ == "__main__":
    print("✅ Flask app running. Listening on localhost...")
    app.run(debug=True)
