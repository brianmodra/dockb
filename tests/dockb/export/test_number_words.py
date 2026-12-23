import pytest

from dockb.export.number_words import number_in_words


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (0, "Zero"),
        (1, "One"),
        (6, "Six"),
        (12, "Twelve"),
        (15, "Fifteen"),
        (20, "Twenty"),
        (21, "Twenty-One"),
        (40, "Forty"),
        (99, "Ninety-Nine"),
        (100, "One Hundred"),
        (101, "One Hundred and One"),
        (342, "Three Hundred and Forty-Two"),
        (999, "Nine Hundred and Ninety-Nine"),
    ],
)
def test_a_number_is_spelled_out(number: int, words: str) -> None:
    assert number_in_words(number) == words


def test_a_number_too_long_to_read_as_words_stays_in_digits() -> None:
    assert number_in_words(1000) == "1000"
