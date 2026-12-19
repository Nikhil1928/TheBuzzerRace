import os, sys, sqlite3, tempfile, re, json
from unittest import mock

tmp = tempfile.mkdtemp()
DB = os.path.join(tmp, "quiz.db")
os.environ["QUIZ_DB_PATH"] = DB
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repo root
sys.path.insert(0, APP_DIR)

con = sqlite3.connect(DB)
con.executescript("""
CREATE TABLE "scores" ("user_id" INTEGER, "username" TEXT, "score" INTEGER, "difficulty" TEXT, week TEXT);
CREATE TABLE "users" ("id" INTEGER, "username" TEXT, "password_hash" TEXT, "level" TEXT, "email" TEXT,
  "email_verified" INTEGER DEFAULT 0, "reset_token" TEXT, "reset_token_expiry" TEXT, PRIMARY KEY("id" AUTOINCREMENT));
CREATE TABLE "questions" ("question" TEXT, "answer" TEXT, "difficulty" TEXT, "week" INTEGER, "series" TEXT);
""")
con.commit()

import appbackend as ab
app = ab.app
app.config.update(TESTING=True, WTF_CSRF_ENABLED=True, SESSION_COOKIE_SECURE=False, RATELIMIT_ENABLED=False)
ab.limiter.enabled = False
ab.app.extensions["mail"].suppress = True   # level emails go through mail.connect(); never reach a real server
W = ab.get_current_week()
for i in range(10):
    con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES (?,?,?,?,?)", (f"Question {i} words here", "Answer", "novice", W, "main"))
for i in range(5):
    con.execute("INSERT INTO questions (question, answer, difficulty, week, series) VALUES (?,?,?,?,?)", (f"TB {i}", "Answer", "novice", W, "tiebreaker"))
con.commit()

sent = []
def fake_send(msg): sent.append(msg)
ok = 0
def check(cond, label):
    global ok
    assert cond, label
    ok += 1
    print("PASS", label)

