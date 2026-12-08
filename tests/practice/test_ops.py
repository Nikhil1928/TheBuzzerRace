"""Op-level regression tests after the HTML-string storage refactor.

Tossups + bonuses now store body text as a sanitized HTML string in
`.html` (b/i/u/br inline-only).  Buzz-point annotations (preamble,
mute, groups, splits) still reference word indices into the tokenized
text, so the ops that read word counts now go through
`html_to_word_count` / `html_to_word_tokens`.
"""
import copy

import pytest

from practice.packet import ops
from practice.packet.models import Bonus, Item, Packet, Run, TossUp


def _packet_with_one() -> Packet:
    return Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=TossUp(html="Who is Caesar?", answer=[Run(t="CAESAR")]),
        bonuses=[
            Bonus(uid="b1", label="B1", html="Q1?", answer=[Run(t="A1")]),
            Bonus(uid="b2", label="B2", html="Q2?", answer=[Run(t="A2")]),
        ],
    )])


def _packet_with_five_word_tossup() -> Packet:
    return Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=TossUp(html="The quick brown fox jumps", answer=[Run(t="X")]),
    )])


# ------------------------------------------------------- edit_tossup_html

def test_edit_tossup_html_replaces_body():
    before = _packet_with_one()
    snapshot = before.model_copy(deep=True)
    after = ops.apply_op(before, "edit_tossup_html", {
        "uid": "q1",
        "html": "Who wrote <i>Aeneid</i>?",
        "answer": [{"t": "VERGIL"}],
    })
    tu = after.items[0].tossup
    assert tu.html == "Who wrote <i>Aeneid</i>?"
    assert tu.answer[0].t == "VERGIL"
    assert before == snapshot, "op should not mutate the input packet"


def test_edit_tossup_html_sanitizes_dangerous_tags():
    before = _packet_with_one()
    after = ops.apply_op(before, "edit_tossup_html", {
        "uid": "q1",
        "html": "safe <script>alert(1)</script><b>bold</b>",
    })
    assert after.items[0].tossup.html == "safe <b>bold</b>"


def test_edit_tossup_html_shifts_annotations_when_word_count_changes():
    before = _packet_with_five_word_tossup()
    before.items[0].tossup.preamble = 2
    before.items[0].tossup.mute = [3]
    before.items[0].tossup.groups = [[2, 3]]
    before.items[0].tossup.splits = {"2": [3]}
    # Replace text with a shorter body (3 words) — annotations must
    # clamp / clear, not silently drift past the new word count.
    after = ops.apply_op(before, "edit_tossup_html", {
        "uid": "q1", "html": "slow red circle",
    })
    tu = after.items[0].tossup
    assert tu.html == "slow red circle"
    assert tu.preamble == 2             # clamped into range (n-1)
    assert tu.mute == []                # dropped index past new end
    assert tu.groups == []
    assert tu.splits == {}


def test_edit_tossup_html_preserves_annotations_when_word_count_matches():
    before = _packet_with_five_word_tossup()
    before.items[0].tossup.preamble = 1
    before.items[0].tossup.mute = [3]
    after = ops.apply_op(before, "edit_tossup_html", {
        "uid": "q1", "html": "a b c d e",   # still five words
    })
    tu = after.items[0].tossup
    assert tu.preamble == 1
    assert tu.mute == [3]


# -------------------------------------------------------- edit_bonus_html

def test_edit_bonus_html_replaces_body_and_answer():
    before = _packet_with_one()
    after = ops.apply_op(before, "edit_bonus_html", {
        "uid": "b1",
        "html": "New <b>bonus</b> body",
        "answer": [{"t": "NEW"}],
    })
    b = after.items[0].bonuses[0]
    assert b.html == "New <b>bonus</b> body"
    assert b.answer[0].t == "NEW"


def test_edit_bonus_html_sanitizes():
    before = _packet_with_one()
    after = ops.apply_op(before, "edit_bonus_html", {
        "uid": "b1", "html": "<p>a</p><p>b</p>",
    })
    # <p> blocks collapse to <br>, trailing <br> trimmed.
    assert after.items[0].bonuses[0].html == "a<br>b"


# -------------------------------------------------------------- undo

def test_set_content_restores_a_snapshot():
    before = _packet_with_one()
    changed = ops.apply_op(before, "edit_tossup_html", {
        "uid": "q1", "html": "Completely different",
    })
    restored = ops.apply_op(changed, "set_content", {
        "content": before.model_dump(mode="json"),
    })
    assert restored == before


# -------------------------------------------------------- basic metadata

def test_set_title():
    before = _packet_with_one()
    snapshot = before.model_copy(deep=True)
    after = ops.apply_op(before, "set_title", {"title": "New Title"})
    assert after.title == "New Title"
    assert before == snapshot


