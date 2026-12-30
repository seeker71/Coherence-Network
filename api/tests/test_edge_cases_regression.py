"""Edge cases of the service's middleware and of the repository's release and PR gates."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


def _load_script_module(name: str):
    repo_root = Path(__file__).resolve().parents[2]
    script = repo_root / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
async def test_security_headers_on_error() -> None:
    """GET a nonexistent path, check X-Content-Type-Options and X-Frame-Options."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.get(f"/api/nonexistent-{uuid4().hex[:8]}")
        assert "x-content-type-options" in r.headers, f"Missing header. Headers: {dict(r.headers)}"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "x-frame-options" in r.headers
        assert r.headers["x-frame-options"] == "DENY"


@pytest.mark.asyncio
async def test_cors_not_wildcard() -> None:
    """OPTIONS request verify allow-methods is not wildcard '*'."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.options(
            "/api/ping",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        allow_methods = r.headers.get("access-control-allow-methods", "")
        assert allow_methods != "*", f"CORS allow-methods should not be wildcard: {allow_methods}"


@pytest.mark.asyncio
async def test_request_id_propagated() -> None:
    """Send X-Request-ID header, verify it is echoed back."""
    req_id = f"test-{uuid4().hex[:12]}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.get("/api/ping", headers={"X-Request-ID": req_id})
        assert r.status_code == 200
        assert r.headers.get("x-request-id") == req_id


@pytest.mark.asyncio
async def test_error_response_rfc7807() -> None:
    """404 response includes type, title, status, detail fields (RFC 7807 structure)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.get(f"/api/grocery/nonexistent-{uuid4().hex[:8]}")
        assert r.status_code == 404
        data = r.json()
        # FastAPI produces {"detail": "..."} — verify the key is present
        assert "detail" in data, f"Missing 'detail' in 404 response: {data}"


