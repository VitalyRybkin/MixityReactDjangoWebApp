"""Run from the existing VPS checkout. The workflow supplies this file over SSH."""

import base64
import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

HOST = "app.mixity.ru"
STATE = Path.home() / ".local/state/mixity/releases"
COMPOSE = ("docker", "compose", "-f", "docker-compose.yml")
APPS = ("backend", "frontend")
BUILD_TIMEOUT = 1800
SOCKETS = ("redis", "daphne")
SHA = re.compile("[0-9a-f]{40}")
IMAGE = re.compile("sha256:[0-9a-f]{64}")
REDIS_PASSWORD = Path("backend/credentials/notifications/redis_password")

# Run inside each application image, including retained notification releases.
# The client reads its own configuration. Never interpolate a URL into exec.
REDIS_PROBE = r"""
import re, signal, sys
signal.alarm(6)
try:
    from app_settings import project_settings
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    url = project_settings.NOTIFICATIONS_REDIS_URL
    if not re.fullmatch(r"redis://:[a-zA-Z0-9._~%\-]+@redis:6379/0", url):
        sys.exit(1)
    with Redis.from_url(url, socket_connect_timeout=1, socket_timeout=2,
                        retry=Retry(NoBackoff(), 0)) as client:
        sys.exit(0 if client.ping() else 1)
except Exception:
    sys.exit(1)
"""


class ReleaseError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
        try:
            json.dump(value, tmp, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private_file(path):
    message = f"Missing or unsafe recovery file: {path.name}"
    try:
        info = path.lstat()
    except OSError:
        raise ReleaseError(message) from None
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and info.st_size,
        message,
    )
    return path


def read_record(path):
    try:
        return json.loads(private_file(path).read_bytes())
    except (ValueError, RecursionError):
        raise ReleaseError(f"Invalid recovery record: {path.name}") from None


