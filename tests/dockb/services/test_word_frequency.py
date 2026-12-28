"""Tests for the word frequency report's counting of words and phrases."""

import pytest

from dockb.services.word_frequency import FrequencyToken, Word, count_close_repeats, count_phrases, read_words


def _sentence(text: str, *, names: tuple[str, ...] = ()) -> list[Word]:
    words = read_words([FrequencyToken(text)])
    for word in words:
        word.is_name = word.text in names
    return words


def _counts(size: int, *texts: str, names: tuple[str, ...] = ()) -> dict[str, int]:
    entries = count_phrases([_sentence(text, names=names) for text in texts])[size]
    return {entry.text: entry.count for entry in entries}


class TestReadWords:
    """Reading a sentence's words out of its tokens."""

    def test_joins_the_tokens_of_a_contraction_and_a_hyphenated_word(self) -> None:
        tokens = [
            FrequencyToken("Do"),
            FrequencyToken("n’t", " "),
            FrequencyToken("half"),
            FrequencyToken("-"),
            FrequencyToken("open", " "),
            FrequencyToken("it"),
            FrequencyToken("."),
        ]
        words = read_words(tokens)
        assert [word.text for word in words] == ["Don’t", "half-open", "it"]
        assert [word.key for word in words] == ["don't", "half-open", "it"]

    def test_each_word_keeps_the_token_it_starts_in(self) -> None:
        tokens = [FrequencyToken("“"), FrequencyToken("Jael", " ", "PROPN", "c1"), FrequencyToken("ran", "", "VERB")]
        assert [(word.token.pos, word.token.character_id) for word in read_words(tokens)] == [("PROPN", "c1"), ("VERB", None)]

    @pytest.mark.parametrize(
        ("text", "starts"),
        [
            ("Then Tom ran", [True, False, False]),
            ("Yes, Tom ran", [True, False, False]),
            ("He said: “Run Tom”", [True, False, True, False]),
            ("Stop! Run", [True, True]),
        ],
    )
    def test_knows_the_words_where_a_capital_says_nothing(self, text: str, starts: list[bool]) -> None:
        assert [word.starts_sentence for word in _sentence(text)] == starts


class TestCountPhrases:
    """Counting the words and phrases of a document."""

    def test_ignores_case_and_counts_exact_forms(self) -> None:
        assert _counts(1, "Look look LOOK", "looked looked") == {"look": 3, "looked": 2}

    def test_lists_the_most_frequent_first_and_ties_alphabetically(self) -> None:
        entries = count_phrases([_sentence("pear pear apple apple fig fig fig")])[1]
        assert [entry.text for entry in entries] == ["fig", "apple", "pear"]

    def test_leaves_out_what_occurs_once(self) -> None:
        assert _counts(1, "cat cat dog") == {"cat": 2}

    def test_lists_at_most_a_hundred(self) -> None:
        text = " ".join(f"word{number} word{number}" for number in range(120))
        assert len(count_phrases([_sentence(text)])[1]) == 100

    @pytest.mark.parametrize("between", [", ", ". ", "” “", " — ", "—", "; "])
    def test_a_phrase_never_crosses_punctuation(self, between: str) -> None:
        text = f"red{between}door"
        assert _counts(2, text, text) == {}

    def test_a_phrase_never_crosses_a_sentence_end(self) -> None:
        assert _counts(2, "red", "door", "red", "door") == {}

    def test_a_phrase_may_cross_any_whitespace(self) -> None:
        assert _counts(2, "red door", "red\n door") == {"red door": 2}

    @pytest.mark.parametrize(
        "skipped",
        "the a of into and because he his it's i'm we'll was been isn't had having not there would didn't could can't will must".split(),
    )
    def test_short_lists_leave_out_grammar_words(self, skipped: str) -> None:
        assert _counts(1, f"{skipped} {skipped}") == {}
        assert _counts(2, f"{skipped} door", f"{skipped} door") == {}
        assert _counts(2, f"door {skipped}", f"door {skipped}") == {}

    def test_long_lists_leave_out_nothing(self) -> None:
        text = "it was of the not"
        assert _counts(3, text, text) == {"it was of": 2, "of the not": 2, "was of the": 2}
        assert _counts(4, text, text) == {"it was of the": 2, "was of the not": 2}
        assert _counts(5, text, text) == {"it was of the not": 2}

    def test_names_are_only_in_the_long_lists_and_keep_their_capitals(self) -> None:
        text = "then Tobi shook his head"
        assert "Tobi" not in _counts(1, text, text, names=("Tobi",))
        assert _counts(2, text, text, names=("Tobi",)) == {}
        assert _counts(3, text, text, names=("Tobi",))["Tobi shook his"] == 2

    def test_a_name_is_counted_apart_from_the_same_word(self) -> None:
        texts = ("Will came back", "Will came back", "they will come back", "they will come back")
        assert _counts(3, *texts, names=("Will",)) == {"Will came back": 2, "they will come": 2, "will come back": 2}

    def test_i_is_a_capital_even_in_a_contraction(self) -> None:
        assert "I need to" in _counts(3, "I need to", "I need to")
        assert "I’m not sure" in _counts(3, "I’m not sure", "I’m not sure")

    def test_a_word_the_document_always_capitalises_keeps_its_capitals(self) -> None:
        assert _counts(1, "my PhD thesis", "my PhD", "a Phd") == {"PhD": 3}

    def test_a_capital_that_only_starts_sentences_is_dropped(self) -> None:
        assert _counts(1, "Doors", "Doors", "Doors") == {"doors": 3}

    def test_shows_apostrophes_as_the_document_writes_them(self) -> None:
        assert _counts(1, "let’s", "let’s", "let's") == {"let’s": 3}


