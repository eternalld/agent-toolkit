#!/usr/bin/env python3
"""Parse per-step metrics and evaluate declarative monitoring rules."""

import ast
import json
import operator
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_loader import (ArgumentParser, add_json, finding, finite_number,  # noqa: E402
                           load_layered_config, number_in_range, run_cli, section)

FORMATS = ("regex", "jsonl")
NUMBER = r"[+-]?(?:inf(?:inity)?|nan|(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)"
# Metric keys must begin with a letter or underscore (excludes wall-clock timestamps like 12:34:56).
METRIC_NAME = r"[A-Za-z_][\w./-]*"
# Trailing lookahead excludes `-` so `tag=inf-loop` / `mode=nan-test` / `date=2026-12-22` never false-match!
PAIR = re.compile(rf"(?<![\w./=-])(?P<key>{METRIC_NAME})\s*[:=]\s*(?P<value>{NUMBER})(?![\w./-])",
                  re.IGNORECASE)
COMPARISONS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
               ">": operator.gt, ">=": operator.ge}
ASSERTION = re.compile(rf"\s*({METRIC_NAME})\s*(==|!=|<=|>=|<|>)\s*({NUMBER})\s*",
                       re.IGNORECASE)
FATAL_LOG_RE = re.compile(
    r"(CUDA out of memory|torch\.OutOfMemoryError|OutOfMemoryError|Traceback \(most recent call last\)|RuntimeError:\s*CUDA)",
    re.IGNORECASE,
)


def _numeric(value):
    if type(value) in (int, float):
        return value
    if isinstance(value, str) and re.fullmatch(NUMBER, value.strip(), re.IGNORECASE):
        return float(value)
    return None


def _flatten_metrics(row, prefix=""):
    for key, value in row.items():
        name = f"{prefix}/{key}" if prefix else str(key)
        if isinstance(value, dict):
            yield from _flatten_metrics(value, name)
        elif isinstance(value, list):
            for idx, item in enumerate(value):
                item_name = f"{name}[{idx}]"
                if isinstance(item, dict):
                    yield from _flatten_metrics(item, item_name)
                else:
                    numeric = _numeric(item)
                    if numeric is not None:
                        yield item_name, numeric
        else:
            numeric = _numeric(value)
            if numeric is not None:
                yield name, numeric


def _parse_python_dict_line(line: str):
    """Support ms-swift / trl / HF Trainer dict-formatted stdout lines like `{'step': 1, 'loss': 0.45}`."""
    start = line.find("{")
    end = line.rfind("}")
    if start < 0 or end <= start:
        return None
    snippet = line[start:end + 1]
    try:
        parsed = ast.literal_eval(snippet)
    except (SyntaxError, ValueError):
        return None
    if isinstance(parsed, dict):
        return dict(_flatten_metrics(parsed))
    return None


def _transforms(config):
    transforms = section(config, "metric_transforms")
    resolved = {}
    for metric, spec in transforms.items():
        if not isinstance(spec, dict):
            raise ValueError(f"Transform for {metric!r} must be a mapping")
        alias = spec.get("alias", metric)
        scale = spec.get("scale", 1)
        if not isinstance(alias, str) or not alias.strip() or not finite_number(scale):
            raise ValueError(f"Transform for {metric!r} requires a metric alias and finite scale")
        resolved[metric] = alias, scale
    aliases = [alias for alias, _ in resolved.values()]
    if len(set(aliases)) != len(aliases):
        raise ValueError("Metric transform aliases must be unique")
    return resolved


def monitoring_config(config):
    return {**config, **section(config, "monitoring")}


