import html
import re
from typing import List, NamedTuple, Optional, Tuple


class Cue(NamedTuple):
    ident: Optional[str]
    start: Optional[int]
    end: Optional[int]
    text: str
    parts: Tuple[str, ...] = ()
    joins: Tuple[bool, ...] = ()


class Transcript(NamedTuple):
    cues: List[Cue]
    findings: List[Tuple[int, str]]


def timestamp(value: str) -> Tuple[Optional[int], Optional[str]]:
    match = re.match(r"^(?:([0-9]{2,}):)?([0-9]{2}):([0-9]{2})\.([0-9]{3})\Z", value)
    if not match:
        return None, "timestamp is not [HH:]MM:SS.mmm"
    hour_text, minute_text, second_text, fraction_text = match.groups()
    hours = 0
    if hour_text:
        # Balanced conversion avoids repeatedly multiplying an ever-growing
        # integer by ten for each chunk. Each small int conversion is bounded.
        powers = {0: 1}
        def decimal(start: int, end: int) -> int:
            length = end - start
            if length <= 9:
                return int(hour_text[start:end])
            middle = start + length // 2
            right_length = end - middle
            if right_length not in powers:
                powers[right_length] = 10 ** right_length
            return decimal(start, middle) * powers[right_length] + decimal(middle, end)
        hours = decimal(0, len(hour_text))
    minutes, seconds, fraction = int(minute_text), int(second_text), int(fraction_text)
    if minutes > 59 or seconds > 59:
        return None, "minutes or seconds above 59"
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + fraction, None


def decode_references(text: str) -> str:
    # Keep conversion bounded while preserving HTML replacement semantics.
    def bound(match: re.Match) -> str:
        prefix, digits, semi = match.groups()
        significant = digits.lstrip('0') or '0'
        limit = 6 if prefix else 7
        if len(significant) > limit:
            significant = '110000' if prefix else '1114112'
        return '&' + '#' + prefix + significant + semi
    text = re.sub(r'&\#([xX]?)([0-9a-fA-F]+)(;?)', lambda m: bound(m) if m.group(1) else m.group(0), text)
    text = re.sub(r'&\#()([0-9]+)(;?)', bound, text)
    return html.unescape(text)


def parse_transcript(text: str) -> Transcript:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    findings: List[Tuple[int, str]] = []
    cues: List[Cue] = []
    identifiers: set = set()
    previous: Optional[int] = None
    cue_section = False
    ambiguous_cue_boundaries = False
    if not re.match(r"^WEBVTT(?:\Z|[ \t])", lines[0]) or "-->" in lines[0]:
        findings.append((1, "first line is not WEBVTT"))
    index = 1
    if index < len(lines) and lines[index] != "":
        findings.append((2, "missing blank line after WEBVTT header"))
    while index < len(lines):
        if lines[index] == "":
            index += 1
            continue
        first = index
        while index < len(lines) and lines[index] != "":
            index += 1
        block = lines[first:index]
        if re.match(r"^NOTE([ \t]|\Z)", block[0]):
            continue
        is_style_or_region = re.match(r"^(?:STYLE|REGION)[ \t]*\Z", block[0])
        has_timing = len(block) > 1 and "-->" in block[1]
        if is_style_or_region and not cue_section and not has_timing:
            continue
        cue_section = True
        ident: Optional[str] = None
        offset = 0
        if "-->" not in block[0]:
            if len(block) < 2 or "-->" not in block[1]:
                findings.append((first + 1, "cue has no timing line"))
                continue
            ident = block[0]
            offset = 1
            if ident in identifiers:
                findings.append((first + 1, "repeated cue identifier"))
            identifiers.add(ident)
        line = first + offset + 1
        timing = re.match(r"^(\S+)[ \t]+-->[ \t]+(\S+)(?:[ \t].*)?\Z", block[offset])
        if not timing:
            findings.append((line, "bad cue timing line"))
            continue
        start, start_error = timestamp(timing.group(1))
        end, end_error = timestamp(timing.group(2))
        if start_error:
            findings.append((line, "start " + start_error))
        if end_error:
            findings.append((line, "end " + end_error))
        if start is not None and end is not None and end <= start:
            findings.append((line, "end is not after start"))
        if start is not None:
            if previous is not None and start < previous:
                findings.append((line, "start is earlier than the previous cue start"))
            previous = start
        for payload_index, payload_line in enumerate(block[offset + 1:]):
            if "-->" in payload_line:
                findings.append((first + offset + payload_index + 2, "cue payload contains timing arrow or missing cue separator"))
                ambiguous_cue_boundaries = True
        payload_parts = ["".join(decode_references(segment) for segment in re.split(r"<[^<>\n]*>", part)) for part in block[offset + 1:]]
        fragments = []  # type: List[str]
        joins = []  # type: List[bool]
        previous_raw = ''
        for part in payload_parts:
            normalized = re.sub(r"[ \t\r\n]+", " ", part.replace("\u00a0", " ")).strip(" \t\r\n")
            if not normalized:
                if fragments:
                    previous_raw = ' '
                continue
            if fragments:
                explicit_space = previous_raw[-1:].isspace() or part[:1].isspace()
                joins.append(not explicit_space and (fragments[-1].endswith('-') or normalized[0] in ',.;:!?)]}'))
            fragments.append(normalized)
            previous_raw = part
        # Previous normalization stripped Unicode whitespace only at the
        # outer cue edges, not at internal line boundaries.
        first, last = 0, len(fragments)
        while first < last and not fragments[first].lstrip():
            first += 1
        while last > first and not fragments[last - 1].rstrip():
            last -= 1
        fragments = fragments[first:last]
        joins = joins[first:max(first, last - 1)]
        if fragments:
            fragments[0] = fragments[0].lstrip()
            fragments[-1] = fragments[-1].rstrip()
        payload = ' '.join(fragments)
        cues.append(Cue(ident, start, end, payload, tuple(fragments), tuple(joins)))
    return Transcript([] if ambiguous_cue_boundaries else cues, sorted(findings))