def _close_repeats(*chapters: list[str], names: tuple[str, ...] = ()) -> list[tuple[str, int]]:
    """The close repeats of *chapters*, each given as the texts of its paragraphs."""
    entries = count_close_repeats([[_sentence(paragraph, names=names) for paragraph in chapter] for chapter in chapters])
    return [(entry.text, entry.count) for entry in entries]


class TestCountCloseRepeats:
    """Counting the uses of a word that have another use close by."""

    def test_counts_words_repeated_within_three_paragraphs(self) -> None:
        assert _close_repeats(["glance", "one", "two", "glance"]) == [("glance", 2)]

    def test_leaves_out_words_repeated_four_paragraphs_apart(self) -> None:
        assert not _close_repeats(["glance", "one", "two", "three", "glance"])

    def test_counts_words_repeated_inside_one_paragraph(self) -> None:
        assert _close_repeats(["glance after glance"]) == [("glance", 2)]

    def test_leaves_out_of_the_count_the_uses_with_no_other_close_by(self) -> None:
        assert _close_repeats(["glance", "glance", "one", "two", "three", "four", "glance"]) == [("glance", 2)]

    def test_counts_each_use_of_a_chain_once(self) -> None:
        assert _close_repeats(["glance", "one", "two", "glance", "three", "four", "glance"]) == [("glance", 3)]

    def test_does_not_reach_from_one_chapter_into_the_next(self) -> None:
        assert not _close_repeats(["glance"], ["glance"])

    def test_adds_up_the_uses_of_every_chapter(self) -> None:
        assert _close_repeats(["glance glance"], ["glance", "glance"]) == [("glance", 4)]

    def test_lists_the_most_repeated_first_and_ties_alphabetically(self) -> None:
        assert _close_repeats(["shrug nod nod wink", "shrug wink nod"]) == [("nod", 3), ("shrug", 2), ("wink", 2)]

    def test_leaves_out_grammar_words_and_names(self) -> None:
        assert not _close_repeats(["the Finch and it's", "the Finch and it's"], names=("Finch",))

    def test_ignores_case_and_keeps_other_forms_apart(self) -> None:
        assert _close_repeats(["Look", "look", "looked"]) == [("look", 2)]
