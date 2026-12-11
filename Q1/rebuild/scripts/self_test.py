#!/usr/bin/env python3
"""
self_test.py - End-to-end smoke test of all 3 Skill modes on synthetic examples.
Writes all temporary artifacts to a scratch directory (never pollutes the Skill directory).
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def run_step(label: str, cmd: list):
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        print(f"[FAIL] {label}")
        print("CMD:", " ".join(cmd))
        print("STDOUT:", proc.stdout)
        print("STDERR:", proc.stderr)
        sys.exit(1)
    print(f"[PASS] {label}")
    return proc.stdout


def main():
    skill_root = Path(__file__).resolve().parent.parent
    scripts = skill_root / "scripts"
    examples = skill_root / "examples"
    py = sys.executable

    with tempfile.TemporaryDirectory(prefix="schematic_skill_test_") as tmp:
        work = Path(tmp)

        # 0. Environment discovery
        run_step(
            "0. discover_env.py",
            [py, str(scripts / "discover_env.py"), "--out", str(work / "env_report.json")],
        )

        # 1. Mode A: From-scratch mechanism schematic
        mech_svg = work / "mech.svg"
        mech_prov = work / "mech_prov.json"
        run_step(
            "1a. Mode A compile_schematic.py (mechanism)",
            [
                py,
                str(scripts / "compile_schematic.py"),
                "--ir",
                str(examples / "example_mechanism_ir.json"),
                "--out-svg",
                str(mech_svg),
                "--out-provenance",
                str(mech_prov),
            ],
        )
        run_step(
            "1b. Mode A render_export.py (PNG + PDF)",
            [
                py,
                str(scripts / "render_export.py"),
                "--svg",
                str(mech_svg),
                "--out-dir",
                str(work),
                "--stem",
                "mech",
                "--formats",
                "png,pdf",
                "--dpi",
                "200",
                "--report",
                str(work / "mech_export.json"),
            ],
        )
        run_step(
            "1c. Mode A audit_schematic.py",
            [
                py,
                str(scripts / "audit_schematic.py"),
                "--ir",
                str(examples / "example_mechanism_ir.json"),
                "--svg",
                str(mech_svg),
                "--png",
                str(work / "mech.png"),
                "--pdf",
                str(work / "mech.pdf"),
                "--out",
                str(work / "mech_audit.json"),
            ],
        )

        # 2. Mode B: Data-bound workflow + auto-legend sync
        bound_ir = work / "workflow_bound.json"
        wf_svg = work / "workflow.svg"
        run_step(
            "2a. Mode B bind_data.py (CSV -> IR + Legend Sync)",
            [
                py,
                str(scripts / "bind_data.py"),
                "--ir",
                str(examples / "example_workflow_ir.json"),
                "--data-dir",
                str(examples),
                "--out",
                str(bound_ir),
                "--report",
                str(work / "bind_report.json"),
            ],
        )
        run_step(
            "2b. Mode B compile_schematic.py (workflow)",
            [
                py,
                str(scripts / "compile_schematic.py"),
                "--ir",
                str(bound_ir),
                "--out-svg",
                str(wf_svg),
            ],
        )
        run_step(
            "2c. Mode B audit_schematic.py",
            [
                py,
                str(scripts / "audit_schematic.py"),
                "--ir",
                str(bound_ir),
                "--svg",
                str(wf_svg),
                "--out",
                str(work / "wf_audit.json"),
            ],
        )

        # 3. Mode C: Source-preserving SVG patch
        edited_svg = work / "mech_edited.svg"
        changelog = work / "mech_changelog.json"
        run_step(
            "3a. Mode C patch_svg.py (source-preserving edit)",
            [
                py,
                str(scripts / "patch_svg.py"),
                "--in-svg",
                str(mech_svg),
                "--ops",
                str(examples / "example_edit_ops.json"),
                "--out-svg",
                str(edited_svg),
                "--out-changelog",
                str(changelog),
            ],
        )
        run_step(
            "3b. Mode C render_export.py (edited PNG + PDF)",
            [
                py,
                str(scripts / "render_export.py"),
                "--svg",
                str(edited_svg),
                "--out-dir",
                str(work),
                "--stem",
                "mech_edited",
                "--formats",
                "png,pdf",
                "--dpi",
                "200",
            ],
        )
        run_step(
            "3c. Mode C audit_schematic.py",
            [
                py,
                str(scripts / "audit_schematic.py"),
                "--svg",
                str(edited_svg),
                "--png",
                str(work / "mech_edited.png"),
                "--pdf",
                str(work / "mech_edited.pdf"),
                "--out",
                str(work / "edited_audit.json"),
            ],
        )

        # 4. Contract-preserving result.json assembly
        fake_case = work / "case.json"
        fake_case.write_text(
            json.dumps(
                {
                    "case_id": "EXAMPLE_SYNTHETIC_01",
                    "output_contract": {
                        "case_id": "",
                        "primary_svg": "",
                        "notes": "",
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        overrides = work / "contract_overrides.json"
        overrides.write_text(
            json.dumps(
                {
                    "case_id": "EXAMPLE_SYNTHETIC_01",
                    "primary_svg": str(edited_svg),
                    "notes": "Synthetic self-test; real PDF/PNG previews written to the scratch directory.",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        run_step(
            "4. build_result.py (contract-preserving result.json)",
            [
                py,
                str(scripts / "build_result.py"),
                "--case-json",
                str(fake_case),
                "--status",
                "completed",
                "--summary",
                "Synthetic self-test completed.",
                "--svg",
                str(edited_svg),
                "--png",
                str(work / "mech_edited.png"),
                "--pdf",
                str(work / "mech_edited.pdf"),
                "--provenance",
                str(mech_prov),
                "--audit",
                str(work / "edited_audit.json"),
                "--changelog",
                str(changelog),
                "--contract-overrides",
                str(overrides),
                "--out",
                str(work / "result.json"),
            ],
        )

        # Verify all output_contract keys preserved AND all 3 audits have 0 fail / 0 warn
        for audit_name in ("mech_audit.json", "wf_audit.json", "edited_audit.json"):
            a_rep = json.loads((work / audit_name).read_text(encoding="utf-8"))
            assert a_rep["fail_count"] == 0, f"{audit_name} had fails: {a_rep['findings']}"
            assert a_rep["warn_count"] == 0, f"{audit_name} had warns: {a_rep['findings']}"

        res = json.loads((work / "result.json").read_text(encoding="utf-8"))
        for k in ("case_id", "primary_svg", "notes", "deliverables", "audit_summary", "change_record"):
            assert k in res, f"Missing expected key in result.json: {k}"
        assert res["case_id"] == "EXAMPLE_SYNTHETIC_01"
        assert res["primary_svg"] == str(edited_svg)
        assert res["status"] == "completed"
        print("[PASS] All 3 modes (0 fail / 0 warn) + contract preservation verified cleanly!")


if __name__ == "__main__":
    main()
