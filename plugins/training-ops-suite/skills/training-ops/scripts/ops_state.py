#!/usr/bin/env python3
"""Maintain a run manifest and its single-run waivers."""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import (ArgumentParser, add_json, finding, load_merged_config,  # noqa: E402
                           run_cli, section)

MODES = ("lite", "standard", "strict")
VALID_STAGE_STATUSES = ("pass", "warn", "fail")
DEFAULT_STATE_FILE = "ops_manifest.json"
NON_WAIVABLE = ("readonly_eval_integrity", "train_eval_decontamination",
                "fail_closed_denominator", "no_fabricated_logs", "heavy_root_approved")


def utc_timestamp():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_target_path(path):
    """Resolve symlinks so atomic writes update the persistent target without destroying the link."""
    raw = Path(path)
    if raw.is_symlink():
        return raw.resolve()
    return raw


@contextmanager
def _state_lock(path):
    target = _resolve_target_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield target
    finally:
        os.close(descriptor)


def _write_state(target, state):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                prefix=f".{target.name}.", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(state, handle, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _check_ids(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple)) and all(isinstance(item, str) and item.strip()
                                                for item in value):
        return [item.strip() for item in value]
    raise ValueError("non_waivable_checks must be a list of IDs or a comma-separated string")


def effective_non_waivable(*extras):
    """Always preserve built-in NON_WAIVABLE checks as an irreducible minimum set."""
    merged = list(NON_WAIVABLE)
    for extra in extras:
        for item in _check_ids(extra):
            if item not in merged:
                merged.append(item)
    return merged


def read_state(path):
    target = _resolve_target_path(path)
    state = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or state.get("mode") not in MODES or not state.get("run_id"):
        raise ValueError("Invalid run state: expected run_id and a supported mode")
    for key in ("stages", "waivers"):
        if not isinstance(state.get(key), dict) or any(
            not isinstance(entry, dict) for entry in state[key].values()
        ):
            raise ValueError(f"Invalid run state: expected a mapping of {key}")
    # Enforce irreducible policy even if state file was edited on disk.
    state["non_waivable_checks"] = effective_non_waivable(state.get("non_waivable_checks"))
    return state


def init_state(path, run_id, mode, card=None):
    if not run_id.strip() or mode not in MODES:
        raise ValueError("A nonempty run ID and a supported mode are required")
    config = load_merged_config(card) if card is not None else {}
    if card is not None:
        card_meta = section(config, "meta")
        card_run_id = card_meta.get("run_id")
        if isinstance(card_run_id, str) and card_run_id.strip() and card_run_id.strip() != run_id.strip():
            raise ValueError(f"run_id {run_id!r} does not match card meta.run_id {card_run_id!r}")
        card_mode = card_meta.get("mode")
        if card_mode == "strict" and mode != "strict":
            raise ValueError("Cannot initialize a non-strict state from a strict experiment card")
    strict = section(section(config, "modes"), "strict")
    extra_policy = strict.get("non_waivable_checks", config.get("non_waivable_checks"))
    state = {"run_id": run_id, "mode": mode, "created_at": utc_timestamp(),
             "card": str(Path(card).resolve()) if card is not None else None,
             "non_waivable_checks": effective_non_waivable(extra_policy),
             "stages": {}, "waivers": {}}
    with _state_lock(path) as target:
        if os.path.lexists(target):
            raise ValueError(f"State file already exists: {path}")
        _write_state(target, state)
    return state


def record_stage(path, stage, status, summary=None, evidence=None):
    if not stage.strip() or status not in VALID_STAGE_STATUSES:
        raise ValueError("A nonempty stage and valid status (pass|warn|fail) are required")
    with _state_lock(path) as target:
        state = read_state(target)
        state["stages"][stage] = {"status": status, "summary": summary,
                                  "evidence": [str(item) for item in evidence or ()],
                                  "timestamp": utc_timestamp()}
        _write_state(target, state)
    return state


def waive_check(path, check, reason, approved_by, non_waivable=None):
    check = check.strip()
    if not all(value.strip() for value in (check, reason, approved_by)):
        raise ValueError("A check ID, reason, and approver are required")
    with _state_lock(path) as target:
        state = read_state(target)
        policy = effective_non_waivable(state.get("non_waivable_checks"), non_waivable)
        if state["mode"] == "strict" and check in policy:
            raise ValueError(f"Check {check!r} is non-waivable in strict mode")
        state["waivers"][check] = {"scope": "single_run", "reason": reason,
                                   "approved_by": approved_by, "timestamp": utc_timestamp()}
        _write_state(target, state)
    return state


def report_state(state):
    blockers = []
    for stage, record in state["stages"].items():
        status = record.get("status")
        if status == "fail":
            blockers.append(finding(stage, record.get("summary") or "Stage failed"))
        elif status not in VALID_STAGE_STATUSES:
            blockers.append(finding(stage, f"Invalid stage status {status!r} (fail-closed)"))
    ok = not blockers
    return {"ok": ok, "passed": ok, **state, "blockers": blockers}


def main():
    parser = ArgumentParser(description=__doc__)
    add_json(parser)
    commands = parser.add_subparsers(required=True)
    init = commands.add_parser("init")
    init.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    init.add_argument("--run-id", required=True)
    init.add_argument("--mode", choices=MODES, required=True)
    init.add_argument("--card")
    init.set_defaults(action=lambda a: report_state(init_state(a.state_file, a.run_id, a.mode, a.card)))
    record = commands.add_parser("record")
    record.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    record.add_argument("--stage", required=True)
    record.add_argument("--status", choices=VALID_STAGE_STATUSES, required=True)
    record.add_argument("--summary")
    record.add_argument("--evidence", action="extend", nargs="+")
    record.set_defaults(action=lambda a: report_state(
        record_stage(a.state_file, a.stage, a.status, a.summary, a.evidence)))
    waive = commands.add_parser("waive")
    waive.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    waive.add_argument("--check", required=True)
    waive.add_argument("--reason", required=True)
    waive.add_argument("--approved-by", required=True)
    waive.add_argument("--non-waivable")
    waive.set_defaults(action=lambda a: report_state(
        waive_check(a.state_file, a.check, a.reason, a.approved_by, a.non_waivable)))
    status = commands.add_parser("status")
    status.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    status.set_defaults(action=lambda a: report_state(read_state(a.state_file)))
    for command in (init, record, waive, status):
        add_json(command)
    args = parser.parse_args()
    return run_cli(args, args.action)


if __name__ == "__main__":
    raise SystemExit(main())
