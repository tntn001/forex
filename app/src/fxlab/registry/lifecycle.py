"""Strategy version lifecycle (FR-71, FR-72, FR-73, section 9).

Draft -G1-> Validated -G2,G3,G4-> ParityPassed -> DemoForward -G5,G6-> Approved -> Live
Live <-> Suspended; any state except Live -> Retired (terminal).

Steps that put a version in front of real money or sign it off are human-only and must
come from the UI with a reason (FR-72); the CLI and automation are refused.
"""

from __future__ import annotations

from enum import StrEnum


class State(StrEnum):
    DRAFT = "Draft"
    VALIDATED = "Validated"
    PARITY_PASSED = "ParityPassed"
    DEMO_FORWARD = "DemoForward"
    APPROVED = "Approved"
    LIVE = "Live"
    SUSPENDED = "Suspended"
    RETIRED = "Retired"


class Gate(StrEnum):
    G1 = "G-1"
    G2 = "G-2"
    G3 = "G-3"
    G4 = "G-4"
    G5 = "G-5"


class Channel(StrEnum):
    CLI = "cli"
    UI = "ui"


class TransitionError(Exception):
    """The requested state change is not allowed."""


# target state -> (allowed sources, gates whose latest result must pass, human-only)
_RULES: dict[State, tuple[frozenset[State], tuple[Gate, ...], bool]] = {
    State.VALIDATED: (frozenset({State.DRAFT}), (Gate.G1,), False),
    State.PARITY_PASSED: (frozenset({State.VALIDATED}), (Gate.G2, Gate.G3, Gate.G4), False),
    State.DEMO_FORWARD: (frozenset({State.PARITY_PASSED}), (), False),
    State.APPROVED: (frozenset({State.DEMO_FORWARD}), (Gate.G5,), True),  # G-6 is the human
    State.LIVE: (frozenset({State.APPROVED, State.SUSPENDED}), (), True),
    State.SUSPENDED: (frozenset({State.LIVE}), (), False),
    State.RETIRED: (frozenset(State) - {State.LIVE, State.RETIRED}, (), False),
}

# The forward path `promote` follows.
NEXT: dict[State, State] = {
    State.DRAFT: State.VALIDATED,
    State.VALIDATED: State.PARITY_PASSED,
    State.PARITY_PASSED: State.DEMO_FORWARD,
    State.DEMO_FORWARD: State.APPROVED,
    State.APPROVED: State.LIVE,
}


def required_gates(target: State) -> tuple[Gate, ...]:
    return _RULES[target][1] if target in _RULES else ()


def is_human_only(target: State) -> bool:
    """FR-72: whether reaching ``target`` is a person's step in the UI, with a reason."""
    return target in _RULES and _RULES[target][2]


def needs_reason(target: State) -> bool:
    return is_human_only(target) or target in {State.SUSPENDED, State.RETIRED}


def check_transition(
    source: State,
    target: State,
    *,
    channel: Channel,
    reason: str | None,
    passed_gates: frozenset[Gate],
) -> None:
    """Raise TransitionError unless ``source -> target`` is allowed now."""
    rule = _RULES.get(target)
    if rule is None or source not in rule[0]:
        raise TransitionError(f"{source} -> {target} is not a valid lifecycle step")
    _sources, gates, human_only = rule
    missing = [g.value for g in gates if g not in passed_gates]
    if missing:
        raise TransitionError(f"{source} -> {target} needs passed gates: {', '.join(missing)}")
    if human_only and channel is not Channel.UI:
        raise TransitionError(f"{source} -> {target} is done by a person in the UI (FR-72)")
    if needs_reason(target) and not (reason or "").strip():
        raise TransitionError(f"{source} -> {target} needs a reason")
