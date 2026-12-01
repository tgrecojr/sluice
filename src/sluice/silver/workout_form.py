"""Running-form bounds shared by the range checks of the three Garmin grains.

The bounds are wide on purpose: they page on a unit or format change, not on an unusual
run. Every bound is inclusive, and a null value is never out of range.
"""

from __future__ import annotations

CADENCE_SPM = (0, 300)
STRIDE_LENGTH_CM = (0, 500)
GROUND_CONTACT_TIME_MS = (0, 2000)
PERCENT = (0, 100)
VERTICAL_OSCILLATION_CM = (0, 50)
STEP_SPEED_LOSS_CMPS = (0, 500)
STEP_SPEED_LOSS_MPS = (0, 5)


def outside_clauses(bounds: dict[str, tuple[float, float]]) -> list[str]:
    """One SQL predicate per column, true for a non-null value outside its bound."""
    return [
        f"({col} IS NOT NULL AND ({col} < {lo} OR {col} > {hi}))"
        for col, (lo, hi) in bounds.items()
    ]
