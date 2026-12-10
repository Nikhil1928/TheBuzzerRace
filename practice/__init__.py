"""Practice rounds: a private, admin-only tool on The Buzzer Race.

Upload a .docx Certamen round, fix how it was parsed, then moderate a practice with it:
click the word a player buzzed on and mark it correct (10) or a neg (0, counted),
award 5 for helping on a bonus, and read the standings sheet afterwards.

Register it from appbackend.py with `init_practice(app, is_admin, get_db_connection)`.
Every page and API call 404s for anyone who isn't an admin.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from flask import (Blueprint, abort, jsonify, redirect, render_template, request,
                   session, url_for)

from . import reader, stats
from .packet import ops
from .packet.lint import lint_packet
from .packet.models import CATEGORIES, Packet
from .packet.parser import parse_docx
from .packet.prelude_html import html_to_runs
from .importer import ReadError, read_file

bp = Blueprint("practice", __name__, url_prefix="/practice")
MAX_UPLOAD = 40 * 1024 * 1024        # one upload, all files together
MAX_FILES = 30
_hooks = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS practice_rounds (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  filename TEXT,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS practice_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  round_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  current_uid TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS practice_players (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  team TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS practice_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL,
  item_uid TEXT NOT NULL,
  player_id INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('correct', 'neg', 'bonus')),
  word INTEGER,
  position INTEGER,
  part TEXT,
  celerity REAL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS practice_events_session ON practice_events (session_id);
CREATE TABLE IF NOT EXISTS practice_divisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS practice_players_session ON practice_players (session_id);
"""


def init_practice(app, is_admin, get_db):
    app.add_template_filter(stats.points_text, "pts")
    app.add_template_filter(stats.celerity_text, "cel")
    _hooks["is_admin"] = is_admin
    _hooks["db"] = get_db
    db = get_db()
    try:
        db.executescript(SCHEMA)
        cols = {r[1] for r in db.execute("PRAGMA table_info(practice_rounds)").fetchall()}
        if "tournament" not in cols:              # added with bulk upload
            db.execute("ALTER TABLE practice_rounds ADD COLUMN tournament TEXT NOT NULL DEFAULT ''")
        if "division_id" not in cols:             # added with division tabs
            db.execute("ALTER TABLE practice_rounds ADD COLUMN division_id INTEGER")
        if not db.execute("SELECT 1 FROM practice_divisions").fetchone():
            for k, name in enumerate(DEFAULT_DIVISIONS):
                db.execute("INSERT INTO practice_divisions (name, position) VALUES (?, ?)", (name, k))
        _place_unassigned(db)
        ecols = {r[1] for r in db.execute("PRAGMA table_info(practice_events)").fetchall()}
        if "part" not in ecols:                   # which bonus (B1 / B2) a bonus help is for
            db.execute("ALTER TABLE practice_events ADD COLUMN part TEXT")
        if "celerity" not in ecols:               # share of the toss-up unread at the buzz
            db.execute("ALTER TABLE practice_events ADD COLUMN celerity REAL")
        _fill_celerity(db)
        db.commit()
    finally:
        db.close()
    app.register_blueprint(bp)


DEFAULT_DIVISIONS = ("Novice", "Advanced")


def _divisions(db):
    return [dict(r) for r in db.execute("SELECT id, name, position FROM practice_divisions ORDER BY position, id").fetchall()]


def _guess_division(divs, *texts):
    """The division whose name appears in a round's title or tournament ("Advanced — Round One"), else None."""
    blob = " ".join(t or "" for t in texts).lower()
    for d in divs:
        if re.search(r"\b" + re.escape(d["name"].lower()) + r"\b", blob):
            return d["id"]
    return None


def _place_unassigned(db):
    """Rounds from before divisions existed go to the division named in their title, else the first one."""
    divs = _divisions(db)
    for r in db.execute("SELECT id, title, tournament FROM practice_rounds WHERE division_id IS NULL").fetchall():
        db.execute("UPDATE practice_rounds SET division_id = ? WHERE id = ?",
                   (_guess_division(divs, r["title"], r["tournament"]) or divs[0]["id"], r["id"]))


