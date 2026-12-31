# tests/test_ge_skill_package.py
import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGER_PATH = REPO_ROOT / "scripts" / "build_ge_skill_zip.py"
SKILL_DIR = REPO_ROOT / "skills" / "document-validator"


def _load_packager():
    spec = importlib.util.spec_from_file_location("build_ge_skill_zip", PACKAGER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_ge_skill_zip_produces_valid_package(tmp_path):
    packager = _load_packager()
    out_zip = tmp_path / "document-validator-ge-skill.zip"

    summary = packager.build_skill_zip(SKILL_DIR, out_zip)

    assert out_zip.is_file()
    assert summary["skill_name"] == "document-validator"
    assert summary["compressed_bytes"] < packager.MAX_COMPRESSED_BYTES
    assert "document-validator/SKILL.md" in summary["files"]
    assert "document-validator/scripts/extract_pdf_text.py" in summary["files"]
    assert "document-validator/references/scoring-and-guidelines.md" in summary["files"]
    assert "document-validator/references/report-template.md" in summary["files"]

    # Local-only and removed legacy ADK scripts must not be bundled
    for forbidden in (
        "fetch_drive_file.py",
        "gcs_state.py",
        "job_store.py",
        "run_async_validation.py",
    ):
        assert all(not f.endswith(forbidden) for f in summary["files"])


def test_skill_md_meets_progressive_disclosure_and_has_no_legacy_adk_refs():
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    lines = skill_md.splitlines()

    assert len(lines) <= 500, f"SKILL.md should stay under 500 lines (got {len(lines)})"
    for legacy_token in (
        "start_job",
        "check_job",
        "gcs_state.py",
        "start_async_validation",
        "fetch_drive_file_oauth",
        "spawn_subtask",
        "invoke_subagent",
    ):
        assert legacy_token not in skill_md, f"Found disallowed platform-specific/legacy reference: {legacy_token}"
    assert "<WORK_DIR>" in skill_md
    assert "/tmp/" not in skill_md
    assert "manifest.json" not in skill_md
    assert "--search" in skill_md
    assert "NEVER abandon the `document-validator` 4-phase workflow" in skill_md
    assert "criteria-checklist.md" in skill_md
    assert "validation-report.md" in skill_md
    assert "Document inventory confirmed." not in skill_md
    assert "Criteria Checklist ready." not in skill_md


def test_validate_skill_metadata_rejects_invalid_names():
    packager = _load_packager()

    bad_skill = "---\nname: Invalid_Name\ndescription: test\n---\nBody\n"
    with pytest.raises(ValueError, match="Invalid skill name"):
        packager.validate_skill_metadata(bad_skill)


def test_validate_skill_metadata_rejects_overlong_description():
    packager = _load_packager()

    long_desc = "a" * 1025
    bad_skill = f"---\nname: valid-name\ndescription: {long_desc}\n---\nBody\n"
    with pytest.raises(ValueError, match="Invalid skill description"):
        packager.validate_skill_metadata(bad_skill)
