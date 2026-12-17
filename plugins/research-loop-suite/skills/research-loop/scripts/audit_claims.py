#!/usr/bin/env python3
"""Audit .research/CLAIM_LEDGER.json against raw experiment logs on disk."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def resolve_evidence_path(root: Path, raw_path: str) -> Path:
    p = Path(raw_path.strip())
    if p.is_absolute():
        return p
    return (root / p).resolve()


def find_pattern_in_file(file_path: Path, pattern: str, use_regex: bool) -> int | None:
    text = file_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    if use_regex:
        compiled = re.compile(pattern)
        for idx, line in enumerate(lines, start=1):
            if compiled.search(line):
                return idx
        # Also allow multiline regex match if pattern spans lines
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
    ledger_path = Path(ledger_rel)
    if not ledger_path.is_absolute():
        ledger_path = (root / ledger_path).resolve()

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
            claim_errors.append("Claim entry must be a JSON object.")
            results.append({"id": claim_id, "passed": False, "errors": claim_errors, "matches": []})
            continue

        claim_id = str(item.get("id") or f"#{idx}").strip()
        claim_text = str(item.get("claim") or "").strip()
        evidence_files = item.get("evidence_files")
        expected_patterns = item.get("expected_patterns")
        use_regex = bool(item.get("regex", False))

        if not claim_text or "TODO:" in claim_text or "TODO_" in claim_text:
            claim_errors.append("Missing or unresolved TODO in 'claim' text.")

        if not isinstance(evidence_files, list) or not evidence_files:
            claim_errors.append("'evidence_files' must be a non-empty list of file paths.")
            evidence_files = []

        if not isinstance(expected_patterns, list) or not expected_patterns:
            claim_errors.append("'expected_patterns' must be a non-empty list of strings/regexes.")
            expected_patterns = []

        existing_files: list[tuple[str, Path]] = []
        for raw_f in evidence_files:
            raw_s = str(raw_f or "").strip()
            if not raw_s or "TODO:" in raw_s or "TODO_" in raw_s:
                claim_errors.append(f"Unresolved TODO in evidence_files entry: '{raw_s}'")
                continue
            resolved = resolve_evidence_path(root, raw_s)
            if not resolved.is_file():
                claim_errors.append(f"Evidence file not found on disk: '{raw_s}' -> {resolved}")
            else:
                existing_files.append((raw_s, resolved))

        for raw_pat in expected_patterns:
            pat = str(raw_pat or "")
            if not pat.strip() or "TODO:" in pat or "TODO_" in pat:
                claim_errors.append(f"Unresolved TODO in expected_patterns entry: '{pat}'")
                continue
            matched_location = None
            for raw_s, fpath in existing_files:
                try:
                    line_no = find_pattern_in_file(fpath, pat, use_regex)
                except re.error as exc:
                    claim_errors.append(f"Invalid regex '{pat}': {exc}")
                    line_no = None
                    break
                if line_no is not None:
                    matched_location = {"pattern": pat, "file": raw_s, "line": line_no}
                    break
            if matched_location:
                matches.append(matched_location)
            elif existing_files:
                claim_errors.append(f"Pattern not found in any evidence file: {pat!r}")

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
