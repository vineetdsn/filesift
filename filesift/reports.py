"""Pure CSV and JSON report exporters — no Qt."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .models import DupGroup, FileInfo, human_size

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(val: object) -> object:
    """Neutralize CSV formula/DDE injection when strings are opened in spreadsheets."""
    if isinstance(val, str) and val.startswith(_FORMULA_PREFIXES):
        return "'" + val
    return val


def _file_row(f: FileInfo) -> dict:
    return {
        "path": f.path,
        "name": f.name,
        "size": f.size,
        "human_size": human_size(f.size),
        "ext": f.ext,
        "category": f.category,
        "bucket": f.bucket,
        "score": f.score,
        "protected": f.protected,
        "tags": list(f.tags),
        "reasons": list(f.reasons),
        "width": f.width,
        "height": f.height,
        "mtime": f.mtime,
    }


def export_files_csv(dest: str | Path, files: list[FileInfo]) -> int:
    """Write *files* to a UTF-8 CSV file at *dest*. Returns row count written."""
    p = Path(dest)
    p.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "path", "name", "size", "human_size", "ext", "category",
        "bucket", "score", "protected", "tags", "reasons",
        "width", "height", "mtime",
    ]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for f in files:
            row = _file_row(f)
            row["tags"] = ", ".join(row["tags"])
            row["reasons"] = "; ".join(row["reasons"])
            writer.writerow({k: _csv_safe(v) for k, v in row.items()})
    return len(files)


def export_files_json(dest: str | Path, files: list[FileInfo]) -> int:
    """Write *files* to a UTF-8 JSON file at *dest*. Returns record count written."""
    p = Path(dest)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = [_file_row(f) for f in files]
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return len(payload)


def export_duplicates_csv(dest: str | Path, groups: list[DupGroup]) -> int:
    """Write duplicate *groups* (one row per file) to a UTF-8 CSV file. Returns row count."""
    p = Path(dest)
    p.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "group", "kind", "group_wasted_bytes", "path", "name",
        "size", "human_size", "width", "height", "protected",
    ]
    rows = 0
    with open(p, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for idx, g in enumerate(groups, start=1):
            wasted = g.wasted
            for f in g.files:
                writer.writerow({
                    "group": idx,
                    "kind": _csv_safe(g.kind),
                    "group_wasted_bytes": wasted,
                    "path": _csv_safe(f.path),
                    "name": _csv_safe(f.name),
                    "size": f.size,
                    "human_size": human_size(f.size),
                    "width": f.width,
                    "height": f.height,
                    "protected": f.protected,
                })
                rows += 1
    return rows


def export_duplicates_json(dest: str | Path, groups: list[DupGroup]) -> int:
    """Write duplicate *groups* to a UTF-8 JSON file at *dest*. Returns group record count."""
    p = Path(dest)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "group": idx,
            "kind": g.kind,
            "wasted_bytes": g.wasted,
            "files": [
                {
                    "path": f.path,
                    "name": f.name,
                    "size": f.size,
                    "human_size": human_size(f.size),
                    "width": f.width,
                    "height": f.height,
                    "protected": f.protected,
                }
                for f in g.files
            ],
        }
        for idx, g in enumerate(groups, start=1)
    ]
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return len(payload)
