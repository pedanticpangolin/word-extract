# Input robustness fixes, second round

Follows `docs/input-robustness-fixes.md`. Fixes findings 6, 7 and 10 to 13 of
`docs/input-robustness-review.md` (branch `claude/input-robustness-review`).
`tests/test_robustness_2.py` covers them with synthetic documents.

## Fixes

| finding | before | now |
|---|---|---|
| 6 | `w:sym w:char="000A"` or `000D` ended a paragraph in the union and hid a term | U+000B, as for a newline inside `w:t` |
| 7 | document text could forge revision, comment and manifest markup | `[[` in document text is written `[&#91;` |
| 10 | each comment copied its anchor text, without a bound | refused past 33,554,432 characters across comment ranges |
| 11 | `basedOn` chains were quadratic and resolved per paragraph | resolved once per style; a chain over 256 styles is refused |
| 12, field | an unterminated field hid text with no gap | gap `unterminated_field`; the text is still not in the union |
| 12, zero width | `rene<U+200B>wal` did not match `renewal` | zero-width characters are read both ways, as hyphens are |
| 12, zip | a repeated zip member was silently replaced by the last one | gap `duplicate_zip_member` when the copies differ and the parse reads that name |
| 13 | a refused document's bytes stayed in the store | the document is parsed before it is archived |

## Versions

**The three stamps `docextract-hub` pins did not move** (`SPEC_PARSER_VERSION` 3,
`TEXTMODEL_VERSION` 2, `HEADING_RULESET_VERSION` 2), and the fixtures' parse, view and chunk
fingerprints are unchanged.

The cost: **a store written under `3|2|2` before this change keeps serving its old parse** for
a document these fixes read differently (a line-end symbol, an unterminated field, a repeated
member), or one they now refuse. To redo one, use a new store or delete its `parse/`,
`chunks/` and `hits/` entries. Bump `SPEC_PARSER_VERSION` instead if such stores exist.

Moved, none of them pinned by the hub:

- `MATCHER_VERSION` 5 to 6: hits are recomputed. Fixture hits are unchanged.
- `RENDER_VERSION` 2 to 3: fixture renderings are unchanged; text containing `[[` renders
  differently.
- `RANK_VERSION` 1 to 2: search uses the same tokenizer.
- The summary prompt is now `summarize.v2.md`, which describes the escape. The prompt hash is
  part of every summary key, so **existing chunk summaries are not reused**; the next
  `summarize` pass calls the model again for each chunk. Roll-up keys follow.

No record contract or schema version changed.

Two tests that pinned the old behaviour were updated: the rendering test that asserted
unescaped comment text, and the matcher version literal. The walker's gap-id list in
`tests/test_walker.py` gained the two new ids.

## Behaviour to know about

- A document with ordinary complete fields reports no new gap. One case may be reported although
  Word treats it as instruction: a field whose instruction holds a nested field result and
  continues into a later paragraph.
- Zero-width characters are U+180E, U+200B to U+200F, U+2060 to U+2064 and U+FEFF. Some of
  them separate words in some scripts, so the separated reading is kept.
- Both limits (33,554,432 characters and 256 styles) are judgements. No large real document
  was available to check them against. A `basedOn` cycle longer than 256 is now refused
  rather than reported as `style_chain_cycle`.

## Not done

- `docextract-hub` was not changed. Its content index records only `textbox` and
  `unrecognized_container`, so it drops the two new gap ids; its full-parse adapter passes
  them through.
- Roll-up inputs are built from model summaries and are not escaped.
- The escape stops forged markup, not instructions written in plain words. No model was run.
- The rest of the list under "Also not addressed" in `docs/input-robustness-fixes.md` stands.
- Nothing was checked against Word, Windows or macOS.

## Test results

Linux, Python 3.13.18, fresh virtual environment with `.[dev,mcp]`.

| run | before | after |
|---|---|---|
| root suite | 4942 passed, 7 skipped | 4964 passed, 7 skipped |
| `docextract-core` | 49 passed, 1 skipped | 49 passed, 1 skipped |
| behavior ledger check | exit 0 | exit 0 |
| `python -m wordextract.evals` | exit 0 (L2, retrieval not evaluated) | exit 0 (same) |

With the library changes removed, 17 of the 22 new tests fail; the other 5 check that
ordinary input raises no new gap or match.

Hub: `master`, in a scratch copy with `registry.py` pinned to `3|2|2`, gave 3472 passed, 11
failed, 189 skipped both with `claude/comment-truncation-fix` and with these changes, the same
11 tests failing. With its committed pin (`1|2|2`) the hub refuses this package's stamp, as it
already did for the base branch.
