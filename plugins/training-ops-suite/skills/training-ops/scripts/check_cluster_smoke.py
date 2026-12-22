#!/usr/bin/env python3
"""Check filesystem capacity, patch evidence, command probes, and smoke logs."""

import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import (ArgumentParser, add_json, finding, finite_number,  # noqa: E402
                           load_layered_config, number_in_range, run_cli, section)
from parse_metrics import FORMATS, analyze_log, evaluate_rules, monitoring_config  # noqa: E402
from validate_card import compute_estimated_disk_gb  # noqa: E402

GB = 10**9
EXCERPT_LENGTH = 2000


def _merged_profile(args):
    card = getattr(args, "card", None)
    profiles = getattr(args, "profile", None) or []
    return load_layered_config(card, profiles) if (card or profiles) else {}


def check_disk(args):
    config = _merged_profile(args)
    thresholds = {**config, **section(config, "thresholds")}
    minimum = args.min_free_gb
    if minimum is None:
        minimum = thresholds.get("disk_free_min_gb", thresholds.get("min_free_gb"))
    _, _, estimated_total = compute_estimated_disk_gb(config)
    margin = thresholds.get("disk_safety_margin_ratio", 1.0)
    margin = number_in_range(margin, "disk_safety_margin_ratio", minimum=1.0)
    budget_required = estimated_total * margin
    if minimum is None and budget_required == 0:
        raise ValueError("Set --min-free-gb or a profile disk_free_min_gb / budget estimate")
    floor = number_in_range(minimum, "min_free_gb") if minimum is not None else 0.0
    required_gb = max(floor, budget_required)

    paths, blockers = [], []
    for requested in args.path:
        absolute = Path(requested).expanduser().resolve()
        existing = absolute
        while not existing.exists():
            existing = existing.parent
        if not existing.is_dir():
            blockers.append(finding("invalid_destination",
                                    f"Nearest existing ancestor is not a directory: {existing}",
                                    path=requested, existing_path=str(existing)))
            paths.append({"path": requested, "existing_path": str(existing), "mount": None,
                          "free_gb": None, "total_gb": None, "used_percent": None})
            continue
        stats = os.statvfs(existing)
        mount = existing
        while mount != mount.parent and not os.path.ismount(mount):
            mount = mount.parent
        total = stats.f_blocks * stats.f_frsize
        used = (stats.f_blocks - stats.f_bfree) * stats.f_frsize
        free = stats.f_bavail * stats.f_frsize
        free_gb = free / GB
        usage = 100 * used / (used + free) if used + free else None
        paths.append({"path": requested, "existing_path": str(existing), "mount": str(mount),
                      "free_gb": free_gb, "total_gb": total / GB, "used_percent": usage})
        if free_gb < required_gb:
            blockers.append(finding("disk_free", f"Free disk is below {required_gb:g} GB",
                                    path=requested, free_gb=free_gb, required_gb=required_gb))
    ok = not blockers
    return {"ok": ok, "passed": ok, "paths": paths, "min_free_gb": required_gb,
            "disk_free_floor_gb": floor, "estimated_total_disk_gb": estimated_total,
            "disk_safety_margin_ratio": margin, "required_gb": required_gb, "blockers": blockers}


