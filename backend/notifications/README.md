# Mixity notification sockets

PostgreSQL holds the authoritative recipient history and read timestamps. The socket
signals when clients should refresh their personal REST data. A reconnect can miss
events. Refresh history and unread count after the authenticated acknowledgment and
after invalidations. Coalesce bursts and tolerate duplicate or out-of-order signals.
There is no replay cursor or delivery guarantee.

## Local development

Run these commands from `backend/` on macOS or Linux (GNU Make 3.81 works).
Use Python 3.10+ for the launcher, uv with the project's Python 3.12 environment
already synced (`uv sync --locked --all-groups`), Redis 7, Node 22.12+ with npm
and installed frontend dependencies, `lsof` and `ps`. Prepare a migrated local
database and `credentials/.env` (or `ENV_FILE`) first. The launcher does not
install packages, migrate, seed, edit settings or clear Redis.

Example for Bash or Zsh on macOS, with a dedicated local Redis:

```sh
cd backend
export PATH="$HOME/.local/bin:$PATH"
export DJANGO_DEBUG=true DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
export NOTIFICATIONS_REDIS_URL=redis://127.0.0.1:6379/0
export NOTIFICATIONS_REDIS_PREFIX=mixity_local
export NOTIFICATIONS_WS_ORIGINS=http://127.0.0.1:5173
make dev-status
make dev
```

Open http://127.0.0.1:5173. Vite proxies /api and /admin to Django and
/ws/notifications/ to Daphne. Use the same settings in all terminals.
Alternatively start each foreground command in its own terminal:

| Command | Loopback port | Service |
| --- | --- | --- |
| `make redis` | 6379 | Protected Redis, persistence disabled |
| `make run` | 8000 | Django with autoreload |
| `make daphne` | 8001 | Daphne serving backend.asgi |
| `make frontend` | 5173 | Vite with HMR and strict port |

`make dev` checks listeners before starting anything. It waits for Redis PONG,
then both backend /api/health/ responses (including database connectivity),
then the Vite index. Each service has a 35-second readiness deadline plus
any in-flight probe. A second launcher in the same checkout is refused.
Verified running services are reused. If all are running the command exits.
Ctrl+C, SIGTERM, startup errors and managed process exits stop only the
new process groups, including autoreload and npm children. After five seconds
remaining groups receive SIGKILL. A forced kill of the supervisor itself
cannot run cleanup.

### Troubleshooting

- `make dev-status` reports PIDs without starting or stopping anything.
  OCCUPIED or UNVERIFIED means a listener cannot be identified as the
  expected service in this checkout. UNREADY means the probe failed.
  Check `lsof -nP -iTCP:5173 -sTCP:LISTEN` (substitute the affected port).
  Stop conflicts from their original terminal. IPv6-only localhost servers
  must be restarted on 127.0.0.1. Check both backend health URLs with
  `curl http://127.0.0.1:8000/api/health/` and the same path on port 8001.
- `redis-cli -h 127.0.0.1 -p 6379 ping` should return PONG. Use only a
  dedicated local instance. Existing Redis configuration is left intact.
  For authenticated Redis or another port use individual commands with
  matching settings. The alternative frontend guide uses port 6381.
- For WebSocket ECONNREFUSED check Daphne on 8001 first. Run `make daphne`
  if missing. Open Vite at the exact allowed browser origin. For handshake
  errors check NOTIFICATIONS_WS_ORIGINS and for missing notifications compare
  the Redis URL and prefix across processes. Health checks do not test delivery.

Run `python3 -m unittest scripts.test_dev` for focused checks. Set
`MIXITY_DEV_INTEGRATION=1` for real processes on temporary ports with SQLite.

Daphne serves Django HTTP and `ws://127.0.0.1:8001/ws/notifications/`.
Gunicorn continues to use `backend.wsgi`. If HTTP runs separately, give both
processes the same database, JWT settings, Redis URL and prefix. Use different
prefixes for different environments. Redis defaults to `redis://127.0.0.1:6379/0`
and prefix `mixity`. Use a secret-provided URL for credentials, TLS where appropriate,
and a private network. Avoid Redis URL query overrides for timeouts or response decoding.

