"""Field-by-field comparison of result files with hand-written golden files.

    python -m app.eval                      # compare results/*.json with tests/golden/*.json
    python -m app.eval --extract samples/   # run extraction now (no database) and compare

Each field is one of:
  correct   the value matches what the bill prints (numbers by value, text case/space-insensitive)
  missing   the service returned null where the bill prints a value
  wrong     the service returned a different value
  invented  the service returned a value where the bill prints none
A wrong or invented value is *flagged* if its confidence is below the review threshold or
a review reason names it; otherwise it is *silent*: the outcome the brief calls the worst.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.normalise.text import fold

THRESHOLD = Decimal("0.80")


@dataclass
class Outcome:
    key: str
    expected: object
    actual: object
    status: str  # correct | missing | wrong | invented
    flagged: bool


NUMERIC = {"declared_total", "adjustment_1", "adjustment_2", "adjustment_3", "total_tax_amount",
           "quantity", "unit_value", "line_total"}


def _same(expected, actual, column: str) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if column in NUMERIC:  # by value: "0" == "0.00"; ids and codes are compared as text ('0048217')
        try:
            return Decimal(str(expected)) == Decimal(str(actual))
        except InvalidOperation:
            return False
    norm = lambda s: re.sub(r"\s+", " ", fold(str(s))).strip(" .,")  # noqa: E731
    return norm(expected) == norm(actual)


def _flagged(result: dict, key: str) -> bool:
    conf = result.get("confidence", {}).get(key)
    if conf is not None and Decimal(str(conf)) < THRESHOLD:
        return True
    return any(key in r for r in result.get("review_reasons", []))


def compare(result: dict, golden: dict) -> list[Outcome]:
    out: list[Outcome] = []
    accept_null = set(golden.get("accept_null", []))

    def one(key: str, expected, actual) -> None:
        column = key.split(".")[-1]
        if _same(expected, actual, column):
            status = "correct"
        elif actual is None:
            named = any(r.startswith((f"missing:{column}", f"unreadable:{key}")) or key in r
                        for r in result.get("review_reasons", []))
            status = "correct" if key in accept_null and named else "missing"
        elif expected is None:
            status = "invented"
        else:
            status = "wrong"
        out.append(Outcome(key, expected, actual, status, status in ("missing",) or _flagged(result, key)))

    for col, expected in golden["header"].items():
        one(f"header.{col}", expected, result["header"].get(col))
    got = {li["line_number"]: li for li in result.get("line_items", [])}
    for gl in golden["line_items"]:
        n = gl["line_number"]
        rl = got.get(n, {})
        for col, expected in gl.items():
            if col != "line_number":
                one(f"line_items[{n}].{col}", expected, rl.get(col))
    for n in sorted(set(got) - {gl["line_number"] for gl in golden["line_items"]}):
        # an extra line is flagged only if the line itself is (not merely the document)
        out.append(Outcome(f"line_items[{n}]", None, "extra line", "invented",
                           _flagged(result, f"line_items[{n}].line_total")))
    exp_valid = golden.get("is_arithmetic_valid")
    if exp_valid is not None and result.get("is_arithmetic_valid") != exp_valid:
        # a false "valid" is the dangerous direction; a false "invalid" is a missed reconciliation
        # a false "valid" is never flagged (nothing warns the reader); a false "invalid" is a review
        falsely_valid = bool(result.get("is_arithmetic_valid"))
        out.append(Outcome("is_arithmetic_valid", exp_valid, result.get("is_arithmetic_valid"),
                           "wrong" if falsely_valid else "missing", not falsely_valid))
    return out


def summarise(name: str, result: dict, outcomes: list[Outcome]) -> dict:
    count = lambda s: sum(o.status == s for o in outcomes)  # noqa: E731
    silent = [o for o in outcomes if o.status in ("wrong", "invented") and not o.flagged]
    return {
        "document": name,
        "fields": len(outcomes),
        "correct": count("correct"),
        "missing": count("missing"),
        "wrong": count("wrong") + count("invented"),
        "silent_wrong": len(silent),
        "flagged_fields": sum(1 for k, v in result.get("confidence", {}).items() if Decimal(str(v)) < THRESHOLD),
        "is_arithmetic_valid": result.get("is_arithmetic_valid"),
        "needs_review": result.get("needs_review"),
        "review_reasons": len(result.get("review_reasons", [])),
        "silent": [f"{o.key}: expected {o.expected!r}, got {o.actual!r}" for o in silent],
        "errors": [f"{o.key} [{o.status}{', flagged' if o.flagged else ''}]: expected {o.expected!r}, got {o.actual!r}"
                   for o in outcomes if o.status != "correct"],
    }


def markdown(rows: list[dict]) -> str:
    lines = [
        "| Bill | Fields | Correct | Null (flagged) | Wrong | Silent wrong | Low-confidence fields | Reconciles | Needs review |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['document']} | {r['fields']} | {r['correct']} | {r['missing']} | {r['wrong']} | {r['silent_wrong']} | "
            f"{r['flagged_fields']} | {'yes' if r['is_arithmetic_valid'] else 'no'} | {'yes' if r['needs_review'] else 'no'} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", type=Path, default=Path("results"))
    ap.add_argument("--golden", type=Path, default=Path("tests/golden"))
    ap.add_argument("--extract", type=Path, help="run extraction on this folder instead of reading results/")
    ap.add_argument("-v", "--verbose", action="store_true", help="list every field that is not correct")
    args = ap.parse_args(argv)

    rows = []
    for gpath in sorted(args.golden.glob("*.json")):
        golden = json.loads(gpath.read_text(encoding="utf-8"))
        if args.extract:
            from app.pipeline.extract import extract_file

            src = next(args.extract.glob(gpath.stem + ".*"), None)
            if src is None:
                continue
            result = extract_file(src, Path("/tmp/eval-cache")).model_dump(mode="json")
        else:
            rpath = args.results / gpath.name
            if not rpath.exists():
                print(f"missing result file: {rpath}", file=sys.stderr)
                continue
            result = json.loads(rpath.read_text(encoding="utf-8"))
        rows.append(summarise(gpath.stem, result, compare(result, golden)))
    print(markdown(rows))
    for r in rows:
        if args.verbose and r["errors"]:
            print(f"\n{r['document']}:")
            for e in r["errors"]:
                print(f"  - {e}")
    silent = sum(r["silent_wrong"] for r in rows)
    print(f"\nsilent wrong values: {silent}")
    return 1 if silent else 0


if __name__ == "__main__":
    sys.exit(main())
