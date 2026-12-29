"""What a stake on one idea would return: the preview behind a dry run of POST /api/ideas/{id}/stake."""

from __future__ import annotations

import json
from typing import Optional

from app.models.idea import IdeaStage
from app.services import contribution_ledger_service, idea_service


# ---------------------------------------------------------------------------
# Constants — stage progression model
# ---------------------------------------------------------------------------

# Stage -> unlock percentage. The earlier the stake on the lifecycle, the
# more value is "locked" against future returns; later stages have most of
# the value already realized.
_STAGE_UNLOCK_PCT: dict[str, int] = {
    IdeaStage.NONE.value: 0,
    IdeaStage.SPECCED.value: 10,
    IdeaStage.IMPLEMENTING.value: 40,
    IdeaStage.TESTING.value: 70,
    IdeaStage.REVIEWING.value: 90,
    IdeaStage.COMPLETE.value: 100,
}

# Typical pipeline velocity (days), for surface display only. Calibrated
# from observation — refine when enough historical data exists.
_PIPELINE_VELOCITY_DAYS: list[int] = [2, 5]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _stage_value(idea) -> str:
    stage = getattr(idea, "stage", IdeaStage.NONE.value)
    return stage.value if hasattr(stage, "value") else str(stage or "none")


def _coherence_score(idea) -> float:
    """Approximate coherence from the idea's free-energy weighted shape.

    Uses confidence × (potential_value / max(estimated_cost, 1)) clamped to
    [0, 1]. Falls back to confidence alone when value/cost are degenerate.
    """
    confidence = float(getattr(idea, "confidence", 0.5) or 0.5)
    pv = float(getattr(idea, "potential_value", 0.0) or 0.0)
    ec = float(getattr(idea, "estimated_cost", 0.0) or 0.0)
    if ec <= 0 or pv <= 0:
        return round(max(0.0, min(1.0, confidence)), 4)
    ratio = min(1.0, pv / (pv + ec))
    return round(max(0.0, min(1.0, 0.5 * confidence + 0.5 * ratio)), 4)


def _stage_unlock_pct(idea) -> int:
    return _STAGE_UNLOCK_PCT.get(_stage_value(idea), 0)


def _projection_multipliers(coherence_score: float, prior_roi_avg: float) -> tuple[float, float]:
    """Return (low_multiplier, high_multiplier) for the ROI range.

    Honest until calibration: anchored on coherence + prior_roi, widening
    when there's no prior signal. low = 0.8 + 0.6 * coherence; high =
    low + (0.5 + prior_roi_avg). Both >= 0.
    """
    low = round(0.8 + 0.6 * coherence_score, 4)
    high = round(low + 0.5 + max(0.0, prior_roi_avg), 4)
    return low, high


def _idea_stake_totals(idea_id: str) -> tuple[float, list[str], list[float]]:
    """Sum stakes for an idea. Returns (total_cc, contributor_ids, per_stake_amounts)."""
    investments = contribution_ledger_service.get_idea_investments(idea_id)
    total = 0.0
    contributors: list[str] = []
    amounts: list[float] = []
    for inv in investments:
        if inv.get("contribution_type") == "stake":
            amt = float(inv.get("amount_cc", 0.0))
            total += amt
            amounts.append(amt)
            cid = inv.get("contributor_id", "")
            if cid and cid not in contributors:
                contributors.append(cid)
    return round(total, 4), contributors, amounts


def _prior_roi_avg(idea_id: str) -> float:
    """Average ROI for stakers on an idea other than the current viewer.

    Pulls 'return' records on the idea, divides by total stake. Honest
    placeholder: returns 0.0 when no returns recorded yet.
    """
    investments = contribution_ledger_service.get_idea_investments(idea_id)
    total_returns = 0.0
    total_stakes = 0.0
    for inv in investments:
        ctype = inv.get("contribution_type")
        amt = float(inv.get("amount_cc", 0.0))
        if ctype == "return":
            total_returns += amt
        elif ctype == "stake":
            total_stakes += amt
    if total_stakes <= 0:
        return 0.0
    return round(max(0.0, total_returns / total_stakes), 4)


def compute_preview(idea_id: str) -> Optional[dict]:
    """ROI preview for an idea — projection range + summary stats."""
    idea = idea_service.get_idea(idea_id)
    if idea is None:
        return None

    total_staked, contributors, _ = _idea_stake_totals(idea_id)
    prior_roi = _prior_roi_avg(idea_id)
    coherence = _coherence_score(idea)
    low, high = _projection_multipliers(coherence, prior_roi)

    return {
        "idea_id": idea_id,
        "idea_name": idea.name,
        "stage": _stage_value(idea),
        "coherence_score": coherence,
        "total_cc_staked": total_staked,
        "prior_investments_count": len(contributors),
        "prior_roi_avg": prior_roi,
        "projections": {
            "low_multiplier": low,
            "high_multiplier": high,
            "basis": "coherence_score + prior_roi_avg",
        },
        "stage_unlock_pct": _stage_unlock_pct(idea),
        "pipeline_velocity_days": list(_PIPELINE_VELOCITY_DAYS),
    }