def _fill_celerity(db):
    """Work out celerity for buzzes recorded before it was stored, from each round's buzz points."""
    rows = db.execute(
        "SELECT e.id, e.item_uid, e.position, r.id AS rid, r.content FROM practice_events e "
        "JOIN practice_sessions s ON s.id = e.session_id JOIN practice_rounds r ON r.id = s.round_id "
        "WHERE e.celerity IS NULL AND e.kind IN ('correct', 'neg') AND e.position IS NOT NULL").fetchall()
    totals = {}
    for r in rows:
        if r["rid"] not in totals:
            try:
                pk = Packet.model_validate_json(r["content"])
            except Exception:
                totals[r["rid"]] = {}
                continue
            totals[r["rid"]] = {it.uid: reader.units(it.tossup)[1] for it in pk.items
                                if it.kind == "question" and it.tossup is not None}
        cel = stats.celerity(r["position"], totals[r["rid"]].get(r["item_uid"]))
        if cel is not None:
            db.execute("UPDATE practice_events SET celerity = ? WHERE id = ?", (cel, r["id"]))


def _load_division(db, did):
    d = db.execute("SELECT id, name, position FROM practice_divisions WHERE id = ?", (did,)).fetchone()
    if not d:
        abort(404)
    return dict(d)


def _nav(db, did, view=""):
    """What the division tabs at the top of every practice page need."""
    return {"divisions": _divisions(db), "division": _load_division(db, did), "view": view}


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _db():
    return _hooks["db"]()


@bp.before_request
def _admins_only():
    if "user_id" not in session:
        if request.path.startswith("/practice/api/"):
            return jsonify({"status": "error", "message": "Not logged in"}), 401
        return redirect(url_for("login_page"))
    if not _hooks["is_admin"]():
        abort(404)


def _err(msg, code=400):
    return jsonify({"status": "error", "message": msg}), code


def _body():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def _clean(s, limit=80):
    return " ".join(str(s or "").split())[:limit]


# ───────────── rounds ─────────────
def _load_round(db, rid):
    row = db.execute("SELECT * FROM practice_rounds WHERE id = ?", (rid,)).fetchone()
    if not row:
        abort(404)
    return row, Packet.model_validate_json(row["content"])


def _questions(packet):
    return [it for it in packet.items if it.kind == "question"]


def _item_view(it, items, idx):
    """Everything the editor and moderator screens need for one question."""
    tu = it.tossup
    pre = []
    j = idx - 1
    while j >= 0 and items[j].kind == "prelude":          # setup text placed right before the question
        pre.insert(0, items[j].prelude.html if items[j].prelude else "")
        j -= 1
    out = {
        "uid": it.uid,
        "number": it.number,
        "category": it.category or "",
        "note_before": it.note_before or "",
        "note_after": it.note_after or "",
        "preludes": pre,
        "tossup": None,
        "bonuses": [{"uid": b.uid, "label": b.label, "html": b.html, "answer": reader.runs_html(b.answer)} for b in it.bonuses],
    }
    if tu is not None:
        ws, n = reader.units(tu)
        out["tossup"] = {
            "html": tu.html,
            "answer": reader.runs_html(tu.answer),
            "preamble": tu.preamble,
            "words": ws,                       # [{br, text, pieces: [{html, unit}]}]
            "buzzable": n,
            "mute": sorted(tu.mute or []),
            "groups": [list(g) for g in (tu.groups or [])],
            "splits": {k: v for k, v in (tu.splits or {}).items()},
        }
    return out


def _round_view(packet):
    items = packet.items
    findings = [f.model_dump() for f in lint_packet(packet)]
    return {
        "title": packet.title,
        "questions": [_item_view(it, items, k) for k, it in enumerate(items) if it.kind == "question"],
        "findings": findings,
        "parse_notes": [n.model_dump() for n in packet.parse_notes],
        "categories": list(CATEGORIES),
    }


