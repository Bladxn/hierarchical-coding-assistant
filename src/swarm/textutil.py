"""Text utilities shared by evidence capture, the CLI, and the server."""

from __future__ import annotations

SUMMARY_FIELDS = (
    "stated_goal",
    "statement",
    "claim",
    "verdict",
    "status",
    "reason",
)


def summarize_payload(payload: dict, width: int = 80) -> str:
    """One-line gist of an artifact payload for trails and dashboards."""
    parts = []
    for field in SUMMARY_FIELDS:
        if field in payload and payload[field]:
            parts.append(f"{field}={str(payload[field])[:width]!r}")
    return "  ".join(parts)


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