# ---------------------------------------------------- bonus add / delete

def test_add_and_delete_bonus():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_bonus", {
        "question_uid": "q1",
        "label": "B2",
        "html": "New?",
        "answer": [{"t": "A"}],
    })
    assert len(after.items[0].bonuses) == 3
    new_uid = after.items[0].bonuses[-1].uid
    after2 = ops.apply_op(after, "delete_bonus", {"uid": new_uid})
    assert len(after2.items[0].bonuses) == 2


def test_deleting_first_bonus_renumbers_remaining():
    """After deleting B1, the remaining bonus should be relabeled to B1
    so the question doesn't show just a "B2" with no B1."""
    before = _packet_with_one()
    # _packet_with_one starts a question with two bonuses (B1, B2).
    assert [b.label for b in before.items[0].bonuses] == ["B1", "B2"]
    b1_uid = before.items[0].bonuses[0].uid
    after = ops.apply_op(before, "delete_bonus", {"uid": b1_uid})
    assert [b.label for b in after.items[0].bonuses] == ["B1"]


def test_adding_bonus_to_empty_question_labels_it_b1():
    """After deleting both bonuses, adding one back should label it B1."""
    before = _packet_with_one()
    # Strip both bonuses first.
    for b in list(before.items[0].bonuses):
        before = ops.apply_op(before, "delete_bonus", {"uid": b.uid})
    assert before.items[0].bonuses == []
    after = ops.apply_op(before, "add_bonus", {"question_uid": "q1"})
    assert [b.label for b in after.items[0].bonuses] == ["B1"]


# ---------------------------------------------------- item add / move

def test_add_question_appends_when_no_after():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_question", {})
    assert len(after.items) == 2
    assert after.items[1].kind == "question"
    assert after.items[1].number == 2


def test_add_score_check():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_score_check", {"after_uid": "q1"})
    assert len(after.items) == 2
    assert after.items[1].kind == "score_check"


def test_delete_item():
    before = _packet_with_one()
    after = ops.apply_op(before, "delete_item", {"uid": "q1"})
    assert after.items == []


def test_move_item():
    base = _packet_with_one()
    base = ops.apply_op(base, "add_question", {})
    first_uid = base.items[0].uid
    second_uid = base.items[1].uid
    after = ops.apply_op(base, "move_item", {"uid": second_uid, "direction": "up"})
    assert after.items[0].uid == second_uid
    assert after.items[1].uid == first_uid


# --------------------------------------------------- renumbering

def test_add_question_renumbers_by_position():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_question", {"at_start": True})
    assert after.items[0].number == 1
    assert after.items[1].number == 2


def test_delete_item_renumbers():
    before = _packet_with_one()
    before = ops.apply_op(before, "add_question", {})
    assert [i.number for i in before.items] == [1, 2]
    after = ops.apply_op(before, "delete_item", {"uid": before.items[0].uid})
    assert [i.number for i in after.items] == [1]


def test_move_item_renumbers():
    before = _packet_with_one()
    before = ops.apply_op(before, "add_question", {})
    second_uid = before.items[1].uid
    after = ops.apply_op(before, "move_item", {"uid": second_uid, "direction": "up"})
    assert [i.number for i in after.items] == [1, 2]


def test_score_check_does_not_consume_a_number():
    before = _packet_with_one()
    before = ops.apply_op(before, "add_score_check", {"after_uid": "q1"})
    before = ops.apply_op(before, "add_question", {})
    assert [i.number for i in before.items] == [1, None, 2]


def test_renumber():
    before = _packet_with_one()
    before = ops.apply_op(before, "add_question", {})
    before.items[0].number = 42
    before.items[1].number = 99
    after = ops.apply_op(before, "renumber", {})
    assert [i.number for i in after.items] == [1, 2]


def test_set_category_accepts_known_subjects_and_clears():
    before = _packet_with_one()
    after = ops.apply_op(before, "set_category", {"uid": "q1", "category": "Mythology"})
    assert after.items[0].category == "Mythology"
    assert ops.apply_op(after, "set_category", {"uid": "q1", "category": ""}).items[0].category is None
    with pytest.raises(ValueError):
        ops.apply_op(before, "set_category", {"uid": "q1", "category": "Sports"})


def test_set_note_before_and_after_a_question_without_adding_items():
    before = _packet_with_one()
    a = ops.apply_op(before, "set_note", {"uid": "q1", "where": "before", "text": "  Moderator says:   all challenges must be resolved. "})
    assert a.items[0].note_before == "Moderator says: all challenges must be resolved."
    b = ops.apply_op(a, "set_note", {"uid": "q1", "where": "after", "text": "Lunch!"})
    assert b.items[0].note_after == "Lunch!" and len(b.items) == len(before.items)  # nothing shifts
    assert ops.apply_op(b, "set_note", {"uid": "q1", "where": "before", "text": ""}).items[0].note_before is None


