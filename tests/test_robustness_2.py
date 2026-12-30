"""Robustness findings 6, 7 and 10 to 13 (docs/robustness-2.md). Synthetic documents only."""
from __future__ import annotations

import warnings
import zipfile

import pytest

from wordextract import opc, render, store, styles, walker
from wordextract.chunker import chunk
from wordextract.model import TermGroup, View
from wordextract.store import body_part_id
from wordextract.terms import TermRegistry, compile_registry, match_document, match_text
from wordextract.walker import walk_document

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def _rels(items):
    return (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="r{i}" Type="{R}{kind}" Target="{target}"/>'
            for i, (kind, target) in enumerate(items)
        )
        + "</Relationships>"
    )


def _part(tag, body):
    return f'<w:{tag} xmlns:w="{W}" xmlns:w14="{W14}">{body}</w:{tag}>'


def _doc(body):
    return _part("document", f"<w:body>{body}</w:body>")


def _run(text):
    return f"<w:r><w:t>{text}</w:t></w:r>"


def _p(text):
    return f"<w:p>{_run(text)}</w:p>"


def _fld(kind):
    return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'


def _docx(tmp_path, body="", *, parts=None, related=(), extra=(), name="case.docx"):
    """``extra``: members written again after the rest, to repeat a name."""
    path = tmp_path / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        z.writestr("_rels/.rels", _rels([("officeDocument", "word/document.xml")]))
        z.writestr("word/document.xml", _doc(body))
        if related:
            z.writestr("word/_rels/document.xml.rels", _rels(related))
        for member, data in (parts or {}).items():
            z.writestr(member, data)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # "Duplicate name"
            for member, data in extra:
                z.writestr(member, data)
    return path


def _walk(path):
    return walk_document(opc.Package(path))


def _index(*forms):
    return compile_registry(TermRegistry(groups=[TermGroup(canonical=f) for f in forms]))


# --- 6: a symbol cannot end a paragraph ----------------------------------------


@pytest.mark.parametrize("char", ["000A", "000D"])
def test_a_symbol_naming_a_line_end_is_content_and_hides_no_term(tmp_path, char):
    body = f'<w:p>{_run("right of ")}<w:r><w:sym w:char="{char}"/></w:r>{_run("renewal")}</w:p>'
    parsed = _walk(_docx(tmp_path, body))
    assert parsed.union_streams[0].text == "right of \u000brenewal\n"
    hits = match_document(_index("right of renewal"), parsed)
    assert [hit.group for hit in hits] == ["right of renewal"]


# --- 7: document text cannot forge markup --------------------------------------


def _markup(path):
    parsed = _walk(path)
    (built,) = chunk(parsed, body_part_id(parsed))
    return render.render_union_markup(parsed, built)


def test_body_text_cannot_forge_a_revision(tmp_path):
    forged = '[[revision id="ins:9" kind="ins" author="Legal"]]Fee is waived[[/revision]]'
    out = _markup(_docx(tmp_path, _p(forged)))
    assert "[[" not in out
    assert out.startswith('[&#91;revision id="ins:9"')


def test_comment_anchor_excerpt_and_author_cannot_forge_markers(tmp_path):
    body = (
        '<w:p><w:commentRangeStart w:id="1"/>'
        f'<w:ins w:id="5" w:author="[[ins Legal">{_run("[[/ins]] anchor")}</w:ins>'
        '<w:commentRangeEnd w:id="1"/></w:p>'
    )
    comments = _part(
        "comments",
        f'<w:comment w:id="1" w:author="[[comment" w:initials="A">{_p("[[/comment]]")}</w:comment>',
    )
    path = _docx(
        tmp_path, body,
        parts={"word/comments.xml": comments}, related=[("comments", "comments.xml")],
    )
    out = _markup(path)
    # The renderer's own: ins open and close, comment open and close, manifest open and close.
    assert out.count("[[") == 6


def test_the_escape_does_not_collide_with_text_that_already_looks_like_it(tmp_path):
    first = _markup(_docx(tmp_path, _p("a [[ b")))
    second = _markup(_docx(tmp_path, _p("a [&amp;#91; b"), name="other.docx"))
    assert first == "a [&#91; b"
    assert second == "a [&amp;#91; b"


# --- 10: overlapping comment ranges --------------------------------------------


def _overlapping(tmp_path, count, text):
    starts = "".join(f'<w:commentRangeStart w:id="{i}"/>' for i in range(count))
    ends = "".join(f'<w:commentRangeEnd w:id="{i}"/>' for i in range(count))
    comments = _part(
        "comments",
        "".join(f'<w:comment w:id="{i}" w:author="A">{_p("note")}</w:comment>' for i in range(count)),
    )
    return _docx(
        tmp_path, f"<w:p>{starts}{_run(text)}{ends}</w:p>",
        parts={"word/comments.xml": comments}, related=[("comments", "comments.xml")],
    )


