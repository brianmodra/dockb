"""Titles before a name ("Miss Adams") and the gender each one gives it."""

from __future__ import annotations

from collections.abc import Sequence

from dockb.models.chapter import Gender
from dockb.models.token import Token

# The titles that may be written with a full stop, which then ends no sentence.
ABBREVIATED_TITLES = frozenset({"mr", "mrs", "ms", "mx", "dr", "prof", "sgt", "capt", "st", "rev"})

TITLE_GENDERS: dict[str, Gender] = {
    **dict.fromkeys(("mr", "sir", "lord", "uncle", "father", "brother", "king", "prince"), "male"),
    **dict.fromkeys(("mrs", "ms", "miss", "madam", "lady", "aunt", "auntie", "aunty", "mother", "sister", "queen", "princess"), "female"),
}


def title_gender_before(tokens: Sequence[Token], index: int) -> Gender | None:
    """The gender of the capitalised title directly before ``tokens[index]``, if it has one."""
    before = index - 1
    has_full_stop = before > 0 and tokens[before].text == "."
    if has_full_stop:
        before -= 1
    if before < 0 or not tokens[before].text[:1].isupper():
        return None
    title = tokens[before].text.casefold().removesuffix(".")
    if has_full_stop and title not in ABBREVIATED_TITLES:
        return None
    return TITLE_GENDERS.get(title)
