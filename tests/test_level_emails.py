"""'Your level's questions are up' emails: when they go out, who gets them, and unsubscribing.

Run: python -m pytest tests/test_level_emails.py
"""
import os
import re
import sqlite3
import sys
import tempfile
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def env():
    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "quiz.db")
    os.environ["QUIZ_DB_PATH"] = db
    os.environ["ADMIN_USER_IDS"] = "1"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE scores (user_id INTEGER, username TEXT, score INTEGER, difficulty TEXT, week TEXT);
    CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, password_hash TEXT, level TEXT, email TEXT,
      email_verified INTEGER DEFAULT 0, reset_token TEXT, reset_token_expiry TEXT);
    CREATE TABLE questions (question TEXT, answer TEXT, difficulty TEXT, week INTEGER, series TEXT);
    """)
    for name, level, verified in [("admin", "Advanced", 1), ("nova", "Novice", 1), ("nico", "Novice", 1), ("nate", "Novice", 0),
                                  ("ines", "Intermediate", 1), ("ada", "Advanced", 1)]:
        con.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?, 'x', ?, ?, ?)",
                    (name, level, f"{name}@example.com", verified))
    con.commit()
    sys.path.insert(0, ROOT)
    sys.modules.pop("appbackend", None)
    import appbackend as ab
    ab.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True, SESSION_COOKIE_SECURE=False, MAIL_SUPPRESS_SEND=True)
    ab.limiter.enabled = False
    ab.app.extensions["mail"].suppress = True       # record messages instead of sending them
    return ab, db


def fill_level(db, week, difficulty, complete=True):
    """A level's full round (10 main + 5 tiebreakers) whose questions also make up its category rounds."""
    import appbackend as ab
    cats = ab.CATEGORIES_BY_DIFFICULTY[difficulty]
    con = sqlite3.connect(db)
    con.execute("ALTER TABLE questions ADD COLUMN category TEXT") if "category" not in [r[1] for r in con.execute("PRAGMA table_info(questions)")] else None
    rows = []
    for cat in cats:
        for _ in range(5):
            k = len(rows)
            series = "main" if k < 10 else "tiebreaker" if k < 15 else "extra"
            rows.append((f"Q{k}", "A", difficulty, week, series, cat))
    if not complete:
        rows = rows[:-1]               # one question short
    if complete == "last":
        rows = rows[-1:]               # just the one that was missing
    con.executemany("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)", rows)
    con.commit()


def at(ab, week, hour, minute, day=0):
    """That week's Monday (+day) at hour:minute Eastern."""
    d = ab.week_start(week)
    return ab.ET.localize(datetime(d.year, d.month, d.day + 0, hour, minute)) + (ab.timedelta(days=day) if day else ab.timedelta())


def send(ab, now):
    from flask_mail import email_dispatched
    got = []
    email_dispatched.connect(lambda sender, message, **kw: got.append(message), weak=False)
    db = ab.get_db_connection()
    try:
        done = ab.announce_ready_levels(db, now=now)
    finally:
        db.close()
        email_dispatched.receivers.clear()
    return done, got


def test_sent_at_6_28_eastern_on_the_first_day_and_only_to_that_level(env):
    ab, db = env
    week = 120
    fill_level(db, week, "novice")
    fill_level(db, week, "intermediate", complete=False)      # one question short
    # Week starts Monday 00:00 Central (01:00 Eastern); nothing before 6:28 Eastern
    done, got = send(ab, at(ab, week, 6, 27))
    assert done == [] and got == []
    done, got = send(ab, at(ab, week, 6, 28))
    assert [(d["difficulty"], d["sent"]) for d in done] == [("novice", 2)]
    assert sorted(m.recipients[0] for m in got) == ["nico@example.com", "nova@example.com"], "verified Novices only"
    m = got[0]
    assert m.subject == f"Week {week} Novice Questions are Live!"
    assert re.search(r"This week's Novice questions are ready on The Buzzer Race \(week \d+, starting \w+day, \w+ \d+\)!\n", m.body)
    assert "This week's Novice questions are ready" in m.body and "/game" in m.body
    assert "Intermediate" not in m.body and "Advanced" not in m.body
    link = re.search(r"Unsubscribe here: (\S+)", m.body).group(1)
    assert m.extra_headers["List-Unsubscribe"] == f"<{link}>"
    assert m.extra_headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    # once per week and level: the next hourly run sends nothing more
    assert send(ab, at(ab, week, 7, 28)) == ([], [])
    # Intermediate finished on Wednesday afternoon goes out on the next run
    fill_level(db, week, "intermediate", complete="last")
    done, got = send(ab, at(ab, week, 15, 28, day=2))
    assert [(d["difficulty"], d["sent"]) for d in done] == [("intermediate", 1)]
    assert [m.recipients[0] for m in got] == ["ines@example.com"]


