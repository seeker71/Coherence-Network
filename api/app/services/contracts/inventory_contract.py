"""Service contract for the unified inventory service."""

from __future__ import annotations
import logging
from app.services.service_contract import IService, ServiceRef, ServiceSpec

logger = logging.getLogger("coherence.contracts.inventory")


class InventoryServiceContract:
    """Contract wrapper for app.services.inventory_service.

    The inventory service has the most dependencies — it aggregates data from
    ideas, specs, agents, runtime, commit evidence, route registry, and
    value lineage services.
    """

    def get_service_spec(self) -> ServiceSpec:
        return ServiceSpec(
            id="coherence.inventory",
            name="Unified Inventory Service",
            version="1.0.0",
            description=(
                "Aggregates ideas, specs, implementations, and usage into a unified "
                "inventory with system lineage, flow analysis, ROI computation, "
                "traceability gap detection, and idea cards."
            ),
            capabilities=[
                "build_system_lineage_inventory",
                "build_commit_evidence_inventory",
                "build_spec_process_implementation_validation_flow",
                "build_idea_cards_feed",
            ],
            dependencies=[
                ServiceRef(service_id="coherence.idea", required=True),
                ServiceRef(service_id="coherence.agent", required=True),
                ServiceRef(service_id="coherence.runtime", required=True),
            ],
            endpoints=[
                "GET /api/inventory/system-lineage",
                "GET /api/inventory/routes/canonical",
                "GET /api/inventory/flow",
                "GET /api/inventory/commit-evidence",
                "POST /api/inventory/commit-evidence",
            ],
            health_checks=["inventory_lineage_probe"],
        )

    async def initialize_async(self) -> None:
        """No async initialization needed."""
        pass

    def health_check(self) -> dict[str, bool]:
        try:
            from app.services import inventory_service
            result = inventory_service.build_system_lineage_inventory()
            return {"inventory_lineage_probe": isinstance(result, dict)}
        except Exception as exc:
            logger.warning("Inventory health check failed: %s", exc)
            return {"inventory_lineage_probe": False}
