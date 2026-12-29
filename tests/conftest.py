# tests/conftest.py
from pathlib import Path
import pytest


@pytest.fixture
def skill_dir(tmp_path: Path) -> Path:
    """Temporary skill directory with scripts/ and references/ subdirs."""
    d = tmp_path / "skill"
    (d / "scripts").mkdir(parents=True)
    (d / "references").mkdir()
    return d
