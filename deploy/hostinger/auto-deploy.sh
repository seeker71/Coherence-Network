#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/deploy-lock.sh"
coherence_deploy_lock /tmp/coh-deploy.lock 600

COMPOSE_ROOT="${COMPOSE_ROOT:-/docker/coherence-network}"
REPO_DIR="${REPO_DIR:-${COMPOSE_ROOT}/repo}"
BRANCH="${BRANCH:-main}"
TARGET_SHA="${1:-}"
LOG_FILE="${LOG_FILE:-${COMPOSE_ROOT}/deploy.log}"
MAINTENANCE_COMPOSE_FILE="${MAINTENANCE_COMPOSE_FILE:-${REPO_DIR}/deploy/hostinger/docker-compose.maintenance.yml}"

timestamp() {
  date -u +%Y-%m-%dT%H:%M:%SZ
}

log() {
  printf '%s — %s\n' "$(timestamp)" "$*" | tee -a "$LOG_FILE"
}

# A deploy cancelled mid-recreate (concurrency cancel-in-progress) can leave
# sibling services stopped while the repo and the api container sit aligned
# at the target SHA — web down, every Traefik route for it dark. That exact
# state shipped on 2026-06-10: the 14:14Z rollout was cancelled by the next
# push, web never came back, and the next run's "Already flowing" exited 0.
# So every path through this script calls this: start whatever is stopped
# (up -d is idempotent for running services) and hard-require both services.
ensure_all_services_up() {
  local running missing svc
  running="$(docker compose -f "$COMPOSE_ROOT/docker-compose.yml" ps --format '{{.Service}} {{.State}}' 2>/dev/null | awk '$2=="running" {print $1}')"
  missing=""
  for svc in api web; do
    if ! printf '%s\n' "$running" | grep -qx "$svc"; then
      missing="${missing} ${svc}"
    fi
  done
  if [[ -z "$missing" ]]; then
    return 0
  fi
  log "services down:${missing} — raising them (docker compose up -d)"
  if ! docker compose -f "$COMPOSE_ROOT/docker-compose.yml" up -d --wait --wait-timeout 180 api web 2>&1 | tee -a "$LOG_FILE"; then
    log "compose up --wait failed or unsupported; falling back to plain up -d"
    docker compose -f "$COMPOSE_ROOT/docker-compose.yml" up -d api web 2>&1 | tee -a "$LOG_FILE" || true
  fi
  local deadline=$(( $(date +%s) + 180 ))
  for svc in api web; do
    while ! docker compose -f "$COMPOSE_ROOT/docker-compose.yml" ps --format '{{.Service}} {{.State}}' 2>/dev/null | awk -v s="$svc" '$1==s && $2=="running"' | grep -q .; do
      if (( $(date +%s) >= deadline )); then
        log "FAIL: $svc did not reach running state after raise"
        return 1
      fi
      sleep 3
    done
  done
  log "all core services running"
}

run_with_timeout() {
  local seconds="$1"
  shift
  if command -v timeout >/dev/null 2>&1; then
    timeout "${seconds}s" "$@"
  else
    "$@"
  fi
}

require_file() {
  local path="$1"
  if [[ ! -e "$path" ]]; then
    log "FAIL: missing required path $path"
    exit 1
  fi
}

require_file "$REPO_DIR/.git"
require_file "$COMPOSE_ROOT/docker-compose.yml"
require_file "$COMPOSE_ROOT/.env"

API_PUBLIC_HOST_CHANGED=0
HATI_WEB_HOSTS_CHANGED=0

