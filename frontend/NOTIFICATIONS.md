# Mixity notifications

## Local development

Run these commands from the repository root in separate terminals. Use an isolated,
migrated local PostgreSQL database with test accounts. The backend reads its ordinary
Django settings from `backend/credentials/.env` or `ENV_FILE`. Supply the local
`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` and `DJANGO_SECRET_KEY`
there. Check SSL settings for your local database. Use Node 22.12 or newer on the
22.x line and Redis 7.

### 1. Redis

```sh
export PATH="$HOME/.local/bin:$PATH"
redis-server --bind 127.0.0.1 --port 6381 --save "" --appendonly no
```

### 2. Daphne for HTTP and WebSocket

```sh
cd backend
uv sync --locked --all-groups
export DJANGO_DEBUG=true
export DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
export NOTIFICATIONS_REDIS_URL=redis://127.0.0.1:6381/0
export NOTIFICATIONS_REDIS_PREFIX=mixity_local
export NOTIFICATIONS_WS_ORIGINS=http://127.0.0.1:5173
uv run daphne -b 127.0.0.1 -p 8001 --websocket-max-message-size 8192 --websocket-max-frame-size 8192 backend.asgi:application
```

### 3. Vite

```sh
cd frontend
npm ci
VITE_API_URL=http://127.0.0.1:8001 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173`. Use the exact host and port in the origin allowlist.
The HTTP client includes `/api/` in its paths. The inline override sends HTTP
directly to Daphne and takes precedence over a local `.env` pointing at port 8000.
Vite forwards `/ws/notifications/` to Daphne while keeping the browser Origin.
The existing Vite HTTP proxy still targets port 8000. If running separate HTTP
and socket processes, use the same database, JWT settings, Redis URL and prefix.

### Verification

```sh
(cd frontend && npm test -- src/features/notifications)
(cd frontend && npm test && npm run lint && npm run build)
(cd backend && PATH="$HOME/.local/bin:$PATH" MIXITY_TEST_REDIS=1 make test app=notifications)
```

Use different browser profiles for different users and two tabs in the same profile
for the recipient. Open a list with filters that include the new request. Create it
from the other profile. Check the recipient's list, badge, history, detail link and
the read state in the second tab. Repeat for all three request types. The actor
is excluded. An Accountant-only grant can allow detail access without delivery.
A General Manager grant, a direct grant or another eligible group can qualify the
same user. The server selects recipients.

## Delivery and recovery

The authenticated route mounts one `NotificationSync` above both layouts. The bell
subscribes to the server count and the open panel observes one history page. Query
keys begin with `['notifications', {userId, generation}]`. GETs consume the Query
abort signal. Read mutations invalidate that session's keys. Login and logout
change the generation. Token rotation preserves it. Even a new login by the
same user remounts the private tree through the verified session key in
`ProtectedRoute`. Delayed mutations check their original generation before
sending. Axios captures credentials synchronously and rejects stale responses.

Opening the panel refreshes the unread count. Unread rows on the visible page
keep **Прочитать все** available even if the cached count is zero. Offline,
the button is disabled. Connectivity is checked again before the POST. A bulk
read never waits in the offline mutation queue or retries on reconnect. After
a failure, review the current list and click again if appropriate. An already
dispatched request may still reach the server.

The browser uses the page origin and switches from WS to WSS on HTTPS. It sends
one `authenticate` frame with an access JWT after opening, waits for `authenticated`,
and renews 30 seconds before expiry via the shared Axios refresh workflow. Opening
has a 15-second watchdog. Acknowledgment has a five-second timeout. The
[backend protocol](../backend/notifications/README.md) defines the frame formats
and server limits.

- A normal close or an explicit policy/protocol failure stops retries. These
  include 1000, 1008, 1009, 4400, 4403 and 4409. The client checks the 8192-byte
  authentication frame limit before sending. Browsers can hide an upgrade denial
  or a transport drop behind 1006.
- 4401 allows one credential recovery per rejection sequence, at most once per
  minute. An already rotated access token is reused. Repeated rejection stops
  the socket. AuthProvider handles session validity through the usual user query.
- 1001, 1005, 1006, 1011–1014, 4408 and 4511 are transient. Seven retries wait a random
  75–100% of 1, 2, 4, 8, 16, 30 and 30 seconds. Subsequent transient failures
  retry every 54–66 seconds with fresh jitter. Only an authenticated acknowledgment
  resets backoff. Connectivity and visibility changes cannot shorten a pending
  delay. If it expires in a hidden or offline tab, the retry waits until the
  tab is visible and online. Session cleanup cancels timers and listeners.
- Signals within 80 ms share one synchronization. A creation refreshes its
  list family alongside notifications. Read signals refresh notifications alone.
  Each active query finishes its current GET, including an initial load. Signals
  arriving during that request share one follow-up refresh when it settles.
  Other pages and filters can progress independently. Follow-ups check session
  identity and list permissions again. Orders, Repairs and Additional Services
  forward the query abort signal to Axios so abandoned list requests can stop.
- There is no replay cursor. A visible online tab reconciles history, unread
  count and all permitted business lists immediately on authentication and on
  return to visibility. A single interval repeats this every 300 seconds while
  authenticated and every 60 seconds otherwise, including after a permanent
  socket closure. This also covers lost publications on a healthy connection.
  Only active queries refetch. Inactive pages become stale. Detail queries
  and unrelated sections remain untouched.

| Entity               | List query prefix               | Detail route               |
| -------------------- | ------------------------------- | -------------------------- |
| `order`              | `orderKeys.lists()`             | `/orders/:id`              |
| `repair`             | `repairRequestsKeys.lists()`    | `/repair/requests/:id`     |
| `additional_service` | `additionalServiceKeys.lists()` | `/additional-services/:id` |

Production requires the same-origin WSS path routed to Daphne, the exact HTTPS
origin allowed, and a shared Redis channel layer. Forward the upgrade and Origin
headers, allow idle connections and keep credentials and frames out of logs.
The Vite proxy is for development only.
