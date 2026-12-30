# Coherence Network — Deploy Guide

Production runs on the Hostinger VPS, not Railway. The current API and web
domains are:

- API: `https://api.coherencycoin.com`
- Web: `https://coherencycoin.com`

Read [`PRODUCTION-SUBSTRATE.md`](PRODUCTION-SUBSTRATE.md) before touching
database access or deployment credentials.

## Quick Deploy

Land a kernel dependency before the application PR that pins it. Deploy the
merged application commit through Hostinger Auto Deploy and read the website's
`/version.json` once the rollout completes. Reuse focused evidence while its
source and inputs hold; a new failure gives its owning surface new work.

Delivery policies live here as care reminders. Read review findings against the
current source, preserve useful findings with their owner, and observe only the
changed claim. Approval counts, resolved-thread flags, linear-history rules,
and routine broad suites do not gate landing. Main's active ruleset retains
branch-deletion and force-push protection, which also preserves the protected
ref identity.

The reminder itself is Form/BML:

```bash
cd form && ./fkwu ../api/app/form_recipes/delivery_care.bml
```

Three things run in production. This repository deploys two of them: the website
(`web`) and the groceries and household service (`api`). The third, NUMS, is the
public API; it lives in the coherence-seed repository and is deployed on its own.

`api.coherencycoin.com` belongs to NUMS (Traefik priority 350). The `api` service
answers only `/api/grocery` and `/api/household` there, at priority 400, on the
rule `ensure_public_host_routes` keeps in the host's compose file. `/api/ping`
from outside is NUMS; the container's own `/api/ping` is its liveness probe.

PostgreSQL owns the application state.

Hostinger deploy runs on a changed release or explicit request. The independent
public-deploy contract is available on demand; scheduled redeploys and scheduled
full-suite gates have retired.

Native image builds mount tmpfs at `/dev/shm`. fkwu's shared cell/program
arenas grow with the Form compilation; Docker's default 64 MiB mount caused
`SIGBUS` during `bml-floor-compile.fk` in run 39130139264. Keep the native build
on that shared-memory surface. Image assembly verifies artifact integrity;
runtime observations belong to the changed claim and release receipt.

The VPS's former five-minute redeploy cron is retired too. The Form/BML
`deployment_schedule_care.bml` action preserves the prior crontab on the host
and removes only the recurring deploy entry. Other schedules stay with their
owners.

The API image carries the groceries and household service (`/api/grocery/*`,
`/api/household/*`, `/api/ping`), nothing else. A
release copies no content into the running container.

Every deploy builds both images from the target commit. It is done when each
running container carries that commit in its `org.opencontainers.image.revision`
label and answers from inside: `/api/ping` for `api`, `/` for `web`. The public
check then reads API health, groceries, the web root, CORS and the commit in
`https://coherencycoin.com/version.json`. A newer `main` commit is queued work.
When another surface signals an issue, follow that finding at its source.

Keep the image's native source home coherent: `/app/form/form/form-stdlib`,
`/app/form/control` and `/app/form/runtime` retain the pinned checkout layout.
The image owns these resources; the transitional live-copy repair is retired.

The native build and form-cli private-body flow enumerate source copies with
Form's `source-tree.bml`. Docker snapshots need no usable Git metadata: actual
files own the source set, and the existing sealed closure owns build identity.
The retired `git ls-files` call mistook a refused snapshot pointer for an empty
body. Keep that finding at the source reader, not a Docker-specific bypass.
This consumer pins immutable fkwu source commits from kernel `main`; `.gitmodules`
tracks that same authority. The optional curated distribution is not a second
place to author fixes or a release gate. The accepted source seal and observed
image establish the deployed revision. Keep retired limitations retired on main
as well as in any distribution carry.
Native bundle copy publication carries recipe, attestation and the
source-ID derivative from that same verified seal, with the executable renamed
last. Keep missing bundle artifacts with that publisher rather than synthesizing
identity in Docker or a host-language adapter.
A failed build may advance the VPS checkout without advancing the running
images, so a deploy rests only when the checkout and both containers' labels
name the target commit. Build caching follows the pinned Form source.

Publish retiring host carrier files by same-directory rename. Transfer to an
`.incoming` name, set its mode, then rename it into place. A running Bash
process keeps its open inode while a later release receives the new file.
Overwriting that open file caused a parse error after a successful native build
when a second runner synced the carrier at 13:23:51 UTC on 2026-10-18.

**The images do NOT build from the VPS repo checkout.** Each service in
`/docker/coherence-network/docker-compose.yml` builds from a GitHub context
**pinned to a commit SHA**:

```yaml
context: https://github.com/seeker71/Coherence-Network.git#<sha>
```

`git pull` in `/docker/coherence-network/repo` alone deploys nothing. The merged
release triggers Hostinger Auto Deploy; its explicit dispatch accepts a commit
SHA when a release needs resuming. The deploy carrier advances the pinned image
contexts. The compose file itself is edited on the host.

Note: the SHA pin is shared across services (api, web);
updating it moves them all, and `up -d` recreates containers whose config
changed even if their image did not rebuild. Verify the SHA is a commit in
*this* repo before patching — `git branch --contains $NEW_SHA` should answer.

## Infrastructure

| Part | Current value |
|---|---|
| VPS | `187.77.152.42` |
| SSH key | `~/.ssh/hostinger-openclaw` |
| Deploy root | `/docker/coherence-network` |
| Repo on VPS | `/docker/coherence-network/repo` |
| Services | `api`, `web`, `postgres`; NUMS beside them, deployed from coherence-seed |
| Proxy | Traefik behind Cloudflare |
| Production DB | Internal Docker Compose Postgres service |

Secrets and DB credentials live in config files on the VPS and in local
machine-only overlays. Do not commit or print them.

## DB Checks

Use the safe current procedure in
[`PRODUCTION-SUBSTRATE.md`](PRODUCTION-SUBSTRATE.md#direct-production-db-proof).
Postgres is internal to the Docker network. Do not chase Railway Postgres,
Supabase pooler credentials, or shell `DATABASE_URL` as the current production
path.

## CI/CD Validation

The public contract validates the current public API and web domains. When a
check reports SHA drift while Hostinger deployment is still running, treat it as
rollout lag and re-run the deploy verifier after the host update completes:

```bash
gh run list --repo seeker71/Coherence-Network --branch main --limit 5
gh run watch <run-id> --repo seeker71/Coherence-Network
./scripts/verify_web_api_deploy.sh https://api.coherencycoin.com https://coherencycoin.com
```

## Failure Triage

1. Check latest `main` checks.
2. SSH to the VPS and inspect compose status:
   `cd /docker/coherence-network && docker compose ps`
3. Inspect API/web logs:
   `cd /docker/coherence-network && docker compose logs --tail=200 api web`
4. Rebuild/restart only the affected service when possible.
5. Re-run public deploy verification.

## Historical Note

Railway was a previous deployment path and its old URLs appear in historical
docs, tests, and audit records. It is not the current production system.
