"""Exercise both Nginx configurations on loopback with HTTP echo upstreams."""

import http.client
import os
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = "/ws/notifications/"


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(4)]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in sockets]


def request(port_number, path, status, body=None, upgrade="websocket"):
    conn = http.client.HTTPConnection("127.0.0.1", port_number, timeout=5)
    try:
        conn.request(
            "GET",
            path,
            headers={
                "Host": "app.mixity.ru",
                "Origin": "https://app.mixity.ru",
                "Upgrade": upgrade,
                "Connection": "Upgrade",
                "X-Forwarded-For": "192.0.2.1",
                "X-Forwarded-Proto": "https",
            },
        )
        response = conn.getresponse()
        assert response.status == status, (path, response.status)
        if body is not None:
            assert response.read().decode() == body, path
    finally:
        conn.close()


def check(tmp):
    edge, inner, backend, daphne = ports()
    frontend = (HERE.parents[1] / "frontend/nginx.conf").read_text()
    locations = (HERE / "mixity-websocket-locations.conf").read_text()
    zones = (HERE / "mixity-websocket.conf").read_text()
    assert "resolver 127.0.0.11 valid=10s ipv6=off;" in frontend
    assert "set $mixity_daphne daphne:8001;" in frontend
    assert "proxy_pass http://127.0.0.1:8080;" in locations
    frontend = frontend.replace("listen 80;", f"listen 127.0.0.1:{inner};")
    frontend = frontend.replace("backend:8000", f"127.0.0.1:{backend}")
    frontend = frontend.replace("/usr/share/nginx/html", str(tmp)).replace("/var/www", str(tmp))
    locations = locations.replace("127.0.0.1:8080", f"127.0.0.1:{inner}")
    for path in (
        "index.html",
        "media/docs/private",
        "media/repair_closing/private",
        "media/public",
    ):
        (tmp / path).parent.mkdir(exist_ok=True, parents=True)
        (tmp / path).write_text(path)

    config = f"""
        daemon off;
        master_process off;
        pid nginx.pid;
        error_log stderr warn;
        events {{}}
        http {{
            client_body_temp_path body;
            proxy_temp_path proxy;
            fastcgi_temp_path fastcgi;
            uwsgi_temp_path uwsgi;
            scgi_temp_path scgi;
            log_format main '$request';
            access_log access.log combined;
            {zones}
            {frontend}
            server {{
                listen 127.0.0.1:{edge};
                server_name app.mixity.ru;
                {locations}
                location / {{ proxy_pass http://127.0.0.1:{inner}; }}
            }}
            server {{ listen 127.0.0.1:{backend}; return 204; }}
            server {{
                listen 127.0.0.1:{daphne};
                access_log off;
                return 200 "$request_uri $http_upgrade $http_connection $http_host $http_origin $http_x_forwarded_for $http_x_forwarded_proto";
            }}
        }}
    """.replace("/var/log/nginx/access.log", "access.log")
    cmd = [
        os.environ.get("NGINX_BIN", "nginx"),
        "-p",
        f"{tmp}/",
        "-c",
        "nginx.conf",
        "-e",
        "stderr",
    ]
    conf = tmp / "nginx.conf"
    conf.write_text(config)
    subprocess.run([*cmd, "-t"], check=True)
    # Keep Docker DNS in the syntax check. Use a numeric echo target for local routing.
    conf.write_text(config.replace("daphne:8001", f"127.0.0.1:{daphne}"))
    proc = subprocess.Popen(cmd)
    try:
        deadline = time.monotonic() + 5
        while True:
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Nginx failed to start")
            try:
                request(edge, "/api/health/", 204)
                break
            except ConnectionRefusedError:
                time.sleep(0.02)
        for listener in (edge, inner):
            for path in ("/ws", "/ws/", "/ws/notifications", "/ws/other", "/ws/../api/"):
                request(listener, path + "?canary", 404)
            for path in (WS + "?canary", WS + "?0", "/ws/%ZZ?canary", "/ws//notifications/"):
                request(listener, path, 400)
            request(listener, WS, 400, upgrade="")
        # The HTTP fixture must override the forged https scheme and client IP.
        request(
            edge,
            WS,
            200,
            f"{WS} websocket upgrade app.mixity.ru https://app.mixity.ru 127.0.0.1 http",
        )
        for path in ("/api/health/", "/admin/", "/docs/"):
            request(edge, path, 204)
        for path in (
            "/media/docs/private",
            "/media/repair_closing",
            "/media/repair_closing/private",
        ):
            request(edge, path, 404)
        request(edge, "/media/public", 200, "media/public")
        request(edge, "/orders/42", 200, "index.html")
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    log = (tmp / "access.log").read_text()
    assert "/orders/42" in log and "canary" not in log and WS not in log


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
    print("Nginx notification routing checks passed")
