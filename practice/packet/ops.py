from __future__ import annotations

import secrets
from typing import Callable, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .models import Bonus, Item, Packet, Prelude, Run, TossUp
from .prelude_html import (
    html_to_word_count,
    html_to_word_tokens,
    sanitize_prelude_html,
)


_OPS: dict[str, tuple[type[BaseModel], Callable[[Packet, BaseModel], Packet]]] = {}


def op(name: str, params_cls: type[BaseModel]):
    def deco(fn):
        _OPS[name] = (params_cls, fn)
        return fn
    return deco


def apply_op(packet: Packet, name: str, raw_params: dict) -> Packet:
    if name not in _OPS:
        raise ValueError(f"unknown op: {name}")
    cls, fn = _OPS[name]
    params = cls.model_validate(raw_params)
    return fn(packet, params)


def op_names() -> list[str]:
    return sorted(_OPS)


def _new_uid() -> str:
    return secrets.token_urlsafe(6)


def _find_item_index(packet: Packet, uid: str) -> int:
    for i, it in enumerate(packet.items):
        if it.uid == uid:
            return i
    raise KeyError(f"no item {uid}")


def _find_bonus(packet: Packet, uid: str) -> tuple[int, int]:
    for i, it in enumerate(packet.items):
        if it.kind != "question":
            continue
        for bi, b in enumerate(it.bonuses):
            if b.uid == uid:
                return i, bi
    raise KeyError(f"no bonus {uid}")


def _tossup_word_count(tu: TossUp) -> int:
    return html_to_word_count(tu.html)


def _bonus_word_count(b: Bonus) -> int:
    return html_to_word_count(b.html)


# ---------------------------------------------------------------- set title
class SetTitleParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str


@op("set_title", SetTitleParams)
def _set_title(packet: Packet, p: SetTitleParams) -> Packet:
    new = packet.model_copy(deep=True)
    new.title = p.title
    return new


# --------------------------------------------------- set content (undo target)
# Replace the entire packet with a previously-captured snapshot.  Used
# by the frontend's undo stack: before each mutation, the client
# records the current content; Ctrl+Z pops the latest snapshot and
# dispatches set_content to restore it.
class SetContentParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content: dict


@op("set_content", SetContentParams)
def _set_content(_packet: Packet, p: SetContentParams) -> Packet:
    return Packet.model_validate(p.content)


# ------------------------------------------------------------- edit tossup
# Full-text replacement for a tossup, driven by the contentEditable
# blur-commit in the host editor.  `html` is the sanitized b/i/u/br
# string; buzz-point annotations (preamble, mute, groups, splits) are
# shifted by the delta in tokenized word count so they continue to
# point at the right words after the edit.
class EditTossUpHtmlParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    html: str = ""
    answer: Optional[list[Run]] = None


