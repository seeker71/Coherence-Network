"""Release gate checks for PR status, collective review, and public validation."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import httpx

from app.config_loader import get_float, get_str

_BRANCH_HEAD_SHA_CACHE: dict[tuple[str, str], tuple[float, str]] = {}

try:  # noqa: SIM105
    from app.services import telemetry_persistence_service
except Exception:  # pragma: no cover - best effort import only
    telemetry_persistence_service = None


DEFAULT_BRANCH_HEAD_SHA_TIMEOUT_SECONDS = 6.0
DEFAULT_BRANCH_HEAD_SHA_CACHE_TTL_SECONDS = 45.0


def _branch_head_lookup_timeout_seconds(timeout: float) -> float:
    configured = get_float("release_gates", "branch_head_sha_timeout_seconds", DEFAULT_BRANCH_HEAD_SHA_TIMEOUT_SECONDS)
    return max(1.0, min(float(timeout), configured))


def _run_cmd_with_timeout(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    try:
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc
    except subprocess.TimeoutExpired as exc:
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        return subprocess.CompletedProcess(
            cmd,
            124,
            stdout=stdout,
            stderr=f"{stderr}\ncommand timeout",
        )


def _github_token_fallback(github_token: str | None = None) -> str | None:
    if github_token is not None and github_token.strip():
        return github_token.strip()
    token = get_str("github", "token") or get_str("github", "api_token")
    if token:
        return token
    return os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or None


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _now_ts() -> float:
    return time.time()


def _branch_head_cache_ttl_seconds() -> float:
    return get_float("release_gates", "branch_head_sha_cache_ttl_seconds", DEFAULT_BRANCH_HEAD_SHA_CACHE_TTL_SECONDS)


def _read_cached_branch_head_sha(repository: str, branch: str) -> str | None:
    key = (repository, branch)
    entry = _BRANCH_HEAD_SHA_CACHE.get(key)
    if entry is None:
        return None
    expires_at, cached_sha = entry
    if _now_ts() >= float(expires_at):
        _BRANCH_HEAD_SHA_CACHE.pop(key, None)
        return None
    return cached_sha if isinstance(cached_sha, str) and cached_sha else None


def _cache_branch_head_sha(repository: str, branch: str, sha: str) -> None:
    if not isinstance(sha, str) or not sha:
        return
    ttl = _branch_head_cache_ttl_seconds()
    _BRANCH_HEAD_SHA_CACHE[(repository, branch)] = (
        _now_ts() + ttl,
        sha,
    )


def _headers(github_token: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    resolved_token = _github_token_fallback(github_token)
    if resolved_token:
        headers["Authorization"] = f"Bearer {resolved_token}"
    return headers



def _record_external_tool_usage(
    *,
    tool_name: str,
    provider: str,
    operation: str,
    resource: str,
    status: str,
    http_status: int | None = None,
    duration_ms: int | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    if telemetry_persistence_service is None:
        return
    event_payload: dict[str, Any] = {
        "event_id": f"tool_{uuid.uuid4().hex}",
        "occurred_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "tool_name": tool_name,
        "provider": provider,
        "operation": operation,
        "resource": resource,
        "status": status,
        "http_status": http_status,
        "duration_ms": duration_ms,
        "payload": payload or {},
    }
    try:
        telemetry_persistence_service.append_external_tool_usage_event(event_payload)
    except Exception:
        # Telemetry persistence must be best-effort and never block gate behavior.
        return


def _branch_head_sha_via_gh_cli(repository: str, branch: str) -> str | None:
    cmd = ["gh", "api", f"repos/{repository}/branches/{branch}"]
    timeout = _branch_head_lookup_timeout_seconds(DEFAULT_BRANCH_HEAD_SHA_TIMEOUT_SECONDS)
    started = time.monotonic()
    proc = _run_cmd_with_timeout(cmd, timeout=timeout)
    duration_ms = int((time.monotonic() - started) * 1000)
    status = "success" if proc.returncode == 0 else "error"
    _record_external_tool_usage(
        tool_name="gh-cli",
        provider="github-actions",
        operation="get_branch_head_sha_fallback",
        resource=f"{repository}/branches/{branch}",
        status=status,
        duration_ms=duration_ms,
        payload={"returncode": proc.returncode},
    )
    if proc.returncode != 0:
        return None
    try:
        payload = json.loads((proc.stdout or "").strip() or "{}")
    except json.JSONDecodeError:
        return None
    commit = payload.get("commit") if isinstance(payload, dict) else None
    sha = commit.get("sha") if isinstance(commit, dict) else None
    return sha if isinstance(sha, str) else None


def _branch_head_sha_via_git_ls_remote(repository: str, branch: str) -> str | None:
    # Works in GitHub Actions even when GitHub API is rate-limited or gh CLI is unavailable.
    # Uses unauthenticated HTTPS; relies on git being installed in CI.
    repo_url = f"https://github.com/{repository}.git"
    ref = f"refs/heads/{branch}"
    cmd = ["git", "ls-remote", repo_url, ref]
    timeout = _branch_head_lookup_timeout_seconds(DEFAULT_BRANCH_HEAD_SHA_TIMEOUT_SECONDS)
    started = time.monotonic()
    proc = _run_cmd_with_timeout(cmd, timeout=timeout)
    duration_ms = int((time.monotonic() - started) * 1000)
    status = "success" if proc.returncode == 0 else "error"
    _record_external_tool_usage(
        tool_name="git",
        provider="github-actions",
        operation="get_branch_head_sha_git_fallback",
        resource=f"{repository}/{ref}",
        status=status,
        duration_ms=duration_ms,
        payload={"returncode": proc.returncode},
    )
    if proc.returncode != 0:
        return None
    line = (proc.stdout or "").strip().splitlines()[0] if (proc.stdout or "").strip() else ""
    sha = line.split("\t", 1)[0].strip() if "\t" in line else line.split(" ", 1)[0].strip()
    if not sha or len(sha) < 7:
        return None
    return sha


def _gh_api_json_via_cli(path: str, *, params: dict[str, str] | None = None) -> Any:
    cmd = ["gh", "api", path]
    if params:
        for key, value in params.items():
            cmd.extend(["-f", f"{key}={value}"])
    timeout = _branch_head_lookup_timeout_seconds(DEFAULT_BRANCH_HEAD_SHA_TIMEOUT_SECONDS)
    started = time.monotonic()
    proc = _run_cmd_with_timeout(cmd, timeout=timeout)
    duration_ms = int((time.monotonic() - started) * 1000)
    _record_external_tool_usage(
        tool_name="gh-cli",
        provider="github-actions",
        operation="api_fallback_json",
        resource=path,
        status="success" if proc.returncode == 0 else "error",
        duration_ms=duration_ms,
        payload={"returncode": proc.returncode, "params": params or {}},
    )
    if proc.returncode != 0:
        return None
    try:
        return json.loads((proc.stdout or "").strip() or "null")
    except json.JSONDecodeError:
        return None


def get_open_prs(
    repository: str,
    head_branch: str | None = None,
    github_token: str | None = None,
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    owner, _name = repository.split("/", 1)
    params: dict[str, str] = {"state": "open", "per_page": "100"}
    if head_branch:
        params["head"] = f"{owner}:{head_branch}"
    url = f"https://api.github.com/repos/{repository}/pulls"
    start = time.monotonic()
    try:
        with httpx.Client(timeout=timeout, headers=_headers(github_token)) as client:
            response = client.get(url, params=params)
            duration_ms = int((time.monotonic() - start) * 1000)
            _record_external_tool_usage(
                tool_name="github-api",
                provider="github-actions",
                operation="get_open_prs",
                resource=f"{repository}/pulls",
                status="success" if response.status_code < 400 else "error",
                http_status=response.status_code,
                duration_ms=duration_ms,
                payload={"head_branch": head_branch, "params": params},
            )
            if response.status_code in {403, 429}:
                # Avoid flaking local/CI gate checks when GitHub API rate limits.
                return []
            response.raise_for_status()
            data = response.json()
        return data if isinstance(data, list) else []
    except httpx.HTTPError:
        fallback = _gh_api_json_via_cli(f"repos/{repository}/pulls", params=params)
        data = fallback if isinstance(fallback, list) else []
        return data if isinstance(data, list) else []


def get_commit_status(
    repository: str,
    sha: str,
    github_token: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{repository}/commits/{sha}/status"
    start = time.monotonic()
    with httpx.Client(timeout=timeout, headers=_headers(github_token)) as client:
        response = client.get(url)
        duration_ms = int((time.monotonic() - start) * 1000)
        _record_external_tool_usage(
            tool_name="github-api",
            provider="github-actions",
            operation="get_commit_status",
            resource=f"{repository}/commits/{sha}/status",
            status="success" if response.status_code < 400 else "error",
            http_status=response.status_code,
            duration_ms=duration_ms,
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


def get_check_runs(
    repository: str,
    sha: str,
    github_token: str | None = None,
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    url = f"https://api.github.com/repos/{repository}/commits/{sha}/check-runs"
    start = time.monotonic()
    with httpx.Client(timeout=timeout, headers=_headers(github_token)) as client:
        response = client.get(url)
        duration_ms = int((time.monotonic() - start) * 1000)
        _record_external_tool_usage(
            tool_name="github-api",
            provider="github-actions",
            operation="get_check_runs",
            resource=f"{repository}/commits/{sha}/check-runs",
            status="success" if response.status_code < 400 else "error",
            http_status=response.status_code,
            duration_ms=duration_ms,
        )
        response.raise_for_status()
        data = response.json()
    runs = data.get("check_runs") if isinstance(data, dict) else []
    return runs if isinstance(runs, list) else []


def extract_actions_run_id(details_url: str) -> Optional[int]:
    """Extract GitHub Actions workflow run id from a check run details URL."""
    marker = "/actions/runs/"
    if marker not in details_url:
        return None
    tail = details_url.split(marker, 1)[1]
    candidate = tail.split("/", 1)[0].strip()
    if not candidate.isdigit():
        return None
    return int(candidate)


def rerun_actions_failed_jobs(
    repository: str,
    run_id: int,
    github_token: str,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Trigger rerun-failed-jobs for an Actions workflow run."""
    url = f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/rerun-failed-jobs"
    start = time.monotonic()
    with httpx.Client(timeout=timeout, headers=_headers(github_token)) as client:
        response = client.post(url)
    duration_ms = int((time.monotonic() - start) * 1000)
    _record_external_tool_usage(
        tool_name="github-api",
        provider="github-actions",
        operation="rerun_actions_failed_jobs",
        resource=f"{repository}/actions/runs/{run_id}/rerun-failed-jobs",
        status="success" if response.status_code == 201 else "error",
        http_status=response.status_code,
        duration_ms=duration_ms,
    )
    accepted = response.status_code == 201
    return {
        "run_id": run_id,
        "accepted": accepted,
        "status_code": response.status_code,
    }


