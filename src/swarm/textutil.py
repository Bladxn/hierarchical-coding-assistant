"""Text utilities shared by evidence capture and provider plumbing."""

from __future__ import annotations


def head_tail(text: str, head: int = 1500, tail: int = 1500) -> str:
    """Truncate to the first `head` and last `tail` characters.

    Failures often announce themselves at the start of output (the command,
    the first error) and conclude at the end (the traceback, the summary
    line); head-only or tail-only cuts hide one of the two. Short text is
    returned unchanged.
    """
    if len(text) <= head + tail:
        return text
    omitted = len(text) - head - tail
    return f"{text[:head]}\n…[{omitted} chars omitted]…\n{text[-tail:]}" if tail else (
        f"{text[:head]}\n…[{omitted} chars omitted]…"
    )
