#!/usr/bin/env python3
"""Zero-hardcoding dataset quality, decontamination, gold contract, and eval parity auditor."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import shlex
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import (ArgumentParser, add_json, finding, finite_number,  # noqa: E402
                           load_config, load_layered_config, number_in_range, run_cli, section)


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _dataset_format(path):
    supported = {".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl",
                 ".csv": "csv", ".parquet": "parquet"}
    if path.suffix.lower() in supported:
        return supported[path.suffix.lower()]
    with path.open("rb") as handle:
        if handle.read(4) == b"PAR1":
            return "parquet"
    with path.open(encoding="utf-8-sig") as handle:
        first = next((line.strip() for line in handle if line.strip()), "")
        if first.startswith("["):
            return "json"
        if first.startswith("{"):
            try:
                json.loads(first)
            except json.JSONDecodeError:
                return "json"
            return "jsonl" if any(line.strip() for line in handle) else "json"
    return "csv"


def _parquet_rows(path):
    try:
        import pyarrow.parquet as parquet
    except ImportError as exc:
        raise RuntimeError(
            f"Reading {path} requires pyarrow. Use your venv python with pyarrow installed "
            "or export the dataset to JSONL, JSON, or CSV."
        ) from exc
    dataset = parquet.ParquetFile(path)
    try:
        for batch in dataset.iter_batches():
            yield from batch.to_pylist()
    finally:
        dataset.close()


def _json_rows(handle):
    document = json.load(handle)
    if isinstance(document, list):
        yield from (row if isinstance(row, dict) else {"value": row} for row in document)
    elif isinstance(document, dict):
        # Unwrap common wrapper keys even when sibling metadata keys (e.g. meta/version) exist.
        for key in ("rows", "data", "items", "examples"):
            val = document.get(key)
            if isinstance(val, list) and (not val or isinstance(val[0], dict)):
                yield from (row if isinstance(row, dict) else {"value": row} for row in val)
                return
        yield document
    else:
        raise ValueError("JSON dataset must contain a row object or an array of rows")


def _jsonl_rows(handle):
    for line_number, line in enumerate(handle, 1):
        if line.strip():
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at line {line_number}: {exc.msg}") from exc


def _csv_rows(handle):
    reader = csv.DictReader(handle, strict=True)
    try:
        if reader.fieldnames and len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("CSV header contains duplicate field names")
        yield from reader
    except csv.Error as exc:
        raise ValueError(f"Invalid CSV near line {reader.line_num}: {exc}") from exc


def read_rows(path):
    """Stream rows when the format supports incremental reads."""
    path = Path(path)
    file_format = _dataset_format(path)
    readers = {"json": _json_rows, "jsonl": _jsonl_rows, "csv": _csv_rows}

    def validated(rows):
        for row_number, row in enumerate(rows, 1):
            if not isinstance(row, dict) or None in row:
                raise ValueError(f"{path}: row {row_number} must have named fields")
            yield row

    if file_format == "parquet":
        yield from validated(_parquet_rows(path))
    else:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            yield from validated(readers[file_format](handle))


def extract_text(row: dict[str, Any], text_field: str) -> str | None:
    val = _field(row, text_field)
    if val is None:
        return None
    if isinstance(val, str):
        return val if val.strip() != "" else None
    if isinstance(val, list):
        parts: list[str] = []
        for item in val:
            if isinstance(item, dict) and "content" in item:
                parts.append(str(item.get("content") or ""))
            else:
                parts.append(str(item))
        joined = "\n".join(parts)
        return joined if joined.strip() != "" else None
    if isinstance(val, dict):
        dumped = json.dumps(val, sort_keys=True, ensure_ascii=False)
        return dumped if dumped.strip() != "" else None
    rendered = str(val)
    return rendered if rendered.strip() != "" else None


def extract_overlap_candidates(row: dict[str, Any], text_field: str) -> list[str]:
    """Return full text plus individual user message texts for chat lists so system prefixes cannot mask overlap."""
    full = extract_text(row, text_field)
    if full is None:
        return []
    candidates = [full]
    val = _field(row, text_field)
    if isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and str(item.get("role", "")).lower() == "user":
                content = str(item.get("content") or "")
                if content.strip() and content not in candidates:
                    candidates.append(content)
    return candidates


def normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _field(row, key, default=None):
    if key in row:
        return row[key]
    value = row
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    return value


def percentile(sorted_values: list[int], q: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    frac = pos - lo
    return sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac


def _merged_cfg(args: argparse.Namespace) -> dict[str, Any]:
    return load_layered_config(getattr(args, "card", None), getattr(args, "profile", None))


def _thresholds(cfg: dict[str, Any]) -> dict[str, Any]:
    return {**cfg, **section(cfg, "thresholds")}


def cmd_profile(args: argparse.Namespace) -> dict[str, Any]:
    input_path = Path(args.input)
    rows = read_rows(input_path)
    cfg = _merged_cfg(args)
    thresholds = _thresholds(cfg)
    for value, name in ((args.max_chars, "max_chars"), (args.max_tokens_est, "max_tokens_est")):
        if value is not None:
            number_in_range(value, name)

    total_rows = null_count = 0
    exact_seen: set[str] = set()
    norm_seen: set[str] = set()
    exact_dup = 0
    norm_dup = 0
    char_lens: list[int] = []
    tok_lens: list[int] = []
    over_limit_count = 0
    domain_counts: dict[str, int] = {}

    for total_rows, row in enumerate(rows, 1):
        if args.domain_field:
            dom = str(_field(row, args.domain_field, "<missing>"))
            domain_counts[dom] = domain_counts.get(dom, 0) + 1
        text = extract_text(row, args.text_field)
        if text is None:
            null_count += 1
            continue
        if text in exact_seen:
            exact_dup += 1
        else:
            exact_seen.add(text)
        norm = normalize_text(text)
        if norm in norm_seen:
            norm_dup += 1
        else:
            norm_seen.add(norm)
        clen = len(text)
        tlen = max(1, math.ceil(clen / 4))
        char_lens.append(clen)
        tok_lens.append(tlen)
        exceeded = False
        if args.max_chars is not None and clen > args.max_chars:
            exceeded = True
        if args.max_tokens_est is not None and tlen > args.max_tokens_est:
            exceeded = True
        if exceeded:
            over_limit_count += 1

    char_lens.sort()
    tok_lens.sort()
    denom = max(1, total_rows)
    null_rate = null_count / denom
    exact_dup_rate = exact_dup / denom
    norm_dup_rate = norm_dup / denom
    over_limit_rate = over_limit_count / denom

    domains_summary = {
        dom: {"count": cnt, "share": cnt / denom}
        for dom, cnt in sorted(domain_counts.items())
    }

    blockers: list[dict[str, Any]] = []
    advisories: list[dict[str, Any]] = []

    if total_rows == 0:
        blockers.append(finding("non_empty_dataset", "Dataset has 0 rows."))
    elif null_count == total_rows:
        blockers.append(finding("all_empty_text", f"All {total_rows} rows have empty/missing {args.text_field!r}."))

    max_null_rate = thresholds.get("max_null_rate")
    if max_null_rate is not None:
        max_null_rate = number_in_range(max_null_rate, "max_null_rate", maximum=1)
        if null_rate > float(max_null_rate):
            blockers.append(finding(
                "max_null_rate",
                f"null_rate {null_rate:.4f} exceeds max_null_rate {float(max_null_rate):.4f}",
            ))

    max_dup_rate = thresholds.get("max_duplicate_rate")
    if max_dup_rate is not None:
        max_dup_rate = number_in_range(max_dup_rate, "max_duplicate_rate", maximum=1)
        if norm_dup_rate > float(max_dup_rate):
            advisories.append(finding(
                "max_duplicate_rate",
                f"normalized_duplicate_rate {norm_dup_rate:.4f} exceeds max_duplicate_rate {float(max_dup_rate):.4f}",
            ))

    max_over = thresholds.get("max_over_limit_rate")
    if max_over is not None and (args.max_chars is not None or args.max_tokens_est is not None):
        max_over = number_in_range(max_over, "max_over_limit_rate", maximum=1)
        if over_limit_rate > float(max_over):
            blockers.append(finding(
                "max_over_limit_rate",
                f"over_limit_rate {over_limit_rate:.4f} exceeds max_over_limit_rate {float(max_over):.4f}",
            ))

    return {
        "ok": not blockers,
        "passed": len(blockers) == 0,
        "input": str(input_path),
        "sha256": sha256_file(input_path),
        "total_rows": total_rows,
        "domains": domains_summary,
        "null_count": null_count,
        "null_rate": null_rate,
        "exact_duplicate_count": exact_dup,
        "exact_duplicate_rate": exact_dup_rate,
        "normalized_duplicate_count": norm_dup,
        "normalized_duplicate_rate": norm_dup_rate,
        "length_chars": {
            "p50": percentile(char_lens, 0.50),
            "p90": percentile(char_lens, 0.90),
            "p99": percentile(char_lens, 0.99),
            "max": max(char_lens) if char_lens else 0,
        },
        "length_tokens_est": {
            "p50": percentile(tok_lens, 0.50),
            "p90": percentile(tok_lens, 0.90),
            "p99": percentile(tok_lens, 0.99),
            "max": max(tok_lens) if tok_lens else 0,
        },
        "over_limit_count": over_limit_count,
        "over_limit_rate": over_limit_rate,
        "blockers": blockers,
        "advisories": advisories,
    }


def cmd_overlap(args: argparse.Namespace) -> dict[str, Any]:
    train_rows = read_rows(args.train)
    cfg = _merged_cfg(args)
    thresholds = _thresholds(cfg)
    mode = args.mode or section(cfg, "meta").get("mode")
    profile_limit = thresholds.get("max_train_eval_overlap", 0)
    profile_limit = 0 if profile_limit is None else number_in_range(profile_limit, "max_train_eval_overlap", maximum=1)

    blockers: list[dict[str, Any]] = []
    advisories: list[dict[str, Any]] = []

    if args.max_train_eval_overlap is not None:
        cli_limit = number_in_range(args.max_train_eval_overlap, "max_train_eval_overlap", maximum=1)
        if mode == "strict" and cli_limit > profile_limit:
            blockers.append(finding(
                "strict_decontamination_override",
                f"Cannot relax max_train_eval_overlap ({cli_limit}) above profile limit ({profile_limit}) in strict mode",
            ))
            max_overlap = profile_limit
        else:
            max_overlap = cli_limit
    else:
        max_overlap = profile_limit

    train_exact: set[str] = set()
    train_norm: set[str] = set()
    train_count = train_usable = 0
    for train_count, row in enumerate(train_rows, 1):
        cands = extract_overlap_candidates(row, args.train_text_field or args.text_field)
        if not cands:
            continue
        train_usable += 1
        for text in cands:
            train_exact.add(text)
            train_norm.add(normalize_text(text))

    if not train_exact:
        blockers.append(finding("empty_train_text", "No usable training text was found", path=args.train))
    elif train_usable < train_count:
        advisories.append(finding("partial_train_text",
                                  f"Skipped {train_count - train_usable}/{train_count} unusable train rows"))

    evaluations: list[dict[str, Any]] = []
    for eval_path in args.eval:
        rows = read_rows(eval_path)
        exact_hits = norm_hits = usable = total_rows = 0
        for total_rows, row in enumerate(rows, 1):
            cands = extract_overlap_candidates(row, args.eval_text_field or args.text_field)
            if not cands:
                continue
            usable += 1
            if any(text in train_exact for text in cands):
                exact_hits += 1
            if any(normalize_text(text) in train_norm for text in cands):
                norm_hits += 1
        if not usable:
            blockers.append(finding("empty_eval_text", "No usable eval text was found", path=eval_path))
        elif usable < total_rows:
            advisories.append(finding("partial_eval_text",
                                      f"Skipped {total_rows - usable}/{total_rows} unusable eval rows in {eval_path}"))
        denom = max(1, usable)
        exact_rate = exact_hits / denom
        norm_rate = norm_hits / denom
        entry = {
            "eval_path": str(eval_path),
            "total_rows": total_rows,
            "usable_text_rows": usable,
            "exact_overlap_count": exact_hits,
            "exact_overlap_rate": exact_rate,
            "normalized_overlap_count": norm_hits,
            "normalized_overlap_rate": norm_rate,
        }
        evaluations.append(entry)
        if exact_rate > max_overlap or norm_rate > max_overlap:
            blockers.append(finding(
                "train_eval_decontamination",
                f"Overlap detected for {eval_path}: exact={exact_rate:.4f}, "
                f"normalized={norm_rate:.4f} (threshold={max_overlap:.4f})",
            ))

    return {
        "ok": not blockers,
        "passed": len(blockers) == 0,
        "train_path": str(args.train),
        "train_rows": train_count,
        "train_usable_rows": train_usable,
        "max_train_eval_overlap": max_overlap,
        "evaluations": evaluations,
        "blockers": blockers,
        "advisories": advisories,
    }


def _is_empty_required_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    if isinstance(value, float) and not math.isfinite(value):
        return True
    return False


def cmd_gold_check(args: argparse.Namespace) -> dict[str, Any]:
    rows = read_rows(args.input)
    required_fields = [f.strip() for f in (args.required_fields or "").split(",") if f.strip()]
    if args.regex is not None and args.regex == "":
        raise ValueError("--regex cannot be empty")
    try:
        pattern = re.compile(args.regex) if args.regex is not None else None
    except re.error as exc:
        raise ValueError(f"Invalid gold regex: {exc}") from exc
    if args.validator_cmd is not None and not args.validator_cmd.strip():
        raise ValueError("--validator-cmd cannot be blank")
    validator_argv = shlex.split(args.validator_cmd) if args.validator_cmd else None
    if not required_fields and pattern is None and not validator_argv:
        raise ValueError("Provide --required-fields, --regex, or --validator-cmd")
    number_in_range(args.min_ceiling, "min_ceiling", maximum=1)
    if number_in_range(args.timeout, "timeout") == 0:
        raise ValueError("timeout must be positive")

    valid_rows = total_rows = 0
    failed_indices: list[int] = []
    validator_errors: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        total_rows += 1
        ok = True
        for field in required_fields:
            if _is_empty_required_value(_field(row, field)):
                ok = False
                break
        if ok and pattern is not None:
            text = extract_text(row, args.text_field)
            if text is None or pattern.search(text) is None:
                ok = False
        if ok and validator_argv is not None:
            try:
                proc = subprocess.run(
                    validator_argv, input=json.dumps(row, default=str), capture_output=True,
                    text=True, errors="replace", timeout=args.timeout, check=False,
                )
            except FileNotFoundError as exc:
                raise ValueError(f"Gold validator executable not found: {validator_argv[0]!r}") from exc
            except subprocess.TimeoutExpired as exc:
                raise ValueError(f"Gold validator timed out on row {idx + 1}") from exc
            if proc.returncode < 0:
                raise ValueError(f"Gold validator terminated by signal {-proc.returncode} on row {idx + 1}")
            stderr_text = (proc.stderr or "").strip()
            if proc.returncode in (126, 127) or (proc.returncode == 2 and stderr_text):
                raise ValueError(
                    f"Gold validator crashed (rc={proc.returncode}) on row {idx + 1}: {stderr_text[:300]}"
                )
            if proc.returncode != 0:
                ok = False
                if stderr_text and len(validator_errors) < 5:
                    validator_errors.append({"row": idx, "returncode": proc.returncode, "stderr": stderr_text[:300]})
        if ok:
            valid_rows += 1
        elif len(failed_indices) < 20:
            failed_indices.append(idx)

    ceiling = valid_rows / total_rows if total_rows else 0.0
    blockers: list[dict[str, Any]] = []
    if total_rows == 0:
        blockers.append(finding("gold_non_empty", "Gold dataset has 0 rows."))
    elif ceiling < args.min_ceiling:
        blockers.append(finding(
            "gold_contract_ceiling",
            f"Gold ceiling {ceiling:.4f} < min_ceiling {args.min_ceiling:.4f}",
        ))

    return {
        "ok": not blockers,
        "passed": len(blockers) == 0,
        "input": str(args.input),
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "ceiling": ceiling,
        "min_ceiling": args.min_ceiling,
        "failed_indices": failed_indices,
        "validator_errors": validator_errors,
        "blockers": blockers,
    }


MISSING = object()


def _coerce_cli_value(raw: str) -> Any:
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in {"none", "null"}:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _parse_cmd_argv(argv, keys):
    options = {}
    names = {key.replace("_", "-"): key for key in keys}
    if len(names) != len(set(keys)):
        raise ValueError("Eval parity keys collide after command-line flag normalization")
    index = 0
    while index < len(argv):
        token = argv[index]
        index += 1
        if token == "--":
            # Support cluster launchers (`ray job submit -- python eval.py --temp 0.6`):
            # continue scanning if there are option flags after `--`.
            if any(str(tok).startswith("--") for tok in argv[index:]):
                continue
            break
        if token.startswith("--"):
            flag, equal, raw = token[2:].partition("=")
            norm_flag = flag.replace("_", "-")
            key = names.get(norm_flag)
            if key is None:
                # Consume the value argument of an unknown `--flag <val>` so its value
                # cannot spoof a standalone `key=value` assignment!
                if not equal and index < len(argv) and not argv[index].startswith("-"):
                    index += 1
                continue
            if key in options:
                raise ValueError(f"Repeated eval argument for {key!r}")
            if equal:
                options[key] = _coerce_cli_value(raw)
            else:
                vals = []
                while index < len(argv) and not argv[index].startswith("--") and argv[index] != "--":
                    vals.append(_coerce_cli_value(argv[index]))
                    index += 1
                if not vals:
                    options[key] = True
                elif len(vals) == 1:
                    options[key] = vals[0]
                else:
                    options[key] = vals
        elif "=" in token and not token.startswith("-"):
            # Standalone Hydra-style override `foo.bar=val` or `key=val`
            flag, _, raw = token.partition("=")
            leaf = flag.lstrip("+~").split(".")[-1].replace("_", "-")
            key = names.get(leaf)
            if key is None:
                continue
            if key in options:
                raise ValueError(f"Repeated eval argument for {key!r}")
            options[key] = _coerce_cli_value(raw)
    return options


def _values_equal(expected, actual):
    if finite_number(expected) and finite_number(actual):
        return expected == actual
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, list):
        return len(expected) == len(actual) and all(map(_values_equal, expected, actual))
    if isinstance(expected, dict):
        return expected.keys() == actual.keys() and all(
            _values_equal(expected[key], actual[key]) for key in expected
        )
    return expected == actual and not isinstance(expected, float)


def cmd_eval_parity(args):
    spec = load_config(args.spec)
    expected = section(spec, "parameters") if "parameters" in spec else spec
    all_spec_keys = [key for key in expected if key != "parity_keys" and not isinstance(expected[key], dict)]
    keys = [key.strip() for key in (args.keys or "").split(",") if key.strip()]
    if not keys:
        keys = spec.get("parity_keys", all_spec_keys)
    if not isinstance(keys, list) or not keys or not all(isinstance(key, str) and key.strip() for key in keys):
        raise ValueError("Specify eval parity keys via --keys, parity_keys, or the spec parameters")
    if args.effective:
        effective = load_config(args.effective)
    else:
        effective = json.loads(args.cmd_json)
        if isinstance(effective, list) and all(isinstance(item, str) for item in effective):
            effective = _parse_cmd_argv(effective, keys)
        elif not isinstance(effective, dict):
            raise ValueError("--cmd-json must contain a config object or a command argument list")
    actual = section(effective, "parameters") if "parameters" in effective else effective
    mismatches = []
    for key in keys:
        wanted, observed = _field(expected, key, MISSING), _field(actual, key, MISSING)
        if wanted is MISSING or observed is MISSING or not _values_equal(wanted, observed):
            mismatches.append({"key": key, "expected": None if wanted is MISSING else wanted,
                               "actual": None if observed is MISSING else observed,
                               "spec_missing": wanted is MISSING, "effective_missing": observed is MISSING})
    blockers = [finding("eval_parity", f"Eval parity failed for {item['key']!r}", **item)
                for item in mismatches]
    advisories = []
    unchecked = sorted(set(all_spec_keys) - set(keys))
    if args.keys and unchecked:
        advisories.append(finding("unchecked_spec_keys",
                                  f"Spec keys omitted from --keys: {', '.join(unchecked)}",
                                  keys=unchecked))
    return {"ok": not blockers, "passed": not blockers, "spec": args.spec,
            "checked_keys": keys, "mismatches": mismatches,
            "blockers": blockers, "advisories": advisories}


def build_parser() -> argparse.ArgumentParser:
    parser = ArgumentParser(description="Dataset quality, decontamination, gold contract, and eval parity auditor.")
    add_json(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    p_prof = sub.add_parser("profile", help="Profile dataset counts, nulls, duplicates, and lengths.")
    p_prof.add_argument("--input", required=True)
    p_prof.add_argument("--text-field", default="prompt")
    p_prof.add_argument("--domain-field", default=None)
    p_prof.add_argument("--max-chars", type=int, default=None)
    p_prof.add_argument("--max-tokens-est", type=int, default=None)
    p_prof.add_argument("--card", default=None)
    p_prof.add_argument("--profile", action="append", default=[])
    add_json(p_prof)

    p_ov = sub.add_parser("overlap", help="Check train-vs-eval exact and normalized decontamination.")
    p_ov.add_argument("--train", required=True)
    p_ov.add_argument("--eval", action="extend", nargs="+", required=True)
    p_ov.add_argument("--text-field", default="prompt")
    p_ov.add_argument("--train-text-field")
    p_ov.add_argument("--eval-text-field")
    p_ov.add_argument("--max-train-eval-overlap", type=float)
    p_ov.add_argument("--card", default=None)
    p_ov.add_argument("--mode", choices=("lite", "standard", "strict"), default=None)
    p_ov.add_argument("--profile", action="append", default=[])
    add_json(p_ov)

    p_gold = sub.add_parser("gold-check", help="Audit gold labels for self-consistency ceiling.")
    p_gold.add_argument("--input", required=True)
    p_gold.add_argument("--text-field", default="prompt")
    p_gold.add_argument("--required-fields", default=None)
    p_gold.add_argument("--regex", default=None)
    p_gold.add_argument("--validator-cmd", default=None)
    p_gold.add_argument("--min-ceiling", type=float, default=1.0)
    p_gold.add_argument("--timeout", type=float, default=10.0)
    add_json(p_gold)

    p_par = sub.add_parser("eval-parity", help="Verify effective eval parameters match read-only spec.")
    p_par.add_argument("--spec", required=True)
    effective = p_par.add_mutually_exclusive_group(required=True)
    effective.add_argument("--effective")
    effective.add_argument("--cmd-json")
    p_par.add_argument("--keys", default=None)
    add_json(p_par)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dispatch = {
        "profile": cmd_profile,
        "overlap": cmd_overlap,
        "gold-check": cmd_gold_check,
        "eval-parity": cmd_eval_parity,
    }
    return run_cli(args, dispatch[args.command])


if __name__ == "__main__":
    raise SystemExit(main())
