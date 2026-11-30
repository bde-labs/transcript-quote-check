import re
from typing import List, NamedTuple, Optional
from .vtt import Cue, timestamp

# Bound distinct full-transcript searches; cached repeats do not spend the budget.
SEARCH_BUDGET = 64 * 1024 * 1024
TIME_CUE_BUDGET = 1000000
TIME_TEXT_BUDGET = 64 * 1024 * 1024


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
    texts = [cue.text for cue in cues if cue.text]
    joined = " ".join(texts)
    eligible = {index: bit for bit, index in enumerate(
        index for index in range(1, len(texts))
        if texts[index][0] in ',.;:!?)]}' or texts[index - 1].endswith('-'))}
    cue_by_id = {}  # type: dict
    for cue in cues:
        if cue.ident is not None:
            cue_by_id.setdefault(cue.ident, cue)
    results: List[QuoteResult] = []
    searched = {}  # type: dict
    remaining = SEARCH_BUDGET
    time_cues_remaining = TIME_CUE_BUDGET
    time_text_remaining = TIME_TEXT_BUDGET
    timed = {}  # type: dict
    for quote in quotes:
        if quote.anchor_invalid:
            verdict = "anchor-invalid"
        elif quote.anchor_cue is not None:
            cue = cue_by_id.get(quote.anchor_cue)
            verdict = "anchor-cue-missing" if cue is None else ("found-at-anchor" if quote.text in cue.text else "anchor-mismatch")
        elif quote.anchor_time is not None:
            key = (quote.anchor_time, quote.text)
            if key in timed:
                verdict = timed[key]
            else:
                instant, error = timestamp(quote.anchor_time)
                if error or instant is None:
                    verdict = "anchor-bad-time"
                elif len(cues) > time_cues_remaining:
                    verdict = "search-limit"
                else:
                    time_cues_remaining -= len(cues)
                    active = [c for c in cues if c.start is not None and c.end is not None and c.start <= instant < c.end]
                    verdict = "anchor-no-active-cue" if not active else "anchor-mismatch"
                    for cue in active:
                        if len(quote.text) > len(cue.text):
                            continue
                        cost = len(cue.text) + len(quote.text)
                        if cost > time_text_remaining:
                            verdict = "search-limit"
                            break
                        time_text_remaining -= cost
                        if quote.text in cue.text:
                            verdict = "found-at-anchor"
                            break
                if verdict != "search-limit":
                    timed[key] = verdict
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
                if quote.text in joined:
                    verdict = "found"
                elif not eligible:
                    verdict = "not-found"
                elif len(eligible) > 8:
                    # Do not claim absence when the alternative space choices
                    # exceed the explicit bounded search policy.
                    verdict = "search-limit"
                else:
                    verdict = "not-found"
                    for mask in range(1, 1 << len(eligible)):
                        cost = len(joined) + len(quote.text)
                        if cost > remaining:
                            verdict = "search-limit"
                            break
                        remaining -= cost
                        parts = []  # type: List[str]
                        for index, text in enumerate(texts):
                            if index and (index not in eligible or not (mask & (1 << eligible[index]))):
                                parts.append(' ')
                            parts.append(text)
                        if quote.text in ''.join(parts):
                            verdict = "found"
                            break
                if verdict != "search-limit":
                    searched[quote.text] = verdict
        results.append(QuoteResult(quote.line, verdict in ("found", "found-at-anchor"), verdict, quote.text))
    return results