def file_digest(path):
    digest = hashlib.sha256()
    with private_file(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(*args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=60):
    # Compose diagnostics can contain expanded environment values.
    try:
        result = subprocess.run(
            args,
            stdin=stdin,
            stdout=stdout,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        command = args[len(COMPOSE) :] if args[: len(COMPOSE)] == COMPOSE else args
        if command[:1] == ("-f",):
            command = command[2:]
        operation = " ".join(command[:2]) if command[0] in ("git", "docker") else command[0]
        raise ReleaseError(f"Command failed: {operation} ({type(exc).__name__})") from None
    return result.stdout.decode().strip() if stdout == subprocess.PIPE else None


def disk_check(state, docker_root):
    minimum = int(os.environ.get("MIXITY_MIN_FREE_GIB", "5"))
    require(minimum > 0, "Invalid disk threshold")
    for path in (Path.cwd(), state, docker_root):
        require(
            shutil.disk_usage(path).free >= minimum * 2**30,
            f"Less than {minimum} GiB available on {path}",
        )


def credentials():
    required = [
        ".env.docker",
        "credentials/seed_users.json",
        "credentials/seals/mishenkin.png",
        "credentials/notifications/app.env",
        "credentials/notifications/redis_password",
    ]
    for name in required:
        path = Path("backend") / name
        require(
            path.is_file() and os.access(path, os.R_OK) and path.stat().st_size,
            f"Missing, unreadable or empty file: {path}",
        )


def redis_password():
    password = REDIS_PASSWORD.read_bytes()
    require(password and b"\n" not in password and b"\r" not in password, "Invalid Redis secret")
    return password


def validate_redis(services):
    url = f"redis://:{quote(redis_password(), safe='')}@redis:6379/0"
    for service in ("backend", "daphne"):
        env = services[service]["environment"]
        require(env.get("NOTIFICATIONS_REDIS_URL") == url, "Redis credential files do not match")


def configured_services(compose):
    # Never print or persist the rendered config. It contains runtime secrets.
    return json.loads(run(*compose, "config", "--format", "json"))["services"]


def validate_target(target):
    services = configured_services(COMPOSE)
    database = run(*COMPOSE, "exec", "-T", "db", "printenv", "POSTGRES_DB")
    validate_redis(services)
    for service in ("backend", "daphne"):
        env = services[service]["environment"]
        require(
            env.get("DB_HOST") == "db"
            and env.get("DB_PORT", "5432") == "5432"
            and database
            and env.get("DB_NAME") == database,
            "Application target differs from the PostgreSQL backup source",
        )
        require(
            services[service]["image"] == f"mixity-backend:{target}", "Incorrect backend image tag"
        )
    require(
        services["frontend"]["image"] == f"mixity-frontend:{target}", "Incorrect frontend image tag"
    )
    if services["backend"]["environment"].get("DB_SSL_ROOT_CERT"):
        ca = Path("backend/credentials/ca-cert.crt")
        require(
            ca.is_file() and ca.stat().st_size and os.access(ca, os.R_OK),
            "Configured PostgreSQL CA file unavailable",
        )


def engine_get(endpoint, path, *, missing_ok=False):
    # The CLI does not expose image inspect's manifests=true option. Never log
    # responses, error bodies or request paths (inspect can include secrets).
    connection = http.client.HTTPConnection("localhost", timeout=10)
    try:
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(10)
        connection.sock.connect(endpoint)
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status == 404 and missing_ok:
            return None
        require(response.status == 200, "Docker Engine inspection failed")
        result = json.loads(response.read())
        require(isinstance(result, dict), "Invalid Docker Engine response")
        return result
    except (OSError, ValueError, http.client.HTTPException):
        raise ReleaseError("Cannot read local Docker Engine metadata") from None
    finally:
        connection.close()


@lru_cache(maxsize=1)
def manifest_store():
    # Cache only the endpoint for this invocation, never image/tag resolutions.
    status = json.loads(run("docker", "info", "--format", "{{json .DriverStatus}}"))
    require(isinstance(status, list), "Missing Docker image storage information")
    drivers = [entry for entry in status if entry[:1] == ["driver-type"]]
    if not drivers:
        return None
    require(
        drivers == [["driver-type", "io.containerd.snapshotter.v1"]],
        "Unsupported Docker image store",
    )
    host = run("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    require(
        host.startswith("unix:///"), "Containerd inspection requires a local Docker Unix socket"
    )
    endpoint = host.removeprefix("unix://")
    version = engine_get(endpoint, "/version")
    api = os.environ.get("DOCKER_API_VERSION") or version.get("ApiVersion", "")
    require(re.fullmatch(r"1[.][0-9]+", api), "Invalid Docker Engine API version")
    prefix = f"/v{api}"
    daemon = run("docker", "info", "--format", "{{.ID}}")
    require(
        daemon and engine_get(endpoint, prefix + "/info").get("ID") == daemon,
        "Docker context and Engine do not match",
    )
    arch = version.get("Arch")
    require(
        version.get("Os") == "linux" and arch in ("amd64", "arm64"), "Unsupported Docker platform"
    )
    return endpoint, prefix, arch


def native_platform(platform, arch):
    return (
        isinstance(platform, dict)
        and platform.get("os") == "linux"
        and platform.get("architecture") == arch
        and platform.get("variant", "") in ("", "v8" if arch == "arm64" else "v1")
    )


def platform_manifest(image, identity, arch):
    descriptor = image.get("Descriptor")
    require(
        image.get("Id") == identity
        and (descriptor is None or descriptor.get("digest") == identity),
        "Docker image identity changed",
    )
    # Require a unique runnable variant even if the index also holds attestations.
    candidates = []
    for item in image.get("Manifests") or []:
        require(isinstance(item, dict), "Malformed manifest summary")
        if item.get("Kind") != "image":
            continue
        platform = (item.get("ImageData") or {}).get("Platform") or {}
        if not native_platform(platform, arch):
            continue
        descriptor = item.get("Descriptor") or {}
        digest = descriptor.get("digest")
        require(
            isinstance(digest, str)
            and IMAGE.fullmatch(digest)
            and item.get("ID") == digest
            and item.get("Available") is True
            and descriptor.get("platform", platform) == platform,
            "Unavailable or conflicting platform manifest",
        )
        candidates.append(digest)
    require(len(candidates) == 1, "Expected exactly one native image manifest")
    return candidates[0]


def inspect_image(reference):
    value = run("docker", "image", "inspect", "--format", "{{.Id}}", reference)
    require(IMAGE.fullmatch(value), "Invalid local image identity")
    return value


def local_manifest(value):
    endpoint, prefix, arch = manifest_store()
    image = engine_get(endpoint, f"{prefix}/images/{value}/json?manifests=true")
    return platform_manifest(image, value, arch)


def image_id(reference, *, manifest=None):
    value = inspect_image(reference)
    if reference != value:
        require(
            not IMAGE.fullmatch(reference) and inspect_image(value) == value,
            "Local image ID is not independently resolvable",
        )
    if manifest_store():
        native = local_manifest(value)
        require(manifest is None or manifest == native, "Container platform manifest differs")
    return value


def container(service, compose=COMPOSE, *, optional=False):
    cid = run(*compose, "ps", "--all", "-q", service)
    if optional and not cid:
        return None
    require(cid and len(cid.splitlines()) == 1, f"Expected one container for {service}")
    # --all also returns containers created by compose run. A leftover task
    # cannot stand in for a missing service, even if it used the same image.
    oneoff = run(
        "docker", "inspect", "--format", '{{index .Config.Labels "com.docker.compose.oneoff"}}', cid
    )
    require(oneoff.lower() != "true", f"Found only a one-off container for {service}")
    return cid


def container_image(service, cid, *, rebuilt=None, references=None):
    raw = run("docker", "inspect", "--format", "{{.Image}}", cid)
    require(IMAGE.fullmatch(raw), f"Invalid container image for {service}")
    store = manifest_store()
    if not store:
        return image_id(raw)

    endpoint, prefix, arch = store
    data = engine_get(endpoint, f"{prefix}/containers/{quote(cid, safe='')}/json")
    config = data.get("Config") or {}
    require(
        (config.get("Labels") or {}).get("com.docker.compose.service") == service,
        f"Unexpected Compose service for {service}",
    )
    descriptor = data.get("ImageManifestDescriptor") or {}
    digest = descriptor.get("digest")
    platform = descriptor.get("platform")
    require(
        data.get("Image") == raw
        and isinstance(digest, str)
        and IMAGE.fullmatch(digest)
        and (platform is None or native_platform(platform, arch)),
        f"Invalid container platform manifest for {service}",
    )
    direct = engine_get(endpoint, f"{prefix}/images/{raw}/json?manifests=true", missing_ok=True)
    if direct is not None:
        require(
            platform_manifest(direct, raw, arch) == digest and inspect_image(raw) == raw,
            f"Conflicting direct image for {service}",
        )
        return raw

    # Only a definitive local miss permits the original name as a lookup hint.
    # It cannot establish identity without the container's actual manifest.
    reference = config.get("Image")
    require(
        isinstance(reference, str) and reference and not reference.startswith("-"),
        f"Missing container image reference for {service}",
    )
    if references is not None:
        references[service] = reference
    if rebuilt and reference == rebuilt[0]:
        # A same-SHA build intentionally moved this tag. Both immutable IDs
        # and the retained alias were verified under the release lock.
        _, previous, target = rebuilt
        require(inspect_image(reference) == target, f"Rebuilt tag changed for {service}")
        matches = [value for value in {previous, target} if local_manifest(value) == digest]
        require(len(matches) == 1, f"Cannot distinguish rebuilt images for {service}")
        return matches[0]
    return image_id(reference, manifest=digest)


def running_container(service, compose=COMPOSE):
    cid = container(service, compose)
    running = run("docker", "inspect", "--format", "{{.State.Running}}", cid)
    require(running == "true", f"Service not running: {service}")
    return cid


def validate_images(images, *, legacy_allowed):
    require(
        isinstance(images, dict)
        and all(isinstance(value, str) and IMAGE.fullmatch(value) for value in images.values()),
        "Invalid image identities",
    )
    if legacy_allowed and set(images) == set(APPS):
        return
    require(set(images) == set(APPS + SOCKETS), "Incomplete image identities")
    require(images["daphne"] == images["backend"], "Backend and Daphne images differ")


def checkout(sha):
    # Let Git create readable source files and preserve tracked executable bits.
    previous_mask = os.umask(0o022)
    try:
        run("git", "checkout", "--detach", "--no-overwrite-ignore", sha)
    finally:
        os.umask(previous_mask)
    require(run("git", "rev-parse", "HEAD") == sha, "Checkout identity mismatch")


def retained_overrides(images):
    overrides = {}
    for service, digest in images.items():
        repository = "backend" if service == "daphne" else service
        overrides[service] = {"image": f"mixity-retained-{repository}:{digest.split(':')[1]}"}
    return {"services": overrides}


def application_images(*, references=None):
    services = set(run(*COMPOSE, "config", "--services").split())
    apps = APPS + SOCKETS if services.intersection(SOCKETS) else APPS
    require(services.issuperset(apps), "Incomplete Compose service list")
    images = {name: container_image(name, container(name), references=references) for name in apps}
    validate_images(images, legacy_allowed=True)
    return images


def snapshot(directory, target, *, references=None):
    previous = run("git", "rev-parse", "HEAD")
    require(SHA.fullmatch(previous), "Invalid deployed commit")
    images = application_images()
    # Legacy Compose used implicit names. Keep aliases even on same-SHA rebuilds.
    overrides = retained_overrides(images)
    for service, digest in images.items():
        tag = overrides["services"][service]["image"]
        run("docker", "image", "tag", digest, tag)
        require(image_id(tag) == digest, f"Retained tag verification failed for {service}")
    require(
        application_images(references=references) == images,
        "Application images changed during retention",
    )
    record = {"previous": previous, "target": target, "images": images}
    atomic_json(directory / "previous.json", record)
    atomic_json(directory / "images.json", overrides)
    print(f"Previous release {previous}, retained images {images}")
    return record


def backup(directory):
    print("Creating and validating PostgreSQL archive")
    partial = directory / "database.partial"
    db = (*COMPOSE, "exec", "-T", "db")
    with partial.open("xb") as dump:
        os.fchmod(dump.fileno(), 0o600)
        run(
            *db,
            "sh",
            "-ec",
            'exec pg_dump -Fc -U "${POSTGRES_USER:?}" -d "${POSTGRES_DB:?}"',
            stdout=dump,
            timeout=1800,
        )
        os.fsync(dump.fileno())
    require(partial.stat().st_size > 0, "Empty database backup")
    with partial.open("rb") as dump:
        toc = run(*db, "pg_restore", "--list", stdin=dump, timeout=300)
        require(
            "TABLE DATA public django_migrations " in toc,
            "Archive lacks the Django migrations table",
        )
    # Parse the data blocks as well as the TOC. Never connect to a restore target.
    with partial.open("rb") as dump:
        run(*db, "pg_restore", "--exit-on-error", "--file=/dev/null", stdin=dump, timeout=1800)
    partial.rename(directory / "database.dump")


def public_health(websocket):
    connection = http.client.HTTPSConnection(HOST, timeout=8)
    try:
        if not websocket:
            connection.request("GET", "/api/health/")
            response = connection.getresponse()
            require(
                response.status == 200 and json.loads(response.read(4096)).get("status") == "ok",
                "Public API health failed",
            )
            return
        key = base64.b64encode(os.urandom(16)).decode()
        connection.request(
            "GET",
            "/ws/notifications/",
            headers={
                "Origin": f"https://{HOST}",
                "Connection": "Upgrade",
                "Upgrade": "websocket",
                "Sec-WebSocket-Version": "13",
                "Sec-WebSocket-Key": key,
            },
        )
        response = connection.getresponse()
        challenge = (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
        expected = base64.b64encode(hashlib.sha1(challenge).digest()).decode()
        require(
            response.status == 101
            and response.getheader("Upgrade", "").lower() == "websocket"
            and "upgrade"
            in response.getheader("Connection", "").lower().replace(" ", "").split(",")
            and response.getheader("Sec-WebSocket-Accept") == expected,
            "Public WebSocket handshake failed",
        )
    finally:
        connection.close()


def wait_for(label, check, seconds=60):
    deadline = time.monotonic() + seconds
    while True:
        try:
            check()
            return
        except (ReleaseError, OSError, ValueError, http.client.HTTPException):
            if time.monotonic() >= deadline:
                raise ReleaseError(f"Readiness failed: {label}") from None
            time.sleep(3)


def check_app_redis(service, compose=COMPOSE):
    try:
        run(*compose, "exec", "-T", service, "python", "-c", REDIS_PROBE, timeout=10)
    except ReleaseError:
        raise ReleaseError(f"Authenticated Redis check failed for {service}") from None


def verify(compose, images):
    for service, digest in images.items():
        cid = running_container(service, compose)
        require(container_image(service, cid) == digest, f"Wrong image for {service}")
        if service == "backend" and "daphne" not in images:
            # The legacy Docker probe does not supply the production Host.
            wait_for(
                "legacy Gunicorn",
                lambda: run(
                    *compose,
                    "exec",
                    "-T",
                    "backend",
                    "python",
                    "-c",
                    "import http.client,sys; c=http.client.HTTPConnection('127.0.0.1',8000,timeout=5); "
                    "c.request('GET','/api/health/',headers={'Host':'app.mixity.ru','X-Forwarded-Proto':'https'}); "
                    "sys.exit(c.getresponse().status!=200)",
                ),
                seconds=180,
            )
        else:
            status = run(
                "docker",
                "inspect",
                "--format",
                "{{.State.Health.Status}}",
                cid,
            )
            require(status == "healthy", f"Unhealthy service: {service}")
    if "daphne" in images:
        # A bind mount can still refer to the inode from before an atomic rotation.
        mounted = run(
            *compose, "exec", "-T", "redis", "sha256sum", "/run/secrets/redis_password", timeout=10
        )
        require(
            mounted.partition(" ")[0] == hashlib.sha256(redis_password()).hexdigest(),
            "Mounted Redis credential differs from provisioned secret",
        )
        for service in ("backend", "daphne"):
            check_app_redis(service, compose)
    run(*compose, "exec", "-T", "backend", "python", "manage.py", "migrate", "--check")
    wait_for("HTTPS API", lambda: public_health(False))
    if "daphne" in images:
        wait_for("WSS transport", lambda: public_health(True))


def activate(compose, images):
    # Do not recreate DB, ClamAV or their volumes. Refresh frontend's backend DNS.
    for service in ("backend", "frontend", "redis", "daphne"):
        if service not in images:
            continue
        # Compose cannot detect changes to the contents of a file-backed secret.
        options = ["--no-build", "--pull", "never", "--no-deps", "-d", "--force-recreate"]
        if service != "backend" or "daphne" in images:
            options.extend(["--wait", "--wait-timeout", "180"])
        print(f"Starting {service}")
        run(*compose, "up", *options, service, timeout=210)
    verify(compose, images)


def check_retained(directory, images):
    retained = read_record(directory / "images.json")
    require(
        retained == retained_overrides(images), "Retained service identities differ from record"
    )
    for service, digest in images.items():
        require(
            image_id(retained["services"][service]["image"]) == digest,
            f"Retained image unavailable or changed: {service}",
        )


def rollback(directory, record, changed):
    print(f"Restoring {record['previous']}")
    previous = record["previous"]
    images = record["images"]
    validate_images(images, legacy_allowed=True)
    compose = (*COMPOSE, "-f", str(directory / "images.json"))
    if changed:
        check_retained(directory, images)
    cleanup_failed = False
    if changed and "daphne" not in images:
        try:
            run(*COMPOSE, "stop", "daphne", "redis", timeout=90)
        except ReleaseError:
            cleanup_failed = True
    checkout(previous)
    run(*compose, "config", "--quiet")
    if changed:
        if "daphne" in images:
            validate_redis(configured_services(compose))
        activate(compose, images)
    else:
        verify(compose, images)
    require(not cleanup_failed, "Could not stop notification services")
    print("Rollback verified. Database was not restored.")


VERIFIED = ("completed", "rolled_back", "recovered")


def verified_record(directory, outcome):
    # Bind the terminal outcome to this attempt and the files actually present.
    # A rollback before activation has neither activation nor deployed images.
    files = ["previous.json", "images.json"]
    if outcome != "rolled_back" or os.path.lexists(directory / "activation.json"):
        files.append("activation.json")
    if outcome == "completed" or os.path.lexists(directory / "deployed.json"):
        files.append("deployed.json")
    return {
        "attempt": directory.name,
        "outcome": outcome,
        "records": {name: file_digest(directory / name) for name in files},
    }


def finish(directory, outcome):
    atomic_json(directory / "state.json", outcome)
    atomic_json(STATE / "current.json", verified_record(directory, outcome))


def deployment_preflight():
    # A missing or replaced pointer must not hide an unfinished operation.
    current = STATE / "current.json"
    tracked = False
    for directory in STATE.iterdir():
        state = directory / "state.json"
        if not (os.path.lexists(state) or os.path.lexists(directory / "activation.json")):
            continue
        tracked = True
        outcome = read_record(state)
        if outcome == "activating":
            raise ReleaseError("Unresolved activation. Inspect the release and use recover.")
        if outcome in (
            "preparing",
            "rolling_back",
            "rollback_failed",
            "recovering",
            "recovery_failed",
        ):
            raise ReleaseError(
                f"Unresolved release ({outcome}). Preserve records for owner review."
            )
        require(outcome in VERIFIED, "Unresolved release. Invalid state requires owner review.")
    if not tracked and not os.path.lexists(current):
        return  # Historical installations have no activation or state records.

    pointer = read_record(current)
    name = pointer.get("attempt") if isinstance(pointer, dict) else None
    require(
        isinstance(name, str) and re.fullmatch(r"[0-9a-f]{40}-[a-z0-9_]+", name),
        "Invalid current release record. Owner review required.",
    )
    directory = STATE / name
    require(directory.is_dir() and not directory.is_symlink(), "Invalid current release directory")
    outcome = read_record(directory / "state.json")
    require(
        outcome in VERIFIED and pointer == verified_record(directory, outcome),
        "Inconsistent release evidence. Owner review required.",
    )
    record = read_record(directory / "previous.json")
    revision = "target" if outcome == "completed" else "previous"
    require(
        isinstance(record, dict)
        and record.get("target") == name[:40]
        and record.get(revision) == run("git", "rev-parse", "HEAD"),
        "Checkout differs from verified release. Owner review required.",
    )


def restore_rebuilt_tags(directory, images, rebuilt):
    # No replacement was requested. Prove that every service still uses its
    # original image before repairing any name needed by later inspections.
    check_retained(directory, images)
    for service, previous in images.items():
        build = rebuilt.get("backend" if service == "daphne" else service)
        current = container_image(service, running_container(service), rebuilt=build)
        require(current == previous, f"Unexpected image for {service} before activation")
    for reference, previous, built in rebuilt.values():
        require(inspect_image(reference) == built, "Rebuilt tag changed before restoration")
        run("docker", "image", "tag", previous, reference)
        require(image_id(reference) == previous, "Restored SHA tag verification failed")


def verified_rollback(directory, record, changed, *, rebuilt=None):
    state = directory / "state.json"
    try:
        # Before activation, preparing already blocks another deployment even
        # when a full disk prevents further writes.
        if changed:
            atomic_json(state, "rolling_back")
        elif rebuilt:
            restore_rebuilt_tags(directory, record["images"], rebuilt)
        rollback(directory, record, changed)
    except (Exception, KeyboardInterrupt):
        atomic_json(state, "rollback_failed")
        raise
    finish(directory, "rolled_back")


def manual_rollback(directory):
    require(directory.resolve().parent == STATE.resolve(), "Unknown release directory")
    record = json.loads((directory / "previous.json").read_text())
    deployed = json.loads((directory / "deployed.json").read_text())
    run("git", "diff", "--quiet", "HEAD", "--")
    require(
        run("git", "rev-parse", "HEAD") == record["target"],
        "Release record does not match the current checkout",
    )
    validate_images(deployed, legacy_allowed=False)
    validate_images(record["images"], legacy_allowed=True)
    if "daphne" in record["images"]:
        validate_redis(configured_services(COMPOSE))
    for service, digest in deployed.items():
        current = container_image(service, container(service))
        require(current == digest, f"Current {service} image changed")
    check_retained(directory, record["images"])
    deployment_preflight()
    atomic_json(STATE / "current.json", {"rollback": directory.name})
    verified_rollback(directory, record, changed=True)


def prerequisites():
    ids = {}
    for name in ("db", "clamav"):
        ids[name] = running_container(name)
        status = run("docker", "inspect", "--format", "{{.State.Health.Status}}", ids[name])
        require(status == "healthy", f"Prerequisite unavailable: {name}")
    return ids


def redis_image():
    return image_id(run(*COMPOSE, "config", "--images", "redis"))


def check_application_tags(target, images):
    for name in APPS:
        require(
            image_id(f"mixity-{name}:{target}") == images[name],
            f"Target images changed: {name}",
        )


def mark_activation(directory, record, images, ids):
    activation = directory / "activation.json"
    backup_digest = file_digest(directory / "database.dump")
    check_application_tags(record["target"], images)
    atomic_json(
        activation,
        {
            "attempt": directory.name,
            "checkout": str(Path.cwd()),
            "group": os.getpgrp(),
            "previous": record,
            "images": images,
            "prerequisites": ids,
            "backup": backup_digest,
        },
    )
    atomic_json(directory / "state.json", "activating")
    # Publish eligibility last. A SHA (or even the complete image set) can recur.
    atomic_json(
        STATE / "current.json", {"attempt": directory.name, "digest": file_digest(activation)}
    )


def require_quiescent(group):
    # The SSH parent can die while docker compose or its plugin still runs.
    require(type(group) is int and group > 1, "Invalid release process group")
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return
    except PermissionError:
        pass
    raise ReleaseError("Deployment process group still present. Wait and investigate.")


def recovery_record(directory):
    require(
        directory.resolve().parent == STATE.resolve()
        and not directory.is_symlink()
        and directory.is_dir()
        and directory.stat().st_uid == os.getuid()
        and not directory.stat().st_mode & 0o077,
        "Unknown or unsafe recovery directory",
    )
    require(not os.path.lexists(directory / "deployed.json"), "Completed release. Use rollback.")
    state = directory / "state.json"
    require(read_record(state) == "activating", "Release is not awaiting activation recovery")
    path = directory / "activation.json"
    require(
        read_record(STATE / "current.json")
        == {"attempt": directory.name, "digest": file_digest(path)},
        "Stale or inconsistent activation record",
    )
    activation = read_record(path)
    record = read_record(directory / "previous.json")
    require(
        isinstance(activation, dict)
        and activation.get("attempt") == directory.name
        and activation.get("checkout") == str(Path.cwd())
        and isinstance(record, dict)
        and activation.get("previous") == record,
        "Activation does not match the previous release or checkout",
    )
    require_quiescent(activation.get("group"))
    previous, target = record.get("previous"), record.get("target")
    require(
        isinstance(previous, str)
        and SHA.fullmatch(previous)
        and isinstance(target, str)
        and SHA.fullmatch(target)
        and directory.name.startswith(target + "-"),
        "Invalid release revisions",
    )
    old, images = record.get("images"), activation.get("images")
    validate_images(old, legacy_allowed=True)
    validate_images(images, legacy_allowed=False)
    run("git", "diff", "--quiet", "HEAD", "--")
    require(run("git", "rev-parse", "HEAD") == target, "Checkout does not match interrupted target")
    require(
        run("git", "rev-parse", "--verify", previous + "^{commit}") == previous,
        "Previous commit unavailable",
    )
    require(
        file_digest(directory / "database.dump") == activation.get("backup"),
        "Validated backup changed",
    )
    credentials()
    os.environ.update(MIXITY_BACKEND_TAG=target, MIXITY_FRONTEND_TAG=target)
    require(prerequisites() == activation.get("prerequisites"), "Prerequisite containers changed")
    validate_target(target)
    check_application_tags(target, images)
    require(redis_image() == images["redis"], "Target images changed: redis")
    check_retained(directory, old)
    for service, digest in images.items():
        cid = container(service, optional=service not in old)
        if cid is not None:
            rebuilt = None
            if previous == target and service in old and service != "redis":
                repository = "frontend" if service == "frontend" else "backend"
                rebuilt = (f"mixity-{repository}:{target}", old[service], digest)
            require(
                container_image(service, cid, rebuilt=rebuilt) in (digest, old.get(service)),
                f"Unexpected image for {service}",
            )

    return record


def recover(directory):
    record = recovery_record(directory)
    # A second interruption during rollback needs owner review, never a blind retry.
    state = directory / "state.json"
    atomic_json(state, "recovering")
    try:
        rollback(directory, record, changed=True)
    except (Exception, KeyboardInterrupt) as error:
        atomic_json(state, "recovery_failed")
        reason = str(error) if isinstance(error, ReleaseError) else type(error).__name__
        raise ReleaseError(
            f"Recovery failed: {reason}. Preserve records for owner review."
        ) from None
    finish(directory, "recovered")
    print("Interrupted activation recovered and verified.")


def deploy(target):
    require(SHA.fullmatch(target), "A full tested commit SHA is required")
    deployment_preflight()
    credentials()
    docker_root = run("docker", "info", "--format", "{{.DockerRootDir}}")
    disk_check(STATE, docker_root)
    run("docker", "compose", "version")
    run("docker", "buildx", "version")
    run("git", "diff", "--quiet", "HEAD", "--")
    require(
        not run("git", "ls-files", "--others", "--exclude-standard", "--", "backend", "frontend"),
        "Unexpected untracked files in application directories",
    )
    run("git", "fetch", "--no-tags", "origin", target, timeout=180)
    require(
        run("git", "rev-parse", "--verify", target + "^{commit}") == target,
        "Tested commit unavailable",
    )
    run(*COMPOSE, "config", "--quiet")
    ids = prerequisites()
    run(*COMPOSE, "exec", "-T", "db", "sh", "-ec", "pg_dump --version && pg_restore --version")
    directory = Path(tempfile.mkdtemp(prefix=target + "-", dir=STATE))
    print(f"Release record: {directory}")
    references = {}
    rebuilt = {}
    record = snapshot(directory, target, references=references)
    atomic_json(directory / "state.json", "preparing")
    atomic_json(STATE / "current.json", {"attempt": directory.name})
    changed = False
    try:
        checkout(target)
        os.environ.update(MIXITY_BACKEND_TAG=target, MIXITY_FRONTEND_TAG=target)
        run(*COMPOSE, "config", "--quiet")
        validate_target(target)
        images = {}
        build_deadline = time.monotonic() + BUILD_TIMEOUT
        for application in APPS:
            remaining = build_deadline - time.monotonic()
            require(remaining > 0, "Application image build deadline exceeded")
            print(f"Building {application} image for {target}")
            run(*COMPOSE, "build", application, timeout=remaining)
            reference = f"mixity-{application}:{target}"
            built = image_id(reference)
            images[application] = built
            # Only a containerd fallback tied to this exact SHA tag needs repair.
            consumers = ("backend", "daphne") if application == "backend" else ("frontend",)
            if record["previous"] == target and any(
                references.get(s) == reference for s in consumers
            ):
                previous = record["images"][application]
                if built != previous:
                    rebuilt[application] = (reference, previous, built)
        run(*COMPOSE, "pull", "--policy", "missing", "redis", timeout=300)
        images["daphne"] = images["backend"]
        images["redis"] = redis_image()
        check_application_tags(target, images)
        disk_check(STATE, docker_root)
        backup(directory)
        disk_check(STATE, docker_root)
        mark_activation(directory, record, images, ids)
        changed = True
        activate(COMPOSE, images)
        atomic_json(directory / "deployed.json", images)
    except (Exception, KeyboardInterrupt) as failure:
        print(f"Release failed: {failure}", file=sys.stderr)
        try:
            verified_rollback(directory, record, changed, rebuilt=rebuilt)
        except (Exception, KeyboardInterrupt) as error:
            raise ReleaseError(f"ROLLBACK FAILED: {error}. Owner intervention required.") from None
        raise ReleaseError("Deployment failed. Previous application verified.") from None
    # deployed.json already excludes recovery if interrupted during this final write.
    finish(directory, "completed")
    print(f"Release verified: {target}. WSS transport only.")


def main(args):
    manifest_store.cache_clear()
    if args == ["inspect-images"]:
        images = application_images()
        require(application_images() == images, "Application images changed during inspection")
        for service, digest in images.items():
            print(f"{service} eligible for retention: {digest}")
        return
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ReleaseError("Another release operation holds the deployment lock") from None
        if len(args) == 2 and args[0] == "rollback":
            manual_rollback(Path(args[1]))
        elif len(args) == 2 and args[0] == "recover":
            recover(Path(args[1]))
        elif len(args) == 1:
            if os.getpgrp() != os.getpid():
                os.setpgid(0, 0)
            deploy(args[0])
        else:
            raise ReleaseError(
                "Expected inspect-images, a release SHA or (rollback|recover) RECORD_DIRECTORY"
            )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(sys.argv[1:])
    except ReleaseError as error:
        sys.exit(str(error))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit(
            f"Release operation failed ({type(error).__name__}). Check records and permissions."
        )
