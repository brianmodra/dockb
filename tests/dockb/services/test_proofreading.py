"""Tests for the LanguageTool-backed proofreading service."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import pytest

from dockb.services import proofreading as proofreading_module
from dockb.services.nested_quotes import (
    NESTED_DOUBLE_QUOTE_MESSAGE,
    NESTED_DOUBLE_QUOTE_RULE,
    NESTED_SINGLE_QUOTE_MESSAGE,
    NESTED_SINGLE_QUOTE_RULE,
)
from dockb.services.proofreading import (
    DEFAULT_LANGUAGE,
    MAX_TEXT_CHARS,
    ProofreadingDisabledError,
    ProofreadingService,
    ProofreadingUnavailableError,
    QuotePair,
    TextTooLongError,
    UnsupportedLanguageError,
    _find_quote_pair,
    _server_root,
)


@dataclass
class _Match:
    rule_id: str = "MORFOLOGIK_RULE_EN_US"
    category: str = "TYPOS"
    rule_issue_type: str = "misspelling"
    message: str = "Possible spelling mistake"
    offset: int = 0
    error_length: int = 3
    replacements: list[str] = field(default_factory=lambda: ["the"])


class _FakeTool:  # pylint: disable=too-few-public-methods
    def __init__(self, matches: list[_Match], *, error: Exception | None = None) -> None:
        self.matches = matches
        self.error = error
        self.calls: list[str] = []
        self.closed = False

    def check(self, text: str) -> list[_Match]:
        self.calls.append(text)
        if self.error is not None:
            raise self.error
        return self.matches

    def close(self) -> None:
        self.closed = True


class _ToolFactory:  # pylint: disable=too-few-public-methods
    def __init__(self, tool: _FakeTool) -> None:
        self.tool = tool
        self.languages: list[str] = []

    def __call__(self, language: str) -> _FakeTool:
        self.languages.append(language)
        return self.tool


def _service(tool: _FakeTool, **kwargs: object) -> tuple[ProofreadingService, _ToolFactory]:
    factory = _ToolFactory(tool)
    service = ProofreadingService(tool_factory=factory, **kwargs)  # type: ignore[arg-type]
    return service, factory


class TestCheck:
    def test_normalizes_a_match_to_a_paragraph_relative_diagnostic(self) -> None:
        service, _ = _service(
            _FakeTool(
                [
                    _Match(
                        rule_id="MORFOLOGIK_RULE_EN_US",
                        category="TYPOS",
                        rule_issue_type="misspelling",
                        message="Possible spelling mistake",
                        offset=4,
                        error_length=3,
                        replacements=["the", "then"],
                    )
                ]
            )
        )

        [diagnostic] = service.check("the teh cat", "en-US")

        assert diagnostic.rule_id == "MORFOLOGIK_RULE_EN_US"
        assert diagnostic.category == "TYPOS"
        assert diagnostic.severity == "warning"
        assert diagnostic.message == "Possible spelling mistake"
        assert (diagnostic.start, diagnostic.end) == (4, 7)
        assert diagnostic.replacements == ("the", "then")

    def test_marks_diagnostics_overlapping_the_focused_sentence(self) -> None:
        service, _ = _service(
            _FakeTool([_Match(offset=0, error_length=3)]),
        )

        [inside] = service.check("teh cat. good dog.", "en-US", focus_start=0, focus_end=9)
        [outside] = service.check("teh cat. good dog.", "en-US", focus_start=9, focus_end=18)

        assert inside.in_focus is True
        assert outside.in_focus is False

    def test_accepted_words_suppress_their_spelling_diagnostic(self) -> None:
        service, _ = _service(
            _FakeTool([_Match(offset=0, error_length=7, replacements=["Karakas"])]),
        )

        assert service.check("Karakas", "en-US", accepted_words=("karakas",)) == []
        assert len(service.check("Karakas", "en-US", accepted_words=())) == 1

    def test_a_non_spelling_match_is_not_filtered_by_the_glossary(self) -> None:
        service, _ = _service(
            _FakeTool(
                [
                    _Match(
                        rule_id="EN_A_VS_AN",
                        category="GRAMMAR",
                        rule_issue_type="grammar",
                        message="Use 'an'",
                        offset=0,
                        error_length=1,
                    )
                ]
            )
        )

        assert len(service.check("a apple", "en-US", accepted_words=("a",))) == 1

    def test_style_findings_are_information(self) -> None:
        service, _ = _service(
            _FakeTool([_Match(rule_id="STYLE_RULE", category="STYLE", rule_issue_type="style")]),
        )

        [diagnostic] = service.check("text", "en-US")

        assert diagnostic.severity == "info"

    def test_reuses_the_answer_for_the_same_request(self) -> None:
        tool = _FakeTool([_Match()])
        service, factory = _service(tool)

        service.check("the teh cat", "en-US")
        service.check("the teh cat", "en-US")

        assert tool.calls == ["the teh cat"]
        assert factory.languages == ["en-US"]

    def test_the_default_language_is_used_when_none_is_named(self) -> None:
        service, factory = _service(_FakeTool([]), default_language="fr")

        service.check("bonjour", None)

        assert factory.languages == ["fr"]
        assert service.default_language == "fr"

    def test_an_unsupported_default_language_falls_back_to_english(self) -> None:
        service, factory = _service(_FakeTool([]), default_language="klingon")

        service.check("hello", None)

        assert service.default_language == DEFAULT_LANGUAGE
        assert factory.languages == [DEFAULT_LANGUAGE]

    def test_an_unsupported_language_is_rejected(self) -> None:
        service, _ = _service(_FakeTool([]))

        with pytest.raises(UnsupportedLanguageError):
            service.check("hello", "klingon")

    def test_oversized_text_is_rejected(self) -> None:
        service, _ = _service(_FakeTool([]))

        with pytest.raises(TextTooLongError):
            service.check("x" * (MAX_TEXT_CHARS + 1), "en-US")

    def test_disabled_service_refuses_to_check(self) -> None:
        service, factory = _service(_FakeTool([]), enabled=False)

        with pytest.raises(ProofreadingDisabledError):
            service.check("hello", "en-US")
        assert not factory.languages

    def test_an_engine_that_cannot_start_is_reported_as_unavailable(self) -> None:
        def factory(_language: str) -> _FakeTool:
            raise RuntimeError("no java")

        service = ProofreadingService(tool_factory=factory)

        with pytest.raises(ProofreadingUnavailableError):
            service.check("hello", "en-US")

    def test_an_engine_failure_is_reported_as_unavailable(self) -> None:
        service, _ = _service(_FakeTool([], error=RuntimeError("crashed")))

        with pytest.raises(ProofreadingUnavailableError):
            service.check("hello", "en-US")

    def test_an_engine_is_never_checked_concurrently(self) -> None:
        active = 0
        high_water = 0
        state_lock = threading.Lock()

        class _SlowTool:  # pylint: disable=too-few-public-methods
            def check(self, _text: str) -> list[_Match]:
                nonlocal active, high_water
                with state_lock:
                    active += 1
                    high_water = max(high_water, active)
                time.sleep(0.05)
                with state_lock:
                    active -= 1
                return []

            def close(self) -> None:
                pass

        tool = _SlowTool()
        service = ProofreadingService(tool_factory=lambda _language: tool)

        threads = [threading.Thread(target=service.check, args=(text, "en-US")) for text in ("one", "two")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert high_water == 1

    def test_close_stops_every_started_engine(self) -> None:
        tool = _FakeTool([])
        service, _ = _service(tool)
        service.check("one", "en-US")

        service.close()

        assert tool.closed is True

    def test_supported_languages_include_the_default(self) -> None:
        service, _ = _service(_FakeTool([]))

        codes = [code for code, _label in service.supported_languages()]

        assert DEFAULT_LANGUAGE in codes


def test_a_match_holding_an_emoji_ends_where_its_text_does() -> None:
    service, _ = _service(_FakeTool([_Match(offset=3, error_length=5)]))

    (diagnostic,) = service.check("So a\U0001f600bc it is", "en-US")

    assert (diagnostic.start, diagnostic.end) == (3, 7)


class _RecordingFactory:  # pylint: disable=too-few-public-methods
    """Mimics the real tool factory while recording what it was asked to start."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self.tools: list[_RecordingTool] = []

    def __call__(self, language: str, remote_server: str | None) -> _RecordingTool:
        self.calls.append((language, remote_server))
        url = "http://127.0.0.1:8081/v2/" if remote_server is None else f"{remote_server}v2/"
        tool = _RecordingTool(url)
        self.tools.append(tool)
        return tool


