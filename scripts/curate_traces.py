#!/usr/bin/env python3
"""Apply the curation rules to an export. Reads and writes local files only.

    python scripts/curate_traces.py traces/traces.jsonl --out traces/dataset
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.orchestration.curation import curate  # noqa: E402
from scripts.export_traces import write_lines  # noqa: E402


def read_lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=Path("traces/dataset"))
    args = parser.parse_args()

    curated = curate(read_lines(args.source))
    manifest = curated["manifest"] | {
        "source_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest()
    }
    write_lines(args.out / "examples.jsonl", curated["examples"])
    write_lines(args.out / "counter_examples.jsonl", curated["counter_examples"])
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
