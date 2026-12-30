"""Untrusted input: limits, refusals and messages (docs/input-robustness-fixes.md).

Every document here is built by the test. Limits are lowered with ``monkeypatch`` where
reaching the real one would be slow; the real values are exercised once each where cheap.
"""
from __future__ import annotations

import struct
import time
import zipfile

import pytest

from wordextract import opc, walker
from wordextract.cli import main
from wordextract.model import View
from wordextract.views import project
from wordextract.walker import walk_document

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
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


def _doc(body):
    return f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'


def _p(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def _docx(tmp_path, body="", *, raw=None, main="word/document.xml", parts=None, related=()):
    path = tmp_path / "case.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        z.writestr("_rels/.rels", _rels([("officeDocument", main)]))
        z.writestr(main, _doc(body) if raw is None else raw)
        if related:
            z.writestr("word/_rels/document.xml.rels", _rels(related))
        for name, data in (parts or {}).items():
            z.writestr(name, data)
    return path


def _walk(path):
    return walk_document(opc.Package(path))


def _refused(path, match):
    with pytest.raises(opc.OpcError, match=match):
        _walk(path)


# --- 1: memory -----------------------------------------------------------------


def test_a_package_of_endless_tags_is_refused_before_it_is_parsed(tmp_path):
    path = _docx(tmp_path, "<w:p/>" * (opc.MAX_MARKUP + 1))
    assert path.stat().st_size < 200_000
    _refused(path, "XML tags")


def test_the_tag_limit_is_counted_across_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(opc, "MAX_MARKUP", 100)
    header = f'<w:hdr xmlns:w="{W}">{"<w:p/>" * 60}</w:hdr>'
    path = _docx(
        tmp_path, "<w:p/>" * 60, parts={"word/header1.xml": header},
        related=[("header", "header1.xml")],
    )
    _refused(path, "XML tags")


def test_the_block_limit_refuses_rather_than_truncates(tmp_path, monkeypatch):
    monkeypatch.setattr(walker, "MAX_NODES", 3)
    assert len(_walk(_docx(tmp_path, _p("a") * 3)).nodes) == 3
    _refused(_docx(tmp_path, _p("a") * 4), "other blocks")


def test_text_held_by_many_containers_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(walker, "MAX_CONTAINED_TEXT", 1000)
    nested = _p("x" * 200)
    for _ in range(6):
        nested = f"<w:sdt><w:sdtContent>{nested}</w:sdtContent></w:sdt>"
    _refused(_docx(tmp_path, nested), "nested blocks")


def test_deeply_nested_revisions_are_refused(tmp_path):
    def nested(depth):
        opening = "".join(f'<w:ins w:id="{n}">' for n in range(depth))
        return f"<w:p>{opening}<w:r><w:t>a</w:t></w:r>{'</w:ins>' * depth}</w:p>"

    assert len(_walk(_docx(tmp_path, nested(walker.MAX_REVISION_DEPTH))).revisions) == 32
    _refused(_docx(tmp_path, nested(walker.MAX_REVISION_DEPTH + 1)), "nested more than")


@pytest.mark.parametrize(
    "mark",
    ['<w:ins w:id="{n}"/>', '<w:commentRangeStart w:id="{n}"/>'],
    ids=["revisions", "comment-markers"],
)
def test_the_mark_limit_refuses(tmp_path, monkeypatch, mark):
    monkeypatch.setattr(walker, "MAX_MARKS", 3)
    body = "".join(mark.format(n=n) for n in range(4))
    _refused(_docx(tmp_path, f"<w:p>{body}</w:p>"), "comment markers")


def test_endless_open_move_ranges_are_refused(tmp_path):
    starts = "".join(
        f'<w:moveFromRangeStart w:id="{n}" w:name="m"/>'
        for n in range(walker.MAX_OPEN_MOVE_RANGES + 1)
    )
    _refused(_docx(tmp_path, f"<w:p>{starts}</w:p>"), "move ranges")


# --- 2: quadratic walk ---------------------------------------------------------


@pytest.mark.parametrize(
    "body, related, parts",
    [
        pytest.param(_p("x") * 30_000, (), {}, id="siblings"),
        pytest.param(
            _p("x"),
            [("comments", "comments.xml")],
            {
                "word/comments.xml": f'<w:comments xmlns:w="{W}">'
                + "".join(f'<w:comment w:id="{n}">{_p("c")}</w:comment>' for n in range(16_000))
                + "</w:comments>"
            },
            id="comments",
        ),
        pytest.param(
            "<w:p>"
            + "".join(f'<w:ins w:id="1" w:author="a{n}"/>' for n in range(30_000))
            + "</w:p>",
            (),
            {},
            id="one-revision-id",
        ),
        pytest.param(
            "<w:p><w:r>"
            + '<w:fldChar w:fldCharType="begin"/><w:fldChar w:fldCharType="separate"/>' * 100_000
            + "<w:t>a</w:t>" * 100_000
            + "</w:r></w:p>",
            (),
            {},
            id="nested-fields",
        ),
    ],
)
def test_the_walk_is_not_quadratic(tmp_path, body, related, parts):
    """Each took 15 s or more when quadratic and takes about a second now."""
    path = _docx(tmp_path, body, parts=parts, related=related)
    started = time.process_time()
    _walk(path)
    assert time.process_time() - started < 8


def test_source_refs_still_count_skipped_siblings(tmp_path):
    body = _p("a") + "<!-- c --><w:sectPr/>" + _p("b")
    assert [n.source_ref for n in _walk(_docx(tmp_path, body)).nodes] == [
        "word/document.xml#body[0]/p[0]",
        "word/document.xml#body[0]/p[2]",
    ]


# --- 3: numbering --------------------------------------------------------------

_NUMBERED = '<w:p><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:p>'


def _numbered(tmp_path, *, start="1", template="%1.", fmt="decimal", override="", count=2):
    numbering = (
        f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0">'
        f'<w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{template}"/>'
        f'</w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>{override}'
        "</w:num></w:numbering>"
    )
    path = _docx(
        tmp_path, _NUMBERED * count, parts={"word/numbering.xml": numbering},
        related=[("numbering", "numbering.xml")],
    )
    parsed = _walk(path)
    return [n.numbering_label for n in parsed.nodes], parsed.known_gaps


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"start": "3000000000", "fmt": "upperRoman"}, id="roman-3e9"),
        pytest.param({"start": "9" * 4300}, id="4300-digits"),
        pytest.param({"start": "9" * 5000}, id="5000-digits"),
        pytest.param({"template": "%1" * 500_000}, id="template"),
        pytest.param({"fmt": "bullet", "template": "-" * 500_000}, id="bullet"),
        pytest.param(
            {
                "override": '<w:lvlOverride w:ilvl="0">'
                '<w:startOverride w:val="1000000000000000"/></w:lvlOverride>'
            },
            id="start-override",
        ),
    ],
)
def test_numbering_past_its_limit_labels_nothing_and_says_so(tmp_path, kwargs):
    labels, gaps = _numbered(tmp_path, **kwargs)
    assert labels == [None, None]
    assert "numbering_value_out_of_range" in gaps