class _RecordingTool:  # pylint: disable=too-few-public-methods
    def __init__(self, url: str) -> None:
        self._url = url
        self.closed = False

    def check(self, _text: str) -> list[_Match]:
        return []

    def close(self) -> None:
        self.closed = True


class TestSharedServer:
    def test_server_root_strips_the_v2_path(self) -> None:
        assert _server_root("http://127.0.0.1:8081/v2/") == "http://127.0.0.1:8081/"
        assert _server_root("http://example.test/lt/v2/") == "http://example.test/lt/"

    def test_the_first_language_starts_the_server_and_the_rest_reuse_it(self, monkeypatch) -> None:
        factory = _RecordingFactory()
        monkeypatch.setattr(proofreading_module, "_make_language_tool", factory)
        monkeypatch.delenv("DOCKB_LANGUAGETOOL_URL", raising=False)
        service = ProofreadingService()

        service.check("hello", "en-US")
        service.check("bonjour", "fr")
        service.check("hola", "es")

        assert factory.calls == [
            ("en-US", None),
            ("fr", "http://127.0.0.1:8081/"),
            ("es", "http://127.0.0.1:8081/"),
        ]

    def test_an_operator_supplied_server_is_used_for_every_language(self, monkeypatch) -> None:
        factory = _RecordingFactory()
        monkeypatch.setattr(proofreading_module, "_make_language_tool", factory)
        monkeypatch.setenv("DOCKB_LANGUAGETOOL_URL", "http://lt.example.test:8010")
        service = ProofreadingService()

        service.check("hello", "en-US")
        service.check("bonjour", "fr")

        assert factory.calls == [
            ("en-US", "http://lt.example.test:8010"),
            ("fr", "http://lt.example.test:8010"),
        ]

    def test_close_stops_the_shared_server_and_every_client(self, monkeypatch) -> None:
        factory = _RecordingFactory()
        monkeypatch.setattr(proofreading_module, "_make_language_tool", factory)
        monkeypatch.delenv("DOCKB_LANGUAGETOOL_URL", raising=False)
        service = ProofreadingService()
        service.check("hello", "en-US")
        service.check("bonjour", "fr")

        service.close()

        assert [tool.closed for tool in factory.tools] == [True, True]


