# Changelog

## Unreleased

- CI runs `mypy --strict` on `src/` on every push and pull request. One missing type argument (`re.Match[str]`) fixed, no change in behaviour.
- Added Hypothesis property-based tests (`tests/test_properties.py`), boundary tests, an offline adversarial grounding and micro-latency benchmark (`scripts/benchmark_adversarial.py`, `tests/test_adversarial.py`), AST mutation check script (`scripts/mutation_check.py`), reproducible build verification (`scripts/check_dist.py` with `SOURCE_DATE_EPOCH`), and PyPI build attestations in `.github/workflows/release.yml`.

## 0.2.0 - 2026-12-13

Ported general quote-verification fixes from `Waldo0926/wechat-bot` (`wxbot/rag.py`):

- Allow Chinese words starting with `其` such as `其他`, `其余`, and `其中` without tripping the `leans_back` check.
- Allow standalone sentences or clauses ending with a semicolon (`；` / `;`) while keeping trailing conjunction checks (`；并且`, `；而且`, etc.).
- Ignore `?` inside `http://` / `https://` URL query strings during sentence boundary detection and question filtering.
- Exclude unit codes (e.g. `FIT2004`), amounts (`RM2000`), file sizes (`2000 KB`), statute titles (`Act 2012`), and ongoing rules (`2018年1月1日或之后`) from the past-year filter.

## 0.1.0 - 2026-10-26

First release, pulled out of the 马莫百科 WeChat bot's `wxbot/rag.py`.

- `check(reply, passages, rules)` reads `[n] sentence` lines and keeps a quote only when it is in passage n (whitespace ignored), widened to the whole sentence, and that sentence reads right alone. Dropped quotes come back with a reason.
- Chinese and English: sentence ends, connectives that lean on text not shown, list items under a colon, FAQ "答：" / "Q:" prefixes.
- `Rules` for lengths, connectives, stop characters, the past-year check and custom checks.
- `quotegate.prompts`: English and Chinese system prompts asking for that format.
