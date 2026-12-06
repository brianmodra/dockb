"""The Word filter's pattern: typed words matched as word starts, in sequence."""

from dockb.services.word_match import word_pattern


def test_blank_words_make_no_pattern() -> None:
    assert word_pattern("") is None
    assert word_pattern("   \t ") is None


def test_one_word_is_a_case_insensitive_word_start_anywhere_in_the_text() -> None:
    assert word_pattern("cat") == r"(?is).*(?<![\p{L}\p{N}])cat.*"


def test_words_are_joined_by_any_run_of_whitespace_however_they_were_typed() -> None:
    assert word_pattern("  the   cat ") == r"(?is).*(?<![\p{L}\p{N}])the[\p{L}\p{N}]*\s+cat.*"


def test_regex_characters_in_a_word_are_matched_literally() -> None:
    assert word_pattern("a.b(") == r"(?is).*(?<![\p{L}\p{N}])a\.b\(.*"
