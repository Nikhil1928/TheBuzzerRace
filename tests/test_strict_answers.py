"""Typo rule per question: strict only when marked "strict" when pasting or ticked when editing.

Run: python -m pytest tests/test_strict_answers.py
"""
import json
import sqlite3

from test_edit_questions import env, saved, listing  # noqa: F401  (pytest fixture)


def test_paste_column_default_and_edit(env):
    ab, db, post, get = env
    w = ab.get_current_week() + 3
    saved(ab, post, w, ["Translate: amāvit\tHE LOVED\tnovice\tmain\tlanguage\tStrict",
                        "Translate: puella\tGIRL\tnovice\tmain\tlanguage",
                        "Who defeated the Cimbri?\t(GAIUS) MARIUS\tnovice\tmain\thistory\t",
                        "Who wrote the Aeneid?\tVERGIL\tnovice\tmain\thistory\tstrict"])
    qs = {q["answer"]: q for q in listing(get, w, "novice")}
    assert [qs[a]["strict"] for a in ("HE LOVED", "GIRL", "(GAIUS) MARIUS", "VERGIL")] == [True, False, False, True]
    raw = dict(sqlite3.connect(db).execute("SELECT answer, strict FROM questions WHERE week = ?", (w,)).fetchall())
    assert raw["HE LOVED"] == 1 and raw["GIRL"] is None

    hdr = "question,answer,level,type,category,strict\nQ1,A1,novice,main,history,strict\nQ2,A2,novice,main,history,"
    saved(ab, post, w + 1, [hdr])
    assert [q["strict"] for q in listing(get, w + 1, "novice")] == [True, False]

    r = post("/admin/questions/save", {"week": w, "text": "Q\tA\tnovice\tmain\tlanguage\tyes"})
    assert r.status_code == 400 and "strict" in str(r.json)

    q = qs["GIRL"]
    base = dict(id=q["id"], question=q["question"], answer=q["answer"], difficulty="novice", series="main",
                category="language", week=w)
    assert post("/admin/questions/update", dict(base, strict=True)).status_code == 200
    assert next(x for x in listing(get, w, "novice") if x["id"] == q["id"])["strict"] is True
    assert post("/admin/questions/update", dict(base, category="history", strict=False)).status_code == 200
    assert next(x for x in listing(get, w, "novice") if x["id"] == q["id"])["strict"] is False


def test_rounds_carry_the_rule_and_grading_uses_it(env):
    ab, db, post, get = env
    w = ab.get_current_week()
    rows = [f"Translate number {i}\tPUELLA\tadvanced\textra\tlanguage\tstrict" for i in range(5)]
    rows += [f"History {i}\t(GAIUS) MARIUS\tadvanced\textra\thistory" for i in range(5)]
    saved(ab, post, w, rows)
    for category, typo, expect in [("language", "puela", False), ("language", "puella", True),
                                   ("history", "Gaius Marus", True), ("history", "Marus Gaius", False)]:
        r = post("/game/start", {"difficulty": "advanced", "category": category})
        assert r.status_code == 200, r.json
        con = sqlite3.connect(db)
        gid, qjson = con.execute("SELECT id, questions FROM games WHERE category = ? AND finished = 0 ORDER BY id DESC",
                                 (category,)).fetchone()
        assert all(q["s"] == (category == "language") for q in json.loads(qjson))
        con.execute("UPDATE games SET pos = 0, phase = 'buzzed', buzz_at = ?, buzz_index = 0 WHERE id = ?", (ab.now(), gid))
        con.commit()
        r = post("/game/answer", {"game_id": gid, "answer": typo})
        assert r.json["correct"] is expect, (category, typo, r.json)
        con.execute("DELETE FROM games")
        con.commit()
