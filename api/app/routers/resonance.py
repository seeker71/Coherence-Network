"""Resonance router — structural cross-domain concept attraction endpoints.

Exposes the Concept Resonance Kernel (CRK) over the idea graph.
Unlike the /ideas/{id}/concept-resonance endpoint (keyword overlap),
this endpoint uses harmonic structural similarity to surface connections
between ideas from different domains that solve analogous problems.

Endpoint:
    GET /api/resonance/ideas/{idea_id}   — CRK-ranked resonances for one idea
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from typing import Optional

from app.services import idea_service
from app.services import idea_resonance_service as resonance_svc
from app.services.locale_projection import DEFAULT_LOCALE, SUPPORTED_LOCALES, resolve_caller_lang
from app.services import translation_cache_service as _tcache

router = APIRouter()


# ── Response models ───────────────────────────────────────────────────────────

class ResonancePairOut(BaseModel):
    idea_id_a: str
    name_a: str
    domain_a: list[str]
    idea_id_b: str
    name_b: str
    domain_b: list[str]
    crk_score: float = Field(ge=0.0, le=1.0)
    ot_distance: float = Field(ge=0.0)
    coherence: float = Field(ge=0.0, le=1.0)
    d_codex: float = Field(ge=0.0, le=1.0)
    cross_domain: bool
    strong: bool
    discovered_at: str


class ResonanceForIdeaResponse(BaseModel):
    idea_id: str
    name: str
    domain: list[str]
    matches: list[ResonancePairOut]
    total: int
    algorithm: str = "CRK+OT-phi"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _idea_to_dict(idea) -> dict:
    """Convert Idea model or dict to plain dict for the resonance service."""
    if isinstance(idea, dict):
        return idea
    return {
        "id": idea.id,
        "name": idea.name,
        "description": idea.description,
        "tags": getattr(idea, "tags", []) or [],
        "interfaces": getattr(idea, "interfaces", []) or [],
    }


def _pair_to_out(
    pair: "resonance_svc.ResonancePair",
    lang: str | None = None,
    canon: dict | None = None,
) -> ResonancePairOut:
    name_a = pair.name_a
    name_b = pair.name_b
    if lang and lang in SUPPORTED_LOCALES and lang != DEFAULT_LOCALE:
        # ``canon`` is the listing's canonical views fetched in ONE batched query
        # by the caller (collecting every pair's a+b idea_id), so a page of pairs
        # is one SELECT instead of two-per-pair. Each lookup resolves to the SAME
        # record the per-idea canonical_view returned; when no batch is supplied
        # (other callers) fall back to the per-idea query, identical behavior.
        if canon is None:
            view_a = _tcache.canonical_view("idea", pair.idea_id_a, lang)
            view_b = _tcache.canonical_view("idea", pair.idea_id_b, lang)
        else:
            view_a = canon.get(pair.idea_id_a)
            view_b = canon.get(pair.idea_id_b)
        if view_a and view_a.content_title:
            name_a = view_a.content_title
        if view_b and view_b.content_title:
            name_b = view_b.content_title
    return ResonancePairOut(
        idea_id_a=pair.idea_id_a,
        name_a=name_a,
        domain_a=pair.domain_a,
        idea_id_b=pair.idea_id_b,
        name_b=name_b,
        domain_b=pair.domain_b,
        crk_score=pair.crk_score,
        ot_distance=pair.ot_distance,
        coherence=pair.coherence,
        d_codex=pair.d_codex,
        cross_domain=pair.cross_domain,
        strong=pair.strong,
        discovered_at=pair.discovered_at,
    )


def _all_ideas_as_dicts() -> list[dict]:
    """Load all ideas as plain dicts (suitable for the resonance service)."""
    portfolio = idea_service.list_ideas(limit=500, offset=0, read_only_guard=True)
    return [_idea_to_dict(item) for item in (portfolio.ideas if hasattr(portfolio, "ideas") else [])]


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/resonance/ideas/{idea_id}", response_model=ResonanceForIdeaResponse, summary="Return ideas that resonate structurally with the given idea")
async def get_resonance_for_idea(
    request: Request,
    idea_id: str,
    limit: int = Query(10, ge=1, le=50),
    min_coherence: float = Query(0.0, ge=0.0, le=1.0),
    cross_domain_only: bool = Query(False, description="Return only cross-domain resonances"),
    lang: str | None = Query(None, description="Target language. Idea name and match names render in this locale when views exist."),
) -> ResonanceForIdeaResponse:
    """Return ideas that resonate structurally with the given idea.

    Uses CRK (Concept Resonance Kernel) — not keyword overlap.
    Cross-domain resonances are scored with a lower threshold to surface
    surprising connections between biology, software, physics, etc.
    """
    target_lang = resolve_caller_lang(request, lang)
    source_raw = idea_service.get_idea(idea_id)
    if source_raw is None:
        from app.services.localized_errors import localize
        raise HTTPException(status_code=404, detail=localize("idea_not_found", target_lang, id=idea_id))

    source_dict = _idea_to_dict(source_raw)
    all_ideas = _all_ideas_as_dicts()

    matches = resonance_svc.find_resonant_ideas(
        source_idea=source_dict,
        all_ideas=all_ideas,
        limit=limit,
        min_coherence=min_coherence,
        cross_domain_only=cross_domain_only,
    )

    domain = resonance_svc._infer_domains(
        source_dict.get("tags", []),
        source_dict.get("interfaces", []),
    )

    source_name = source_dict.get("name", idea_id)
    canon = None
    if target_lang and target_lang in SUPPORTED_LOCALES and target_lang != DEFAULT_LOCALE:
        # One batched canonical-view query over the source idea plus every
        # match pair's a+b idea_id, instead of one SELECT for the source name
        # and two per match (the N+1 _pair_to_out otherwise fired per match).
        _ids = [idea_id] + [pid for p in matches for pid in (p.idea_id_a, p.idea_id_b) if pid]
        canon = _tcache.canonical_views("idea", _ids, target_lang)
        src_view = canon.get(idea_id)
        if src_view and src_view.content_title:
            source_name = src_view.content_title

    return ResonanceForIdeaResponse(
        idea_id=idea_id,
        name=source_name,
        domain=domain,
        matches=[_pair_to_out(p, target_lang, canon) for p in matches],
        total=len(matches),
    )
