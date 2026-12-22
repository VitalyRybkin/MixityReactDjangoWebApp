"""Local Mixity services. Only signal private process groups created here."""

import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess as sp
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT.parent / "frontend"
HOST = "127.0.0.1"
UV = ("uv", "run", "--offline", "--no-sync")


@dataclass(frozen=True)
class Service:
    name: str
    port: int
    command: tuple[str, ...]
    cwd: Path = ROOT

    @property
    def address(self) -> str:
        return f"{HOST}:{self.port}"


def services() -> list[Service]:
    return [
        Service(
            "Redis",
            6379,
            (
                "redis-server",
                "--bind",
                HOST,
                "--port",
                "6379",
                "--protected-mode",
                "yes",
                "--daemonize",
                "no",
                "--save",
                "",
                "--appendonly",
                "no",
            ),
        ),
        Service(
            "Django", 8000, (*UV, "python", "manage.py", "runserver", f"{HOST}:8000")
        ),
        Service(
            "Daphne",
            8001,
            (
                *UV,
                "daphne",
                "-b",
                HOST,
                "-p",
                "8001",
                "--websocket-max-message-size",
                "8192",
                "--websocket-max-frame-size",
                "8192",
                "backend.asgi:application",
            ),
        ),
        Service(
            "Vite",
            5173,
            (
                "npm",
                "run",
                "dev",
                "--",
                "--host",
                HOST,
                "--port",
                "5173",
                "--strictPort",
            ),
            UI,
        ),
    ]


def require(*names: str) -> None:
    for name in names:
        if not shutil.which(name):
            raise RuntimeError(
                f"Missing executable: {name}. Check installation and PATH."
            )


def preflight(redis_port: int) -> None:
    require(
        "uv",
        "redis-server",
        "npm",
        "node",
        "lsof",
        "ps",
        str(UI / "node_modules/.bin/vite"),
        str(ROOT / ".venv/bin/daphne"),
        str(ROOT / ".venv/bin/python"),
    )
    check = sp.run(
        [
            str(ROOT / ".venv/bin/python"),
            "-c",
            """
import sys, django, daphne, channels_redis
from app_settings import project_settings as settings
from urllib.parse import urlsplit
url = urlsplit(settings.NOTIFICATIONS_REDIS_URL)
if (url.scheme != 'redis' or url.hostname not in ('127.0.0.1','localhost')
        or (url.port or 6379) != int(sys.argv[1]) or url.password or url.username or url.query):
    raise SystemExit(2)
""",
            str(redis_port),
        ],
        cwd=ROOT,
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
        timeout=10,
    )
    if check.returncode == 2:
        raise RuntimeError(
            "make dev needs local unauthenticated NOTIFICATIONS_REDIS_URL on port 6379. Check credentials/.env or ENV_FILE."
        )
    if check.returncode:
        raise RuntimeError(
            "Check backend .venv dependencies and local Django settings."
        )


def healthy(s: Service) -> bool:
    try:
        if s.name == "Redis":
            with socket.create_connection((HOST, s.port), timeout=0.6) as sock:
                sock.sendall(b"*1\r\n$4\r\nPING\r\n")
                return sock.recv(32) == b"+PONG\r\n"
        http = HTTPConnection(HOST, s.port, timeout=4)
        try:
            http.request("GET", "/" if s.name == "Vite" else "/api/health/")
            response = http.getresponse()
            if response.status != 200:
                return False
            body = response.read(8192)
            if s.name == "Vite":
                return b"/@vite/client" in body and b"/src/main.jsx" in body
            return json.loads(body) == {"status": "ok"}
        finally:
            http.close()
    except (OSError, HTTPException, ValueError):
        return False


