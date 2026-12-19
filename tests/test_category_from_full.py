"""Novice and Intermediate category leaderboards include the points a full round made on that category.

Run: python -m pytest tests/test_category_from_full.py
"""
import json
import sqlite3

from test_edit_questions import env  # noqa: F401  (pytest fixture)


def add_game(db, user, week, difficulty, questions, points, category=None):
    con = sqlite3.connect(db)
    results = [{"answer": "x", "correct": p > 0, "points": p, "buzz_index": 0} for p in points]
    con.execute("INSERT INTO games (user_id, username, week, difficulty, category, questions, main_count, results, score, finished) "
                "VALUES (1, ?, ?, ?, ?, ?, 10, ?, ?, 1)",
                (user, week, difficulty, category, json.dumps(questions), json.dumps(results), sum(points)))
    con.execute("INSERT INTO scores (user_id, username, score, difficulty, week, category) VALUES (1, ?, ?, ?, ?, ?)",
                (user, sum(points), difficulty, week, category))
    con.commit()


def board(get, week, category):
    return get(f"/leaderboard?week={week}&category={category}").json["scores"]


def test_full_round_points_show_on_category_boards(env):
    ab, db, post, get = env
    w = ab.get_current_week()
    qs = ([{"q": f"L{i}", "a": "a", "tb": False, "c": "language"} for i in range(3)]
          + [{"q": f"H{i}", "a": "a", "tb": False, "c": "history"} for i in range(3)]
          + [{"q": "T0 has four words", "a": "a", "tb": True, "c": "language"}])
    # the tiebreaker, buzzed at word 0 of 4, is worth 15 in a category round: language 10 + 13 + 15 = 38
    add_game(db, "nova", w, "novice", qs, [10, 13, 0, 15, 0, 0, 0.1])
    add_game(db, "nico", w, "novice", qs[:5], [0, 0, 0, 10, 10],
             category=None)
    add_game(db, "cat", w, "novice", qs[:3], [15, 15, 15], category="language")   # played the category round
    lang = {e["username"]: e["score"] for e in board(get, w, "language")["novice"]}
    assert lang == {"cat": 45, "nova": 38, "nico": 0}
    assert [e["username"] for e in board(get, w, "language")["novice"]] == ["cat", "nova", "nico"]
    hist = {e["username"]: e["score"] for e in board(get, w, "history")["novice"]}
    assert hist == {"nova": 15, "nico": 20}
    full = {e["username"]: e["score"] for e in get(f"/leaderboard?week={w}").json["scores"]["novice"]}
    assert full == {"nova": 38.1, "nico": 20}, "the full-round board is unchanged"


def test_old_games_use_the_saved_question_category_and_advanced_is_left_alone(env):
    ab, db, post, get = env
    w = ab.get_current_week()
    con = sqlite3.connect(db)
    con.executemany("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?, 'a', ?, ?, 'main', ?)",
                    [("Old L", "intermediate", w, "language"), ("Old M", "intermediate", w, "mythology"),
                     ("Adv L", "advanced", w, "language")])
    con.commit()
    add_game(db, "ines", w, "intermediate", [{"q": "Old L", "a": "a", "tb": False}, {"q": "Old M", "a": "a", "tb": False}], [12, 10])
    add_game(db, "ada", w, "advanced", [{"q": "Adv L", "a": "a", "tb": False, "c": "language"}], [15])
    b = board(get, w, "language")
    assert b["intermediate"] == [{"username": "ines", "score": 12}]
    assert b["advanced"] == [], "advanced has category-only questions, so its full round doesn't count"
