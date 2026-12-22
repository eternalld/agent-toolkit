#!/usr/bin/env python3
"""Deterministic stage gate checker and state transition manager for research-loop."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from audit_claims import audit_claims
from init_research import STAGE_NAMES

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
TODO_RE = re.compile(r"\bTODO(?:_[A-Z0-9_]+)?\b")
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
CYCLE_ARCHIVE_FILES = [
    "PROBLEM_SPEC.md",
    "BENCHMARK_SPEC.md",
    "ENV_SPEC.md",
    "PILOT_REPORT.md",
    "EXPERIMENT_LEDGER.md",
    "CRITIQUE_LOG.md",
    "CLAIM_LEDGER.json",
    "PAPER_STATUS.md",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def strip_comments(text: str) -> str:
    # Preserve line count so line numbers reported in find_todos stay accurate
    return HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def find_todos(text: str) -> list[str]:
    clean = strip_comments(text)
    hits: list[str] = []
    for idx, line in enumerate(clean.splitlines(), start=1):
        if TODO_RE.search(line):
            hits.append(f"line {idx}: {line.strip()[:100]}")
    return hits


def substantive_text(text: str) -> str:
    """Strip markdown headings, rules, and empty bullet labels to detect blank boilerplate."""
    kept: list[str] = []
    for raw in strip_comments(text).splitlines():
        ln = raw.strip()
        if not ln or ln.startswith("#") or ln.startswith(">") or set(ln) <= {"-", "*", "_"}:
            continue
        # Remove leading list markers and bold labels with empty values (e.g. "- **Main Metric**:")
        stripped = re.sub(r"^(?:[-*+]|\d+\.)\s*", "", ln)
        if re.fullmatch(r"\*\*[^*]+\*\*\s*:?", stripped):
            continue
        kept.append(stripped)
    return "\n".join(kept).strip()


def extract_section(text: str, heading: str) -> str:
    clean = strip_comments(text)
    pattern = re.compile(
        rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s+|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    m = pattern.search(clean)
    return substantive_text(m.group(1)) if m else ""


def resolve_path(root: Path, raw: str) -> Path:
    cleaned = raw.strip().strip("`\"'<>")
    p = Path(cleaned)
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def load_state(root: Path) -> dict:
    state_path = root / ".research" / "STATE.json"
    if not state_path.is_file():
        raise FileNotFoundError(
            f"Missing {state_path}. Run init_research.py --root {root} first."
        )
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Corrupt JSON in {state_path}: {exc}") from exc
    if not isinstance(data, dict) or "stage" not in data:
        raise ValueError(f"Invalid STATE.json structure in {state_path}")
    return data


def save_state(root: Path, state: dict) -> None:
    state_path = root / ".research" / "STATE.json"
    state["updated_at"] = utc_now()
    state["stage_name"] = STAGE_NAMES.get(int(state["stage"]), f"Stage {state['stage']}")
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_markdown_tables(text: str) -> list[tuple[list[str], list[dict[str, str]]]]:
    """Parse each contiguous markdown table independently."""
    tables: list[tuple[list[str], list[dict[str, str]]]] = []
    cur_headers: list[str] = []
    cur_rows: list[dict[str, str]] = []

    def flush() -> None:
        nonlocal cur_headers, cur_rows
        if cur_headers:
            tables.append((cur_headers, cur_rows))
        cur_headers = []
        cur_rows = []

    for raw_line in strip_comments(text).splitlines():
        line = raw_line.strip()
        if not (line.startswith("|") and line.endswith("|")):
            flush()
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cur_headers:
            cur_headers = cells
            continue
        if all(set(c) <= {"-", ":", " "} for c in cells):
            continue
        if len(cells) < len(cur_headers):
            cells.extend([""] * (len(cur_headers) - len(cells)))
        cur_rows.append({cur_headers[i]: cells[i] for i in range(len(cur_headers))})
    flush()
    return tables


def parse_ledger_rows(text: str, required_columns: set[str] | None = None) -> list[dict[str, str]]:
    tables = parse_markdown_tables(text)
    if required_columns:
        for headers, rows in tables:
            if required_columns.issubset(set(headers)):
                return rows
        return []
    return tables[0][1] if tables else []


def compute_readonly_digests(root: Path, readonly_paths: list[str]) -> dict[str, str]:
    """Snapshot SHA-256 digests of all regular files under readonly_paths (including gitignored dirs)."""
    digests: dict[str, str] = {}
    for rel in readonly_paths:
        target = (root / rel).resolve()
        if not is_within(target, root) or not target.exists():
            continue
        if target.is_file() and not target.is_symlink():
            rel_key = target.relative_to(root).as_posix()
            digests[rel_key] = _sha256_file(target)
        elif target.is_dir():
            for dirpath, dirnames, filenames in os.walk(target, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if d not in {".git", "__pycache__"})
                for fname in sorted(filenames):
                    fpath = Path(dirpath) / fname
                    if fpath.is_symlink() or not fpath.is_file():
                        continue
                    rel_key = fpath.resolve().relative_to(root).as_posix()
                    digests[rel_key] = _sha256_file(fpath)
    return digests


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_inside_git_repo(root: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        return proc.returncode == 0 and proc.stdout.strip() == "true"
    except Exception:
        return False


def check_external_sha256_manifests(root: Path, readonly_paths: list[str]) -> list[str]:
    """Verify data.sha256 manifests inside read-only paths (guards external/shared-disk datasets).

    Format per line: `<64-hex-sha256>  <path>` (comments starting with `#` and blank lines ignored).
    - Relative paths are resolved relative to the manifest's parent dir (or repo root) and MUST exist.
    - Absolute external paths (e.g. GPU server shared disk) are verified whenever present on the
      current machine; if absent on a lightweight laptop/Mac, they are skipped without error.
    """
    errors: list[str] = []
    for rel in readonly_paths:
        target = (root / rel).resolve()
        if not is_within(target, root) or not target.is_dir():
            continue
        for manifest in sorted(target.rglob("data.sha256")):
            if manifest.is_symlink() or not manifest.is_file():
                continue
            rel_manifest = manifest.relative_to(root).as_posix()
            for lineno, raw in enumerate(manifest.read_text(encoding="utf-8").splitlines(), start=1):
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                m = SHA256_LINE_RE.match(line)
                if not m:
                    errors.append(f"Invalid sha256 entry in {rel_manifest}:{lineno}: '{line[:80]}'")
                    continue
                expected_hash = m.group(1).lower()
                raw_target = m.group(2).strip()
                p = Path(raw_target)
                if p.is_absolute():
                    if not p.is_file():
                        continue  # External shared-disk asset not mounted on this machine (e.g. laptop)
                    resolved = p
                else:
                    cand_local = (manifest.parent / p).resolve()
                    cand_root = (root / p).resolve()
                    resolved = cand_local if cand_local.is_file() else cand_root
                    if not resolved.is_file():
                        errors.append(f"Missing manifest target in {rel_manifest}:{lineno}: '{raw_target}'")
                        continue
                actual_hash = _sha256_file(resolved)
                if actual_hash != expected_hash:
                    errors.append(
                        f"External data SHA-256 mismatch in {rel_manifest}:{lineno} ({raw_target}): "
                        f"expected {expected_hash[:12]}..., got {actual_hash[:12]}..."
                    )
    return errors


def check_benchmark_spec_tomls(root: Path) -> list[str]:
    """Validate any eval/benchmarks/*/spec.toml files (syntax + no unresolved TODOs)."""
    errors: list[str] = []
    bench_root = (root / "eval" / "benchmarks").resolve()
    if not bench_root.is_dir():
        return errors
    for spec in sorted(bench_root.glob("*/spec.toml")):
        if spec.is_symlink() or not spec.is_file():
            continue
        rel = spec.relative_to(root).as_posix()
        text = spec.read_text(encoding="utf-8")
        todos = find_todos(text)
        if todos:
            errors.append(f"{rel} has unresolved TODO markers ({todos[0]})")
        try:
            parsed = tomllib.loads(text)
            if not isinstance(parsed, dict) or not parsed:
                errors.append(f"{rel} must parse to a non-empty TOML table.")
        except Exception as exc:
            errors.append(f"Invalid TOML syntax in {rel}: {exc}")
    return errors


