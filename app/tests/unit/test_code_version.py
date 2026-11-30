from __future__ import annotations

from pathlib import Path

import pytest

import fxlab
from fxlab.infra.code_version import CodeVersion, get_code_version


def test_str_formats() -> None:
    assert str(CodeVersion("0.1.0", None, dirty=False)) == "0.1.0"
    assert str(CodeVersion("0.1.0", "a" * 40, dirty=False)) == "0.1.0+aaaaaaaaaaaa"
    assert str(CodeVersion("0.1.0", "a" * 40, dirty=True)) == "0.1.0+aaaaaaaaaaaa.dirty"


def test_outside_git_repo(tmp_path: Path) -> None:
    version = get_code_version(tmp_path)
    assert version.package == fxlab.__version__
    assert version.commit is None
    assert version.dirty is False


def test_without_git_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fxlab.infra.code_version.shutil.which", lambda _name: None)
    assert get_code_version().commit is None
