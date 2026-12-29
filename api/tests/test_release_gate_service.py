"""Tests for the pure-helper layer of release_gate_service (spec: release-gates).

The full router surface (subprocess, HTTP, cache) is integration territory.
This test exercises the spec-aligned pure logic inside the service:

  _headers                — GitHub API headers + auth
  branch-head cache       — TTL-bound caching of git SHAs

Covers the spec's named requirements where they live in pure code:
  - "Integrates with GitHub API for PR status, checks, approvals" (headers)
"""
from __future__ import annotations

import time

from app.services import release_gate_service as rgs


# ---------------------------------------------------------------------------
# _headers
# ---------------------------------------------------------------------------


def test_headers_always_include_github_api_version_and_accept(monkeypatch):
    """Every GitHub API call carries the API version + accept headers."""
    monkeypatch.setattr(rgs, "_github_token_fallback", lambda _t=None: None)
    headers = rgs._headers(github_token=None)
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert "Authorization" not in headers


def test_headers_include_authorization_when_token_present(monkeypatch):
    """When a token resolves (passed or env fallback), Authorization is set as Bearer."""
    monkeypatch.setattr(rgs, "_github_token_fallback", lambda _t=None: "ghp_secrettoken")
    headers = rgs._headers(github_token="ghp_secrettoken")
    assert headers["Authorization"] == "Bearer ghp_secrettoken"


# ---------------------------------------------------------------------------
# Branch-head SHA cache
# ---------------------------------------------------------------------------


def test_branch_head_cache_stores_and_returns_within_ttl(monkeypatch):
    """A cached SHA within TTL is returned; the cache is keyed by (repo, branch)."""
    monkeypatch.setattr(rgs, "_branch_head_cache_ttl_seconds", lambda: 60.0)
    rgs._BRANCH_HEAD_SHA_CACHE.clear()

    rgs._cache_branch_head_sha("owner/repo", "main", "abc123")
    assert rgs._read_cached_branch_head_sha("owner/repo", "main") == "abc123"
    # Different branch is a separate cache entry
    assert rgs._read_cached_branch_head_sha("owner/repo", "develop") is None


def test_branch_head_cache_evicts_after_ttl(monkeypatch):
    """An entry past its expiry time is evicted on read and returns None."""
    monkeypatch.setattr(rgs, "_branch_head_cache_ttl_seconds", lambda: 0.0)
    rgs._BRANCH_HEAD_SHA_CACHE.clear()

    rgs._cache_branch_head_sha("owner/repo", "main", "abc123")
    # TTL is 0; the next read should evict.
    assert rgs._read_cached_branch_head_sha("owner/repo", "main") is None
    assert ("owner/repo", "main") not in rgs._BRANCH_HEAD_SHA_CACHE


def test_branch_head_cache_ignores_empty_sha():
    """Empty or non-string SHA is silently dropped — the cache never stores junk."""
    rgs._BRANCH_HEAD_SHA_CACHE.clear()
    rgs._cache_branch_head_sha("owner/repo", "main", "")
    assert ("owner/repo", "main") not in rgs._BRANCH_HEAD_SHA_CACHE
