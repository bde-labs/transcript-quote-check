# Transcript quote check

Run from this directory:

```sh
python3 -B -m transcript_quote_check samples/good.md samples/good.vtt
```

The samples are invented only. Cue text uses HTML character reference decoding, including legacy references without semicolons. Within a cue, matching considers both spaces and no spaces at line breaks after a hyphen or before punctuation, unless the source has explicit boundary whitespace. This offline tool checks quote presence, not truth. It does not fetch transcripts or use a model. No specification text is copied; see the [WebVTT specification](https://www.w3.org/TR/webvtt1/).

Quotes use straight double quotes or curly double quotes on one line. Add `[cue: identifier]` or `[HH:MM:SS.mmm]` immediately after a quote, optionally with one space. The hours may be omitted. Cue anchors longer than 256 characters and malformed anchors starting with `[cue:` fail as `anchor-invalid`. After a quote, a bracketed suffix beginning with digits followed by `:` or `;` is treated as a time anchor, even if it is a citation such as `[3:16]`. A malformed time anchor fails as `anchor-invalid` instead of searching the full transcript. Put such citations elsewhere in the text. Other bracketed text may be treated as unanchored. Unanchored and time-anchored searches use bounded work budgets; when exhausted, unchecked quotes fail with `search-limit`. At cue boundaries, unanchored search checks space or no space before punctuation and after a hyphen. It checks up to eight ambiguous boundaries per search window. If more remain ambiguous, it returns `search-limit` rather than claiming absence. Repeated quotes reuse earlier results. A quote spanning two cues passes only without an anchor. A stray unpaired `"` on a line with a later `"` pairs with it, a known limit.

`NOTE`, `STYLE` and `REGION` blocks are skipped and cue settings are not validated. It was not confirmed that Apple's RSS transcript tag is exactly `podcast:transcript`.

Exit code 0 means no transcript findings or failing quotes; 1 means at least one finding or failing quote; 2 means a command-line or input error.
