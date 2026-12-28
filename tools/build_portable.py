#!/usr/bin/env python3
"""Render a reviewed archive to a fresh, provider-independent static directory."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from build_editions import ROOT, build, validate


def export(data: Path, output: Path) -> None:
    raw = data.read_bytes()
    editions = validate(json.loads(raw))
    if editions[0]["mode"] == "pilot":
        raise ValueError("Pilot edition is not approved for publication")
    if output.exists() and (not output.is_dir() or output.is_symlink() or any(output.iterdir())):
        raise ValueError("Use a fresh output directory; refusing to overwrite artifacts")
    build(editions, output)
    target = output / "data" / "editions.json"
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(raw)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/editions.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    export(args.data, args.output)


if __name__ == "__main__":
    main()
