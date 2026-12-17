#!/usr/bin/env python3
"""Promote lightweight auditable evidence from a heavy runs/<dir> into Git-tracked results/logs/<RunID>/."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_INCLUDE_PATTERNS = [
    "stdout.log",
    "eval_summary.log",
    "*.log",
    "metrics.jsonl",
    "metrics.json",
    "summary.json",
    "config.yaml",
    "config.yml",
    "config.json",
    "git_commit.txt",
]

EXCLUDED_DIRS = {
    ".git",
    "checkpoints",
    "ckpt",
    "weights",
    "trajectories",
    "cache",
    "wandb",
    "mlruns",
    "tensorboard",
    "__pycache__",
}

SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def matches_any(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, pat) for pat in patterns)


def sync_evidence(
    root: Path,
    run_dir: Path,
    run_id: str,
    include_patterns: list[str] | None = None,
    max_file_bytes: int = 2 * 1024 * 1024,
    dest_rel: str = "results/logs",
) -> dict:
    root = root.resolve()
    src_dir = run_dir.resolve() if run_dir.is_absolute() else (root / run_dir).resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Run directory not found: {src_dir}")

    safe_run_id = run_id.strip()
    if (
        not safe_run_id
        or safe_run_id in {".", ".."}
        or ".." in safe_run_id
        or not SAFE_RUN_ID_RE.fullmatch(safe_run_id)
    ):
        raise ValueError(f"Invalid run_id: {run_id!r}")

    dest_dir = (root / dest_rel / safe_run_id).resolve()
    if not is_within(dest_dir, root) or dest_dir == root:
        raise ValueError(f"Destination directory must reside inside project root: {dest_dir}")
    if dest_dir == src_dir or is_within(src_dir, dest_dir):
        raise ValueError(f"Source run_dir ({src_dir}) overlaps destination ({dest_dir}).")

    patterns = include_patterns or list(DEFAULT_INCLUDE_PATTERNS)
    eligible: list[tuple[Path, str, int]] = []
    skipped_oversize: list[dict] = []
    skipped_symlinks: list[str] = []

    # Prune heavy directories and dest_dir in-place during traversal
    for dirpath, dirnames, filenames in os.walk(src_dir, followlinks=False):
        cur_dir = Path(dirpath).resolve()
        pruned: list[str] = []
        for d in sorted(dirnames):
            if d in EXCLUDED_DIRS:
                continue
            cand = (cur_dir / d)
            if cand.is_symlink():
                continue
            if cand.resolve() == dest_dir:
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fname in sorted(filenames):
            if not matches_any(fname, patterns):
                continue
            item = cur_dir / fname
            rel_str = item.relative_to(src_dir).as_posix()
            if item.is_symlink():
                skipped_symlinks.append(rel_str)
                continue
            if not item.is_file():
                continue
            size = item.stat().st_size
            if size > max_file_bytes:
                skipped_oversize.append({"file": rel_str, "size_bytes": size, "max_bytes": max_file_bytes})
                continue
            eligible.append((item, rel_str, size))

    if not eligible:
        raise RuntimeError(
            f"No eligible lightweight evidence files matched in {src_dir} "
            f"(skipped_oversize={len(skipped_oversize)}, skipped_symlinks={len(skipped_symlinks)})."
        )

    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: list[dict] = []
    for item, rel_str, size in eligible:
        out_path = dest_dir / rel_str
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, out_path)
        copied.append(
            {
                "file": rel_str,
                "dest_rel": out_path.relative_to(root).as_posix(),
                "size_bytes": size,
                "sha256": sha256_file(out_path),
            }
        )

    try:
        source_run_rel = src_dir.relative_to(root).as_posix()
    except ValueError:
        source_run_rel = str(src_dir)

    manifest = {
        "schema_version": 1,
        "run_id": safe_run_id,
        "synced_at": utc_now(),
        "source_host": socket.gethostname(),
        "source_run_dir": source_run_rel,
        "max_file_bytes": max_file_bytes,
        "files": copied,
        "skipped_oversize": skipped_oversize,
        "skipped_symlinks": skipped_symlinks,
    }
    manifest_path = dest_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "passed": True,
        "run_id": safe_run_id,
        "dest_dir": dest_dir.relative_to(root).as_posix(),
        "manifest": manifest_path.relative_to(root).as_posix(),
        "copied_count": len(copied),
        "skipped_oversize": skipped_oversize,
        "skipped_symlinks": skipped_symlinks,
        "files": copied,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy lightweight auditable logs/metrics from heavy runs/ into Git-tracked results/logs/<RunID>/."
    )
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument("--run-dir", required=True, help="Source run directory (e.g. runs/20261217_s2_RUN_MAIN_01)")
    parser.add_argument("--run-id", required=True, help="RunID used as folder name under results/logs/")
    parser.add_argument(
        "--include",
        default=None,
        help="Optional comma-separated filename globs (default: *.log,metrics.json*,summary.json,config.*,git_commit.txt)",
    )
    parser.add_argument(
        "--max-kb",
        type=int,
        default=2048,
        help="Max size per promoted file in KB to prevent Git bloat (default: 2048 KB = 2 MB)",
    )
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    args = parser.parse_args(argv)

    inc = [p.strip() for p in args.include.split(",") if p.strip()] if args.include else None
    try:
        res = sync_evidence(
            root=Path(args.root),
            run_dir=Path(args.run_dir),
            run_id=args.run_id,
            include_patterns=inc,
            max_file_bytes=max(1, args.max_kb) * 1024,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"passed": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"[sync_evidence] ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[sync_evidence] OK | {res['run_id']} -> {res['dest_dir']} ({res['copied_count']} file(s))")
        for f in res["files"]:
            print(f"  + {f['dest_rel']} ({f['size_bytes']} B, sha256={f['sha256'][:12]})")
        for s in res["skipped_oversize"]:
            print(f"  ! SKIPPED oversized ({s['size_bytes']} B > {s['max_bytes']} B): {s['file']}")
        for sym in res["skipped_symlinks"]:
            print(f"  ! SKIPPED symlink: {sym}")
        print(f"  Manifest: {res['manifest']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