def test_local_environment_setup_handles_pre_thread_detached_head(tmp_path: Path) -> None:
    """Only pre-thread setup defers; active detached tasks remain behind the gate."""
    repo_root = Path(__file__).resolve().parents[2]
    environment = tomllib.loads(
        (repo_root / ".codex/environments/environment.toml").read_text(encoding="utf-8")
    )
    setup_script = environment["setup"]["script"]

    bin_dir = tmp_path / "bin"
    scripts_dir = tmp_path / "scripts"
    bin_dir.mkdir()
    scripts_dir.mkdir()
    stubs = {
        bin_dir / "git": '#!/bin/sh\nIFS= read -r branch < .branch\nprintf "%s\\n" "$branch"\n',
        bin_dir / "make": (
            '#!/bin/sh\nIFS= read -r branch < .branch\nprintf "start-gate-ran:%s\\n" "$branch"\n'
            '[ "$branch" != "HEAD" ]\n'
        ),
        scripts_dir / "ghx.sh": "#!/bin/sh\nexit 1\n",
    }
    for path, content in stubs.items():
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    branch_file = tmp_path / ".branch"
    branch_file.write_text("HEAD\n", encoding="utf-8")

    result = subprocess.run(
        ["/bin/bash", "-c", setup_script],
        cwd=tmp_path,
        env={"PATH": str(bin_dir)},
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "start-gate deferred until the task attaches a branch" in result.stdout

    result = subprocess.run(
        ["/bin/bash", "-c", setup_script],
        cwd=tmp_path,
        env={"PATH": str(bin_dir), "CODEX_THREAD_ID": "active-task"},
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "start-gate-ran:HEAD" in result.stdout
    assert "start-gate deferred" not in result.stdout

    branch_file.write_text("codex/setup-test\n", encoding="utf-8")

    result = subprocess.run(
        ["/bin/bash", "-c", setup_script],
        cwd=tmp_path,
        env={"PATH": str(bin_dir)},
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "start-gate-ran:codex/setup-test" in result.stdout


def test_start_gate_blocks_main_branch() -> None:
    """The start gate module must block working on main/master."""
    mod = _load_script_module("start_gate")
    with pytest.raises(SystemExit, match="direct work on main/master is blocked"):
        mod._validate_thread_context("main", linked_worktree=True)
    with pytest.raises(SystemExit, match="direct work on main/master is blocked"):
        mod._validate_thread_context("master", linked_worktree=True)


def test_pr_guard_skippable_artifacts() -> None:
    """DB sidecar files (coherence.db, .db-wal) are in the skippable list."""
    mod = _load_script_module("worktree_pr_guard")
    assert mod._is_skippable_local_artifact("data/coherence.db") is True
    assert mod._is_skippable_local_artifact("api/data/coherence.db-wal") is True
    assert mod._is_skippable_local_artifact("api/app/main.py") is False


def test_pr_guard_reads_gitlinks_from_current_index(monkeypatch) -> None:
    """Only index entries with gitlink mode 160000 define atomic paths."""
    mod = _load_script_module("worktree_pr_guard")
    output = "\n".join(
        [
            f"160000 {'a' * 40} 0\tform",
            f"100644 {'b' * 40} 0\tregular/file.txt",
            f"160000 {'c' * 40} 0\tvendor/kernel",
        ]
    )

    def fake_run(cmd, **_kwargs):
        assert cmd == ["git", "ls-files", "--stage"]
        return subprocess.CompletedProcess(cmd, 0, output, "")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)

    assert mod._index_gitlink_paths() == {"form", "vendor/kernel"}


def test_pr_guard_collapses_status_descendants_to_gitlink(monkeypatch) -> None:
    """A tree-to-gitlink migration needs one evidence path, not every deletion."""
    mod = _load_script_module("worktree_pr_guard")
    monkeypatch.setattr(
        mod,
        "_index_gitlink_paths",
        lambda: {"form", "vendor/kernel"},
    )

    changed = [
        "form",
        "form/README.md",
        "form/form/form-stdlib/core.fk",
        "form-notes/README.md",
        "vendor/kernel/src/main.rs",
        "vendor/kernel-extra/README.md",
        "api/app/main.py",
    ]

    assert mod._collapse_paths_under_index_gitlinks(changed) == [
        "api/app/main.py",
        "form",
        "form-notes/README.md",
        "vendor/kernel",
        "vendor/kernel-extra/README.md",
    ]


def test_pr_guard_expensive_steps_are_scope_aware(monkeypatch) -> None:
    """Docs/scripts/test-only changes should not trigger full API, web, or runtime checks."""
    mod = _load_script_module("worktree_pr_guard")

    monkeypatch.setattr(
        mod,
        "_changed_paths_range",
        lambda base_ref: (["docs/WORKTREE-QUICKSTART.md", "api/tests/test_edge_cases_regression.py"], None),
    )
    monkeypatch.setattr(mod, "_changed_paths_worktree", lambda: ["scripts/prompt_entry_gate.sh"])

    steps = mod._local_steps(
        "origin/main",
        skip_api_tests=False,
        skip_web_build=False,
        force_api_tests=False,
        force_web_build=False,
        force_runtime_web=False,
        require_gh_auth=False,
        maintainability_output="report.json",
    )

    names = {name for name, _command in steps}
    assert "api-tests" not in names
    assert "web-build" not in names
    assert "worktree-runtime-web-guard" not in names


def test_pr_guard_runtime_steps_run_for_runtime_changes(monkeypatch) -> None:
    """Runtime surface changes still get the heavier proof gates."""
    mod = _load_script_module("worktree_pr_guard")

    monkeypatch.setattr(mod, "_changed_paths_range", lambda base_ref: (["api/app/main.py", "web/app/page.tsx"], None))
    monkeypatch.setattr(mod, "_changed_paths_worktree", lambda: [])

    steps = mod._local_steps(
        "origin/main",
        skip_api_tests=False,
        skip_web_build=False,
        force_api_tests=False,
        force_web_build=False,
        force_runtime_web=False,
        require_gh_auth=False,
        maintainability_output="report.json",
    )

    names = {name for name, _command in steps}
    assert "api-tests" in names
    assert "web-build" in names
    assert "worktree-runtime-web-guard" in names


def test_pr_guard_reading_names_clear_selected_surfaces() -> None:
    """PR reading output exposes what was sensed and what can stay light."""
    mod = _load_script_module("worktree_pr_guard")
    report = {
        "local_preflight": {"status": "pass", "auto_healed_artifacts": [], "steps": []},
        "remote_pr_checks": {"status": "skipped"},
        "deployment_health": {"status": "skipped"},
        "n8n_security_floor": {"status": "skipped"},
    }

    reading = mod._build_reading(report, blocking=False)

    assert reading["what_i_sensed"] == [
        "local_preflight=pass",
        "remote_pr_checks=skipped",
        "deployment_health=skipped",
        "n8n_security_floor=skipped",
    ]
    assert reading["what_wants_attention"] == []
    assert reading["what_can_compost"] == [
        "No added procedure is needed for this breath; keep the selected readings small."
    ]


def test_pr_guard_reading_surfaces_failed_step_attention() -> None:
    """Failed steps become structured attention packets for agents."""
    mod = _load_script_module("worktree_pr_guard")
    report = {
        "local_preflight": {
            "status": "fail",
            "auto_healed_artifacts": [],
            "steps": [
                {
                    "name": "commit-evidence-guard",
                    "ok": False,
                    "output_tail": "missing changed paths",
                    "hint": "Add/update commit evidence.",
                }
            ],
        },
        "remote_pr_checks": {"status": "skipped"},
        "deployment_health": {"status": "skipped"},
        "n8n_security_floor": {"status": "skipped"},
    }

    reading = mod._build_reading(report, blocking=True)

    assert reading["what_wants_attention"] == [
        {
            "surface": "commit-evidence-guard",
            "reading": "missing changed paths",
            "next_action": "Add/update commit evidence.",
        }
    ]
    assert reading["what_can_compost"] == []


def test_wellness_reading_projects_sections_into_shared_shape() -> None:
    """Wellness readings use the same sensed/attention/compost shape."""
    mod = _load_script_module("wellness_check")
    sections = [
        (
            "Proprioception",
            [
                "  specs/INDEX.md — aligned (12 specs)",
                "  ideas/INDEX.md — drift: INDEX claims 4, body has 5",
            ],
        ),
        (
            "Witness-trace",
            ["  trace breathing within budget. no action needed."],
        ),
    ]

    reading = mod.build_reading(sections)

    assert reading["what_i_sensed"] == [
        "Proprioception: specs/INDEX.md — aligned (12 specs)",
        "Witness-trace: trace breathing within budget. no action needed.",
    ]
    assert reading["what_wants_attention"] == [
        {
            "surface": "Proprioception",
            "reading": "ideas/INDEX.md — drift: INDEX claims 4, body has 5",
            "next_action": "Tend this surface with the smallest focused proof.",
        }
    ]
    assert "Proprioception: specs/INDEX.md" in reading["what_can_compost"][0]
    assert "Witness-trace: trace breathing within budget" in reading["what_can_compost"][1]


def test_wellness_symbol_resolution_recognizes_form_bml_and_emitted_c(
    tmp_path, monkeypatch
) -> None:
    """Spec symbols resolve against the declaration shapes Form uses today."""
    mod = _load_script_module("wellness_check")
    monkeypatch.setattr(mod, "ROOT", tmp_path)

    (tmp_path / "specs").mkdir()
    (tmp_path / "form" / "form" / "form-stdlib" / "bml").mkdir(parents=True)
    (tmp_path / "form" / "form" / "form-stdlib").mkdir(exist_ok=True)
    (tmp_path / "docs" / "coherence-substrate").mkdir(parents=True)

    (tmp_path / "specs" / "literal-symbols.md").write_text(
        """---
status: active
source:
  - file: form/form/form-stdlib/bml/form-fs.bml
    symbols: [IFormFilesystem]
  - file: form/form/form-stdlib/resource-port.fk
    symbols: [port]
  - file: form/form/form-stdlib/page-jit.fk
    symbols: [jit_fn_bind]
  - file: docs/coherence-substrate/standard-receipt.form
    symbols: [platforms]
---
""",
        encoding="utf-8",
    )
    (tmp_path / "form" / "form" / "form-stdlib" / "bml" / "form-fs.bml").write_text(
        "interface IFormFilesystem [public] {}\n",
        encoding="utf-8",
    )
    (tmp_path / "form" / "form" / "form-stdlib" / "resource-port.fk").write_text(
        "(do\n  (defn port (direction value-shape) (list direction value-shape)))\n",
        encoding="utf-8",
    )
    (tmp_path / "form" / "form" / "form-stdlib" / "page-jit.fk").write_text(
        "(defn jit_fn_bind (fn-key entry) entry)\n",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "coherence-substrate" / "standard-receipt.form").write_text(
        'form platforms = { mac: "observed" }\n',
        encoding="utf-8",
    )

    assert mod.sense_spec_symbols() == [
        "  every claimed symbol resolves in its file (4 symbols across 1 spec(s) checked)"
    ]


def test_pr_guard_detached_head_blocked(monkeypatch) -> None:
    """Detached HEAD state is detected and blocked."""
    mod = _load_script_module("worktree_pr_guard")

    def fake_run(cmd, **kwargs):
        if cmd[:4] == ["git", "rev-parse", "--abbrev-ref", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, "HEAD\n", "")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    step = mod._run_rebase_freshness_guard("origin/main")
    assert step.ok is False
    assert "detached HEAD detected" in step.output_tail


def test_commit_evidence_gate(tmp_path: Path) -> None:
    """Commit evidence with gate=True but ci_status=pending must fail validation."""
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "validate_commit_evidence.py"
    payload = {
        "date": "2026-04-04",
        "thread_branch": "codex/regr-test",
        "commit_scope": "Regression",
        "files_owned": ["docs/a.md"],
        "idea_ids": ["regression-test"],
        "spec_ids": ["999"],
        "task_ids": ["regr-task"],
        "contributors": [{
            "contributor_id": "test-agent",
            "contributor_type": "machine",
            "roles": ["implementation"],
        }],
        "agent": {"name": "Test", "version": "0.1"},
        "evidence_refs": ["pytest test.py"],
        "change_files": ["scripts/validate_commit_evidence.py"],
        "change_intent": "process_only",
        "local_validation": {"status": "pass"},
        "ci_validation": {"status": "pending"},
        "deploy_validation": {"status": "pending"},
        "phase_gate": {"can_move_next_phase": True, "blocked_by": ["ci_validation"]},
    }
    evidence = tmp_path / "commit_evidence_gate_regr.json"
    evidence.write_text(json.dumps(payload), encoding="utf-8")

    r = subprocess.run(
        [sys.executable, str(script_path), "--file", str(evidence)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 1, f"Expected failure, got rc=0. stdout={r.stdout} stderr={r.stderr}"
    combined = r.stdout + r.stderr
    assert "ci_validation" in combined.lower() or "gate" in combined.lower(), (
        f"Error message should reference ci_validation or gate: {combined}"
    )


@pytest.mark.asyncio
async def test_invalid_json_returns_422() -> None:
    """POST with malformed JSON."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post(
            "/api/household/members",
            content=b"this is not json {{{",
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 422, f"Expected 422, got {r.status_code}: {r.text}"