# api.coherencycoin.com belongs to NUMS, deployed on its own. The api service
# answers only its two path families there, ahead of NUMS by priority.
ensure_public_host_routes() {
  local result
  result="$(COMPOSE_FILE="$COMPOSE_ROOT/docker-compose.yml" python3 - <<'PY'
from __future__ import annotations

import os
import sys
from pathlib import Path

compose_path = Path(os.environ["COMPOSE_FILE"])
lines = compose_path.read_text().splitlines()


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def find_service(name: str) -> tuple[int, int, int]:
    services_i = -1
    services_indent = 0
    for i, line in enumerate(lines):
        if line.strip() == "services:":
            services_i = i
            services_indent = indent_of(line)
            break
    if services_i < 0:
        raise RuntimeError("services: block not found")

    service_i = -1
    service_indent = 0
    for i in range(services_i + 1, len(lines)):
        stripped = lines[i].strip()
        if not stripped:
            continue
        indent = indent_of(lines[i])
        if indent <= services_indent:
            break
        if indent == services_indent + 2 and stripped == f"{name}:":
            service_i = i
            service_indent = indent
            break
    if service_i < 0:
        raise RuntimeError(f"{name}: service not found")

    service_end = len(lines)
    for i in range(service_i + 1, len(lines)):
        stripped = lines[i].strip()
        if not stripped:
            continue
        if indent_of(lines[i]) <= service_indent:
            service_end = i
            break
    return service_i, service_end, service_indent


def reconcile_service_labels(name: str, labels: dict[str, str]) -> bool:
    service_i, service_end, service_indent = find_service(name)
    labels_i = -1
    labels_indent = service_indent + 2
    for i in range(service_i + 1, service_end):
        if lines[i].strip() == "labels:":
            labels_i = i
            labels_indent = indent_of(lines[i])
            break

    if labels_i < 0:
        insert = [f"{' ' * (service_indent + 2)}labels:"]
        insert.extend(
            f"{' ' * (service_indent + 4)}{key}: \"{value}\""
            for key, value in labels.items()
        )
        lines[service_end:service_end] = insert
        return True

    labels_end = service_end
    for i in range(labels_i + 1, service_end):
        stripped = lines[i].strip()
        if not stripped:
            continue
        if indent_of(lines[i]) <= labels_indent:
            labels_end = i
            break

    block = lines[labels_i + 1 : labels_end]
    first_child = next((line.strip() for line in block if line.strip()), "")
    list_style = first_child.startswith("-")
    target_keys = tuple(labels.keys())
    retained = [
        line for line in block if not any(key in line for key in target_keys)
    ]
    child_indent = labels_indent + 2
    if list_style:
        target = [
            f"{' ' * child_indent}- \"{key}={value}\""
            for key, value in labels.items()
        ]
    else:
        target = [
            f"{' ' * child_indent}{key}: \"{value}\""
            for key, value in labels.items()
        ]
    new_block = retained + target
    if new_block == block:
        return False
    lines[labels_i + 1 : labels_end] = new_block
    return True


targets = {
    "api": {
        "traefik.enable": "true",
        "traefik.http.routers.coherence-api.rule": "Host(`api.coherencycoin.com`) && (PathPrefix(`/api/grocery`) || PathPrefix(`/api/household`))",
        "traefik.http.routers.coherence-api.entrypoints": "websecure",
        "traefik.http.routers.coherence-api.tls.certresolver": "letsencrypt",
        "traefik.http.routers.coherence-api.priority": "400",
        "traefik.http.routers.coherence-api.service": "coherence-api",
        "traefik.http.services.coherence-api.loadbalancer.server.port": "8000",
    },
    "web": {
        "traefik.http.routers.coherence-web-hati.rule": "Host(`hati.earth`) || Host(`www.hati.earth`) || Host(`sense.hati.earth`) || Host(`suci.hati.earth`) || Host(`app.hati.earth`)",
        "traefik.http.routers.coherence-web-hati.entrypoints": "websecure",
        "traefik.http.routers.coherence-web-hati.tls.certresolver": "letsencrypt",
        "traefik.http.routers.coherence-web-hati.service": "coherence-web-hati",
        "traefik.http.services.coherence-web-hati.loadbalancer.server.port": "3000",
    },
}

try:
    changed_services = [
        name for name, labels in targets.items()
        if reconcile_service_labels(name, labels)
    ]
except Exception as exc:
    print(f"error: {exc}", file=sys.stderr)
    sys.exit(1)

if changed_services:
    compose_path.write_text("\n".join(lines) + "\n")
    print(",".join(changed_services))
else:
    print("unchanged")
PY
)"
  case ",$result," in
    *,api,*)
      API_PUBLIC_HOST_CHANGED=1
      log "API public host: added/normalized Traefik route for /api/grocery and /api/household"
      ;;
    *)
      log "API public host: Traefik route already present"
      ;;
  esac
  case ",$result," in
    *,web,*)
      HATI_WEB_HOSTS_CHANGED=1
      log "Hati web hosts: added/normalized Traefik router labels for hati.earth and sense/suci/app subdomains"
      ;;
    *)
      log "Hati web hosts: Traefik router labels already present"
      ;;
  esac
  if [[ "$result" != "unchanged" && "$API_PUBLIC_HOST_CHANGED" != "1" && "$HATI_WEB_HOSTS_CHANGED" != "1" ]]; then
    log "FATAL public host routes: unexpected result '$result'"
    return 1
  fi
}

