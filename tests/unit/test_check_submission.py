"""The submission checker's rules (the real SUBMISSION.md is checked by CI, not by these unit tests)."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_submission", Path(__file__).resolve().parents[2] / "scripts" / "check_submission.py"
)
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)  # type: ignore[union-attr]

HEADER = "".join(f"**{f}:** {'`' + 'a' * 40 + '`' if f == 'Target Commit Hash' else 'x'}\n" for f in cs.FIELDS)


def doc(body="word " * 10, headings=cs.HEADINGS):
    return HEADER + "".join(f"\n## {h}\n{body}\n" for h in headings)


def test_a_conforming_document_passes():
    problems, counts = cs.check(doc())
    assert problems == [] and counts["whitespace_words"] < cs.LIMIT


def test_over_the_limit_fails_on_the_whitespace_count():
    problems, _ = cs.check(doc("word " * 120))
    assert any("whitespace-delimited" in p for p in problems)


def test_slash_joined_tokens_are_counted_by_whitespace_only():
    problems, counts = cs.check(doc("a/b/c/d/e/f/g/h/i/j/k/l/m/n/o/p/q/r/s/t/u/v/w/x/y/z " * 4))
    assert counts["word_tokens"] > counts["whitespace_words"] and problems == []


def test_missing_reordered_or_extra_headings_fail():
    assert cs.check(doc(headings=cs.HEADINGS[:-1]))[0]
    assert cs.check(doc(headings=cs.HEADINGS[::-1]))[0]
    assert cs.check(doc(headings=(*cs.HEADINGS, "9. Bonus")))[0]


def test_bad_hash_and_missing_fields_fail():
    assert any("40-hex" in p for p in cs.check(doc().replace("a" * 40, "abc123"))[0])
    assert any("Candidate Name" in p for p in cs.check(doc().replace("**Candidate Name:**", "**Name:**"))[0])


def test_a_hash_field_without_any_hex_sha_fails():
    # Regression: the field was only validated when a hex run matched, so "TBD" or an empty field passed.
    assert any("Target Commit Hash" in p for p in cs.check(doc().replace("`" + "a" * 40 + "`", "TBD"))[0])
    assert any("Target Commit Hash" in p for p in cs.check(doc().replace("`" + "a" * 40 + "`", ""))[0])


def test_placeholders_fail():
    assert any("placeholder" in p.lower() for p in cs.check(doc().replace("**Candidate Name:** x", "**Candidate Name:** [FILL IN: name]"))[0])
