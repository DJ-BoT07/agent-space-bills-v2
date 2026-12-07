"""Command line: process bills now, with or without the database.

    python -m app.cli process samples/new_bill.pdf [more files or folders]
    python -m app.cli process --dry-run new_bill.pdf      # print the result JSON, store nothing
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.config import get_settings
from app.pipeline.startup import SUPPORTED_SUFFIXES


def _files(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        if p.is_dir():
            out.extend(sorted(x for x in p.iterdir() if x.suffix.lower() in SUPPORTED_SUFFIXES))
        else:
            out.append(p)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("process", help="extract, reconcile, store and write results")
    pr.add_argument("paths", nargs="+", type=Path)
    pr.add_argument("--dry-run", action="store_true", help="no database, no result file: print JSON")
    args = ap.parse_args(argv)

    failed = 0
    for path in _files(args.paths):
        try:
            if args.dry_run:
                from app.pipeline.extract import extract_file

                result = extract_file(path, get_settings().cache_dir, get_settings().review_threshold)
                print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
            else:
                from app.pipeline.run import process_file

                r = process_file(path, origin="samples")
                print(f"{path.name}: lines={len(r.line_items)} valid={r.is_arithmetic_valid} "
                      f"review={r.needs_review} reasons={len(r.review_reasons)}")
        except Exception as exc:  # noqa: BLE001 - report and continue with the next file
            failed += 1
            print(f"{path.name}: FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