containers_for_service() {
  local service="$1"
  docker ps -a --format '{{.Names}}' | grep -E "(^|_)coherence-network-${service}-1$" || true
}

# Keep the one-time cleanup postcondition available to both deploy paths: an
# older rollout may still have a retired router container holding a Traefik route.
retire_sibling_kernel_routers() {
  local compose_args=(-f "$COMPOSE_ROOT/docker-compose.yml")
  local services=(kernel-router kernel-router-bml-front-door)
  log "fkwu authority: retiring obsolete kernel-router containers"
  docker compose "${compose_args[@]}" stop "${services[@]}" >/dev/null 2>&1 || true
  docker compose "${compose_args[@]}" rm -f "${services[@]}" >/dev/null 2>&1 || true
  local service remaining
  for service in "${services[@]}"; do
    remaining="$(containers_for_service "$service")"
    if [[ -n "$remaining" ]]; then
      log "FAIL: sibling runtime container still present for ${service}: $(echo "$remaining" | tr '\n' ' ')"
      return 1
    fi
  done
  log "fkwu authority: no sibling runtime containers remain"
}

verify_api_public_host_route() {
  local container
  container="$(docker ps --filter label=com.docker.compose.service=api --format '{{.Names}}' | head -n 1)"
  if [[ -z "$container" ]]; then
    log "FAIL: API public host route cannot be verified without a running API container"
    return 1
  fi
  if ! docker inspect "$container" --format '{{json .Config.Labels}}' \
    | python3 -c '
import json
import sys

labels = json.load(sys.stdin)
expected = {
    "traefik.enable": "true",
    "traefik.http.routers.coherence-api.rule": "Host(`api.coherencycoin.com`) && (PathPrefix(`/api/grocery`) || PathPrefix(`/api/household`))",
    "traefik.http.routers.coherence-api.entrypoints": "websecure",
    "traefik.http.routers.coherence-api.tls.certresolver": "letsencrypt",
    "traefik.http.routers.coherence-api.priority": "400",
    "traefik.http.routers.coherence-api.service": "coherence-api",
    "traefik.http.services.coherence-api.loadbalancer.server.port": "8000",
}
wrong = {
    key: {"expected": value, "observed": labels.get(key)}
    for key, value in expected.items()
    if labels.get(key) != value
}
if wrong:
    raise SystemExit(f"API public host labels are absent or stale: {wrong}")
'; then
    log "FAIL: running API container does not own its api.coherencycoin.com paths"
    return 1
  fi
  log "API public host: running container owns /api/grocery and /api/household -> api:8000"
}

api_serving_window() {
  local container initial_restarts current_container current_restarts
  local deadline consecutive=0
  container="$(docker compose -f "$COMPOSE_ROOT/docker-compose.yml" ps -q api 2>/dev/null)"
  if [[ -z "$container" ]]; then
    log "API stability: no serving container is registered"
    return 1
  fi
  initial_restarts="$(docker inspect "$container" --format '{{.RestartCount}}' 2>/dev/null || true)"
  if [[ -z "$initial_restarts" ]]; then
    log "API stability: serving container state is unreadable"
    return 1
  fi

  # Require three consecutive local + public successes. The local probe proves
  # uvicorn can answer; the public probe proves Traefik still sends the
  # service its paths. Keeping the same container id and restart count across the window
  # catches a restart loop that can otherwise look healthy for one request.
  # 300 s, not 75: the Hostinger host steals ~60 % of its CPU and a cold API warms its caches
  # under the first bot requests; 75 s declared a healthy body unstable and recreated it (2026-10-26).
  deadline=$(( $(date +%s) + 300 ))
  while (( $(date +%s) < deadline )); do
    current_container="$(docker compose -f "$COMPOSE_ROOT/docker-compose.yml" ps -q api 2>/dev/null)"
    current_restarts="$(docker inspect "$container" --format '{{.RestartCount}}' 2>/dev/null || true)"
    if [[ "$current_container" != "$container" || "$current_restarts" != "$initial_restarts" ]]; then
      log "API stability: serving container changed or restarted during the observation window"
      return 1
    fi
    if docker compose -f "$COMPOSE_ROOT/docker-compose.yml" exec -T api \
        sh -lc 'curl -fsS --max-time 20 http://127.0.0.1:8000/api/ping >/dev/null' \
        >/dev/null 2>&1 \
      && curl -fsS --max-time 15 https://api.coherencycoin.com/api/grocery/categories >/dev/null 2>&1; then
      consecutive=$((consecutive + 1))
      if [[ "$consecutive" -ge 3 ]]; then
        return 0
      fi
    else
      consecutive=0
    fi
    sleep 5
  done
  log "API stability: did not observe three consecutive local + public responses"
  return 1
}

