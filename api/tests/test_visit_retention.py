"""What visits leave behind goes after a few days; what belongs to a contributor stays."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.models.graph import Node
from app.services import unified_db, visit_retention_service
from app.services.read_tracking_service import AssetViewEvent


def test_old_visits_and_views_go_unless_they_are_someones():
    now = datetime.now(timezone.utc)
    tag = uuid4().hex[:8]
    ages = {"old": now - timedelta(days=4), "new": now - timedelta(days=2)}
    unified_db.ensure_schema()
    with unified_db.session() as session:
        for name, at in ages.items():
            for owner in (None, "someone"):
                key = f"{tag}-{name}-{owner}"
                session.add(AssetViewEvent(id=key, asset_id="a", contributor_id=owner, created_at=at.replace(tzinfo=None)))
                session.add(Node(id=f"anonymous-meeting:{key}", type="event", name=key, created_at=at, updated_at=at,
                                 properties={"folded_into_contributor_id": owner}))
        session.add(Node(id=f"event:{tag}", type="event", name="a gathering", created_at=ages["old"], updated_at=ages["old"]))

    removed = visit_retention_service.trim(3)

    assert removed["visits"] >= 1 and removed["views"] >= 1
    with unified_db.session() as session:
        views = {row.id for row in session.query(AssetViewEvent).filter(AssetViewEvent.id.startswith(tag))}
        nodes = {row.name for row in session.query(Node).filter(Node.id.contains(tag))}
    assert views == {f"{tag}-old-someone", f"{tag}-new-None", f"{tag}-new-someone"}
    assert nodes == views | {"a gathering"}