def parse_metrics(path, log_format="regex", *, step_key="step", metric_transforms=None):
    """Return (steps, non_finite, fatal_errors) for step-bearing lines and fatal markers."""
    if log_format not in FORMATS:
        raise ValueError(f"Unsupported log format: {log_format!r}")
    if not isinstance(step_key, str) or not step_key:
        raise ValueError("step_key must be a nonempty metric name")
    transforms = _transforms({"metric_transforms": {} if metric_transforms is None else metric_transforms})
    bare_step = re.compile(rf"(?<![\w./-]){re.escape(step_key)}\s+(\d+)(?=\s|[:,/]|$)")
    steps = []
    non_finite = []
    fatal_errors = []
    with Path(path).open(encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            if FATAL_LOG_RE.search(line) and len(fatal_errors) < 10:
                fatal_errors.append({"line": line_number, "excerpt": line.strip()[:240]})
            raw_pairs = []
            if log_format == "jsonl":
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{line_number}: {exc.msg}") from exc
                if not isinstance(row, dict):
                    raise ValueError(f"{path}:{line_number}: expected an object")
                raw_pairs = list(_flatten_metrics(row))
                metrics = dict(raw_pairs)
                if step_key in row and step_key not in metrics:
                    raise ValueError(f"{path}:{line_number}: invalid {step_key!r}")
            else:
                dict_metrics = _parse_python_dict_line(line)
                if dict_metrics is not None:
                    metrics = dict_metrics
                    raw_pairs = list(dict_metrics.items())
                else:
                    raw_pairs = [(m["key"], _numeric(m["value"])) for m in PAIR.finditer(line)]
                    metrics = dict(raw_pairs)
                if step_key not in metrics and (match := bare_step.search(line)):
                    metrics[step_key] = int(match[1])

            if step_key not in metrics:
                for metric, value in raw_pairs:
                    if not finite_number(value):
                        non_finite.append({"step": None, "metric": metric,
                                           "value": str(value), "line": line_number})
                continue
            step = metrics[step_key]
            if not finite_number(step) or step < 0 or int(step) != step:
                raise ValueError(f"{path}:{line_number}: invalid {step_key!r}")
            for metric, (alias, scale) in transforms.items():
                if metric in metrics:
                    if alias == step_key or (alias != metric and alias in metrics):
                        raise ValueError(f"{path}:{line_number}: transform would replace {alias!r}")
            transformed = {alias: metrics[metric] * scale for metric, (alias, scale)
                           in transforms.items() if metric in metrics}
            seen_non_finite = set()
            for metric, value in [*raw_pairs, *transformed.items()]:
                if not finite_number(value) and metric != step_key:
                    sig = (metric, str(value))
                    if sig not in seen_non_finite:
                        seen_non_finite.add(sig)
                        non_finite.append({"step": int(step), "metric": metric,
                                           "value": str(value), "line": line_number})
            metrics.update(transformed)
            metrics[step_key] = int(step)
            steps.append(metrics)
    return steps, non_finite, fatal_errors


def _rule(spec):
    if isinstance(spec, str):
        match = ASSERTION.fullmatch(spec)
        if not match:
            raise ValueError(f"Invalid metric assertion: {spec!r}")
        metric, op, raw_value = match.groups()
        return metric, op, float(raw_value), "blocker"
    if not isinstance(spec, dict):
        raise ValueError("Metric rules must be mappings or comparison expressions")
    return (spec.get("metric"), spec.get("op"), spec.get("value"),
            spec.get("severity", "blocker"))


def evaluate_rules(steps, rules, *, check="guardrail", require_all_steps=False):
    if not isinstance(rules, list):
        raise ValueError(f"{check} rules must be a list")
    blockers, advisories = [], []
    for spec in rules:
        metric, op, expected, severity = _rule(spec)
        if (not isinstance(metric, str) or not metric or not isinstance(op, str)
                or op not in COMPARISONS or not finite_number(expected)):
            raise ValueError(f"Invalid metric rule: {spec!r}")
        if not isinstance(severity, str) or severity.lower() not in ("blocker", "advisory", "warn"):
            raise ValueError(f"Invalid severity for metric {metric!r}: {severity!r}")
        values = [row[metric] for row in steps if metric in row]
        missing_steps = len(steps) - len(values)
        failures = [value for value in values
                    if not finite_number(value) or not COMPARISONS[op](value, expected)]
        failed_missing = (not values) or (require_all_steps and missing_steps > 0)
        if failed_missing or failures:
            target = blockers if severity.lower() == "blocker" else advisories
            if not values:
                message = f"Missing metric: {metric}"
            elif require_all_steps and missing_steps > 0:
                message = f"Metric {metric!r} missing on {missing_steps}/{len(steps)} step(s)"
            else:
                message = f"{metric} {op} {expected}"
            target.append(finding(check, message, metric=metric, samples=len(values),
                                  missing_steps=missing_steps,
                                  failure_count=len(failures), first_failure=failures[0] if failures else None))
    return blockers, advisories


def analyze_log(path, log_format=None, config=None, *, last_step_age_min=None, gpu_power_w=None):
    config = {} if config is None else config
    thresholds = {**config, **section(config, "thresholds")}
    monitoring = monitoring_config(config)
    step_key = monitoring.get("step_key", "step")
    steps, non_finite, fatal_errors = parse_metrics(
        path, log_format or monitoring.get("log_format", "regex"),
        step_key=step_key, metric_transforms=monitoring.get("metric_transforms"),
    )
    blockers, advisories = evaluate_rules(steps, monitoring.get("guardrails", []))
    if not steps:
        blockers.append(finding("no_steps", "No step metrics found"))
    if non_finite:
        blockers.append(finding("non_finite_metrics", "NaN or Inf in step metrics", count=len(non_finite)))
    if fatal_errors:
        blockers.append(finding("fatal_log_error", "Fatal OOM or traceback detected in log",
                                errors=fatal_errors))

    # Check step monotonicity (catch step regressions / unexpected restarts).
    prev_step = None
    for row in steps:
        cur = row[step_key]
        if prev_step is not None and cur < prev_step:
            blockers.append(finding("step_regression",
                                    f"Step decreased from {prev_step} to {cur}",
                                    previous_step=prev_step, current_step=cur))
            break
        prev_step = cur

    # Allow standalone --last-step-age-min; also flag suspected high-power NCCL deadlock when power is provided.
    if gpu_power_w is not None and last_step_age_min is None:
        raise ValueError("Provide --last-step-age-min together with --gpu-power-w for the stall check")
    if last_step_age_min is not None:
        age = number_in_range(last_step_age_min, "last_step_age_min")
        age_limit = number_in_range(thresholds.get("max_step_stall_minutes", 20),
                                    "max_step_stall_minutes")
        if age >= age_limit:
            if gpu_power_w is None:
                blockers.append(finding("step_stall", "Step age exceeds limit (no step progress)",
                                        last_step_age_min=age))
            else:
                power = number_in_range(gpu_power_w, "gpu_power_w")
                power_limit = number_in_range(thresholds.get("power_stall_watts", 80), "power_stall_watts")
                if power <= power_limit:
                    blockers.append(finding("step_stall", "Step age exceeds the limit while GPU power is low",
                                            last_step_age_min=age, gpu_power_w=power))
                else:
                    blockers.append(finding("step_stall_high_power",
                                            "Step age exceeds the limit despite high GPU power (suspected NCCL/sync hang)",
                                            last_step_age_min=age, gpu_power_w=power))
    elif gpu_power_w is not None:
        number_in_range(gpu_power_w, "gpu_power_w")

    ok = not blockers
    return {
        "ok": ok,
        "passed": ok,
        "steps": steps,
        "step_key": step_key,
        "completed_steps": len({row[step_key] for row in steps}),
        "last_step": max((row[step_key] for row in steps), default=None),
        "non_finite": non_finite,
        "fatal_errors": fatal_errors,
        "blockers": blockers,
        "advisories": advisories,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--log", required=True)
    parser.add_argument("--format", choices=FORMATS)
    parser.add_argument("--card")
    parser.add_argument("--profile", action="append", default=[])
    parser.add_argument("--last-step-age-min", type=float)
    parser.add_argument("--gpu-power-w", type=float)
    add_json(parser)
    return run_cli(parser.parse_args(), lambda a: analyze_log(
        a.log, a.format, load_layered_config(a.card, a.profile) if (a.card or a.profile) else None,
        last_step_age_min=a.last_step_age_min, gpu_power_w=a.gpu_power_w,
    ))


if __name__ == "__main__":
    raise SystemExit(main())
