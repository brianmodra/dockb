"""Turns the scores of lines into a description of each character's voice, and finds the lines that waver.

`README_voice.md` specifies the rules. No model is involved.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import mean, pvariance

from dockb.services.voice_qualities import QUALITIES
from dockb.services.voice_scoring import SpokenLine

_SHOWN = 3
"""The score from which a line shows a quality."""

_FEWEST_LINES_TO_COMPARE = 80
_FEWEST_LINES_TO_DESCRIBE = 30
_FEWEST_OTHERS = 2

_SMALLEST_GAP = 0.3
_GAP_WORDS = ((1.5, "far "), (0.7, ""), (_SMALLEST_GAP, "a little "))
_STANDARD_ERRORS = 2

_ONLY_DESCRIBE = {"active", "joking", "blunt"}
_RARE_SHARE = 0.02

# These should not depend on the scene, so one that comes and goes is worth telling the writer about.
_STEADY = {"formal", "intellectual", "slangy", "regional", "foreign"}
_WAVERING_GAP = 0.7
_WAVERING_ABSENCE = 0.4

_LONG_WORD = 9
_LONG_WORDS_DIFFERENCE = 0.2
_RARELY_CONTRACTS = 0.25
_FEWEST_CHANCES_TO_CONTRACT = 20
_CONTRACTED = re.compile(r"\b(?:\w+n't|(?:i|you|we|they|he|she|it|that|there)'(?:m|re|ve|ll|d|s))\b", re.IGNORECASE)
_UNCONTRACTED = re.compile(
    r"\b(?:(?:do|does|did|is|are|was|were|have|has|had|will|would|could|should|can) ?not|i am|(?:you|we|they) are"
    r"|(?:he|she|it|that|there) is|(?:i|you|we|they|he|she|it) will)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ScoredLine:
    """A line with its scores, in the order of ``QUALITIES``."""

    line: SpokenLine
    scores: tuple[int, ...]


@dataclass(frozen=True)
class WaveringLine:
    """A line that does not sound like its speaker, and a sentence that says how."""

    line: SpokenLine
    note: str


class _Voice:  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """The scores and words of one character's lines."""

    def __init__(self, scored: Sequence[ScoredLine]) -> None:
        self.scored = scored
        self.count = len(scored)
        self._values: dict[str, tuple[int, ...]] = dict(zip(QUALITIES, zip(*(line.scores for line in scored), strict=True), strict=True))
        self.peaks = {quality: mean(sorted(values, reverse=True)[: max(3, self.count // 10)]) for quality, values in self._values.items()}
        self.means = {quality: mean(values) for quality, values in self._values.items()}
        self.squared_errors = {quality: pvariance(values) / self.count for quality, values in self._values.items()}
        text = "\n".join(line.line.text.replace("’", "'") for line in scored)
        # Capitalised words are left out so that names do not count as hard words.
        words = re.findall(r"\b[a-z][a-z']*\b", text)
        self.long_words = sum(len(word) >= _LONG_WORD for word in words) / max(1, len(words))
        contracted, uncontracted = len(_CONTRACTED.findall(text)), len(_UNCONTRACTED.findall(text))
        chances = contracted + uncontracted
        self.rarely_contracts = chances >= _FEWEST_CHANCES_TO_CONTRACT and contracted < _RARELY_CONTRACTS * chances

    def share(self, quality: str, lowest: int) -> float:
        """The share of the lines that score *lowest* or more."""
        return sum(value >= lowest for value in self._values[quality]) / self.count


class CastVoices:
    """The voices of a document's characters, compared with each other."""

    def __init__(self, scored: Iterable[ScoredLine]) -> None:
        lines_of: dict[str, list[ScoredLine]] = {}
        for line in scored:
            lines_of.setdefault(line.line.speaker_id, []).append(line)
        self._voices = {speaker_id: _Voice(lines) for speaker_id, lines in lines_of.items()}

    def describe(self, speaker_id: str, title: str) -> str:
        """How the character called *title* speaks, in words."""
        voice = self._voices.get(speaker_id)
        if voice is None or voice.count < _FEWEST_LINES_TO_DESCRIBE:
            return f"{title} has too few lines to describe."
        if voice.count < _FEWEST_LINES_TO_COMPARE:
            return f"{title} has too few lines to compare with the other characters. {_on_its_own(voice)}"
        others = [other for other_id, other in self._voices.items() if other_id != speaker_id and other.count >= _FEWEST_LINES_TO_COMPARE]
        if len(others) < _FEWEST_OTHERS:
            return f"Too few characters have been analysed to compare {title} with. {_on_its_own(voice)}"
        return _compared(voice, others, title)

    def wavering_lines(self, speaker_id: str) -> list[WaveringLine]:
        """The lines of the character that show a quality they almost never show."""
        voice = self._voices.get(speaker_id)
        if voice is None:
            return []
        rare = [quality for quality in QUALITIES if quality not in _ONLY_DESCRIBE and voice.share(quality, _SHOWN) <= _RARE_SHARE]
        found = []
        for scored in voice.scored:
            shown = [quality for quality, score in zip(QUALITIES, scored.scores, strict=True) if quality in rare and score >= _SHOWN]
            if shown:
                found.append(WaveringLine(scored.line, f"More {_listed(shown)} than {scored.line.speaker_title} almost ever is."))
        return found


def _compared(voice: _Voice, others: Sequence[_Voice], title: str) -> str:
    gaps = _telling_gaps(voice, others)
    more = _gap_phrases({quality: gap for quality, gap in gaps.items() if gap > 0}, "more")
    less = _gap_phrases({quality: -gap for quality, gap in gaps.items() if gap < 0}, "less")
    differences = ", but ".join(", ".join(phrases) for phrases in (more, less) if phrases)
    sentences = [
        (
            f"Compared with the other main characters, {title} is {differences}."
            if differences
            else f"{title} speaks much like the other main characters."
        )
    ]
    usual = mean(other.long_words for other in others)
    if abs(voice.long_words - usual) > _LONG_WORDS_DIFFERENCE * usual:
        sentences.append(f"{title} uses {'more' if voice.long_words > usual else 'fewer'} long words.")
    if voice.rarely_contracts:
        sentences.append(f"{title} rarely contracts words.")
    wavering = [
        f"{quality} in {_portion(voice.share(quality, 2))} lines, and not at all in {_portion(1 - voice.share(quality, 1))}"
        for quality, gap in gaps.items()
        if quality in _STEADY and gap >= _WAVERING_GAP and 1 - voice.share(quality, 1) >= _WAVERING_ABSENCE
    ]
    if wavering:
        sentences.append(f"The voice wavers: {'; '.join(wavering)}.")
    return " ".join(sentences)


def _telling_gaps(voice: _Voice, others: Sequence[_Voice]) -> dict[str, float]:
    """How far the peak of each quality that sets *voice* apart is from the others' peaks, below 0 where it is lower."""
    gaps = {}
    for quality in QUALITIES:
        gap = voice.peaks[quality] - mean(other.peaks[quality] for other in others)
        difference = voice.means[quality] - mean(other.means[quality] for other in others)
        error = math.sqrt(voice.squared_errors[quality] + sum(other.squared_errors[quality] for other in others) / len(others) ** 2)
        if abs(gap) >= _SMALLEST_GAP and abs(difference) >= _STANDARD_ERRORS * error and gap * difference > 0:
            gaps[quality] = gap
    return gaps


def _gap_phrases(gaps: dict[str, float], word: str) -> list[str]:
    """The qualities in words, those with the largest gaps first."""
    sized: dict[str, list[str]] = {}
    for quality, gap in sorted(gaps.items(), key=lambda item: -item[1]):
        size = next(size for smallest, size in _GAP_WORDS if gap >= smallest)
        sized.setdefault(size, []).append(quality)
    return [f"{size}{word} {_listed(qualities)}" for size, qualities in sized.items()]


def _on_its_own(voice: _Voice) -> str:
    often = [
        f"{'usually' if share >= 0.6 else 'often' if share >= 0.3 else 'sometimes'} {quality}"
        for share, quality in sorted(((voice.share(quality, _SHOWN), quality) for quality in QUALITIES), reverse=True)
        if share >= 0.1
    ]
    return f"On their own, their lines are {_listed(often)}." if often else "On their own, no quality stands out in their lines."


def _portion(share: float) -> str:
    return "most" if share >= 0.6 else "about half" if share >= 0.4 else "many" if share >= 0.25 else "a few"


def _listed(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"
