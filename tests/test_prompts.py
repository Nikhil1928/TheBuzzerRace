"""Prompts: [Prompt on 'Caesar' with 'What is his nomen?'] gives one more try with that question shown.

Run: python -m pytest tests/test_prompts.py
"""
import sqlite3

from answer_check import is_correct, prompt_for, prompt_problem, split_prompts
from test_edit_questions import env, saved  # noqa: F401  (pytest fixture)

LINE = "julius caesar [Prompt on 'Caesar' with 'What is his nomen?']"


def test_reading_and_checking():
    assert split_prompts(LINE) == ("julius caesar", [("Caesar", "What is his nomen?")])
    assert is_correct("Julius Caesar", LINE) and not is_correct("Caesar", LINE), "the note isn't part of the answer"
    assert prompt_for("caesar", LINE) == "What is his nomen?"
    assert prompt_for("Caeser", LINE) == "What is his nomen?" and prompt_for("Caeser", LINE, strict=True) is None
    assert prompt_for("Julius Caesar", LINE) is None and prompt_for("Brutus", LINE) is None
    two = "(gaius) julius caesar [Prompt on 'Caesar' with 'What's his nomen?'; prompt on 'Gaius']"
    assert split_prompts(two)[1] == [("Caesar", "What's his nomen?"), ("Gaius", "More specific?")]
    assert prompt_problem(LINE) is None
    assert "single quotes" in prompt_problem("julius caesar [prompt on caesar]")
    assert "isn't closed" in prompt_problem("julius caesar [Prompt on 'Caesar'")


def test_a_badly_written_note_is_caught_when_saving(env):
    ab, db, post, get = env
    r = post("/admin/questions/save", {"week": ab.get_current_week() + 2,
                                       "text": "Who crossed the Rubicon?\tjulius caesar [prompt on caesar]\tnovice\tmain\thistory"})
    assert r.status_code == 400 and "single quotes" in str(r.json)


def play(ab, db, post, answers, expire_prompt=False):
    w = ab.get_current_week()
    rows = [f"Who crossed the Rubicon {i}?\t{LINE}\tadvanced\textra\thistory" for i in range(5)]
    saved(ab, post, w, rows)
    assert post("/game/start", {"difficulty": "advanced", "category": "history"}).status_code == 200
    con = sqlite3.connect(db)
    gid = con.execute("SELECT id FROM games ORDER BY id DESC").fetchone()[0]
    con.execute("UPDATE games SET pos = 0, phase = 'buzzed', buzz_at = ?, buzz_index = 0 WHERE id = ?", (ab.now(), gid))
    con.commit()
    replies = []
    for a in answers:
        replies.append(post("/game/answer", {"game_id": gid, "answer": a}).json)
        if expire_prompt:
            con.execute("UPDATE games SET prompt_until = ? WHERE id = ?", (ab.now() - 60, gid))
            con.commit()
    return replies, con, gid


def test_prompt_then_right_keeps_the_bonus(env):
    ab, db, post, get = env
    (first, second), con, gid = play(ab, db, post, ["Caesar", "Julius Caesar"])
    assert first == {"status": "success", "prompt": "What is his nomen?", "seconds": 5}
    assert second["correct"] is True and second["points"] == 15, "10 plus the bonus for buzzing at the start"


def test_only_one_prompt_and_the_second_answer_must_be_the_full_answer(env):
    ab, db, post, get = env
    (first, second), con, gid = play(ab, db, post, ["Caesar", "Caesar"])
    assert first["prompt"] and second["correct"] is False and "prompt" not in second


def test_running_out_of_time_after_a_prompt_records_the_first_answer(env):
    ab, db, post, get = env
    (first,), con, gid = play(ab, db, post, ["Caesar"], expire_prompt=True)
    r = post("/game/skip", {"game_id": gid}).json
    import json
    result = json.loads(con.execute("SELECT results FROM games WHERE id = ?", (gid,)).fetchone()[0])[0]
    assert result["answer"] == "Caesar" and result["correct"] is False
    assert "Prompt on" in r["correct_answer"], "players see the note with the answer"
