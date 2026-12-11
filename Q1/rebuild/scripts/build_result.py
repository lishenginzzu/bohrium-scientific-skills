#!/usr/bin/env python3
"""
build_result.py - Assemble a contract-preserving /app/output/result.json.
Preserves all original output_contract fields and case_id from /input/case.json,
while honestly recording deliverables, provenance, audit summary, status,
uncertainty, and version changes.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def load_json_if_exists(path_str: str):
    if not path_str:
        return None
    p = Path(path_str)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8-sig"))
    return None


def main():
    parser = argparse.ArgumentParser(description="Build contract-preserving result.json.")
    parser.add_argument("--case-json", default="", help="Path to /input/case.json (optional)")
    parser.add_argument("--case-id", default="", help="Fallback case_id if case.json absent")
    parser.add_argument("--status", default="completed", choices=["completed", "partial", "failed"])
    parser.add_argument("--summary", default="", help="Concise scientific & delivery summary")
    parser.add_argument("--svg", default="", help="Editable SVG output path")
    parser.add_argument("--png", default="", help="Rendered PNG preview path")
    parser.add_argument("--pdf", default="", help="Exported PDF path")
    parser.add_argument("--provenance", default="", help="Path to provenance_map.json")
    parser.add_argument("--audit", default="", help="Path to audit_report.json")
    parser.add_argument("--changelog", default="", help="Path to edit_changelog.json (for edit mode)")
    parser.add_argument("--contract-overrides", default="", help="Optional JSON file mapping exact output_contract keys")
    parser.add_argument("--uncertainty", action="append", default=[], help="Honest uncertainty or limitation note (repeatable)")
    parser.add_argument("--out", required=True, help="Output result.json path")
    args = parser.parse_args()

    case_data = load_json_if_exists(args.case_json) or {}
    prov_data = load_json_if_exists(args.provenance)
    audit_data = load_json_if_exists(args.audit)
    change_data = load_json_if_exists(args.changelog)
    overrides = load_json_if_exists(args.contract_overrides) or {}

    result = {}

    # 1. Preserve every field declared in output_contract (dict or list of field names)
    contract = case_data.get("output_contract")
    if isinstance(contract, dict):
        for k, default_v in contract.items():
            result[k] = overrides.get(k, default_v)
    elif isinstance(contract, list):
        for k in contract:
            if isinstance(k, str):
                result[k] = overrides.get(k, None)

    # Apply any additional explicit contract overrides
    for k, v in overrides.items():
        result[k] = v

    # 2. Ensure case_id is always preserved
    case_id = args.case_id or case_data.get("case_id") or case_data.get("id") or result.get("case_id") or "unknown"
    result["case_id"] = case_id

    # 3. Record honest status, deliverables, provenance, audit, uncertainty, and changes
    artifacts = {}
    if args.svg:
        artifacts["editable_svg"] = args.svg
    if args.png:
        artifacts["rendered_png"] = args.png
    if args.pdf:
        artifacts["exported_pdf"] = args.pdf
    if args.provenance:
        artifacts["provenance_map"] = args.provenance
    if args.audit:
        artifacts["audit_report"] = args.audit
    if args.changelog:
        artifacts["edit_changelog"] = args.changelog

    # The honest run status and summary must reflect this execution even when the
    # input contract happens to reuse the same key names with placeholder values.
    result["status"] = args.status
    if args.summary:
        result["summary"] = args.summary
    result["deliverables"] = artifacts

    if prov_data:
        result["sources"] = prov_data.get("sources", [])
        result["element_count"] = len(prov_data.get("elements", []))

    if audit_data:
        result["audit_summary"] = {
            "status": audit_data.get("status"),
            "fail_count": audit_data.get("fail_count"),
            "warn_count": audit_data.get("warn_count"),
            "journal_preset": audit_data.get("journal_preset"),
        }

    if change_data:
        result["change_record"] = {
            "version": change_data.get("version"),
            "applied_count": change_data.get("applied_count"),
            "failed_count": change_data.get("failed_count"),
            "changes": change_data.get("changes", []),
        }

    result["uncertainty"] = list(args.uncertainty)
    result["generated_at_utc"] = datetime.now(timezone.utc).isoformat()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote contract-preserving result.json -> {out_path} (case_id={case_id}, status={result['status']})")


if __name__ == "__main__":
    main()
