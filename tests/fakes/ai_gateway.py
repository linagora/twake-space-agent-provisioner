"""A fake AI gateway: the system boundary the pods' model calls cross.

It stands for a LiteLLM gateway, which counts a call for the end user named in
the `x-litellm-customer-id` header, and for the service its key belongs to. It
answers an OpenAI-compatible chat completion and records every request as it
arrived, so a test can check what the gateway would see: the key and the user.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: The header LiteLLM reads the end user from.
USER_HEADER = "x-litellm-customer-id"


@dataclass
class ModelRequest:
    """One request the fake received.

    Header names are lowercased, since HTTP header names are case-insensitive.
    """

    headers: dict[str, str]

    @property
    def key(self) -> str | None:
        """The bearer key the caller presented, if any."""
        authorization = self.headers.get("authorization", "")
        return authorization.removeprefix("Bearer ") if authorization else None

    @property
    def user(self) -> str | None:
        """The end user the call is counted for, as the caller named it."""
        return self.headers.get(USER_HEADER)


class FakeAiGateway:
    """An in-process OpenAI-compatible endpoint that records what it is asked."""

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []
        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- lifecycle ---------------------------------------------------------

    @property
    def url(self) -> str:
        assert self._httpd is not None, "the fake gateway is not running"
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> FakeAiGateway:
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self))
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> FakeAiGateway:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()

    def record(self, request: ModelRequest) -> None:
        with self._lock:
            self.requests.append(request)


def _make_handler(gateway: FakeAiGateway) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args: object) -> None:  # keep the test output clean
            return

        def do_POST(self) -> None:
            # The body is read so the connection stays usable; no test needs it.
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            gateway.record(
                ModelRequest(headers={name.lower(): value for name, value in self.headers.items()})
            )
            payload = json.dumps(
                {
                    "id": "chatcmpl-test",
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "ok"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return Handler
