"""Write a result file atomically: temp file in the same folder, then os.replace."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app.output.schema import DocumentResult


def result_path(results_dir: Path, source_file: str, origin: str, sha256: str) -> Path:
    stem = Path(source_file).stem
    if origin == "upload":  # never overwrite a sample's result
        return results_dir / "uploads" / f"{stem}_{sha256[:8]}.json"
    return results_dir / f"{stem}.json"


def write_result(result: DocumentResult, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    data = result.model_dump(mode="json")
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, target)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return target
