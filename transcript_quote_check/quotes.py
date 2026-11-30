import re
from typing import List, NamedTuple, Optional
from .vtt import Cue, timestamp

# Bound distinct full-transcript searches; cached repeats do not spend the budget.
SEARCH_BUDGET = 64 * 1024 * 1024


class Quote(NamedTuple):
    line: int
    text: str
    anchor_cue: Optional[str]
    anchor_time: Optional[str]
    anchor_invalid: bool = False


class QuoteResult(NamedTuple):
    line: int
    passed: bool
    verdict: str
    text: str


def find_quotes(text: str) -> List[Quote]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    quotes: List[Quote] = []
    anchor_pattern = re.compile(r"[ ]?\[(?:cue: ([^\]\n]{1,256})|((?:[0-9]{2,}:)?[0-9]{2}:[0-9]{2}\.[0-9]{3}))\]")
    line, previous = 1, 0
    for match in re.finditer('"([^"\n]*)"|\u201c([^\u201c\u201d\n]*)\u201d', text):
        line += text.count("\n", previous, match.start())
        previous = match.start()
        value = re.sub(r"[ \t]+", " ", (match.group(1) if match.group(1) is not None else match.group(2)).replace("\u00a0", " ")).strip()
        if not value:
            continue
        anchor = anchor_pattern.match(text, match.end())
        # Inspect only a bounded prefix so many malformed anchors stay linear.
        suffix = text[match.end():match.end() + 262].split("\n", 1)[0]
        cue_like = re.match(r"[ ]?\[cue[ \t]{0,16}:", suffix)
        time_like = re.match(r"[ ]?\[[ \t]{0,16}[+-]?(?:[0-9]{1,256}(?:[ \t]{0,16}[:;]|\.[0-9]{1,256}\.[0-9])|[0-9]{257})", suffix)
        # Ambiguous numeric colon suffixes are treated as anchors. This can
        # reject citations, but avoids checking an intended anchor globally.
        invalid = anchor is None and bool(cue_like or time_like)
        quotes.append(Quote(line, value,
                            anchor.group(1) if anchor else None, anchor.group(2) if anchor else None, invalid))
    return quotes


def check_quotes(quotes: List[Quote], cues: List[Cue]) -> List[QuoteResult]:
    joined = " ".join(cue.text for cue in cues if cue.text)
    cue_by_id = {}  # type: dict
    for cue in cues:
        if cue.ident is not None:
            cue_by_id.setdefault(cue.ident, cue)
    results: List[QuoteResult] = []
    searched = {}  # type: dict
    remaining = SEARCH_BUDGET
    for quote in quotes:
        if quote.anchor_invalid:
            verdict = "anchor-invalid"
        elif quote.anchor_cue is not None:
            cue = cue_by_id.get(quote.anchor_cue)
            verdict = "anchor-cue-missing" if cue is None else ("found-at-anchor" if quote.text in cue.text else "anchor-mismatch")
        elif quote.anchor_time is not None:
            instant, error = timestamp(quote.anchor_time)
            if error or instant is None:
                verdict = "anchor-bad-time"
            else:
                active = [c for c in cues if c.start is not None and c.end is not None and c.start <= instant < c.end]
                verdict = "anchor-no-active-cue" if not active else ("found-at-anchor" if any(quote.text in c.text for c in active) else "anchor-mismatch")
        else:
            if quote.text in searched:
                verdict = searched[quote.text]
            elif len(quote.text) > len(joined):
                verdict = "not-found"
                searched[quote.text] = verdict
            elif len(joined) + len(quote.text) > remaining:
                verdict = "search-limit"
            else:
                remaining -= len(joined) + len(quote.text)
                verdict = "found" if quote.text in joined else "not-found"
                searched[quote.text] = verdict
        results.append(QuoteResult(quote.line, verdict in ("found", "found-at-anchor"), verdict, quote.text))
    return results