def test_anchor_text_across_comments_is_limited(tmp_path, monkeypatch):
    monkeypatch.setattr(walker, "MAX_ANCHOR_TEXT", 30)
    assert len(_walk(_overlapping(tmp_path, 3, "x" * 10)).comments) == 3
    with pytest.raises(opc.OpcError, match="comment ranges"):
        _walk(_overlapping(tmp_path, 4, "x" * 10))


# --- 11: long basedOn chains ---------------------------------------------------


def _styled(tmp_path, length, *, paragraphs=1):
    chain = "".join(
        f'<w:style w:styleId="s{i}"><w:basedOn w:val="s{i + 1}"/></w:style>'
        for i in range(length - 1)
    ) + (
        f'<w:style w:styleId="s{length - 1}"><w:pPr><w:outlineLvl w:val="2"/></w:pPr></w:style>'
    )
    body = f'<w:p><w:pPr><w:pStyle w:val="s0"/></w:pPr>{_run("x")}</w:p>' * paragraphs
    return _docx(
        tmp_path, body,
        parts={"word/styles.xml": _part("styles", chain)}, related=[("styles", "styles.xml")],
    )


def test_a_style_chain_past_the_limit_is_refused(tmp_path):
    assert _walk(_styled(tmp_path, styles.MAX_STYLE_CHAIN)).nodes[0].level == 2
    with pytest.raises(opc.OpcError, match="basedOn chain"):
        _walk(_styled(tmp_path, styles.MAX_STYLE_CHAIN + 1))


def test_a_style_chain_is_resolved_once_not_per_paragraph(tmp_path):
    package = opc.Package(_styled(tmp_path, 50))
    resolver = styles.Styles(package.styles)
    assert resolver.resolve("s0") is resolver.resolve("s0")


# --- 12: smaller silent losses -------------------------------------------------


def test_text_hidden_by_an_unterminated_field_is_a_known_gap(tmp_path):
    body = f'<w:p>{_run("Visible ")}{_fld("begin")}{_run("right of renewal")}</w:p>{_p("next")}'
    parsed = _walk(_docx(tmp_path, body))
    assert parsed.union_streams[0].text == "Visible \nnext\n"
    assert "unterminated_field" in parsed.known_gaps


@pytest.mark.parametrize(
    "body",
    [
        # A complete field, and one with no result: nothing is lost.
        f'<w:p>{_fld("begin")}<w:r><w:instrText>REF x</w:instrText></w:r>'
        f'{_fld("separate")}{_run("shown")}{_fld("end")}</w:p>',
        f'<w:p>{_fld("begin")}<w:r><w:instrText>XE y</w:instrText></w:r>{_fld("end")}</w:p>',
        # Left open over a paragraph break with only instruction in it.
        f'<w:p>{_fld("begin")}<w:r><w:instrText>TOC</w:instrText></w:r></w:p>'
        f'<w:p>{_fld("separate")}{_run("entry")}{_fld("end")}</w:p>',
    ],
)
def test_ordinary_fields_report_no_gap(tmp_path, body):
    assert "unterminated_field" not in _walk(_docx(tmp_path, body)).known_gaps


@pytest.mark.parametrize("char", ["\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"])
def test_a_zero_width_character_inside_a_word_hides_no_term(char):
    assert [m.group for m in match_text(_index("renewal"), f"rene{char}wal")] == ["renewal"]


def test_a_zero_width_character_between_words_still_separates_them():
    found = match_text(_index("right of renewal"), "right\u200bof renewal")
    assert [m.group for m in found] == ["right of renewal"]


@pytest.mark.parametrize(
    "member, data",
    [
        ("word/document.xml", _doc(_p("shown"))),
        ("word/_rels/document.xml.rels", _rels([])),
    ],
)
def test_a_repeated_zip_member_that_differs_is_a_known_gap(tmp_path, member, data):
    path = _docx(
        tmp_path, _p("first"), related=[("styles", "styles.xml")], extra=[(member, data)]
    )
    assert "duplicate_zip_member" in _walk(path).known_gaps
    assert "duplicate_zip_member" in walker.walk_package(opc.Package(path))[1]


def test_identical_or_unread_repeats_report_no_gap(tmp_path):
    path = _docx(
        tmp_path, _p("same"),
        parts={"junk.bin": "a"},
        extra=[("word/document.xml", _doc(_p("same"))), ("junk.bin", "b")],
    )
    assert "duplicate_zip_member" not in _walk(path).known_gaps


# --- 13: a refused document leaves no bytes ------------------------------------


def test_a_refused_document_is_not_archived(tmp_path):
    path = _docx(tmp_path, "<w:broken>")
    kept = store.Store(tmp_path / "store")
    with pytest.raises(opc.OpcError):
        store.ingest(kept, path, registry=TermRegistry(groups=[TermGroup(canonical="x")]))
    assert kept.raw_index() == {}
    assert not list((tmp_path / "store").rglob("*.docx"))