The settings loader accepts environment variables and the project dotenv file.
`NOTIFICATIONS_WS_ORIGINS` is comma-separated. When omitted it inherits
`DJANGO_CSRF_TRUSTED_ORIGINS`. An empty list denies all handshakes. Supply exact
serialized HTTP(S) origins without a path, trailing slash or wildcard. Missing,
duplicate, malformed or unlisted origins and nonempty query strings are rejected
before acceptance. Origin checks protect browser connections. Every client must
authenticate independently.

## Production Compose configuration (Phase 5.2B, not deployed)

The existing `backend` service owns the only Python image build. Both it and
`daphne` use the local image `mixity-backend:${MIXITY_BACKEND_TAG:-local}`
with pulls disabled. The Dockerfile still installs frozen dependencies and runs
as `django`. The frontend uses `mixity-frontend:${MIXITY_FRONTEND_TAG:-local}`.
The [release and rollback runbook](../../deploy/README.md) covers the tested
SHA tags, retained images and first-release prerequisites. Both `local`
defaults are for development.

| Service | Networks | Startup and health |
| --- | --- | --- |
| `backend` | `mixity_network`, `notification_network` | Gunicorn on 8000 after PostgreSQL and ClamAV are healthy |
| `daphne` | `mixity_network`, `notification_network` | ASGI on 8001 after backend, PostgreSQL and Redis are healthy |
| `redis` | Internal `notification_network` only | Authenticated PING on 6379 |

No new host ports are published. The frontend keeps its existing Gunicorn
dependency and localhost binding. The four named volumes and all existing
mounts are unchanged. Daphne has no media, static, seed or seal mounts.

`MIXITY_STARTUP_MODE=backend` (also the default when unset) runs migrations,
the existing conditional seed command and static collection before executing
Gunicorn. Compose keeps `DJANGO_SEED_DATA=True` for this service.
`MIXITY_STARTUP_MODE=daphne` executes the configured Daphne command directly.
Unknown and empty modes fail. The ASGI target is `backend.asgi:application`
with 8192-byte frame and message limits, 20-second ping interval and 30-second
ping timeout.

Both Python healthchecks require HTTP 200 from their own loopback
`/api/health/` with `X-Forwarded-Proto: https` and `Host` set to
`MIXITY_HEALTH_HOST` (default `app.mixity.ru`). Use a hostname in
`DJANGO_ALLOWED_HOSTS`. Gunicorn starts listening only after initialization.
The Daphne probe verifies ASGI HTTP and the database query. Verify WebSocket
authentication, Redis subscription and cross-process delivery separately.

### Provisioning on an authorized host

The existing `mixity-django-prod` item and `make docker-env-pull` still supply
`backend/.env.docker`. Keep notification credentials out of that item because
PostgreSQL also receives it. Gunicorn and Daphne share the same database,
Django secret key and JWT configuration. Create a separate Bitwarden item
named `mixity-notifications-prod` with these exact custom fields.

| Field | Value |
| --- | --- |
| `REDIS_PASSWORD` | Hidden field with a randomly generated, single-line password of 32–256 printable characters, entered literally |
| `NOTIFICATIONS_REDIS_PREFIX` | `mixity_prod` |
| `NOTIFICATIONS_WS_ORIGINS` | `https://app.mixity.ru` |

Use the existing logged-in Bitwarden CLI, Bash, jq, Make and Python 3.
The target uses `BW_SESSION` or prompts to unlock. The shared generator
passes the session through the environment. Provision before Compose
validation, including before the first deployment of this revision.

```sh
cd backend
make notifications-env-pull
cd ..
docker compose config --quiet
```

The target validates the fields before replacing either file under
`backend/credentials/notifications/` (directory 0700, files 0600).

- `app.env` supplies only the prefix, origin and `NOTIFICATIONS_REDIS_URL`
  to the two Python services. The generator percent-encodes the raw password
  for `redis://:<encoded-password>@redis:6379/0`. Do not pre-encode it.