stabilize_api_after_maintenance() {
  local attempt
  for attempt in 1 2; do
    ensure_all_services_up || return 1
    retire_sibling_kernel_routers || return 1
    verify_api_public_host_route || return 1
    if api_serving_window; then
      log "API stability: local process and public Traefik route stayed ready ✓"
      return 0
    fi
    if [[ "$attempt" -eq 1 ]]; then
      log "API stability: re-registering the serving container once after maintenance"
      if docker compose up --help 2>/dev/null | grep -q -- '--wait'; then
        if ! docker compose -f "$COMPOSE_ROOT/docker-compose.yml" up -d \
            --wait --wait-timeout 180 --force-recreate api 2>&1 | tee -a "$LOG_FILE"; then
          log "API stability: waited recreate did not become healthy; observing the same container within the bounded window"
        fi
      else
        log "API stability: Compose has no --wait support; recreating once and polling readiness"
        docker compose -f "$COMPOSE_ROOT/docker-compose.yml" up -d \
          --force-recreate api 2>&1 | tee -a "$LOG_FILE" || return 1
      fi
    fi
  done
  log "FAIL: API did not remain locally and publicly stable after one bounded repair"
  return 1
}

ensure_public_host_routes || exit 1

cd "$REPO_DIR"

sync_pinned_submodules() {
  # Preserve any ignored output left by the one-time tracked-tree -> gitlink
  # transition before asking Git to materialize the reviewed kernel snapshot.
  python3 scripts/prepare_form_submodule.py --repo-root .
  git submodule sync --recursive
  git submodule update --force --init --recursive
  python3 scripts/prepare_form_submodule.py --repo-root . --verify-clean
}

OLD_SHA="$(git rev-parse HEAD)"
log "Deploy begin — old_sha=${OLD_SHA:0:12} target_sha=${TARGET_SHA:-(resolving)} branch=${BRANCH}"
git fetch --prune origin "+refs/heads/${BRANCH}:refs/remotes/origin/${BRANCH}" --quiet

if [[ -z "$TARGET_SHA" ]]; then
  TARGET_SHA="$(git rev-parse "origin/${BRANCH}")"
fi

if ! git cat-file -e "${TARGET_SHA}^{commit}" 2>/dev/null; then
  log "Target ${TARGET_SHA:0:12} missing after branch fetch; fetching explicit target"
  if ! git fetch origin "$TARGET_SHA" --quiet; then
    if [[ "$(git rev-parse --is-shallow-repository)" == "true" ]]; then
      log "Explicit target fetch failed; unshallowing ${BRANCH}"
      git fetch origin "$BRANCH" --unshallow --quiet || true
    fi
  fi
fi
git cat-file -e "${TARGET_SHA}^{commit}"

# The container's immutable source label is the release identity.
running_revision() {
  docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' \
    "$(docker compose -f "$COMPOSE_ROOT/docker-compose.yml" ps --status running -q "$1")" 2>/dev/null || true
}

RUNNING_API_SHA="$(running_revision api)"
RUNNING_WEB_SHA="$(running_revision web)"
RUNNING_SHORT="api ${RUNNING_API_SHA:0:12} web ${RUNNING_WEB_SHA:0:12}"

