"""Scoring rules and the standings sheets for practices.

Rules:
  * a correct buzz is worth 10; only one player can get a toss-up right
  * a neg is worth 0 but is counted; any number of players can neg the same toss-up
  * a bonus contribution is worth 5, at most once per player per question
  * buzz points count buzzable words only (after the setup, skipping muted words),
    starting at 1, and the average is taken over correct buzzes

One practice: `standings(players, events, packet)`.
Several practices (all-time): `combined(parts)`, where the same player is matched by name.
"""
from __future__ import annotations

from .packet.models import CATEGORIES

TOSSUP_POINTS = 10
BONUS_POINTS = 5
UNCATEGORIZED = "No category"
POINTS = {"correct": TOSSUP_POINTS, "neg": 0, "bonus": BONUS_POINTS}


def buzzable(tossup) -> list[int]:
    """Word indices a player can buzz on."""
    from .packet.prelude_html import html_to_word_count
    n = html_to_word_count(tossup.html)
    mute = set(tossup.mute or [])
    return [w for w in range(tossup.preamble, n) if w not in mute]


def buzz_position(tossup, word: int) -> int:
    """1 for the first buzzable word, 2 for the next, ... A click on setup text counts as 1."""
    return max(1, sum(1 for w in buzzable(tossup) if w <= word))


def _blank():
    return {"correct": 0, "negs": 0, "bonus": 0, "points": 0, "_bp": []}


def _finish(s):
    bp = s.pop("_bp")
    s["avg_buzz"] = round(sum(bp) / len(bp), 1) if bp else None
    return s


def _tally(row, kind, cat, position):
    for target in (row, row["by_category"].setdefault(cat, _blank())):
        target["points"] += POINTS[kind]
        if kind == "correct":
            target["correct"] += 1
            if position:
                target["_bp"].append(position)
        elif kind == "neg":
            target["negs"] += 1
        else:
            target["bonus"] += 1


def _order(r):
    return (-r["points"], -r["correct"], r["negs"], r["name"].lower())


def _categories(used):
    cats = [c for c in CATEGORIES if c in used] + sorted(c for c in used if c not in CATEGORIES and c != UNCATEGORIZED)
    if UNCATEGORIZED in used:
        cats.append(UNCATEGORIZED)
    return cats


def _records(players, events, packet):
    """Each event as (player, kind, category, position), skipping questions deleted from the round
    and players removed from the practice."""
    cat_of = {it.uid: (it.category or UNCATEGORIZED) for it in packet.items if it.kind == "question"}
    by_id = {p["id"]: p for p in players}
    for e in events:
        p = by_id.get(e["player_id"])
        cat = cat_of.get(e["item_uid"])
        if p is not None and cat is not None:
            yield p, e["kind"], cat, e.get("position")


def _table(roster, records):
    """roster: [(key, name, team)]; records: [(key, team, kind, cat, position)]."""
    used = {r[3] for r in records}
    cats = _categories(used)
    rows, teams = {}, {}
    for key, name, team in roster:
        rows.setdefault(key, dict(_blank(), key=key, name=name, team=team or "", by_category={}))
        if team:
            teams.setdefault(team, dict(_blank(), key=team, name=team, team=team, by_category={}))
    for key, team, kind, cat, pos in records:
        _tally(rows[key], kind, cat, pos)
        if team:
            _tally(teams[team], kind, cat, pos)

    def done(row):
        _finish(row)
        row["by_category"] = {c: _finish(row["by_category"].get(c, _blank())) for c in cats}
        return row

    return cats, sorted((done(r) for r in rows.values()), key=_order), sorted((done(t) for t in teams.values()), key=_order)


def standings(players: list[dict], events: list[dict], packet) -> dict:
    """players: [{id, name, team}]; events: [{player_id, item_uid, kind, position}].

    Returns {"categories": [...], "players": [row], "teams": [row]} with each row
    {id, name, team, correct, negs, bonus, points, avg_buzz, by_category: {cat: same fields}},
    sorted by points, then correct buzzes, then fewest negs."""
    roster = [(p["id"], p["name"], p.get("team") or "") for p in players]
    records = [(p["id"], p.get("team") or "", kind, cat, pos) for p, kind, cat, pos in _records(players, events, packet)]
    cats, rows, teams = _table(roster, records)
    for r in rows:
        r["id"] = r["key"]
    return {"categories": cats, "players": rows, "teams": teams}


def player_key(name: str) -> str:
    return " ".join((name or "").split()).lower()


def combined(parts: list[dict]) -> dict:
    """All-time standings over several practices.

    parts: [{"id", "name", "created_at", "round_title", "players", "events", "packet"}], oldest first.
    The same player across practices is matched by name (ignoring case); their team is the one
    from their latest practice. Returns the `standings` shape with an extra "practices" count per
    row, plus "rounds": one column per practice, and per player "by_practice": {practice id: cell}."""
    roster, records, names = {}, [], {}
    played = {}                     # key -> set of practice ids they were on the roster for
    by_practice = {}                # key -> {practice id: {points, correct, negs, bonus}}
    for part in parts:
        for p in part["players"]:
            k = player_key(p["name"])
            names[k] = p["name"]
            roster[k] = (k, p["name"], p.get("team") or "")
            played.setdefault(k, set()).add(part["id"])
            by_practice.setdefault(k, {})[part["id"]] = {"points": 0, "correct": 0, "negs": 0, "bonus": 0}
        for p, kind, cat, pos in _records(part["players"], part["events"], part["packet"]):
            k = player_key(p["name"])
            records.append((k, p.get("team") or "", kind, cat, pos))
            cell = by_practice[k][part["id"]]
            cell["points"] += POINTS[kind]
            cell[{"correct": "correct", "neg": "negs", "bonus": "bonus"}[kind]] += 1
    # a team is credited with what its members scored while on it, so a player who changed team
    # still adds to both; the roster lists teams from every practice
    team_roster = [(k, n, t) for k, n, t in roster.values()]
    extra_teams = {p.get("team") for part in parts for p in part["players"] if p.get("team")}
    cats, rows, teams = _table(team_roster + [("\0" + t, t, t) for t in extra_teams], records)
    rows = [r for r in rows if not r["key"].startswith("\0")]
    for r in rows:
        r["practices"] = len(played.get(r["key"], ()))
        r["by_practice"] = by_practice.get(r["key"], {})
    return {
        "categories": cats,
        "players": rows,
        "teams": teams,
        "rounds": [{"id": p["id"], "name": p["name"], "created_at": p["created_at"], "round_title": p["round_title"]} for p in parts],
    }
