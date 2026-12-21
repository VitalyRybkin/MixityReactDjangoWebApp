"""Verify actual close frames after a Daphne/Autobahn WebSocket upgrade."""

import os
import socket
from typing import Any
from unittest.mock import AsyncMock

from daphne.testing import DaphneProcess

ORIGIN = "https://mixity.test"


def outage_application() -> Any:
    # Called only in the Daphne child. Exercise the real route and consumer
    # without opening a database connection or requiring a live channel layer.
    from django.conf import settings

    from backend.asgi import application
    from notifications import consumers

    settings.NOTIFICATIONS_WS_ORIGINS = [ORIGIN]
    consumers.authenticate = AsyncMock(side_effect=ConnectionError)
    return application


def close_code(port: int, payload: bytes) -> int:
    with (
        socket.create_connection(("127.0.0.1", port), timeout=5) as client,
        client.makefile("rb") as response,
    ):
        client.sendall(
            (
                "GET /ws/notifications/ HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\nOrigin: {ORIGIN}\r\n"
                "Connection: Upgrade\r\nUpgrade: websocket\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n"
            ).encode()
        )
        assert response.readline().startswith(b"HTTP/1.1 101 ")
        while (header := response.readline()) != b"\r\n":
            assert header

        # A single final, masked UTF-8 frame. Require a real server close
        # frame rather than treating an abrupt TCP disconnect as success.
        n = len(payload)
        size = bytes([0x80 | n]) if n < 126 else b"\xfe" + n.to_bytes(2)
        mask = os.urandom(4)
        masked = bytes(value ^ mask[i % 4] for i, value in enumerate(payload))
        client.sendall(b"\x81" + size + mask + masked)
        assert response.read(2) == b"\x88\x02"
        return int.from_bytes(response.read(2))


def test_daphne_application_close_frames() -> None:
    # Deliberately allow an oversized message through to the application.
    # Production's 8192-byte transport limit can reject it first.
    server = DaphneProcess(
        host="127.0.0.1",
        get_application=outage_application,
        kwargs={"websocket_max_message_size": 16384, "websocket_max_frame_size": 16384},
    )
    server.start()
    try:
        assert server.ready.wait(10), "Daphne failed to start"
        port = server.port.value
        assert close_code(port, b"{}") == 4400
        assert close_code(port, b"x" * 8193) == 4409
        auth = b'{"type":"authenticate","token":"synthetic"}'
        assert close_code(port, auth) == 4511
    finally:
        server.terminate()
        server.join(timeout=5)
        assert not server.is_alive()
