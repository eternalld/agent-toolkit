#!/usr/bin/env python3
"""Deterministic stage gate checker and state transition manager for research-loop."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from audit_claims import audit_claims
from init_research import STAGE_NAMES

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
TODO_RE = re.compile(r"(?:\bTODO\s*:|\bTODO_[A-Z0-9_]+|\|\s*TODO\s*\|)")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def strip_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub("", text)


def find_todos(text: str) -> list[str]:
    clean = strip_comments(text)
    hits: list[str] = []
    for idx, line in enumerate(clean.splitlines(), start=1):
        if TODO_RE.search(line):
            hits.append(f"line {idx}: {line.strip()[:100]}")
    return hits


def extract_section(text: str, heading: str) -> str:
    clean = strip_comments(text)
    pattern = re.compile(
        rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s+|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    m = pattern.search(clean)
    return m.group(1).strip() if m else ""


def resolve_path(root: Path, raw: str) -> Path:
    cleaned = raw.strip().strip("`\"'<>")
    p = Path(cleaned)
    return p if p.is_absolute() else (root / p).resolve()


def load_state(root: Path) -> dict:
    state_path = root / ".research" / "STATE.json"
    if not state_path.is_file():
        raise FileNotFoundError(
            f"Missing {state_path}. Run init_research.py --root {root} first."
        )
    return json.loads(state_path.read_text(encoding="utf-8"))


def save_state(root: Path, state: dict) -> None:
    state_path = root / ".research" / "STATE.json"
    state["updated_at"] = utc_now()
    state["stage_name"] = STAGE_NAMES.get(int(state["stage"]), f"Stage {state['stage']}")
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_ledger_rows(ledger_text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    headers: list[str] = []
    for raw_line in strip_comments(ledger_text).splitlines():
        line = raw_line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not headers:
            headers = cells
            continue
        if all(set(c) <= {"-", ":", " "} for c in cells):
            continue
        if len(cells) < len(headers):
            cells.extend([""] * (len(headers) - len(cells)))
        row = {headers[i]: cells[i] for i in range(len(headers))}
        rows.append(row)
    return rows


def check_readonly_paths(root: Path, readonly_paths: list[str]) -> list[str]:
    if not readonly_paths:
        return []
    if not (root / ".git").exists():
        return []
    existing = [p for p in readonly_paths if (root / p).exists()]
    if not existing:
        return []
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--", *existing],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    dirty = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if dirty:
        return [f"Read-only path modified in git working tree: {entry}" for entry in dirty]
    return []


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
    todos = find_todos(text)
    if todos:
        errors.append(f"PILOT_REPORT.md still has unresolved TODO markers ({todos[0]})")

    m_dec = re.search(r"^\s*[-*]?\s*\*\*Decision\*\*\s*:\s*`?([A-Za-z-]+)`?", text, re.MULTILINE)
    decision = m_dec.group(1).upper() if m_dec else ""
    if decision == "NO-GO":
        errors.append(
            "Pilot Decision is NO-GO. Document why in .research/FAILED_EXPERIMENTS.md "
            "and backtrack via `gate_check.py --backtrack 0 --reason '...'`."
        )
    elif decision != "GO":
        errors.append(f"PILOT_REPORT.md must set `- **Decision**: GO` to pass Stage 1 (found: '{decision or 'MISSING'}').")

    # Collect candidate file paths from Evidence Log Paths bullets and Pilot Comparison table
    candidate_paths: list[str] = []
    ev_block = re.search(
        r"-\s*\*\*Evidence Log Paths\*\*\s*:\s*\n((?:\s+-\s+.+\n?)+)",
        strip_comments(text),
    )
    if ev_block:
        for ln in ev_block.group(1).splitlines():
            item = re.sub(r"^\s*-\s*", "", ln).strip()
            if item and not TODO_RE.search(item):
                candidate_paths.append(item)

    for row in parse_ledger_rows(text):
        lp = row.get("Log Path", "").strip()
        if lp and not TODO_RE.search(lp):
            candidate_paths.append(lp)

    existing_logs = [p for p in candidate_paths if resolve_path(root, p).is_file()]
    if not existing_logs:
        errors.append("PILOT_REPORT.md must reference at least 1 existing evidence log file on disk.")

    diag = extract_section(text, "Signal Diagnosis & Go / No-Go Rationale")
    if len(diag) < 12:
        errors.append("PILOT_REPORT.md section '## Signal Diagnosis & Go / No-Go Rationale' is too short.")

    if not errors:
        notes.append(f"Pilot verified (Decision=GO, {len(existing_logs)} evidence file(s) found on disk).")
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

    rows = parse_ledger_rows(text)
    if len(rows) < 2:
        errors.append("EXPERIMENT_LEDGER.md must contain at least 2 run rows (baseline + main).")

    roles: set[str] = set()
    for idx, row in enumerate(rows, start=1):
        run_id = row.get("RunID", "").strip()
        role = row.get("Role", "").strip().lower()
        commit = row.get("Commit", "").strip()
        seed = row.get("Seed", "").strip()
        metric = row.get("PrimaryMetric", "").strip()
        log_path = row.get("LogPath", "").strip()
        roles.add(role)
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
            if not resolved.is_file():
                errors.append(f"Row {idx} ({run_id}) LogPath does not exist on disk: '{log_path}'")

    if "baseline" not in roles:
        errors.append("EXPERIMENT_LEDGER.md must include at least one row with Role='baseline'.")
    if "main" not in roles:
        errors.append("EXPERIMENT_LEDGER.md must include at least one row with Role='main'.")

    ro_errors = check_readonly_paths(root, list(state.get("readonly_paths", [])))
    errors.extend(ro_errors)

    if not errors:
        notes.append(f"Verified {len(rows)} experiment runs with real logs and read-only path integrity.")
    return len(errors) == 0, errors, notes


def check_stage_3(root: Path, _state: dict) -> tuple[bool, list[str], list[str]]:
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
        for row in parse_ledger_rows(ledger_path.read_text(encoding="utf-8")):
            rid = row.get("RunID", "").strip()
            if rid:
                known_run_ids.add(rid)

    issue_blocks = re.split(r"(?=^###\s+Issue\b)", strip_comments(text), flags=re.MULTILINE)
    issues = [b for b in issue_blocks if b.strip().startswith("### Issue")]
    if not issues:
        errors.append("CRITIQUE_LOG.md must record at least 1 adversarial review issue (`### Issue ...`).")

    resolved_count = 0
    for block in issues:
        title = block.splitlines()[0].strip()
        m_sev = re.search(r"-\s*\*\*Severity\*\*\s*:\s*`?([A-Za-z]+)`?", block)
        m_st = re.search(r"-\s*\*\*Status\*\*\s*:\s*`?([A-Za-z_-]+)`?", block)
        m_ev = re.search(r"-\s*\*\*Evidence\*\*\s*:\s*(.+)", block)
        sev = m_sev.group(1).upper() if m_sev else "UNKNOWN"
        status = m_st.group(1).upper() if m_st else "UNKNOWN"
        evidence = m_ev.group(1).strip() if m_ev else ""

        if sev in {"CRITICAL", "MAJOR"} and status != "RESOLVED":
            errors.append(f"{title} has Severity={sev} but Status={status} (must be RESOLVED).")

        if status == "RESOLVED":
            resolved_count += 1
            if not evidence or TODO_RE.search(evidence):
                errors.append(f"{title} is RESOLVED but missing concrete Evidence.")
            else:
                # Check if evidence mentions a known RunID OR an existing file path
                tokens = re.findall(r"[A-Za-z0-9_./:-]+", evidence)
                has_valid_ref = any(
                    (tok in known_run_ids) or resolve_path(root, tok).is_file()
                    for tok in tokens
                )
                if not has_valid_ref:
                    errors.append(
                        f"{title} Evidence '{evidence}' does not reference any known RunID from "
                        "EXPERIMENT_LEDGER.md or existing file on disk."
                    )

    if not errors:
        notes.append(f"All CRITICAL/MAJOR critiques closed ({resolved_count}/{len(issues)} issues resolved with evidence).")
    return len(errors) == 0, errors, notes


def check_stage_4(root: Path, _state: dict) -> tuple[bool, list[str], list[str]]:
    report = audit_claims(root)
    notes: list[str] = []
    if report["passed"]:
        notes.append(
            f"Claim-to-Log audit passed 100% ({report['passed_claims']}/{report['total_claims']} claims matched raw logs)."
        )
        return True, [], notes
    return False, report["errors"], notes


def check_stage_5(root: Path, _state: dict) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    path = root / ".research" / "PAPER_STATUS.md"
    if not path.is_file():
        return False, ["Missing .research/PAPER_STATUS.md"], notes
    text = path.read_text(encoding="utf-8")
    todos = find_todos(text)
    if todos:
        errors.append(f"PAPER_STATUS.md still has unresolved TODO markers ({todos[0]})")

    m_deliv = re.search(r"-\s*\*\*Deliverable Path\*\*\s*:\s*(.+)", text)
    deliv_raw = m_deliv.group(1).strip() if m_deliv else ""
    if not deliv_raw or not resolve_path(root, deliv_raw).is_file():
        errors.append(f"PAPER_STATUS.md Deliverable Path does not exist on disk: '{deliv_raw}'")

    m_rev = re.search(r"-\s*\*\*Review Rounds Completed\*\*\s*:\s*(\d+)", text)
    rounds = int(m_rev.group(1)) if m_rev else 0
    if rounds < 1:
        errors.append("PAPER_STATUS.md requires at least 1 completed simulated/external review round.")

    # Ensure claims are still valid
    claim_report = audit_claims(root)
    if not claim_report["passed"]:
        errors.append("Underlying Stage 4 Claim-to-Log audit no longer passes; re-verify CLAIM_LEDGER.json.")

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
            ln.strip()
            for ln in strip_comments(fail_text).splitlines()
            if ln.strip()
            and not ln.strip().startswith("#")
            and not ln.strip().startswith(">")
            and "**Record Format**" not in ln
        ]
        if not content_lines:
            errors.append("FAILED_EXPERIMENTS.md must record at least 1 falsified path or verified boundary lesson.")

    if not errors:
        notes.append("Knowledge wiki, failure registry, and next-cycle candidate topics are ready.")
    return len(errors) == 0, errors, notes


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check stage gates and manage .research/STATE.json transitions.")
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument("--stage", type=int, default=None, help="Stage number to check (0..6; defaults to current)")
    parser.add_argument("--status", action="store_true", help="Print current research state dashboard")
    parser.add_argument("--advance", action="store_true", help="Check current stage gate and advance if passed")
    parser.add_argument("--backtrack", type=int, default=None, help="Backtrack to an earlier stage (0..5)")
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
    except FileNotFoundError as exc:
        print(f"[gate_check] ERROR: {exc}", file=sys.stderr)
        return 1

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
            print(
                f"[gate_check] ERROR: --backtrack target ({target}) must be >= 0 and < current stage ({cur_stage}).",
                file=sys.stderr,
            )
            return 1
        reason = args.reason.strip()
        if not reason:
            print("[gate_check] ERROR: --reason is required when using --backtrack.", file=sys.stderr)
            return 1

        if args.append_failure:
            fail_path = root / ".research" / "FAILED_EXPERIMENTS.md"
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            entry = f"- [{date_str}] [Stage {cur_stage} -> Stage {target}] Backtrack -> {reason}\n"
            existing = fail_path.read_text(encoding="utf-8") if fail_path.is_file() else "# Failed Experiments\n\n"
            # Remove default TODO placeholder line if present so the file stays clean
            cleaned_lines = [ln for ln in existing.splitlines() if "TODO:" not in ln]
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
            if cur < 6:
                nxt = cur + 1
                state["stage"] = nxt
                note = f"Passed Gate {cur}, advanced to Stage {nxt}"
            else:
                state["cycle"] = int(state.get("cycle", 1)) + 1
                state["stage"] = 0
                state["round"] = 1
                note = f"Completed Cycle {state['cycle'] - 1}, looped back to Stage 0 (Cycle {state['cycle']})"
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
        if "advanced_to_stage" in res:
            print(
                f"  -> Advanced to Stage {res['advanced_to_stage']} "
                f"({STAGE_NAMES[res['advanced_to_stage']]}) [Cycle {res['cycle']}]"
            )

    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