def test_roman_past_its_range_is_written_in_decimal(tmp_path):
    labels, gaps = _numbered(tmp_path, start="32768", fmt="upperRoman", count=1)
    assert labels == ["32768."]
    assert "numbering_value_out_of_range" in gaps


def test_ordinary_numbering_is_unchanged(tmp_path):
    labels, gaps = _numbered(tmp_path, start="1999", fmt="upperRoman")
    assert labels == ["MCMXCIX.", "MM."]
    assert "numbering_value_out_of_range" not in gaps


# --- 4: DTDs in any encoding ---------------------------------------------------

_DTD = '<!DOCTYPE d [<!ENTITY s "SECRETCLAUSE">]>'


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_a_utf16_part_cannot_carry_a_dtd(tmp_path, encoding):
    text = '<?xml version="1.0" encoding="UTF-16"?>' + _DTD + _doc(_p("before &s; AFTER"))
    _refused(_docx(tmp_path, raw=text.encode(encoding)), "DOCTYPE")


def test_a_utf16_part_without_a_dtd_still_reads(tmp_path):
    text = '<?xml version="1.0" encoding="UTF-16"?>' + _doc(_p("plain"))
    parsed = _walk(_docx(tmp_path, raw=text.encode("utf-16")))
    assert parsed.union_streams[0].text == "plain\n"


