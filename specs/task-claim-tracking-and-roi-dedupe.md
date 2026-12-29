---
idea_id: value-attribution
status: done
source:
  - file: api/app/services/agent_service_crud.py
    symbols: [_claim_running_task(), update_task()]
requirements:
  - "Task updates to `running` record claim ownership (`claimed_by`, `claimed_at`)."
  - "Starting a task already claimed by another worker returns `409` conflict."
done_when:
  - "Task updates to `running` record claim ownership (`claimed_by`, `claimed_at`)."
  - "Starting a task already claimed by another worker returns `409` conflict."
  - 'symbol_in_file("api/app/services/agent_service_crud.py", "_claim_running_task")'
  - 'pytest_passes("api/tests/test_agent_task_claims.py")'
test: "python3 -m pytest api/tests/test_agent_task_claims.py -x -v"
constraints:
  - "changes scoped to listed files only"
  - "no schema migrations without explicit approval"
---

> **Parent idea**: [value-attribution](../ideas/value-attribution.md)
> **Source**: [`api/app/services/agent_service_crud.py`](../api/app/services/agent_service_crud.py)

# Task Claim Tracking

## Purpose

Task Claim Tracking — see `idea_id: value-attribution` for parent context. Detailed shape carried in this spec's structured frontmatter (source: + requirements + done_when + test).

## Goal
Prevent parallel contributors/agents from working the same task at the same time. Track who started a task.

## Requirements
- [x] Task updates to `running` record claim ownership (`claimed_by`, `claimed_at`).
- [x] Starting a task already claimed by another worker returns `409` conflict.
- [x] The worker that holds the claim can report on the task again.


## Research Inputs

- Codebase analysis of existing implementation
- Related specs: none

## Task Card

```yaml
goal: Implement the functionality described in this spec
files_allowed:
  - # TBD — determine from implementation
done_when:
  - Task updates to `running` record claim ownership (`claimed_by`, `claimed_at`).
  - Starting a task already claimed by another worker returns `409` conflict.
commands:
  - python3 -m pytest api/tests/test_agent_task_claims.py -x -v
constraints:
  - changes scoped to listed files only
  - no schema migrations without explicit approval
```

## Files To Modify (Allowed)
- `specs/task-claim-tracking-and-roi-dedupe.md`
- `api/app/models/agent.py`
- `api/app/services/agent_service.py`
- `api/tests/test_agent_task_claims.py`
- `docs/system_audit/commit_evidence_2026-02-16_task-claim-tracking-roi-dedupe.json`

## Validation
```bash
cd api && pytest -q tests/test_agent_task_claims.py tests/test_contributions.py
```

## Failure and Retry Behavior

- **Invalid input**: Return 422 with field-level validation errors.
- **Resource not found**: Return 404 with descriptive message.
- **Database unavailable**: Return 503; client should retry with exponential backoff (initial 1s, max 30s).
- **Concurrent modification**: Last write wins; no optimistic locking required for MVP.
- **Timeout**: Operations exceeding 30s return 504; safe to retry.

## Risks and Known Gaps

- **No auth gate**: Endpoints unprotected until C1 auth middleware applied.
- **No rate limiting**: Subject to abuse until M1 rate limiter active.
- **Single-node only**: No distributed locking; concurrent access may race.
- **Follow-up**: Review coverage and add missing edge-case tests.

## Acceptance Tests

See `api/tests/test_agent_task_claims.py` for test cases covering this spec's requirements.


## Verification

```bash
python3 -m pytest api/tests/test_agent_task_claims.py -x -v
```

## Known Gaps and Follow-up Tasks

- No known gaps at time of writing.
- Follow-up: review after initial implementation for completeness.

## Out of Scope

- None.