def _round_summary(row, packet):
    findings = lint_packet(packet)
    return {
        "id": row["id"],
        "title": row["title"],
        "filename": row["filename"] or "",
        "tournament": row["tournament"] if "tournament" in row.keys() else "",
        "questions": len(_questions(packet)),
        "errors": sum(1 for f in findings if f.level == "error"),
        "warnings": sum(1 for f in findings if f.level != "error"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@bp.route("")
@bp.route("/")
def index():
    db = _db()
    try:
        divs = _divisions(db)
    finally:
        db.close()
    want = session.get("practice_division")
    did = want if any(d["id"] == want for d in divs) else divs[0]["id"]
    return redirect(url_for("practice.division_page", did=did))


@bp.route("/d/<int:did>")
def division_page(did):
    db = _db()
    try:
        nav = _nav(db, did, "rounds")
    finally:
        db.close()
    session["practice_division"] = did
    return render_template("practice/index.html", nav=nav)


@bp.route("/rounds/<int:rid>/edit")
def edit_page(rid):
    db = _db()
    try:
        row, _ = _load_round(db, rid)
        nav = _nav(db, row["division_id"])
        groups = [r[0] for r in db.execute("SELECT DISTINCT tournament FROM practice_rounds WHERE tournament <> '' "
                                            "AND division_id = ? ORDER BY tournament", (row["division_id"],)).fetchall()]
    finally:
        db.close()
    return render_template("practice/editor.html", round_id=rid, title=row["title"], tournament=row["tournament"],
                           groups=groups, nav=nav)


@bp.route("/api/overview")
def api_overview():
    """Rounds and practices of one division (?division=id)."""
    try:
        did = int(request.args.get("division"))
    except (TypeError, ValueError):
        return _err("Choose a division.")
    db = _db()
    try:
        _load_division(db, did)
        rounds = []
        for row in db.execute("SELECT * FROM practice_rounds WHERE division_id = ? ORDER BY id", (did,)).fetchall():
            rounds.append(_round_summary(row, Packet.model_validate_json(row["content"])))
        sess = [dict(r) for r in db.execute(
            "SELECT s.id, s.name, s.round_id, s.created_at, r.title AS round_title, r.tournament AS tournament, "
            "(SELECT COUNT(*) FROM practice_players p WHERE p.session_id = s.id) AS players "
            "FROM practice_sessions s JOIN practice_rounds r ON r.id = s.round_id WHERE r.division_id = ? ORDER BY s.id DESC",
            (did,)).fetchall()]
    finally:
        db.close()
    return jsonify({"rounds": rounds, "sessions": sess})


@bp.route("/api/rounds", methods=["POST"])
def api_upload():
    """One or more .docx / .pdf files. A file holding several rounds becomes several rounds.
    Form fields: file (repeatable), tournament (optional group name), title (used when only one round results)."""
    if request.content_length and request.content_length > MAX_UPLOAD:
        return _err("That's too much in one go (40 MB at most). Upload the files in a few batches.", 413)
    files = [f for f in request.files.getlist("file") if f and f.filename]
    if not files:
        return _err("Choose a .docx or .pdf file.")
    if len(files) > MAX_FILES:
        return _err(f"Upload at most {MAX_FILES} files at a time.")
    tournament = _clean(request.form.get("tournament"))
    try:
        did = int(request.form.get("division"))
    except (TypeError, ValueError):
        return _err("Choose a division.")
    found, errors = [], []
    for f in files:
        fname = _clean(f.filename, 200)
        if not fname.lower().endswith((".docx", ".pdf")):
            errors.append(f"{fname}: only Word (.docx) and PDF files can be read.")
            continue
        try:
            event, rounds = read_file(f.read(), fname)
        except ReadError as e:
            errors.append(f"{fname}: {e}")
            continue
        except Exception:
            errors.append(f"{fname}: couldn't be read.")
            continue
        if not rounds:
            errors.append(f"{fname}: no questions were found. Questions should start with a number like “1.” or “TU 1:”.")
            continue
        stem = fname.rsplit(".", 1)[0]
        for title, packet in rounds:
            # a file that held a whole tournament is grouped under its name unless one was typed
            found.append((title, packet, fname, tournament or ((event or stem) if len(rounds) > 1 else "")))
    if len(found) == 1 and _clean(request.form.get("title")):
        t, p, fn, tg = found[0]
        p.title = _clean(request.form.get("title"))
        found[0] = (p.title, p, fn, tg)
    created = []
    now = _now()
    db = _db()
    try:
        _load_division(db, did)
        for title, packet, fname, group in found:
            cur = db.execute("INSERT INTO practice_rounds (title, filename, content, tournament, division_id, created_at, updated_at) "
                             "VALUES (?,?,?,?,?,?,?)", (title, fname, packet.model_dump_json(), group, did, now, now))
            created.append({"id": cur.lastrowid, "title": title, "tournament": group, "questions": len(_questions(packet)),
                            "edit_url": url_for("practice.edit_page", rid=cur.lastrowid)})
        db.commit()
    finally:
        db.close()
    if not created:
        return _err(" ".join(errors) or "Nothing could be read.")
    return jsonify({"status": "success", "rounds": created, "errors": errors,
                    "id": created[0]["id"], "edit_url": created[0]["edit_url"]})


@bp.route("/api/rounds/<int:rid>/meta", methods=["POST"])
def api_round_meta(rid):
    """{"tournament": "..."} moves a round into a group (blank takes it out); {"division": id} moves it to another division."""
    body = _body()
    db = _db()
    try:
        _load_round(db, rid)
        if "tournament" in body:
            db.execute("UPDATE practice_rounds SET tournament = ? WHERE id = ?", (_clean(body.get("tournament")), rid))
        if "division" in body:
            try:
                did = _load_division(db, int(body.get("division")))["id"]
            except (TypeError, ValueError):
                return _err("Choose a division.")
            db.execute("UPDATE practice_rounds SET division_id = ? WHERE id = ?", (did, rid))
        db.commit()
    finally:
        db.close()
    return jsonify({"status": "success"})


@bp.route("/api/rounds/<int:rid>")
def api_round(rid):
    db = _db()
    try:
        _, packet = _load_round(db, rid)
    finally:
        db.close()
    return jsonify(_round_view(packet))


@bp.route("/api/rounds/<int:rid>/op", methods=["POST"])
def api_round_op(rid):
    """Apply one janus edit operation, e.g. {"op": "edit_tossup_html", "params": {...}}.
    Answerlines may be sent as HTML in params.answer_html; they're turned into runs here."""
    body = _body()
    name = body.get("op")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    if name not in ops.op_names():
        return _err("Unknown edit.")
    if "answer_html" in params:
        params["answer"] = [r.model_dump() for r in html_to_runs(str(params.pop("answer_html") or ""))]
    db = _db()
    try:
        row, packet = _load_round(db, rid)
        try:
            packet = ops.apply_op(packet, name, params)
        except Exception as e:
            return _err(f"That edit couldn't be made: {e}")
        title = _clean(packet.title) or row["title"]
        db.execute("UPDATE practice_rounds SET content = ?, title = ?, updated_at = ? WHERE id = ?",
                   (packet.model_dump_json(), title, _now(), rid))
        db.commit()
    finally:
        db.close()
    return jsonify(_round_view(packet))


@bp.route("/api/rounds/<int:rid>/delete", methods=["POST"])
def api_round_delete(rid):
    db = _db()
    try:
        _load_round(db, rid)
        sids = [r["id"] for r in db.execute("SELECT id FROM practice_sessions WHERE round_id = ?", (rid,)).fetchall()]
        for sid in sids:
            _delete_session(db, sid)
        db.execute("DELETE FROM practice_rounds WHERE id = ?", (rid,))
        db.commit()
    finally:
        db.close()
    return jsonify({"status": "success"})


# ───────────── practice sessions ─────────────
def _load_session(db, sid):
    s = db.execute("SELECT * FROM practice_sessions WHERE id = ?", (sid,)).fetchone()
    if not s:
        abort(404)
    return s


def _delete_session(db, sid):
    for t in ("practice_events", "practice_players"):
        db.execute(f"DELETE FROM {t} WHERE session_id = ?", (sid,))
    db.execute("DELETE FROM practice_sessions WHERE id = ?", (sid,))


def _players(db, sid):
    return [dict(r) for r in db.execute(
        "SELECT id, name, team, position FROM practice_players WHERE session_id = ? ORDER BY position, id", (sid,)).fetchall()]


def _events(db, sid):
    return [dict(r) for r in db.execute(
        "SELECT id, item_uid, player_id, kind, word, position, part, celerity FROM practice_events WHERE session_id = ? ORDER BY id",
        (sid,)).fetchall()]


def _session_state(db, sid, with_round=False):
    s = _load_session(db, sid)
    _, packet = _load_round(db, s["round_id"])
    players = _players(db, sid)
    events = _events(db, sid)
    table = stats.standings(players, events, packet)
    totals = {r["id"]: {"points": r["points"], "correct": r["correct"], "negs": r["negs"], "bonus": r["bonus"],
                        "celerity": r["celerity"]} for r in table["players"]}
    out = {
        "session": {"id": s["id"], "name": s["name"], "round_id": s["round_id"], "current_uid": s["current_uid"]},
        "players": [dict(p, **totals.get(p["id"], {})) for p in players],
        "teams": [{"name": t["name"], "points": t["points"]} for t in table["teams"]],
        "events": events,
    }
    if with_round:
        out["round"] = _round_view(packet)
    return out


@bp.route("/api/sessions", methods=["POST"])
def api_session_create():
    body = _body()
    try:
        rid = int(body.get("round_id"))
    except (TypeError, ValueError):
        return _err("Choose a round.")
    name = _clean(body.get("name")) or "Practice " + datetime.now().strftime("%b %d, %Y")
    db = _db()
    try:
        _, packet = _load_round(db, rid)
        qs = _questions(packet)
        cur = db.execute("INSERT INTO practice_sessions (round_id, name, current_uid, created_at) VALUES (?,?,?,?)",
                         (rid, name, qs[0].uid if qs else None, _now()))
        sid = cur.lastrowid
        # carry the roster over from the last practice so the same group doesn't retype names
        last = db.execute("SELECT s.id FROM practice_sessions s JOIN practice_rounds r ON r.id = s.round_id "
                          "WHERE s.id <> ? AND r.division_id = (SELECT division_id FROM practice_rounds WHERE id = ?) "
                          "ORDER BY s.id DESC LIMIT 1", (sid, rid)).fetchone()
        if body.get("copy_players", True) and last:
            for p in _players(db, last["id"]):
                db.execute("INSERT INTO practice_players (session_id, name, team, position) VALUES (?,?,?,?)",
                           (sid, p["name"], p["team"], p["position"]))
        db.commit()
    finally:
        db.close()
    return jsonify({"status": "success", "id": sid, "url": url_for("practice.play_page", sid=sid)})


@bp.route("/sessions/<int:sid>")
def play_page(sid):
    db = _db()
    try:
        s = _load_session(db, sid)
        row, _ = _load_round(db, s["round_id"])
        nav = _nav(db, row["division_id"])
    finally:
        db.close()
    return render_template("practice/play.html", session_id=sid, name=s["name"], round_id=s["round_id"], nav=nav)


@bp.route("/sessions/<int:sid>/standings")
def standings_page(sid):
    db = _db()
    try:
        s = _load_session(db, sid)
        row, packet = _load_round(db, s["round_id"])
        table = stats.standings(_players(db, sid), _events(db, sid), packet)
        nav = _nav(db, row["division_id"])
    finally:
        db.close()
    return render_template("practice/standings.html", s=s, round_title=row["title"], table=table, nav=nav)


@bp.route("/standings")
def all_time_redirect():
    db = _db()
    try:
        divs = _divisions(db)
    finally:
        db.close()
    want = session.get("practice_division")
    did = want if any(d["id"] == want for d in divs) else divs[0]["id"]
    return redirect(url_for("practice.all_time_page", did=did))


@bp.route("/d/<int:did>/standings")
def all_time_page(did):
    """A division's practices added up, plus each player's result practice by practice.
    ?ids=3,5,8 limits it to those practices."""
    db = _db()
    try:
        nav = _nav(db, did, "standings")
        sessions = [dict(r) for r in db.execute(
            "SELECT s.id, s.name, s.created_at, s.round_id, r.title AS round_title, r.content "
            "FROM practice_sessions s JOIN practice_rounds r ON r.id = s.round_id WHERE r.division_id = ? ORDER BY s.id",
            (did,)).fetchall()]
        wanted = {int(x) for arg in request.args.getlist("ids") for x in arg.split(",") if x.strip().isdigit()}
        chosen = [s for s in sessions if not wanted or s["id"] in wanted]
        packets = {}
        parts = []
        for s in chosen:
            if s["round_id"] not in packets:
                packets[s["round_id"]] = Packet.model_validate_json(s["content"])
            parts.append({"id": s["id"], "name": s["name"], "created_at": s["created_at"], "round_title": s["round_title"],
                          "players": _players(db, s["id"]), "events": _events(db, s["id"]), "packet": packets[s["round_id"]]})
    finally:
        db.close()
    table = stats.combined(parts)
    session["practice_division"] = did
    return render_template("practice/all_time.html", table=table, sessions=sessions,
                           chosen={s["id"] for s in chosen}, filtered=bool(wanted), nav=nav)


@bp.route("/api/divisions", methods=["POST"])
def api_divisions():
    """{"action": "add", "name"} | {"action": "rename", "id", "name"} | {"action": "delete", "id"} (only when empty)."""
    body = _body()
    action = body.get("action")
    db = _db()
    try:
        divs = _divisions(db)
        name = _clean(body.get("name"), 40)
        if action in ("add", "rename"):
            if not name:
                return _err("Type a name.")
            if any(d["name"].lower() == name.lower() and d["id"] != body.get("id") for d in divs):
                return _err(f"There's already a {name} division.")
        if action == "add":
            cur = db.execute("INSERT INTO practice_divisions (name, position) VALUES (?, ?)",
                             (name, max([d["position"] for d in divs] + [0]) + 1))
            did = cur.lastrowid
        elif action in ("rename", "delete"):
            try:
                did = _load_division(db, int(body.get("id")))["id"]
            except (TypeError, ValueError):
                return _err("Unknown division.")
            if action == "rename":
                db.execute("UPDATE practice_divisions SET name = ? WHERE id = ?", (name, did))
            else:
                if db.execute("SELECT 1 FROM practice_rounds WHERE division_id = ?", (did,)).fetchone():
                    return _err("Move or delete this division's rounds first.")
                if len(divs) == 1:
                    return _err("Keep at least one division.")
                db.execute("DELETE FROM practice_divisions WHERE id = ?", (did,))
                did = next(d["id"] for d in divs if d["id"] != did)
        else:
            return _err("Unknown action.")
        db.commit()
    finally:
        db.close()
    return jsonify({"status": "success", "id": did, "url": url_for("practice.division_page", did=did)})


@bp.route("/api/sessions/<int:sid>")
def api_session(sid):
    db = _db()
    try:
        return jsonify(_session_state(db, sid, with_round=True))
    finally:
        db.close()


@bp.route("/api/sessions/<int:sid>/update", methods=["POST"])
def api_session_update(sid):
    body = _body()
    db = _db()
    try:
        _load_session(db, sid)
        if "name" in body and _clean(body["name"]):
            db.execute("UPDATE practice_sessions SET name = ? WHERE id = ?", (_clean(body["name"]), sid))
        if "current_uid" in body:
            db.execute("UPDATE practice_sessions SET current_uid = ? WHERE id = ?", (str(body["current_uid"])[:40], sid))
        db.commit()
    finally:
        db.close()
    return jsonify({"status": "success"})


@bp.route("/api/sessions/<int:sid>/delete", methods=["POST"])
def api_session_delete(sid):
    db = _db()
    try:
        _load_session(db, sid)
        _delete_session(db, sid)
        db.commit()
    finally:
        db.close()
    return jsonify({"status": "success"})


@bp.route("/api/sessions/<int:sid>/players", methods=["POST"])
def api_players(sid):
    """{"action": "add", "name", "team"} | {"action": "edit", "id", "name", "team"} | {"action": "remove", "id"}"""
    body = _body()
    action = body.get("action")
    db = _db()
    try:
        _load_session(db, sid)
        if action == "add":
            name = _clean(body.get("name"), 40)
            if not name:
                return _err("Type a name.")
            if any(p["name"].lower() == name.lower() for p in _players(db, sid)):
                return _err(f"{name} is already playing.")
            pos = db.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM practice_players WHERE session_id = ?", (sid,)).fetchone()[0]
            db.execute("INSERT INTO practice_players (session_id, name, team, position) VALUES (?,?,?,?)",
                       (sid, name, _clean(body.get("team"), 40), pos))
        elif action in ("edit", "remove"):
            try:
                pid = int(body.get("id"))
            except (TypeError, ValueError):
                return _err("Unknown player.")
            if not db.execute("SELECT 1 FROM practice_players WHERE id = ? AND session_id = ?", (pid, sid)).fetchone():
                return _err("Unknown player.", 404)
            if action == "edit":
                name = _clean(body.get("name"), 40)
                if not name:
                    return _err("Type a name.")
                db.execute("UPDATE practice_players SET name = ?, team = ? WHERE id = ?", (name, _clean(body.get("team"), 40), pid))
            else:
                db.execute("DELETE FROM practice_events WHERE player_id = ? AND session_id = ?", (pid, sid))
                db.execute("DELETE FROM practice_players WHERE id = ?", (pid,))
        else:
            return _err("Unknown action.")
        db.commit()
        return jsonify(_session_state(db, sid))
    finally:
        db.close()


@bp.route("/api/sessions/<int:sid>/events", methods=["POST"])
def api_event(sid):
    """Record a buzz or bonus help, or take one back.

    {"action": "add", "kind": "correct"|"neg", "item_uid", "player_id", "unit": 0-based buzz point}
    {"action": "add", "kind": "bonus", "item_uid", "player_id", "part": bonus uid}
        (toggles that player's help on that bonus; its 5 points are shared by everyone who helped)
    {"action": "remove", "id"}"""
    body = _body()
    db = _db()
    try:
        s = _load_session(db, sid)
        if body.get("action") == "remove":
            db.execute("DELETE FROM practice_events WHERE id = ? AND session_id = ?", (body.get("id"), sid))
            db.commit()
            return jsonify(_session_state(db, sid))
        if body.get("action") != "add":
            return _err("Unknown action.")
        kind = body.get("kind")
        if kind not in stats.POINTS:
            return _err("Unknown kind of buzz.")
        _, packet = _load_round(db, s["round_id"])
        item = next((it for it in _questions(packet) if it.uid == body.get("item_uid")), None)
        if item is None:
            return _err("That question isn't in the round any more.", 404)
        try:
            pid = int(body.get("player_id"))
        except (TypeError, ValueError):
            return _err("Choose a player.")
        if not db.execute("SELECT 1 FROM practice_players WHERE id = ? AND session_id = ?", (pid, sid)).fetchone():
            return _err("Choose a player.")
        same = "SELECT id FROM practice_events WHERE session_id = ? AND item_uid = ? AND player_id = ? AND kind = ?"
        word = position = cel = None
        part = None
        if kind == "bonus":
            part = str(body.get("part") or "")
            if not any(b.uid == part for b in item.bonuses):
                return _err("Choose which bonus they helped on.")
            first = item.bonuses[0].uid
            old = db.execute(same + " AND (part = ? OR (part IS NULL AND ? = ?))",
                             (sid, item.uid, pid, "bonus", part, part, first)).fetchone()
            if old:                                           # tapping again takes the +5 back
                db.execute("DELETE FROM practice_events WHERE id = ?", (old["id"],))
                db.commit()
                return jsonify(_session_state(db, sid))
        else:
            if item.tossup is None:
                return _err("This question has no toss-up.")
            # the moderator clicks a buzz point; "unit" is its 0-based number (see reader.units)
            ws, n = reader.units(item.tossup)
            try:
                unit = int(body.get("unit"))
            except (TypeError, ValueError):
                return _err("Click the word they buzzed on.")
            if not 0 <= unit < n:
                return _err("That isn't a word players can buzz on.")
            word = next(k for k, w in enumerate(ws) if any(p["unit"] == unit for p in w["pieces"]))
            position = unit + 1
            cel = stats.celerity(position, n)
            if kind == "correct":
                # only one person can get a toss-up right: a new correct replaces the old one,
                # and a player who is now right on it no longer has a neg on it
                db.execute("DELETE FROM practice_events WHERE session_id = ? AND item_uid = ? AND kind = 'correct'", (sid, item.uid))
                db.execute("DELETE FROM practice_events WHERE session_id = ? AND item_uid = ? AND player_id = ? AND kind = 'neg'",
                           (sid, item.uid, pid))
            else:
                db.execute("DELETE FROM practice_events WHERE session_id = ? AND item_uid = ? AND player_id = ? AND kind IN ('neg', 'correct')",
                           (sid, item.uid, pid))
        db.execute("INSERT INTO practice_events (session_id, item_uid, player_id, kind, word, position, part, celerity, created_at) "
                   "VALUES (?,?,?,?,?,?,?,?,?)", (sid, item.uid, pid, kind, word, position, part, cel, _now()))
        db.commit()
        return jsonify(_session_state(db, sid))
    finally:
        db.close()