def test_an_encoding_that_could_hide_markup_is_refused(tmp_path):
    raw = b'<?xml version="1.0" encoding="UTF-7"?>+ADw-a/+AD4-'
    _refused(_docx(tmp_path, raw=raw), "unsupported XML encoding|not well-formed")


# --- 5: an unrecognised main part ----------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "<html/>",
        '<w:document xmlns:w="urn:other"><w:body/></w:document>',
        f'<w:document xmlns:w="{W}"/>',
    ],
)
def test_a_main_part_that_is_not_a_document_is_refused(tmp_path, raw):
    _refused(_docx(tmp_path, raw=raw), "w:document with a w:body")


@pytest.mark.parametrize("main", ["word/document.bin", "word/DOCUMENT.XML"])
def test_the_main_part_is_read_whatever_it_is_called(tmp_path, main):
    parsed = _walk(_docx(tmp_path, _p("CONTRACT"), main=main))
    assert parsed.union_streams[0].text == "CONTRACT\n"


def test_a_main_part_that_is_not_xml_is_refused(tmp_path):
    _refused(_docx(tmp_path, raw=b"\x89PNG", main="word/document.bin"), "not well-formed")


def test_an_empty_body_is_a_document(tmp_path):
    assert _walk(_docx(tmp_path)).union_streams == []


# --- 8: exception types and the CLI --------------------------------------------


def _patched(path, offset_in_header, value, signature=b"PK\x01\x02"):
    """Overwrite bytes of the last central-directory entry (the main part's)."""
    data = bytearray(path.read_bytes())
    at = data.rindex(signature) + offset_in_header
    data[at : at + len(value)] = value
    path.write_bytes(bytes(data))
    return path


def test_a_corrupt_deflate_stream_is_an_opc_error(tmp_path):
    path = _docx(tmp_path, _p("x") * 50)
    data = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")
    at = info.header_offset + 30 + len(info.filename) + len(info.extra)
    data[at : at + 8] = b"\xff" * 8
    path.write_bytes(bytes(data))
    _refused(path, "cannot read member")


@pytest.mark.parametrize(
    "offset, value",
    [
        pytest.param(10, struct.pack("<H", 12), id="bzip2-method"),
        pytest.param(6, struct.pack("<H", 99), id="version-needed"),
    ],
)
def test_a_lying_zip_header_is_an_opc_error(tmp_path, offset, value):
    path = _patched(_docx(tmp_path, _p("x")), offset, value)
    with pytest.raises(opc.OpcError):
        opc.Package(path)


def test_a_bad_central_directory_offset_is_an_opc_error(tmp_path):
    path = _patched(_docx(tmp_path, _p("x")), 16, struct.pack("<I", 2**31), b"PK\x05\x06")
    with pytest.raises(opc.OpcError):
        opc.Package(path)


def test_an_invalid_utf8_member_name_is_an_opc_error(tmp_path):
    path = tmp_path / "name.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("\u00e9.xml", "<a/>")
    path.write_bytes(path.read_bytes().replace("\u00e9".encode(), b"\xff\xfe"))
    with pytest.raises(opc.OpcError):
        opc.Package(path)