def inspect(s: Service, *, probed: bool = False) -> tuple[str, str]:
    result = sp.run(
        ["lsof", "-nP", f"-iTCP:{s.port}", "-sTCP:LISTEN", "-Fp"],
        capture_output=True,
        text=True,
        timeout=3,
    )
    pids = {line[1:] for line in result.stdout.splitlines() if line.startswith("p")}
    if not pids:
        if result.returncode != 1 or result.stderr:
            return "UNVERIFIED", "-"
        with socket.socket() as sock:
            # A listener hidden by OS permissions must not be mistaken for a free port.
            sock.settimeout(0.5)
            try:
                sock.connect((HOST, s.port))
            except ConnectionRefusedError:
                return "STOPPED", "-"
            except OSError:
                return "UNVERIFIED", "-"
            return "OCCUPIED", "-"
    if len(pids) != 1:
        return "OCCUPIED", ",".join(sorted(pids))
    pid = pids.pop()
    command = sp.run(
        ["ps", "-p", pid, "-o", "command="], capture_output=True, text=True, timeout=3
    ).stdout
    marker = {
        "Redis": "redis-server",
        "Django": "manage.py runserver",
        "Daphne": "backend.asgi:application",
        "Vite": "vite",
    }[s.name]
    if marker not in command:
        return "OCCUPIED", pid
    if s.name != "Redis":
        cwd = sp.run(
            ["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"],
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout.splitlines()
        if f"n{s.cwd}" not in cwd:
            return "UNVERIFIED", pid
    return ("RUNNING" if probed or healthy(s) else "UNREADY"), pid


def output(name: str, stream: IO[str]) -> None:
    with stream:
        for line in stream:
            # Drop sensitive log lines, including request query strings.
            if re.search(
                r"(?i)password|secret|authorization|cookie|token|input_value=|DB_USER|DB_HOST|DB_NAME|Bearer |redis[s]?://|postgres(?:ql)?://|eyJ[\w-]+\.|\?\S+=",
                line,
            ):
                line = "[sensitive log line omitted]\n"
            print(f"[{name}] {line}", end="", flush=True)


def send(group: int, sig: int) -> bool:
    try:
        os.killpg(group, sig)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS can return EPERM while the last group member is exiting.
        # Check for live members without reading any command lines.
        rows = sp.check_output(["ps", "-axo", "pgid=,stat="], text=True, timeout=2)
        return any(
            int(pgid) == group and not state.startswith("Z")
            for pgid, state in (row.split() for row in rows.splitlines())
        )


class Supervisor:
    def __init__(self) -> None:
        self.children: dict[str, sp.Popen[str]] = {}
        self.stop = False

    def interrupt(self, *_: object) -> None:
        self.stop = True

    def check(self) -> None:
        if self.stop:
            raise KeyboardInterrupt
        for name, child in self.children.items():
            code = child.poll()
            if code is not None:
                raise RuntimeError(f"{name} exited unexpectedly (status {code})")

    def start(self, s: Service) -> None:
        self.check()
        try:
            child = sp.Popen(
                s.command,
                cwd=s.cwd,
                start_new_session=True,
                stdout=sp.PIPE,
                stderr=sp.STDOUT,
                text=True,
                errors="replace",
                env=dict(os.environ, PYTHONUNBUFFERED="1"),
            )
        except OSError as exc:
            raise RuntimeError(f"{s.name} failed to start: {exc}") from exc
        self.children[s.name] = child
        assert child.stdout
        threading.Thread(
            target=output, args=(s.name, child.stdout), daemon=True
        ).start()

    def wait(self, s: Service, timeout: float = 35) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check()
            if healthy(s):
                state, pid = inspect(s, probed=True)
                self.check()
                if (
                    state == "RUNNING"
                    and os.getpgid(int(pid)) == self.children[s.name].pid
                ):
                    return
            time.sleep(0.15)
        raise RuntimeError(
            f"{s.name} readiness timeout at {s.address}. Check logs, Redis PING or /api/health/ and local database connectivity."
        )

    def shutdown(self) -> None:
        groups = list(reversed(self.children.values()))
        for sig, seconds in [(signal.SIGTERM, 5), (signal.SIGKILL, 2)]:
            for child in groups:
                send(child.pid, sig)
            deadline = time.monotonic() + seconds
            while groups and time.monotonic() < deadline:
                for child in groups:
                    child.poll()
                groups = [child for child in groups if send(child.pid, 0)]
                if groups:
                    time.sleep(0.05)
            if not groups:
                for child in self.children.values():
                    child.wait(timeout=1)
                return
        raise RuntimeError(
            "Some managed process groups did not disappear. Check make dev-status."
        )

    def run(self, items: list[Service]) -> None:
        with open(__file__, "rb") as lock, tempfile.TemporaryDirectory() as work:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError(
                    "Another make dev is active in this checkout."
                ) from None
            try:
                preflight(items[0].port)
                pending = []
                for s in items:
                    state, pid = inspect(s)
                    if state == "STOPPED":
                        pending.append(s)
                    elif state == "RUNNING":
                        print(
                            f"{s.name} already running (PID {pid}), reusing.",
                            flush=True,
                        )
                    else:
                        raise RuntimeError(
                            f"{s.name} {s.address}: {state} (PID {pid}). Check make dev-status and lsof; resolve the listener or health failure first."
                        )
                for stage in ([items[0]], items[1:3], items[3:]):
                    for s in stage:
                        if s in pending:
                            if s.name == "Redis":
                                s = Service(
                                    s.name, s.port, (*s.command, "--dir", work), s.cwd
                                )
                            self.start(s)
                    for s in stage:
                        if s in pending:
                            self.wait(s)
                print("\nMixity development environment")
                for s in items:
                    scheme = {"Redis": "", "Daphne": "ws://"}.get(s.name, "http://")
                    print(
                        f"{s.name:8} READY  {scheme}{s.address}",
                        "managed" if s in pending else "reused",
                    )
                if pending:
                    print("Press Ctrl+C to stop managed services.", flush=True)
                while self.children:
                    self.check()
                    time.sleep(0.2)
            finally:
                self.shutdown()


def main(action: str) -> None:
    if action != "dev-status":
        os.environ["PATH"] += os.pathsep + str(Path.home() / ".local/bin")
        os.environ["UV_PYTHON_DOWNLOADS"] = "never"
    items = services()
    if action == "dev-status":
        require("lsof", "ps")
        for s in items:
            state, pid = inspect(s)
            print(f"{s.name:8} {s.port}  {state:12} PID {pid}")
    elif action == "dev":
        supervisor = Supervisor()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, supervisor.interrupt)
        supervisor.run(items)
    else:
        s = items[{"redis": 0, "daphne": 2, "frontend": 3}[action]]
        require(s.command[0])
        os.chdir(s.cwd)
        os.execvp(s.command[0], s.command)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, sp.TimeoutExpired) as error:
        sys.exit(f"dev: {error}")
