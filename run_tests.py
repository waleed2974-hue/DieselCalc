"""Run every test file in a fresh Python process and summarize the result."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TESTS = [
    "test_parser.py",
    "test_analysis.py",
    "test_destinations.py",
    "test_db.py",
    "test_groq.py",
    "test_ui_smoke.py",
]


def main() -> int:
    root = Path(__file__).resolve().parent
    failed: list[str] = []
    for name in TESTS:
        path = root / name
        print(f"\n=== {name} ===", flush=True)
        result = subprocess.run([sys.executable, str(path)], cwd=root)
        if result.returncode != 0:
            failed.append(name)
    print("\n" + "=" * 60)
    if failed:
        print("FAILED:", ", ".join(failed))
        return 1
    print(f"All {len(TESTS)} test files passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
