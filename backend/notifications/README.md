# Mixity notification sockets

PostgreSQL holds the authoritative recipient history and read timestamps. The socket
signals when clients should refresh their personal REST data. A reconnect can miss
events. Refresh history and unread count after the authenticated acknowledgment and
after invalidations. Coalesce bursts and tolerate duplicate or out-of-order signals.
There is no replay cursor or delivery guarantee.

## Local development

Run from the backend directory with the usual Django environment and an isolated,
migrated local database. Use Redis 7 with a dedicated local port. Run this in one terminal.

```sh
redis-server --bind 127.0.0.1 --port 6381 --save "" --appendonly no
```

In a second terminal run the ASGI application. Set the exact browser origin, including
the port, for your local client.

```sh
uv sync --locked --all-groups
export NOTIFICATIONS_REDIS_URL=redis://127.0.0.1:6381/0
export NOTIFICATIONS_REDIS_PREFIX=mixity_local
export NOTIFICATIONS_WS_ORIGINS=http://localhost:5173
uv run daphne -b 127.0.0.1 -p 8001 --websocket-max-message-size 8192 --websocket-max-frame-size 8192 backend.asgi:application
```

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
| 1009 | Message exceeds the limit. The transport can reject it first. |
| 4401 | Invalid or expired access token, ineligible user or lifetime reached |
| 4408 | Authentication and subscription deadline exceeded |
| 1011 | Server, database or channel layer failure |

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

For production, bound connection establishment with `connect_timeout` and configure
PostgreSQL `statement_timeout` and a shorter `lock_timeout` for the socket service's
database sessions. Allow headroom within five seconds for queueing, token checks
and Redis. The existing shared PostgreSQL connection timeout is ten seconds.
Monitor slow lookups and worker saturation. Avoid applying short authentication
limits globally to unrelated HTTP queries or migrations.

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

## Verification

Ordinary tests use an in-memory layer. Enable the integration cases to start
disposable redis-server processes using private Unix sockets and unique prefixes.
They require the redis-server executable on PATH. The PostgreSQL command requires
the existing test settings to point to a dedicated disposable PostgreSQL instance.

```sh
make test app=notifications
MIXITY_TEST_REDIS=1 make test app=notifications
MIXITY_TEST_REDIS=1 uv run pytest --ds=repairs.tests.postgres_settings -rs notifications
```

## Docker build context and historical images

Keep runtime secrets under `credentials/` or `secrets/`, or in excluded environment
files such as `.env.notifications`. Only `credentials/ca-cert.crt` is included from
the credentials directory. Compose supplies the backend environment at runtime
and mounts `/app/credentials/seed_users.json` read-only. Check that the host file
exists, is readable by the container user and matches `SEED_USERS_FILE` before startup.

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

## Phase 5 reverse proxy work

Terminate TLS and require WSS. Route the exact socket path to Daphne, forward
Upgrade, Connection, Host and Origin correctly and preserve the existing HTTP
routing. Reject query strings before access logging and never log authentication
frames. Set frame and message limits in Daphne and configure proxy idle timeouts
around ping/pong. Limit handshake rate, concurrent sockets per trusted client IP
and total open connections at the edge. Configure trusted forwarding headers
before relying on IP limits. Post-authentication per-account limits, if needed,
require shared application coordination. The current service allows multiple tabs.
Monitor Redis availability, connection counts and publication warnings. Reconnect
with bounded exponential backoff and jitter and reconcile through REST.
