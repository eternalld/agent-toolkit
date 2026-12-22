#!/usr/bin/env python3
"""Validate a merged experiment card and its declared topology checks."""

import os
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import (ArgumentParser, add_json, finding,  # noqa: E402
                           load_profile_and_card_layers, number_in_range, run_cli, section)
from ops_state import effective_non_waivable, read_state  # noqa: E402

MODES = ("lite", "standard", "strict")
BATCH_UNITS = ("prompt", "rollout")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _content(value):
    return _text(value) or (isinstance(value, (list, dict)) and bool(value))


def _positive_integer(value):
    return type(value) is int and value > 0


def _norm_path(value):
    return os.path.abspath(os.path.normpath(os.path.expanduser(str(value).strip())))


def _teacher_map_covers_domains(model, data):
    teachers = model.get("domain_teachers")
    domains = data.get("domains")
    return (isinstance(domains, list) and bool(domains) and isinstance(teachers, dict)
            and all(_text(domain) and _text(teachers.get(domain)) for domain in domains)
            and all(_text(path) for path in teachers.values()))


def _teachers_offload(model, data):
    settings = model.get("teachers_param_offload")
    teachers = model.get("domain_teachers")
    if not teachers:
        teachers = model.get("teachers") or data.get("domains") or []
    if isinstance(settings, list):
        if not isinstance(teachers, (list, dict)):
            return False
        return len(settings) >= max(1, len(teachers)) and all(value is True for value in settings)
    if not isinstance(settings, dict) or not settings or any(value is not True for value in settings.values()):
        return False
    if isinstance(teachers, dict) and set(teachers) <= settings.keys():
        return True
    if isinstance(teachers, list) and teachers:
        if all(isinstance(t, str) and t in settings for t in teachers):
            return True
        return all(index in settings or str(index) in settings for index in range(len(teachers)))
    return False


def compute_estimated_disk_gb(config):
    budget = section(config, "budget")
    evaluation = section(config, "eval")
    checkpoint_disk = number_in_range(budget.get("estimated_checkpoint_gb", 0),
                                      "budget.estimated_checkpoint_gb")
    eval_disk = number_in_range(evaluation.get("estimated_eval_disk_gb",
                                               budget.get("estimated_eval_disk_gb", 0)),
                                "estimated_eval_disk_gb")
    explicit_total = number_in_range(budget.get("estimated_total_disk_gb", 0),
                                     "budget.estimated_total_disk_gb")
    total_disk = max(explicit_total, checkpoint_disk + eval_disk)
    return checkpoint_disk, eval_disk, total_disk


