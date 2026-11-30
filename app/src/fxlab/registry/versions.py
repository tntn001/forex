"""Identity of a strategy version (FR-70): configuration hash, semantic version, magic number."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from fxlab.registry.lifecycle import State

# The template EA (M7) must be at least this version to run an exported configuration.
EA_MIN_VERSION = "1.0.0"
_MAGIC_BASE = 230_000_000  # RK-11: magic numbers of FX Lab EAs live in [base, base + 1e6)


def config_hash(family: str, symbol: str, params: Mapping[str, float]) -> str:
    """Hash of what defines the strategy's trading; equal hashes trade identically."""
    text = json.dumps(
        {"family": family, "symbol": symbol, "params": {k: float(v) for k, v in params.items()}},
        sort_keys=True,
    )
    return hashlib.sha256(text.encode()).hexdigest()


def next_semver(existing: Iterable[str]) -> str:
    """1.0.0 for the first version of a (family, symbol), else the next minor version."""
    versions = [tuple(int(p) for p in v.split(".")) for v in existing]
    if not versions:
        return "1.0.0"
    major, minor, _ = max(versions)
    return f"{major}.{minor + 1}.0"


def magic_number(family: str, symbol: str) -> int:
    """RK-11: one stable magic number per (strategy family, symbol)."""
    digest = hashlib.sha256(f"{family}:{symbol}".encode()).digest()
    return _MAGIC_BASE + int.from_bytes(digest[:4], "big") % 1_000_000


@dataclass(frozen=True, slots=True)
class StrategyVersion:
    id: int
    family: str
    symbol: str
    semver: str
    params: dict[str, float]
    config_hash: str
    snapshot_id: int
    study_id: int
    code_version: str
    ea_min_version: str
    state: State
    created_at: datetime

    @property
    def strategy_id(self) -> str:
        return f"{self.family}_{self.symbol}".lower()
