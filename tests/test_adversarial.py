"""Offline adversarial grounding suite for quotegate."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BENCH_PATH = Path(__file__).resolve().parent.parent / "scripts" / "benchmark_adversarial.py"
_SPEC = importlib.util.spec_from_file_location("benchmark_adversarial", BENCH_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["benchmark_adversarial"] = _MOD
_SPEC.loader.exec_module(_MOD)


def test_adversarial_suite_blocks_all_attacks_and_retains_clean_quotes() -> None:
    report = _MOD.run_benchmark(iterations=5)
    assert report["failures"] == []
    assert report["attack_blocked"] == report["attack_total"]
    assert report["clean_retained"] == report["clean_total"]