def test_announce_time_follows_eastern_time_through_daylight_saving(env):
    ab, _ = env
    # 6:28 Eastern is 11:28 UTC in winter and 10:28 UTC in summer
    winter = next(w for w in range(1, 200) if ab.week_start(w).month == 1)
    summer = next(w for w in range(1, 200) if ab.week_start(w).month == 7)
    assert ab.announce_from(winter).astimezone(ab.pytz.utc).strftime("%H:%M") == "11:28"
    assert ab.announce_from(summer).astimezone(ab.pytz.utc).strftime("%H:%M") == "10:28"
    assert ab.announce_from(winter).weekday() == 0


def test_unsubscribed_players_are_skipped_and_can_come_back(env):
    ab, db = env
    c = ab.app.test_client()
    nova = sqlite3.connect(db).execute("SELECT id FROM users WHERE username='nova'").fetchone()[0]
    url = ab.unsubscribe_url(nova).replace(ab.SITE_URL, "")
    # opening the link only asks (school email filters open links by themselves)
    r = c.get(url, base_url="https://localhost")
    assert r.status_code == 200 and b"Stop these emails" in r.data
    assert sqlite3.connect(db).execute("SELECT level_emails FROM users WHERE id=?", (nova,)).fetchone()[0] == 1
    # the button (or a mail app's one-click unsubscribe, which has no CSRF token) turns them off
    r = c.post(url, data={"action": "unsubscribe"}, base_url="https://localhost")
    assert r.status_code == 200 and b"any more" in r.data
    assert sqlite3.connect(db).execute("SELECT level_emails FROM users WHERE id=?", (nova,)).fetchone()[0] == 0
    week = 121
    fill_level(db, week, "novice")
    done, got = send(ab, at(ab, week, 6, 28))
    assert [m.recipients[0] for m in got] == ["nico@example.com"]
    r = c.post(url, data={"action": "resubscribe"}, base_url="https://localhost")
    assert b"back on the list" in r.data
    assert sqlite3.connect(db).execute("SELECT level_emails FROM users WHERE id=?", (nova,)).fetchone()[0] == 1
    assert c.get("/emails/unsubscribe/not-a-real-token", base_url="https://localhost").status_code == 404


def test_mail_server_down_means_the_next_run_tries_again(env):
    ab, db = env
    week = 122
    fill_level(db, week, "advanced")
    with mock.patch.object(ab.mail, "connect", side_effect=OSError("mail server down")):
        done, got = send(ab, at(ab, week, 6, 28))
    assert done[0]["sent"] == 0 and done[0]["failed"] == 2
    assert not sqlite3.connect(db).execute("SELECT 1 FROM level_announcements WHERE week=?", (week,)).fetchone()
    done, got = send(ab, at(ab, week, 7, 28))
    assert sorted(m.recipients[0] for m in got) == ["ada@example.com", "admin@example.com"]