def validate_card(card, mode=None, *, profile_layer=None, card_layer=None, state_file=None):
    meta = section(card, "meta")
    declared_mode = meta.get("mode")
    effective_mode = declared_mode if mode is None else mode
    objective = section(card, "objective")
    training = section(card, "training")
    model = section(card, "model")
    paths = section(card, "paths")
    controls = section(card, "controls")
    data = section(card, "data")
    evaluation = section(card, "eval")
    checks = section(card, "checks")
    blockers = []
    advisories = []

    if declared_mode == "strict" and mode is not None and mode != "strict":
        blockers.append(finding("mode_downgrade",
                                f"Cannot downgrade a strict card to mode={mode!r}"))

    required = [
        ("meta.run_id", meta.get("run_id"), _text),
        ("meta.mode", effective_mode, lambda value: value in MODES),
        ("objective.hypothesis", objective.get("hypothesis"), _text),
        ("model.init_model", model.get("init_model"), _text),
        ("training.global_batch_size", training.get("global_batch_size"), _positive_integer),
        ("training.total_steps", training.get("total_steps"), _positive_integer),
    ]
    formal = effective_mode in ("standard", "strict")
    if formal:
        required.extend([
            ("objective.success_criteria", objective.get("success_criteria"), _content),
            ("objective.stop_criteria", objective.get("stop_criteria"), _content),
            ("controls.baseline", controls.get("baseline"), _content),
            ("model.precision", model.get("precision"), _text),
            ("paths.heavy_root", paths.get("heavy_root"), _text),
            ("training.save_contents", training.get("save_contents"), _content),
        ])
    elif paths.get("heavy_root") not in (None, ""):
        required.append(("paths.heavy_root", paths["heavy_root"], _text))
    for key, value, valid in required:
        if not valid(value):
            blockers.append(finding(key, f"{key} is missing or invalid"))

    # Path-bound heavy_root approval (prevents cross-path inheritance from a profile).
    heavy_root = paths.get("heavy_root")
    if formal or heavy_root not in (None, ""):
        approved = paths.get("heavy_root_approved") is True
        approved_path = paths.get("approved_heavy_root")
        path_mismatch = (
            _text(heavy_root)
            and _text(approved_path)
            and _norm_path(approved_path) != _norm_path(heavy_root)
        )
        inherited_for_different_path = False
        if profile_layer is not None and card_layer is not None:
            prof_paths = section(profile_layer, "paths")
            card_paths = section(card_layer, "paths")
            if (
                prof_paths.get("heavy_root_approved") is True
                and "heavy_root_approved" not in card_paths
                and _text(card_paths.get("heavy_root"))
                and (
                    not _text(prof_paths.get("heavy_root"))
                    or _norm_path(card_paths["heavy_root"]) != _norm_path(prof_paths["heavy_root"])
                )
            ):
                inherited_for_different_path = True
        if not approved or path_mismatch or inherited_for_different_path:
            blockers.append(finding(
                "heavy_root_approved",
                "Obtain explicit user approval bound to this exact heavy_root path before creating it",
                heavy_root=heavy_root,
                approved_heavy_root=approved_path,
            ))

    # Strict mode: prevent card from silently disabling checks enabled by a profile.
    if effective_mode == "strict" and profile_layer is not None and card_layer is not None:
        prof_checks = section(profile_layer, "checks")
        card_checks = section(card_layer, "checks")
        for key, prof_val in prof_checks.items():
            if prof_val is True and card_checks.get(key) is False:
                blockers.append(finding(
                    "profile_check_disabled",
                    f"Card cannot disable profile check {key!r} in strict mode",
                    disabled_check=key,
                ))

    global_batch = training.get("global_batch_size")
    mini_batch = training.get("mini_batch_size")
    dp_size = training.get("dp_size")
    responses = training.get("n_responses", 1)
    epochs = training.get("ppo_epochs", 1)
    batch_unit = training.get("batch_unit", "prompt")
    if batch_unit not in BATCH_UNITS:
        blockers.append(finding("training.batch_unit", f"batch_unit must be one of {BATCH_UNITS}"))
        batch_unit = "prompt"

    def _dp_divisible():
        if not all(map(_positive_integer, (global_batch, mini_batch, dp_size))):
            return False
        if batch_unit == "rollout":
            if not _positive_integer(responses):
                return False
            effective_global = global_batch * responses
            return effective_global % dp_size == mini_batch % dp_size == effective_global % mini_batch == 0
        return global_batch % dp_size == mini_batch % dp_size == global_batch % mini_batch == 0

    def _off_policy_updates():
        if _positive_integer(epochs) and epochs > 1:
            return True
        if not all(map(_positive_integer, (global_batch, mini_batch))):
            return False
        if batch_unit == "rollout":
            return _positive_integer(responses) and (global_batch * responses > mini_batch)
        return global_batch > mini_batch

    invariants = {
        "require_dp_divisibility": (
            _dp_divisible,
            "Global and mini batches must be divisible by DP size, and global by mini batch (consistent with batch_unit)",
        ),
        "require_off_policy_inner_updates": (
            _off_policy_updates,
            "Require >1 inner update per step (global_batch > mini_batch in prompt units, global*n > mini in rollout units, or ppo_epochs > 1)",
        ),
        "require_explicit_domain_teacher_map": (
            lambda: _teacher_map_covers_domains(model, data),
            "Provide an explicit teacher path for every configured domain",
        ),
        "require_all_teachers_param_offload": (
            lambda: _teachers_offload(model, data),
            "Enable parameter offload explicitly for every teacher, including the primary teacher",
        ),
        "require_explicit_val_split": (
            lambda: _content(data.get("val_files")),
            "Provide explicit data.val_files instead of relying on implicit framework splitting",
        ),
        "require_readonly_eval_declared": (
            lambda: _content(paths.get("readonly_eval")) or _content(evaluation.get("spec_paths")),
            "Declare paths.readonly_eval or eval.spec_paths for read-only evaluation integrity",
        ),
    }
    for key, (valid, message) in invariants.items():
        if key in checks and type(checks[key]) is not bool:
            blockers.append(finding(key, f"checks.{key} must be a boolean"))
        elif checks.get(key) and not valid():
            blockers.append(finding(key, message))

    # Surface any unknown check flags so unimplemented checks NEVER fail silently.
    for key, val in checks.items():
        if key not in invariants and val:
            advisories.append(finding(
                "unimplemented_check",
                f"checks.{key} has no automated validator in validate_card.py; move to [manual_checklist] or implement",
                check_name=key,
            ))

    _, eval_disk, total_disk = compute_estimated_disk_gb(card)
    if evaluation.get("benchmarks") and eval_disk == 0:
        advisories.append(finding("eval_disk_budget", "Benchmarks are listed with zero estimated eval disk"))

    # Apply recorded single-run waivers if --state-file is supplied (never waive non-waivable checks in strict mode).
    waived_blockers = []
    if state_file is not None:
        state = read_state(state_file)
        waivers = state.get("waivers", {})
        non_waivable = set(effective_non_waivable(state.get("non_waivable_checks")))
        remaining = []
        for issue in blockers:
            chk = issue.get("check")
            if chk in waivers and not (effective_mode == "strict" and chk in non_waivable):
                waived_blockers.append({**issue, "waiver": waivers[chk]})
            else:
                remaining.append(issue)
        blockers = remaining

    ok = not blockers
    return {
        "ok": ok,
        "passed": ok,
        "mode": effective_mode,
        "batch_unit": batch_unit,
        "blockers": blockers,
        "waived_blockers": waived_blockers,
        "advisories": advisories,
        "estimated_total_disk_gb": total_disk,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--card", required=True)
    parser.add_argument("--profile", action="append")
    parser.add_argument("--base-profile")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--state-file", help="optional ops_manifest.json to apply recorded single-run waivers")
    add_json(parser)

    def _run(a):
        prof_layer, card_layer, merged = load_profile_and_card_layers(a.card, a.profile, a.base_profile)
        return validate_card(
            merged, a.mode, profile_layer=prof_layer, card_layer=card_layer, state_file=a.state_file
        )

    return run_cli(parser.parse_args(), _run)


if __name__ == "__main__":
    raise SystemExit(main())