class TestQuotePair:
    OPEN_DOUBLE = "\u201c"
    CLOSE_DOUBLE = "\u201d"
    OPEN_SINGLE = "\u2018"
    CLOSE_SINGLE = "\u2019"

    def test_a_quote_rule_carries_its_pair_through_the_service(self) -> None:
        service, _ = _service(
            _FakeTool(
                [
                    _Match(
                        rule_id="EN_QUOTES",
                        category="",
                        rule_issue_type="",
                        offset=6,
                        error_length=1,
                        message=f"In English, the correct closing quote is {self.CLOSE_DOUBLE}",
                    )
                ]
            )
        )

        [diagnostic] = service.check('"hello"', "en-US")

        assert diagnostic.pair == QuotePair(self.CLOSE_DOUBLE, 0, 1, self.OPEN_DOUBLE)

    def test_an_unpaired_opener_is_paired_with_a_trailing_straight_quote(self) -> None:
        text = f'{self.OPEN_DOUBLE}hello"'

        pair = _find_quote_pair(
            text,
            0,
            1,
            "EN_UNPAIRED_BRACKETS",
            f"Unpaired symbol: '{self.CLOSE_DOUBLE}' seems to be missing",
        )

        assert pair == QuotePair(self.OPEN_DOUBLE, 6, 7, self.CLOSE_DOUBLE)

    def test_a_straight_closer_is_paired_with_its_opener(self) -> None:
        text = '"hello"'

        pair = _find_quote_pair(
            text,
            6,
            7,
            "EN_QUOTES",
            f"In English, the correct closing quote is {self.CLOSE_DOUBLE}",
        )

        assert pair == QuotePair(self.CLOSE_DOUBLE, 0, 1, self.OPEN_DOUBLE)

    def test_no_partner_yields_no_pair(self) -> None:
        text = f"{self.OPEN_DOUBLE}hello"

        pair = _find_quote_pair(
            text,
            0,
            1,
            "EN_UNPAIRED_BRACKETS",
            f"Unpaired symbol: '{self.CLOSE_DOUBLE}' seems to be missing",
        )

        assert pair is None

    def test_a_non_quote_character_is_ignored(self) -> None:
        pair = _find_quote_pair("(hello", 0, 1, "EN_UNPAIRED_BRACKETS", "Unpaired symbol: ')' seems to be missing")

        assert pair is None

    def test_a_non_quote_rule_is_ignored(self) -> None:
        pair = _find_quote_pair(f'{self.OPEN_DOUBLE}hello"', 0, 1, "SOME_OTHER_RULE", "")

        assert pair is None

    def test_an_apostrophe_is_not_taken_as_a_single_quote_closer(self) -> None:
        text = f"{self.OPEN_SINGLE}don{self.CLOSE_SINGLE}t stop"

        pair = _find_quote_pair(
            text,
            0,
            1,
            "EN_UNPAIRED_BRACKETS",
            f"Unpaired symbol: '{self.CLOSE_SINGLE}' seems to be missing",
        )

        assert pair is None

    def test_a_single_quote_pair_is_fixed(self) -> None:
        text = f"{self.OPEN_SINGLE}hello{self.CLOSE_SINGLE}"

        pair = _find_quote_pair(
            text,
            0,
            1,
            "EN_UNPAIRED_BRACKETS",
            f"Unpaired symbol: '{self.CLOSE_SINGLE}' seems to be missing",
        )

        assert pair == QuotePair(self.OPEN_SINGLE, 6, 7, self.CLOSE_SINGLE)


