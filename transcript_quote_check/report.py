from typing import List, Tuple
from .quotes import QuoteResult
from .vtt import Transcript


def escape(value: str) -> str:
    return value.encode("unicode_escape").decode("ascii")


def render(transcript_path: str, briefing_path: str, transcript: Transcript, results: List[QuoteResult]) -> Tuple[str, int]:
    lines = ["{}:{}: {}\n".format(escape(transcript_path), line, reason) for line, reason in transcript.findings]
    for result in results:
        preview = result.text[:40] + ("..." if len(result.text) > 40 else "")
        preview = escape(preview).replace('"', r"\x22")
        lines.append('{}:{}: {}: {}: "{}"\n'.format(escape(briefing_path), result.line, "pass" if result.passed else "fail", result.verdict, preview))
    passed = sum(result.passed for result in results)
    failed = len(results) - passed
    lines.append("summary: transcript {} ({} cues, {} errors); quotes {} ({} pass, {} fail)\n".format(
        "invalid" if transcript.findings else "valid", len(transcript.cues), len(transcript.findings), len(results), passed, failed))
    return "".join(lines), int(bool(transcript.findings or failed))
