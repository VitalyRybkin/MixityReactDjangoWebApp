"""Read-only notification probes for scripts/monitor.sh. Emit only safe summaries."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from release import STATE, public_health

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


def redis_metrics(cid, samples):
    limit = int(docker("inspect", "--format", "{{.HostConfig.Memory}}", cid))
    raw = docker("exec", cid, "sh", "-ec", REDIS_INFO)
    fields = dict(line.split(":", 1) for line in raw.splitlines() if ":" in line)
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
    if oom > previous.get("oom", 0) or rejected > previous.get("rejected", 0):
        print(
            f"DEGRADED Redis errors observed. Process totals: OOM={oom}, rejected write commands={rejected}"
        )
    samples["redis"] = {"run": fields["run_id"], "oom": oom, "rejected": rejected}


def publications(cid, samples):
    now = int(time.time())
    since = min(samples.get("until", now - 300), now)
    data = docker(
        "logs", "--since", str(since), "--until", str(now), "--tail", "5000", cid, logs=True
    )
    count = len(PUBLICATION.findall(data))
    if count:
        print(f"DEGRADED Notification publication failures: {count}")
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


def main(backend, redis):
    for websocket, name, severity in (
        (False, "HTTPS API", "CRITICAL"),
        (True, "WSS transport", "DEGRADED"),
    ):
        try:
            public_health(websocket)
            print(f"OK Public {name} ready")
        except Exception:
            print(f"{severity} Public {name} check failed")
    try:
        samples = json.loads(SAMPLES.read_text())
        if not isinstance(samples, dict):
            raise ValueError
    except FileNotFoundError:
        samples = {}
    except (OSError, ValueError):
        print("WARNING Cannot read notification probe state")
        samples = {}
    seen = {os.stat("/").st_dev}  # The shell already checks root usage.
    for name, check, args in (
        ("Redis metrics", redis_metrics, (redis, samples) if redis else None),
        ("publication log", publications, (backend, samples) if backend else None),
        ("Docker storage", docker_storage, (seen,)),
        ("deployment archives", release_storage, (seen,)),
    ):
        if args is not None:
            try:
                check(*args)
            except Exception:
                print(f"WARNING Unable to inspect {name}")
    try:
        SAMPLES.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=SAMPLES.parent, delete=False) as tmp:
            json.dump(samples, tmp)
        os.replace(tmp.name, SAMPLES)
    except OSError:
        print("WARNING Cannot save notification probe state")


if __name__ == "__main__":
    os.umask(0o077)
    main(*sys.argv[1:])
