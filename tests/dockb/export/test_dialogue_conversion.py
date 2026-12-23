import pytest

from dockb.dialogue_quotes import DialogueQuotes
from dockb.export.dialogue_conversion import TypedParagraph, convert_dialogue
from dockb.services.utterances import utterance_text_hash


def convert(*texts: str, typed: DialogueQuotes = "double", printed: DialogueQuotes = "single") -> list[str]:
    return convert_dialogue([TypedParagraph(text) for text in texts], typed, printed, characters=())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('"Go," she said.', "'Go,' she said."),
        ("“Go,” she said.", "‘Go,’ she said."),
        ("«Go,» she said.", "‘Go,’ she said."),
        ("”Go,“ she said.", "‘Go,’ she said."),
        ('"I don\'t know," she said. "It\'s Tom\'s."', "'I don't know,' she said. 'It's Tom's.'"),
        ("“He said ‘go’ to me,” she said.", "‘He said “go” to me,’ she said."),
        ("\"He said 'go' to me,\" she said.", "'He said \"go\" to me,' she said."),
        ("“‘Go’ is what he said, the dogs’ owner,” she said.", "‘“Go” is what he said, the dogs’ owner,’ she said."),
        ("“He said ‘go,” she said.", "‘He said ‘go,’ she said."),
        ("“Tell ’em ’twas me,” he said.", "‘Tell ’em ’twas me,’ he said."),
        ("The 'safe' house wasn't.", "The 'safe' house wasn't."),
        ('A 6" nail.', 'A 6" nail.'),
        ("He shrugged.", "He shrugged."),
    ],
)
def test_double_dialogue_becomes_single(text: str, expected: str) -> None:
    assert convert(text) == [expected]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("'Go,' she said.", '"Go," she said.'),
        ("‘I don’t know,’ she said.", "“I don’t know,” she said."),
        ("‘He said “go” to me,’ she said.", "“He said ‘go’ to me,” she said."),
        ('\'He said "go" and "stay" to me,\' she said.', "\"He said 'go' and 'stay' to me,\" she said."),
        ("‘He said “go to me,’ she said.", "“He said “go to me,” she said."),
        ("'The dogs' bowl is empty,' she said.", '"The dogs\' bowl is empty," she said.'),
        ("The “safe” house.", "The “safe” house."),
    ],
)
def test_single_dialogue_becomes_double(text: str, expected: str) -> None:
    assert convert(text, typed="single", printed="double") == [expected]


def test_dialogue_already_in_the_wanted_kind_keeps_its_marks_and_its_nested_quotes() -> None:
    text = '“He said ‘go’ to me,” she said. "Oh?"'
    assert convert(text, printed="double") == [text]


def test_other_marks_for_double_quotes_become_the_usual_ones() -> None:
    assert convert("«Go,» she said.", printed="double") == ["“Go,” she said."]


def test_every_opening_mark_of_dialogue_that_runs_over_paragraphs_is_converted() -> None:
    assert convert("“One.", "“Two ‘three’.", "“Four.” He left.") == ["‘One.", "‘Two “three”.", "‘Four.’ He left."]


def test_a_quote_over_several_lines_is_converted() -> None:
    assert convert("“One.\nTwo.”\nHe left.") == ["‘One.\nTwo.’\nHe left."]


def _marked(text: str, *entries: str) -> TypedParagraph:
    return TypedParagraph(text, entries)


def test_a_quote_marked_as_not_dialogue_is_left_as_typed() -> None:
    text = "The sign said “Keep ‘out’”. “Oh,” she said."
    paragraph = _marked(text, f"1:-@{utterance_text_hash('Keep ‘out’')}")

    assert convert_dialogue([paragraph], "double", "single", characters=()) == ["The sign said “Keep ‘out’”. ‘Oh,’ she said."]


def test_a_mark_made_on_other_words_follows_its_quote() -> None:
    paragraph = _marked("“Oh,” she said. The sign said “Keep out”.", f"1:-@{utterance_text_hash('Keep out')}")

    assert convert_dialogue([paragraph], "double", "single", characters=()) == ["‘Oh,’ she said. The sign said “Keep out”."]


def test_a_mark_on_a_quote_with_a_hard_line_break_is_found() -> None:
    text = "The sign said “Keep\\\nout”."
    paragraph = _marked(text, "1:-@" + utterance_text_hash("Keep\\\nout"))

    assert convert_dialogue([paragraph], "double", "single", characters=()) == [text]


def test_a_quote_with_a_speaker_or_an_unknown_one_is_converted() -> None:
    unknown = _marked("“Oh,” she said.", f"1:?@{utterance_text_hash('Oh,')}")
    mary = _marked("“Oh,” she said.", f"1:Mary@{utterance_text_hash('Oh,')}")

    assert convert_dialogue([unknown, mary], "double", "single", characters=["Mary"]) == ["‘Oh,’ she said."] * 2


def test_a_later_speaker_replaces_the_mark_only_when_the_character_exists() -> None:
    digest = utterance_text_hash("Oh,")
    paragraph = _marked("“Oh,” she said.", f"1:-@{digest}", f"1:Mary@{digest}")

    assert convert_dialogue([paragraph], "double", "single", characters=["mary"]) == ["‘Oh,’ she said."]
    assert convert_dialogue([paragraph], "double", "single", characters=[]) == ["“Oh,” she said."]
