"""Run the public MSCR checks from a clean checkout, with no credentials or model."""
import argparse
import hashlib
import platform
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT / "src")]


def verify_files():
    manifest = ROOT / "SHA256SUMS"
    for entry in manifest.read_text(encoding="utf-8").splitlines():
        expected, rel = entry.split("  ", 1)
        path = (ROOT / rel).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise SystemExit(f"Missing release file: {rel}")
        # Some Git clients convert text line endings on checkout.
        data = path.read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise SystemExit(f"Release fingerprint mismatch: {rel}")
    print("Verified release source and evidence against SHA256SUMS.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Check the release file manifest.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    if not __debug__ or sys.version_info < (3, 12):
        parser.error("Use Python 3.12 or later with assertions enabled.")
    print(f"Python {platform.python_version()} / SQLite {sqlite3.sqlite_version}", flush=True)
    if args.verify:
        verify_files()
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE VIRTUAL TABLE probe USING fts5(body)")
        db.execute("SELECT json_array(1)").fetchone()
    except sqlite3.OperationalError as e:
        raise SystemExit("This Python needs SQLite with FTS5 and JSON support.") from e
    finally:
        db.close()
    print("\nTesting the workflow on synthetic inputs.", flush=True)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    if not result.wasSuccessful():
        return 1
    from examples.candidate_demo import build_example
    from mscr import host
    demo = build_example()
    result = host.apply(**demo)
    print("Original filters", demo["base"]["pair"])
    print("Proposed filters", demo["p"]["pair"])
    print("Physical writes", result["tx"]["ops"])
    if not result["published"]:
        raise SystemExit("Example transaction failed")
    print("PASS. Synthetic tests and recovery demo completed. No model was called.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