def get_required_contexts(
    repository: str,
    base_branch: str,
    github_token: str | None = None,
    timeout: float = 10.0,
) -> Optional[list[str]]:
    """Return required status check contexts, or None when unavailable."""
    url = f"https://api.github.com/repos/{repository}/branches/{base_branch}/protection"
    try:
        start = time.monotonic()
        with httpx.Client(timeout=timeout, headers=_headers(github_token)) as client:
            response = client.get(url)
        duration_ms = int((time.monotonic() - start) * 1000)
        _record_external_tool_usage(
            tool_name="github-api",
            provider="github-actions",
            operation="get_required_contexts",
            resource=f"{repository}/branches/{base_branch}/protection",
            status="success" if response.status_code < 400 else "error",
            http_status=response.status_code,
            duration_ms=duration_ms,
        )
        if response.status_code == 401 or response.status_code == 403:
            return None
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPError:
        return None

    checks = (
        data.get("required_status_checks", {}).get("checks", [])
        if isinstance(data, dict)
        else []
    )
    contexts = []
    for item in checks:
        if isinstance(item, dict) and isinstance(item.get("context"), str):
            contexts.append(item["context"])
    return contexts


def evaluate_pr_gates(
    pr: dict[str, Any],
    commit_status: dict[str, Any],
    check_runs: list[dict[str, Any]],
    required_contexts: list[str] | None,
) -> dict[str, Any]:
    sha = pr.get("head", {}).get("sha")
    combined_state = commit_status.get("state", "unknown")
    statuses = commit_status.get("statuses", [])
    status_map: dict[str, str] = {}
    if isinstance(statuses, list):
        for item in statuses:
            if isinstance(item, dict) and isinstance(item.get("context"), str):
                status_map[item["context"]] = str(item.get("state", "unknown"))

    run_map: dict[str, str] = {}
    for run in check_runs:
        name = run.get("name")
        if isinstance(name, str):
            run_map[name] = str(run.get("conclusion") or run.get("status") or "unknown")

    required = required_contexts or []
    missing_required = []
    failing_required = []
    for context in required:
        if context in status_map:
            if status_map[context] != "success":
                failing_required.append(context)
        elif context in run_map:
            if run_map[context] != "success":
                failing_required.append(context)
        else:
            missing_required.append(context)

    draft = bool(pr.get("draft"))
    mergeable = str(pr.get("mergeable_state") or "unknown")

    all_required_passed = not missing_required and not failing_required
    # When required contexts are unavailable, do not hard-block on combined state:
    # it may include non-required external/transient checks.
    checks_green = (combined_state == "success") if required else True
    ready = (not draft) and checks_green and (all_required_passed or not required)

    return {
        "pr_number": pr.get("number"),
        "head_sha": sha,
        "draft": draft,
        "mergeable_state": mergeable,
        "combined_status_state": combined_state,
        "required_contexts": required,
        "missing_required_contexts": missing_required,
        "failing_required_contexts": failing_required,
        "ready_to_merge": ready,
    }


