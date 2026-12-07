# transcript-quote-check

Verify that every quote in a written briefing actually appears in the transcript, at the cue or timestamp it cites.

[![Checks](https://github.com/bde-labs/transcript-quote-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/transcript-quote-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

```sh
# Run once without installing
uvx --from git+https://github.com/bde-labs/transcript-quote-check transcript-quote-check briefing.md transcript.vtt

# Or install the command
pipx install git+https://github.com/bde-labs/transcript-quote-check

# Or run from a clone
git clone https://github.com/bde-labs/transcript-quote-check.git && cd transcript-quote-check
python3 -B -m transcript_quote_check samples/good.md samples/good.vtt
bash check    # unit tests plus the sample runs
```

Exit 0:

```console
$ python3 -B -m transcript_quote_check samples/good.md samples/good.vtt
samples/good.md:3: pass: found-at-anchor: "Welcome to the Harbor Notes show."
samples/good.md:4: pass: found-at-anchor: "Water them every second morning."
samples/good.md:5: pass: found: "growing tomatoes on a balcony"
samples/good.md:5: pass: found: "Overlapping cues are fine."
summary: transcript valid (4 cues, 0 errors); quotes 4 (4 pass, 0 fail)
```

Exit 1:

```console
$ python3 -B -m transcript_quote_check samples/fake-quote.md samples/good.vtt
samples/fake-quote.md:3: pass: found: "Welcome to the Harbor Notes show."
samples/fake-quote.md:3: fail: not-found: "Use a bigger pot."
summary: transcript valid (4 cues, 0 errors); quotes 2 (1 pass, 1 fail)
```

## Details

Run from this directory:

```sh
python3 -B -m transcript_quote_check samples/good.md samples/good.vtt
```

The samples are invented only. Cue text uses HTML character reference decoding, including legacy references without semicolons. Within a cue, matching considers both spaces and no spaces at line breaks after a hyphen or before punctuation, unless the source has explicit boundary whitespace. This offline tool checks quote presence, not truth. It does not fetch transcripts or use a model. No specification text is copied; see the [WebVTT specification](https://www.w3.org/TR/webvtt1/).

Quotes use straight double quotes or curly double quotes on one line. Add `[cue: identifier]` or `[HH:MM:SS.mmm]` immediately after a quote, optionally with one space. The hours may be omitted. Cue anchors longer than 256 characters and malformed anchors starting with `[cue:` fail as `anchor-invalid`. After a quote, a bracketed suffix beginning with digits followed by `:` or `;` is treated as a time anchor, even if it is a citation such as `[3:16]`. A malformed time anchor fails as `anchor-invalid` instead of searching the full transcript. Put such citations elsewhere in the text. Other bracketed text may be treated as unanchored. Unanchored and time-anchored searches use bounded work budgets; when exhausted, unchecked quotes fail with `search-limit`. At cue boundaries, unanchored search checks space or no space before punctuation and after a hyphen. It checks up to eight ambiguous boundaries per search window. If more remain ambiguous, it returns `search-limit` rather than claiming absence. Repeated quotes reuse earlier results. A quote spanning two cues passes only without an anchor. A stray unpaired `"` on a line with a later `"` pairs with it, a known limit.

`NOTE`, `STYLE` and `REGION` blocks are skipped and cue settings are not validated. It was not confirmed that Apple's RSS transcript tag is exactly `podcast:transcript`.

Exit code 0 means no transcript findings or failing quotes; 1 means at least one finding or failing quote; 2 means a command-line or input error.

## Contributing

Report bugs and false positives at https://github.com/bde-labs/transcript-quote-check/issues. Ask questions and propose rules at https://github.com/bde-labs/transcript-quote-check/discussions. Run `bash check` before you open a pull request.