@op("edit_tossup_html", EditTossUpHtmlParams)
def _edit_tossup_html(packet: Packet, p: EditTossUpHtmlParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    old_n = html_to_word_count(tu.html)
    tu.html = sanitize_prelude_html(p.html)
    if p.answer is not None:
        tu.answer = p.answer
    new_n = html_to_word_count(tu.html)
    if new_n != old_n:
        # Drop any buzz-point annotation that fell past the end of the
        # new word list; clear groups + splits (structural edits
        # invalidate their shape).  Preamble clamps.
        tu.mute = [m for m in tu.mute if m < new_n]
        tu.groups = []
        tu.splits = {}
        tu.preamble = max(0, min(tu.preamble, max(0, new_n - 1)))
        tu.passage = max(0, min(tu.passage, max(0, tu.preamble - tu.setup)))
    return new


# -------------------------------------------------------------- edit bonus
class EditBonusHtmlParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    label: Optional[Literal["B1", "B2", "B1&2"]] = None
    html: str = ""
    answer: Optional[list[Run]] = None


@op("edit_bonus_html", EditBonusHtmlParams)
def _edit_bonus_html(packet: Packet, p: EditBonusHtmlParams) -> Packet:
    new = packet.model_copy(deep=True)
    qi, bi = _find_bonus(new, p.uid)
    b = new.items[qi].bonuses[bi]
    if p.label is not None:
        b.label = p.label
    b.html = sanitize_prelude_html(p.html)
    if p.answer is not None:
        b.answer = p.answer
    return new


# --------------------------------------------------------------- add bonus
class AddBonusParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    question_uid: str
    label: Literal["B1", "B2", "B1&2"] = "B2"
    html: str = ""
    answer: list[Run] = Field(default_factory=list)


# Re-label a question's bonuses as B1, B2, … in order after any add or
# delete.  Preserves the combined "B1&2" marker (it's a semantic label,
# not a positional one) — questions that use it are skipped.
def _renumber_bonuses(it: Item) -> None:
    if it.kind != "question":
        return
    if any(b.label == "B1&2" for b in it.bonuses):
        return
    allowed = ("B1", "B2")
    for i, b in enumerate(it.bonuses):
        # Literal["B1", "B2", "B1&2"] caps us at 2 slots; extra bonuses
        # (edge case) keep whatever label they had.
        if i < len(allowed):
            b.label = allowed[i]  # type: ignore[assignment]


@op("add_bonus", AddBonusParams)
def _add_bonus(packet: Packet, p: AddBonusParams) -> Packet:
    new = packet.model_copy(deep=True)
    qi = _find_item_index(new, p.question_uid)
    it = new.items[qi]
    if it.kind != "question":
        raise ValueError("can only add bonuses to question items")
    b = Bonus(
        uid=_new_uid(),
        label=p.label,
        html=sanitize_prelude_html(p.html),
        answer=p.answer,
    )
    it.bonuses.append(b)
    _renumber_bonuses(it)
    return new


# ------------------------------------------------------------ delete bonus
class DeleteBonusParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str


@op("delete_bonus", DeleteBonusParams)
def _delete_bonus(packet: Packet, p: DeleteBonusParams) -> Packet:
    new = packet.model_copy(deep=True)
    qi, bi = _find_bonus(new, p.uid)
    new.items[qi].bonuses.pop(bi)
    _renumber_bonuses(new.items[qi])
    return new


# ------------------------------------------------------------ add question
# Positioning:
#   * after_uid set  → insert immediately after that item
#   * at_start=True  → insert at index 0 (used by the hover-insert slot above
#                      the first item)
#   * both unset     → append at the end (default)
class AddQuestionParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    after_uid: Optional[str] = None
    at_start: bool = False
    number: Optional[int] = None


def _renumber_items(packet: Packet) -> None:
    """Assign sequential 1..N question numbers based on position.

    Called after any op that changes item order so a question's
    number is implicitly its position (counting only question items).
    This replaces the old manual Renumber button.
    """
    n = 0
    for it in packet.items:
        if it.kind == "question":
            n += 1
            it.number = n


@op("add_question", AddQuestionParams)
def _add_question(packet: Packet, p: AddQuestionParams) -> Packet:
    new = packet.model_copy(deep=True)
    # Number is set by _renumber_items below; the explicit `p.number`
    # field is kept on the schema for backward compatibility but
    # ignored — position is the source of truth.
    #
    # Seed the question with the same shape a docx-imported question
    # has: tossup + B1 + B2 bonus blocks.  The host can delete the
    # bonuses from the UI if they're writing a tossup-only item.
    # Without this, a "+ Question" card renders only the tossup block
    # and reads as "weird / incomplete" next to imported cards.
    item = Item(
        uid=_new_uid(), kind="question", number=0,
        tossup=TossUp(),
        bonuses=[
            Bonus(uid=_new_uid(), label="B1"),
            Bonus(uid=_new_uid(), label="B2"),
        ],
    )
    if p.after_uid is not None:
        idx = _find_item_index(new, p.after_uid)
        new.items.insert(idx + 1, item)
    elif p.at_start:
        new.items.insert(0, item)
    else:
        new.items.append(item)
    _renumber_items(new)
    return new


# ---------------------------------------------------------- add score check
class AddScoreCheckParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    after_uid: Optional[str] = None
    at_start: bool = False


@op("add_score_check", AddScoreCheckParams)
def _add_score_check(packet: Packet, p: AddScoreCheckParams) -> Packet:
    new = packet.model_copy(deep=True)
    item = Item(uid=_new_uid(), kind="score_check", label="SCORE CHECK")
    if p.after_uid is not None:
        idx = _find_item_index(new, p.after_uid)
        new.items.insert(idx + 1, item)
    elif p.at_start:
        new.items.insert(0, item)
    else:
        new.items.append(item)
    _renumber_items(new)
    return new


# ------------------------------------------------------------- add prelude
class AddPreludeParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    # Preludes are "at top only" by host-UI convention; the backend
    # still accepts the standard positioning params for consistency
    # with add_question / add_score_check and in case the host moves
    # a prelude via ↑/↓ afterward.
    after_uid: Optional[str] = None
    at_start: bool = False


@op("add_prelude", AddPreludeParams)
def _add_prelude(packet: Packet, p: AddPreludeParams) -> Packet:
    new = packet.model_copy(deep=True)
    item = Item(
        uid=_new_uid(),
        kind="prelude",
        prelude=Prelude(html=""),
    )
    if p.after_uid is not None:
        idx = _find_item_index(new, p.after_uid)
        new.items.insert(idx + 1, item)
    elif p.at_start:
        new.items.insert(0, item)
    else:
        new.items.append(item)
    _renumber_items(new)
    return new


# ----------------------------------------------------------- edit prelude
class EditPreludeParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    # Raw HTML from the contentEditable; sanitized here before storage
    # so moderator-side renderers can trust it.
    html: str = ""


@op("edit_prelude", EditPreludeParams)
def _edit_prelude(packet: Packet, p: EditPreludeParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "prelude":
        raise ValueError(f"item {p.uid} is not a prelude")
    it.prelude = Prelude(html=sanitize_prelude_html(p.html))
    return new


# ------------------------------------------------------------- delete item
class DeleteItemParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str


@op("delete_item", DeleteItemParams)
def _delete_item(packet: Packet, p: DeleteItemParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    new.items.pop(idx)
    _renumber_items(new)
    return new


# --------------------------------------------------------------- move item
class MoveItemParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    direction: Literal["up", "down"]


@op("move_item", MoveItemParams)
def _move_item(packet: Packet, p: MoveItemParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    j = idx - 1 if p.direction == "up" else idx + 1
    if 0 <= j < len(new.items):
        new.items[idx], new.items[j] = new.items[j], new.items[idx]
    _renumber_items(new)
    return new


# --------------------------------------------------------------- renumber
class RenumberParams(BaseModel):
    model_config = ConfigDict(extra="ignore")


@op("renumber", RenumberParams)
def _renumber(packet: Packet, p: RenumberParams) -> Packet:
    # Kept for backward compatibility — structural ops auto-renumber
    # now, so this is a no-op in the common case.  Still useful if
    # someone imported a packet with hand-assigned numbers and wants
    # to normalize.
    new = packet.model_copy(deep=True)
    _renumber_items(new)
    return new


# ------------------------------------------------------------ set category
class SetCategoryParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    category: Optional[str] = None


@op("set_category", SetCategoryParams)
def _set_category(packet: Packet, p: SetCategoryParams) -> Packet:
    from .models import CATEGORIES
    new = packet.model_copy(deep=True)
    it = new.items[_find_item_index(new, p.uid)]
    if it.kind != "question":
        raise ValueError(f"item {p.uid} is not a question")
    cat = (p.category or "").strip()
    if cat and cat not in CATEGORIES and cat != it.category:  # a header from an uploaded document may be any wording
        raise ValueError("Unknown category.")
    it.category = cat or None
    return new


# ---------------------------------------------------------------- set note
class SetNoteParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    where: Literal["before", "after"]
    text: Optional[str] = Field(default=None, max_length=600)


@op("set_note", SetNoteParams)
def _set_note(packet: Packet, p: SetNoteParams) -> Packet:
    new = packet.model_copy(deep=True)
    it = new.items[_find_item_index(new, p.uid)]
    if it.kind != "question":
        raise ValueError(f"item {p.uid} is not a question")
    text = " ".join((p.text or "").split())
    setattr(it, "note_before" if p.where == "before" else "note_after", text or None)
    return new


# --------------------------------------------------------------- set start
class SetStartParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_index: int = Field(ge=0)


def _absorb_leading_muted(tu: TossUp) -> None:
    """Advance the preamble past any contiguous muted words at the
    leading edge of the buzzable region.

    Muted words at the very start of the buzzable region are
    indistinguishable from preamble — the player can't buzz on them
    either way.  Rather than carry that redundant state (which also
    makes the UI render a "buzz point 1" that nobody can actually
    buzz on), we collapse them into the preamble.  Call this after
    any op that touches `preamble` or `mute`.
    """
    mute = set(tu.mute)
    n = _tossup_word_count(tu)
    while tu.preamble < n and tu.preamble in mute:
        mute.discard(tu.preamble)
        tu.preamble += 1
    tu.mute = sorted(mute)


@op("set_start", SetStartParams)
def _set_start(packet: Packet, p: SetStartParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    n = _tossup_word_count(it.tossup)
    it.tossup.preamble = max(0, min(p.word_index, max(0, n - 1)))
    # NOTE: deliberately no _absorb_leading_muted here — set_start is
    # an explicit user gesture (drag the | bar).  If it absorbed
    # muted words at the new edge, the user couldn't ever drag the
    # bar earlier past a muted range: the absorber would snap it
    # right back.  Muted entries that happen to sit at or after the
    # new preamble are kept as-is (visible as italic/grey, not
    # buzzable).  The absorber still runs on toggle_mute / set_mute
    # so NEW mutes at the edge collapse into preamble as intended.
    return new


# ------------------------------------------------------------- toggle mute
class ToggleMuteParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_index: int = Field(ge=0)


@op("toggle_mute", ToggleMuteParams)
def _toggle_mute(packet: Packet, p: ToggleMuteParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    if not (tu.preamble <= p.word_index < _tossup_word_count(tu)):
        raise ValueError("word is not part of the buzzable region")
    mute = set(tu.mute)
    mute.symmetric_difference_update({p.word_index})
    tu.mute = sorted(mute)
    _absorb_leading_muted(tu)
    return new


# -------------------------------------------------------------- set mute (batch)
# Atomic multi-word mute/unmute.  The host selects a range and picks
# Mute or Unmute; we send one op with the whole list instead of N racing
# toggle_mute requests (which the old implementation did — only the last
# response actually landed on the client, so N-1 toggles got dropped).
class SetMuteParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_indices: List[int]
    muted: bool


@op("set_mute", SetMuteParams)
def _set_mute(packet: Packet, p: SetMuteParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    mute = set(tu.mute)
    total = _tossup_word_count(tu)
    for wi in p.word_indices:
        if not (tu.preamble <= wi < total):
            # Skip words outside the buzzable region (preamble / past end)
            # silently — they were never mutable in the first place.
            continue
        if p.muted:
            mute.add(wi)
        else:
            mute.discard(wi)
    tu.mute = sorted(mute)
    _absorb_leading_muted(tu)
    return new


# -------------------------------------------------------------- add split
class AddSplitParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_index: int = Field(ge=0)
    offset: int = Field(gt=0)


@op("add_split", AddSplitParams)
def _add_split(packet: Packet, p: AddSplitParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    tokens = html_to_word_tokens(tu.html)
    if not 0 <= p.word_index < len(tokens):
        raise ValueError("no such word")
    word_text = tokens[p.word_index]
    if not 0 < p.offset < len(word_text):
        raise ValueError("split offset out of range")
    key = str(p.word_index)
    splits = dict(tu.splits)
    offs = sorted({*(splits.get(key, [])), p.offset})
    splits[key] = offs
    tu.splits = splits
    tu.groups = [g for g in tu.groups if not (g[0] <= p.word_index <= g[1])]
    return new


# ------------------------------------------------------------ remove split
class RemoveSplitParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_index: int = Field(ge=0)


@op("remove_split", RemoveSplitParams)
def _remove_split(packet: Packet, p: RemoveSplitParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    key = str(p.word_index)
    splits = dict(tu.splits)
    splits.pop(key, None)
    tu.splits = splits
    return new


# ---------------------------------------------------- remove one split
# Removes ONE character offset from a word's splits list (vs
# `remove_split` which removes every split for the word).  Used by the
# hover-+ merge button between two in-word buzz-point segments.
class RemoveSplitAtParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_index: int = Field(ge=0)
    offset: int = Field(gt=0)


@op("remove_split_at", RemoveSplitAtParams)
def _remove_split_at(packet: Packet, p: RemoveSplitAtParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    key = str(p.word_index)
    splits = dict(tu.splits)
    if key not in splits:
        return new
    remaining = [o for o in splits[key] if o != p.offset]
    if remaining:
        splits[key] = remaining
    else:
        del splits[key]
    tu.splits = splits
    return new


# ------------------------------------------------------------ edit answer
# Replace the tossup answer runs without touching the tossup text.
class EditAnswerParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    answer: list[Run] = Field(default_factory=list)


@op("edit_answer", EditAnswerParams)
def _edit_answer(packet: Packet, p: EditAnswerParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    it.tossup.answer = list(p.answer)
    return new


# -------------------------------------------------- edit bonus answer
class EditBonusAnswerParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str  # bonus uid
    answer: list[Run] = Field(default_factory=list)


@op("edit_bonus_answer", EditBonusAnswerParams)
def _edit_bonus_answer(packet: Packet, p: EditBonusAnswerParams) -> Packet:
    new = packet.model_copy(deep=True)
    qi, bi = _find_bonus(new, p.uid)
    new.items[qi].bonuses[bi].answer = list(p.answer)
    return new


# ------------------------------------------------------- toggle merge next
# Toggle whether `word_index` and `word_index + 1` form a single buzz unit.
# `TossUp.groups` holds non-overlapping [start, end] inclusive ranges; each
# range counts as ONE buzz point.  Single-word "groups" are redundant and
# never persisted.
class ToggleMergeNextParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str
    word_index: int = Field(ge=0)


def _group_containing(groups: list[list[int]], i: int) -> Optional[int]:
    for gi, (s, e) in enumerate(groups):
        if s <= i <= e:
            return gi
    return None


def _normalize_groups(groups: list[list[int]]) -> list[list[int]]:
    """Return a sorted list of groups, dropping single-word ones and
    coalescing only on genuine overlap.  Two abutting groups like [0,2] and
    [3,4] are intentionally left distinct — the gap between them is a buzz
    boundary the host explicitly chose."""
    ranges = sorted([s, e] for s, e in groups if e > s)
    merged: list[list[int]] = []
    for s, e in ranges:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


@op("toggle_merge_next", ToggleMergeNextParams)
def _toggle_merge_next(packet: Packet, p: ToggleMergeNextParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    tu = it.tossup
    i = p.word_index
    if not 0 <= i < _tossup_word_count(tu) - 1:
        raise ValueError("no next word to merge with")
    groups = [list(g) for g in tu.groups]
    gi = _group_containing(groups, i)
    gj = _group_containing(groups, i + 1)
    if gi is not None and gi == gj:
        # Same group — split it at the i | i+1 boundary.
        s, e = groups[gi]
        left = [s, i]
        right = [i + 1, e]
        groups.pop(gi)
        for part in (left, right):
            if part[1] > part[0]:  # drop single-word remnants
                groups.append(part)
    else:
        # Merge whatever groups contain i and i+1 (if any) into a single span.
        s = groups[gi][0] if gi is not None else i
        e = groups[gj][1] if gj is not None else i + 1
        to_drop = sorted({x for x in (gi, gj) if x is not None}, reverse=True)
        for x in to_drop:
            groups.pop(x)
        groups.append([s, e])
    tu.groups = _normalize_groups(groups)
    return new


# ------------------------------------------------------------- reset units
class ResetUnitsParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    uid: str


@op("reset_units", ResetUnitsParams)
def _reset_units(packet: Packet, p: ResetUnitsParams) -> Packet:
    new = packet.model_copy(deep=True)
    idx = _find_item_index(new, p.uid)
    it = new.items[idx]
    if it.kind != "question" or it.tossup is None:
        raise ValueError(f"item {p.uid} is not a question with a toss-up")
    it.tossup.groups = []
    it.tossup.splits = {}
    it.tossup.mute = []
    return new
