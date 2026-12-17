#!/usr/bin/env python3
"""Audit .research/CLAIM_LEDGER.json against raw experiment logs on disk."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TODO_RE = re.compile(r"\bTODO(?:_[A-Z0-9_]+)?\b")


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def resolve_evidence_path(root: Path, raw_path: str) -> Path:
    p = Path(raw_path.strip())
    if p.is_absolute():
        return p.resolve()
    return (root / p).resolve()


def find_pattern_in_file(file_path: Path, pattern: str, use_regex: bool) -> int | None:
    text = file_path.read_text(encoding="utf-8", errors="replace")
    if not text:
        return None
    lines = text.splitlines()
    if use_regex:
        compiled = re.compile(pattern)
        if compiled.search("") is not None:
            raise ValueError(f"Regex pattern {pattern!r} matches empty string; use a specific metric/log pattern.")
        for idx, line in enumerate(lines, start=1):
            if compiled.search(line):
                return idx
        m = compiled.search(text)
        if m:
            return text[: m.start()].count("\n") + 1
        return None
    for idx, line in enumerate(lines, start=1):
        if pattern in line:
            return idx
    if pattern in text:
        pos = text.find(pattern)
        return text[:pos].count("\n") + 1
    return None


def audit_claims(root: Path, ledger_rel: str = ".research/CLAIM_LEDGER.json") -> dict:
    root = root.resolve()
    research_dir = (root / ".research").resolve()
    ledger_path = Path(ledger_rel)
    if not ledger_path.is_absolute():
        ledger_path = (root / ledger_path).resolve()
    else:
        ledger_path = ledger_path.resolve()

    errors: list[str] = []
    results: list[dict] = []

    if not ledger_path.is_file():
        return {
            "passed": False,
            "ledger_path": str(ledger_path),
            "total_claims": 0,
            "passed_claims": 0,
            "errors": [f"Claim ledger not found: {ledger_path}"],
            "results": [],
        }

    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {
            "passed": False,
            "ledger_path": str(ledger_path),
            "total_claims": 0,
            "passed_claims": 0,
            "errors": [f"Invalid JSON in {ledger_path}: {exc}"],
            "results": [],
        }

    if not isinstance(data, dict):
        return {
            "passed": False,
            "ledger_path": str(ledger_path),
            "total_claims": 0,
            "passed_claims": 0,
            "errors": ["CLAIM_LEDGER.json root must be a JSON object."],
            "results": [],
        }

    claims = data.get("claims")
    if not isinstance(claims, list) or not claims:
        return {
            "passed": False,
            "ledger_path": str(ledger_path),
            "total_claims": 0,
            "passed_claims": 0,
            "errors": ["CLAIM_LEDGER.json must contain a non-empty 'claims' list."],
            "results": [],
        }

    passed_claims = 0
    for idx, item in enumerate(claims, start=1):
        claim_errors: list[str] = []
        matches: list[dict] = []
        if not isinstance(item, dict):
            claim_id = f"#{idx}"
            msg = "Claim entry must be a JSON object."
            claim_errors.append(msg)
            errors.append(f"[{claim_id}] {msg}")
            results.append({"id": claim_id, "passed": False, "errors": claim_errors, "matches": []})
            continue

        claim_id = str(item.get("id") or f"#{idx}").strip()
        claim_text = str(item.get("claim") or "").strip()
        run_id = str(item.get("run_id") or "").strip()
        evidence_files = item.get("evidence_files")
        expected_patterns = item.get("expected_patterns")
        raw_regex = item.get("regex", False)

        if not isinstance(raw_regex, bool):
            claim_errors.append(f"'regex' must be a boolean (got {type(raw_regex).__name__}).")
            use_regex = False
        else:
            use_regex = raw_regex

        if not claim_text or TODO_RE.search(claim_text):
            claim_errors.append("Missing or unresolved TODO in 'claim' text.")

        if run_id and TODO_RE.search(run_id):
            claim_errors.append(f"Unresolved TODO in 'run_id': '{run_id}'")

        if not isinstance(evidence_files, list) or not evidence_files:
            claim_errors.append("'evidence_files' must be a non-empty list of file paths.")
            evidence_files = []

        if not isinstance(expected_patterns, list) or not expected_patterns:
            claim_errors.append("'expected_patterns' must be a non-empty list of strings/regexes.")
            expected_patterns = []

        existing_files: list[tuple[str, Path]] = []
        for raw_f in evidence_files:
            if not isinstance(raw_f, str) or not raw_f.strip() or TODO_RE.search(raw_f):
                claim_errors.append(f"Invalid or unresolved TODO in evidence_files entry: {raw_f!r}")
                continue
            raw_s = raw_f.strip()
            resolved = resolve_evidence_path(root, raw_s)
            if not is_within(resolved, root):
                claim_errors.append(f"Evidence file must reside inside project root: '{raw_s}'")
                continue
            if resolved == ledger_path or is_within(resolved, research_dir):
                claim_errors.append(
                    f"Evidence file cannot reference .research/ or CLAIM_LEDGER.json itself: '{raw_s}'"
                )
                continue
            if not resolved.is_file():
                claim_errors.append(f"Evidence file not found on disk: '{raw_s}' -> {resolved}")
            else:
                existing_files.append((raw_s, resolved))

        for raw_pat in expected_patterns:
            if not isinstance(raw_pat, str) or not raw_pat.strip() or TODO_RE.search(raw_pat):
                claim_errors.append(f"Invalid or unresolved TODO in expected_patterns entry: {raw_pat!r}")
                continue
            matched_location = None
            had_pattern_error = False
            for raw_s, fpath in existing_files:
                try:
                    line_no = find_pattern_in_file(fpath, raw_pat, use_regex)
                except (re.error, ValueError) as exc:
                    claim_errors.append(f"Invalid pattern {raw_pat!r}: {exc}")
                    had_pattern_error = True
                    break
                if line_no is not None:
                    matched_location = {"pattern": raw_pat, "file": raw_s, "line": line_no}
                    break
            if matched_location:
                matches.append(matched_location)
            elif existing_files and not had_pattern_error:
                claim_errors.append(f"Pattern not found in any evidence file: {raw_pat!r}")

        claim_ok = len(claim_errors) == 0
        if claim_ok:
            passed_claims += 1
        else:
            errors.extend([f"[{claim_id}] {e}" for e in claim_errors])

        results.append(
            {
                "id": claim_id,
                "claim": claim_text,
                "passed": claim_ok,
                "matches": matches,
                "errors": claim_errors,
            }
        )

    return {
        "passed": passed_claims == len(claims) and len(claims) > 0,
        "ledger_path": str(ledger_path),
        "total_claims": len(claims),
        "passed_claims": passed_claims,
        "errors": errors,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify CLAIM_LEDGER.json against raw logs on disk.")
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument("--ledger", default=".research/CLAIM_LEDGER.json", help="Path to claim ledger JSON")
    parser.add_argument("--json", action="store_true", help="Output audit report as JSON")
    args = parser.parse_args(argv)

    report = audit_claims(Path(args.root), args.ledger)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if report["passed"] else "FAIL"
        print(f"[audit_claims] {status} ({report['passed_claims']}/{report['total_claims']} claims verified)")
        for item in report["results"]:
            mark = "OK" if item["passed"] else "FAIL"
            print(f"  - [{mark}] {item['id']}: {item.get('claim', '')}")
            for m in item.get("matches", []):
                print(f"      matched {m['pattern']!r} in {m['file']}:{m['line']}")
            for e in item.get("errors", []):
                print(f"      ERROR: {e}")
        if not report["results"]:
            for e in report["errors"]:
                print(f"  ERROR: {e}")

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
