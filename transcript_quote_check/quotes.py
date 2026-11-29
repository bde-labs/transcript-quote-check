import re
from typing import List, NamedTuple, Optional
from .vtt import Cue, timestamp


class Quote(NamedTuple):
    line: int
    text: str
    anchor_cue: Optional[str]
    anchor_time: Optional[str]


class QuoteResult(NamedTuple):
    line: int
    passed: bool
    verdict: str
    text: str


def find_quotes(text: str) -> List[Quote]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    quotes: List[Quote] = []
    anchor_pattern = re.compile(r"[ ]?\[(?:cue: ([^\]\n]{1,100})|((?:[0-9]{2,}:)?[0-9]{2}:[0-9]{2}\.[0-9]{3}))\]")
    for match in re.finditer('"([^"\n]*)"|\u201c([^\u201c\u201d\n]*)\u201d', text):
        value = re.sub(r"[ \t]+", " ", match.group(1) if match.group(1) is not None else match.group(2)).strip()
        if not value:
            continue
        anchor = anchor_pattern.match(text, match.end())
        quotes.append(Quote(1 + text.count("\n", 0, match.start()), value,
                            anchor.group(1) if anchor else None, anchor.group(2) if anchor else None))
    return quotes


def check_quotes(quotes: List[Quote], cues: List[Cue]) -> List[QuoteResult]:
    joined = " ".join(cue.text for cue in cues if cue.text)
    results: List[QuoteResult] = []
    for quote in quotes:
        if quote.anchor_cue is not None:
            cue = next ( (c for c in cues if c.ident == quote.anchor_cue), None)
            verdict = "anchor-cue-missing" if cue is None else ("found-at-anchor" if quote.text in cue.text else "anchor-mismatch")
        elif quote.anchor_time is not None:
            instant, error = timestamp(quote.anchor_time)
            if error or instant is None:
                verdict = "anchor-bad-time"
            else:
                active = [c for c in cues if c.start is not None and c.end is not None and c.start <= instant < c.end]
                verdict = "anchor-no-active-cue" if not active else ("found-at-anchor" if any(quote.text in c.text for c in active) else "anchor-mismatch")
        else:
            verdict = "found" if quote.text in joined else "not-found"
        results.append(QuoteResult(quote.line, verdict in ("found", "found-at-anchor"), verdict, quote.text))
    return results