if [[ "$OLD_SHA" == "$TARGET_SHA" && "$RUNNING_API_SHA" == "$TARGET_SHA" && "$RUNNING_WEB_SHA" == "$TARGET_SHA" ]]; then
  sync_pinned_submodules
  log "Already flowing at ${TARGET_SHA:0:12} (repo, api and web aligned)"
  # The reconciler may find labels already present because a previous deploy
  # wrote docker-compose.yml but did not include that service in `compose up`.
  # This idempotent update makes Traefik ingest both API and Hati host routes.
  log "Public host routes: reconciling API and Hati web service labels"
  docker compose -f "$COMPOSE_ROOT/docker-compose.yml" up -d api web 2>&1 | tee -a "$LOG_FILE"
  ensure_all_services_up || exit 1
  # A cancelled rollout can leave proof siblings owning higher-priority
  # Traefik routes. SHA alignment must never bypass authority retirement.
  retire_sibling_kernel_routers || exit 1
  verify_api_public_host_route || exit 1
  stabilize_api_after_maintenance || exit 1
  exit 0
fi

if [[ "$OLD_SHA" == "$TARGET_SHA" ]]; then
  log "Repo aligned at ${TARGET_SHA:0:12} but running ${RUNNING_SHORT} — rebuilding containers"
else
  log "Deploying ${OLD_SHA:0:12} -> ${TARGET_SHA:0:12} (running ${RUNNING_SHORT})"
  git reset --hard "$TARGET_SHA" >/dev/null
  git clean -fd >/dev/null
fi

sync_pinned_submodules

