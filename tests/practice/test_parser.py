import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

from practice.packet.parser import parse_docx


def _docx_bytes(builder) -> bytes:
    doc = Document()
    builder(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _p(doc, text, *, italic=False, right=False):
    p = doc.add_paragraph()
    if right:
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = p.add_run(text)
    if italic:
        run.italic = True
    return p


def test_parses_simple_tossup_bonus_pair():
    def build(doc):
        _p(doc, "My Tournament")
        _p(doc, "1. This is a short question about Rome. What city is this?")
        _p(doc, "ROME", right=True)
        _p(doc, "B1: What is the Tiber?")
        _p(doc, "TIBER", right=True)
        _p(doc, "B2: What is the Palatine?")
        _p(doc, "PALATINE", right=True)
        _p(doc, "2. Who wrote the Aeneid?")
        _p(doc, "VERGIL", right=True)
        _p(doc, "B1: What is the Georgics?")
        _p(doc, "GEORGICS", right=True)
        _p(doc, "B2: What is the Eclogues?")
        _p(doc, "ECLOGUES", right=True)

    packet = parse_docx(_docx_bytes(build))
    questions = [it for it in packet.items if it.kind == "question"]
    assert len(questions) == 2
    q1 = questions[0]
    assert q1.number == 1
    assert "Rome" in q1.tossup.html
    assert "ROME" in "".join(r.t for r in q1.tossup.answer)
    assert [b.label for b in q1.bonuses] == ["B1", "B2"]
    assert "TIBER" in "".join(r.t for r in q1.bonuses[0].answer)


def test_score_check_is_its_own_item():
    def build(doc):
        _p(doc, "1. A question? Yes.")
        _p(doc, "YES", right=True)
        _p(doc, "B1: B one?")
        _p(doc, "ONE", right=True)
        _p(doc, "B2: B two?")
        _p(doc, "TWO", right=True)
        _p(doc, "SCORE CHECK")
        _p(doc, "2. Another? Sure.")
        _p(doc, "SURE", right=True)
        _p(doc, "B1: B one?")
        _p(doc, "ONE", right=True)
        _p(doc, "B2: B two?")
        _p(doc, "TWO", right=True)

    packet = parse_docx(_docx_bytes(build))
    kinds = [it.kind for it in packet.items]
    assert kinds.count("score_check") == 1
    sc = [it for it in packet.items if it.kind == "score_check"][0]
    assert sc.label and "SCORE" in sc.label


def test_italic_preamble_marks_setup_words():
    def build(doc):
        p = doc.add_paragraph()
        r1 = p.add_run("1. ")
        r2 = p.add_run("Note to players: there is an extra clue after the question. ")
        r2.italic = True
        p.add_run("Give the Latin word for horse. What is equus?")
        _p(doc, "EQUUS", right=True)
        _p(doc, "B1: What is canis?")
        _p(doc, "CANIS", right=True)
        _p(doc, "B2: What is bos?")
        _p(doc, "BOS", right=True)

    packet = parse_docx(_docx_bytes(build))
    q1 = next(it for it in packet.items if it.kind == "question")
    assert q1.tossup.preamble > 0
    assert q1.tossup.setup > 0


def test_right_aligned_answerline_captured():
    def build(doc):
        _p(doc, "1. What is the capital of Gaul? What is Lugdunum?")
        _p(doc, "LUGDUNUM", right=True)
        _p(doc, "B1: What river?")
        _p(doc, "RHONE", right=True)
        _p(doc, "B2: What province?")
        _p(doc, "GALLIA LUGDUNENSIS", right=True)

    packet = parse_docx(_docx_bytes(build))
    q1 = next(it for it in packet.items if it.kind == "question")
    assert "LUGDUNUM" in "".join(r.t for r in q1.tossup.answer)


def test_category_headers_label_the_questions_under_them():
    def build(doc):
        _p(doc, "Novice Replacements")
        _p(doc, "HISTORY")
        _p(doc, "1. Who crossed the Rubicon?")
        _p(doc, "CAESAR", right=True)
        _p(doc, "B1: What river is this?")
        _p(doc, "RUBICON", right=True)
        _p(doc, "B2: What city did he march on?")
        _p(doc, "ROME", right=True)
        _p(doc, "2. Who won at Actium?")
        _p(doc, "OCTAVIAN", right=True)
        _p(doc, "Mythology (2 questions)")
        _p(doc, "1. Who is the king of the gods?")
        _p(doc, "JUPITER", right=True)
        _p(doc, "Culture/Geo/Misc.")
        _p(doc, "1. What hill held the Temple of Jupiter?")
        _p(doc, "CAPITOLINE", right=True)
        _p(doc, "Category: Latin Literature")
        _p(doc, "1. Who wrote the Metamorphoses?")
        _p(doc, "OVID", right=True)

    pk = parse_docx(_docx_bytes(build))
    qs = [i for i in pk.items if i.kind == "question"]
    assert [(q.number, q.category) for q in qs] == [
        (1, "History"), (2, "History"), (1, "Mythology"), (1, "Culture/Geo/Misc."), (1, "Literature"),
    ]
    assert not any(i.kind == "prelude" for i in pk.items)  # headers are not leftover text
    assert not any("Unclassified" in n.msg for n in pk.parse_notes)


def test_ordinary_lines_are_not_mistaken_for_category_headers():
    from practice.packet.parser import category_header
    assert category_header("Novice Replacements") is None
    assert category_header("History of the Roman Republic and its many wars") is None
    assert category_header("Language") == "Language"
    assert category_header("LATIN LANGUAGE") == "Language"
    assert category_header("Roman History") == "History"


def test_replacement_headers_can_be_any_wording():
    def build(doc):
        _p(doc, "Novice Replacements")
        _p(doc, "CATEGORY 1 HEADER")
        _p(doc, "1. Who crossed the Rubicon?")
        _p(doc, "CAESAR", right=True)
        _p(doc, "B1: What river is this?")
        _p(doc, "RUBICON", right=True)
        _p(doc, "2. Who won at Actium?")
        _p(doc, "OCTAVIAN")  # answerline that is not right-aligned: still an answerline, not a header
        _p(doc, "Roman Daily Life")
        _p(doc, "1. What is a toga?")
        _p(doc, "A GARMENT", right=True)
        _p(doc, "2. What is a domus?")
        _p(doc, "A HOUSE", right=True)

    pk = parse_docx(_docx_bytes(build), category_headers=True)
    qs = [i for i in pk.items if i.kind == "question"]
    assert [(q.number, q.category) for q in qs] == [
        (1, "Category 1 Header"), (2, "Category 1 Header"), (1, "Roman Daily Life"), (2, "Roman Daily Life")]
    assert qs[1].tossup.answer and qs[1].tossup.answer[0].t == "OCTAVIAN"
    # without the replacement flag, unknown wording is left alone (ordinary packets)
    plain = parse_docx(_docx_bytes(build))
    assert all(q.category is None for q in plain.items if q.kind == "question")
