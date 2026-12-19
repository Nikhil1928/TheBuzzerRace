"""Italics and bold: *italic*, **bold**, ***both***. Shown on the page, ignored when checking and counting.

Run: python -m pytest tests/test_formatting.py
"""
from answer_check import is_correct, prompt_for, strip_marks, word_count
from questions_io import parse_questions


def test_markers_are_ignored_when_checking_and_counting():
    assert strip_marks("Who wrote the ***Metamorphoses***? \\* stays") == "Who wrote the Metamorphoses? * stays"
    assert word_count("Translate **amāvit** into *English*") == word_count("Translate amāvit into English") == 4
    assert word_count("** stray ** markers") == 2
    assert is_correct("Aeneid", "***Aeneid***", strict=True) and is_correct("amavit", "**amāvit**", strict=True)
    assert prompt_for("Metamorphoses", "{*Metamorphoses*} of Ovid [Prompt on '*Metamorphoses*' with 'By whom?']") == "By whom?"


def test_a_formatted_paste_keeps_markers_only_in_question_and_answer():
    rows, problems = parse_questions("**question**\t**answer**\t**level**\t**category**\n"
                                     "Who wrote the *Aeneid*?\t***Vergil***\t*novice*\t**literature**", 5)
    assert problems == ["Row 2: Literature is only offered at advanced level."]
    rows, problems = parse_questions("Translate **amāvit**\t**he loved**\t**novice**\tmain\t*language*", 5)
    assert not problems and rows[0]["question"] == "Translate **amāvit**" and rows[0]["answer"] == "**he loved**"
    assert (rows[0]["difficulty"], rows[0]["category"]) == ("novice", "language")


# Formatted answer line -> plain answers a player might type, all of which must be right (or, last, wrong).
CASES = [
    ("***Metamorphoses***", ["metamorphoses", "Metamorphoses", "METAMORPHOSES"], ["metamorphosis x"]),
    ("**amō, amāre**", ["amo, amare", "amo amare", "AMŌ, AMĀRE"], ["amare amo", "amo"]),
    ("*(Publius)* **Ovid(ius)** *(Naso)*", ["ovid", "ovidius", "publius ovid", "ovidius naso", "publius ovidius naso"],
     ["naso ovid", "ovid ius"]),
    ("**(Gaius)** *Marius*", ["marius", "gaius marius"], ["marius gaius"]),
    ("{***Aeneid***/*Aeneis*}", ["aeneid", "aeneis", "Aeneis"], ["aeneid aeneis"]),
    ("*{Aeneid/Aeneis}*", ["aeneid", "aeneis"], []),
    ("* Aeneid *", ["aeneid"], []),
    ("**horse(s)**", ["horse", "horses"], ["horse s"]),
    ("{*Otus and Ephialtes* // **Ephialtes and Otus**}", ["otus and ephialtes", "ephialtes and otus"], ["otus ephialtes and"]),
    ("**Iūlius** *Caesar*", ["julius caesar", "iulius caesar", "Julius Caesar"], ["caesar julius"]),
    ("Pacific *(Ocean)*", ["pacific", "pacific ocean"], ["ocean"]),
]


def test_plain_answers_are_judged_the_same_with_or_without_formatting():
    for line, right, wrong in CASES:
        plain = strip_marks(line)
        for strict in (False, True):
            for a in right:
                assert is_correct(a, line, strict) == is_correct(a, plain, strict) == True, (line, a, strict)
            for a in wrong:
                assert is_correct(a, line, strict) == is_correct(a, plain, strict) == False, (line, a, strict)
        # typos (non-strict) are judged the same too
        for a in right:
            typo = a[:-1] + ("e" if a[-1] != "e" else "a") if len(a) > 6 else a
            assert is_correct(typo, line) == is_correct(typo, plain), (line, typo)


def test_players_typing_asterisks_or_capitals_changes_nothing():
    assert is_correct("*Metamorphoses*", "metamorphoses") and is_correct("METAMORPHOSES", "***metamorphoses***")


def test_prompts_with_formatting():
    line = "**(Gaius)** *Iulius Caesar* [Prompt on '*Caesar*' with 'What is his *nomen*?']"
    assert prompt_for("caesar", line) == "What is his *nomen*?"
    assert prompt_for("CAESAR", line, strict=True) == "What is his *nomen*?"
    assert is_correct("julius caesar", line) and is_correct("gaius julius caesar", line, strict=True)
