# Input robustness fixes

Follows `docs/input-robustness-review.md` (branch `claude/input-robustness-review`). Findings
1 to 5, 8 and 9 are fixed; `tests/test_input_limits.py` covers each with synthetic documents.

## Behaviour changes

`SPEC_PARSER_VERSION` is now `2`, so stored parses are redone. Output for the fixture corpus is
unchanged (the ledger fingerprints for `2|2|2` equal those for `1|2|2`). It differs for:

- documents past a limit below, a UTF-16 part with a DTD, or a main part that is not a
  `w:document` with a `w:body`: now refused;
- a part in an encoding that is not UTF-8, UTF-16, ASCII, ISO-8859 or windows-125x: now refused;
- a wordprocessing part whose name does not end in lower-case `.xml`: now read, not skipped;
- numbering past a limit, and a `w:sym` naming no character: a known gap (`phase1-gaps.md`);
- error messages: base file name, part name (conventional names only) or member number, and
  for XML errors the line, column and libxml2 error code. No library message text.

The CLI exits 2 with one line, not a traceback, for a bad document, term list or file error.

**`docextract-hub` must be re-pinned before it uses this.** It expects the stamp `1|2|2` and
refuses every `.docx` as `version_mismatch` otherwise. See "Hub" below.

## Limits

"Refused" means `OpcError`; nothing is truncated. The `MAX_*` names are constants in `opc.py`
and `walker.py`. The "why" figures are estimates: no real large document was available.

| limit | value | past it | why this value |
|---|---|---|---|
| `MAX_MARKUP`: `<` bytes in all XML parts, counted before parsing | 4,000,000 | refused | bounds the XML tree; a formatted 1,000-page document is about 1 million |
| `MAX_NODES`: paragraphs, tables, rows, cells, content controls, notes | 250,000 | refused | such a document has tens of thousands; ingest at the limit peaked at 1.3 GB |
| `MAX_MARKS`: revisions, comments, comment markers | 250,000 | refused | a heavily redlined contract has tens of thousands |
| `MAX_CONTAINED_TEXT`: characters times the nodes holding them | 268,435,456 | refused | 10 million characters in nested tables is about 50 million |
| `MAX_REVISION_DEPTH`: nested revision marks | 32 | refused | Word nests two or three |
| `MAX_OPEN_MOVE_RANGES` | 1,000 | refused | moves do not nest in practice |
| `MAX_LEVEL_TEXT`: `w:lvlText` length | 128 | no label, gap | nine levels with punctuation need about 30 |
| `MAX_START`: `w:start`, `w:startOverride` magnitude | 1,000,000 | no label, gap | Word's dialog stops at 32,767 |
| `MAX_ROMAN` | 32,767 | decimal, gap | the same Word ceiling |

The 64 MB member and 256 MB total caps are unchanged.

## Speed

The walk is linear (32,000 empty paragraphs took 32 s). The repeated-revision-id and
open-field paths, also quadratic, are fixed. So is a span-list copy in `views.project` that
made full ingest quadratic: 150,000 short paragraphs went from 177 s to 25 s.

## Findings that remain

- **6** `w:sym w:char="000A"` still injects a paragraph break and hides a term.
- **7** document text can still forge revision and comment markup in the summarizer input.
- **10** overlapping comment ranges still copy the anchor text per comment. `MAX_MARKS` bounds
  the count, not the total size.
- **11** long `basedOn` chains are still quadratic.
- **12** unterminated field, zero-width space, duplicate zip member.
- **13** a refused document's bytes stay in the store.

Also not addressed:

- Members no relationship reaches are still read into memory (bounded by the 256 MB cap).
- Only the main part's root is checked. A header, footer, notes or comments part with a
  foreign root, or foreign-namespace paragraphs inside `w:body`, still yield no text and no gap.
- The review's suspicions (query layer on large stores, stored JSON size) were not examined.
- Nothing here was checked against Word, Windows or macOS.

## Hub

Run against this branch on Linux, Python 3.13, with `word-extract` as the only family installed:

| hub tree | passed | failed | skipped |
|---|---|---|---|
| `master` with `word-extract` `master` | 3468 | 0 | 188 |
| `master` with this branch | 3434 | 34 | 188 |
| scratch copy, `registry.py` re-pinned to `2|2|2` | 3458 | 10 | 188 |

The 34 are the stamp pin. Of the 10, five were tests that hard-code `1|2|2` and passed once
updated. The other five are the hub's behavior ledger: with the new stamp, `content_index` and
`ui_doors` need a version bump and a ledger line. No hub file was changed or pushed.
