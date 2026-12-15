"""Zero-dependency AST mutation testing runner for quotegate.

Mutates operators, boolean connectors, and boundary offsets in a temporary
copy of ``src/quotegate/core.py`` and runs the test suite against each mutant
via PYTHONPATH so the working tree is never modified.
"""
from __future__ import annotations

import argparse
import ast
import copy
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "src" / "quotegate" / "core.py"

CMP_SWAPS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
}


def collect_mutants(tree: ast.AST) -> list[tuple[int, str, ast.AST]]:
    """Return [(lineno, description, mutated_tree), ...] for single-site AST mutants."""
    mutants: list[tuple[int, str, ast.AST]] = []

    class Locator(ast.NodeVisitor):
        def __init__(self) -> None:
            self.cmp_idx = 0
            self.bool_idx = 0
            self.unary_idx = 0
            self.const_idx = 0

        def visit_Compare(self, node: ast.Compare) -> None:
            idx = self.cmp_idx
            self.cmp_idx += 1
            for op_idx, op in enumerate(node.ops):
                if type(op) in CMP_SWAPS:
                    mut = copy.deepcopy(tree)
                    finder = _NthNode(ast.Compare, idx)
                    finder.visit(mut)
                    assert finder.found is not None
                    new_op = CMP_SWAPS[type(op)]()
                    finder.found.ops[op_idx] = new_op  # type: ignore[attr-defined]
                    mutants.append((node.lineno, f"cmp {type(op).__name__} -> {type(new_op).__name__}", mut))
            self.generic_visit(node)

        def visit_BoolOp(self, node: ast.BoolOp) -> None:
            idx = self.bool_idx
            self.bool_idx += 1
            mut = copy.deepcopy(tree)
            finder = _NthNode(ast.BoolOp, idx)
            finder.visit(mut)
            assert finder.found is not None
            new_op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            finder.found.op = new_op  # type: ignore[attr-defined]
            mutants.append((node.lineno, f"bool {type(node.op).__name__} -> {type(new_op).__name__}", mut))
            self.generic_visit(node)

        def visit_UnaryOp(self, node: ast.UnaryOp) -> None:
            if isinstance(node.op, ast.Not):
                idx = self.unary_idx
                self.unary_idx += 1
                mut = copy.deepcopy(tree)
                replacer = _ReplaceNthUnaryNot(idx)
                replacer.visit(mut)
                mutants.append((node.lineno, "drop unary not", mut))
            self.generic_visit(node)

        def visit_Constant(self, node: ast.Constant) -> None:
            # Skip dataclass field defaults and regex/docstrings; mutate integer boundary literals in logic.
            if isinstance(node.value, int) and not isinstance(node.value, bool) and node.value in (0, 1):
                idx = self.const_idx
                self.const_idx += 1
                mut = copy.deepcopy(tree)
                finder = _NthNode(ast.Constant, idx, pred=lambda n: isinstance(n.value, int) and not isinstance(n.value, bool) and n.value in (0, 1))
                finder.visit(mut)
                if finder.found is not None:
                    new_val = 1 if node.value == 0 else 2
                    finder.found.value = new_val  # type: ignore[attr-defined]
                    mutants.append((node.lineno, f"const {node.value} -> {new_val}", mut))
            self.generic_visit(node)

    Locator().visit(tree)
    return mutants


class _NthNode(ast.NodeVisitor):
    def __init__(self, cls: type[ast.AST], target_idx: int, pred=None) -> None:
        self.cls = cls
        self.target_idx = target_idx
        self.pred = pred
        self.seen = 0
        self.found: ast.AST | None = None

    def generic_visit(self, node: ast.AST) -> None:
        if self.found is not None:
            return
        if isinstance(node, self.cls) and (self.pred is None or self.pred(node)):
            if self.seen == self.target_idx:
                self.found = node
                return
            self.seen += 1
        super().generic_visit(node)


class _ReplaceNthUnaryNot(ast.NodeTransformer):
    def __init__(self, target_idx: int) -> None:
        self.target_idx = target_idx
        self.seen = 0

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            if self.seen == self.target_idx:
                self.seen += 1
                return node.operand
            self.seen += 1
        return node


def run_mutations(min_score: float = 0.0, timeout_s: float = 15.0) -> int:
    source = TARGET.read_text(encoding="utf-8")
    tree = ast.parse(source)
    mutants = collect_mutants(tree)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_src = Path(tmp) / "src"
        shutil.copytree(ROOT / "src", tmp_src)
        core_copy = tmp_src / "quotegate" / "core.py"

        env = os.environ.copy()
        env["PYTHONPATH"] = str(tmp_src)

        # Baseline sanity check.
        base = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "tests/test_check.py"],
            cwd=ROOT,
            check=False,
            env=env,
            capture_output=True,
            text=True,
        )
        if base.returncode != 0:
            print("Baseline tests failed before mutation:", base.stdout, base.stderr, file=sys.stderr)
            return 2

        killed = 0
        survived: list[tuple[int, int, str]] = []
        for idx, (lineno, desc, mut_tree) in enumerate(mutants, 1):
            ast.fix_missing_locations(mut_tree)
            core_copy.write_text(ast.unparse(mut_tree) + "\n", encoding="utf-8")
            try:
                res = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", "-x", "tests/test_check.py"],
                    cwd=ROOT,
                    check=False,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
                if res.returncode != 0:
                    killed += 1
                else:
                    survived.append((idx, lineno, desc))
            except subprocess.TimeoutExpired:
                killed += 1

    total = len(mutants)
    score = (100.0 * killed / total) if total else 100.0
    print(f"Mutation summary: {killed}/{total} killed ({score:.1f}%), {len(survived)} survived")
    for idx, lineno, desc in survived:
        print(f"  SURVIVED #{idx} line {lineno}: {desc}")
    if score < min_score:
        print(f"Mutation score {score:.1f}% is below threshold {min_score:.1f}%", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description="Run AST mutation testing on quotegate.core")
    p.add_argument("--min-score", type=float, default=0.0, help="Fail if mutation score % is below this")
    p.add_argument("--timeout", type=float, default=15.0, help="Per-mutant pytest timeout in seconds")
    args = p.parse_args()
    raise SystemExit(run_mutations(min_score=args.min_score, timeout_s=args.timeout))


if __name__ == "__main__":
    main()