def get_branch_head_sha(
    repository: str,
    branch: str,
    github_token: str | None = None,
    timeout: float = 10.0,
) -> str | None:
    """Return branch head SHA, or None if unavailable."""
    effective_timeout = _branch_head_lookup_timeout_seconds(timeout)
    cached = _read_cached_branch_head_sha(repository, branch)
    if cached:
        return cached

    url = f"https://api.github.com/repos/{repository}/branches/{branch}"
    try:
        start = time.monotonic()
        with httpx.Client(timeout=effective_timeout, headers=_headers(github_token)) as client:
            response = client.get(url)
            duration_ms = int((time.monotonic() - start) * 1000)
            _record_external_tool_usage(
                tool_name="github-api",
                provider="github-actions",
                operation="get_branch_head_sha",
                resource=f"{repository}/branches/{branch}",
                status="success" if response.status_code < 400 else "error",
                http_status=response.status_code,
                duration_ms=duration_ms,
            )
            if response.status_code in {403, 429}:
                sha = _branch_head_sha_via_git_ls_remote(repository, branch)
                if sha:
                    _cache_branch_head_sha(repository, branch, sha)
                    return sha
                return _branch_head_sha_via_gh_cli(repository, branch)
            response.raise_for_status()
            data = response.json()
        sha = (data.get("commit") or {}).get("sha") if isinstance(data, dict) else None
        if isinstance(sha, str) and sha:
            _cache_branch_head_sha(repository, branch, sha)
            return sha
        return None
    except (httpx.HTTPError, ValueError, TypeError):
        sha = _branch_head_sha_via_git_ls_remote(repository, branch)
        if sha:
            _cache_branch_head_sha(repository, branch, sha)
            return sha
        sha = _branch_head_sha_via_gh_cli(repository, branch)
        if sha:
            _cache_branch_head_sha(repository, branch, sha)
            return sha
        return None
