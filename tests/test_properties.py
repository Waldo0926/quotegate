"""Property-based tests for quotegate using Hypothesis.

Verifies verbatim soundness, sentence-boundary invariants, determinism,
bounds/uniqueness, idempotence on kept quotes, and fuzz crash-freedom.
"""
from __future__ import annotations

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from quotegate import Passage, Rules, check, parse, sentence

NON_OK_STATUSES = {"unsure", "uncited", "unsupported", "fragment"}

_SENTENCE_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), min_codepoint=32),
    min_size=0,
    max_size=120,
)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


@st.composite
def passages_st(draw: st.DrawFn) -> list[Passage]:
    n = draw(st.integers(min_value=1, max_value=4))
    out: list[Passage] = []
    for _ in range(n):
        lines = draw(st.lists(_SENTENCE_TEXT, min_size=1, max_size=5))
        title = lines[0] if draw(st.booleans()) and lines[0] and "\n" not in lines[0] else None
        text = "\n".join(lines)
        out.append(
            Passage(
                text=text,
                title=title,
                soft_breaks=draw(st.booleans()),
                qa=draw(st.booleans()),
            )
        )
    return out


@st.composite
def rules_st(draw: st.DrawFn) -> Rules:
    min_chars = draw(st.integers(min_value=1, max_value=20))
    max_chars = draw(st.integers(min_value=min_chars, max_value=260))
    max_quotes = draw(st.integers(min_value=1, max_value=6))
    current_year = draw(st.sampled_from([0, 2025, 2026, 2027]))
    return Rules(
        min_chars=min_chars,
        max_chars=max_chars,
        max_quotes=max_quotes,
        current_year=current_year,
    )


@given(reply=st.text(max_size=400))
@settings(max_examples=200)
def test_parse_never_crashes_and_returns_valid_pairs(reply: str) -> None:
    parsed = parse(reply)
    for num, quote in parsed:
        assert isinstance(num, int) and num >= 0
        assert isinstance(quote, str) and len(quote) >= 1


@given(
    quote=st.text(max_size=80),
    text=st.text(max_size=250),
    soft_breaks=st.booleans(),
    has_title=st.booleans(),
)
@settings(max_examples=250)
def test_sentence_span_invariants(
    quote: str, text: str, soft_breaks: bool, has_title: bool
) -> None:
    first_line = text.split("\n", 1)[0]
    title = first_line if has_title and first_line else None
    p = Passage(text=text, title=title, soft_breaks=soft_breaks)
    span = sentence(quote, p)
    if span is None:
        return
    start, end = span
    assert 0 <= start < end <= len(text)
    assert not text[start].isspace()
    assert _squash(quote) in _squash(text[start:end])


@given(
    passages=passages_st(),
    reply=st.text(max_size=400),
    rules=rules_st(),
)
@settings(max_examples=250)
def test_check_arbitrary_reply_invariants(
    passages: list[Passage], reply: str, rules: Rules
) -> None:
    r1 = check(reply, passages, rules)
    r2 = check(reply, passages, rules)
    assert r1 == r2
    assert r1.ok == bool(r1.kept)
    assert len(r1.kept) <= rules.max_quotes
    if not r1.ok:
        assert r1.status in NON_OK_STATUSES

    seen: set[tuple[int, str]] = set()
    for q in r1.kept:
        assert 1 <= q.passage <= len(passages)
        p = passages[q.passage - 1]
        assert 0 <= q.start < q.end <= len(p.text)
        assert len(q.text) <= rules.max_chars
        assert len(_squash(q.text)) > 0
        assert _squash(q.text) in _squash(p.text[q.start : q.end])
        assert (q.passage, q.text) not in seen
        seen.add((q.passage, q.text))


@given(
    sentences=st.lists(
        st.text(
            alphabet=st.characters(
                blacklist_categories=("Cs",),
                blacklist_characters="\r\n[]【】†。！？!?.",
                min_codepoint=32,
            ),
            min_size=12,
            max_size=70,
        ),
        min_size=1,
        max_size=5,
        unique=True,
    ),
    rules=rules_st(),
)
@settings(max_examples=200)
def test_check_verbatim_slices_soundness_and_idempotence(
    sentences: list[str], rules: Rules
) -> None:
    # Build clean prose passages with unambiguous sentence boundaries.
    passage_text = "\n".join(f"{s}。" for s in sentences)
    passages = [Passage(passage_text)]
    lines = []
    for s in sentences:
        # Take a non-empty substring slice from inside the sentence.
        mid = len(s) // 2
        frag = s[: max(rules.min_chars, mid)] if len(s) >= rules.min_chars else s
        lines.append(f"[1] {frag}")
    reply = "\n".join(lines)

    res = check(reply, passages, rules)
    assert len(res.kept) <= rules.max_quotes
    for q in res.kept:
        assert _squash(q.text) in _squash(passage_text[q.start : q.end])
        # When each sentence text occurs once in the passage, re-checking the kept line is idempotent.
        if _squash(passage_text).count(_squash(q.text)) == 1 and not q.text.endswith(("]", "】")):
            recheck = check(f"[{q.passage}] {q.text}", passages, rules)
            assert recheck.ok, (q, recheck)
            assert recheck.kept[0].text == q.text