def test_saving_the_last_questions_mid_week_emails_right_away(env):
    ab, db = env
    c = ab.app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = 1
        s["username"] = "admin"
        s["level"] = "Advanced"
    page = c.get("/admin/questions", base_url="https://localhost").get_data(as_text=True)
    tok = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    week = ab.get_current_week()
    save = lambda text: c.post("/admin/questions/save", json={"week": week, "text": text},
                               headers={"X-CSRFToken": tok, "Referer": "https://localhost/admin/questions"},
                               base_url="https://localhost")
    rows = []
    for cat in ("mythology", "history", "language", "literature"):
        for i in range(5):
            k = len(rows)
            series = "main" if k < 10 else "tb" if k < 15 else "extra"
            rows.append(f"Advanced {cat} question {i}\tAnswer\tadv\t{series}\t{cat}")
    from flask_mail import email_dispatched
    got = []
    email_dispatched.connect(lambda sender, message, **kw: got.append(message), weak=False)
    try:
        with mock.patch.object(ab, "announce_from", return_value=ab.ET.localize(datetime(2000, 1, 1))):
            r = save("\n".join(rows[:-1]))                   # not finished yet: no email
            assert r.status_code == 200, r.json
            assert r.json["announced"] == [] and got == []
            r = save(rows[-1])                               # the last one: Advanced players hear now
            assert r.status_code == 200, r.json
    finally:
        email_dispatched.receivers.clear()
    assert [(a["difficulty"], a["sent"]) for a in r.json["announced"]] == [("advanced", 2)], r.json
    assert sorted(m.recipients[0] for m in got) == ["ada@example.com", "admin@example.com"]


class FakeConn:
    """A mail server that refuses some sends ("Too many requests")."""
    def __init__(self, refuse):
        self.refuse, self.got, self.sends = refuse, [], 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def send(self, msg):
        self.sends += 1
        if self.refuse(msg.recipients[0], self.sends):
            raise RuntimeError("SMTPDataError(550, 'Too many requests. You can only make 10 requests per second.')")
        self.got.append(msg.recipients[0])


def test_refused_emails_are_retried_then_queued_for_the_hourly_task(env, monkeypatch):
    ab, db = env
    monkeypatch.setattr(ab.time, "sleep", lambda s: None)
    week = 122
    fill_level(db, week, "novice")
    # nova's first refusal clears on a retry; nico is refused every time during the first run
    first = FakeConn(lambda to, n: (to == "nova@example.com" and n == 1) or to == "nico@example.com")
    monkeypatch.setattr(ab.mail, "connect", lambda: first)
    con = ab.get_db_connection()
    done = ab.announce_ready_levels(con, now=at(ab, week, 6, 28))
    assert [(d["sent"], d["failed"]) for d in done] == [(1, 1)] and first.got == ["nova@example.com"]
    assert con.execute("SELECT COUNT(*) FROM level_email_retries").fetchone()[0] == 1
    # the next hourly run sends only to nico
    second = FakeConn(lambda to, n: False)
    monkeypatch.setattr(ab.mail, "connect", lambda: second)
    done = ab.announce_ready_levels(con, now=at(ab, week, 7, 28))
    assert second.got == ["nico@example.com"] and done[0]["retry"]
    assert tuple(con.execute("SELECT sent, failed FROM level_announcements WHERE week=?", (week,)).fetchone()) == (2, 0)
    assert con.execute("SELECT COUNT(*) FROM level_email_retries").fetchone()[0] == 0
    third = FakeConn(lambda to, n: False)
    monkeypatch.setattr(ab.mail, "connect", lambda: third)
    assert ab.announce_ready_levels(con, now=at(ab, week, 8, 28)) == [] and third.got == []
    con.close()


def test_emails_are_spaced_under_the_providers_limit(env, monkeypatch):
    ab, db = env
    naps = []
    monkeypatch.setattr(ab.time, "sleep", naps.append)
    conn = FakeConn(lambda to, n: False)
    monkeypatch.setattr(ab.mail, "connect", lambda: conn)
    players = [{"id": i, "username": f"p{i}", "email": f"p{i}@example.com"} for i in range(30)]
    sent, missed = ab.send_level_emails(players, 122, "novice")
    assert sent == 30 and not missed and len(naps) == 29 and all(1 / n <= 5 for n in naps), "at most 5 a second"
