"""Detection of a quote that opens inside a quotation of the same kind that is still open.

A quote within a quote is written with the other kind of quote mark, so a quote
that opens before the open one has closed is either a quote within a quote
written with the wrong marks, or an earlier quote that was never closed. The text
cannot say which, so the finding is reported to the writer and nothing is rewritten.
"""

from __future__ import annotations

from dockb.services.dialogue import DOUBLE_QUOTE_CHARS
from dockb.services.single_quotes import QuoteRole, closing_single_quote, single_quote_roles

NESTED_DOUBLE_QUOTE_RULE = "NESTED_DOUBLE_QUOTE"

NESTED_DOUBLE_QUOTE_MESSAGE = (
    "A double quote opens inside a quotation that is still open. "
    "Use single quotes for a quote within a quote, or close the earlier quote."
)

NESTED_SINGLE_QUOTE_RULE = "NESTED_SINGLE_QUOTE"

NESTED_SINGLE_QUOTE_MESSAGE = (
    "A single quote opens inside a quotation that is still open. "
    "Use double quotes for a quote within a quote, or close the earlier quote."
)

_OPENING_BRACKETS = "([{"
_MARKS_AFTER_AN_OPENING_QUOTE = "‘'…"


def nested_double_quotes(text: str) -> list[tuple[int, int]]:
    """The ``(start, end)`` ranges of the double quotes in *text* that open inside an open quotation.

    A range runs from the inner opening quote to the quote that closes it, or
    covers the opening quote alone when nothing closes it.
    """
    nested: list[tuple[int, int]] = []
    open_quotes: list[int] = []
    for index, char in enumerate(text):
        if char not in DOUBLE_QUOTE_CHARS:
            continue
        if _opens(text, index, quotation_is_open=bool(open_quotes)):
            open_quotes.append(index)
        elif open_quotes:
            inner_start = open_quotes.pop()
            if open_quotes:
                nested.append((inner_start, index + 1))
    nested.extend((start, start + 1) for start in open_quotes[1:])
    return sorted(nested)


def nested_single_quotes(text: str) -> list[tuple[int, int]]:
    """The ``(start, end)`` ranges of the single quotes in *text* that open inside an open single quotation.

    A range runs from the inner opening quote to the next mark that can close
    it, or covers the opening quote alone when there is none.
    """
    roles = single_quote_roles(text)
    openings = [index for index, role in roles.items() if role is QuoteRole.OPENING]
    closings = [index for index, role in roles.items() if role is QuoteRole.CLOSING]
    nested: list[tuple[int, int]] = []
    quotation_end = -1
    for opening in openings:
        if opening > quotation_end:
            closing = closing_single_quote(text, roles, opening)
            quotation_end = len(text) if closing is None else closing
        else:
            inner_end = next((index for index in closings if index > opening), opening)
            nested.append((opening, inner_end + 1))
    return nested


def _opens(text: str, index: int, *, quotation_is_open: bool) -> bool:
    """Whether the double quote at *index* opens a quotation.

    The characters beside a quote decide its role whatever its shape, because a
    writer's or a normalizer's curly quote may face the wrong way. A quote the
    neighbours leave undecided closes an open quotation and otherwise opens one.
    """
    before = text[index - 1] if index > 0 else " "
    after = text[index + 1] if index + 1 < len(text) else " "
    looks_opening = (before.isspace() or before in _OPENING_BRACKETS) and (after.isalnum() or after in _MARKS_AFTER_AN_OPENING_QUOTE)
    looks_closing = not before.isspace() and not after.isalnum()
    if looks_opening != looks_closing:
        return looks_opening
    return not quotation_is_open
