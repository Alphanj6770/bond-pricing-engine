#!/usr/bin/env python3
"""Check SUBMISSION.md against the assignment's report template (stdlib only; never edits the file).

Rules (documented so the count is reproducible):
  * the word count is whitespace-delimited tokens in the whole file (what `wc -w` and word processors report) and
    must be <= LIMIT. An alphanumeric-token count (regex \\w+, which splits "ACT/ACT" and "a-b") is printed as an
    informational WARNING only: it is not how a word limit is normally measured, but a stricter reader might use it.
  * the eight required section headings appear exactly once, in order
  * the header fields are present and the Target Commit Hash holds a 40-hex SHA
Usage: scripts/check_submission.py [SUBMISSION.md]   (exit 0 = ok, 1 = a rule failed)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LIMIT = 800
HEADINGS = (
    "1. Problem Definition",
    "2. Solution Approach with use case",
    "3. User Interface Design",
    "4. System Architecture & Technical Approach",
    "5. Invariants, Concurrency & Edge Conditions",
    "6. Empirical Benchmarks & Performance Metrics",
    "7. Trade-Off Analysis & Scalability Limits",
    "8. AI Assistance Audit Log",
)
FIELDS = (
    "Submission Header",
    "Candidate Name",
    "Institution & Roll Identifier",
    "GitHub Repository Link",
    "Target Commit Hash",
)


def check(text: str) -> tuple[list[str], dict[str, int]]:
    problems: list[str] = []
    ws_words = len(text.split())
    tokens = len(re.findall(r"\w+", text))
    if ws_words > LIMIT:
        problems.append(f"whitespace-delimited words: {ws_words} > {LIMIT}")
    found = [m.group(1).strip() for m in re.finditer(r"^##\s+(.+?)\s*$", text, re.M)]
    if found != list(HEADINGS):
        problems.append(f"section headings are {found}, expected exactly {list(HEADINGS)} in order")
    for f in FIELDS:
        if not re.search(rf"\*\*{re.escape(f)}:\*\*", text):
            problems.append(f"missing header field {f!r}")
    if re.search(r"\[FILL IN:", text):
        problems.append("unresolved placeholder '[FILL IN:' found in document")
    m = re.search(r"\*\*Target Commit Hash:\*\*\s*(.*)$", text, re.M)
    if m:
        raw_val = m.group(1).strip()
        tok = re.match(r"`?([^\s`]+)`?", raw_val)
        sha = tok.group(1) if tok else ""
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            problems.append(f"Target Commit Hash {sha!r} is not a 40-hex SHA")
    return problems, {"whitespace_words": ws_words, "word_tokens": tokens}


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "SUBMISSION.md")
    problems, counts = check(path.read_text(encoding="utf-8"))
    print(f"{path}: {counts['whitespace_words']} whitespace words, {counts['word_tokens']} word tokens (limit {LIMIT})")
    if counts["word_tokens"] > LIMIT:
        print(f"WARNING: a \\w+ tokenizer counts {counts['word_tokens']} (> {LIMIT}); wc -w is the rule used here")
    for p in problems:
        print(f"FAIL: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
