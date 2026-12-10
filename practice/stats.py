"""Scoring rules and the standings sheets for practices.

Rules:
  * a correct buzz is worth 10; only one player can get a toss-up right
  * a neg is worth 0 but is counted; any number of players can neg the same toss-up
  * each bonus part (B1, B2) is worth 5 (a combined "B1&2" is worth 10), shared equally by everyone
    marked as having helped on it: one helper gets all 5, two get 2.5 each, three get 1.67 each
  * celerity is the share of the toss-up still unread when a player buzzed, as in NAQT's Buzzword:
    1 - (buzz point - 1) / (buzz points in the toss-up), so 1.000 is a buzz on the first buzz point and
    close to 0 is one on the last word. It's averaged over correct buzzes, and breaks ties in points.

One practice: `standings(players, events, packet)`.
Several practices (all-time): `combined(parts)`, where the same player is matched by name.
"""
from __future__ import annotations

from .packet.models import CATEGORIES

TOSSUP_POINTS = 10
BONUS_POINTS = 5
UNCATEGORIZED = "No category"
POINTS = {"correct": TOSSUP_POINTS, "neg": 0, "bonus": BONUS_POINTS}


def buzz_count(tossup) -> int:
    """How many buzz points the toss-up has (see reader.units)."""
    from .reader import units
    return units(tossup)[1]


def celerity(position: int, total: int):
    """Share of the toss-up unread at a buzz on buzz point `position` (1-based) of `total`."""
    if not position or not total:
        return None
    return round(max(0.0, min(1.0, 1 - (position - 1) / total)), 4)


def celerity_text(x) -> str:
    """.742 the way NAQT prints it; 1.000 for a first-word buzz; "–" when there's none."""
    if x is None:
        return "–"
    return "1.000" if x >= 0.9995 else f"{x:.3f}".lstrip("0")


def _blank():
    return {"correct": 0, "negs": 0, "bonus": 0, "points": 0, "_cel": []}


def _finish(s):
    s["points"] = round(s["points"], 2)
    cel = s.pop("_cel")
    s["celerity"] = round(sum(cel) / len(cel), 4) if cel else None
    return s


def bonus_worth(label: str) -> int:
    return 2 * BONUS_POINTS if label == "B1&2" else BONUS_POINTS


def _tally(row, kind, cat, cel, points):
    for target in (row, row["by_category"].setdefault(cat, _blank())):
        target["points"] += points
        if kind == "correct":
            target["correct"] += 1
            if cel is not None:
                target["_cel"].append(cel)
        elif kind == "neg":
            target["negs"] += 1
        else:
            target["bonus"] += 1


def _order(r):
    """Points, then celerity (as Buzzword breaks ties), then fewer negs."""
    return (-r["points"], -(r["celerity"] or 0), r["negs"], r["name"].lower())


def _categories(used):
    cats = [c for c in CATEGORIES if c in used] + sorted(c for c in used if c not in CATEGORIES and c != UNCATEGORIZED)
    if UNCATEGORIZED in used:
        cats.append(UNCATEGORIZED)
    return cats


def _records(players, events, packet):
    """Each event as (player, kind, category, celerity, points), skipping questions deleted from the
    round and players removed from the practice. A bonus part's points are split among its helpers.
    Bonus help saved without a part (before B1 / B2 were separate) counts for the question's first bonus."""
    from .reader import units
    cat_of, worth, first, totals = {}, {}, {}, {}
    for it in packet.items:
        if it.kind != "question":
            continue
        cat_of[it.uid] = it.category or UNCATEGORIZED
        if it.tossup is not None:
            totals[it.uid] = units(it.tossup)[1]
        for b in it.bonuses:
            worth[(it.uid, b.uid)] = bonus_worth(b.label)
        first[it.uid] = it.bonuses[0].uid if it.bonuses else None
    by_id = {p["id"]: p for p in players}

    def part_of(e):
        return e.get("part") or first.get(e["item_uid"])

    helpers = {}
    for e in events:
        if e["kind"] == "bonus" and e["player_id"] in by_id:
            key = (e["item_uid"], part_of(e))
            helpers[key] = helpers.get(key, 0) + 1
    for e in events:
        p = by_id.get(e["player_id"])
        cat = cat_of.get(e["item_uid"])
        if p is None or cat is None:
            continue
        if e["kind"] == "bonus":
            key = (e["item_uid"], part_of(e))
            if key not in worth:                     # that bonus was deleted from the round
                continue
            pts = worth[key] / helpers[key]
        else:
            pts = POINTS[e["kind"]]
        cel = e.get("celerity")
        if cel is None and e["kind"] != "bonus":           # saved before celerity was stored
            cel = celerity(e.get("position"), totals.get(e["item_uid"]))
        yield p, e["kind"], cat, cel, pts


def points_text(x) -> str:
    """10 -> "10", 2.5 -> "2.5", 1.6666 -> "1.67"."""
    x = round(float(x or 0), 2)
    return str(int(x)) if x == int(x) else f"{x:.2f}".rstrip("0").rstrip(".")


def _table(roster, records):
    """roster: [(key, name, team)]; records: [(key, team, kind, cat, position)]."""
    used = {r[3] for r in records}
    cats = _categories(used)
    rows, teams = {}, {}
    for key, name, team in roster:
        rows.setdefault(key, dict(_blank(), key=key, name=name, team=team or "", by_category={}))
        if team:
            teams.setdefault(team, dict(_blank(), key=team, name=team, team=team, by_category={}))
    for key, team, kind, cat, pos, pts in records:
        _tally(rows[key], kind, cat, pos, pts)
        if team:
            _tally(teams[team], kind, cat, pos, pts)

    def done(row):
        _finish(row)
        row["points"] = round(row["points"], 2)
        row["by_category"] = {c: _finish(row["by_category"].get(c, _blank())) for c in cats}
        return row

    return cats, sorted((done(r) for r in rows.values()), key=_order), sorted((done(t) for t in teams.values()), key=_order)


def standings(players: list[dict], events: list[dict], packet) -> dict:
    """players: [{id, name, team}]; events: [{player_id, item_uid, kind, position}].

    Returns {"categories": [...], "players": [row], "teams": [row]} with each row
    {id, name, team, correct, negs, bonus, points, celerity, by_category: {cat: same fields}},
    sorted by points, then celerity, then fewest negs."""
    roster = [(p["id"], p["name"], p.get("team") or "") for p in players]
    records = [(p["id"], p.get("team") or "", kind, cat, pos, pts) for p, kind, cat, pos, pts in _records(players, events, packet)]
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
        for p, kind, cat, pos, pts in _records(part["players"], part["events"], part["packet"]):
            k = player_key(p["name"])
            records.append((k, p.get("team") or "", kind, cat, pos, pts))
            cell = by_practice[k][part["id"]]
            cell["points"] = round(cell["points"] + pts, 2)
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
