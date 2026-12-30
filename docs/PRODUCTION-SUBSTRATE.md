# Production substrate

This is the current production memory for API, web, native Form execution, and
durable data. Railway, Supabase, the deleted kernel-router overlay, and sibling
kernel deployment paths are historical rather than live topology.

## Current topology

| Surface | Current carrier |
|---|---|
| Public API | `https://api.coherencycoin.com` |
| Public web | `https://coherencycoin.com` |
| Host | Hostinger VPS `187.77.152.42` |
| Deploy root | `/docker/coherence-network` |
| Repo on host | `/docker/coherence-network/repo` |
| Front proxy | Traefik behind Cloudflare |
| Runtime services | `api`, `web`, `postgres` in Docker Compose; NUMS beside them |
| Form runtime inside API | c-bootstrapped `fkwu` |
| Form CLI in the image | Form-built `form-cli` v3 bundle |

NUMS owns `api.coherencycoin.com` (Traefik priority 350). It lives in the
coherence-seed repository and is deployed on its own. `api:8000`, the one Python
service, answers `/api/grocery` and `/api/household` there at priority 400. There
is no forwarding between the two.

The recipes under `api/app/form_recipes/` carry that service's calculations and
execute directly on fkwu.

The image retains the canonical source home under `/app/form`, with stdlib at
`/app/form/form/form-stdlib` and the original `/app/form/control` and
`/app/form/runtime` directories. No duplicated import tree or runtime-source
alias defines another authority.

PostgreSQL owns the application state.

## Configuration and credentials

Do not paste credentials into chat, docs, logs, commits, shell history, or task
cards.

Current production carriers are:

- VPS configuration: `/root/.coherence-network/config.json`
- VPS Compose secrets: `/docker/coherence-network/.env`

Postgres is internal to the Docker Compose network and is not publicly
exposed. Application configuration remains file-backed. Do not add
environment-variable fallbacks to application code.

## Direct database observation

When database state itself is the subject, observe it inside the VPS without
printing credentials:

```bash
ssh -i ~/.ssh/hostinger-openclaw root@187.77.152.42 <<'SH'
cd /docker/coherence-network
docker compose exec -T postgres sh -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select current_database(), current_schema(), count(*) from graph_nodes;"'
SH
```

This is a database observation, not a second application execution path.

## Runtime identity

The image builds fkwu from the pinned submodule and builds `form-cli` through
`gate/form-cli-build-run.bml`. The native CLI bundle consists of:

- `form-cli`
- `form-cli.fkb`
- `form-cli.native.attestation`
- `form-cli.source.id`

Each image names its commit in the `org.opencontainers.image.revision` label; the
website also answers it at `/version.json`.

Release `296bfa2a0728` pins kernel `0563230ff11e`; its native build published
source identity `c835bb8d8cee24f8`. Its production receipt lives in
`docs/system_audit/commit_evidence_2026-10-18_deployed_floor.json`.

## Verification boundary

For an ordinary application release, reuse the rollout's public identity and
API/web readings. Read an affected claim again only when changed inputs or a
new finding give it work. fkwu itself receives focused validation only when
its runtime changes. Sibling kernels are never routine release gates.

```bash
./scripts/verify_web_api_deploy.sh
curl -fsS https://api.coherencycoin.com/api/health | jq .
curl -fsS https://coherencycoin.com/version.json
```
