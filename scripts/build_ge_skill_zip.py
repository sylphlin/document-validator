#!/usr/bin/env python3
"""Build and validate a Gemini Enterprise uploadable Skill zip package.

Packages the canonical skill under skills/document-validator/ into a clean
archive suitable for Gemini Enterprise (Customize > Skills > Upload skill):
  - Includes: SKILL.md, references/*, scripts/extract_pdf_text.py
  - Excludes: local-only credential scripts (fetch_drive_file.py) and caches

Validates every Gemini Enterprise format and size requirement before finishing.

Usage:
  python3 scripts/build_ge_skill_zip.py
  python3 scripts/build_ge_skill_zip.py --out dist/document-validator-ge-skill.zip
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SKILL_DIR = REPO_ROOT / "skills" / "document-validator"
DEFAULT_OUT_PATH = REPO_ROOT / "dist" / "document-validator-ge-skill.zip"

# Gemini Enterprise Skill upload limits
MAX_COMPRESSED_BYTES = 500 * 1024
MAX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024
MAX_FILE_BYTES = 1 * 1024 * 1024
MAX_FILE_COUNT = 100
MAX_FOLDER_DEPTH = 10
MAX_SKILL_MD_DEPTH = 3
MAX_BODY_CHARS = 500_000

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# Local-only scripts excluded from the cloud-sandbox Gemini Enterprise zip
EXCLUDED_SCRIPT_NAMES = frozenset({"fetch_drive_file.py"})


def parse_skill_frontmatter(skill_md_text: str) -> tuple[dict, str]:
    """Parse YAML frontmatter and Markdown body from SKILL.md."""
    if not skill_md_text.startswith("---\n"):
        raise ValueError("SKILL.md must start with YAML frontmatter ('---').")
    parts = skill_md_text.split("\n---\n", 1)
    if len(parts) != 2:
        raise ValueError("SKILL.md YAML frontmatter is missing closing '---'.")
    raw_yaml = parts[0][4:]
    body = parts[1]
    meta = yaml.safe_load(raw_yaml)
    if not isinstance(meta, dict):
        raise ValueError("SKILL.md frontmatter must be a YAML mapping.")
    return meta, body


def validate_skill_metadata(skill_md_text: str) -> dict:
    """Validate SKILL.md frontmatter and body against Gemini Enterprise rules."""
    meta, body = parse_skill_frontmatter(skill_md_text)

    name = meta.get("name")
    if not isinstance(name, str) or not (1 <= len(name) <= 64) or not SKILL_NAME_RE.match(name):
        raise ValueError(
            f"Invalid skill name {name!r}: must be 1-64 chars of lowercase letters, "
            "numbers, and single hyphens without leading/trailing hyphens."
        )

    description = meta.get("description")
    if not isinstance(description, str) or not (1 <= len(description.strip()) <= 1024):
        raise ValueError("Invalid skill description: must be a string of 1-1,024 characters.")

    if "license" in meta:
        lic = meta["license"]
        if not isinstance(lic, str) or not (1 <= len(lic.strip()) <= 1024):
            raise ValueError("Invalid license field: must be 1-1,024 characters when present.")

    if len(body) > MAX_BODY_CHARS:
        raise ValueError(f"SKILL.md body exceeds {MAX_BODY_CHARS} characters ({len(body)}).")

    return meta


def collect_skill_files(skill_dir: Path) -> list[tuple[Path, str]]:
    """Collect (source_path, archive_rel_path) pairs for the Gemini Enterprise zip."""
    if not skill_dir.is_dir():
        raise FileNotFoundError(f"Skill directory not found: {skill_dir}")

    top_folder = skill_dir.name
    entries: list[tuple[Path, str]] = []

    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        raise FileNotFoundError(f"Missing SKILL.md in {skill_dir}")
    entries.append((skill_md, f"{top_folder}/SKILL.md"))

    references_dir = skill_dir / "references"
    if references_dir.is_dir():
        for path in sorted(references_dir.rglob("*")):
            if path.is_file() and not path.name.startswith("."):
                rel = path.relative_to(skill_dir).as_posix()
                entries.append((path, f"{top_folder}/{rel}"))

    scripts_dir = skill_dir / "scripts"
    if scripts_dir.is_dir():
        for path in sorted(scripts_dir.rglob("*.py")):
            if "__pycache__" in path.parts or path.name in EXCLUDED_SCRIPT_NAMES:
                continue
            rel = path.relative_to(skill_dir).as_posix()
            entries.append((path, f"{top_folder}/{rel}"))

    return entries


def validate_skill_zip(zip_path: Path) -> dict:
    """Validate an existing zip archive against Gemini Enterprise upload limits."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Zip archive not found: {zip_path}")

    compressed_size = zip_path.stat().st_size
    if compressed_size > MAX_COMPRESSED_BYTES:
        raise ValueError(
            f"Compressed archive size ({compressed_size} bytes) exceeds "
            f"Gemini Enterprise limit ({MAX_COMPRESSED_BYTES} bytes)."
        )

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if len(infos) > MAX_FILE_COUNT:
            raise ValueError(f"Archive contains {len(infos)} files (max {MAX_FILE_COUNT}).")

        total_uncompressed = 0
        skill_md_entries: list[zipfile.ZipInfo] = []

        for info in infos:
            parts = Path(info.filename).parts
            depth = len(parts) - 1
            if depth > MAX_FOLDER_DEPTH:
                raise ValueError(f"File {info.filename!r} exceeds max folder depth {MAX_FOLDER_DEPTH}.")
            if info.file_size > MAX_FILE_BYTES:
                raise ValueError(
                    f"File {info.filename!r} ({info.file_size} bytes) exceeds max file size ({MAX_FILE_BYTES})."
                )
            total_uncompressed += info.file_size
            if parts[-1] == "SKILL.md":
                skill_md_entries.append(info)

        if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"Total uncompressed size ({total_uncompressed} bytes) exceeds limit ({MAX_UNCOMPRESSED_BYTES})."
            )

        if len(skill_md_entries) != 1:
            raise ValueError(f"Archive must contain exactly one SKILL.md (found {len(skill_md_entries)}).")

        skill_md_info = skill_md_entries[0]
        skill_md_depth = len(Path(skill_md_info.filename).parts) - 1
        if skill_md_depth > MAX_SKILL_MD_DEPTH:
            raise ValueError(
                f"SKILL.md depth ({skill_md_depth}) exceeds maximum allowed depth ({MAX_SKILL_MD_DEPTH})."
            )

        skill_md_text = zf.read(skill_md_info).decode("utf-8")
        meta = validate_skill_metadata(skill_md_text)

    return {
        "zip_path": str(zip_path),
        "skill_name": meta["name"],
        "file_count": len(infos),
        "compressed_bytes": compressed_size,
        "uncompressed_bytes": total_uncompressed,
        "files": [info.filename for info in infos],
    }


def build_skill_zip(skill_dir: Path = DEFAULT_SKILL_DIR, out_path: Path = DEFAULT_OUT_PATH) -> dict:
    """Build and validate the Gemini Enterprise Skill zip archive."""
    entries = collect_skill_files(skill_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src, arcname in entries:
            zf.write(src, arcname=arcname)

    return validate_skill_zip(out_path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build and validate the Gemini Enterprise Skill zip package."
    )
    parser.add_argument(
        "--skill-dir",
        type=Path,
        default=DEFAULT_SKILL_DIR,
        help="Path to the canonical skill directory.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT_PATH,
        help="Output zip path (default: dist/document-validator-ge-skill.zip).",
    )
    args = parser.parse_args()

    summary = build_skill_zip(args.skill_dir, args.out)
    print(
        f"[OK] Built {summary['zip_path']} "
        f"({summary['file_count']} files, "
        f"{summary['compressed_bytes']:,} bytes compressed / "
        f"{summary['uncompressed_bytes']:,} bytes uncompressed)"
    )
    for f in summary["files"]:
        print(f"  - {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