def test_a_missing_file_is_still_an_os_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        opc.Package(tmp_path / "absent.docx")


@pytest.mark.parametrize("char", ["D800", "110000", "FFFFFFFFFFFFFFFFFFFF", "zz"])
def test_a_symbol_that_is_no_character_is_marked(tmp_path, char):
    body = f'<w:p><w:r><w:t>a</w:t><w:sym w:char="{char}"/><w:t>b</w:t></w:r></w:p>'
    parsed = _walk(_docx(tmp_path, body))
    assert parsed.union_streams[0].text == "a\ufffdb\n"
    assert "invalid_symbol_char" in parsed.known_gaps


def _terms(tmp_path):
    from pathlib import Path

    return str(Path(__file__).resolve().parent.parent / "fixtures/terms/synthetic.example.json")


@pytest.mark.parametrize("command", ["ingest", "hits"])
def test_the_cli_refuses_a_bad_document_without_a_traceback(tmp_path, capsys, command):
    path = tmp_path / "bad.docx"
    path.write_bytes(b"not a zip")
    argv = [command, str(path), "--terms", _terms(tmp_path), "--store", str(tmp_path / "s")]
    assert main(argv) == 2
    printed = capsys.readouterr()
    assert printed.out == ""
    assert "bad.docx: not a zip package" in printed.err
    assert str(tmp_path) not in printed.err


def test_the_cli_reports_a_bad_term_list_without_a_traceback(tmp_path, capsys):
    terms = tmp_path / "terms.json"
    terms.write_text("{secret", encoding="utf-8")
    argv = ["ingest", str(_docx(tmp_path, _p("a"))), "--terms", str(terms),
            "--store", str(tmp_path / "s")]
    assert main(argv) == 2
    error = capsys.readouterr().err
    assert "cannot run" in error and "secret" not in error


# --- 9: messages ---------------------------------------------------------------


@pytest.mark.parametrize(
    "xml",
    [
        f'<w:document xmlns:w="{W}"><w:body><w:SECRETNAME></w:body></w:document>',
        f'<w:document xmlns:w="{W}"><w:body>&SECRETNAME;</w:body></w:document>',
        f'<w:document xmlns:w="{W}"><w:body SECRETNAME="1" SECRETNAME="2"/></w:document>',
        f'<w:document xmlns:w="{W}" xmlns:q="http://SECRETNAME bad"><w:body></w:document>',
    ],
)
def test_a_parse_error_quotes_no_document_text_and_no_path(tmp_path, xml):
    with pytest.raises(opc.OpcError) as caught:
        opc.Package(_docx(tmp_path, raw=xml))
    message = str(caught.value)
    assert "line " in message and "word/document.xml" in message
    assert "SECRETNAME" not in message and str(tmp_path) not in message
    assert caught.value.__suppress_context__


def test_a_sender_chosen_member_name_is_not_repeated(tmp_path):
    path = _docx(tmp_path, _p("x"), parts={"word/SECRETNAME.xml": "x" * 5000})
    with pytest.raises(opc.OpcError, match="member #") as caught:
        opc.Package(path, max_member_bytes=1000)
    assert "SECRETNAME" not in str(caught.value)
    path = _docx(tmp_path, raw="<a", main="word/SECRETNAME.xml")
    with pytest.raises(opc.OpcError) as caught:
        opc.Package(path)
    assert "SECRETNAME" not in str(caught.value)


def test_projecting_each_paragraph_of_a_long_part_is_not_quadratic(tmp_path):
    """Matching and chunking project once per paragraph; a span-list copy each time was
    most of a minute at this size."""
    stream = _walk(_docx(tmp_path, _p("x") * 60_000)).union_streams[0]
    started = time.process_time()
    for span in stream.spans:
        project(stream, View.ACCEPTED, span.start, span.end)
    assert time.process_time() - started < 8
