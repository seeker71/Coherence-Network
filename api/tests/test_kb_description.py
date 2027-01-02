"""A concept's description ends where a sentence ends, never where a line wraps."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("kb_common", ROOT / "scripts" / "kb_common.py")
kb_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kb_common)

HEAD = "---\nid: lc-x\n# a comment\n---\n\n# Title\n\n"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("> One line. Two sentences.\n\nMore.", "One line. Two sentences."),
        ("> A teaching, a code,\n> a claim. Strip it away.", "A teaching, a code, a claim."),
        ("> Short one. The state of\n> feeling *stays.* Then more.", "Short one. The state of feeling *stays.*"),
        ("> It ends here.\n> The next is left out.", "It ends here."),
        ("> No end at\n> all\n>\n> Another paragraph.", "No end at all"),
        ("> Version 2.5 of\n> it holds. More.", "Version 2.5 of it holds."),
        ("> Alef = 1, … yod = 10, …\n> qof = 100. More.", "Alef = 1, … yod = 10, … qof = 100."),
        ("> It trails\n> off… Then more.", "It trails off…"),
        ("> Rules (~5th c.\n> BCE) hold. More.", "Rules (~5th c. BCE) hold."),
        ("> Ask, *where am\n> I?* — not when. More.", "Ask, *where am I?* — not when."),
        ("> *One shape in\n> many. They are the same.* More.", "*One shape in many.*"),
        ("Plain prose that\nwraps. More.\n\n> A later quote.", "Plain prose that wraps."),
        ("## The Feeling\n\nProse.\n\n> A later quote.", ""),
        ("", ""),
    ],
)
def test_description_ends_with_a_sentence(tmp_path: Path, body: str, expected: str) -> None:
    page = tmp_path / "lc-x.md"
    page.write_text(HEAD + body, encoding="utf-8")
    assert kb_common.extract_description(page.read_text(encoding="utf-8")) == expected
    assert kb_common.parse_concept_file(page)["description"] == expected


def test_no_concept_page_is_cut_off() -> None:
    pages = sorted((ROOT / "docs" / "vision-kb" / "concepts").glob("lc-*.md"))
    assert pages
    cut = {}
    for page in pages:
        text = page.read_text(encoding="utf-8")
        said = kb_common.extract_description(text)
        whole = " ".join(kb_common.opening_paragraph(text))
        if said != whole and not kb_common.SENTENCE_END_RE.search(said[-6:]):
            cut[page.name] = said[-40:]
    assert cut == {}
