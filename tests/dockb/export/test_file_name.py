import pytest

from dockb.export.file_name import export_file_name


@pytest.mark.parametrize(
    ("title", "headings", "expected"),
    [
        ("Linchpin", None, "Linchpin.docx"),
        ("Linchpin", [["Chapter Six"]], "Linchpin - Chapter Six.docx"),
        ("Linchpin", [["Chapter Six", "Setup"]], "Linchpin - Chapter Six Setup.docx"),
        ("Linchpin", [["Chapter Six"], ["Chapter Seven"]], "Linchpin - chapters.docx"),
        ("What? / Who: me", [["Chapter Six: Setup"]], "What Who me - Chapter Six Setup.docx"),
        ("Été", None, "Été.docx"),
        ("Etc.", None, "Etc.docx"),
        ("???", [["***"]], "Manuscript - chapter.docx"),
    ],
)
def test_the_file_is_named_after_the_document_and_a_single_chapter(title: str, headings: list[list[str]] | None, expected: str) -> None:
    assert export_file_name(title, headings, "docx") == expected


def test_a_long_name_fits_a_file_system() -> None:
    name = export_file_name("é" * 300, [["ß" * 300]], "docx")
    assert len(name.encode()) < 240
    assert name.endswith("ß.docx")