def check_patch(args):
    path = Path(args.patch).resolve(strict=True)
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    matches = args.expected_sha256 is None or digest == args.expected_sha256.strip().lower()
    repo = Path(args.repo).resolve(strict=True)
    root = subprocess.run(["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
                          capture_output=True, text=True, errors="replace", check=False)
    if root.returncode or Path(root.stdout.rstrip("\n")).resolve() != repo:
        raise ValueError("--repo must identify the root of a Git worktree")
    result = subprocess.run(["git", "-C", str(repo), "apply", "--reverse", "--check", str(path)],
                            capture_output=True, text=True, errors="replace", check=False)
    applied = result.returncode == 0
    blockers = []
    if not matches:
        blockers.append(finding("patch_sha256", "Patch SHA-256 does not match the expected digest"))
    if not applied:
        blockers.append(finding("patch_applied", "Git could not reverse-check the patch in the worktree"))
    ok = not blockers
    return {"ok": ok, "passed": ok, "sha256": digest, "hash_matches": matches, "applied": applied,
            "exit_code": result.returncode, "stderr": result.stderr[-EXCERPT_LENGTH:], "blockers": blockers}


def _excerpt(output):
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    return (output or "")[-EXCERPT_LENGTH:]


def run_probe(args):
    timeout = number_in_range(args.timeout, "timeout")
    command = shlex.split(args.cmd)
    if not command or timeout == 0:
        raise ValueError("Probe requires a command and a positive timeout")
    try:
        result = subprocess.run(command, timeout=timeout, capture_output=True,
                                text=True, errors="replace", check=False)
    except subprocess.TimeoutExpired as exc:
        return {"ok": False, "passed": False, "timed_out": True, "exit_code": None,
                "stdout": _excerpt(exc.stdout), "stderr": _excerpt(exc.stderr),
                "blockers": [finding("probe_timeout", f"Probe exceeded {timeout:g} seconds")]}
    blockers = [] if result.returncode == 0 else [finding("probe_failed", "Probe exited unsuccessfully")]
    ok = not blockers
    return {"ok": ok, "passed": ok, "timed_out": False, "exit_code": result.returncode,
            "stdout": _excerpt(result.stdout), "stderr": _excerpt(result.stderr), "blockers": blockers}


def check_smoke_log(args):
    config = _merged_profile(args)
    thresholds = {**config, **section(config, "thresholds")}
    monitoring = monitoring_config(config)
    report = analyze_log(args.log, args.format, config)
    minimum = args.min_steps if args.min_steps is not None else thresholds.get("smoke_steps_min", 2)
    total = args.total_steps if args.total_steps is not None else section(config, "training").get("total_steps")
    if type(minimum) is not int or minimum < 1:
        raise ValueError("min_steps must be a positive integer")
    if total is not None and (type(total) is not int or total < 1):
        raise ValueError("total_steps must be a positive integer")
    if report["completed_steps"] < minimum:
        report["blockers"].append(finding("smoke_steps_min", f"Smoke log requires at least {minimum} steps"))
    for rules in (monitoring.get("assertions", []), monitoring.get("required_assertions", []), args.assertion):
        blockers, advisories = evaluate_rules(report["steps"], rules, check="assertion", require_all_steps=True)
        report["blockers"].extend(blockers)
        report["advisories"].extend(advisories)

    metric = args.step_time_metric or monitoring.get("step_time_metric", "step_time")
    if not isinstance(metric, str) or not metric:
        raise ValueError("step_time_metric must be a metric name")
    step_key = report["step_key"]
    timed_steps: dict[int, float] = {}
    for row in report["steps"]:
        if metric in row:
            timed_steps[row[step_key]] = row[metric]
    # Drop the earliest timed step (warmup) whenever at least 2 timed steps are available.
    ordered_keys = sorted(timed_steps)
    steady_keys = ordered_keys[1:] if len(ordered_keys) >= 2 else ordered_keys
    durations = [timed_steps[k] for k in steady_keys if finite_number(timed_steps[k]) and timed_steps[k] > 0]
    mean = sum(durations) / len(durations) if durations else None
    if total is not None and not durations:
        report["blockers"].append(finding("step_time", f"No positive steady-state readings for {metric!r}"))
    ok = not report["blockers"]
    report.update(ok=ok, passed=ok, min_steps=minimum, mean_step_seconds=mean,
                  estimated_total_hours=mean * total / 3600 if mean is not None and total is not None else None)
    return report


def main():
    parser = ArgumentParser(description=__doc__)
    add_json(parser)
    commands = parser.add_subparsers(required=True)
    disk = commands.add_parser("disk")
    disk.add_argument("--path", required=True, action="extend", nargs="+")
    disk.add_argument("--min-free-gb", type=float)
    disk.add_argument("--card")
    disk.add_argument("--profile", action="append", default=[])
    disk.set_defaults(action=check_disk)
    patch = commands.add_parser("patch")
    patch.add_argument("--repo", required=True)
    patch.add_argument("--patch", required=True)
    patch.add_argument("--expected-sha256")
    patch.set_defaults(action=check_patch)
    probe = commands.add_parser("probe")
    probe.add_argument("--cmd", required=True, help="command and arguments, parsed without a shell")
    probe.add_argument("--timeout", type=float, default=30)
    probe.set_defaults(action=run_probe)
    smoke = commands.add_parser("smoke-log")
    smoke.add_argument("--log", required=True)
    smoke.add_argument("--format", choices=FORMATS)
    smoke.add_argument("--card")
    smoke.add_argument("--profile", action="append", default=[])
    smoke.add_argument("--min-steps", type=int)
    smoke.add_argument("--total-steps", "--target-steps", type=int)
    smoke.add_argument("--step-time-metric")
    smoke.add_argument("--assertion", action="append", default=[])
    smoke.set_defaults(action=check_smoke_log)
    for command in (disk, patch, probe, smoke):
        add_json(command)
    args = parser.parse_args()
    return run_cli(args, args.action)


if __name__ == "__main__":
    raise SystemExit(main())
