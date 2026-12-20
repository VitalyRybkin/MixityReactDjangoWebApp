# Mixity production release and rollback

Phase 5.2D.4A is prepared for owner review. Production has not been changed.
Rehearse the first upgrade, interruptions and both rollback paths with disposable
data in Phase 5.2E before allowing a master deployment.

## Before the first release

1. Use the existing deployment account and checkout at
   `/opt/MixityReactDjangoWebApp`. Confirm that HEAD describes the running
   release, the tracked tree is clean, and the original Compose project and
   volume names match. The helper uses `docker-compose.yml` explicitly. Resolve
   any host-only overrides before deploying. PostgreSQL and ClamAV must be
   running and healthy. For a corrective release, backend, frontend, Daphne
   and Redis can be stopped. Leave their containers intact for identification.
2. Check Git read access, Python 3 with TLS, Docker Engine, Buildx, Compose with
   `up --wait`, and the account's private home directory. The VPS must reach
   `https://app.mixity.ru` through the public proxy. Allow space for a build,
   retained images and a full dump. The default free-space floor is 5 GiB
   on the checkout, Docker data root and release storage. Set a higher positive
   integer `MIXITY_MIN_FREE_GIB` in the remote deployment environment if needed.
3. Keep the existing `backend/.env.docker`, `backend/credentials/seed_users.json`,
   `backend/repairs/seals/mishenkin.png` and configured
   `backend/credentials/ca-cert.crt`. Verify mount readability by the container
   user. Confirm the application database is the running `db:5432` service's
   `POSTGRES_DB` and uses the public schema. Leave secrets and Compose settings
   unchanged throughout the release and rollback window.
