"""Issue #5: tracked paragraph-mark changes are tied to paragraphs; comments read accepted."""
from __future__ import annotations

from pathlib import Path

import pytest

from wordextract import opc, query
from wordextract.model import NodeKind, View
from wordextract.render import comment_text, render_union_markup
from wordextract.walker import walk_document

from test_walker import _docx

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _mark(kind: str, ident: int = 1) -> str:
    return f'<w:pPr><w:rPr><w:{kind} w:id="{ident}" w:author="A"/></w:rPr></w:pPr>'


def _p(text: str, mark: str = "") -> str:
    return f"<w:p>{mark}<w:r><w:t>{text}</w:t></w:r></w:p>"


def _table(text: str, row_mark: str = "") -> str:
    properties = f'<w:trPr><w:{row_mark} w:id="90" w:author="A"/></w:trPr>' if row_mark else ""
    return f"<w:tbl><w:tr>{properties}<w:tc>{_p(text)}</w:tc></w:tr></w:tbl>"


def _flags(tmp_path, body: str) -> dict[str, tuple[list[str], list[str]]]:
    """``{paragraph text: (start ids, end ids)}`` for every paragraph-like node."""
    parsed = walk_document(opc.Package(_docx(tmp_path, body)))
    streams = {stream.part_id: stream.text for stream in parsed.union_streams}
    return {
        streams[node.part_id][node.spans[0].start : node.spans[0].end]: (
            node.start_break_revisions,
            node.end_break_revisions,
        )
        for node in parsed.nodes
        if node.kind in (NodeKind.PARA, NodeKind.HEADING, NodeKind.LIST_ITEM)
    }


@pytest.mark.parametrize("kind", ["ins", "del", "moveFrom", "moveTo"])
def test_every_schema_form_marks_the_end_and_the_next_start(tmp_path, kind):
    body = _p("Amount due EUR 1", _mark(kind)) + _p("00 in total.") + _p("Later.")
    ident = f"{kind}:1"
    assert _flags(tmp_path, body) == {
        "Amount due EUR 1": ([], [ident]),
        "00 in total.": ([ident], []),
        "Later.": ([], []),
    }


def test_an_inserted_then_deleted_mark_lists_both_and_a_chain_carries(tmp_path):
    both = (
        '<w:pPr><w:rPr><w:ins w:id="1" w:author="A"/>'
        '<w:del w:id="2" w:author="B"/></w:rPr></w:pPr>'
    )
    body = _p("one", both) + f"<w:p>{_mark('del', 3)}</w:p>" + _p("three")
    assert _flags(tmp_path, body) == {
        "one": ([], ["ins:1", "del:2"]),
        "": (["ins:1", "del:2"], ["del:3"]),
        "three": (["del:3"], []),
    }


def test_a_mark_in_the_previous_formatting_is_history_not_a_break_change(tmp_path):
    history = (
        '<w:pPr><w:rPr><w:rPrChange w:id="5" w:author="A"><w:rPr>'
        '<w:del w:id="6" w:author="A"/></w:rPr></w:rPrChange></w:rPr></w:pPr>'
    )
    assert _flags(tmp_path, _p("one", history) + _p("two")) == {
        "one": ([], []),
        "two": ([], []),
    }


def test_the_break_does_not_cross_a_table_or_leave_a_cell(tmp_path):
    cell = f"<w:tc>{_p('in cell', _mark('del', 2))}</w:tc><w:tc>{_p('next cell')}</w:tc>"
    body = _p("before", _mark("del")) + f"<w:tbl><w:tr>{cell}</w:tr></w:tbl>" + _p("after")
    assert _flags(tmp_path, body) == {
        "before": ([], ["del:1"]),
        "in cell": ([], ["del:2"]),
        "next cell": ([], []),
        "after": ([], []),
    }


@pytest.mark.parametrize("row_mark", ["ins", "del"])
def test_the_break_crosses_a_table_whose_every_row_is_tracked(tmp_path, row_mark):
    body = _p("before", _mark("del")) + _table("gone", row_mark) + _p("after")
    flags = _flags(tmp_path, body)
    assert flags["gone"] == ([], [])
    assert flags["after"] == (["del:1"], [])


def test_the_break_passes_through_a_content_control_and_a_bookmark(tmp_path):
    body = (
        _p("one", _mark("del"))
        + '<w:bookmarkStart w:id="9" w:name="b"/>'
        + f"<w:sdt><w:sdtContent>{_p('two', _mark('ins', 2))}</w:sdtContent></w:sdt>"
        + _p("three")
    )
    assert _flags(tmp_path, body) == {
        "one": ([], ["del:1"]),
        "two": (["del:1"], ["ins:2"]),
        "three": (["ins:2"], []),
    }


def test_the_fixture_marks_both_sides_and_still_reports_the_gap():
    parsed = walk_document(opc.Package(FIXTURES / "model" / "deleted_paragraph_mark.docx"))
    assert [(n.start_break_revisions, n.end_break_revisions) for n in parsed.nodes] == [
        ([], ["del:9"]),
        (["del:9"], []),
    ]
    assert parsed.known_gaps == ["paragraph_mark_revision"]


# --- comments read in the accepted view -------------------------------------------------

_COMMENTS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:comment w:id="0" w:author="A">'
    '<w:p><w:r><w:t xml:space="preserve">Limit is </w:t></w:r>'
    '<w:del w:id="1" w:author="A"><w:r><w:delText>100</w:delText></w:r></w:del>'
    '<w:ins w:id="2" w:author="A"><w:r><w:t>250</w:t></w:r></w:ins></w:p>'
    "<w:p><w:r><w:t>Second line.</w:t></w:r></w:p>"
    "</w:comment></w:comments>"
)
_BODY = (
    '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>Clause.</w:t></w:r>'
    '<w:commentRangeEnd w:id="0"/></w:p>'
)


def _commented(tmp_path):
    return _docx(tmp_path, _BODY, comments=_COMMENTS)


def test_comment_text_is_the_accepted_view_and_the_record_keeps_the_union(tmp_path):
    parsed = walk_document(opc.Package(_commented(tmp_path)))
    (comment,) = parsed.comments
    assert comment.text == "Limit is 100250\nSecond line."
    assert comment_text(parsed, comment) == "Limit is 250\nSecond line."
    assert comment_text(parsed, comment, View.ORIGINAL) == "Limit is 100\nSecond line."


def test_query_and_markup_show_the_accepted_comment(tmp_path):
    from wordextract.chunker import chunk
    from wordextract.pipeline import load_terms
    from wordextract.store import Store, body_part_id, ingest

    path = _commented(tmp_path)
    parsed = walk_document(opc.Package(path))
    (built,) = chunk(parsed, body_part_id(parsed))
    markup = render_union_markup(parsed, built)
    assert "Clause. => Limit is 250\nSecond line.[[/comment]]" in markup
    assert "100" not in markup

    store = Store(tmp_path / "store")
    ingest(store, path, registry=load_terms(FIXTURES / "terms" / "synthetic.example.json"))
    (row,) = query.get_comments(store)
    assert row.text == "Limit is 250\nSecond line."
    got = query.get_chunk(store, built.id, View.ACCEPTED.value)
    assert [c.text for c in got.comments] == [row.text]
