#!/usr/bin/env python3
"""Load and compose training operations configuration files."""

import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
import tomllib


def _load_yaml(content):
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError(
            "PyYAML is required for YAML config. Use your venv python with PyYAML "
            "installed, or convert the file to .toml or .json."
        ) from exc
    try:
        return yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValueError(str(exc)) from exc


def load_config(path: str | Path) -> dict:
    path = Path(path)
    content = path.read_text(encoding="utf-8-sig")
    loaders = {".toml": tomllib.loads, ".json": json.loads,
               ".yaml": _load_yaml, ".yml": _load_yaml}
    loader = loaders.get(path.suffix.lower())
    try:
        if loader is not None:
            config = loader(content)
        else:
            try:
                config = json.loads(content)
            except json.JSONDecodeError:
                try:
                    config = tomllib.loads(content)
                except tomllib.TOMLDecodeError:
                    config = _load_yaml(content)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    except RuntimeError as exc:
        raise RuntimeError(f"{path}: {exc}") from exc
    if not isinstance(config, dict):
        raise ValueError(f"{path}: configuration root must be a mapping")
    return config


def deep_merge(base: dict, override: dict) -> dict:
    merged = deepcopy(base)
    for key, value in override.items():
        if isinstance(merged.get(key), dict) and isinstance(value, dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def load_profile_and_card_layers(card_path=None, profile_paths=None, base_profile_path=None):
    """Return (profiles_merged, card_dict, full_merged) without mutating inputs."""
    profiles_merged = load_config(base_profile_path) if base_profile_path is not None else {}
    for path in profile_paths or ():
        profiles_merged = deep_merge(profiles_merged, load_config(path))
    if card_path is None:
        return profiles_merged, {}, deepcopy(profiles_merged)

    card_path = Path(card_path)
    card = load_config(card_path)
    declared = section(card, "meta").get("profile_paths", [])
    if not isinstance(declared, list) or any(not isinstance(path, str) or not path.strip()
                                              for path in declared):
        raise ValueError("meta.profile_paths must be a list of paths")
    for path in declared:
        relative = card_path.parent / path
        if relative.exists():
            chosen = relative
        elif path.startswith(("./", "../")) or Path(path).is_absolute():
            chosen = relative if not Path(path).is_absolute() else Path(path)
        else:
            chosen = Path(path)
        profiles_merged = deep_merge(profiles_merged, load_config(chosen))
    full_merged = deep_merge(profiles_merged, card)
    return profiles_merged, card, full_merged


def load_merged_config(card_path, profile_paths=None, base_profile_path=None) -> dict:
    """Apply base, CLI profiles, card-declared profiles, and finally the card."""
    _, _, merged = load_profile_and_card_layers(card_path, profile_paths, base_profile_path)
    return merged


def load_layered_config(card_path=None, profile_paths=None, base_profile_path=None) -> dict:
    """Compose optional base profile, multiple --profile paths, and optional --card."""
    _, _, merged = load_profile_and_card_layers(card_path, profile_paths, base_profile_path)
    return merged


def section(config, key):
    value = config.get(key, {})
    if not isinstance(value, dict):
        raise ValueError(f"{key} must be a mapping")
    return value


def finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def number_in_range(value, name, *, minimum=0, maximum=None):
    if not finite_number(value) or value < minimum or (maximum is not None and value > maximum):
        bounds = f"[{minimum}, {maximum}]" if maximum is not None else f">= {minimum}"
        raise ValueError(f"{name} must be a finite number {bounds}")
    return value


def finding(check, message, **details):
    return {"check": check, "message": message, **details}


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        if "--json" in sys.argv[1:]:
            emit({"ok": False, "passed": False, "blockers": [finding("arguments", message)]}, True)
            raise SystemExit(2)
        super().error(message)


def add_json(parser):
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="emit machine-readable JSON")


def _json_compatible(value):
    if isinstance(value, dict):
        return {key: _json_compatible(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def emit(report, as_json):
    if as_json:
        print(json.dumps(_json_compatible(report), indent=2, ensure_ascii=True,
                         default=str, allow_nan=False))
    else:
        from pprint import pprint
        pprint(report, sort_dicts=False)


def run_cli(args, action, *, config_output=False):
    try:
        report = action(args)
    except (OSError, RuntimeError, ValueError, OverflowError) as exc:
        emit({"ok": False, "passed": False, "blockers": [finding("input_error", str(exc))]},
             getattr(args, "json", False))
        return 1
    if config_output:
        passed = True
    else:
        passed = bool(report.get("ok", report.get("passed", True)))
        if isinstance(report, dict):
            report["ok"] = passed
            report["passed"] = passed
    emit(report, getattr(args, "json", False))
    return 0 if passed else 1


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--card", required=True)
    parser.add_argument("--profile", action="append")
    parser.add_argument("--base-profile")
    add_json(parser)
    args = parser.parse_args()
    return run_cli(args, lambda a: load_merged_config(a.card, a.profile, a.base_profile),
                   config_output=True)


if __name__ == "__main__":
    raise SystemExit(main())