- `redis_password` contains the same raw bytes without a trailing newline.
  Compose mounts it only into Redis at `/run/secrets/redis_password`.
  The Redis service receives neither the application environment nor database
  credentials.

Keep both files private. Expanded Compose output and container inspection can
expose the URL. Each replacement is atomic individually. If provisioning is
interrupted, rerun it before starting services. After a password change,
follow the [coordinated rotation and recovery procedure](../../deploy/README.md#redis-credential-rotation).
Recreate Redis and both Python containers together. Restarting alone can retain
old environment values or an old file mount. The release helper compares the
mounted secret with the host file and tests authenticated Redis access from
both application environments. A rollback to notification-aware images repeats
these checks with the installed pair. It does not restore prior secrets.

### Redis and failure isolation

The Redis 7.4.12 Alpine startup shell hashes the mounted password and passes
the default user's ACL via stdin to the official entrypoint, which drops
privileges. The ACL removes anonymous access, administrative commands and
`FLUSHALL`/`FLUSHDB`. It allows Channels group membership, sorted sets,
blocking reads, transactions and Lua. Keep this instance dedicated to Mixity.
The probe loads `REDISCLI_AUTH` at runtime and requires exactly `PONG`.

RDB snapshots and AOF are disabled. A tmpfs covers the image's `/data`.
Compose defaults to `MIXITY_REDIS_MAXMEMORY=128mb` and
`MIXITY_REDIS_MEMORY_LIMIT=256m`. Override these in the Compose shell,
keeping substantial headroom for buffers, allocator overhead and fragmentation.
With `noeviction`, memory pressure can cause publication failures. Monitor
memory, rejected writes and publication warnings.

Gunicorn and the frontend can start independently of the Redis and Daphne
processes once the required files are provisioned. Redis failure can delay
best-effort publication or lose signals. REST and PostgreSQL history remain
available. A failed dependency can still make a whole-stack Compose invocation
report failure. Deployment checks must distinguish the affected services.

## Protocol

Connect to `/ws/notifications/`. Send a single UTF-8 JSON text message of at most
8192 bytes. Use an existing SimpleJWT access token only in this first frame.

```json
{"type":"authenticate","token":"<access_token>"}
```

Validation, active user lookup and subscription must finish within five seconds.
The server derives `notifications.user.{user_id}` from the authenticated user and
acknowledges only after Redis group membership succeeds.

```json
{"type":"authenticated"}
```

Further client application messages are forbidden. Obtain a fresh access token over
HTTP and reconnect before expiry. The server ends the connection at the earlier of
JWT expiry and the configured access lifetime (currently 30 minutes from subscription).
It rechecks user existence, active status, the user authentication rule and configured
SimpleJWT password revocation before each event. Refresh-token blacklisting alone
does not invalidate a previously issued access token. An idle account change is
detected on the next event or expiry.

| Code | Meaning |
| --- | --- |
| 4403 | Handshake rejected. Browsers may see only HTTP 403 or a failed upgrade. |
| 4400 | Invalid message shape, binary frame, extra fields or any further client message |
| 4409 | Authentication message exceeds the application's 8192-byte limit |
| 4401 | Invalid or expired access token, ineligible user or lifetime reached |
| 4408 | Authentication and subscription deadline exceeded |
| 4511 | Temporary application, database or channel layer failure |

Daphne passes application close requests to Autobahn, which accepts 1000
and codes in the 3000–4999 range. Transport-generated codes retain their
standard meaning. The browser stops on invalid or oversized messages
(4400, 4409 or transport 1009). It retries 4511 and transport 1011 with
the existing backoff. The single recovery attempt for 4401 is unchanged.

The transport can drop an oversized frame before the application sees it,
which can appear as an abnormal disconnect (1006). The browser checks the
UTF-8 length of the complete authentication frame before sending it and
stops if it exceeds 8192 bytes. Ordinary network disconnects remain retryable.

The server sends only these invalidations. Each line is a separate JSON message.

```json
{"type":"notification.created","notification_id":125,"event_type":"order_created","entity_type":"order","entity_id":"42"}
{"type":"notification.read","notification_id":125}
{"type":"notifications.read_all"}
```

Creation also uses `repair_created` with `repair` and `additional_service_created`
with `additional_service`. The ID of the business request is a string.
Fetch `GET /api/notifications/` and `GET /api/notifications/unread-count/`.
Use `POST /api/notifications/{id}/read/` and `POST /api/notifications/read-all/`
for mutations. Every authenticated tab can receive changes. Only actual read
transitions emit events.

## Authentication deadline and database limits

The five-second deadline starts after the socket is accepted. It covers the first
frame, SimpleJWT user lookup and group subscription. On timeout, the consumer
requests closure with 4408. The event loop and network can add latency.

With Channels 4.3.2 and asgiref 3.9.1, cancellation stops waiting for a synchronous
lookup through `database_sync_to_async`. A database call already running in the
worker thread can continue until it returns or the database terminates it. Its late
result cannot subscribe the socket or send an acknowledgment. A blocked worker can
delay other thread-sensitive work, including authentication on other connections.

Only Daphne PostgreSQL sessions receive these validated Compose overrides.

| Setting | Default | Range |
| --- | --- | --- |
| `DAPHNE_DB_CONNECT_TIMEOUT` | 2 seconds | 2–10 seconds |
| `DAPHNE_DB_STATEMENT_TIMEOUT_MS` | 2000 ms | 2–10000 ms |
| `DAPHNE_DB_LOCK_TIMEOUT_MS` | 500 ms | 1–9999 ms, shorter than statement timeout |

Tune in the Compose shell. These starting values cannot guarantee completion
within five seconds. Database cancellation, scheduling, network latency, token
checks and Redis subscription also consume time. Gunicorn and migrations keep
the ten-second connection timeout and their previous query settings. SSL,
keepalives and SQLite test settings are preserved.

## Failure behavior

The existing business transactions include notification inserts. Django runs
publication after the outer commit and discards callbacks on rollback. A frozen
snapshot of each personal signal is passed to the synchronous callback.
The HTTP request waits while `transaction.on_commit()` runs `async_to_sync()`.
In autocommit mode the callback runs immediately on registration. All recipients
in one service batch share a single one-second async publication budget. Separate
callbacks each have their own budget, so their latency can add up. Bridge setup,
scheduling and cleanup can add overhead beyond that budget. An error or timeout
stops that batch and logs the exception class. Remaining signals may be lost.
Committed writes remain intact. Database write failures still propagate.
There is no retry worker or fallback channel layer in production.

The Redis connect timeout is 0.5 seconds. The 10-second socket timeout accommodates
the five-second blocking BZPOPMIN receive loop in channels-redis 4.3.0 with
redis-py 6.4.0. The independent publication deadline keeps slow writes bounded.
Group expiry is the access lifetime plus 60 seconds. Disconnect cancels pending
authentication or receive work and attempts group removal within one second.
An ASGI send can raise `OSError` before a disconnect message arrives. In that case
the consumer stops sending and still runs cleanup. Group expiry covers failed
removal when Redis is unavailable.
After a Redis restart clients may need to reconnect to restore subscriptions.

## User deletion and legacy rollback

Notification admin remains read-only, including for superusers. Staff with
user deletion permission can delete a user through the user admin, subject to
the other related-object checks. Django deletes notifications received by
that user and clears the actor reference on notifications sent to others.

After an [application rollback](../../deploy/README.md#rollback) the notification
table and rows remain. Legacy Django can read and update users but has no
notification relationships in its deletion collector. PostgreSQL rejects
deleting a referenced recipient or actor at commit. **Deactivate the account
instead** and suspend deletion jobs until notification-aware code is restored.
Do not reverse the migration to work around this limitation.

## Verification and CI matrix

The `backend-tests` job in `.github/workflows/deploy.yml` runs the migration
and Django system checks, then the following checks. The frontend job runs
independently.

| Check | Command | Coverage |
| --- | --- | --- |
| SQLite | `make test` | Complete backend suite with `backend.settings` and an in-memory channel layer. PostgreSQL-only and opt-in Redis cases can skip here. |
| PostgreSQL 17 and Redis | `make test-notifications-integration` | All notification tests, including row contention, real Redis, Daphne settings, entrypoint modes, provisioning and Compose topology. |
| Deployment and monitoring | `python3 -m unittest discover -s deploy -p 'test_*.py'` | Mocked release, rollback and monitoring checks plus synthetic build-context tests, run from the repository root. |
| Nginx | `python3 deploy/nginx/check.py` | Both proxy layers with local HTTP fixtures, run from the repository root. |
| Frontend | `npm ci`, `npm test`, `npm run lint`, `npm run build` | Vitest, ESLint and production build in `frontend/`. |

CI uses its disposable PostgreSQL 17 service. For local integration runs,
point `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` and
`DB_SSL_MODE` at a dedicated test instance. The role needs permission to
create the Django test database. Use test-only Django settings and credentials.
Run `uv sync --frozen` in `backend/` with Python 3.12. Ensure `redis-server`,
`jq` and `docker compose` are on PATH. CI checks the [Ubuntu runner's Compose
CLI](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md#tools)
before running pytest. The Compose check uses synthetic files and a fake vault
CLI. It needs no running stack or production secrets.

The live transport regression opens a loopback connection to Daphne and
checks the actual close frames. It raises the test transport limit to reach
the consumer's own size check. The PostgreSQL rollback regression renders
the pre-notification ORM relationships against the migrated database and
checks both deactivation and foreign-key enforcement.

The integration target selects `repairs.tests.postgres_settings`, sets
`MIXITY_TEST_REDIS=1` and loads a pytest plugin that checks Django's active
test database vendor and server major version. Skipping a module or test
fails this run. Redis cases launch private processes on temporary Unix
sockets with unique prefixes. No shared Redis service is required.

For focused local checks from `backend/`, use any of the following commands.

```sh
make test app=notifications
MIXITY_TEST_REDIS=1 make test app=notifications
make test-notifications-integration
```

## Docker build context and historical images

Keep runtime secrets under `credentials/` or `secrets/`, or in excluded environment
files such as `.env.notifications`. Only `credentials/ca-cert.crt` is included from
the credentials directory. Compose supplies the backend environment at runtime
and mounts `/app/credentials/seed_users.json` read-only. Check that the host file
exists, is readable by the container user and matches `SEED_USERS_FILE` before startup.

The backend context also excludes `local_settings.py`, `*.sqlite`, `*.sqlite3`,
`*.db` and their sidecars (including `-wal`, `-shm` and `-journal`) at any depth.
From the repository root on a disposable Docker host, run
`MIXITY_TEST_BUILDKIT=1 python3 -m unittest discover -s deploy -p test_build_context.py`.
The Buildx check copies synthetic files into a scratch stage and inspects a
local export. It also runs in GitHub Actions.

Changing `.dockerignore` protects future builds. It cannot remove credentials from
previous images, registry copies or builder caches. Treat those artifacts as
sensitive until reviewed. A running container's mounts can hide image files.

To audit an existing backend image on an authorized Docker host, use Bash, jq and
bsdtar. Set `IMAGE_ID` to an existing local image ID and `PRIVATE_DIR` to a private,
encrypted scratch directory with sufficient space. The saved archive is sensitive.
This check lists layer member names internally and prints only a result per layer.

```bash
set -euo pipefail
umask 077
archive=$(mktemp "${PRIVATE_DIR:?}/mixity-image.XXXXXXXX")
trap 'rm -f -- "$archive"' EXIT
docker image save --output "$archive" "${IMAGE_ID:?}"
bsdtar -xOf "$archive" manifest.json | jq -er '.[].Layers[]' |
while IFS= read -r layer; do
    bsdtar -xOf "$archive" "$layer" | bsdtar -tf - |
    awk '
        /(^|\/)credentials\/ca-cert\.crt$/ { next }
        /(^|\/)local_settings\.py$/ { found=1 }
        /\.(sqlite3?|db)(-.*)?$/ { found=1 }
        /(^|\/)(credentials|secrets)\/.+[^\/]$/ { found=1 }
        /(^|\/)[^\/]*\.env(\.|$)/ { found=1 }
        /(^|\/)(redis[^\/]*(password|secret|credentials|\.conf)|[^\/]*\.acl)/ { found=1 }
        END { print "Layer", (found ? "REVIEW" : "no matching paths") }
    '
done
```

Run in a dedicated shell so the exit trap removes the scratch archive. Treat any
command failure as inconclusive. Repeat for retained image IDs. A filename scan
cannot detect renamed secrets, embedded values or separate build caches. Review
access and plan any required rotation or cache cleanup separately.

## Nginx WebSocket routing (Phase 5.2C, not deployed)

The VPS terminates TLS for `wss://app.mixity.ru/ws/notifications/`. Its HTTPS
server forwards this exact path to `127.0.0.1:8080`. The frontend container's
`frontend/nginx.conf` sends it to `daphne:8001/ws/notifications/`. Both hops use
[HTTP/1.1 with explicit Upgrade and Connection headers](https://nginx.org/en/docs/http/websocket.html),
the original Host and Origin,
no proxy buffering and 5/120/120 second connect/read/send timeouts. Daphne's
20-second pings keep idle tunnels active. The external server replaces forwarded
addresses and scheme using its own peer and TLS connection. Keep port 8080
loopback-only. The inner proxy passes the trusted scheme through to Daphne.

The variable in the inner [`proxy_pass`](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_pass)
defers Daphne lookup until a handshake. Nginx queries Docker DNS at `127.0.0.11`
with a 3-second resolver timeout and caches IPv4 answers for 10 seconds.
A missing or stale upstream can yield 502/504.
New connections resolve again after cache expiry. Existing tunnels must
reconnect. The frontend still needs Gunicorn for its existing HTTP upstream.
Neither Daphne nor Redis gates frontend startup or REST access.

Only the exact HTTPS socket location applies limits. The starting values are
5 handshakes/s per client IP with up to 20 excess attempts admitted immediately,
50 concurrent connections per IP and 200 across this virtual host. Rate and
connection limit rejections return 429. The keys use `$binary_remote_addr` and
`$server_name`.
Verify that no real-IP rule trusts arbitrary forwarded addresses. Multiple tabs
and offices behind NAT share the IP allowance. Validate these values under load.
The VPS has 768 worker connections per worker, and each proxied socket normally
uses two connections alongside ordinary HTTP traffic.

Both proxies reject queries and noncanonical aliases of the endpoint with 400.
This includes an empty trailing `?`. The bare `/ws`, slashless endpoint and
other `/ws/` paths return 404 without a redirect or SPA fallback. Only a GET
request with a WebSocket upgrade can reach Daphne. Keep Origin validation in
the application and send the access JWT only in the first frame.

### Logging precautions

Socket locations disable access logging. A [conditional server log](https://nginx.org/en/docs/http/ngx_http_log_module.html#access_log)
also checks
the raw request line for malformed socket targets rejected before location
selection. Preserve this condition on every applicable access log. The frontend
uses the Nginx image's `main` format. The VPS example assumes the Ubuntu
`/var/log/nginx/access.log` destination and `combined` format. Match the actual
configuration before installation. A second unconditional log can still record
queries. Check the default TLS server too if it handles early parsing failures.

These controls cannot sanitize every parser failure, Nginx error logs, other
virtual hosts, intermediaries or the existing port 80 redirect and its logs.
Never put credentials in a URL, even for testing. Keep debug and frame capture
disabled. Use synthetic markers for log checks and restrict access to logs.

### Owner installation on the VPS

Use the reviewed release checkout after staging verification. Inspect the active
site, its enabled symlink, logging and HTTP-context includes locally. Keep the
existing HTTPS `location /`, TLS certificates, Certbot directives and HTTP
redirect intact. The commands below assume a first installation, an existing
`/etc/nginx/snippets/` directory and the standard enabled symlink. Start in the
repository root in a dedicated Bash shell. Record the backup path for rollback.

```bash
set -eu
site=/etc/nginx/sites-available/app.mixity.ru
zones=/etc/nginx/conf.d/mixity-websocket.conf
locations=/etc/nginx/snippets/mixity-websocket-locations.conf
sudo nginx -t
test "$(sudo readlink -f /etc/nginx/sites-enabled/app.mixity.ru)" = "$site"
sudo test -d /etc/nginx/snippets
for file in "$zones" "$locations"; do
    sudo test ! -e "$file"
    sudo test ! -L "$file"
done
backup=$(sudo mktemp -d /root/mixity-nginx.XXXXXXXX)
printf 'Nginx backup %s\n' "$backup"
sudo cp -a -- "$site" "$backup/app.mixity.ru"
sudo install -m 0644 deploy/nginx/mixity-websocket-locations.conf "$locations"
sudo install -m 0644 deploy/nginx/mixity-websocket.conf "$zones"
sudoedit "$site" "$locations"
```

The `conf.d/*.conf` include loads the maps and zones once in `http`. Keep the
locations file outside that glob. Add this single include inside the existing
HTTPS `server` next to `location /`, outside any location.

```nginx
include /etc/nginx/snippets/mixity-websocket-locations.conf;
```

If logging is inherited, mirror the effective path, format and options in the
snippet. If the site declares its own access logs, apply
`if=$mixity_edge_log_http` to those directives and omit the snippet's
`access_log` line at server level. Retain the location-level exclusions.
Test the complete configuration before each reload. On failure leave the
running workers alone and correct or restore the files.

```bash
sudo nginx -t && sudo systemctl reload nginx && sudo systemctl is-active nginx
```

For rollback, verify there have been no intervening site or Certbot edits.
In a new Bash shell set `backup` to the recorded directory, then restore the
saved site and move only the two first-install files out of the include paths.
Skip absent files after a partial installation.

```bash
set -eu
sudo cp -a -- "${backup:?}/app.mixity.ru" /etc/nginx/sites-available/app.mixity.ru
for file in /etc/nginx/conf.d/mixity-websocket.conf /etc/nginx/snippets/mixity-websocket-locations.conf; do
    if sudo test -f "$file"; then
        sudo mv -- "$file" "$backup/"
    fi
done
sudo nginx -t && sudo systemctl reload nginx && sudo systemctl is-active nginx
```

### Verification and remaining production prerequisites

Run `python3 deploy/nginx/check.py` from the repository root with Nginx on
PATH or set `NGINX_BIN` to its executable. This local HTTP check uses temporary
loopback ports, files and echo upstreams. It tests syntax with the runtime DNS
directives and substitutes a loopback IP for request checks.

The deployment workflow now validates its own pre-migration archive.
Scheduled backups remain separate. See the [notification monitoring runbook](../../deploy/README.md#notification-monitoring)
for health checks, alerts and host prerequisites. In Phase
5.2E run `nginx -t` in the frontend image and on a matching TLS test host.
Check the build, mounted secret permissions,
service startup, real Docker DNS and authenticated delivery in a disposable
Compose stack. Start without Daphne, then recreate it at a different IP.
Confirm bounded gateway errors, uninterrupted REST and SPA access, recovery
without a frontend restart, REST reconciliation and reconnection after Redis
interruption. Exercise 429 thresholds and shared-IP concurrency in staging.

After an owner-controlled release, smoke-test the following.

- Verify HTTPS, the HTTP redirect, SPA deep links, API health, admin, docs,
  assets, static and public media. Confirm private files under `/media/docs/`
  and `/media/repair_closing/` remain inaccessible.
- Confirm a WSS 101 upgrade with the approved Origin, authentication within
  five seconds, delivery to an authorized second session and read sync across
  tabs. Check idle connectivity beyond 120 seconds and reject foreign Origins.
- Check query rejection, the slashless and unsupported routes, and both
  access logs with a harmless unique marker. Review error logs privately.
