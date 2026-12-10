"""The Word filter's pattern: typed words matched as word starts, in sequence."""

from dockb.services.word_match import word_pattern


def test_blank_words_make_no_pattern() -> None:
    assert word_pattern("") is None
    assert word_pattern("   \t ") is None


def test_one_word_is_a_case_insensitive_word_start_anywhere_in_the_text() -> None:
    assert word_pattern("cat") == r"(?isu).*(?<![\p{L}\p{N}])cat.*"


def test_words_are_joined_by_any_run_of_whitespace_however_they_were_typed() -> None:
    assert word_pattern("  the   cat ") == r"(?isu).*(?<![\p{L}\p{N}])the[\p{L}\p{N}]*\s+cat.*"


def test_regex_characters_in_a_word_are_matched_literally() -> None:
    assert word_pattern("a.b(") == r"(?isu).*(?<![\p{L}\p{N}])a\.b\(.*"


def test_any_apostrophe_matches_a_straight_curly_or_opening_quote_apostrophe() -> None:
    assert word_pattern("o'") == word_pattern("o’") == word_pattern("o‘") == r"(?isu).*(?<![\p{L}\p{N}])o['‘’].*"


def test_an_ellipsis_matches_either_form_with_optional_space_where_the_typed_word_goes_on() -> None:
    expected = r"(?isu).*(?<![\p{L}\p{N}])wait[\p{L}\p{N}]*\s*(?:…|\.{3})\s*then.*"
    assert word_pattern("wait...then") == word_pattern("wait…then") == word_pattern("wait ... then") == expected
    assert word_pattern("wait... then") == word_pattern("wait ...then") == expected
    assert word_pattern("...") == r"(?isu).*(?:…|\.{3}).*"


def test_words_beginning_with_punctuation_need_not_start_a_word() -> None:
    assert word_pattern("-known") == r"(?isu).*\-known.*"


def test_any_double_quote_matches_a_straight_or_curly_one() -> None:
    assert word_pattern('"no') == word_pattern("“no") == word_pattern("”no") == r'(?isu).*["“”]no.*'
