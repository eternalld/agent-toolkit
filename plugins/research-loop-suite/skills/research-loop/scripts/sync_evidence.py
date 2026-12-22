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
    "config.toml",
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
    extra_include_patterns: list[str] | None = None,
    manifest_name: str = "manifest.json",
    exclude_dirs: set[str] | None = None,
    extra_exclude_dirs: set[str] | None = None,
) -> dict:
    if manifest_name in {"", ".", ".."} or any(c in manifest_name for c in ("/", "\\", "\0")):
        raise ValueError(f"Manifest name must be a plain filename: {manifest_name!r}")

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

    raw_dest_dir = root / dest_rel / safe_run_id
    # Ensure no path component from root down to dest_dir is a symlink escaping root.
    cursor = root
    for part in Path(dest_rel, safe_run_id).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError(f"Destination path contains a symlink: {cursor}")
    dest_dir = raw_dest_dir.resolve()
    if not is_within(dest_dir, root) or dest_dir == root:
        raise ValueError(f"Destination directory must reside inside project root: {dest_dir}")
    if dest_dir == src_dir or is_within(src_dir, dest_dir):
        raise ValueError(f"Source run_dir ({src_dir}) overlaps destination ({dest_dir}).")

    patterns = include_patterns or DEFAULT_INCLUDE_PATTERNS
    if extra_include_patterns:
        patterns = list(dict.fromkeys([*patterns, *extra_include_patterns]))
    excluded_dirs = set(EXCLUDED_DIRS) if exclude_dirs is None else set(exclude_dirs)
    if extra_exclude_dirs:
        excluded_dirs.update(extra_exclude_dirs)
    eligible: list[tuple[Path, str, int]] = []
    skipped_oversize: list[dict] = []
    skipped_symlinks: list[str] = []

    # Prune heavy directories and dest_dir in-place during traversal
    for dirpath, dirnames, filenames in os.walk(src_dir, followlinks=False):
        cur_dir = Path(dirpath).resolve()
        pruned: list[str] = []
        for d in sorted(dirnames):
            if d in excluded_dirs:
                continue
            cand = (cur_dir / d)
            if cand.is_symlink():
                skipped_symlinks.append(cand.relative_to(src_dir).as_posix() + "/")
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

    manifest_path = dest_dir / manifest_name
    if manifest_path.is_symlink() or manifest_path.is_dir() or any(
        rel_str.startswith(f"{manifest_name}/") for _, rel_str, _ in eligible
    ):
        raise ValueError(f"Manifest path conflicts with a directory or symlink: {manifest_path}")

    # Load previously recorded renamed collisions for idempotent re-syncs of the same run_id.
    prior_collision_dests: set[str] = set()
    if manifest_path.is_file():
        try:
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in prior.get("renamed_collisions", []) if isinstance(prior, dict) else []:
                if isinstance(entry, dict) and entry.get("file") == manifest_name and entry.get("dest_rel"):
                    prior_collision_dests.add(Path(str(entry["dest_rel"])).name)
        except (OSError, ValueError):
            pass

    def _validate_dest_target(target_path: Path) -> None:
        rel_parts = target_path.relative_to(dest_dir).parts
        check = dest_dir
        for part in rel_parts:
            check = check / part
            if check.is_symlink():
                raise ValueError(f"Refusing to follow destination symlink: {check}")
        if target_path.is_dir():
            raise ValueError(f"Destination path is an existing directory: {target_path}")
        resolved_parent = target_path.parent.resolve()
        if not is_within(resolved_parent, root):
            raise ValueError(f"Destination escapes project root: {target_path}")

    reserved_names = {rel_str.split("/", 1)[0] for _, rel_str, _ in eligible}
    planned: list[tuple[Path, str, Path, bool]] = []
    for item, rel_str, _size in eligible:
        out_path = dest_dir / rel_str
        is_collision = False
        if rel_str == manifest_name:
            is_collision = True
            candidate = f"source_{manifest_name}"
            suffix = 1
            while candidate in reserved_names or (
                os.path.lexists(dest_dir / candidate) and candidate not in prior_collision_dests
            ):
                candidate = f"source_{suffix}_{manifest_name}"
                suffix += 1
            out_path = dest_dir / candidate
            reserved_names.add(candidate)
        # Validate ALL targets BEFORE mutating any destination file (prevents partial dirty writes).
        _validate_dest_target(out_path)
        planned.append((item, rel_str, out_path, is_collision))

    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: list[dict] = []
    renamed_collisions: list[dict] = []
    for item, rel_str, out_path, is_collision in planned:
        if is_collision:
            renamed_collisions.append(
                {"file": rel_str, "dest_rel": out_path.relative_to(root).as_posix()}
            )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, out_path)
        actual_size = out_path.stat().st_size
        copied.append(
            {
                "file": rel_str,
                "dest_rel": out_path.relative_to(root).as_posix(),
                "size_bytes": actual_size,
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
        "renamed_collisions": renamed_collisions,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "passed": True,
        "run_id": safe_run_id,
        "dest_dir": dest_dir.relative_to(root).as_posix(),
        "manifest": manifest_path.relative_to(root).as_posix(),
        "copied_count": len(copied),
        "skipped_oversize": skipped_oversize,
        "skipped_symlinks": skipped_symlinks,
        "renamed_collisions": renamed_collisions,
        "files": copied,
    }


def split_csv(value: str) -> list[str]:
    return [part for token in value.split(",") if (part := token.strip())]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy lightweight auditable logs/metrics from heavy runs/ into Git-tracked results/logs/<RunID>/."
    )
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument("--run-dir", required=True, help="Source run directory (e.g. runs/20261217_s2_RUN_MAIN_01)")
    parser.add_argument("--run-id", required=True, help="RunID used as folder name under results/logs/")
    parser.add_argument(
        "--include",
        type=split_csv,
        help=f"Replace the default filename globs ({','.join(DEFAULT_INCLUDE_PATTERNS)})",
    )
    parser.add_argument(
        "--extra-include",
        type=split_csv,
        help="Comma-separated filename globs to append to the default or --include globs",
    )
    parser.add_argument(
        "--manifest-name",
        default="manifest.json",
        help="Output manifest filename (default: %(default)s)",
    )
    parser.add_argument(
        "--exclude-dirs",
        type=split_csv,
        help=f"Replace excluded directory names (default: {','.join(sorted(EXCLUDED_DIRS))})",
    )
    parser.add_argument(
        "--extra-exclude-dirs",
        type=split_csv,
        help="Comma-separated directory names to append to excluded directories",
    )
    parser.add_argument(
        "--max-kb",
        type=int,
        default=2048,
        help="Max size per promoted file in KB to prevent Git bloat (default: 2048 KB = 2 MB)",
    )
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    args = parser.parse_args(argv)

    if args.exclude_dirs is not None and not args.exclude_dirs:
        err = "--exclude-dirs cannot be empty (refusing to silently disable default heavy-dir exclusions)"
        if args.json:
            print(json.dumps({"passed": False, "error": err}, indent=2, ensure_ascii=False))
        else:
            print(f"[sync_evidence] ERROR: {err}", file=sys.stderr)
        return 1

    try:
        res = sync_evidence(
            root=Path(args.root),
            run_dir=Path(args.run_dir),
            run_id=args.run_id,
            include_patterns=args.include,
            max_file_bytes=max(1, args.max_kb) * 1024,
            extra_include_patterns=args.extra_include,
            manifest_name=args.manifest_name,
            exclude_dirs=None if args.exclude_dirs is None else set(args.exclude_dirs),
            extra_exclude_dirs=None if args.extra_exclude_dirs is None else set(args.extra_exclude_dirs),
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
        for rename in res["renamed_collisions"]:
            print(f"  ! Renamed source {rename['file']} -> {rename['dest_rel']} (manifest name collision)")
        for s in res["skipped_oversize"]:
            print(f"  ! SKIPPED oversized ({s['size_bytes']} B > {s['max_bytes']} B): {s['file']}")
        for sym in res["skipped_symlinks"]:
            print(f"  ! SKIPPED symlink: {sym}")
        print(f"  Manifest: {res['manifest']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