def test_set_start():
    before = _packet_with_one()
    after = ops.apply_op(before, "set_start", {"uid": "q1", "word_index": 1})
    assert after.items[0].tossup.preamble == 1


def test_toggle_mute():
    base = _packet_with_one()
    base = ops.apply_op(base, "set_start", {"uid": "q1", "word_index": 1})
    after = ops.apply_op(base, "toggle_mute", {"uid": "q1", "word_index": 2})
    assert 2 in after.items[0].tossup.mute
    after2 = ops.apply_op(after, "toggle_mute", {"uid": "q1", "word_index": 2})
    assert 2 not in after2.items[0].tossup.mute


def test_set_mute_batch_mutes_and_unmutes():
    base = _packet_with_five_word_tossup()
    after = ops.apply_op(base, "set_mute", {
        "uid": "q1", "word_indices": [2, 3], "muted": True,
    })
    assert after.items[0].tossup.mute == [2, 3]
    after2 = ops.apply_op(after, "set_mute", {
        "uid": "q1", "word_indices": [2, 3], "muted": False,
    })
    assert after2.items[0].tossup.mute == []


def test_set_mute_skips_out_of_range_silently():
    base = _packet_with_one()  # 3 words
    after = ops.apply_op(base, "set_mute", {
        "uid": "q1", "word_indices": [1, 99], "muted": True,
    })
    assert after.items[0].tossup.mute == [1]


def test_set_mute_ignores_preamble_words():
    base = _packet_with_one()  # 3 words
    base = ops.apply_op(base, "set_start", {"uid": "q1", "word_index": 2})
    after = ops.apply_op(base, "set_mute", {
        "uid": "q1", "word_indices": [0, 1, 2], "muted": True,
    })
    assert after.items[0].tossup.preamble == 3
    assert after.items[0].tossup.mute == []


def test_leading_muted_absorbed_into_preamble_on_mute():
    base = _packet_with_one()
    after = ops.apply_op(base, "toggle_mute", {"uid": "q1", "word_index": 0})
    assert after.items[0].tossup.preamble == 1
    assert after.items[0].tossup.mute == []
    after2 = ops.apply_op(after, "toggle_mute", {"uid": "q1", "word_index": 1})
    assert after2.items[0].tossup.preamble == 2
    assert after2.items[0].tossup.mute == []


def test_set_start_does_not_absorb_muted_words():
    base = _packet_with_five_word_tossup()
    base = ops.apply_op(base, "toggle_mute", {"uid": "q1", "word_index": 2})
    assert base.items[0].tossup.mute == [2]
    after = ops.apply_op(base, "set_start", {"uid": "q1", "word_index": 2})
    assert after.items[0].tossup.preamble == 2
    assert after.items[0].tossup.mute == [2]


def test_set_start_up_then_unmute_round_trip():
    base = _packet_with_five_word_tossup()
    p = ops.apply_op(base, "set_mute", {
        "uid": "q1", "word_indices": [0, 1], "muted": True,
    })
    assert p.items[0].tossup.preamble == 2
    assert p.items[0].tossup.mute == []
    p = ops.apply_op(p, "set_start", {"uid": "q1", "word_index": 0})
    assert p.items[0].tossup.preamble == 0
    assert p.items[0].tossup.mute == []


# ----------------------------------------------------- splits / reset

def test_add_and_remove_split():
    before = _packet_with_one()  # last word "Caesar?" = 7 chars
    after = ops.apply_op(before, "add_split", {
        "uid": "q1", "word_index": 2, "offset": 3,
    })
    assert after.items[0].tossup.splits.get("2") == [3]
    after2 = ops.apply_op(after, "remove_split", {"uid": "q1", "word_index": 2})
    assert "2" not in after2.items[0].tossup.splits


def test_reset_units():
    base = _packet_with_one()
    base = ops.apply_op(base, "add_split", {"uid": "q1", "word_index": 2, "offset": 2})
    base = ops.apply_op(base, "set_start", {"uid": "q1", "word_index": 1})
    base = ops.apply_op(base, "toggle_mute", {"uid": "q1", "word_index": 2})
    after = ops.apply_op(base, "reset_units", {"uid": "q1"})
    assert after.items[0].tossup.splits == {}
    assert after.items[0].tossup.groups == []
    assert after.items[0].tossup.mute == []


# ------------------------------------------------------- immutability

