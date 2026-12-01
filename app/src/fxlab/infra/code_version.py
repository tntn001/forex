"""Code version for traceability (NFR-03): package version plus git commit when available."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import fxlab

BUILD_INFO_NAME = "build_info.json"


@dataclass(frozen=True, slots=True)
class CodeVersion:
    package: str
    commit: str | None
    dirty: bool

    def __str__(self) -> str:
        if self.commit is None:
            return self.package
        return f"{self.package}+{self.commit[:12]}{'.dirty' if self.dirty else ''}"


def _git(repo: Path, *args: str) -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [git, "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def _build_info(path: Path) -> CodeVersion | None:
    """The commit a release build was made from (written by tools/build-release.ps1)."""
    try:
        info = json.loads(path.read_text(encoding="utf-8-sig"))  # PowerShell 5 writes a BOM
        return CodeVersion(fxlab.__version__, str(info["commit"]), bool(info["dirty"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def get_code_version(repo: Path | None = None, build_info: Path | None = None) -> CodeVersion:
    """From git in a source checkout; from ``build_info.json`` in a packaged release."""
    package_dir = Path(fxlab.__file__).resolve().parent
    repo = repo or package_dir
    commit = _git(repo, "rev-parse", "HEAD")
    if commit is None:
        built = _build_info(build_info or package_dir / BUILD_INFO_NAME)
        if built is not None:
            return built
    dirty = bool(_git(repo, "status", "--porcelain")) if commit else False
    return CodeVersion(package=fxlab.__version__, commit=commit, dirty=dirty)
