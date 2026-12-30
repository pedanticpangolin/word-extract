"""XML comments and processing instructions never cut text short (docs/comment-truncation-fix.md).

``element.text`` stops at the first child node, so a comment kept in the tree turned
``PAY <!--x-->NOTHING`` into ``PAY ``. Every document here is synthetic: built by the test,
or a committed fixture with noise added.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from docextract_core import encode
from wordextract import opc
from wordextract.walker import walk_document

FIXTURES = sorted((Path(__file__).resolve().parents[1] / "fixtures").glob("*.docx"))

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
RT15 = "http://schemas.microsoft.com/office/2011/relationships/commentsExtended"

NOISE = "<!--x--><?p i?>"
_TAG_AND_TEXT = re.compile(r"(<(?![?!])[^>]*>)([^<]*)")


def _noisy(xml: str) -> str:
    """``xml`` with a comment and a PI after every tag and in the middle of every text."""

    def add(match: re.Match[str]) -> str:
        tag, text = match.groups()
        cut = len(text) // 2
        if "&" in text:
            cut = text.index("&")  # never inside an entity reference
        return tag + NOISE + text[:cut] + NOISE + text[cut:]

    body = _TAG_AND_TEXT.sub(add, xml)
    # ... and before the root element
    return re.sub(r"^(<\?xml[^>]*\?>)?", lambda m: (m[0] or "") + NOISE, body, count=1)


def _rewrite(source: Path, target: Path) -> Path:
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(target, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename.endswith((".xml", ".rels")):
                data = _noisy(data.decode("utf-8-sig")).encode("utf-8")
            zout.writestr(info.filename, data)
    return target


def _rels(items):
    return (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="r{i}" Type="{kind if "://" in kind else R + kind}" Target="{target}"/>'
            for i, (kind, target) in enumerate(items)
        )
        + "</Relationships>"
    )


def _part(root, inner):
    return f'<w:{root} xmlns:w="{W}" xmlns:w14="{W14}">{inner}</w:{root}>'


def _p(text, p_pr=""):
    return f"<w:p>{p_pr}<w:r><w:t>{text}</w:t></w:r></w:p>"


def _build(path: Path) -> Path:
    """One document with text in every part the walk reads."""
    body = (
        _p("Heading words", '<w:pPr><w:pStyle w:val="Custom"/></w:pPr>')
        + _p("Item words", '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>')
        + "<w:p><w:commentRangeStart w:id='0'/>"
        '<w:del w:id="1" w:author="a"><w:r><w:delText>OLD TERMS</w:delText></w:r></w:del>'
        '<w:ins w:id="2" w:author="a"><w:r><w:t>NEW TERMS</w:t></w:r></w:ins>'
        "<w:commentRangeEnd w:id='0'/><w:r><w:commentReference w:id='0'/></w:r></w:p>"
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>REF x</w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>field result</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        f"<w:tbl><w:tr><w:tc>{_p('cell words')}</w:tc></w:tr></w:tbl>"
        # no paraId and no text: the id is the position, so sibling counting shows
        "<w:p/>"
    )
    parts = {
        "word/document.xml": _part("document", f"<w:body>{body}</w:body>"),
        "word/styles.xml": _part(
            "styles",
            '<w:style w:styleId="Custom"><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>',
        ),
        "word/numbering.xml": _part(
            "numbering",
            '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="3"/>'
            '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum>'
            '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>',
        ),
        "word/comments.xml": _part(
            "comments",
            '<w:comment w:id="0" w:author="a"><w:p w14:paraId="0000000A"><w:r>'
            "<w:t>remark words</w:t></w:r></w:p></w:comment>",
        ),
        "word/commentsExtended.xml": f'<w15:commentsEx xmlns:w15="{W15}">'
        '<w15:commentEx w15:paraId="0000000A" w15:done="1"/></w15:commentsEx>',
        "word/header1.xml": _part("hdr", _p("header words")),
        "word/footer1.xml": _part("ftr", _p("footer words")),
        "word/footnotes.xml": _part("footnotes", f'<w:footnote w:id="1">{_p("footnote words")}</w:footnote>'),
        "word/endnotes.xml": _part("endnotes", f'<w:endnote w:id="1">{_p("endnote words")}</w:endnote>'),
    }
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        z.writestr("_rels/.rels", _rels([("officeDocument", "word/document.xml")]))
        z.writestr(
            "word/_rels/document.xml.rels",
            _rels(
                [
                    ("styles", "styles.xml"),
                    ("numbering", "numbering.xml"),
                    ("comments", "comments.xml"),
                    (RT15, "commentsExtended.xml"),
                    ("header", "header1.xml"),
                    ("footer", "footer1.xml"),
                    ("footnotes", "footnotes.xml"),
                    ("endnotes", "endnotes.xml"),
                ]
            ),
        )
        for name, data in parts.items():
            z.writestr(name, data)
    return path


def _parse(path):
    return walk_document(opc.Package(path))


@pytest.mark.parametrize("noise", ["<!--x-->", "<?p i?>", "<!---->", "<!--x--><!--y--><?p?>"])
@pytest.mark.parametrize("tag", ["t", "delText"])
def test_noise_inside_a_text_element_does_not_cut_it(tmp_path, noise, tag):
    run = f"<w:r><w:{tag}>PAY {noise}NOTH{noise}ING</w:{tag}></w:r>"
    if tag == "delText":
        run = f'<w:del w:id="1">{run}</w:del>'
    path = _build(tmp_path / "base.docx")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp_path / "case.docx", "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename == "word/document.xml":
                data = _part("document", f"<w:body><w:p>{run}</w:p></w:body>").encode()
            zout.writestr(info.filename, data)
    assert _parse(tmp_path / "case.docx").union_streams[0].text == "PAY NOTHING\n"


def test_noise_everywhere_in_every_part_changes_nothing(tmp_path):
    clean = _build(tmp_path / "clean.docx")
    noisy = _rewrite(clean, tmp_path / "noisy.docx")
    expected = _parse(clean)
    text = "".join(stream.text for stream in expected.union_streams)
    for words in (
        "Heading words", "Item words", "OLD TERMS", "NEW TERMS", "field result", "cell words",
        "header words", "footer words", "footnote words", "endnote words", "remark words",
    ):
        assert words in text
    assert [node.numbering_label for node in expected.nodes if node.numbering_label] == ["3."]
    assert [comment.resolved for comment in expected.comments] == [True]
    assert any(node.id.startswith("path:") for node in expected.nodes)
    assert encode(_parse(noisy)) == encode(expected)


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda path: path.stem)
def test_a_noisy_fixture_parses_like_the_fixture(tmp_path, fixture):
    noisy = _rewrite(fixture, tmp_path / fixture.name)
    assert encode(_parse(noisy)) == encode(_parse(fixture))


def test_text_in_parts_the_walk_does_not_read_is_whole_too(tmp_path):
    """Document properties: the library only hands the tree on, which must not be cut."""
    path = tmp_path / "props.docx"
    core = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
    with zipfile.ZipFile(_build(tmp_path / "base.docx")) as zin, zipfile.ZipFile(path, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename == "_rels/.rels":
                data = _rels([("officeDocument", "word/document.xml"), (core, "docProps/core.xml")])
            zout.writestr(info.filename, data)
        zout.writestr("docProps/core.xml", f"<p><title>PAY {NOISE}NOTHING</title></p>")
    assert opc.Package(path).part("docProps/core.xml").tree[0].text == "PAY NOTHING"


def test_a_part_holding_only_noise_is_empty(tmp_path):
    path = tmp_path / "empty.docx"
    with zipfile.ZipFile(_build(tmp_path / "base.docx")) as zin, zipfile.ZipFile(path, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename == "word/header1.xml":
                data = _part("hdr", NOISE)
            zout.writestr(info.filename, data)
    header = opc.Package(path).headers()[0]
    assert header.empty and not header.has_text
