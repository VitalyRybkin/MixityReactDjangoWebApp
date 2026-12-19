"""Read-only notification probes for scripts/monitor.sh. Emit only safe summaries."""

import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from release import STATE, check_app_redis, public_health

RELEASES = Path(os.environ.get("MIXITY_RELEASE_DIR", STATE))
SAMPLES = Path(os.environ.get("MIXITY_MONITOR_STATE", STATE.parent / "monitor.json"))
REDIS_INFO = (
    'export REDISCLI_AUTH="$(cat /run/secrets/redis_password)"; '
    "exec redis-cli --raw -e INFO server memory errorstats commandstats"
)
WRITES = {
    "zadd",
    "zrem",
    "zremrangebyscore",
    "expire",
    "del",
    "eval",
    "evalsha",
    "bzpopmin",
    "zpopmin",
}
PUBLICATION = re.compile(
    r"^[\d :,.-]+WARNING notifications\.services\.events: Notification publication failed \(\w+\)$",
    re.MULTILINE,
)


def docker(*args, logs=False):
    # Django writes warnings to stderr. Do not copy Docker output into alerts.
    return subprocess.run(
        ["docker", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if logs else subprocess.DEVNULL,
        timeout=10,
        check=True,
    ).stdout.decode(errors="replace")


@contextmanager
def state_lock():
    # Lock a stable sibling because the state file itself is replaced atomically.
    SAMPLES.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with SAMPLES.with_name(SAMPLES.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load_samples():
    try:
        samples = json.loads(SAMPLES.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(samples, dict):
        raise ValueError
    pending = samples.get("pending", {})
    if not isinstance(pending, dict) or any(
        name not in ("publications", "oom", "rejected") or type(count) is not int or count < 0
        for name, count in pending.items()
    ):
        raise ValueError
    batch = samples.get("batch")
    if pending and (not isinstance(batch, str) or not re.fullmatch(r"[a-f0-9]{32}", batch)):
        raise ValueError
    return samples


def save_samples(samples):
    with tempfile.NamedTemporaryFile(mode="w", dir=SAMPLES.parent, delete=False) as tmp:
        json.dump(samples, tmp)
    os.replace(tmp.name, SAMPLES)


def acknowledge(batch):
    with state_lock():
        samples = load_samples()
        if not samples.get("pending") or samples.get("batch") != batch:
            return False  # A newer probe may already have queued more observations.
        del samples["batch"], samples["pending"]
        save_samples(samples)
        return True


def record(samples, name, count):
    if count > 0:
        pending = samples.setdefault("pending", {})
        pending[name] = pending.get(name, 0) + count
        samples["batch"] = secrets.token_hex(16)


def redis_metrics(cid, samples):
    limit = int(docker("inspect", "--format", "{{.HostConfig.Memory}}", cid))
    raw = docker("exec", cid, "sh", "-ec", REDIS_INFO)
    fields = dict(line.split(":", 1) for line in raw.splitlines() if ":" in line)
    if not re.fullmatch(r"[a-f0-9]{40}", fields["run_id"]):
        raise ValueError
    used, maximum = int(fields["used_memory"]), int(fields["maxmemory"])
    if not maximum or maximum >= limit or fields["maxmemory_policy"] != "noeviction":
        level = "DEGRADED"
    elif used >= maximum * 0.9:
        level = "DEGRADED"
    else:
        level = "WARNING" if used >= maximum * 0.8 else "OK"
    print(f"{level} Redis used_memory={used} maxmemory={maximum} container_limit={limit} bytes")

    # OOM replies and rejected commands can overlap, especially in Lua scripts.
    oom = int(fields.get("errorstat_OOM", "count=0").removeprefix("count="))
    rejected = sum(
        int(match[1])
        for cmd in WRITES
        if (match := re.search(r"rejected_calls=(\d+)", fields.get("cmdstat_" + cmd, "")))
    )
    previous = samples.get("redis", {})
    if fields["run_id"] != previous.get("run"):
        previous = {}
    record(samples, "oom", oom - previous.get("oom", 0))
    record(samples, "rejected", rejected - previous.get("rejected", 0))
    samples["redis"] = {"run": fields["run_id"], "oom": oom, "rejected": rejected}


def publications(cid, samples):
    now = int(time.time())
    since = min(samples.get("until", now - 300), now)
    data = docker(
        "logs", "--since", str(since), "--until", str(now), "--tail", "5000", cid, logs=True
    )
    record(samples, "publications", len(PUBLICATION.findall(data)))
    if len(data.splitlines()) >= 5000:
        print("WARNING Backend log scan reached its line limit")
    samples["until"] = now


def disk(name, path, seen):
    device = path.stat().st_dev
    usage = shutil.disk_usage(path)
    percent = 100 * usage.used // (usage.used + usage.free)
    if device not in seen and percent >= 80:
        level = "CRITICAL" if percent >= 90 else "WARNING"
        print(f"{level} {name} disk usage is {percent}%")
    if usage.free < int(os.environ.get("MIXITY_MIN_FREE_GIB", "5")) * 2**30:
        print(f"WARNING {name} below deployment free-space threshold")
    seen.add(device)


def docker_storage(seen):
    root = Path(docker("info", "--format", "{{.DockerRootDir}}").strip())
    disk("Docker", root, seen)
    images = docker("image", "ls", "--format", "{{.Repository}} {{.ID}}")
    retained = {
        line.split()[-1] for line in images.splitlines() if line.startswith("mixity-retained-")
    }
    print(f"OK Retained Docker image IDs: {len(retained)}")


def release_storage(seen):
    disk("release storage", RELEASES, seen)
    size = sum(p.stat().st_size for p in RELEASES.glob("*/database.*"))
    print(f"OK Deployment archives including partial files: {size} bytes")


def scan_transients(backend, redis):
    # Persist cursor, counters and unsent numeric deltas together, before SMTP.
    with ExitStack() as stack:
        try:
            stack.enter_context(state_lock())
            samples = load_samples()
            writable = True
        except (OSError, ValueError):
            print("WARNING Cannot read notification probe state")
            samples = {}
            writable = False

        for name, check, cid in (
            ("Redis metrics", redis_metrics, redis),
            ("publication log", publications, backend),
        ):
            if cid:
                try:
                    check(cid, samples)
                except Exception:
                    print(f"WARNING Unable to inspect {name}")

        pending = samples.get("pending", {})
        if pending:
            if pending.get("publications"):
                print(f"DEGRADED Notification publication failures: {pending['publications']}")
            oom, rejected = pending.get("oom", 0), pending.get("rejected", 0)
            if oom or rejected:
                print(
                    f"DEGRADED Redis errors observed. OOM={oom}, rejected write commands={rejected}"
                )
        if writable:
            try:
                save_samples(samples)
                if pending:
                    print("BATCH", samples["batch"])
            except OSError:
                print("WARNING Cannot save notification probe state")


def main(backend, redis, *healthy_apps):
    for websocket, name, severity in (
        (False, "HTTPS API", "CRITICAL"),
        (True, "WSS transport", "DEGRADED"),
    ):
        try:
            public_health(websocket)
            print(f"OK Public {name} ready")
        except Exception:
            print(f"{severity} Public {name} check failed")
    for service in ("backend", "daphne"):
        if redis and service in healthy_apps:
            try:
                check_app_redis(service)
                print(f"OK Redis connectivity from {service}")
            except Exception:
                print(f"DEGRADED Redis connectivity from {service} failed")
    scan_transients(backend, redis)
    seen = {os.stat("/").st_dev}  # The shell already checks root usage.
    for name, check in (
        ("Docker storage", docker_storage),
        ("deployment archives", release_storage),
    ):
        try:
            check(seen)
        except Exception:
            print(f"WARNING Unable to inspect {name}")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["--ack"]:
        sys.exit(0 if acknowledge(sys.argv[2]) else 1)
    main(*sys.argv[1:])