FORM_SOURCE_SHA="$(git -C "$REPO_DIR" rev-parse "${TARGET_SHA}:form")"
if [[ ! "$FORM_SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]]; then
  log "FATAL: target form gitlink is not a full commit SHA"
  exit 1
fi

python3 - <<PY
from pathlib import Path

sha = "${TARGET_SHA}"
env_path = Path("${COMPOSE_ROOT}/.env")
lines = env_path.read_text().splitlines()
keys = {
    "GIT_COMMIT_SHA": sha,
    "DEPLOYED_SHA": sha,
    "COHERENCE_SOURCE_SHA": sha,
    "COHERENCE_FORM_SHA": "${FORM_SOURCE_SHA}",
}
out = []
seen = set()
for line in lines:
    if "=" not in line:
        out.append(line)
        continue
    key, value = line.split("=", 1)
    if key in keys:
        out.append(f"{key}={keys[key]}")
        seen.add(key)
    else:
        out.append(line)
for key, value in keys.items():
    if key not in seen:
        out.append(f"{key}={value}")
env_path.write_text("\n".join(out) + "\n")
PY

cd "$COMPOSE_ROOT"

# Sync the Dockerfile.api from the repo into the compose root. The api
# image is built with the c-bootstrap fkwu at /app/form/fkwu so the grocery and
# household recipes execute direct Form source on it. The build context for
# the api service stays the repo dir; only the Dockerfile path is sourced
# from the repo so the compose root can keep referencing it as
# `dockerfile: Dockerfile.api` without manual VPS upkeep.
if [[ -f "$REPO_DIR/Dockerfile.api" ]]; then
  if ! cmp -s "$REPO_DIR/Dockerfile.api" "$COMPOSE_ROOT/Dockerfile.api" 2>/dev/null; then
    log "Dockerfile.api: syncing repo -> compose root"
    cp "$REPO_DIR/Dockerfile.api" "$COMPOSE_ROOT/Dockerfile.api"
  fi
else
  log "Dockerfile.api: not present in repo (legacy image path in use)"
fi

# Bump the compose build-context SHAs to TARGET before building. Each service's
# build context is a pinned GitHub URL (context: ...Coherence-Network.git#<sha>
# [:subdir]); `docker compose build` fetches THAT commit, ignoring the local
# repo we just `git reset --hard`'d to TARGET. Without this rewrite every
# rebuild builds the OLD pinned commit while .env DEPLOYED_SHA
# reports TARGET — the silent stale-code trap that stranded the household router
# and the /hati-suci route on a day-old image (build logged "success", code was
# a day behind, post-deploy verify passed because it reads the env stamp, not
# the actual code). Rewrite every pinned context (api, web) so the
# build uses the code we are actually deploying. A `:subdir` suffix is
# preserved — only the 7-40 hex SHA after `.git#` is replaced.
if grep -qE 'Coherence-Network\.git#[0-9a-f]{7,40}' "$COMPOSE_ROOT/docker-compose.yml"; then
  sed -i -E "s|(Coherence-Network\.git#)[0-9a-f]{7,40}|\1${TARGET_SHA}|g" "$COMPOSE_ROOT/docker-compose.yml"
  log "compose build contexts bumped to ${TARGET_SHA:0:12}"
else
  log "compose build contexts: no pinned github SHA found (local-context build?) — skipped"
fi

# The runtime config stays on the existing read-only parent bind. Grounding
# state is intentionally narrower: four root-owned host directories become
# writable nested binds, so no code can rewrite config or unrelated host state.
GROUNDING_STATE_ROOT="/root/.coherence-network/runtime"
GROUNDING_TARGET_ROOT="/root/.coherence-network"
install -d -m 0700 \
  "$GROUNDING_STATE_ROOT/rag-index" \
  "$GROUNDING_STATE_ROOT/rag-requests" \
  "$GROUNDING_STATE_ROOT/attestation" \
  "$GROUNDING_STATE_ROOT/api-queries" \
  "$GROUNDING_STATE_ROOT/federation-graph"
# The compose service also bind-mounts GROUNDING_TARGET_ROOT read-only. That
# parent mount hides the image's pre-created directories, so runc can only
# attach the four narrower writable binds when their target directories exist
# in the host parent before container creation.
install -d -m 0700 \
  "$GROUNDING_TARGET_ROOT/rag-index" \
  "$GROUNDING_TARGET_ROOT/rag-requests" \
  "$GROUNDING_TARGET_ROOT/attestation" \
  "$GROUNDING_TARGET_ROOT/api-queries" \
  "$GROUNDING_TARGET_ROOT/federation-graph"
chown -R root:root "$GROUNDING_STATE_ROOT"

compose_service_state() {
  local service="$1"
  docker compose ps --format '{{.Service}} {{.State}}' 2>/dev/null | awk -v s="$service" '$1==s {print $2; exit}'
}

wait_for_compose_service_running() {
  local service="$1"
  local timeout_seconds="${2:-180}"
  local deadline=$(( $(date +%s) + timeout_seconds ))
  local state
  while (( $(date +%s) < deadline )); do
    state="$(compose_service_state "$service")"
    if [[ "$state" == "running" ]]; then
      return 0
    fi
    sleep 3
  done
  return 1
}

recreate_orphans_for_service() {
  local service="$1"
  docker ps -a --format '{{.Names}}' | grep -E "^[0-9a-f]{6,}_coherence-network-${service}-1$" || true
}

wait_for_recreate_orphans_gone() {
  local service="$1"
  local timeout_seconds="${2:-60}"
  local deadline=$(( $(date +%s) + timeout_seconds ))
  local orphans
  while (( $(date +%s) < deadline )); do
    orphans="$(recreate_orphans_for_service "$service")"
    if [[ -z "$orphans" ]]; then
      return 0
    fi
    log "waiting for recreate orphan removal for ${service}: $(echo "$orphans" | tr '\n' ' ')"
    sleep 2
  done

  orphans="$(recreate_orphans_for_service "$service")"
  if [[ -n "$orphans" ]]; then
    log "clearing recreate orphans still present for ${service}: $(echo "$orphans" | tr '\n' ' ')"
    echo "$orphans" | xargs -r docker rm -f >/dev/null 2>&1 || true
  fi
}

wait_for_service_container_names_gone() {
  local service="$1"
  local timeout_seconds="${2:-60}"
  local deadline=$(( $(date +%s) + timeout_seconds ))
  local names
  while (( $(date +%s) < deadline )); do
    names="$(containers_for_service "$service")"
    if [[ -z "$names" ]]; then
      return 0
    fi
    log "waiting for container name release for ${service}: $(echo "$names" | tr '\n' ' ')"
    sleep 2
  done

  names="$(containers_for_service "$service")"
  if [[ -n "$names" ]]; then
    log "clearing container names still present for ${service}: $(echo "$names" | tr '\n' ' ')"
    echo "$names" | xargs -r docker rm -f >/dev/null 2>&1 || true
  fi
}

wait_for_rebuild_recreate_orphans_gone() {
  local service
  for service in "$@"; do
    wait_for_recreate_orphans_gone "$service"
  done
}

# Both images are built from the target commit on every deploy, so each running
# container can be held to it. Unchanged sources come from the build cache.
REBUILD_SERVICES="api web"

build_started="$(date +%s)"
log "docker compose build ${REBUILD_SERVICES}"
# shellcheck disable=SC2086 -- intentional word-splitting on service list
docker compose build --build-arg "DEPLOYED_SHA=${TARGET_SHA}" ${REBUILD_SERVICES} 2>&1 | tee -a "$LOG_FILE"
build_ended="$(date +%s)"
build_elapsed=$((build_ended - build_started))
log "TIMING: docker compose build took ${build_elapsed}s"

up_started="$(date +%s)"
# --wait holds the command until the new containers report healthy (per
# their HEALTHCHECK), so we never declare "deployed" while Traefik is
# still routing to a half-warm container. --wait-timeout 180s matches the
# wait_for_running deadline used below for the legacy state-only check.
# --force-recreate guarantees a fresh container even when the image hash
# didn't change — a build that's an all-cache-hit produces the same image,
# and without --force-recreate compose would skip the restart, leaving the
# running container's env (GIT_COMMIT_SHA, DEPLOYED_SHA) at the old values.
# That was the silent-skip pattern that pinned production at 4183d306 for
# 5h+; we never again trust compose's "no config change detected" verdict.
# If --wait is unsupported by the installed compose version, fall back to
# plain `up -d --force-recreate`.
# Clear leftover hash-prefixed containers from a prior interrupted recreate
# (e.g. `998358986afb_coherence-network-api-1`). --force-recreate builds a
# temp-named container then renames it onto the canonical name; if an earlier
# run died mid-swap, the orphan keeps the name and every later recreate fails
# with "container name ... already in use". Removing only the hash-prefixed
# strays leaves the live container running — no downtime in the common case.
orphans="$(docker ps -a --format '{{.Names}}' | grep -E '^[0-9a-f]{6,}_coherence-network-[a-z0-9-]+-1$' || true)"
if [[ -n "$orphans" ]]; then
  log "clearing recreate orphans: $(echo "$orphans" | tr '\n' ' ')"
  echo "$orphans" | xargs -r docker rm -f >/dev/null 2>&1 || true
fi
# Docker may report async removal-in-progress for the hash-prefixed
# recreate container. Wait until names are actually released before asking
# compose to start the same service again.
# shellcheck disable=SC2086 -- intentional word-splitting on service list
wait_for_rebuild_recreate_orphans_gone ${REBUILD_SERVICES}
log "docker compose up -d --wait --wait-timeout 180 --force-recreate ${REBUILD_SERVICES}"
# shellcheck disable=SC2086 -- intentional word-splitting on service list
if ! docker compose up -d --wait --wait-timeout 180 --force-recreate ${REBUILD_SERVICES} 2>&1 | tee -a "$LOG_FILE"; then
  log "docker compose up --wait failed or unsupported; falling back to plain up -d --force-recreate"
  # shellcheck disable=SC2086
  if ! docker compose up -d --force-recreate ${REBUILD_SERVICES} 2>&1 | tee -a "$LOG_FILE"; then
    # Last resort for the name-swap conflict: stop+remove the services
    # outright (compose-aware), then bring them up clean. Costs a few seconds
    # of downtime per service but never wedges on a held name. This is the
    # manual recovery (`compose rm -fs` + `up -d`) that resolved it by hand.
    log "force-recreate still conflicted; stop+remove then clean up -d"
    # shellcheck disable=SC2086
    docker compose rm -fsv ${REBUILD_SERVICES} 2>&1 | tee -a "$LOG_FILE" || true
    # shellcheck disable=SC2086 -- intentional word-splitting on service list
    wait_for_rebuild_recreate_orphans_gone ${REBUILD_SERVICES}
    # shellcheck disable=SC2086
    docker compose up -d ${REBUILD_SERVICES} 2>&1 | tee -a "$LOG_FILE"
  fi
fi
up_ended="$(date +%s)"
up_elapsed=$((up_ended - up_started))
log "TIMING: docker compose up took ${up_elapsed}s"

# Post-condition: every targeted service MUST end up running. The recreate
# dance — and its rm-then-up recovery — can silently leave a service down.
# That took the whole site offline once: api came back, web did not,
# and nothing noticed for ~an hour. Never declare a deploy done with a
# service missing; clear orphans for it, recreate, and fail loudly if it
# still won't start. This only touches services that are NOT running, so it
# can't disturb a healthy one.
# shellcheck disable=SC2086 -- intentional word-splitting on service list
for svc in ${REBUILD_SERVICES}; do
  if ! docker ps --format '{{.Names}}' | grep -qx "coherence-network-${svc}-1"; then
    log "post-deploy: ${svc} is NOT running — clearing orphans and forcing a clean recreate"
    docker ps -a --format '{{.Names}}' | grep -E "(^|_)coherence-network-${svc}-1$" | xargs -r docker rm -f >/dev/null 2>&1 || true
    wait_for_recreate_orphans_gone "$svc"
    docker compose up -d "${svc}" 2>&1 | tee -a "$LOG_FILE" || true
    sleep 3
    if docker ps --format '{{.Names}}' | grep -qx "coherence-network-${svc}-1"; then
      log "post-deploy: ${svc} recovered"
    else
      log "FATAL post-deploy: ${svc} STILL not running after clean recreate — site may be degraded"
    fi
  fi
done

# Wait for both containers to reach the "running" state in docker compose.
# The deeper health check is left to the workflow's Verify Public Deployment
# step, which curls the real public domain through the full request path
# (Traefik, Cloudflare, TLS). That sensor sees the organism the way every
# caller sees it and is the truth. Anything we could check here locally is
# a thinner, redundant version of the same question, and the previous
# `docker compose exec api curl` shape caught a false failure when curl
# happened not to be present inside the api container image.
wait_for_running() {
  local service="$1"
  wait_for_compose_service_running "$service" 180
}

# Raise any service a prior cancelled rollout left stopped before the hard
# checks below — they verify the whole body, not only the rebuilt scope.
ensure_all_services_up || true

if wait_for_running api; then
  log "api container running"
else
  log "FAIL: api container did not reach running state within 180s"
  exit 1
fi

if wait_for_running web; then
  log "web container running"
else
  log "FAIL: web container did not reach running state within 180s"
  exit 1
fi

retire_sibling_kernel_routers || exit 1
verify_api_public_host_route || exit 1

# Post-deploy assertion: each running container carries TARGET_SHA in its image
# label and answers from inside. A build cache-noop or a missed restart keeps
# the old label and fails here instead of leaving a stale body in place. A
# container that is "running" may still be binding its port, so the answer is
# polled within a readiness budget.
answers_locally() {
  case "$1" in
    api) docker compose -f "$COMPOSE_ROOT/docker-compose.yml" exec -T api \
           curl -fsS --max-time 30 -o /dev/null http://127.0.0.1:8000/api/ping ;;
    web) docker compose -f "$COMPOSE_ROOT/docker-compose.yml" exec -T web \
           wget -q -T 30 -O /dev/null http://127.0.0.1:3000/ ;;
  esac >/dev/null 2>&1
}

