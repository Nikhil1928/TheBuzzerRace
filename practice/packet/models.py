"""Pydantic models for the Host-a-Tournament feature.

Everything crossing a boundary - HTTP, Postgres jsonb, docx parser output -
is typed here.  The Packet model mirrors the shape the reference parser emits
(https://github.com/Nikhil1928/CertamenPacketParser), with two changes:
  * ``splits`` keys are strings (Postgres jsonb cannot carry int keys)
  * ``groups`` entries are plain lists (jsonb has no tuples)

Use ``model_dump(mode="json")`` at the storage boundary to make these safe.

Scoring rules are standardized and no longer configurable per tournament:
  * up to 4 teams, up to 4 players per team
  * +10 per correct toss-up (no powers, no negs)
  * +5 per correct bonus part
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Standard-rules constants (shared with the frontend, kept in sync manually).
# ---------------------------------------------------------------------------

MAX_TEAMS = 4
MAX_PLAYERS_PER_TEAM = 4
TOSSUP_POINTS = 10
BONUS_POINTS = 5


# ---------------------------------------------------------------------------
# Low-level text building blocks
# ---------------------------------------------------------------------------

class Run(BaseModel):
    """One contiguous span of text with uniform formatting."""
    model_config = ConfigDict(extra="ignore")
    t: str
    b: bool = False
    i: bool = False
    u: bool = False


Word = list[Run]
"""One space-delimited word; may span multiple formatting runs mid-word."""


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------

class TossUp(BaseModel):
    """Toss-up.

    `html` is the text body as a sanitized string with inline b/i/u/br
    tags — the host editor is a contentEditable so native Cmd+B / I
    work and the browser owns selection.  Buzz-point metadata still
    uses word indices into the tokenized HTML: `preamble` is the first
    buzzable word, `mute` masks words from buzz-point enumeration,
    `groups` merges adjacent words into one buzz point, `splits`
    carries mid-word character offsets.  `breaks` is kept for
    migration of legacy packets but new HTML content expresses line
    breaks as `<br>` directly."""
    model_config = ConfigDict(extra="ignore")
    html: str = ""
    answer: list[Run] = Field(default_factory=list)
    preamble: int = 0
    setup: int = 0
    passage: int = 0
    mute: list[int] = Field(default_factory=list)
    groups: list[list[int]] = Field(default_factory=list)
    splits: dict[str, list[int]] = Field(default_factory=dict)

    @field_validator("groups")
    @classmethod
    def _groups_are_pairs(cls, v: list[list[int]]) -> list[list[int]]:
        for g in v:
            if len(g) != 2:
                raise ValueError(f"group must be [start, end], got {g}")
        return v

    @model_validator(mode="before")
    @classmethod
    def _migrate_text_to_html(cls, data):
        if isinstance(data, dict) and "html" not in data and "text" in data:
            from .prelude_html import words_to_html
            html = words_to_html(data.get("text") or [], data.get("breaks") or [])
            data = {**data, "html": html}
        return data


class Bonus(BaseModel):
    """Bonus block.

    Storage mirrors `Prelude.html`: `html` is a sanitized string with
    inline b/i/u/br tags.  Native contentEditable + execCommand drives
    the editor, so Cmd+B/Cmd+I just work and there's no run splitting
    to maintain.  Legacy packets stored `text: list[Word]` + `breaks`;
    the pre-validator below migrates them to `html` on load so saved
    rounds keep working through the schema change."""
    model_config = ConfigDict(extra="ignore")
    uid: str
    label: Literal["B1", "B2", "B1&2"]
    html: str = ""
    answer: list[Run] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _migrate_text_to_html(cls, data):
        if isinstance(data, dict) and "html" not in data and "text" in data:
            from .prelude_html import words_to_html
            html = words_to_html(data.get("text") or [], data.get("breaks") or [])
            data = {**data, "html": html}
        return data


class Prelude(BaseModel):
    """Freestanding instructional text that sits before a tossup.

    Stored as an HTML-ish string with inline `<b>`, `<i>`, `<u>`,
    `<br>` tags.  The host editor is a plain contentEditable that
    uses `document.execCommand('bold'|'italic')` — the browser owns
    the selection + formatting, so Cmd+B / Cmd+I just work the way
    they do in Google Docs and we avoid the word-index + run-split
    gymnastics the word-model version needed.

    The allowed tag set is deliberately tiny so renderers can assume
    safe HTML without a full sanitizer dependency; callers MUST pass
    strings through `sanitize_prelude_html` before trusting them."""
    model_config = ConfigDict(extra="ignore")
    html: str = ""


# Subjects an editor can tag a question with (also what replacements are matched on).
CATEGORIES = ("Language", "Mythology", "Literature", "History", "Culture/Geo/Misc.")


class Item(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    kind: Literal["question", "score_check", "prelude"]
    number: Optional[int] = None
    label: Optional[str] = None
    category: Optional[str] = None
    # Text the moderator reads aloud (or is told) around this question, e.g.
    # "Moderator says: all challenges must be resolved at this point."  Shown
    # bold, underlined and right-aligned.  Attached to the question rather than
    # being items of their own, so adding one never shifts question numbers or
    # the buzzpoints and scores already recorded against them.
    note_before: Optional[str] = None
    note_after: Optional[str] = None
    tossup: Optional[TossUp] = None
    bonuses: list[Bonus] = Field(default_factory=list)
    prelude: Optional[Prelude] = None


class ParseNote(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    uid: Optional[str] = None
    where: str
    msg: str


class LintFinding(BaseModel):
    model_config = ConfigDict(extra="ignore")
    level: Literal["error", "warn", "info"]
    code: str
    uid: Optional[str] = None
    msg: str
    # Optional location info for click-to-highlight in the editor.
    # `target` picks which field the span refers to; `span` is a
    # half-open [start, end) char range in that field's flattened
    # text (concatenated run.t across all runs/words).  `None` means
    # the finding doesn't have a precise location and clicking it
    # just scrolls to the question card.
    target: Optional[Literal["tossup_text", "tossup_answer", "bonus_text", "bonus_answer"]] = None
    span: Optional[tuple[int, int]] = None


# ---------------------------------------------------------------------------
# Packet (the top-level container stored in tournament_rounds.content)
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1


class Packet(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: int = SCHEMA_VERSION
    title: str = ""
    frontmatter: list[list[Run]] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    parse_notes: list[ParseNote] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------

class Team(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=80)
    players: list[str] = Field(default_factory=list, max_length=MAX_PLAYERS_PER_TEAM)


# ---------------------------------------------------------------------------
# API DTOs - requests/responses crossing HTTP
# ---------------------------------------------------------------------------

class TournamentCreateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)


class TournamentUpdateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)


class TournamentOut(BaseModel):
    id: int
    owner_id: int
    title: str
    description: Optional[str] = None
    status: str
    created_at: str
    updated_at: str
    archived_at: Optional[str] = None


# ---------------------------------------------------------------------------
# Divisions, tournament-level teams, rooms, game-teams join.
#
# See db/migrations/00020_rooms_and_divisions.sql for the schema.  The
# event-log mechanics (tournament_events, keyed by game_id) are unchanged;
# `games` now additionally reference a `room_id` so standings can aggregate
# across rooms within a division.
# ---------------------------------------------------------------------------

RoundKind = Literal["prelim", "semifinal", "final"]

GameStatus = Literal["scheduled", "active", "finished"]


class DivisionCreateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=120)
    advance_count: int = Field(default=9, ge=1, le=256)
    prelim_rounds: int = Field(default=3, ge=1, le=32)
    position: int = Field(default=0, ge=0)


class DivisionUpdateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    advance_count: Optional[int] = Field(default=None, ge=1, le=256)
    prelim_rounds: Optional[int] = Field(default=None, ge=1, le=32)
    position: Optional[int] = Field(default=None, ge=0)


class DivisionOut(BaseModel):
    id: int
    tournament_id: int
    name: str
    advance_count: int
    prelim_rounds: int
    position: int
    created_at: str


class TournamentTeamCreateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=120)
    letter: Optional[str] = Field(default=None, min_length=1, max_length=1)
    position: int = Field(default=0, ge=0)


class TournamentTeamUpdateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    letter: Optional[str] = Field(default=None, min_length=1, max_length=1)
    dropped: Optional[bool] = None
    position: Optional[int] = Field(default=None, ge=0)


class TournamentTeamOut(BaseModel):
    id: int
    division_id: int
    name: str
    letter: Optional[str] = None
    dropped: bool
    position: int


class RoomCreateIn(BaseModel):
    """Host creates a room for a division.  `code` is server-generated so
    the host can never pick a weak or already-taken one."""
    model_config = ConfigDict(extra="ignore")
    number: int = Field(ge=1, le=999)
    location: Optional[str] = Field(default=None, max_length=120)
    moderator_name: Optional[str] = Field(default=None, max_length=120)
    scorekeeper_name: Optional[str] = Field(default=None, max_length=120)


class RoomUpdateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    number: Optional[int] = Field(default=None, ge=1, le=999)
    location: Optional[str] = Field(default=None, max_length=120)
    moderator_name: Optional[str] = Field(default=None, max_length=120)
    scorekeeper_name: Optional[str] = Field(default=None, max_length=120)


class RoomOut(BaseModel):
    id: int
    division_id: int
    number: int
    location: Optional[str] = None
    moderator_name: Optional[str] = None
    scorekeeper_name: Optional[str] = None
    # Shown only to the owning host — never returned on the public
    # /moderate login endpoint.
    code: Optional[str] = None
    revoked: bool


class GameTeamOut(BaseModel):
    tournament_team_id: int
    position: int
    final_score: Optional[int] = None
    name: str  # denormalized from tournament_teams.name for convenience
    letter: Optional[str] = None


class RoundCreateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    round_label: str = Field(min_length=1, max_length=120)


class RoundSummaryOut(BaseModel):
    id: int
    tournament_id: int
    round_label: str
    division: Optional[str] = None
    round_number: Optional[str] = None
    # New-model fields (migration 00020).  `division_id` is the stable
    # reference; the legacy `division` text column is kept for existing
    # host-UI reads but populated from the division row going forward.
    division_id: Optional[int] = None
    round_number_int: Optional[int] = None
    kind: RoundKind = "prelim"
    status: str
    has_docx: bool
    publish_slug: Optional[str] = None
    # Host-only (never returned to the public moderator endpoint).
    publish_password: Optional[str] = None
    lint_error_count: int = 0
    lint_warn_count: int = 0
    updated_at: str


class RoundDetailOut(RoundSummaryOut):
    content: Packet
    parse_notes: list[ParseNote] = Field(default_factory=list)
    lint_report: list[LintFinding] = Field(default_factory=list)


class OpIn(BaseModel):
    """Editor op dispatched to the backend.

    ``op`` is the registered op name; ``params`` is op-specific and validated
    inside the op function with its own Pydantic model.
    """
    model_config = ConfigDict(extra="ignore")
    op: str
    params: dict[str, Any] = Field(default_factory=dict)


class GameCreateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    teams: list[Team] = Field(min_length=2, max_length=MAX_TEAMS)


class TeamsUpdateIn(BaseModel):
    """Public moderator sets/updates team names + players on the active
    game.  Must always contain the full roster, 2–MAX_TEAMS entries."""
    model_config = ConfigDict(extra="ignore")
    teams: list[Team] = Field(min_length=2, max_length=MAX_TEAMS)


class GameOut(BaseModel):
    id: int
    round_id: int
    # Legacy URL identifiers kept so existing frontend routes keep resolving.
    # The new flow derives identity from the room code (see RoomOut.code).
    moderator_token: str
    moderator_url: str
    # Room-aware fields (migration 00020).  `teams` + `final_scores` remain
    # as a convenience mirror of tournament_game_teams for in-flight games;
    # `game_teams` is the authoritative list once the room-centric API lands.
    room_id: Optional[int] = None
    status: GameStatus = "scheduled"
    teams: list[Team]
    final_scores: Optional[list[int]] = None
    game_teams: list[GameTeamOut] = Field(default_factory=list)
    revoked: bool
    started_at: str
    finished_at: Optional[str] = None


# BUZZ_POINT is written by the moderator: payload.word = the word index tapped,
# or null to clear it.  It carries no points.
EventType = Literal[
    "BUZZ_CORRECT", "BUZZ_WRONG",
    "BONUS_PART", "PROTEST", "SCORE_CHECK", "BUZZ_POINT", "KEEPER_AT",
    "RESET", "UNDO",
]


class EventIn(BaseModel):
    """One scoring event posted by the moderator."""
    model_config = ConfigDict(extra="ignore")
    seq: int = Field(ge=0)
    question_index: Optional[int] = None
    event_type: EventType
    team: Optional[int] = Field(default=None, ge=1, le=MAX_TEAMS)
    # player_slot is 1..MAX_PLAYERS_PER_TEAM within the team.
    player_slot: Optional[int] = Field(default=None, ge=1, le=MAX_PLAYERS_PER_TEAM)
    points: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)


class EventAppendIn(BaseModel):
    """An event to append: the server picks its `seq`, so a scorekeeper and a
    moderator on two devices can both write without overwriting each other."""
    model_config = ConfigDict(extra="ignore")
    question_index: Optional[int] = None
    event_type: EventType
    team: Optional[int] = Field(default=None, ge=1, le=MAX_TEAMS)
    player_slot: Optional[int] = Field(default=None, ge=1, le=MAX_PLAYERS_PER_TEAM)
    points: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)


class EventOut(EventIn):
    id: int
    game_id: int
    created_at: str


class ModeratorRoundOut(BaseModel):
    """What the public moderator URL returns - everything needed to run a
    game, nothing about the host."""
    round_id: int
    round_label: str
    tournament_title: str
    # Display metadata (optional) shown under the page title: e.g.
    # "Intermediate · Round 4".  Set by the host in the round editor.
    division: Optional[str] = None
    round_number: Optional[str] = None
    content: Packet
    game: GameOut
    events: list[EventOut]
