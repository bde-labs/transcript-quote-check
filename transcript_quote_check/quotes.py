import re
from bisect import bisect_left, bisect_right
from typing import List, NamedTuple, Optional
from .vtt import Cue, timestamp

# Bound distinct full-transcript searches; cached repeats do not spend the budget.
SEARCH_BUDGET = 64 * 1024 * 1024
TIME_CUE_BUDGET = 1000000
TIME_TEXT_BUDGET = 64 * 1024 * 1024
CUE_TEXT_BUDGET = 64 * 1024 * 1024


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


def _text_parts(cues: List[Cue]) -> tuple:
    texts = []  # type: List[str]
    optional = []  # type: List[bool]
    for cue in cues:
        pieces = list(cue.parts) if cue.parts else ([cue.text] if cue.text else [])
        for index, piece in enumerate(pieces):
            if texts:
                if index == 0:
                    optional.append(piece[0] in ',.;:!?)]}' or texts[-1].endswith('-'))
                else:
                    optional.append(cue.joins[index - 1])
            texts.append(piece)
    return texts, optional


def _matcher(texts: List[str], optional: List[bool]) -> tuple:
    eligible = {index + 1: bit for bit, index in enumerate(i for i, enabled in enumerate(optional) if enabled)}
    position = 0
    positions = []  # type: List[int]
    for index, text in enumerate(texts):
        if index:
            if index in eligible:
                positions.append(position)
            position += 1
        position += len(text)
    return texts, ' '.join(texts), eligible, positions


def _match(quote: str, context: tuple, budget: int) -> tuple:
    texts, joined, eligible, positions = context
    if len(quote) > len(joined):
        return False, budget
    cost = len(joined) + len(quote)
    if cost > budget:
        return None, budget
    budget -= cost
    if quote in joined:
        return True, budget
    if len(eligible) > 8:
        # Each alternative match must cross a removed boundary. Search bounded
        # windows around each boundary and vary only the local choices.
        radius = len(quote) + 8
        unresolved = False
        for boundary in positions:
            if budget < 1:
                return None, budget
            budget -= 1
            left, right = max(0, boundary - radius), min(len(joined), boundary + radius + 1)
            first, last = bisect_left(positions, left), bisect_right(positions, right - 1)
            if last - first > 8:
                unresolved = True
                continue
            local = positions[first:last]
            for mask in range(1, 1 << len(local)):
                cost = right - left + len(quote)
                if cost > budget:
                    return None, budget
                budget -= cost
                spans = []  # type: List[str]
                previous = left
                for bit, pos in enumerate(local):
                    if mask & (1 << bit):
                        spans.append(joined[previous:pos])
                        previous = pos + 1
                spans.append(joined[previous:right])
                if quote in ''.join(spans):
                    return True, budget
        return (None if unresolved else False), budget
    for mask in range(1, 1 << len(eligible)):
        if cost > budget:
            return None, budget
        budget -= cost
        parts = []  # type: List[str]
        for index, text in enumerate(texts):
            if index and (index not in eligible or not (mask & (1 << eligible[index]))):
                parts.append(' ')
            parts.append(text)
        if quote in ''.join(parts):
            return True, budget
    return False, budget


def check_quotes(quotes: List[Quote], cues: List[Cue]) -> List[QuoteResult]:
    texts, optional = _text_parts(cues)
    full_context = _matcher(texts, optional)
    cue_contexts = {}  # type: dict
    def cue_context(cue: Cue) -> tuple:
        key = id(cue)
        if key not in cue_contexts:
            cue_contexts[key] = _matcher(*_text_parts([cue]))
        return cue_contexts[key]
    cue_by_id = {}  # type: dict
    for cue in cues:
        if cue.ident is not None:
            cue_by_id.setdefault(cue.ident, cue)
    results: List[QuoteResult] = []
    searched = {}  # type: dict
    remaining = SEARCH_BUDGET
    time_cues_remaining = TIME_CUE_BUDGET
    time_text_remaining = TIME_TEXT_BUDGET
    cue_text_remaining = CUE_TEXT_BUDGET
    anchored = {}  # type: dict
    timed = {}  # type: dict
    for quote in quotes:
        if quote.anchor_invalid:
            verdict = "anchor-invalid"
        elif quote.anchor_cue is not None:
            cue = cue_by_id.get(quote.anchor_cue)
            if cue is None:
                verdict = "anchor-cue-missing"
            else:
                key = (quote.anchor_cue, quote.text)
                if key in anchored:
                    verdict = anchored[key]
                else:
                    found, cue_text_remaining = _match(quote.text, cue_context(cue), cue_text_remaining)
                    verdict = "search-limit" if found is None else ("found-at-anchor" if found else "anchor-mismatch")
                    if verdict != "search-limit":
                        anchored[key] = verdict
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
                    unresolved = False
                    for cue in active:
                        found, time_text_remaining = _match(quote.text, cue_context(cue), time_text_remaining)
                        if found is None:
                            unresolved = True
                        elif found:
                            verdict = "found-at-anchor"
                            break
                    if unresolved and verdict != "found-at-anchor":
                        verdict = "search-limit"
                if verdict != "search-limit":
                    timed[key] = verdict
        else:
            if quote.text in searched:
                verdict = searched[quote.text]
            else:
                found, remaining = _match(quote.text, full_context, remaining)
                verdict = "search-limit" if found is None else ("found" if found else "not-found")
                if verdict != "search-limit":
                    searched[quote.text] = verdict
        results.append(QuoteResult(quote.line, verdict in ("found", "found-at-anchor"), verdict, quote.text))
    return results