def test_ops_are_immutable():
    before = _packet_with_one()
    snapshot = before.model_copy(deep=True)
    ops.apply_op(before, "edit_tossup_html", {
        "uid": "q1", "html": "X",
    })
    ops.apply_op(before, "delete_item", {"uid": "q1"})
    assert before == snapshot


# --------------------------------------------------- merge_next (groups)

def test_toggle_merge_next_creates_group():
    before = _packet_with_five_word_tossup()
    after = ops.apply_op(before, "toggle_merge_next", {"uid": "q1", "word_index": 1})
    assert after.items[0].tossup.groups == [[1, 2]]


def test_toggle_merge_next_extends_existing_group():
    p = _packet_with_five_word_tossup()
    p.items[0].tossup.groups = [[1, 2]]
    after = ops.apply_op(p, "toggle_merge_next", {"uid": "q1", "word_index": 2})
    assert after.items[0].tossup.groups == [[1, 3]]


def test_toggle_merge_next_joins_two_groups():
    p = _packet_with_five_word_tossup()
    p.items[0].tossup.groups = [[0, 1], [3, 4]]
    after = ops.apply_op(p, "toggle_merge_next", {"uid": "q1", "word_index": 1})
    assert after.items[0].tossup.groups == [[0, 2], [3, 4]]
    after2 = ops.apply_op(after, "toggle_merge_next", {"uid": "q1", "word_index": 2})
    assert after2.items[0].tossup.groups == [[0, 4]]


def test_toggle_merge_next_splits_group_at_boundary():
    p = _packet_with_five_word_tossup()
    p.items[0].tossup.groups = [[0, 3]]
    after = ops.apply_op(p, "toggle_merge_next", {"uid": "q1", "word_index": 1})
    assert after.items[0].tossup.groups == [[0, 1], [2, 3]]


def test_toggle_merge_next_drops_singleton_remnants():
    p = _packet_with_five_word_tossup()
    p.items[0].tossup.groups = [[1, 2]]
    after = ops.apply_op(p, "toggle_merge_next", {"uid": "q1", "word_index": 1})
    assert after.items[0].tossup.groups == []


def test_toggle_merge_next_rejects_last_word():
    p = _packet_with_five_word_tossup()
    try:
        ops.apply_op(p, "toggle_merge_next", {"uid": "q1", "word_index": 4})
    except ValueError:
        return
    raise AssertionError("expected ValueError on last-word merge")


# ---------------------------------------------------- answer edits

def test_edit_answer():
    before = _packet_with_one()
    after = ops.apply_op(before, "edit_answer", {
        "uid": "q1", "answer": [{"t": "VERGIL"}],
    })
    assert after.items[0].tossup.answer[0].t == "VERGIL"
    # Body html is untouched.
    assert after.items[0].tossup.html == before.items[0].tossup.html


def test_edit_bonus_answer():
    before = _packet_with_one()
    after = ops.apply_op(before, "edit_bonus_answer", {
        "uid": "b2", "answer": [{"t": "NEW"}],
    })
    assert after.items[0].bonuses[1].answer[0].t == "NEW"


# ------------------------------------------- insertion position wins

def test_add_question_at_start():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_question", {"at_start": True})
    assert len(after.items) == 2
    assert after.items[0].uid != "q1"
    assert after.items[1].uid == "q1"


def test_add_score_check_at_start():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_score_check", {"at_start": True})
    assert after.items[0].kind == "score_check"
    assert after.items[1].uid == "q1"


def test_add_question_after_wins_over_at_start():
    before = _packet_with_one()
    after = ops.apply_op(before, "add_question", {"after_uid": "q1", "at_start": True})
    assert after.items[0].uid == "q1"
    assert after.items[1].uid != "q1"


# ----------------------------------------- legacy text-field migration

def test_legacy_text_payload_migrates_to_html_on_load():
    # Rounds saved before the HTML refactor carry text: list[Word];
    # the Pydantic pre-validator must convert that to an html string
    # so loading a stored packet keeps working.
    legacy = {
        "schema_version": 1,
        "items": [{
            "uid": "q1", "kind": "question", "number": 1,
            "tossup": {
                "text": [[{"t": "Who"}], [{"t": "wrote"}], [{"t": "Aeneid?"}]],
                "answer": [{"t": "VERGIL"}],
                "preamble": 0, "mute": [], "groups": [], "splits": {},
                "breaks": [],
            },
            "bonuses": [{
                "uid": "b1", "label": "B1",
                "text": [[{"t": "Give"}], [{"t": "the"}], [{"t": "answer."}]],
                "answer": [{"t": "A"}],
                "breaks": [],
            }],
        }],
    }
    p = Packet.model_validate(legacy)
    assert p.items[0].tossup.html == "Who wrote Aeneid?"
    assert p.items[0].bonuses[0].html == "Give the answer."