with mock.patch.object(ab.mail, "send", side_effect=fake_send):
    c = app.test_client(); c.environ_base["wsgi.url_scheme"] = "https"
    base = {"base_url": "https://localhost"}

    # bad word filter
    check(not ab.contains_bad_word("ClassAct"), "class allowed")
    check(not ab.contains_bad_word("skillz"), "skill allowed")
    check(not ab.contains_bad_word("grape_juice"), "grape allowed")
    check(ab.contains_bad_word("big_ass"), "big_ass blocked")
    check(ab.contains_bad_word("slut99"), "slut blocked (was missed before)")
    check(ab.contains_bad_word("sh1t"), "leet blocked")

    # register: bad json, short pw
    r = c.post("/register", data="nope", content_type="application/json", **base)
    check(r.status_code == 400, "register bad JSON -> 400 not 500")
    r = c.post("/register", json={"username": "alice", "password": "123", "email": "a@b.com", "level": "Novice"}, **base)
    check(r.status_code == 400 and "6" in r.json["message"], "short password rejected")
    # mail failure keeps the account, flagged for the admin page
    with mock.patch.object(ab.mail, "send", side_effect=RuntimeError("smtp down")):
        r = c.post("/register", json={"username": "alice", "password": "secret1", "email": "a@b.com", "level": "Novice"}, **base)
    check(r.status_code == 200 and r.json.get("email_sent") is False and "couldn't send" in r.json["message"], "mail failure reported to the player: %s" % r.json)
    row = sqlite3.connect(DB).execute("select email_verified, email_error from users where username='alice'").fetchone()
    check(row and row[0] == 0 and row[1], "account kept, unconfirmed, with the failure recorded: %s" % (row,))

    # login before confirm: wrong pw -> 401, right pw -> 403 + resend
    r = c.post("/login", json={"username": "alice", "password": "wrong"}, **base)
    check(r.status_code == 401, "unconfirmed + wrong password doesn't reveal account")
    r = c.post("/login", json={"username": "alice", "password": "secret1"}, **base)
    check(r.status_code == 403 and len(sent) == 1, "unconfirmed login resends confirmation")
    check(sqlite3.connect(DB).execute("select email_error from users where username='alice'").fetchone()[0] is None, "a successful send clears the failure flag")
    m = sent[-1]
    check(m.subject == "Confirm your Buzzer Race account" and m.body.startswith("Salve alice,") and m.body.rstrip().endswith("TBR"), "confirmation wording: %r" % m.body)
    check(m.sender == "The Buzzer Race <no-reply@thebuzzerrace.com>", "sender shows the site name: %s" % m.sender)
    r = c.post("/login", json={"username": "alice", "password": "secret1"}, **base)
    check(r.status_code == 403 and len(sent) == 2, "each unconfirmed login sends a fresh link")
    token = re.search(r"confirm_email/(\S+)", sent[-1].body).group(1)
    r = c.get(f"/confirm_email/{token}", **base)
    check(r.status_code == 302, "confirm works")
    r = c.post("/login", data="x", content_type="application/json", **base)
    check(r.status_code == 401, "login bad JSON doesn't crash")

    # unauth game blocked
    r = c.post("/game/start", json={"difficulty": "novice"}, **base)
    check(r.status_code in (400, 401), "game needs login")
    check(c.get(f"/questions?week={W}&difficulty=novice", **base).status_code == 404, "old /questions endpoint (with answers) is gone")

    r = c.post("/login", json={"username": "alice", "password": "secret1"}, **base)
    check(r.status_code == 200, "login ok")
    r = c.get("/current_week", **base)
    check(r.json["available"] == ["novice"], "current_week reports available levels")

    html = c.get("/game", **base).get_data(as_text=True)
    csrf = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
    h = {"X-CSRFToken": csrf, "Referer": "https://localhost/game"}
    P = lambda url, body: c.post(url, json=body, headers=h, **base)

    r = P("/game/start", {"difficulty": "advanced"})
    check(r.status_code == 404, "no questions -> 404")
    r = P("/game/start", {"difficulty": "novice"})
    g = r.json["game_id"]
    check(r.json["main_count"] == 10 and r.json["tiebreaker_count"] == 5, "game started")
    check("Answer" not in r.get_data(as_text=True), "start response has no answers")

    clock = [1000.0]
    with mock.patch.object(ab, "now", side_effect=lambda: clock[0]):
        r = P("/game/next", {"game_id": g})
        check(r.json["number"] == 1 and "Answer" not in r.get_data(as_text=True), "question served without answer")
        r = P("/game/answer", {"game_id": g, "answer": "Answer"})
        check(r.status_code == 409, "can't answer without buzzing")
        # cheat: claim buzz at word 0 after 3s (should be pulled to estimate - slack)
        clock[0] += 3.0
        r = P("/game/buzz", {"game_id": g, "buzz_index": 0})
        check(r.json["buzz_index"] == 3, "buzz index can't be claimed far earlier than real time (got %s)" % r.json["buzz_index"])
        r = P("/game/answer", {"game_id": g, "answer": "answer"})
        check(r.json["correct"] and r.json["points"] == 11 and r.json["correct_answer"] == "Answer", "correct answer scored by server")
        # q2: honest early buzz
        r = P("/game/next", {"game_id": g}); clock[0] += 0.4
        r = P("/game/buzz", {"game_id": g, "buzz_index": 0})
        r = P("/game/answer", {"game_id": g, "answer": "wrong"})
        check(not r.json["correct"] and r.json["score"] == 11, "wrong answer no points")
        # q3: early buzz correct -> bonus
        r = P("/game/next", {"game_id": g}); clock[0] += 0.4
        P("/game/buzz", {"game_id": g, "buzz_index": 0})
        r = P("/game/answer", {"game_id": g, "answer": "Answer"})
        check(r.json["points"] == 15, "early buzz bonus")
        # q4: answer too slow
        P("/game/next", {"game_id": g}); clock[0] += 0.4
        P("/game/buzz", {"game_id": g, "buzz_index": 0}); clock[0] += 20
        r = P("/game/answer", {"game_id": g, "answer": "Answer"})
        check(r.json.get("late") and r.json["points"] == 0, "late answer rejected")
        # q5: skip (timer ran out) reveals answer only after
        P("/game/next", {"game_id": g})
        r = P("/game/skip", {"game_id": g})
        check(r.json["correct_answer"] == "Answer", "skip reveals answer")
        r = P("/game/buzz", {"game_id": g, "buzz_index": 0})
        check(r.status_code == 409, "can't buzz after question is over")
        # q6 served then "refresh": restart resumes and forfeits q6
        P("/game/next", {"game_id": g})
        r = P("/game/start", {"difficulty": "novice"})
        check(r.json["game_id"] == g and r.json["answered"] == 6, "refresh resumes same game, current question forfeited")
        # play out the rest by skipping
        done = None
        for _ in range(20):
            r = P("/game/next", {"game_id": g})
            if r.json.get("done"):
                done = r.json; break
            P("/game/skip", {"game_id": g})
        check(done and done["score"] == 26 and len(done["results"]) == 15, "game finished with server score 26")
        check(done["results"][0]["buzz_index"] == 3, "summary carries buzz index")
        r = P("/game/next", {"game_id": g})
        check(r.status_code == 409, "finished game can't continue")
        r = P("/game/start", {"difficulty": "novice"})
        check(r.status_code == 409, "can't replay the level this week")
    st = c.get("/round_status", **base).json["levels"][0]
    check(st["full"]["status"] == "played", "round status shows full round played")
    row = sqlite3.connect(DB).execute("select score, difficulty from scores").fetchall()
    check(row == [(26, "novice")], "score row written once: %s" % row)
    r = c.post("/game/start", json={"difficulty": "novice"}, **base)
    check(r.status_code == 400, "missing CSRF rejected")
    # another user can't touch alice's game
    c3 = app.test_client()
    check(c3.post("/game/next", json={"game_id": g}, **base).status_code in (400, 401), "other users can't use the game")

    # leaderboard
    r = c.get("/leaderboard?week=abc", **base)
    check(r.status_code == 200, "bad week no longer 500")
    r = c.get("/leaderboard_weeks", **base)
    check(r.json["weeks"][0] == W, "leaderboard weeks")

    # reset
    r = c.post("/request_reset", json={"email": "nobody@x.com"}, **base)
    check(r.status_code == 200 and len(sent) == 2, "unknown email: generic reply, no mail")
    r = c.post("/request_reset", data="", content_type="application/json", **base)
    check(r.status_code == 400, "reset with no body doesn't crash")
    r = c.post("/request_reset", json={"email": "A@B.com"}, **base)
    check(r.status_code == 200 and len(sent) == 3, "reset mail sent (case-insensitive)")
    check(sent[-1].subject == "Reset your Buzzer Race password" and sent[-1].body.startswith("Salve alice,") and "ignore this email" in sent[-1].body and sent[-1].body.rstrip().endswith("TBR"), "reset wording: %r" % sent[-1].body)
    rtoken = re.search(r"reset_page/(\S+)", sent[-1].body).group(1)
    r = c.post(f"/reset_password/{rtoken}", json={"password": "newpass1"}, **base)
    check(r.status_code == 200, "password reset")
    c2 = app.test_client()
    r = c2.post("/login", json={"username": "alice", "password": "newpass1"}, **base)
    check(r.status_code == 200, "login with new password")

    # admin page
    check(c.get("/admin/questions", **base).status_code == 404, "non-admin gets 404 on admin page")
    r = P("/admin/questions/save", {"week": W, "text": "Q\tA\tnovice\tmain"})
    check(r.status_code == 404, "non-admin can't save questions")
    check(c.get("/game", **base).get_data(as_text=True).count("Add questions") == 0, "no admin link for non-admin")
    alice_id = sqlite3.connect(DB).execute("select id from users where username='alice'").fetchone()[0]
    ab.ADMIN_USER_IDS = {alice_id}
    check(c.get("/admin/questions", **base).status_code == 200, "admin page opens for admin")
    check("Add questions" in c.get("/game", **base).get_data(as_text=True), "admin link shown to admin")
    ov = c.get("/admin/questions/overview", **base).json
    check(ov["current_week"] == W and ov["weeks"][0]["week"] == W + 1, "overview lists next week first")
    paste = "\n".join([f"Intermediate question number {i}\t{{Earth/Terra}}\tint\tmain" for i in range(3)] + ["Tie one\t4\tintermediate\ttb"])
    r = P("/admin/questions/preview", {"week": W, "text": paste + "\nbad\trow"})
    check(len(r.json["rows"]) == 4 and len(r.json["problems"]) == 1, "preview finds rows and problems")
    r = P("/admin/questions/save", {"week": W, "text": paste + "\nbad\trow"})
    check(r.status_code == 400, "save refused while problems remain")
    r = P("/admin/questions/save", {"week": W, "text": paste})
    check(r.json["saved"] == 4, "saved 4 questions")
    check(c.get("/current_week", **base).json["available"] == ["novice"], "a partly written level stays hidden from players")
    con4 = sqlite3.connect(DB)
    st = lambda: [l for l in c.get("/round_status", **base).json["levels"] if l["difficulty"] == "intermediate"][0]
    check(st()["full"]["status"] in ("no_questions", "not_allowed"), "partial full round not open: %s" % st()["full"])
    # Fill in the rest over a "second sitting": 7 more main + 4 more tiebreakers
    more = "\n".join([f"Later intermediate question {i}\tA\tint\tmain" for i in range(7)] + [f"Later tie {i}\t4\tint\ttb" for i in range(3)])
    P("/admin/questions/save", {"week": W, "text": more})
    check(c.get("/current_week", **base).json["available"] == ["novice"], "still hidden with 4 of 5 tiebreakers")
    P("/admin/questions/save", {"week": W, "text": "Last tie\t4\tint\ttb"})
    con4.execute("DELETE FROM questions WHERE rowid = (SELECT MAX(rowid) FROM questions WHERE week=? AND question LIKE 'Later intermediate%')", (W,)); con4.commit()
    check(c.get("/current_week", **base).json["available"] == ["novice"], "5/5 tiebreakers but 9 main: still hidden")
    P("/admin/questions/save", {"week": W, "text": "Later intermediate question 6\tA\tint\tmain"})
    check(c.get("/current_week", **base).json["available"] == ["novice", "intermediate"], "opens once 10 main + 5 tiebreakers are in")
    con4.execute("DELETE FROM questions WHERE week=? AND (question LIKE 'Later %' OR question = 'Last tie')", (W,)); con4.commit()
    r = P("/admin/questions/save", {"week": W, "text": paste, "replace": True})
    lst = c.get(f"/admin/questions/list?week={W}&difficulty=intermediate", **base).json["questions"]
    check(len(lst) == 4, "replace doesn't duplicate")
    r = P("/admin/questions/save", {"week": W + 3, "text": paste})
    check(c.get("/current_week", **base).json["available"] == ["novice"], "future week not live yet (and this week's intermediate is partial again)")
    r = P("/admin/questions/delete", {"week": W + 3, "difficulty": "intermediate"})
    check(r.json["deleted"] == 4, "delete week/level")
    # intermediate game uses the new questions; answers checked server-side
    r = P("/game/start", {"difficulty": "intermediate"})
    check(r.status_code == 404, "a partly written full round can't be started directly either")
    P("/admin/questions/save", {"week": W, "text": "\n".join([f"Filler intermediate {i}\t{{Earth/Terra}}\tint\tmain" for i in range(7)] + [f"Filler tie {i}\t4\tint\ttb" for i in range(4)])})
    with mock.patch.object(ab, "now", side_effect=lambda: 5000.0):
        g2 = P("/game/start", {"difficulty": "intermediate"}).json["game_id"]
        P("/game/next", {"game_id": g2}); P("/game/buzz", {"game_id": g2, "buzz_index": 0})
        r = P("/game/answer", {"game_id": g2, "answer": "terra"})
        check(r.json["correct"], "admin-added question answerable")
    ab.ADMIN_USER_IDS = {18}

    # ── Category rounds ──
    con2 = sqlite3.connect(DB)
    cols = [r[1] for r in con2.execute("PRAGMA table_info(questions)")]
    check("category" in cols, "old database upgraded with a category column")
    # advanced week W: 10 main (2 tagged mythology), 5 tiebreakers (2 tagged mythology), 1 mythology extra, 5 history extras, 5 literature extras
    for i in range(10):
        con2.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)",
                     (f"Adv main {i} words here", "Answer", "advanced", W, "main", "mythology" if i < 2 else None))
    for i in range(5):
        con2.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)",
                     (f"Adv tb {i}", "Answer", "advanced", W, "tiebreaker", "mythology" if i < 2 else None))
    for cat, n in [("mythology", 1), ("history", 5), ("literature", 5)]:
        for i in range(n):
            con2.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)",
                         (f"{cat} extra {i}", "Answer", "advanced", W, "extra", cat))
    con2.commit()
    # Two players, both Advanced
    for name in ("cat_player", "full_player"):
        con2.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?,?,?,?,1)",
                     (name, ab.generate_password_hash("secret1"), "Advanced", f"{name}@x.com"))
    con2.commit()
    def login_as(name):
        cl = app.test_client()
        cl.post("/login", json={"username": name, "password": "secret1"}, **base)
        page = cl.get("/game", **base).get_data(as_text=True)
        tok = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
        hh = {"X-CSRFToken": tok, "Referer": "https://localhost/game"}
        return cl, (lambda url, body: cl.post(url, json=body, headers=hh, **base))
    def play_all(Pf, gid):
        while True:
            n = Pf("/game/next", {"game_id": gid}).json
            if n.get("done"):
                return n
            Pf("/game/buzz", {"game_id": gid, "buzz_index": 0}); Pf("/game/answer", {"game_id": gid, "answer": "answer"})
    def statuses(cl):
        lv = [l for l in cl.get("/round_status", **base).json["levels"] if l["difficulty"] == "advanced"][0]
        return lv["full"]["status"], {c["category"]: c["status"] for c in lv["categories"]}

    cA, PA = login_as("cat_player")
    full, cats = statuses(cA)
    check(full == "open" and cats == {"mythology": "open", "history": "open", "language": "no_questions", "literature": "open"},
          "advanced: full round and 3 categories open, language has no questions (%s %s)" % (full, cats))
    nov = [l for l in cA.get("/round_status", **base).json["levels"] if l["difficulty"] == "novice"][0]
    check(nov["full"]["status"] == "not_allowed", "Advanced player can't play novice")
    with mock.patch.object(ab, "now", side_effect=lambda: 9000.0):
        g = PA("/game/start", {"difficulty": "advanced", "category": "mythology"}).json
        check(g["main_count"] == 5 and g["tiebreaker_count"] == 0 and g["category"] == "mythology",
              "mythology round = 2 tagged main + 2 tagged tiebreakers + 1 extra, no tiebreakers")
        full, cats = statuses(cA)
        check(full == "locked" and cats["mythology"] == "in_progress", "starting a category closes the full round")
        r = PA("/game/start", {"difficulty": "advanced"})
        check(r.status_code == 409 and "closed" in r.json["message"], "full round refused after a category")
        r = PA("/game/start", {"difficulty": "advanced", "category": "mythology"})
        check(r.json["game_id"] == g["game_id"], "category round resumes")
        done = play_all(PA, g["game_id"])
        check(len(done["results"]) == 5 and all(not x["tiebreaker"] for x in done["results"]), "category round is 5 questions")
        check(sum(x["question"].startswith("Adv tb") for x in done["results"]) == 2, "tagged tiebreakers play as normal questions in the category round")
        check(PA("/game/start", {"difficulty": "advanced", "category": "mythology"}).status_code == 409, "category can't be replayed")
        g2 = PA("/game/start", {"difficulty": "advanced", "category": "history"}).json
        check(g2.get("main_count") == 5, "another category still open")
        play_all(PA, g2["game_id"])
        full, cats = statuses(cA)
        check(full == "locked" and cats["mythology"] == "played" and cats["history"] == "played" and cats["literature"] == "open",
              "after two categories: full closed, literature still open")
        check(PA("/game/start", {"difficulty": "advanced", "category": "sports"}).status_code == 400, "unknown category refused")

        cB, PB = login_as("full_player")
        g3 = PB("/game/start", {"difficulty": "advanced"}).json
        check(g3["main_count"] == 10 and g3["tiebreaker_count"] == 5, "full round still 10 + 5")
        full, cats = statuses(cB)
        check(full == "in_progress" and set(cats.values()) <= {"locked", "no_questions"}, "starting the full round closes categories")
        check(PB("/game/start", {"difficulty": "advanced", "category": "history"}).status_code == 409, "category refused after full round")
        play_all(PB, g3["game_id"])

        # Category rounds open only with all 5 questions; extras loaded by mistake don't lengthen the round
        con2.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?,?,?,?,1)",
                     ("lang_player", ab.generate_password_hash("secret1"), "Advanced", "lang_player@x.com"))
        for i in range(4):
            con2.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)",
                         (f"language extra {i}", "Answer", "advanced", W, "extra", "language"))
        con2.commit()
        cL, PL = login_as("lang_player")
        check(statuses(cL)[1]["language"] == "no_questions", "4 of 5 language questions: not open yet")
        check(PL("/game/start", {"difficulty": "advanced", "category": "language"}).status_code == 404, "and can't be started")
        for i in range(4, 6):
            con2.execute("INSERT INTO questions (question, answer, difficulty, week, series, category) VALUES (?,?,?,?,?,?)",
                         (f"language extra {i}", "Answer", "advanced", W, "extra", "language"))
        con2.commit()
        check(statuses(cL)[1]["language"] == "open", "opens once 5 are in")
        gl = PL("/game/start", {"difficulty": "advanced", "category": "language"}).json
        check(gl["main_count"] == 5 and gl["tiebreaker_count"] == 0, "6 loaded by mistake: the round still plays 5")

        # Each player gets their own random order; tiebreakers still come after all main questions
        orders = []
        for name in ("shuffle_a", "shuffle_b", "shuffle_c"):
            con2.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?,?,?,?,1)",
                         (name, ab.generate_password_hash("secret1"), "Novice", f"{name}@x.com"))
            con2.commit()
            cS, PS = login_as(name)
            gs = PS("/game/start", {"difficulty": "novice"}).json
            qs = json.loads(con2.execute("SELECT questions FROM games WHERE id = ?", (gs["game_id"],)).fetchone()[0])
            check([q["tb"] for q in qs] == [False] * gs["main_count"] + [True] * gs["tiebreaker_count"], "tiebreakers after main questions")
            orders.append([q["q"] for q in qs])
        uploaded = [q for (q,) in con2.execute("SELECT question FROM questions WHERE week = ? AND difficulty = 'novice' "
                                               "AND series IN ('main', 'tiebreaker') ORDER BY series = 'tiebreaker', rowid", (W,))]
        check(len({tuple(o) for o in orders}) > 1 and any(o != uploaded for o in orders),
              "question order is shuffled per player, not the upload order")

    lb_full = c.get(f"/leaderboard?week={W}", **base).json["scores"]
    lb_myth = c.get(f"/leaderboard?week={W}&category=mythology", **base).json["scores"]
    lb_lit = c.get(f"/leaderboard?week={W}&category=literature", **base).json["scores"]
    check([e["username"] for e in lb_full["advanced"]] == ["full_player"], "full-round board has only full rounds")
    check([e["username"] for e in lb_myth["advanced"]] == ["cat_player"], "mythology board has only mythology rounds")
    check(lb_lit["novice"] is None and lb_lit["advanced"] == [], "literature not offered below advanced")
    check(any(e["username"] == "alice" for e in lb_full["novice"]), "older full-round scores still on the full board")

    # Admin: category input and counts
    ab.ADMIN_USER_IDS = {alice_id}
    txt = "Q1?, A1, novice, main, mythology\nQ2?, A2, novice, extra, myth\nQ3?, A3, novice, main\nQ4?, A4, novice, tb\nQ5?, A5, novice, tb, history"
    pv = P("/admin/questions/preview", {"week": W + 4, "text": txt}).json
    check(len(pv["rows"]) == 5 and not pv["problems"], "admin: tiebreaker with a category accepted")
    check(pv["groups"][0]["categories"] == {"mythology": 2, "history": 1} and pv["groups"][0]["tiebreaker"] == 2, "tagged tiebreaker counts toward its category and the full round")
    txt = "\n".join(txt.split("\n")[:4])
    P("/admin/questions/save", {"week": W + 4, "text": txt})
    ov = c.get("/admin/questions/overview", **base).json
    wk = [w for w in ov["weeks"] if w["week"] == W + 4][0]["levels"]["novice"]
    check(wk["main"] == 2 and wk["tiebreaker"] == 1 and wk["categories"] == {"mythology": 2}, "admin overview counts full and category rounds: %s" % wk)
    lst = c.get(f"/admin/questions/list?week={W + 4}&difficulty=novice", **base).json["questions"]
    check([q["series"] for q in lst] == ["main", "main", "tiebreaker", "extra"], "admin list ordered main, tiebreaker, extra")

    # readiness: shortfalls counted across what's loaded plus what's being added
    check(wk["short"] == ["8 more main questions", "4 more tiebreakers", "History: 5 more", "Language: 5 more", "Mythology: 3 more"], "overview counts down what's still needed: %s" % wk["short"])
    empty = [w for w in ov["weeks"] if w["week"] == W + 1][0]["levels"]["advanced"]
    check(empty["short"] == ["10 more main questions", "5 more tiebreakers", "History: 5 more", "Language: 5 more", "Literature: 5 more", "Mythology: 5 more"], "empty advanced level lists everything it needs: %s" % empty["short"])
    more = "\n".join([f"M{i}?, A, novice, main" for i in range(5)] + ["Hx?, A, novice, main, history"]
                     + [f"T{i}?, A, novice, tb" for i in range(4)] + [f"My{i}?, A, novice, extra, myth" for i in range(3)])
    pv = P("/admin/questions/preview", {"week": W + 4, "text": more}).json
    g = pv["groups"][0]
    check(g["after_save"]["main"] == 8 and g["after_save"]["tiebreaker"] == 5 and g["after_save"]["categories"] == {"mythology": 5, "history": 1},
          "preview combines with what's loaded: %s" % g["after_save"])
    check(g["after_save"]["short"] == ["2 more main questions", "History: 4 more", "Language: 5 more"], "preview after-save shortfalls: %s" % g["after_save"]["short"])
    # A question can be both a main question and in a category: "already loaded" must count it once
    dbl = "\n".join([f"Dual main {i}\tA\tadv\tmain\thistory" for i in range(7)] + [f"Dual tie {i}\t4\tadv\ttb\tlanguage" for i in range(2)])
    P("/admin/questions/save", {"week": W + 30, "text": dbl})
    gd = P("/admin/questions/preview", {"week": W + 30, "text": "One more\tA\tadv\tmain\tlanguage"}).json["groups"][0]
    check(gd["already_loaded"]["total"] == 9 and gd["after_save"]["total"] == 10, "already loaded counts each question once: %s" % gd["already_loaded"])
    check(gd["total"] == 1 and gd["main"] == 1 and gd["categories"] == {"language": 1}, "preview says what's being added: %s" % {k: gd[k] for k in ("total", "main", "categories")})
    pv2 = P("/admin/questions/preview", {"week": W + 4, "text": more, "replace": True}).json
    check(pv2["groups"][0]["after_save"]["main"] == 6 and pv2["groups"][0]["after_save"]["tiebreaker"] == 4, "preview with replace ignores what's loaded")
    sv = P("/admin/questions/save", {"week": W + 4, "text": more}).json
    check(sv["status"] == "success" and sv["levels"][0]["short"] == ["2 more main questions", "History: 4 more", "Language: 5 more"], "short counts still save, and say what's missing")
    fill = "\n".join(["M8?, A, novice, main, history", "M9?, A, novice, main, history"] + [f"H{i}?, A, novice, extra, hist" for i in range(2)] + [f"L{i}?, A, novice, extra, language" for i in range(5)])
    sv = P("/admin/questions/save", {"week": W + 4, "text": fill}).json
    check(sv["levels"][0]["short"] == [], "level reads ready once 10+5 and every category is 5: %s" % sv["levels"][0])
    ov = c.get("/admin/questions/overview", **base).json
    check([w for w in ov["weeks"] if w["week"] == W + 4][0]["levels"]["novice"]["short"] == [], "overview agrees it's ready")
    # macrons and ligatures
    from answer_check import is_correct
    check(is_correct("Certāmen", "Certamen") and is_correct("certamen", "Certāmen") and is_correct("Æneas", "{Aeneas/Aenēās}"),
          "macrons and ligatures don't make an answer wrong")
    check(not is_correct("Caesar", "Cicero"), "folding accents doesn't loosen matching")
    cor = "(Gaius) (Marcius) Coriolanus"
    check(all(is_correct(a, cor) for a in ["Coriolanus", "Gaius Coriolanus", "Marcius Coriolanus", "Gaius Marcius Coriolanus"]),
          "every bracketed part is optional, anywhere in the line")
    check(not any(is_correct(a, cor) for a in ["Gaius", "Marcius", "Gaius Marcius", "Marcius Gaius Coriolanus"]),
          "the required part is still required, in the order written")
    check(is_correct("The Beatles", "(The) Beatles") and is_correct("Beatles", "(The) Beatles"), "leading optional word works")
    check(is_correct("Pacific", "Pacific (Ocean)") and is_correct("Pacific Ocean", "Pacific (Ocean)")
          and not is_correct("Ocean", "Pacific (Ocean)"), "trailing optional word unchanged")
    ij_uv_same = [("Iuno", "Juno"), ("Iulius Caesar", "Julius Caesar"), ("maior", "major"), ("eius", "ejus"), ("Troia", "Troja"),
                  ("adiungo", "adjungo"), ("coniunx", "conjunx"), ("Uergilius", "Vergilius"), ("uox", "vox"), ("nouus", "novus"),
                  ("Iuuenalis", "Juvenalis"), ("Iupiter", "{Jupiter/Zeus}")]
    check(all(is_correct(a, b) for a, b in ij_uv_same) and all(is_correct(b, a) for a, b in ij_uv_same[:-1]),
          "consonantal i/j and u/v match either way")
    ij_uv_diff = [("adjmo", "adimo"), ("audjo", "audio"), ("volvit", "voluit"), ("tenvis", "tenuis"), ("fvit", "fuit"),
                  ("jter", "iter"), ("adjit", "adiit"), ("qvis", "quis"), ("lingva", "lingua"), ("Javenalis", "Iuuenalis")]
    check(not any(is_correct(a, b) or is_correct(b, a) for a, b in ij_uv_diff), "vowel i/u never match j/v (adimo is not adjmo)")
    # Order matters: optional parts count only where the answer line puts them, and whatever the
    # player types counts, brackets included (order-free answers are written as {a and b // b and a}).
    check(all(is_correct(a, "(Gaius) Marius") for a in ["Marius", "Gaius Marius", "(Gaius) Marius"]), "optional first name, in order")
    check(not any(is_correct(a, "(Gaius) Marius") for a in ["Marius Gaius", "Marius (Gaius)", "Marius (Gaios)", "Marius (blah)"]),
          "no reversed order, no typo or extra words in brackets")
    check(is_correct("Ephialtes and Otus", "{Otus and Ephialtes // Ephialtes and Otus // Aloadae}")
          and not is_correct("Ephialtes and Otus", "Otus and Ephialtes"), "order-free only when written as alternatives")
    # A bracket joined to a word belongs to it
    check(all(is_correct(a, b) for a, b in [("horses", "horse(s)"), ("horse", "horse(s)"), ("Ovidius", "(Publius) Ovid(ius) (Naso)"),
                                             ("Publius Ovidius Naso", "(Publius) Ovid(ius) (Naso)"), ("Tarquinius Priscus", '"Tarquin(ius) Priscus"'),
                                             ("Lentulus", "Le(a)ntulus"), ("Leantulus", "Le(a)ntulus")]), "joined brackets: horse(s) accepts horses")
    check(not any(is_correct(a, b) for a, b in [("horse s", "horse(s)"), ("Ovid ius", "Ovid(ius)")]), "joined brackets aren't split off")
    check(is_correct("Tacitus", "{(Publius)/(Gaius)} (Cornelius) Tacitus") and is_correct("Gaius Tacitus", "{(Publius)/(Gaius)} (Cornelius) Tacitus"),
          "an all-bracket alternative may be left out")
    # Typos: consonants always right; vowel slips by word length (0 under 5, 1 for 5-7, 2 for 8+); language strict.
    from answer_check import is_strict
    loose_ok = [("Gaios Marius", "(Gaius) Marius"), ("Marus", "Marius"), ("Mairus", "Marius"), ("Ceasar", "Caesar"),
                ("Cicro", "Cicero"), ("Tarquinus", "Tarquinius"), ("Agamemnen", "Agamemnon"), ("Odisseus", "Odysseus"),
                ("Achillas", "Achilles"), ("Herakles", "Heracles"), ("Filippus", "Philippus"), ("Akilles", "Achilles"),
                ("Ajaks", "Ajax"), ("Kerberos", "Cerberus"), ("Herekles", "Heracles"),
                ("Galus", "Gallus"), ("Sula", "Sulla"), ("Agamemmnon", "Agamemnon"), ("Odyseus", "Odysseus"),
                ("Crasus", "Crassus"), ("Acilles", "Achilles")]
    loose_no = [("Mars", "Marius"), ("Darius", "Marius"), ("Athens", "Athena"), ("Dodo", "Dido"), ("Tarkwinius", "Tarquinius"), ("Hercules", "Heracles"), ("Hercules", "Herakles"),
                ("Heracles", "Hercules"), ("1067", "1066"), ("Marius Gaius", "(Gaius) Marius"), ("Marus Gaius", "(Gaius) Marius")]
    check(all(is_correct(a, b) for a, b in loose_ok), "vowel slips forgiven outside strict questions")
    check(not any(is_correct(a, b) for a, b in loose_no), "consonant slips, short words, order and Greek/Roman swaps never forgiven")
    check(not any(is_correct(a, b, strict=True) for a, b in loose_ok), "strict questions take no slips")
    check(is_correct("amavit", "amāvit", strict=True) and is_correct("iuvenis", "juvenis", strict=True),
          "strict still ignores macrons and i/j, u/v")
    check(not is_strict("language") and not is_strict("history") and is_strict("language", 1) and is_strict("history", 1),
          "strict only when marked")
    check(not is_correct("amare amo", "AMŌ, AMĀRE") and not is_correct("amo", "AMŌ, AMĀRE") and is_correct("amo, amare", "AMŌ, AMĀRE"),
          "principal parts: all of them, in order")
    check(app.permanent_session_lifetime.days == 30, "logins last 30 days")
    # nightly backup
    import subprocess, tempfile, glob
    bdir = tempfile.mkdtemp()
    for _ in range(2):
        out = subprocess.run([sys.executable, os.path.join(APP_DIR, "backup_db.py")], capture_output=True, text=True,
                             env={**os.environ, "QUIZ_DB_PATH": DB, "QUIZ_BACKUP_DIR": bdir})
    files = glob.glob(os.path.join(bdir, "quiz_*.db"))
    check(out.returncode == 0 and len(files) == 1, "backup writes one copy per day: %s %s" % (out.stdout, out.stderr))
    check(sqlite3.connect(files[0]).execute("select count(*) from questions").fetchone()[0] ==
          sqlite3.connect(DB).execute("select count(*) from questions").fetchone()[0], "backup copy matches the live database")
    for i in range(35):
        open(os.path.join(bdir, f"quiz_2020-01-{i:02d}.db"), "w").close()
    subprocess.run([sys.executable, os.path.join(APP_DIR, "backup_db.py")], env={**os.environ, "QUIZ_DB_PATH": DB, "QUIZ_BACKUP_DIR": bdir})
    check(len(glob.glob(os.path.join(bdir, "quiz_*.db"))) == 30, "only the latest 30 backups kept")
    from questions_io import shortfalls
    check(shortfalls({"main": 10, "tiebreaker": 5, "categories": {"history": 5, "language": 5, "mythology": 5, "literature": 6}}, "advanced") == ["Literature: 1 too many"], "too many also flagged")
    check(shortfalls({"main": 9, "tiebreaker": 5, "categories": {"history": 5, "language": 5, "mythology": 5}}, "novice") == ["1 more main question"], "singular wording")
    from questions_io import length_warnings
    lw = length_warnings([{"question": " ".join(["word"] * 60)}, {"question": " ".join(["word"] * 61)}, {"question": "x" * 361}])
    check(len(lw) == 2 and lw[0].startswith("#2: 61 words") and lw[1].startswith("#3: 1 word (361"), "long questions flagged by words or characters: %s" % lw)
    pvl = P("/admin/questions/preview", {"week": W + 9, "text": " ".join(["w"] * 70) + "?, A, novice, main"}).json
    check(pvl["long"] and pvl["long"][0].startswith("#1: 70 words") and not pvl["problems"], "preview warns about a long question without blocking it")
    ab.ADMIN_USER_IDS = {18}

    # ── Reported rulings ──
    ab.ADMIN_USER_IDS = {alice_id}
    import json as _json
    con3 = sqlite3.connect(DB)
    con3.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?,?,?,?,1)",
                 ("reporter", ab.generate_password_hash("secret1"), "Novice", "rep@x.com"))
    rep_id = con3.execute("select id from users where username='reporter'").fetchone()[0]
    qs = [{"q": "Who wrote the Aeneid for the emperor Augustus", "a": "Vergil", "tb": False},
          {"q": "Q two", "a": "Juno", "tb": False}, {"q": "Q three", "a": "Mars", "tb": False},
          {"q": "TB", "a": "Venus", "tb": True}]
    res = [{"answer": "Virgil", "correct": False, "points": 0, "buzz_index": 1},
           {"answer": "Juno", "correct": True, "points": 13, "buzz_index": 2},
           {"answer": "Unanswered", "correct": False, "points": 0, "buzz_index": None},
           {"answer": "Aphrodite", "correct": False, "points": 0, "buzz_index": 0}]
    cur3 = con3.execute("INSERT INTO games (user_id, username, week, difficulty, category, questions, main_count, pos, phase, "
                        "results, score, finished) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)",
                        (rep_id, "reporter", W - 1, "novice", None, _json.dumps(qs), 3, 3, "done", _json.dumps(res), 13))
    rep_game = cur3.lastrowid
    con3.execute("INSERT INTO scores (user_id, username, score, difficulty, week, category) VALUES (?,?,?,?,?,?)",
                 (rep_id, "reporter", 13, "novice", W - 1, None))
    con3.commit()
    check(ab.reportable(res[0]) and not ab.reportable(res[1]) and not ab.reportable(res[2]), "only typed answers marked wrong are reportable")
    cR, PR = login_as("reporter")
    r = PR("/game/report", {"game_id": rep_game, "index": 0, "note": "Virgil is the usual English spelling"})
    check(r.status_code == 200, "player reports a ruling")
    check(PR("/game/report", {"game_id": rep_game, "index": 0}).status_code == 409, "can't report the same ruling twice")
    check(PR("/game/report", {"game_id": rep_game, "index": 1}).status_code == 400, "can't report a correct answer")
    check(PR("/game/report", {"game_id": rep_game, "index": 2}).status_code == 400, "can't report an unanswered question")
    check(PR("/game/report", {"game_id": rep_game, "index": 3}).status_code == 200, "tiebreaker rulings can be reported")
    _, PA2 = login_as("cat_player")
    check(PA2("/game/report", {"game_id": rep_game, "index": 0}).status_code == 404, "can't report someone else's game")
    check(cR.get("/admin/attention", **base).status_code == 404, "players can't see the admin list")
    att = c.get("/admin/attention", **base).json
    mine = [x for x in att["reports"] if x["username"] == "reporter"]
    check(len(mine) == 2 and mine[0]["given_answer"] == "Virgil" and mine[0]["correct_answer"] == "Vergil"
          and "English spelling" in mine[0]["note"], "admin sees the report with both answers and the note")
    r = P("/admin/reports/resolve", {"id": mine[0]["id"], "accept": True}).json
    check(r["points"] == 15, "accepted: full points with the early-buzz bonus (%s)" % r)
    con3 = sqlite3.connect(DB)
    check(con3.execute("select score from games where id=?", (rep_game,)).fetchone()[0] == 28, "game score updated")
    check(con3.execute("select score from scores where user_id=?", (rep_id,)).fetchone()[0] == 28, "leaderboard score updated")
    lb = c.get(f"/leaderboard?week={W - 1}", **base).json["scores"]["novice"]
    check(any(e["username"] == "reporter" and e["score"] == 28 for e in lb), "leaderboard shows the new score")
    check(P("/admin/reports/resolve", {"id": mine[0]["id"], "accept": True}).status_code == 404, "a report can't be accepted twice")
    P("/admin/reports/resolve", {"id": mine[1]["id"], "accept": False})
    check(con3.execute("select score from scores where user_id=?", (rep_id,)).fetchone()[0] == 28, "rejecting changes nothing")
    check(not [x for x in c.get("/admin/attention", **base).json["reports"] if x["username"] == "reporter"], "handled reports leave the list")

    # ── Unconfirmed accounts ──
    sent.clear()
    r = c.post("/register", json={"username": "stuck_kid", "password": "secret1", "email": "kid@school.org", "level": "Novice"}, **base)
    stuck_id = sqlite3.connect(DB).execute("select id from users where username='stuck_kid'").fetchone()[0]
    un = [u for u in c.get("/admin/attention", **base).json["unconfirmed"] if u["username"] == "stuck_kid"]
    check(len(un) == 1 and un[0]["created_at"], "new unconfirmed account listed with its sign-up time")
    check(app.test_client().post("/login", json={"username": "stuck_kid", "password": "secret1"}, **base).status_code == 403,
          "unconfirmed account can't log in")
    sent.clear()
    check(P("/admin/accounts/resend", {"id": stuck_id}).status_code == 200 and len(sent) == 1 and "kid@school.org" in sent[0].recipients,
          "admin can resend the confirmation email")
    check(P("/admin/accounts/confirm", {"id": stuck_id}).status_code == 200, "admin confirms the account")
    check(app.test_client().post("/login", json={"username": "stuck_kid", "password": "secret1"}, **base).status_code == 200,
          "confirmed by hand: can log in")
    check(P("/admin/accounts/confirm", {"id": stuck_id}).status_code == 404, "already confirmed")

    # ── Daily email to the admin ──
    import daily_check
    con3 = sqlite3.connect(DB)
    con3.execute("INSERT INTO users (username, password_hash, level, email, email_verified, created_at) VALUES (?,?,?,?,0,?)",
                 ("old_signup", "x", "Novice", "old@school.org", "2020-01-01 00:00:00"))
    con3.execute("INSERT INTO users (username, password_hash, level, email, email_verified, created_at) VALUES (?,?,?,?,0,?)",
                 ("fresh_signup", "x", "Novice", "fresh@school.org", ab.utc_now_text()))
    con3.execute("INSERT INTO users (username, password_hash, level, email, email_verified) VALUES (?,?,?,?,0)",
                 ("undated_signup", "x", "Novice", "undated@school.org"))
    con3.execute("UPDATE reports SET alerted = 1")
    con3.commit()
    PR("/game/report", {"game_id": rep_game, "index": 2})  # rejected: not reportable
    sent.clear()
    daily_check.main()
    check(len(sent) == 1 and sent[0].recipients == ["a@b.com"], "daily check emails the admin")
    body = sent[0].body
    check("old_signup" in body and "fresh_signup" not in body and "undated_signup" not in body,
          "only accounts unconfirmed for over a day, with a known sign-up time")
    check("1 unconfirmed account" in sent[0].subject and "reported" not in sent[0].subject, "subject says what's new: %s" % sent[0].subject)
    sent.clear()
    daily_check.main()
    check(not sent, "nothing new: no email")
    con3 = sqlite3.connect(DB)
    con3.execute("DELETE FROM reports WHERE game_id = ?", (rep_game,)); con3.commit()
    PR("/game/report", {"game_id": rep_game, "index": 3, "note": "Aphrodite is the Greek name"})
    sent.clear()
    daily_check.main()
    check(len(sent) == 1 and "1 reported ruling" in sent[0].subject and "Aphrodite" in sent[0].body and "Greek name" in sent[0].body,
          "new report: emailed with the answer and the note")
    con3 = sqlite3.connect(DB)
    con3.execute("INSERT INTO users (username, password_hash, level, email, email_verified, created_at, email_error) VALUES (?,?,?,?,0,?,?)",
                 ("bounced_signup", "x", "Novice", "bounced@school.org", ab.utc_now_text(), ab.utc_now_text()))
    con3.commit()
    sent.clear()
    daily_check.main()
    check(len(sent) == 1 and "bounced_signup" in sent[0].body and "FAILED to send" in sent[0].body and "fresh_signup" not in sent[0].body,
          "a failed confirmation email is flagged the next morning, without waiting a day")
    att = c.get("/admin/attention", **base).json["unconfirmed"]
    check(att[0]["username"] == "bounced_signup" and att[0]["email_error"], "admin page lists failed emails first: %s" % att[0])
    ab.ADMIN_USER_IDS = {18}

    # logout
    r = c.post("/logout", headers=h, **base)
    check(r.status_code == 302, "logout redirects home")
    check(c.get("/session_user", **base).json["user_id"] is None, "logged out")
    for p in ["/", "/login", "/register_page", "/leaderboard_page", "/reset_page/x"]:
        check(c.get(p, **base).status_code == 200, f"page {p} renders")

# secret key persists
k1 = ab.load_secret_key()
check(k1 == ab.load_secret_key() and len(k1) == 64, "secret key stable across loads")
print(ok, "checks passed")
