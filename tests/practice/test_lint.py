from practice.packet.lint import lint_packet
from practice.packet.models import Bonus, Item, Packet, Run, TossUp


def _word(text: str, **flags) -> list[Run]:
    return [Run(t=text, **flags)]


def _run(text: str, **flags) -> Run:
    return Run(t=text, **flags)


def _good_tossup(words: list[str]) -> TossUp:
    return TossUp(
        text=[_word(w) for w in words],
        answer=[_run("ROME")],
    )


def _good_bonuses() -> list[Bonus]:
    return [
        Bonus(uid="b1", label="B1", text=[_word("What")], answer=[_run("ROME")]),
        Bonus(uid="b2", label="B2", text=[_word("What")], answer=[_run("TIBER")]),
    ]


def test_no_answer_error():
    packet = Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=TossUp(text=[_word("Who"), _word("is"), _word("Caesar?")], answer=[]),
        bonuses=_good_bonuses(),
    )])
    codes = {f.code for f in lint_packet(packet)}
    assert "no-answer" in codes


def test_no_bonus_error():
    packet = Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=_good_tossup(["Who", "is", "Caesar?"]),
        bonuses=[],
    )])
    codes = {f.code for f in lint_packet(packet)}
    assert "no-bonus" in codes


def test_bonus_dup_error():
    packet = Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=_good_tossup(["Who", "is", "Caesar?"]),
        bonuses=[
            Bonus(uid="b1", label="B1", text=[_word("Q")], answer=[_run("A")]),
            Bonus(uid="b2", label="B1", text=[_word("Q")], answer=[_run("A")]),
        ],
    )])
    codes = {f.code for f in lint_packet(packet)}
    assert "bonus-dup" in codes


def test_number_dup_error():
    packet = Packet(items=[
        Item(uid="q1", kind="question", number=1,
             tossup=_good_tossup(["A?"]), bonuses=_good_bonuses()),
        Item(uid="q2", kind="question", number=1,
             tossup=_good_tossup(["B?"]), bonuses=_good_bonuses()),
    ])
    codes = {f.code for f in lint_packet(packet)}
    assert "number-dup" in codes


def test_tu_empty_error():
    packet = Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=TossUp(text=[], answer=[_run("A")]),
        bonuses=_good_bonuses(),
    )])
    codes = {f.code for f in lint_packet(packet)}
    assert "tu-empty" in codes


def test_tu_long_warn():
    long_text = [_word(f"word{i}") for i in range(60)]
    packet = Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=TossUp(text=long_text, answer=[_run("A")]),
        bonuses=_good_bonuses(),
    )])
    codes = {f.code for f in lint_packet(packet)}
    assert "tu-long" in codes


def test_answer_case_warn():
    packet = Packet(items=[Item(
        uid="q1", kind="question", number=1,
        tossup=TossUp(text=[_word("A?")], answer=[_run("rome")]),
        bonuses=_good_bonuses(),
    )])
    codes = {f.code for f in lint_packet(packet)}
    assert "answer-case" in codes


def test_multi_word_title_italic_across_the_plain_space():
    """Formatting is stored per word, so the space inside an italic title is plain; that's not a problem."""
    from practice.packet.models import Item, Packet, TossUp
    html = "Which poet wrote <b><i>Remedia</i></b> <b><i>Amoris</i></b>, <b><i>Ars</i></b> <b><i>Amatoria</i></b>, and <b><i>Amores</i></b>?"
    pk = Packet(items=[Item(uid="q", kind="question", number=1, tossup=TossUp(html=html))])
    assert not [f for f in lint_packet(pk) if f.code == "title-italic"]
    pk = Packet(items=[Item(uid="q", kind="question", number=1, tossup=TossUp(html="Which poet wrote <i>Ars</i> Amatoria?"))])
    assert [f for f in lint_packet(pk) if f.code == "title-italic"], "half-italic title is still flagged"


def test_single_slash_is_judged_inside_each_bracket_group():
    from practice.packet.lint import _multiword_single_slash as bad
    for ok in ["(TO / I) {WIN / CONQUER / DEFEAT} and (TO / I) LIVE (RESPECTIVELY)", "SALIĪ / MARS", "{HELLO / GREETINGS}",
               "LEGION(S) / LEGIŌ(NĒS)", "MANIPLE(S) / MANIPULUS / MANIPULĪ", "CAESAR [ACCEPT A / B C]", "I {SEND // AM SENDING} IT"]:
        assert bad(ok) is None, ok
    for no in ["OVID/PUBLIUS OVIDIUS NASO", "THE TROJAN WAR / THE FALL OF TROY", "{THE GREEK / A ROMAN} WAR"]:
        assert bad(no) is not None, no


def test_a_name_is_not_a_book_title():
    from practice.packet.models import Item, Packet, TossUp
    def flags(html):
        pk = Packet(items=[Item(uid="q", kind="question", number=1, tossup=TossUp(html=html))])
        return [f for f in lint_packet(pk) if f.code == "title-italic"]
    assert not flags("Petillius Cerialis, Suetonius Paulinus, and Julius Agricola were all governors of what province?")
    assert flags("Which historian wrote the Agricola about his father-in-law?")
