import sys
from typing import List, TextIO
from .load import InputError, read_text
from .quotes import check_quotes, find_quotes
from .report import render
from .vtt import parse_transcript


def main(argv: List[str], stdout: TextIO, stderr: TextIO) -> int:
    if len(argv) != 2:
        stderr.write("error: expected BRIEFING and TRANSCRIPT paths\n")
        return 2
    if any(path.startswith("-") for path in argv):
        stderr.write("error: unknown option\n")
        return 2
    try:
        briefing = read_text(argv[0])
        transcript = parse_transcript(read_text(argv[1]))
    except InputError as exc:
        stderr.write("error: {}\n".format(exc))
        return 2
    output, code = render(argv[1], argv[0], transcript, check_quotes(find_quotes(briefing), transcript.cues))
    stdout.write(output)
    return code


def main_cli() -> int:
    """Console-script entry point."""
    return main(sys.argv[1:], sys.stdout, sys.stderr)
