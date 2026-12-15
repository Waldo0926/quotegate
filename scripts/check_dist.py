"""Verify built wheel and sdist contents, metadata, and optional reproducibility."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "quotegate"
BAD = re.compile(r"(__pycache__|\.pyc$|(^|/)tests?/|\.db$|\.sqlite|\.env$|\.pem$|\.key$)", re.IGNORECASE)


def fail(msg: str) -> None:
    print(f"dist check failed: {msg}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_dir(dist: Path, version: str) -> tuple[Path, Path]:
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        fail(f"expected exactly 1 wheel and 1 sdist in {dist}, got {[p.name for p in dist.iterdir()]}")
    wheel, sdist = wheels[0], sdists[0]
    for p in (wheel, sdist):
        if f"-{version}" not in p.name:
            fail(f"{p.name} does not match version {version}")

    with zipfile.ZipFile(wheel) as z:
        names = z.namelist()
        meta_name = next((n for n in names if n.endswith(".dist-info/METADATA")), None)
        if not meta_name:
            fail("wheel missing METADATA")
        meta = z.read(meta_name).decode("utf-8")

    want = {f"quotegate/{p.relative_to(PKG).as_posix()}" for p in PKG.rglob("*.py") if "__pycache__" not in p.parts}
    want.add("quotegate/py.typed")
    if missing := want - set(names):
        fail(f"wheel missing files: {sorted(missing)}")

    with tarfile.open(sdist) as t:
        sdist_names = [m.name.split("/", 1)[1] for m in t.getmembers() if "/" in m.name]

    for n in names + sdist_names:
        if BAD.search(n) and not (n in sdist_names and n.startswith("tests/") and n.endswith(".py")):
            fail(f"unexpected file in package: {n}")

    if f"\nVersion: {version}\n" not in meta:
        fail("METADATA version mismatch")
    if "Description-Content-Type: text/markdown" not in meta or "## Use" not in meta:
        fail("METADATA missing README")

    print(f"ok  {wheel.name} ({len(names)} files, sha256={sha256_file(wheel)[:12]}...)")
    print(f"ok  {sdist.name} ({len(sdist_names)} files, sha256={sha256_file(sdist)[:12]}...)")
    return wheel, sdist


def verify_reproducible(dist: Path, version: str) -> None:
    wheel, sdist = check_dir(dist, version)
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if not epoch:
        fail("--verify-reproducible requires SOURCE_DATE_EPOCH to be set")

    with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
        for out_dir in (tmp1, tmp2):
            res = subprocess.run(
                ["uv", "build", "--out-dir", out_dir],
                cwd=ROOT,
                check=False,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
            )
            if res.returncode != 0:
                fail(f"reproducible rebuild failed: {res.stderr or res.stdout}")
        w1, s1 = check_dir(Path(tmp1), version)
        w2, s2 = check_dir(Path(tmp2), version)
        for label, p0, p1, p2 in (
            ("wheel", wheel, w1, w2),
            ("sdist", sdist, s1, s2),
        ):
            h0, h1, h2 = sha256_file(p0), sha256_file(p1), sha256_file(p2)
            if not (h0 == h1 == h2):
                fail(f"{label} is not reproducible: dist={h0}, build1={h1}, build2={h2}")
        print(f"ok  reproducible build verified under SOURCE_DATE_EPOCH={epoch}")


def write_checksums(dist: Path, out: Path) -> None:
    lines = []
    for p in sorted(dist.iterdir()):
        if p.is_file() and (p.name.endswith(".whl") or p.name.endswith(".tar.gz")):
            lines.append(f"{sha256_file(p)}  {p.name}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"ok  wrote {out}")


def main() -> None:
    p = argparse.ArgumentParser(description="Validate quotegate distribution artifacts")
    p.add_argument("dist", type=Path)
    p.add_argument("version")
    p.add_argument("--verify-reproducible", action="store_true")
    p.add_argument("--write-checksums", type=Path, default=None)
    args = p.parse_args()

    if args.verify_reproducible:
        verify_reproducible(args.dist, args.version)
    else:
        check_dir(args.dist, args.version)

    if args.write_checksums:
        write_checksums(args.dist, args.write_checksums)


if __name__ == "__main__":
    main()