def check_readonly_paths(root: Path, state: dict) -> list[str]:
    readonly_paths = list(state.get("readonly_paths", []))
    if not readonly_paths:
        return []
    errors: list[str] = []

    # 1. Git working tree check (pass paths even if deleted on disk to catch `rm -rf eval/`)
    if is_inside_git_repo(root):
        try:
            proc = subprocess.run(
                ["git", "-C", str(root), "status", "--porcelain", "--", *readonly_paths],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            if proc.returncode == 0:
                for ln in proc.stdout.splitlines():
                    if ln.strip():
                        errors.append(f"Read-only path modified/deleted in git working tree: {ln.strip()}")
        except Exception:
            pass

    # 2. SHA-256 digest check against Stage 1 lock snapshot (catches committed edits & gitignored data/raw/)
    baseline = state.get("readonly_digests")
    if isinstance(baseline, dict) and baseline:
        current = compute_readonly_digests(root, readonly_paths)
        for rel_file, expected_hash in sorted(baseline.items()):
            cur_hash = current.get(rel_file)
            if cur_hash is None:
                errors.append(f"Read-only file deleted since Stage 1 lock: {rel_file}")
            elif cur_hash != expected_hash:
                errors.append(f"Read-only file tampered since Stage 1 lock (SHA-256 mismatch): {rel_file}")
        for rel_file in sorted(set(current) - set(baseline)):
            errors.append(f"Unexpected new file added inside read-only path since Stage 1 lock: {rel_file}")

    # 3. Verify external/shared-disk data.sha256 manifests under read-only paths
    errors.extend(check_external_sha256_manifests(root, readonly_paths))

    return errors


def check_stage_0(root: Path, _state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    path = root / ".research" / "PROBLEM_SPEC.md"
    if not path.is_file():
        return False, ["Missing .research/PROBLEM_SPEC.md"], notes
    text = path.read_text(encoding="utf-8")
    todos = find_todos(text)
    if todos:
        errors.append(f"PROBLEM_SPEC.md still has unresolved TODO markers ({todos[0]})")

    required_sections = [
        "Research Question",
        "Falsifiable Hypotheses",
        "Novelty & Literature Gap",
        "Primary Metrics",
        "No-Go / Failure Criteria",
        "Compute & Data Budget",
    ]
    for sec in required_sections:
        body = extract_section(text, sec)
        if len(body) < 12:
            errors.append(f"PROBLEM_SPEC.md section '## {sec}' is missing or too short.")
    if not errors:
        notes.append("PROBLEM_SPEC.md complete with falsifiable hypotheses, metrics, and No-Go criteria.")
    return len(errors) == 0, errors, notes


def check_stage_1(root: Path, _state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    path = root / ".research" / "PILOT_REPORT.md"
    if not path.is_file():
        return False, ["Missing .research/PILOT_REPORT.md"], notes
    text = path.read_text(encoding="utf-8")
    clean_text = strip_comments(text)
    todos = find_todos(text)
    if todos:
        errors.append(f"PILOT_REPORT.md still has unresolved TODO markers ({todos[0]})")

    m_dec = re.search(r"^\s*[-*]?\s*\*\*Decision\*\*\s*:\s*`?([A-Za-z-]+)`?", clean_text, re.MULTILINE)
    decision = m_dec.group(1).upper() if m_dec else ""
    if decision == "NO-GO":
        errors.append(
            "Pilot Decision is NO-GO. Document why in .research/FAILED_EXPERIMENTS.md "
            "and backtrack via `gate_check.py --backtrack 0 --reason '...'`."
        )
    elif decision != "GO":
        errors.append(f"PILOT_REPORT.md must set `- **Decision**: GO` to pass Stage 1 (found: '{decision or 'MISSING'}').")

    candidate_paths: list[str] = []
    ev_block = re.search(
        r"-\s*\*\*Evidence Log Paths\*\*\s*:\s*\n((?:\s+-\s+.+\n?)+)",
        clean_text,
    )
    if ev_block:
        for ln in ev_block.group(1).splitlines():
            item = re.sub(r"^\s*-\s*", "", ln).strip()
            if item and not TODO_RE.search(item):
                candidate_paths.append(item)

    for row in parse_ledger_rows(text, {"Log Path"}):
        lp = row.get("Log Path", "").strip()
        if lp and not TODO_RE.search(lp):
            candidate_paths.append(lp)

    research_dir = (root / ".research").resolve()
    existing_logs = []
    for p in candidate_paths:
        rp = resolve_path(root, p)
        if is_within(rp, root) and not is_within(rp, research_dir) and rp.is_file():
            existing_logs.append(p)
    if not existing_logs:
        errors.append("PILOT_REPORT.md must reference at least 1 existing evidence log file inside project root.")

    diag = extract_section(text, "Signal Diagnosis & Go / No-Go Rationale")
    if len(diag) < 12:
        errors.append("PILOT_REPORT.md section '## Signal Diagnosis & Go / No-Go Rationale' is too short.")

    # Require BENCHMARK_SPEC.md & ENV_SPEC.md to exist, be non-empty, and contain no TODOs
    for spec_name in ("BENCHMARK_SPEC.md", "ENV_SPEC.md"):
        spec_path = root / ".research" / spec_name
        if not spec_path.is_file():
            errors.append(f"Missing required Stage 1 lock file: .research/{spec_name}")
            continue
        spec_text = spec_path.read_text(encoding="utf-8")
        spec_todos = find_todos(spec_text)
        if spec_todos:
            errors.append(
                f"{spec_name} must be locked (no TODO markers) before entering Stage 2 ({spec_todos[0]})"
            )
        elif len(substantive_text(spec_text)) < 24:
            errors.append(f"{spec_name} appears empty or lacks concrete specification content.")

    # Validate structured per-benchmark spec.toml & external data.sha256 manifests (when present)
    errors.extend(check_benchmark_spec_tomls(root))
    errors.extend(check_external_sha256_manifests(root, list(_state.get("readonly_paths", []))))

    if not errors:
        notes.append(
            f"Pilot verified (Decision=GO, {len(existing_logs)} evidence file(s), benchmark & env specs locked)."
        )
    return len(errors) == 0, errors, notes


def check_stage_2(root: Path, state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    path = root / ".research" / "EXPERIMENT_LEDGER.md"
    if not path.is_file():
        return False, ["Missing .research/EXPERIMENT_LEDGER.md"], notes
    text = path.read_text(encoding="utf-8")
    todos = find_todos(text)
    if todos:
        errors.append(f"EXPERIMENT_LEDGER.md still has unresolved TODO markers ({todos[0]})")

    rows = parse_ledger_rows(text, {"RunID", "Role", "LogPath"})
    if len(rows) < 2:
        errors.append("EXPERIMENT_LEDGER.md must contain at least 2 run rows (baseline + main).")

    roles: set[str] = set()
    seen_run_ids: set[str] = set()
    research_dir = (root / ".research").resolve()
    for idx, row in enumerate(rows, start=1):
        run_id = row.get("RunID", "").strip().strip("`*")
        role = row.get("Role", "").strip().strip("`*").lower()
        commit = row.get("Commit", "").strip().strip("`")
        seed = row.get("Seed", "").strip().strip("`")
        metric = row.get("PrimaryMetric", "").strip()
        log_path = row.get("LogPath", "").strip().strip("`")
        roles.add(role)
        if run_id in seen_run_ids:
            errors.append(f"Duplicate RunID in EXPERIMENT_LEDGER.md: '{run_id}'")
        elif run_id:
            seen_run_ids.add(run_id)
        for field_name, val in [
            ("RunID", run_id),
            ("Role", role),
            ("Commit", commit),
            ("Seed", seed),
            ("PrimaryMetric", metric),
            ("LogPath", log_path),
        ]:
            if not val or TODO_RE.search(val):
                errors.append(f"Row {idx} ({run_id or '?'}) has missing/TODO '{field_name}'.")
        if log_path and not TODO_RE.search(log_path):
            resolved = resolve_path(root, log_path)
            if not is_within(resolved, root) or is_within(resolved, research_dir):
                errors.append(f"Row {idx} ({run_id}) LogPath must be an experiment file inside project root: '{log_path}'")
            elif not resolved.is_file():
                errors.append(f"Row {idx} ({run_id}) LogPath does not exist on disk: '{log_path}'")

    if "baseline" not in roles:
        errors.append("EXPERIMENT_LEDGER.md must include at least one row with Role='baseline'.")
    if "main" not in roles:
        errors.append("EXPERIMENT_LEDGER.md must include at least one row with Role='main'.")

    errors.extend(check_readonly_paths(root, state))

    if not errors:
        notes.append(f"Verified {len(rows)} experiment runs with real logs and read-only path integrity.")
    return len(errors) == 0, errors, notes


def check_stage_3(root: Path, state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    path = root / ".research" / "CRITIQUE_LOG.md"
    if not path.is_file():
        return False, ["Missing .research/CRITIQUE_LOG.md"], notes
    text = path.read_text(encoding="utf-8")
    todos = find_todos(text)
    if todos:
        errors.append(f"CRITIQUE_LOG.md still has unresolved TODO markers ({todos[0]})")

    known_run_ids: set[str] = set()
    ledger_path = root / ".research" / "EXPERIMENT_LEDGER.md"
    if ledger_path.is_file():
        for row in parse_ledger_rows(ledger_path.read_text(encoding="utf-8"), {"RunID"}):
            rid = row.get("RunID", "").strip().strip("`*")
            if rid:
                known_run_ids.add(rid)

    clean = strip_comments(text)
    # Match each `### Issue ...` block cleanly up to the next `### ` or `## ` heading
    issues = [
        m.group(0)
        for m in re.finditer(r"^###\s+Issue\b.*?(?=^#{2,3}\s+|\Z)", clean, flags=re.MULTILINE | re.DOTALL)
    ]
    if not issues:
        errors.append("CRITIQUE_LOG.md must record at least 1 adversarial review issue (`### Issue ...`).")

    valid_sevs = {"CRITICAL", "MAJOR", "MINOR"}
    valid_statuses = {"OPEN", "RESOLVED", "WONTFIX"}
    research_dir = (root / ".research").resolve()
    resolved_count = 0

    for block in issues:
        title = block.splitlines()[0].strip()
        m_sev = re.search(r"-\s*\*\*Severity\*\*\s*:\s*`?([A-Za-z]+)`?", block)
        m_st = re.search(r"-\s*\*\*Status\*\*\s*:\s*`?([A-Za-z_-]+)`?", block)
        m_ev = re.search(r"-\s*\*\*Evidence\*\*\s*:\s*(.+)", block)
        sev = m_sev.group(1).upper() if m_sev else "UNKNOWN"
        status = m_st.group(1).upper() if m_st else "UNKNOWN"
        evidence = m_ev.group(1).strip() if m_ev else ""

        if sev not in valid_sevs:
            errors.append(f"{title} has invalid Severity='{sev}' (must be CRITICAL, MAJOR, or MINOR).")
        if status not in valid_statuses:
            errors.append(f"{title} has invalid Status='{status}' (must be OPEN, RESOLVED, or WONTFIX).")
        if sev in {"CRITICAL", "MAJOR"} and status != "RESOLVED":
            errors.append(f"{title} has Severity={sev} but Status={status} (must be RESOLVED).")

        if status == "RESOLVED":
            resolved_count += 1
            if not evidence or TODO_RE.search(evidence):
                errors.append(f"{title} is RESOLVED but missing concrete Evidence.")
            else:
                has_valid_ref = False
                for raw_tok in re.findall(r"[A-Za-z0-9_./:-]+", evidence):
                    tok = raw_tok.strip(".,:;()[]`")
                    tok_no_line = re.sub(r":\d+(?:-\d+)?$", "", tok)
                    if tok in known_run_ids or tok_no_line in known_run_ids:
                        has_valid_ref = True
                        break
                    for cand in (tok, tok_no_line):
                        if not cand or cand in {".", ".."}:
                            continue
                        rp = resolve_path(root, cand)
                        if (
                            is_within(rp, root)
                            and not is_within(rp, research_dir)
                            and rp.name not in {".gitignore", "AGENTS.md", "README.md"}
                            and rp.is_file()
                        ):
                            has_valid_ref = True
                            break
                    if has_valid_ref:
                        break
                if not has_valid_ref:
                    errors.append(
                        f"{title} Evidence '{evidence}' must reference a known RunID from "
                        "EXPERIMENT_LEDGER.md or an existing experiment/log file inside the project."
                    )

    errors.extend(check_readonly_paths(root, state))

    if not errors:
        notes.append(f"All CRITICAL/MAJOR critiques closed ({resolved_count}/{len(issues)} issues resolved with evidence).")
    return len(errors) == 0, errors, notes


def check_stage_4(root: Path, state: dict) -> tuple[bool, list[str], list[str]]:
    report = audit_claims(root)
    ro_errors = check_readonly_paths(root, state)
    errors = list(report["errors"]) + ro_errors
    notes: list[str] = []
    if not errors and report["passed"]:
        notes.append(
            f"Claim-to-Log audit passed 100% ({report['passed_claims']}/{report['total_claims']} claims matched raw logs)."
        )
        return True, [], notes
    return False, errors, notes


def check_stage_5(root: Path, state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    path = root / ".research" / "PAPER_STATUS.md"
    if not path.is_file():
        return False, ["Missing .research/PAPER_STATUS.md"], notes
    text = path.read_text(encoding="utf-8")
    clean = strip_comments(text)
    todos = find_todos(text)
    if todos:
        errors.append(f"PAPER_STATUS.md still has unresolved TODO markers ({todos[0]})")

    m_deliv = re.search(r"-\s*\*\*Deliverable Path\*\*\s*:\s*(.+)", clean)
    deliv_line = m_deliv.group(1).strip() if m_deliv else ""
    m_bt = re.search(r"`([^`]+)`", deliv_line)
    deliv_raw = m_bt.group(1).strip() if m_bt else deliv_line
    deliv_resolved = resolve_path(root, deliv_raw) if deliv_raw else None
    if (
        not deliv_raw
        or deliv_resolved is None
        or not is_within(deliv_resolved, root)
        or not deliv_resolved.is_file()
        or deliv_resolved.stat().st_size == 0
    ):
        errors.append(f"PAPER_STATUS.md Deliverable Path must point to an existing non-empty file inside project: '{deliv_raw}'")

    m_rev = re.search(r"-\s*\*\*Review Rounds Completed\*\*\s*:\s*`?(\d+)`?", clean)
    rounds = int(m_rev.group(1)) if m_rev else 0
    if rounds < 1:
        errors.append("PAPER_STATUS.md requires at least 1 completed simulated/external review round.")

    claim_report = audit_claims(root)
    if not claim_report["passed"]:
        errors.append("Underlying Stage 4 Claim-to-Log audit no longer passes; re-verify CLAIM_LEDGER.json.")
    errors.extend(check_readonly_paths(root, state))

    if not errors:
        notes.append(f"Deliverable verified at '{deliv_raw}' with {rounds} review round(s) and valid claim audit.")
    return len(errors) == 0, errors, notes


def check_stage_6(root: Path, _state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    wiki_path = root / ".research" / "RESEARCH_WIKI.md"
    fail_path = root / ".research" / "FAILED_EXPERIMENTS.md"

    if not wiki_path.is_file():
        errors.append("Missing .research/RESEARCH_WIKI.md")
    else:
        wiki_text = wiki_path.read_text(encoding="utf-8")
        todos = find_todos(wiki_text)
        if todos:
            errors.append(f"RESEARCH_WIKI.md still has unresolved TODO markers ({todos[0]})")
        for sec in ["Key Takeaways", "Limitations & Failure Boundaries", "Next-Cycle Candidate Topics"]:
            if len(extract_section(wiki_text, sec)) < 12:
                errors.append(f"RESEARCH_WIKI.md section '## {sec}' is missing or too short.")

    if not fail_path.is_file():
        errors.append("Missing .research/FAILED_EXPERIMENTS.md")
    else:
        fail_text = fail_path.read_text(encoding="utf-8")
        todos = find_todos(fail_text)
        if todos:
            errors.append(f"FAILED_EXPERIMENTS.md still has unresolved TODO markers ({todos[0]})")
        content_lines = [
            ln
            for ln in substantive_text(fail_text).splitlines()
            if "**Record Format**" not in ln and len(ln.strip()) >= 8
        ]
        if not content_lines:
            errors.append("FAILED_EXPERIMENTS.md must record at least 1 falsified path or verified boundary lesson.")

    if not errors:
        notes.append("Knowledge wiki, failure registry, and next-cycle candidate topics are ready.")
    return len(errors) == 0, errors, notes


def archive_and_reset_cycle(root: Path, completed_cycle: int, next_cycle: int, preset: str) -> str:
    """Archive Cycle N per-cycle artifacts and re-seed fresh templates for Cycle N+1."""
    research_dir = root / ".research"
    archive_dir = research_dir / "archive" / f"cycle_{completed_cycle}"
    archive_dir.mkdir(parents=True, exist_ok=True)
    templates_dir = Path(__file__).resolve().parent.parent / "templates"

    for fname in CYCLE_ARCHIVE_FILES:
        src = research_dir / fname
        if src.is_file():
            shutil.copy2(src, archive_dir / fname)
        tmpl = templates_dir / fname
        if tmpl.is_file():
            content = tmpl.read_text(encoding="utf-8")
            content = content.replace("{{PRESET}}", preset).replace("{{CYCLE}}", str(next_cycle))
            src.write_text(content, encoding="utf-8")

    return archive_dir.relative_to(root).as_posix()


STAGE_CHECKERS = {
    0: check_stage_0,
    1: check_stage_1,
    2: check_stage_2,
    3: check_stage_3,
    4: check_stage_4,
    5: check_stage_5,
    6: check_stage_6,
}


def run_gate(root: Path, stage: int, state: dict) -> dict:
    checker = STAGE_CHECKERS.get(stage)
    if checker is None:
        return {
            "stage": stage,
            "stage_name": f"Unknown Stage {stage}",
            "passed": False,
            "errors": [f"Invalid stage number: {stage} (expected 0..6)"],
            "notes": [],
        }
    passed, errors, notes = checker(root, state)
    return {
        "stage": stage,
        "stage_name": STAGE_NAMES[stage],
        "passed": passed,
        "errors": errors,
        "notes": notes,
    }


def emit_error(msg: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"passed": False, "error": msg}, indent=2, ensure_ascii=False))
    else:
        print(f"[gate_check] ERROR: {msg}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check stage gates and manage .research/STATE.json transitions.")
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument("--stage", type=int, default=None, help="Stage number to check (0..6; defaults to current)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="Print current research state dashboard")
    mode.add_argument("--advance", action="store_true", help="Check current stage gate and advance if passed")
    mode.add_argument("--backtrack", type=int, default=None, help="Backtrack to an earlier stage (0..5)")
    parser.add_argument("--reason", default="", help="Reason for backtracking (required with --backtrack)")
    parser.add_argument(
        "--append-failure",
        action="store_true",
        help="When backtracking, also append a structured entry to .research/FAILED_EXPERIMENTS.md",
    )
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    try:
        state = load_state(root)
    except (FileNotFoundError, ValueError) as exc:
        return emit_error(str(exc), args.json)

    if args.status:
        if args.json:
            print(json.dumps(state, indent=2, ensure_ascii=False))
        else:
            print(f"[research-loop] Topic : {state.get('topic_title')}")
            print(f"[research-loop] Preset: {state.get('preset')} | Cycle: {state.get('cycle')} | Round: {state.get('round')}")
            print(f"[research-loop] Stage : {state.get('stage')} ({state.get('stage_name')}) | Status: {state.get('status')}")
            hist = state.get("history", [])
            if hist:
                last = hist[-1]
                print(f"[research-loop] Last  : [{last.get('timestamp')}] {last.get('action')} -> stage {last.get('stage')} ({last.get('note', '')})")
        return 0

    if args.backtrack is not None:
        cur_stage = int(state["stage"])
        target = args.backtrack
        if target < 0 or target >= cur_stage:
            return emit_error(
                f"--backtrack target ({target}) must be >= 0 and < current stage ({cur_stage}).",
                args.json,
            )
        reason = args.reason.strip()
        if not reason:
            return emit_error("--reason is required when using --backtrack.", args.json)

        if args.append_failure:
            fail_path = root / ".research" / "FAILED_EXPERIMENTS.md"
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            entry = f"- [{date_str}] [Stage {cur_stage} -> Stage {target}] Backtrack -> {reason}\n"
            existing = fail_path.read_text(encoding="utf-8") if fail_path.is_file() else "# Failed Experiments\n\n"
            # Remove only the exact default template placeholder line
            cleaned_lines = [
                ln for ln in existing.splitlines()
                if "在实验推进或回退过程中追加真实的失败/证伪记录" not in ln
            ]
            fail_path.write_text("\n".join(cleaned_lines).rstrip() + "\n" + entry, encoding="utf-8")

        state["stage"] = target
        state["round"] = int(state.get("round", 1)) + 1
        state.setdefault("history", []).append(
            {
                "timestamp": utc_now(),
                "action": "backtrack",
                "cycle": state["cycle"],
                "from_stage": cur_stage,
                "stage": target,
                "note": reason,
            }
        )
        save_state(root, state)
        payload = {
            "passed": True,
            "action": "backtrack",
            "from_stage": cur_stage,
            "to_stage": target,
            "round": state["round"],
            "reason": reason,
        }
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(f"[gate_check] Backtracked Stage {cur_stage} -> Stage {target} (round={state['round']}): {reason}")
        return 0

    target_stage = int(state["stage"]) if args.stage is None else args.stage
    res = run_gate(root, target_stage, state)

    if args.advance:
        if target_stage != int(state["stage"]):
            res["passed"] = False
            res["errors"].append(
                f"--advance can only advance current stage ({state['stage']}), not --stage {target_stage}."
            )
        elif res["passed"]:
            cur = int(state["stage"])
            if cur == 1:
                # Snapshot SHA-256 digests of read-only paths upon locking Stage 1 -> Stage 2
                state["readonly_digests"] = compute_readonly_digests(root, list(state.get("readonly_paths", [])))
            if cur < 6:
                nxt = cur + 1
                state["stage"] = nxt
                note = f"Passed Gate {cur}, advanced to Stage {nxt}"
            else:
                completed_cycle = int(state.get("cycle", 1))
                next_cycle = completed_cycle + 1
                archived_to = archive_and_reset_cycle(
                    root,
                    completed_cycle=completed_cycle,
                    next_cycle=next_cycle,
                    preset=str(state.get("preset", "general")),
                )
                state["cycle"] = next_cycle
                state["stage"] = 0
                state["round"] = 1
                state.pop("readonly_digests", None)
                res["archived_to"] = archived_to
                note = f"Completed Cycle {completed_cycle} (archived to {archived_to}), looped back to Stage 0 (Cycle {next_cycle})"
            state.setdefault("history", []).append(
                {
                    "timestamp": utc_now(),
                    "action": "advance",
                    "cycle": state["cycle"],
                    "from_stage": cur,
                    "stage": state["stage"],
                    "note": note,
                }
            )
            save_state(root, state)
            res["advanced_to_stage"] = state["stage"]
            res["cycle"] = state["cycle"]

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        tag = "PASS" if res["passed"] else "FAIL"
        print(f"[gate_check] {tag} | {res['stage_name']}")
        for n in res["notes"]:
            print(f"  OK: {n}")
        for e in res["errors"]:
            print(f"  ERROR: {e}")
        if "archived_to" in res:
            print(f"  Archived previous cycle artifacts -> {res['archived_to']}")
        if "advanced_to_stage" in res:
            print(
                f"  -> Advanced to Stage {res['advanced_to_stage']} "
                f"({STAGE_NAMES[res['advanced_to_stage']]}) [Cycle {res['cycle']}]"
            )

    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