class TestNestedDoubleQuote:
    TEXT = "“I am too. There is a place called “Caffè Della Fede” near the Uni.”"
    INNER_START = TEXT.index("“Caffè")
    INNER_END = TEXT.index("” near") + 1

    def test_a_quote_inside_a_quotation_is_a_warning_over_the_inner_quote(self) -> None:
        service, _ = _service(_FakeTool([]))

        [diagnostic] = service.check(self.TEXT, "en-US")

        assert diagnostic.rule_id == NESTED_DOUBLE_QUOTE_RULE
        assert diagnostic.severity == "warning"
        assert diagnostic.message == NESTED_DOUBLE_QUOTE_MESSAGE
        assert (diagnostic.start, diagnostic.end) == (self.INNER_START, self.INNER_END)
        assert diagnostic.replacements == ()
        assert diagnostic.pair is None

    def test_the_warning_is_added_to_the_engine_diagnostics(self) -> None:
        service, _ = _service(_FakeTool([_Match(offset=1, error_length=1)]))

        rule_ids = [diagnostic.rule_id for diagnostic in service.check(self.TEXT, "en-US")]

        assert sorted(rule_ids) == sorted(["MORFOLOGIK_RULE_EN_US", NESTED_DOUBLE_QUOTE_RULE])

    def test_the_warning_is_in_focus_when_it_overlaps_the_focused_sentence(self) -> None:
        service, _ = _service(_FakeTool([]))
        sentence_break = self.TEXT.index(" There")

        [inside] = service.check(self.TEXT, "en-US", focus_start=sentence_break, focus_end=len(self.TEXT))
        [outside] = service.check(self.TEXT, "en-US", focus_start=0, focus_end=sentence_break)

        assert inside.in_focus is True
        assert outside.in_focus is False

    def test_accepted_words_do_not_hide_the_warning(self) -> None:
        service, _ = _service(_FakeTool([]))

        diagnostics = service.check(self.TEXT, "en-US", accepted_words=("caffè", "della", "fede"))

        assert [diagnostic.rule_id for diagnostic in diagnostics] == [NESTED_DOUBLE_QUOTE_RULE]

    def test_the_document_says_which_kind_of_quote_may_not_be_nested(self) -> None:
        service, _ = _service(_FakeTool([]))
        text = "'He said 'never' to me,' she said. “Not “ever” there.”"

        [single] = service.check(text, "en-US", dialogue_quotes="single")
        [double] = service.check(text, "en-US", dialogue_quotes="double")

        assert (single.rule_id, single.message) == (NESTED_SINGLE_QUOTE_RULE, NESTED_SINGLE_QUOTE_MESSAGE)
        assert text[single.start : single.end] == "'never'"
        assert double.rule_id == NESTED_DOUBLE_QUOTE_RULE
        assert text[double.start : double.end] == "“ever”"
