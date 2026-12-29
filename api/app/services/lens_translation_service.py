"""Idea lens translations — spec-181 style responses, cache, and ROI counters."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from app.services import belief_service, idea_service, translate_service


def _source_hash(name: str, description: str, tags: list[str]) -> str:
    raw = f"{name}|{description}|{','.join(sorted(tags))}".encode()
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


# (idea_id, lens_id, source_hash) -> payload
_translation_cache: dict[tuple[str, str, str], dict[str, Any]] = {}
_source_snapshot_cache: dict[str, tuple[str, str, list[str]]] = {}

_roi: dict[str, Any] = {
    "total_translations_generated": 0,
    "unique_ideas_translated": set(),
    "unique_contributors_used_lens": set(),
    "lens_view_counts": {},  # lens_id -> int
}


def _bump_roi(lens_id: str, idea_id: str, contributor_id: str | None) -> None:
    _roi["total_translations_generated"] = int(_roi["total_translations_generated"]) + 1
    _roi["unique_ideas_translated"].add(idea_id)
    if contributor_id:
        _roi["unique_contributors_used_lens"].add(contributor_id)
    vc = _roi["lens_view_counts"]
    vc[lens_id] = int(vc.get(lens_id, 0)) + 1


def build_lens_public_dict(lens_id: str, meta: dict[str, Any]) -> dict[str, Any]:
    """Shape for GET /api/lenses and GET /api/lenses/{id}."""
    axes = meta.get("archetype_axes")
    if not axes:
        axes = translate_service.get_lens_belief_vector(lens_id)
    return {
        "lens_id": lens_id,
        "name": meta.get("display_name") or lens_id.replace("_", " ").title(),
        "description": meta.get("description", ""),
        "archetype_axes": axes,
        "is_builtin": meta.get("category") != "custom",
        "created_at": meta.get("created_at") or "2026-01-01T00:00:00Z",
    }


def _resolve_idea_fields(idea_id: str) -> tuple[str, str, list[str]] | None:
    idea = idea_service.get_idea(idea_id)
    if idea is not None:
        name = getattr(idea, "name", None) or idea_id
        desc = getattr(idea, "description", None) or ""
        tags: list[str] = []
        if hasattr(idea, "tags") and idea.tags:
            tags = list(idea.tags)
        elif hasattr(idea, "idea") and getattr(idea.idea, "tags", None):
            tags = list(idea.idea.tags)
        snapshot = (name, desc, tags)
        _source_snapshot_cache[idea_id] = snapshot
        return snapshot
    return _source_snapshot_cache.get(idea_id)


def build_idea_translation(
    idea_id: str,
    lens_id: str,
    *,
    contributor_id: str | None = None,
    force_regenerate: bool = False,
    record_roi: bool = True,
) -> dict[str, Any] | None:
    """Return spec-181 IdeaTranslation-shaped dict or None if idea missing."""
    if translate_service.get_lens_meta(lens_id) is None:
        return None

    fields = _resolve_idea_fields(idea_id)
    if fields is None:
        return None
    name, desc, tags = fields
    sh = _source_hash(name, desc, tags)
    cache_key = (idea_id, lens_id, sh)
    if not force_regenerate and cache_key in _translation_cache:
        cached = dict(_translation_cache[cache_key])
        cached["cached"] = True
        if contributor_id:
            cached["resonance_delta"] = _resonance_delta_for(contributor_id, lens_id)
        if record_roi:
            _bump_roi(lens_id, idea_id, contributor_id)
        return cached

    base = translate_service.translate_idea(idea_id, name, desc, tags, lens_id)
    emphasis = translate_service.build_emphasis_tags(name, desc, tags, lens_id)
    risk, opp = translate_service.build_risk_opportunity_framing(name, lens_id)
    translated_summary = base.get("summary", "")
    resonance: float | None = None
    if contributor_id:
        resonance = _resonance_delta_for(contributor_id, lens_id)

    payload = {
        "idea_id": idea_id,
        "lens_id": lens_id,
        "original_name": name,
        "translated_summary": translated_summary,
        "emphasis": emphasis,
        "risk_framing": risk,
        "opportunity_framing": opp,
        "resonance_delta": resonance,
        "cached": False,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_hash": sh,
        "spec_ref": "spec-181",
        "bridging_concepts": base.get("bridging_concepts", []),
        "lens_description": base.get("lens_description"),
    }
    _translation_cache[cache_key] = dict(payload)
    if record_roi:
        _bump_roi(lens_id, idea_id, contributor_id)
    return payload


def _resonance_delta_for(contributor_id: str, lens_id: str) -> float:
    try:
        prof = belief_service.get_belief_profile(contributor_id)
        return translate_service.compute_belief_resonance_delta(prof.worldview_axes, lens_id)
    except Exception:
        return 0.0
