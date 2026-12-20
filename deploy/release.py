"""Run from the existing VPS checkout. The workflow supplies this file over SSH."""

import base64
import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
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
        "repairs/seals/mishenkin.png",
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


def image_id(reference):
    value = run("docker", "image", "inspect", "--format", "{{.Id}}", reference)
    require(IMAGE.fullmatch(value), f"Invalid local image identity for {reference}")
    return value


def container(service, compose=COMPOSE):
    cid = run(*compose, "ps", "--all", "-q", service)
    require(cid and len(cid.splitlines()) == 1, f"Expected one container for {service}")
    # --all also returns containers created by compose run. A leftover task
    # cannot stand in for a missing service, even if it used the same image.
    oneoff = run(
        "docker", "inspect", "--format", '{{index .Config.Labels "com.docker.compose.oneoff"}}', cid
    )
    require(oneoff.lower() != "true", f"Found only a one-off container for {service}")
    return cid


def container_image(service, cid):
    value = run("docker", "inspect", "--format", "{{.Image}}", cid)
    require(IMAGE.fullmatch(value), f"Invalid container image for {service}")
    return value


def running_container(service, compose=COMPOSE):
    cid = container(service, compose)
    running = run("docker", "inspect", "--format", "{{.State.Running}}", cid)
    require(running == "true", f"Service not running: {service}")
    return cid


def validate_images(images, *, legacy_allowed):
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


def snapshot(directory, target):
    previous = run("git", "rev-parse", "HEAD")
    require(SHA.fullmatch(previous), "Invalid deployed commit")
    services = set(run(*COMPOSE, "config", "--services").split())
    apps = APPS + SOCKETS if services.intersection(SOCKETS) else APPS
    require(services.issuperset(apps), "Incomplete Compose service list")
    images = {name: container_image(name, container(name)) for name in apps}
    validate_images(images, legacy_allowed=True)
    # Legacy Compose used implicit names. Keep aliases even on same-SHA rebuilds.
    overrides = {}
    for service, digest in images.items():
        repository = "backend" if service == "daphne" else service
        tag = f"mixity-retained-{repository}:{digest.split(':')[1]}"
        run("docker", "image", "tag", digest, tag)
        overrides[service] = {"image": tag}
    record = {"previous": previous, "target": target, "images": images}
    (directory / "previous.json").write_text(json.dumps(record, indent=2))
    (directory / "images.json").write_text(json.dumps({"services": overrides}))
    print(f"Previous release {previous}, retained images {images}")
    return record


def backup(directory):
    print("Creating and validating PostgreSQL archive")
    partial = directory / "database.partial"
    db = (*COMPOSE, "exec", "-T", "db")
    with partial.open("xb") as dump:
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


def rollback(directory, record, changed):
    print(f"Restoring {record['previous']}")
    previous = record["previous"]
    images = record["images"]
    validate_images(images, legacy_allowed=True)
    compose = (*COMPOSE, "-f", str(directory / "images.json"))
    if changed:
        retained = json.loads((directory / "images.json").read_text())["services"]
        require(set(retained) == set(images), "Retained service identities differ from record")
        for service, digest in images.items():
            require(
                image_id(retained[service]["image"]) == digest,
                f"Retained image unavailable or changed: {service}",
            )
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
    if "daphne" in record["images"]:
        validate_redis(configured_services(COMPOSE))
    for service, digest in deployed.items():
        current = container_image(service, container(service))
        require(current == digest, f"Current {service} image changed")
    rollback(directory, record, changed=True)


def deploy(target):
    require(SHA.fullmatch(target), "A full tested commit SHA is required")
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
    for name in ("db", "clamav"):
        cid = running_container(name)
        status = run("docker", "inspect", "--format", "{{.State.Health.Status}}", cid)
        require(status == "healthy", f"Prerequisite unavailable: {name}")
    run(*COMPOSE, "exec", "-T", "db", "sh", "-ec", "pg_dump --version && pg_restore --version")
    directory = Path(tempfile.mkdtemp(prefix=target + "-", dir=STATE))
    print(f"Release record: {directory}")
    record = snapshot(directory, target)
    changed = False
    try:
        checkout(target)
        os.environ.update(MIXITY_BACKEND_TAG=target, MIXITY_FRONTEND_TAG=target)
        run(*COMPOSE, "config", "--quiet")
        validate_target(target)
        build_deadline = time.monotonic() + BUILD_TIMEOUT
        for application in APPS:
            remaining = build_deadline - time.monotonic()
            require(remaining > 0, "Application image build deadline exceeded")
            print(f"Building {application} image for {target}")
            run(*COMPOSE, "build", application, timeout=remaining)
        run(*COMPOSE, "pull", "--policy", "missing", "redis", timeout=300)
        images = {name: image_id(f"mixity-{name}:{target}") for name in APPS}
        images["daphne"] = images["backend"]
        images["redis"] = image_id(run(*COMPOSE, "config", "--images", "redis"))
        disk_check(STATE, docker_root)
        backup(directory)
        disk_check(STATE, docker_root)
        changed = True
        activate(COMPOSE, images)
        (directory / "deployed.json").write_text(json.dumps(images, indent=2))
    except (Exception, KeyboardInterrupt) as failure:
        print(f"Release failed: {failure}", file=sys.stderr)
        try:
            rollback(directory, record, changed)
        except (Exception, KeyboardInterrupt) as error:
            raise ReleaseError(f"ROLLBACK FAILED: {error}. Owner intervention required.") from None
        raise ReleaseError("Deployment failed. Previous application verified.") from None
    print(f"Release verified: {target}. WSS transport only.")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
        with (STATE / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if len(sys.argv) == 3 and sys.argv[1] == "rollback":
                manual_rollback(Path(sys.argv[2]))
            elif len(sys.argv) == 2:
                deploy(sys.argv[1])
            else:
                sys.exit("Expected a release SHA or rollback RECORD_DIRECTORY")
    except (ReleaseError, OSError, ValueError) as error:
        sys.exit(str(error))
