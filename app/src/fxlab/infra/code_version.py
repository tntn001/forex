"""Code version for traceability (NFR-03): package version plus git commit when available."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import fxlab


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


def get_code_version(repo: Path | None = None) -> CodeVersion:
    repo = repo or Path(fxlab.__file__).resolve().parent
    commit = _git(repo, "rev-parse", "HEAD")
    dirty = bool(_git(repo, "status", "--porcelain")) if commit else False
    return CodeVersion(package=fxlab.__version__, commit=commit, dirty=dirty)
