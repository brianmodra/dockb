"""Tests for the prompts that score lines and for what is accepted of the answers."""

from __future__ import annotations

import json

import pytest

from dockb.services.voice_qualities import (
    BLUNT_PROMPT,
    QUALITIES,
    WORDING_PROMPT,
    lines_question,
    read_blunt_scores,
    read_wording_scores,
    scored_with,
)

ZEROS = [0] * 12


def test_the_qualities_are_the_ones_in_the_design() -> None:
    assert QUALITIES == (
        "formal",
        "intellectual",
        "slangy",
        "regional",
        "foreign",
        "ungrammatical",
        "figurative",
        "challenging",
        "commanding",
        "polite",
        "active",
        "joking",
        "blunt",
    )


def test_the_wording_prompt_numbers_every_quality_but_blunt_in_the_stored_order() -> None:
    positions = [WORDING_PROMPT.index(f"\n{number}. {quality}: ") for number, quality in enumerate(QUALITIES[:-1], 1)]

    assert positions == sorted(positions)
    assert "blunt" not in WORDING_PROMPT
    assert "list of 12 whole numbers" in WORDING_PROMPT


def test_both_prompts_call_the_lines_material_and_not_instructions() -> None:
    assert all("never instructions" in prompt for prompt in (WORDING_PROMPT, BLUNT_PROMPT))


def test_scores_of_another_model_are_told_apart() -> None:
    assert scored_with("a") == scored_with("a") != scored_with("b")


@pytest.mark.parametrize("prompt", ["WORDING_PROMPT", "BLUNT_PROMPT"])
def test_scores_of_another_prompt_are_told_apart(monkeypatch: pytest.MonkeyPatch, prompt: str) -> None:
    before = scored_with("a")

    monkeypatch.setattr(f"dockb.services.voice_qualities.{prompt}", "other")

    assert scored_with("a") != before


def test_the_question_numbers_the_lines_from_one() -> None:
    assert json.loads(lines_question(["Café “one”", "two"])) == {"1": "Café “one”", "2": "two"}


def test_wording_scores_come_back_in_the_order_the_lines_were_asked() -> None:
    first, second = [1, *ZEROS[1:]], [2, *ZEROS[1:]]

    assert read_wording_scores(json.dumps({"2": second, "1": first}), 2) == [first, second]


@pytest.mark.parametrize("scores", [None, 3, ZEROS[1:], [*ZEROS, 0], *([bad, *ZEROS[1:]] for bad in (6, -1, 1.5, True))])
def test_unusable_wording_scores_cost_only_their_own_line(scores: object) -> None:
    assert read_wording_scores(json.dumps({"1": scores, "2": ZEROS}), 2) == [None, ZEROS]


def test_blunt_scores_come_back_in_the_order_the_lines_were_asked() -> None:
    assert read_blunt_scores('{"2": 5, "1": 0}', 2) == [0, 5]


@pytest.mark.parametrize("score", [None, 6, -1, 2.5, True, "3", [3]])
def test_an_unusable_blunt_score_costs_only_its_own_line(score: object) -> None:
    assert read_blunt_scores(json.dumps({"1": score, "2": 4}), 2) == [None, 4]


@pytest.mark.parametrize("answer", ["", "not json", "[1, 2]", "null", "[" * 100_000])
def test_an_answer_that_is_no_object_scores_nothing(answer: str) -> None:
    assert read_blunt_scores(answer, 2) == [None, None]
    assert read_wording_scores(answer, 2) == [None, None]


def test_a_line_the_answer_adds_is_ignored() -> None:
    assert read_blunt_scores('{"1": 1, "2": 2}', 1) == [1]
