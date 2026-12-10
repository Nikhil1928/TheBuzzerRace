"""The practice pages: admin-only access, upload, editing, buzzes and the standings sheet."""
import io
import os
import re
import sqlite3
import sys
import tempfile

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _round_docx():
    d = Document()
    d.add_paragraph("Novice Practice Round")
    qs = [
        ("1. Listen carefully to the following passage. Who was the first king of Rome?", "ROMULUS"),
        ("2. What Latin verb means to love?", "AMŌ"),
        ("3. Which goddess was born from the head of Jupiter?", "MINERVA"),
    ]
    for q, a in qs:
        d.add_paragraph(q)
        p = d.add_paragraph(a)
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        d.add_paragraph("B1: Who was his twin brother?")
        p = d.add_paragraph("REMUS")
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def ctx():
    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "quiz.db")
    os.environ["QUIZ_DB_PATH"] = db
    os.environ["ADMIN_USER_IDS"] = "18"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE users ("id" INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, password_hash TEXT, level TEXT, email TEXT,
      email_verified INTEGER DEFAULT 0, reset_token TEXT, reset_token_expiry TEXT);
    CREATE TABLE scores (user_id INTEGER, username TEXT, score INTEGER, difficulty TEXT, week TEXT);
    CREATE TABLE questions (question TEXT, answer TEXT, difficulty TEXT, week INTEGER, series TEXT);
    """)
    con.commit()
    sys.path.insert(0, ROOT)
    sys.modules.pop("appbackend", None)
    import appbackend as ab
    ab.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True, SESSION_COOKIE_SECURE=False)
    ab.limiter.enabled = False
    return ab, db


def client(ab, user_id):
    c = ab.app.test_client()
    c.environ_base["wsgi.url_scheme"] = "https"
    if user_id:
        with c.session_transaction() as s:
            s["user_id"] = user_id
            s["username"] = "nikhil" if user_id == 18 else "someone"
            s["level"] = "Advanced"
    return c


def token(c):
    html = c.get("/practice/d/1", base_url="https://localhost").get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


def post(c, tok, url, body):
    return c.post(url, json=body, headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")


def test_only_admins_can_see_it(ctx):
    ab, _ = ctx
    anon = client(ab, None)
    r = anon.get("/practice", base_url="https://localhost")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert anon.get("/practice/api/overview?division=1", base_url="https://localhost").status_code == 401
    other = client(ab, 5)
    assert other.get("/practice", base_url="https://localhost").status_code == 404
    assert other.get("/practice/api/overview?division=1", base_url="https://localhost").status_code == 404
    admin = client(ab, 18)
    r = admin.get("/practice", base_url="https://localhost")
    assert r.status_code == 302 and r.headers["Location"].endswith("/practice/d/1")
    page = admin.get("/practice/d/1", base_url="https://localhost")
    assert page.status_code == 200 and b"Novice rounds" in page.data and b"Advanced" in page.data


def test_full_practice(ctx):
    ab, db = ctx
    c = client(ab, 18)
    tok = token(c)

    # upload needs the CSRF token
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(_round_docx()), "novice.docx"), "title": "Novice 1"},
               content_type="multipart/form-data", base_url="https://localhost")
    assert r.status_code == 400
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(_round_docx()), "novice.docx"), "title": "Novice 1"},
               content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    assert r.status_code == 200, r.json
    rid = r.json["id"]
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(b"not a doc"), "x.pdf")},
               content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    assert r.status_code == 400 and "PDF" in r.json["message"]
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(b"x"), "x.txt")},
               content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    assert r.status_code == 400 and ".docx" in r.json["message"]

    rd = c.get(f"/practice/api/rounds/{rid}", base_url="https://localhost").json
    assert rd["title"] == "Novice 1" and len(rd["questions"]) == 3
    q1, q2, q3 = rd["questions"]
    assert q1["tossup"]["preamble"] > 0, "the 'listen carefully' setup isn't buzzable"
    assert q1["tossup"]["answer"] == "ROMULUS"
    assert c.get(f"/practice/rounds/{rid}/edit", base_url="https://localhost").status_code == 200

    # edits: categories, toss-up text with formatting, answerline from HTML
    for q, cat in ((q1, "History"), (q2, "Language")):
        r = post(c, tok, f"/practice/api/rounds/{rid}/op", {"op": "set_category", "params": {"uid": q["uid"], "category": cat}})
        assert r.status_code == 200
    r = post(c, tok, f"/practice/api/rounds/{rid}/op", {"op": "edit_tossup_html", "params": {
        "uid": q2["uid"], "html": "What Latin verb means <i>to love</i>?", "answer_html": "<b>AMŌ</b>, AMĀRE"}})
    q2 = next(q for q in r.json["questions"] if q["uid"] == q2["uid"])
    assert q2["tossup"]["answer"] == "<b>AMŌ</b>, AMĀRE" and "<i>to love</i>" in q2["tossup"]["html"]
    assert [w["text"] for w in q2["tossup"]["words"]][-2:] == ["to", "love?"]
    assert post(c, tok, f"/practice/api/rounds/{rid}/op", {"op": "nope", "params": {}}).status_code == 400
    r = post(c, tok, f"/practice/api/rounds/{rid}/op", {"op": "set_category", "params": {"uid": q3["uid"], "category": "Cooking"}})
    assert r.status_code == 400

    # a practice with three solo players and one in a team
    r = post(c, tok, "/practice/api/sessions", {"round_id": rid, "name": "Tuesday"})
    sid = r.json["id"]
    ids = {}
    for name, team in (("Ana", "Red"), ("Ben", "Red"), ("Cy", "")):
        st = post(c, tok, f"/practice/api/sessions/{sid}/players", {"action": "add", "name": name, "team": team}).json
        ids[name] = next(p["id"] for p in st["players"] if p["name"] == name)
    assert post(c, tok, f"/practice/api/sessions/{sid}/players", {"action": "add", "name": "ana"}).status_code == 400

    ev = lambda **b: post(c, tok, f"/practice/api/sessions/{sid}/events", dict(action="add", **b))
    pre = q1["tossup"]["preamble"]
    # Q1 (History): Ana and Ben both neg, then Cy gets it on the 3rd buzzable word
    assert ev(kind="neg", item_uid=q1["uid"], player_id=ids["Ana"], unit=0).status_code == 200
    ev(kind="neg", item_uid=q1["uid"], player_id=ids["Ben"], unit=1)
    st = ev(kind="correct", item_uid=q1["uid"], player_id=ids["Cy"], unit=2).json
    e = [x for x in st["events"] if x["kind"] == "correct"][0]
    assert e["position"] == 3
    # Ana helped on Q1's bonus; tapping twice takes it back, a third time gives it again
    b1 = q1["bonuses"][0]["uid"]
    assert ev(kind="bonus", item_uid=q1["uid"], player_id=ids["Ana"]).status_code == 400, "which bonus is required"
    ev(kind="bonus", item_uid=q1["uid"], player_id=ids["Ana"], part=b1)
    ev(kind="bonus", item_uid=q1["uid"], player_id=ids["Ana"], part=b1)
    st = ev(kind="bonus", item_uid=q1["uid"], player_id=ids["Ana"], part=b1).json
    assert sum(1 for x in st["events"] if x["kind"] == "bonus") == 1
    # Q2 (Language): Ben right at word 2, then corrected to Ana at word 4 (only one person can be right)
    ev(kind="correct", item_uid=q2["uid"], player_id=ids["Ben"], unit=1)
    st = ev(kind="correct", item_uid=q2["uid"], player_id=ids["Ana"], unit=3).json
    rights = [x for x in st["events"] if x["kind"] == "correct" and x["item_uid"] == q2["uid"]]
    assert len(rights) == 1 and rights[0]["player_id"] == ids["Ana"] and rights[0]["position"] == 4
    # Q3 (no category): Ben right at word 1
    ev(kind="correct", item_uid=q3["uid"], player_id=ids["Ben"], unit=0)
    # a buzz without a word, or for a player from nowhere, is refused
    assert ev(kind="correct", item_uid=q3["uid"], player_id=ids["Ben"]).status_code == 400
    assert ev(kind="neg", item_uid=q3["uid"], player_id=9999, unit=0).status_code == 400

    players = {p["name"]: p for p in st["players"]}
    assert players["Cy"]["points"] == 10

    # undo
    neg_ben = next(x for x in st["events"] if x["kind"] == "neg" and x["player_id"] == ids["Ben"])
    st = post(c, tok, f"/practice/api/sessions/{sid}/events", {"action": "remove", "id": neg_ben["id"]}).json
    ev(kind="neg", item_uid=q1["uid"], player_id=ids["Ben"], unit=1)

    page = c.get(f"/practice/sessions/{sid}/standings", base_url="https://localhost")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    for heading in ("Overall", "Language", "History", "No category", "Teams"):
        assert heading in html, heading

    from practice import stats
    from practice.packet.models import Packet
    con = sqlite3.connect(db); con.row_factory = sqlite3.Row
    packet = Packet.model_validate_json(con.execute("SELECT content FROM practice_rounds WHERE id = ?", (rid,)).fetchone()[0])
    pl = [dict(r) for r in con.execute("SELECT id, name, team FROM practice_players WHERE session_id = ?", (sid,))]
    evs = [dict(r) for r in con.execute("SELECT * FROM practice_events WHERE session_id = ?", (sid,))]
    t = stats.standings(pl, evs, packet)
    rows = {r["name"]: r for r in t["players"]}
    assert t["categories"] == ["Language", "History", "No category"]
    assert (rows["Ana"]["correct"], rows["Ana"]["negs"], rows["Ana"]["points"], rows["Ana"]["celerity"]) == (1, 1, 15, 0.5)
    assert (rows["Ben"]["correct"], rows["Ben"]["negs"], rows["Ben"]["points"], rows["Ben"]["celerity"]) == (1, 1, 10, 1.0)
    assert (rows["Cy"]["correct"], rows["Cy"]["negs"], rows["Cy"]["points"], rows["Cy"]["celerity"]) == (1, 0, 10, round(1 - 2 / 7, 4))
    assert rows["Ana"]["by_category"]["History"] == {"correct": 0, "negs": 1, "bonus": 1, "points": 5, "celerity": None}
    assert rows["Ana"]["by_category"]["Language"]["points"] == 10
    # Ana 4th of 6 buzz points on Q2 -> .5; Ben first word of Q3 -> 1.000; Cy 3rd of 7 on Q1 (after the setup) -> .714
    assert [r["name"] for r in t["players"]] == ["Ana", "Ben", "Cy"], "a tie in points goes to the higher celerity"
    assert all(e["celerity"] is not None for e in evs if e["kind"] == "correct"), "celerity is stored with each buzz"
    red = t["teams"][0]
    assert red["name"] == "Red" and red["points"] == 25 and red["negs"] == 2 and red["correct"] == 2

    # the next practice brings the roster over; deleting the round cleans everything up
    sid2 = post(c, tok, "/practice/api/sessions", {"round_id": rid}).json["id"]
    st2 = c.get(f"/practice/api/sessions/{sid2}", base_url="https://localhost").json
    assert sorted(p["name"] for p in st2["players"]) == ["Ana", "Ben", "Cy"] and not st2["events"]
    assert st2["round"]["title"] == "Novice 1"
    assert c.get(f"/practice/sessions/{sid2}", base_url="https://localhost").status_code == 200
    assert post(c, tok, f"/practice/api/rounds/{rid}/delete", {}).status_code == 200
    for tname in ("practice_rounds", "practice_sessions", "practice_players", "practice_events"):
        assert con.execute(f"SELECT COUNT(*) FROM {tname}").fetchone()[0] == 0, tname


def test_all_time_standings():
    """Two practices on the same round: totals add up, names match across practices, round-by-round cells."""
    from practice import stats
    from practice.packet.models import Bonus, Item, Packet, TossUp
    packet = Packet(items=[
        Item(uid="a", kind="question", number=1, category="Mythology", tossup=TossUp(html="one two three four")),
        Item(uid="b", kind="question", number=2, category="History", tossup=TossUp(html="five six seven"),
             bonuses=[Bonus(uid="b-1", label="B1"), Bonus(uid="b-2", label="B2")]),
    ])
    p1 = [{"id": 1, "name": "Ana", "team": ""}, {"id": 2, "name": "Ben", "team": ""}]
    e1 = [{"player_id": 1, "item_uid": "a", "kind": "correct", "position": 2},
          {"player_id": 2, "item_uid": "a", "kind": "neg", "position": 1},
          {"player_id": 2, "item_uid": "b", "kind": "correct", "position": 3}]
    p2 = [{"id": 7, "name": "ana ", "team": "Red"}, {"id": 8, "name": "Cy", "team": "Red"}]
    e2 = [{"player_id": 7, "item_uid": "a", "kind": "correct", "position": 4},
          {"player_id": 7, "item_uid": "b", "kind": "bonus", "position": None},
          {"player_id": 8, "item_uid": "b", "kind": "neg", "position": 2}]
    t = stats.combined([
        {"id": 10, "name": "Mon", "created_at": "2026-12-07", "round_title": "R", "players": p1, "events": e1, "packet": packet},
        {"id": 11, "name": "Tue", "created_at": "2026-12-08", "round_title": "R", "players": p2, "events": e2, "packet": packet},
    ])
    rows = {r["name"]: r for r in t["players"]}
    assert set(rows) == {"ana ", "Ben", "Cy"} or set(rows) == {"Ana", "Ben", "Cy"}
    ana = next(r for r in t["players"] if r["name"].strip().lower() == "ana")
    assert (ana["correct"], ana["negs"], ana["points"], ana["celerity"], ana["practices"]) == (2, 0, 25, 0.5, 2)
    assert ana["by_practice"] == {10: {"points": 10, "correct": 1, "negs": 0, "bonus": 0}, 11: {"points": 15, "correct": 1, "negs": 0, "bonus": 1}}
    assert rows["Ben"]["practices"] == 1 and 11 not in rows["Ben"]["by_practice"]
    assert ana["by_category"]["Mythology"]["correct"] == 2 and ana["by_category"]["History"]["points"] == 5
    assert [r["name"].strip() for r in t["players"]] == ["ana", "Ben", "Cy"]
    red = t["teams"][0]
    assert red["name"] == "Red" and red["points"] == 15 and red["negs"] == 1, "team only gets what was scored on it"
    assert [r["id"] for r in t["rounds"]] == [10, 11]


def test_all_time_page(ctx):
    ab, _ = ctx
    c = client(ab, 18)
    tok = token(c)
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(_round_docx()), "r.docx")},
               content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    rid = r.json["id"]
    q = c.get(f"/practice/api/rounds/{rid}", base_url="https://localhost").json["questions"][1]
    sids = []
    for name in ("Week 1", "Week 2"):
        sid = post(c, tok, "/practice/api/sessions", {"round_id": rid, "name": name, "copy_players": False}).json["id"]
        st = post(c, tok, f"/practice/api/sessions/{sid}/players", {"action": "add", "name": "Livia"}).json
        post(c, tok, f"/practice/api/sessions/{sid}/events", {"action": "add", "kind": "correct", "item_uid": q["uid"],
                                                               "player_id": st["players"][0]["id"], "unit": 2})
        sids.append(sid)
    html = c.get("/practice/d/1/standings", base_url="https://localhost").get_data(as_text=True)
    assert "Week 1" in html and "Week 2" in html and "Practice by practice" in html
    assert re.search(r'pr-name">Livia</td>\s*<td class="num">2</td>', html), "played two practices"
    html = c.get(f"/practice/d/1/standings?ids={sids[0]}", base_url="https://localhost").get_data(as_text=True)
    assert "1 of" in html and re.search(r'pr-name">Livia</td>\s*<td class="num">1</td>', html)
    assert client(ab, 5).get("/practice/d/1/standings", base_url="https://localhost").status_code == 404



def _two_round_docx():
    d = Document()
    for rnd in ("Novice — Round One", "Novice — Round Two"):
        d.add_paragraph(rnd)
        for n, (q, a) in enumerate([("Who was the first king of Rome?", "ROMULUS"), ("What Latin verb means to love?", "AMŌ"),
                                    ("Which goddess was born from the head of Jupiter?", "MINERVA"), ("What river flows through Rome?", "TIBER")], 1):
            d.add_paragraph(f"{n}. {q}")
            p = d.add_paragraph(a)
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_bulk_upload_splits_and_groups(ctx):
    ab, db = ctx
    c = client(ab, 18)
    tok = token(c)
    pdf = open(os.path.join(os.path.dirname(__file__), "fixtures", "two_rounds.pdf"), "rb").read()
    r = c.post("/practice/api/rounds", data={"division": "1", 
        "file": [(io.BytesIO(_two_round_docx()), "Yale Novice.docx"), (io.BytesIO(pdf), "Yale Novice B.pdf"),
                 (io.BytesIO(_round_docx()), "single.docx"), (io.BytesIO(b"junk"), "broken.pdf")],
    }, content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    assert r.status_code == 200, r.json
    got = [(x["title"], x["tournament"], x["questions"]) for x in r.json["rounds"]]
    assert got == [("Novice — Round One", "Yale Novice", 4), ("Novice — Round Two", "Yale Novice", 4),
                   ("Novice — Round One", "Yale Novice B", 4), ("Novice — Round Two", "Yale Novice B", 4),
                   ("Novice Practice Round", "", 3)], got
    assert len(r.json["errors"]) == 1 and "broken.pdf" in r.json["errors"][0]

    # a typed tournament name groups everything in the upload
    r = c.post("/practice/api/rounds", data={"division": "1", "file": [(io.BytesIO(_round_docx()), "a.docx"), (io.BytesIO(_round_docx()), "b.docx")],
                                             "tournament": "Fall League"},
               content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    assert [x["tournament"] for x in r.json["rounds"]] == ["Fall League", "Fall League"]
    rid = r.json["rounds"][0]["id"]
    assert post(c, tok, f"/practice/api/rounds/{rid}/meta", {"tournament": "Spring"}).status_code == 200
    ov = c.get("/practice/api/overview?division=1", base_url="https://localhost").json
    assert next(x for x in ov["rounds"] if x["id"] == rid)["tournament"] == "Spring"
    assert "Spring" in c.get(f"/practice/rounds/{rid}/edit", base_url="https://localhost").get_data(as_text=True)


def test_pdf_keeps_formatting_and_answers():
    from practice.importer import read_rounds
    pdf = open(os.path.join(os.path.dirname(__file__), "fixtures", "two_rounds.pdf"), "rb").read()
    rounds = read_rounds(pdf, "two_rounds.pdf")
    assert [t for t, _ in rounds] == ["Novice — Round One", "Novice — Round Two"]
    q1 = next(i for i in rounds[0][1].items if i.kind == "question")
    assert q1.tossup.html == "<b>Who</b> was the first king of Rome?"
    assert "".join(r.t for r in q1.tossup.answer) == "ROMULUS"
    assert [b.label for b in q1.bonuses] == ["B1"] and "".join(r.t for r in q1.bonuses[0].answer) == "REX"


def test_tournament_pdf_titles_event_and_invisible_characters():
    """Shaped like a real tournament packet: the same title block above every round, extra
    questions after each round, and zero-width spaces from Google Docs."""
    from practice.importer import read_file
    pdf = open(os.path.join(os.path.dirname(__file__), "fixtures", "event_rounds.pdf"), "rb").read()
    event, rounds = read_file(pdf, "event_rounds.pdf")
    assert event == "2020 Test Certamen"
    assert [(t, sum(1 for i in p.items if i.kind == "question")) for t, p in rounds] == [
        ("Advanced — Round One", 4), ("Extra Questions - Advanced Round One", 1),
        ("Advanced — Round Two", 4), ("Extra Questions - Advanced Round Two", 1)]
    q3 = [i for i in rounds[0][1].items if i.kind == "question"][2]
    assert "​" not in q3.tossup.html and q3.tossup.html.endswith("shouting a war cry?")
    assert "".join(r.t for r in q3.tossup.answer) == "MINERVA"
    assert not rounds[0][1].parse_notes



def test_bonus_points_are_shared_per_part():
    """Each of B1 and B2 is worth 5, split among everyone marked as helping on it."""
    from practice import stats
    from practice.packet.models import Bonus, Item, Packet, TossUp
    packet = Packet(items=[
        Item(uid="q", kind="question", number=1, category="Mythology", tossup=TossUp(html="a b c"),
             bonuses=[Bonus(uid="q1", label="B1"), Bonus(uid="q2", label="B2")]),
        Item(uid="r", kind="question", number=2, category="History", tossup=TossUp(html="d e f"),
             bonuses=[Bonus(uid="r12", label="B1&2")]),
    ])
    players = [{"id": i, "name": n, "team": "T" if i < 3 else ""} for i, n in enumerate(["Ana", "Ben", "Cy", "Dee"], 1)]
    events = [
        {"player_id": 1, "item_uid": "q", "kind": "bonus", "part": "q1"},     # B1: Ana alone -> 5
        {"player_id": 1, "item_uid": "q", "kind": "bonus", "part": "q2"},     # B2: Ana, Ben, Cy -> 1.67 each
        {"player_id": 2, "item_uid": "q", "kind": "bonus", "part": "q2"},
        {"player_id": 3, "item_uid": "q", "kind": "bonus", "part": "q2"},
        {"player_id": 2, "item_uid": "r", "kind": "bonus", "part": "r12"},    # combined bonus: worth 10, two helpers
        {"player_id": 4, "item_uid": "r", "kind": "bonus", "part": "r12"},
        {"player_id": 4, "item_uid": "q", "kind": "bonus", "part": None},     # saved before parts existed -> B1
        {"player_id": 4, "item_uid": "q", "kind": "bonus", "part": "gone"},   # a bonus since deleted -> ignored
    ]
    t = stats.standings(players, events, packet)
    pts = {r["name"]: r["points"] for r in t["players"]}
    # B1 now has Ana and Dee (2.5 each); B2 has three helpers (5/3 each)
    assert pts == {"Ana": round(2.5 + 5 / 3, 2), "Ben": round(5 / 3 + 5, 2), "Cy": round(5 / 3, 2), "Dee": 7.5}, pts
    assert next(r for r in t["players"] if r["name"] == "Ana")["bonus"] == 2
    assert t["teams"][0]["points"] == round(2.5 + 5 / 3 * 2 + 5, 2), "team T is Ana and Ben"
    assert stats.points_text(5 / 3) == "1.67" and stats.points_text(2.5) == "2.5" and stats.points_text(10.0) == "10"


def test_bonus_split_through_the_api(ctx):
    ab, _ = ctx
    c = client(ab, 18)
    tok = token(c)
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(_round_docx()), "r.docx")}, content_type="multipart/form-data",
               headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost")
    q = c.get(f"/practice/api/rounds/{r.json['id']}", base_url="https://localhost").json["questions"][0]
    sid = post(c, tok, "/practice/api/sessions", {"round_id": r.json["id"], "copy_players": False}).json["id"]
    for n in ("Ana", "Ben"):
        st = post(c, tok, f"/practice/api/sessions/{sid}/players", {"action": "add", "name": n}).json
    ids = [p["id"] for p in st["players"]]
    b1 = q["bonuses"][0]["uid"]
    for pid in ids:
        st = post(c, tok, f"/practice/api/sessions/{sid}/events", {"action": "add", "kind": "bonus", "item_uid": q["uid"], "player_id": pid, "part": b1}).json
    assert sorted(p["points"] for p in st["players"]) == [2.5, 2.5]
    assert post(c, tok, f"/practice/api/sessions/{sid}/events", {"action": "add", "kind": "bonus", "item_uid": q["uid"],
                                                                "player_id": ids[0], "part": "nope"}).status_code == 400
    html = c.get(f"/practice/sessions/{sid}/standings", base_url="https://localhost").get_data(as_text=True)
    assert ">2.5</td>" in html



def test_divisions_keep_rounds_practices_and_standings_apart(ctx):
    ab, db = ctx
    c = client(ab, 18)
    tok = token(c)
    up = lambda div, name: c.post("/practice/api/rounds", data={"division": str(div), "file": (io.BytesIO(_round_docx()), name)},
                                  content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"},
                                  base_url="https://localhost").json["id"]
    nov, adv = up(1, "nov.docx"), up(2, "adv.docx")
    ov = lambda div: c.get(f"/practice/api/overview?division={div}", base_url="https://localhost").json
    assert nov in [r["id"] for r in ov(1)["rounds"]] and nov not in [r["id"] for r in ov(2)["rounds"]]
    assert adv in [r["id"] for r in ov(2)["rounds"]]
    assert c.post("/practice/api/rounds", data={"file": (io.BytesIO(_round_docx()), "x.docx")}, content_type="multipart/form-data",
                  headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"}, base_url="https://localhost").status_code == 400

    # the roster carries over within a division only
    s_nov = post(c, tok, "/practice/api/sessions", {"round_id": nov, "name": "Nov A", "copy_players": False}).json["id"]
    post(c, tok, f"/practice/api/sessions/{s_nov}/players", {"action": "add", "name": "Nora"})
    s_adv = post(c, tok, "/practice/api/sessions", {"round_id": adv, "name": "Adv A"}).json["id"]
    assert [p["name"] for p in c.get(f"/practice/api/sessions/{s_adv}", base_url="https://localhost").json["players"]] != ["Nora"]
    s_nov2 = post(c, tok, "/practice/api/sessions", {"round_id": nov, "name": "Nov B"}).json["id"]
    assert [p["name"] for p in c.get(f"/practice/api/sessions/{s_nov2}", base_url="https://localhost").json["players"]] == ["Nora"]

    # standings per division; the last division visited is where /practice and /practice/standings go
    assert "Nov A" in c.get("/practice/d/1/standings", base_url="https://localhost").get_data(as_text=True)
    html = c.get("/practice/d/2/standings", base_url="https://localhost").get_data(as_text=True)
    assert "Adv A" in html and "Nov A" not in html and "Advanced standings" in html
    assert c.get("/practice/standings", base_url="https://localhost").headers["Location"].endswith("/practice/d/2/standings")
    assert c.get("/practice", base_url="https://localhost").headers["Location"].endswith("/practice/d/2")
    for page in (f"/practice/sessions/{s_adv}", f"/practice/sessions/{s_adv}/standings", f"/practice/rounds/{adv}/edit"):
        assert "/practice/d/2/standings" in c.get(page, base_url="https://localhost").get_data(as_text=True), page

    # move a round; add, rename and delete divisions
    assert post(c, tok, f"/practice/api/rounds/{nov}/meta", {"division": 2}).status_code == 200
    assert nov in [r["id"] for r in ov(2)["rounds"]]
    r = post(c, tok, "/practice/api/divisions", {"action": "add", "name": "Intermediate"})
    new = r.json["id"]
    assert post(c, tok, "/practice/api/divisions", {"action": "add", "name": "intermediate"}).status_code == 400
    assert post(c, tok, "/practice/api/divisions", {"action": "rename", "id": new, "name": "Upper Level"}).status_code == 200
    assert b"Upper Level" in c.get(f"/practice/d/{new}", base_url="https://localhost").data
    assert post(c, tok, "/practice/api/divisions", {"action": "delete", "id": 2}).status_code == 400, "has rounds"
    assert post(c, tok, "/practice/api/divisions", {"action": "delete", "id": new}).status_code == 200


def test_old_rounds_are_placed_in_a_division():
    """Rounds saved before divisions existed go to the division their title names."""
    import practice
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "old.db")
    con = sqlite3.connect(path)
    con.executescript("""CREATE TABLE practice_rounds (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, filename TEXT,
      content TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, tournament TEXT NOT NULL DEFAULT '');""")
    con.execute("INSERT INTO practice_rounds (title, content, created_at, updated_at, tournament) VALUES ('Advanced — Round One', '{}', 'x', 'x', '2019 Princeton')")
    con.execute("INSERT INTO practice_rounds (title, content, created_at, updated_at) VALUES ('Week 3 practice', '{}', 'x', 'x')")
    con.commit()

    def get_db():
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        return c

    from flask import Flask
    practice.init_practice(Flask("t"), lambda: True, get_db)
    rows = sqlite3.connect(path).execute(
        "SELECT r.title, d.name FROM practice_rounds r JOIN practice_divisions d ON d.id = r.division_id ORDER BY r.id").fetchall()
    assert rows == [("Advanced — Round One", "Advanced"), ("Week 3 practice", "Novice")]


def test_pdf_page_footers_are_dropped():
    """A footer repeated under every page ("Novice — Preliminary Round One") is not part of any answer,
    and credits on the first page don't end up in the round's name."""
    from practice.importer import read_file
    pdf = open(os.path.join(os.path.dirname(__file__), "fixtures", "footer_round.pdf"), "rb").read()
    event, rounds = read_file(pdf, "footer_round.pdf")
    assert [t for t, _ in rounds] == ["Novice — Preliminary Round One"]
    qs = [i for i in rounds[0][1].items if i.kind == "question"]
    assert len(qs) == 20
    for q in qs:
        answers = ["".join(r.t for r in q.tossup.answer)] + ["".join(r.t for r in b.answer) for b in q.bonuses]
        assert answers == [f"ANSWER {q.number}", "REX"], answers
        assert "Novice" not in q.tossup.html



def test_buzz_points_follow_joins_splits_and_skips(ctx):
    """Joined words are one buzz point, a split word is several, skipped words and setup are none;
    the moderator's click names the buzz point and its number is what the standings average."""
    ab, _ = ctx
    c = client(ab, 18)
    tok = token(c)
    r = c.post("/practice/api/rounds", data={"division": "1", "file": (io.BytesIO(_round_docx()), "r.docx")},
               content_type="multipart/form-data", headers={"X-CSRFToken": tok, "Referer": "https://localhost/practice"},
               base_url="https://localhost")
    rid = r.json["id"]
    op = lambda name, **params: post(c, tok, f"/practice/api/rounds/{rid}/op", {"op": name, "params": params})
    q = c.get(f"/practice/api/rounds/{rid}", base_url="https://localhost").json["questions"][1]
    uid = q["uid"]
    assert [w["text"] for w in q["tossup"]["words"]] == ["What", "Latin", "verb", "means", "to", "love?"]
    assert q["tossup"]["buzzable"] == 6
    op("toggle_merge_next", uid=uid, word_index=4)            # "to love?" is one buzz point
    op("add_split", uid=uid, word_index=1, offset=3)          # "Lat|in" is two
    rd = op("toggle_mute", uid=uid, word_index=2).json        # "verb" can't be buzzed on
    q = next(x for x in rd["questions"] if x["uid"] == uid)
    units = [[(p["html"], p["unit"]) for p in w["pieces"]] for w in q["tossup"]["words"]]
    assert units == [[("What", 0)], [("Lat", 1), ("in", 2)], [("verb", None)], [("means", 3)], [("to", 4)], [("love?", 4)]], units
    assert q["tossup"]["buzzable"] == 5

    sid = post(c, tok, "/practice/api/sessions", {"round_id": rid, "copy_players": False}).json["id"]
    pid = post(c, tok, f"/practice/api/sessions/{sid}/players", {"action": "add", "name": "Ana"}).json["players"][0]["id"]
    ev = lambda **b: post(c, tok, f"/practice/api/sessions/{sid}/events", dict(action="add", item_uid=uid, player_id=pid, **b))
    assert ev(kind="correct", unit=5).status_code == 400, "only 5 buzz points"
    st = ev(kind="correct", unit=4).json
    e = next(x for x in st["events"] if x["kind"] == "correct")
    assert (e["position"], e["word"]) == (5, 4)
    rd = op("reset_units", uid=uid).json
    assert next(x for x in rd["questions"] if x["uid"] == uid)["tossup"]["buzzable"] == 6



