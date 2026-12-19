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