verify_running_service() {
  local service="$1" revision attempt
  revision="$(running_revision "$service")"
  if [[ "$revision" != "$TARGET_SHA" ]]; then
    log "FAIL: running ${service} carries ${revision:0:12} but target=${TARGET_SHA:0:12}"
    return 1
  fi
  for ((attempt = 1; attempt <= 6; attempt++)); do
    if answers_locally "$service"; then
      log "Post-deploy verify: ${service} answers at ${revision:0:12} ✓"
      return 0
    fi
    log "Post-deploy verify: ${service} not answering yet (attempt ${attempt}/6); waiting 5s…"
    sleep 5
  done
  log "FAIL: ${service} never answered within the readiness budget — check its startup logs"
  return 1
}

verify_running_service api || exit 1
verify_running_service web || exit 1

stabilize_api_after_maintenance || exit 1

log "Deploy complete (${TARGET_SHA:0:12}) — public health check runs next in CI"

# GitNexus sidecar (per specs/gitnexus-integration-experiment.md). Non-blocking:
# any failure is logged and the deploy still succeeds. The trial's spec
# explicitly counts install/staleness incidents as data, not setup bugs.
INSTALL_GITNEXUS="${COMPOSE_ROOT}/install-gitnexus.sh"
if [[ -x "$INSTALL_GITNEXUS" ]]; then
  REPO_DIR="$REPO_DIR" COMPOSE_ROOT="$COMPOSE_ROOT" LOG_FILE="$LOG_FILE" \
    "$INSTALL_GITNEXUS" || log "gitnexus: install script returned non-zero (deploy continues)"
else
  log "gitnexus: install script not present at $INSTALL_GITNEXUS (skipped)"
fi