4. The legacy checkout lacks the new provisioning target. In a separate
   trusted checkout of the reviewed revision follow the
   [Bitwarden provisioning instructions](../backend/notifications/README.md#provisioning-on-an-authorized-host).
   Transfer only the generated `app.env` and `redis_password` pair over an
   approved secure channel to `backend/credentials/notifications/` on the VPS.
   The deployment account must own the directory (0700) and files (0600).
   Never build the old checkout with these files present. Older images may
   contain credentials and must remain private.
5. The owner installs and tests the [external Nginx includes](../backend/notifications/README.md#owner-installation-on-the-vps)
   from the reviewed checkout before deployment. Keep the site backup path.
   A full WebSocket upgrade becomes possible once the new frontend is live.
   The workflow never changes Nginx on the host.
6. Review migrations for compatibility with the previous application, including
   its normal startup and seed commands. The first notifications migration adds
   a table. Require an independent recovery plan for incompatible changes.
   Confirm scheduled backups are current and a restore has been rehearsed.

### Checkout permissions

Deployment and rollback use umask `022` only for `git checkout`. Git normally
creates source files with mode `0644` and directories and tracked executables
such as `scripts/monitor.sh` with mode `0755`. The helper restores the previous
mask even if checkout fails. The release process otherwise uses `077`. Keep
credentials, backups, release records and monitoring state private.

Git can leave unchanged paths at their previous modes. After upgrading the
helper, verify checkout traversal, script execution and Compose discovery as
the timer account. Check `test -x scripts/monitor.sh`, `test -r deploy/monitor.py`
and `docker compose config --services` from the checkout. Correct any stale
permissions on the affected source paths individually. Avoid recursive
permission changes. A separate account also needs authorized Docker and
Compose environment access.

## What the workflow does

The existing master push and manual dispatch gates, test dependencies,
production environment and SSH permissions apply. The runner sends the release
helper from the tested SHA over SSH. The helper locks this checkout's release
operations, fetches that commit and checks it out detached. It never follows a
moving branch tip. A missing commit fails the release.

The helper looks up containers with `docker compose ps --all -q`. It requires
exactly one container per application service, including Redis and Daphne when
configured. A missing container, multiple matches (including one-off containers),
an invalid image ID or different Gunicorn and Daphne images block the release.
Investigate the project, container IDs and image history before proceeding.
Never substitute a tag for a missing ID.

Each attempt records the previous HEAD and container image IDs in
`~/.local/state/mixity/releases/<SHA>-<unique>/previous.json` and creates local
retention tags with a matching `images.json` Compose override. Save the exact
record path printed by the workflow. The legacy build-only services also get
retention tags. No images are pruned.

After checking the incoming Compose configuration, database destination and
Redis credential pair, the helper builds `backend` first and builds `frontend`
only after the backend build succeeds. Both blocking builds use the full tested
SHA tags and share one 1,800-second deadline; this is the total build budget,
not 1,800 seconds per image. The GitHub Actions deploy job has no explicit
`timeout-minutes`; the release helper enforces this build deadline. Daphne
shares the backend image. After both builds, the helper verifies the local
application image IDs before creating a backup or activating the release. The
Redis image is pulled only when missing. Disk checks repeat after the builds
and backup.

Serialization is intended to reduce overlapping CPU and memory demand. It is
motivated by REST timeouts observed while uncached backend and frontend builds
overlapped on the tested 2-CPU, 3.8-GiB host. Schedule deployments during low
activity. Sequential builds do not eliminate resource spikes from either
individual build, so API responsiveness can still be affected while one image
is building; no performance improvement is implied without runtime measurement.

Before starting any new container the helper streams a custom-format dump
from the running PostgreSQL container to a private `database.partial`. It
checks the archive list for Django migration data and uses
[`pg_restore` in script mode](https://www.postgresql.org/docs/17/app-pgrestore.html)
to read the archive into `/dev/null` without executing SQL. Only a validated
archive becomes `database.dump`. This checks readability. A restore rehearsal
is still required. Protect these files as production data. They are outside
scheduled backup rotation. Review disk usage and retention separately.

The existing Gunicorn entrypoint runs migrations, configured seeding and
static collection. Recreating the frontend refreshes its Gunicorn address.
Redis and Daphne start separately. Every notification activation force-recreates
Redis along with both Python services, including on rollback. This refreshes
file mounts and environment values even when tags and paths are unchanged.
Expect loss of ephemeral subscriptions and in-flight signals. Clients should
reconnect and refresh REST history. Targeted service updates leave PostgreSQL,
ClamAV and named volumes in place. Allow a maintenance window for container
replacement. Successful releases record the running image IDs in `deployed.json`.

After activation the helper separately requires running containers, exact image
IDs and healthy probes. It compares the mounted Redis secret with the host file
in memory and requires an authenticated Redis PING from each of Gunicorn and
Daphne using its own application settings. Each check has a one-second connect
timeout, two-second socket timeout, six-second process alarm and ten-second
Compose limit. A healthy Redis self-check alone cannot pass this gate.
Readiness also includes `migrate --check`, HTTPS API JSON and a certificate-verified
[WebSocket upgrade](https://www.rfc-editor.org/rfc/rfc6455.html#section-4.1)
through both Nginx layers. The probe checks the 101 response and challenge,
then disconnects without a JWT. Complete the [authenticated smoke tests](../backend/notifications/README.md#verification-and-remaining-production-prerequisites)
with authorized test accounts. Check protected media and static assets too.

For later maintenance on a successful release, set both tag variables in every
new shell before using Compose commands that can replace containers.

```bash
cd /opt/MixityReactDjangoWebApp
sha=$(git rev-parse HEAD)
export MIXITY_BACKEND_TAG="$sha" MIXITY_FRONTEND_TAG="$sha"
docker compose -f docker-compose.yml ps
```

## Redis credential rotation

1. Schedule a maintenance window separate from code changes. Pause other
   releases and drain traffic. Confirm HEAD is a tested notification release
   with this helper. Keep the prior credential pair recoverable in the approved
   secret store until verification completes. The helper does not save copies of
   the credential pair.
2. Change the password in the notification vault item. Follow the
   [provisioning procedure](../backend/notifications/README.md#provisioning-on-an-authorized-host)
   to install both `app.env` and `redis_password` from the same item revision.
   Complete both replacements before continuing. Never print expanded Compose
   configuration, inspect container environments, enable shell tracing or put
   secrets in command arguments. Keep the pair fixed throughout activation.
3. Use the normal release helper on the same tested commit from the deployment
   checkout. This performs the build, backup and startup steps above and creates
   a new release record. Do not restart individual containers. An atomic file
   replacement can leave Redis mounted on the previous saved file.

   ```bash
   python3 -I -u deploy/release.py "$(git rev-parse HEAD)"
   ```

4. Require verified readiness and check authenticated delivery across sessions
   before restoring traffic. If rotation fails, suspend releases and check the
   checkout, release record and live image IDs first. Image rollback uses the
   **currently provisioned pair**. It cannot undo a credential change. To revert
   credentials, restore both prior files from the secret store if safe, then
   repeat coordinated activation on the confirmed revision and verify again.
   Resolve any incomplete rollback first. Never reinstate a compromised password.

## Rollback

A command or readiness failure after checkout triggers rollback and fails the
workflow even if recovery succeeds. Before activation the helper restores
the checkout and verifies the unchanged stack. If a service was already stopped,
that verification can fail. The helper does not start containers before a
validated backup during a corrective deployment. Once activation begins, it
checks retained IDs, restores the old Git configuration and uses the image
override with builds and pulls disabled. On a first-release rollback it stops
Daphne and Redis and checks the legacy API with the production Host. On a
notification-aware rollback it verifies Redis, Daphne and WSS as well.
Failed verification or incomplete cleanup requires owner intervention.

For an owner-requested rollback of a *successful* release, stop concurrent
deployment activity, confirm schema compatibility, and set `RECORD` to that
release's absolute record directory. Use the deployment account.

```bash
set -eu
cd /opt/MixityReactDjangoWebApp
python3 -I -u deploy/release.py rollback "${RECORD:?}"
docker compose -f docker-compose.yml -f "$RECORD/images.json" ps
```

The command checks the current commit and all four deployed image IDs against
the record, including stopped containers. It checks retained tags before
replacement. Missing, ambiguous or changed identities block recovery. A stopped
service is acceptable only for identification. Recovery requires the restored
services to run and pass readiness. Notification-aware recovery also validates
the provisioned credential pair and repeats both application PINGs.
Keep using both Compose files for maintenance on the restored release.
Verify HTTPS, business requests and static assets. After returning to a legacy
frontend the owner can [remove the external includes](../backend/notifications/README.md#owner-installation-on-the-vps)
using the saved site backup. Scheduled backup commands are unchanged.

**Application rollback never restores PostgreSQL or reverses migrations.**
After the notification migration, **deactivate users instead of deleting them**
while legacy code runs. Set `is_active=False` and suspend bulk deletions and
cleanup jobs that delete users. Legacy Django does not know about the actor and
recipient foreign keys in notification history and cannot manage those references.
Resume deletions only after returning to compatible code and reviewing the data.

The old entrypoint still runs its normal initialization. Database writes,
seed changes and shared media/static contents survive rollback. If the SSH
session or host dies, or recovery fails, suspend further releases. Compare
HEAD, the record and live image IDs before restarting anything. Retain all
artifacts, investigate service health privately and escalate incompatible
schema or data issues for an owner-approved recovery. Never restore a partial
archive or discard newer writes automatically.

## Notification monitoring

The existing timer entrypoint is `scripts/monitor.sh`. It discovers service
names with `docker compose config --services`. Legacy projects with neither
Redis nor Daphne skip the notification checks. When either is configured,
the monitor checks both containers independently and runs `deploy/monitor.py`.
Failed or empty discovery raises a degraded alert and still attempts both
containers, public probes, pending alerts and storage checks. Core service
failures remain critical. The monitor never starts services or removes artifacts.

The same SMTP sender and `/etc/mixity/monitor.env` handle all alerts.
Notification-only failures use `[Mixity DEGRADED] Notification delivery`
and leave the core exit status at zero. Core critical problems retain the
existing subject and exit 1, including any degradation in the same email.
Warnings and starting containers remain journal-only. The public checks reuse
the release helper's HTTPS API and WSS probes. An upgrade verifies transport
through both proxies. Authenticated delivery still needs a separate smoke test.

| Signal | Interpretation |
| --- | --- |
| Application Redis connectivity | With healthy Redis, each healthy Python service runs its own bounded authenticated PING. A failure is degraded. Check the credential pair, network and last coordinated recreation. |
| Redis memory | Warn at 80% of maxmemory, flag degradation at 90%, a missing limit, maxmemory at or above the container limit, or unexpected eviction policy. |
| Redis errors | Read [INFO](https://redis.io/docs/latest/commands/info/) using the mounted secret inside Redis. Report new OOM replies and rejected calls for Channels write and script commands. Totals can overlap. They do not measure lost notifications. |
| Publication failures | Count the Django `notifications.services.events` publication warning in the current Gunicorn container's [Docker logs](https://docs.docker.com/reference/cli/docker/container/logs/). The first scan covers five minutes, then each scan continues from the last successful read. Rotation, container replacement or the 5,000-line cap can hide older failures. |
| Retention | Count distinct retained Docker image IDs and sum deployment dump and partial file sizes. Check Docker and release filesystems at the existing 80%/90% disk thresholds and warn below `MIXITY_MIN_FREE_GIB` (default 5). Shared layers are accounted for by filesystem usage. |

The monitor atomically saves the scan timestamp, Redis run ID and counters in
`~/.local/state/mixity/monitor.json` together with pending numeric counts and
an opaque batch ID. It stores no raw logs, message bodies or credentials.
A new Redis process or missing state starts a new baseline and counts existing
nonzero errors once. New publication failures, OOM errors and rejected writes
accumulate until SMTP succeeds. Missing SMTP configuration or a failed send
leaves the batch pending for the next scheduled check, even on quiet scans.
A successful degraded or combined critical email acknowledges that batch.
The next scan reports only new transient observations. Persistent faults still
alert on each invocation. A crash or failed state update after sending can
cause duplicate delivery. Check the journal for state and acknowledgment warnings.

Set `MIXITY_MONITOR_STATE` to a private writable file path if needed. Allow the
timer account to create a sibling lock file and temporary files for replacement.
Keep the state across releases. If the timer account differs from
the deployment user, set `MIXITY_RELEASE_DIR` to the actual release directory
and check access without making backups public. Set these in the service
environment before the script runs. SMTP settings load only at alert time.

On Beget, deployment and hourly monitoring both run as `deploy`. The service
and timer have been restored and SMTP delivery verified. Systemd units and
any host-side deduplication or recovery wrapper are outside this checkout.
After account or timer changes, confirm the timeout, state permissions and
alert handling, including the degraded subject. Rehearse a temporary SMTP outage
with synthetic publication and rejected-write events, verify the next quiet
scan delivers them and check the following scan is quiet. No separate recovery
sender is installed.
