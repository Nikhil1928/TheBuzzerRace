"""Editing or deleting one saved question from the admin viewer.

Run: python -m pytest tests/test_edit_questions.py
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
    for name, level in [("admin", "Advanced"), ("ada", "Advanced"), ("nova", "Novice")]:
        con.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?, 'x', ?, ?, 1)",
                    (name, level, f"{name}@example.com"))
    con.commit()
    sys.path.insert(0, ROOT)
    sys.modules.pop("appbackend", None)
    import appbackend as ab
    ab.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True, SESSION_COOKIE_SECURE=False)
    ab.limiter.enabled = False
    ab.app.extensions["mail"].suppress = True
    c = ab.app.test_client()
    with c.session_transaction() as s:
        s["user_id"], s["username"], s["level"] = 1, "admin", "Advanced"
    page = c.get("/admin/questions", base_url="https://localhost").get_data(as_text=True)
    tok = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)

    def post(url, body, client=c):
        return client.post(url, json=body, headers={"X-CSRFToken": tok, "Referer": "https://localhost/admin/questions"},
                           base_url="https://localhost")

    def get(url, client=c):
        return client.get(url, base_url="https://localhost")
    return ab, db, post, get


def saved(ab, post, week, rows):
    r = post("/admin/questions/save", {"week": week, "text": "\n".join(rows)})
    assert r.status_code == 200, r.json
    return r


def listing(get, week, level):
    return get(f"/admin/questions/list?week={week}&difficulty={level}").json["questions"]


def test_change_category_type_level_and_week(env):
    ab, db, post, get = env
    w = ab.get_current_week() + 5
    saved(ab, post, w, ["Who was the first king of Rome?\tROMULUS\tnovice\tmain\thistory",
                        "What does amō mean?\tI LOVE\tnovice\ttb\tlanguage"])
    qs = listing(get, w, "novice")
    assert all(isinstance(q["id"], int) for q in qs)
    q = qs[0]
    base = dict(id=q["id"], question=q["question"], answer=q["answer"], difficulty="novice", series="main", category="history", week=w)

    r = post("/admin/questions/update", dict(base, category="mythology", series="extra", answer="ROMULUS (QUIRINUS)"))
    assert r.status_code == 200, r.json
    q2 = next(x for x in listing(get, w, "novice") if x["id"] == q["id"])
    assert (q2["category"], q2["series"], q2["answer"]) == ("mythology", "extra", "ROMULUS (QUIRINUS)")
    assert r.json["levels"][0]["week"] == w and r.json["levels"][0]["short"], "still lists what's missing"

    # move it to advanced, two weeks later, as literature
    r = post("/admin/questions/update", dict(base, difficulty="advanced", category="literature", week=w + 2))
    assert r.status_code == 200, r.json
    assert q["id"] not in [x["id"] for x in listing(get, w, "novice")]
    moved = listing(get, w + 2, "advanced")
    assert [(x["id"], x["category"]) for x in moved] == [(q["id"], "literature")]
    assert {(l["week"], l["difficulty"]) for l in r.json["levels"]} == {(w, "novice"), (w + 2, "advanced")}


def test_the_same_rules_as_adding(env):
    ab, db, post, get = env
    w = ab.get_current_week() + 5
    saved(ab, post, w, ["Q one\tA\tnovice\tmain\thistory"])
    q = listing(get, w, "novice")[0]
    base = dict(id=q["id"], question="Q one", answer="A", difficulty="novice", series="main", category="history", week=w)
    for change, words in [({"category": "literature"}, "only offered at advanced"),
                          ({"series": "extra", "category": ""}, "need a category"),
                          ({"answer": "  "}, "answer is empty"),
                          ({"difficulty": "expert"}, "should be novice"),
                          ({"week": "0"}, "no week")]:
        r = post("/admin/questions/update", dict(base, **change))
        assert r.status_code == 400 and words in r.json["message"], (change, r.json)
    assert listing(get, w, "novice")[0]["category"] == "history", "nothing changed"
    assert post("/admin/questions/update", dict(base, id=99999)).status_code == 404


def test_delete_one_question(env):
    ab, db, post, get = env
    w = ab.get_current_week() + 5
    saved(ab, post, w, ["Q one\tA\tnovice\tmain", "Q two\tB\tnovice\tmain"])
    first, second = listing(get, w, "novice")
    assert post("/admin/questions/delete_one", {"id": first["id"]}).json["status"] == "success"
    assert [x["id"] for x in listing(get, w, "novice")] == [second["id"]]
    assert post("/admin/questions/delete_one", {"id": first["id"]}).status_code == 404


def test_only_admins(env):
    ab, db, post, get = env
    other = ab.app.test_client()
    with other.session_transaction() as s:
        s["user_id"], s["username"], s["level"] = 3, "nova", "Novice"
    r = post("/admin/questions/update", {"id": 1}, client=other)
    assert r.status_code in (400, 403)  # CSRF token belongs to the admin's session, and the route is admin-only anyway
    r = other.post("/admin/questions/delete_one", json={"id": 1}, base_url="https://localhost")
    assert r.status_code in (400, 403)


def test_moving_the_last_question_in_finishes_the_level_and_emails(env):
    """A level of this week that an edit completes is announced like a save would."""
    ab, db, post, get = env
    w = ab.get_current_week()
    rows = []
    for cat in ("mythology", "history", "language", "literature"):
        for i in range(5):
            k = len(rows)
            series = "main" if k < 10 else "tb" if k < 15 else "extra"
            rows.append(f"Advanced {cat} {i}\tA\tadv\t{series}\t{cat}")
    stray = rows.pop()                                    # the last literature question went in as novice history...
    saved(ab, post, w, rows + [stray.replace("\tadv\t", "\tnovice\t").replace("literature", "history")])
    q = next(x for x in listing(get, w, "novice"))
    from flask_mail import email_dispatched
    got = []
    email_dispatched.connect(lambda sender, message, **kw: got.append(message), weak=False)
    try:
        with mock.patch.object(ab, "announce_from", return_value=ab.ET.localize(datetime(2000, 1, 1))):
            r = post("/admin/questions/update", dict(id=q["id"], question=q["question"], answer="A", difficulty="advanced",
                                                     series="extra", category="literature", week=w))
    finally:
        email_dispatched.receivers.clear()
    assert r.status_code == 200, r.json
    assert [(a["difficulty"], a["sent"]) for a in r.json["announced"]] == [("advanced", 2)]
    assert sorted(m.recipients[0] for m in got) == ["ada@example.com", "admin@example.com"]
