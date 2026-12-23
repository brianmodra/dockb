"""Whole numbers spelled out in English."""

from __future__ import annotations

_UP_TO_NINETEEN = (
    "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen"
).split()
_TENS = "Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()
_FIRST_LEFT_IN_DIGITS = 1000


def number_in_words(number: int) -> str:
    """*number* in capitalised words, such as ``Twenty-One``; one thousand and above stay in digits."""
    if number >= _FIRST_LEFT_IN_DIGITS:
        return str(number)
    if number < 20:
        return _UP_TO_NINETEEN[number]
    if number < 100:
        tens, units = divmod(number, 10)
        return _TENS[tens - 2] + (f"-{_UP_TO_NINETEEN[units]}" if units else "")
    hundreds, rest = divmod(number, 100)
    return f"{_UP_TO_NINETEEN[hundreds]} Hundred" + (f" and {number_in_words(rest)}" if rest else "")
