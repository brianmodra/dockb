"""Tests for the data-speakers attribute's reading and writing."""

from dockb.infrastructure.markdown.manual_speakers import parse_speakers_attr, render_speakers_attr


def test_a_missing_attribute_has_no_entries():
    assert not parse_speakers_attr(None)


def test_entries_are_split_on_commas_and_trimmed():
    assert parse_speakers_attr("1:Mary@3fa2, 3:~Jeremiah Adams@9c01") == ["1:Mary@3fa2", "3:~Jeremiah Adams@9c01"]


def test_blank_entries_are_dropped():
    assert parse_speakers_attr("1:Mary@3fa2,, ") == ["1:Mary@3fa2"]


def test_an_entry_that_does_not_parse_is_kept_as_written():
    assert parse_speakers_attr("Mary") == ["Mary"]


def test_no_entries_render_no_attribute():
    assert render_speakers_attr([]) == ""


def test_entries_render_joined_and_escaped():
    assert render_speakers_attr(["1:Mary & Co@3fa2", "2:John@9c01"]) == ' data-speakers="1:Mary &amp; Co@3fa2,2:John@9c01"'
