"""Entity-view attribution: writing a view is a contribution, looking at one is not."""

from __future__ import annotations

import json
import uuid

from fastapi.testclient import TestClient
import pytest

from app.main import app


client = TestClient(app)


def _entity_id(prefix: str = "lc-attribution") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _post_translation(entity_id: str, author_id: str) -> dict:
    response = client.post(
        "/api/translations",
        json={
            "entity_type": "concept",
            "entity_id": entity_id,
            "lang": "en",
            "content_title": f"Title {entity_id}",
            "content_description": "A contributed content view.",
            "content_markdown": "# Contributed\n\nThis view was edited through the API.",
            "author_type": "original_human",
            "author_id": author_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_translation_write_records_source_contribution():
    author_id = f"author-{uuid.uuid4().hex[:8]}"
    entity_id = _entity_id()

    body = _post_translation(entity_id, author_id)

    assert body["source_contribution_id"].startswith("clr_")

    ledger = client.get(f"/api/contributions/ledger/{author_id}").json()
    matching = [
        rec for rec in ledger["history"]
        if rec["id"] == body["source_contribution_id"]
    ]
    assert matching
    metadata = json.loads(matching[0]["metadata_json"])
    assert matching[0]["contribution_type"] == "content_view"
    assert metadata["entity_type"] == "concept"
    assert metadata["entity_id"] == entity_id
    assert metadata["view_id"] == body["id"]
    assert metadata["content_hash"] == body["content_hash"]


def test_concept_view_endpoint_records_source_contribution():
    concept_id = _entity_id("lc-concept-view")
    author_id = f"concept-author-{uuid.uuid4().hex[:8]}"
    create = client.post(
        "/api/graph/nodes",
        json={
            "id": concept_id,
            "type": "concept",
            "name": "Concept view test",
            "description": "Base description",
        },
    )
    assert create.status_code == 200, create.text

    response = client.post(
        f"/api/concepts/{concept_id}/views",
        json={
            "lang": "en",
            "content_title": "Attributed concept title",
            "content_description": "Attributed concept description",
            "content_markdown": "# Attributed concept",
            "author_type": "original_human",
            "author_id": author_id,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source_contribution_id"].startswith("clr_")


def test_idea_detail_projects_canonical_content_view():
    idea_id = f"idea-attribution-{uuid.uuid4().hex[:8]}"
    author_id = f"idea-author-{uuid.uuid4().hex[:8]}"
    create = client.post(
        "/api/ideas",
        json={
            "id": idea_id,
            "name": "Base idea title",
            "description": "Base idea description",
            "potential_value": 10,
            "estimated_cost": 2,
        },
    )
    assert create.status_code == 201, create.text

    view = client.post(
        f"/api/entity-views/idea/{idea_id}",
        json={
            "lang": "en",
            "content_title": "Projected idea title",
            "content_description": "Projected idea description",
            "content_markdown": "# Projected idea",
            "author_type": "original_human",
            "author_id": author_id,
        },
    )
    assert view.status_code == 200, view.text
    assert view.json()["source_contribution_id"].startswith("clr_")

    detail = client.get(f"/api/ideas/{idea_id}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["name"] == "Projected idea title"
    assert body["description"] == "Projected idea description"
    assert body["content_markdown"] == "# Projected idea"


def _ledger(author_id: str) -> list[dict]:
    return client.get(f"/api/contributions/ledger/{author_id}").json()["history"]


@pytest.mark.parametrize(
    ("entity_type", "asset_id", "source_page"),
    [
        ("page", "page:{id}", "/{id}"),
        ("concept", "{id}", "/vision/{id}"),
        ("asset", "{id}", "https://www.npmjs.com/package/{id}"),
    ],
)
def test_a_view_is_kept_and_earns_nobody_anything(
    entity_type: str, asset_id: str, source_page: str,
):
    entity_id = _entity_id("lc-viewed")
    author_id = f"author-{uuid.uuid4().hex[:8]}"
    viewer_id = f"viewer-{uuid.uuid4().hex[:8]}"
    view = client.post(
        f"/api/entity-views/{entity_type}/{entity_id}",
        json={
            "lang": "en",
            "content_title": "Written by a person",
            "content_description": "A contributed view",
            "content_markdown": "## Body",
            "author_type": "original_human",
            "author_id": author_id,
        },
    )
    assert view.status_code == 200, view.text
    before = _ledger(author_id)
    assert [row["contribution_type"] for row in before] == ["content_view"]

    asset = asset_id.format(id=entity_id)
    ping = client.post(
        "/api/views/ping",
        json={
            "asset_id": asset,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "source_page": source_page.format(id=entity_id),
        },
        headers={"X-Contributor-Id": viewer_id},
    )
    assert ping.status_code == 200, ping.text
    assert ping.json()["ok"] is True
    assert ping.json()["event_id"]

    seen = client.get(f"/api/views/contributor/{viewer_id}").json()
    assert [row["asset_id"] for row in seen] == [asset]
    assert _ledger(author_id) == before
    assert _ledger(viewer_id) == []