def test_celerity_formula_and_printing():
    from practice import stats
    assert stats.celerity(1, 20) == 1.0
    assert stats.celerity(11, 20) == 0.5
    assert stats.celerity(20, 20) == 0.05
    assert stats.celerity(None, 20) is None and stats.celerity(3, 0) is None
    assert stats.celerity_text(1.0) == "1.000" and stats.celerity_text(0.7425) == ".743" and stats.celerity_text(None) == "–"


def test_old_buzzes_get_celerity_filled_in():
    """Buzzes saved before celerity existed get it from their round's buzz points when the site starts."""
    import practice
    from flask import Flask
    from practice.packet.models import Item, Packet, TossUp
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "old.db")
    pk = Packet(items=[Item(uid="q", kind="question", number=1, tossup=TossUp(html="Listen. Who was the first king?", preamble=1))])
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE practice_rounds (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, filename TEXT, content TEXT NOT NULL,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, tournament TEXT NOT NULL DEFAULT '', division_id INTEGER);
    CREATE TABLE practice_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, round_id INTEGER NOT NULL, name TEXT NOT NULL,
      current_uid TEXT, created_at TEXT NOT NULL);
    CREATE TABLE practice_events (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, item_uid TEXT NOT NULL,
      player_id INTEGER NOT NULL, kind TEXT NOT NULL, word INTEGER, position INTEGER, part TEXT, created_at TEXT NOT NULL);
    """)
    con.execute("INSERT INTO practice_rounds (title, content, created_at, updated_at) VALUES ('R', ?, 'x', 'x')", (pk.model_dump_json(),))
    con.execute("INSERT INTO practice_sessions (round_id, name, created_at) VALUES (1, 'S', 'x')")
    for kind, pos in (("correct", 3), ("neg", 1), ("bonus", None)):
        con.execute("INSERT INTO practice_events (session_id, item_uid, player_id, kind, position, created_at) VALUES (1, 'q', 1, ?, ?, 'x')", (kind, pos))
    con.commit()

    def get_db():
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        return c

    practice.init_practice(Flask("t2"), lambda: True, get_db)
    got = sqlite3.connect(path).execute("SELECT kind, celerity FROM practice_events ORDER BY id").fetchall()
    # "Who was the first king?" is 5 buzz points after the setup word
    assert got == [("correct", 0.6), ("neg", 1.0), ("bonus", None)], got
