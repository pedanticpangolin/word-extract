# Tracked paragraph breaks and comment text (issue #5): what changed, and what the hub must do

Branch `claude/paragraph-mark`. The hub was read, not changed. All test documents are made up.
No file saved by Microsoft Word was tried.

## Revision forms, from the OOXML schema

Read from ISO/IEC 29500-4:2016 `wml.xsd` (transitional).

**Forms that add or remove a paragraph break.** `CT_PPr` holds `rPr` of type `CT_ParaRPr`, which
starts with the group `EG_ParaRPrTrackChanges`. That group is the whole list, each a
`CT_TrackChange`, each optional:

| Element, under `w:p/w:pPr/w:rPr` | Accepted view of the file | Original view of the file |
|---|---|---|
| `w:ins` | break exists | no break |
| `w:del` | no break | break exists |
| `w:moveFrom` | no break | break exists |
| `w:moveTo` | break exists | no break |

A mark can carry more than one (inserted, then deleted). word-extract records all four.

**Same names, not a current change:** `w:pPr/w:rPr/w:rPrChange/w:rPr/{ins,del,moveFrom,moveTo}`
(`CT_ParaRPrOriginal`) is the mark's *previous* formatting. It sets no flag.

**Related forms that are not a paragraph break, and set no flag:**

* Line breaks: `w:br` / `w:cr` inside run-level `w:ins` / `w:del` / `w:moveFrom` / `w:moveTo`
  (`CT_RunTrackChange`). The views already apply these.
* Table structure: `w:trPr/w:ins|del`, `w:tcPr/w:cellIns|cellDel|cellMerge`.
* Range marks: `w:customXml{Ins,Del,MoveFrom,MoveTo}Range{Start,End}` (custom XML markup),
  `w:move{From,To}Range{Start,End}` (names a move; the break itself is the mark above).
* Formatting: `w:pPrChange`, `w:rPrChange`, `w:sectPrChange`, `w:tblPrChange`, `w:tblPrExChange`,
  `w:trPrChange`, `w:tcPrChange`, `w:tblGridChange`, `w:numberingChange`.
* Math control characters: `m:ctrlPr/w:ins|del`.

**Outside that schema, not read:** Word 2010 co-authoring `w14:conflictIns` / `w14:conflictDel`.

## Paragraph breaks: what word-extract now says

Two new fields on every `Node`:

* `end_break_revisions`: revision ids on this paragraph's own mark. Its **end** is affected.
* `start_break_revisions`: revision ids on the mark of the paragraph before it. Its **start** is
  affected.

Both are `[]` when unaffected. Each id is a record in `ParseResult.revisions`, and its prefix is the
kind (`del:9`). The views are unchanged: the break is still kept in every view, and the
`paragraph_mark_revision` gap is still reported.

"The paragraph before" means the previous `w:p` in the same story:

* It does not cross into or out of a table cell, table, header, footer, note or comment.
* It passes through content controls, `customXml`, bookmarks and range markers.
* It passes over a table only when **every** row is tracked as inserted or deleted. This does not
  check that the row change and the mark are of matching kinds, so it can flag a paragraph that
  neither view would merge.
* A paragraph whose mark has no following paragraph (last in a cell or story, or before an untracked
  table) has only the end flag.

Container nodes (table, row, cell, header, footer, footnote, sdt) always have `[]`.

## Comments: which outputs changed

`Comment.text` (the stored record) is **unchanged**: still the union text, still equal to
`text_span`. The new `wordextract.render.comment_text(parsed, comment, view=View.ACCEPTED)` gives a
view of it.

| Output | Before | Now |
|---|---|---|
| `query.get_comments` / MCP `get_comments`: `text` | union | accepted |
| `query.get_chunk` / MCP `get_chunk`: `comments[].text` | union | accepted, whatever view was asked for |
| `render_union_markup`, comment line, the part after `=>` (also `get_chunk`'s `markup`) | union | accepted |
| Summaries and roll-ups of chunks holding such a comment | | new keys, so they are made again |

A comment with no tracked changes reads as before.

**Still union text, on purpose or not yet:**

* `anchor_text`, in both outputs and before `=>` in the markup. It is the text the comment is
  *about*, and `text-model-spec.md` section 6 D defines it as union text, so that a comment on
  deleted text still shows it. It can still read joined.
* `Comment.text` and `ParseResult` read directly, the chunk `context_hash`, and term-hit spans.
* Nothing in `get_comments` says that a comment body had tracked changes.

## Versions, and what breaks

| Constant | Move |
|---|---|
| `SPEC_PARSER_VERSION` | 3 -> 4 |
| `SCHEMA_VERSION` and `MIN_SUPPORTED_VERSION` (`docextract-core`) | 7 -> 8 |
| `RENDER_VERSION` | 3 -> 4 |

* Stores written under schema 7 are rejected and must be rebuilt.
* **Term-list files with `"schema_version": "7"` are rejected too.** Change it to `"8"`, or write
  the file again with `dump_registry`. The synthetic example list was updated.
* `docextract-core` is shared, so anything else that stores records through its codec sees the same
  bump. Package versions (`0.1.0`) were not changed; a release would need to move them and the pin.

## What the hub must do

1. **Re-pin the stamp.** In `registry.py`, `STAMPS["word-extract"]` becomes
   `_stamp("4", "2", "2")`. Until then the router does not accept this word-extract. Update the
   ledger and catalog versions that follow from it, and re-sweep Word files.
2. **`adapters/readback_word.py`:** treat a node with a non-empty `start_break_revisions` or
   `end_break_revisions` as changed: no comparison key for its values. `_has_text_change` does not
   see this case.
   * **Cells** have spans and are matched too, but their own fields are empty. A cell is affected
     if any descendant (`child_ids`) is.
   * Do **not** rely on `text` / `text_before` here: both still keep the break, so they are equal.
     It needs its own flag and sentence, saying the line may be part of a longer line.
   * Optional, to show the joined reading: for `del` / `moveFrom` on the end mark, the accepted
     line continues into the next paragraph; for `ins` / `moveTo`, the original line does. Follow
     the chain while the flag is set. Comparing nothing is enough for safety.
3. **Make a table, recipe rows and picks** read the same hit, so carry the new flag through
   `picks.py` and `export_table.py`, and replace the "is not marked, and values beside it are still
   compared" sentences in the table header and the app's Read panel. New wording needs the owner's
   approval.
4. **`tests/test_tracked_changes.py::test_the_paragraph_break_case_is_a_known_limit`** asserts the
   old behaviour and should then assert the new.
5. **`adapters/content_word.py`:** the `comments` column is built from `comment.text`. Use
   `comment_text(parsed, comment)`. The deleted words of a comment then leave the index, because
   `body_deleted` skips the comments part; if they should stay findable, add them from
   `comment_text(parsed, comment, View.ORIGINAL)` or the part's elided spans.

## Not done here

* A number that is only in deleted text is still not told apart in the hub's content index.
* word-extract's own chunks, term hits, `pending_changes` and query rows do not carry the new flags
  (`get_chunk` returns node ids, not nodes). A paragraph-mark revision still counts as
  unattributed. A term phrase split by a deleted break is still not matched.
