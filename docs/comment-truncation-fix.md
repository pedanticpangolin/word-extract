# Comment truncation fix

An XML comment or processing instruction inside a text element cut the text short, with no
gap and no error: `<w:t>PAY <!--x-->NOTHING</w:t>` read as `PAY `. lxml's `element.text` stops
at the first child node, and the parser kept comments and processing instructions.

## Fix

The one parser in `wordextract/opc.py` now drops both (`remove_comments`, `remove_pis`), and
libxml2 joins the text around them. It covers every XML part and every reader, including
callers of `Part.tree`. `Part.data` still holds the original bytes.

Tests: `tests/test_comment_truncation.py` (synthetic documents and noisy copies of the
committed fixtures).

## Behaviour changes

`SPEC_PARSER_VERSION` is now `3`. `2` was not released, but it had been pushed, and a store
written under it can hold truncated text that the same stamp would serve again. The ledger
fingerprints for `3|2|2` equal those for `2|2|2`: output for the fixtures is unchanged.
No record contract or other component version moved.

Output differs only for a document with comments or processing instructions:

- text that was cut short is now whole;
- a part whose root holds only comments or processing instructions now counts as `empty`;
- a text element over libxml2's limit (10,000,000 bytes) that comments split into shorter
  pieces is now refused, as the same text without them already was.

A comment still counts toward `MAX_MARKUP`.

## Hub

`docextract-hub` must be pinned to `3|2|2`, not `2|2|2`, before it uses this.
