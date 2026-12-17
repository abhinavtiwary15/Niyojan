"""Local HTTP server adapter invoking the exact Lambda HTTP API v2 handler."""

from __future__ import annotations

import argparse
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from handler import create_handler
from repository import InMemoryRepository


def build_http_api_v2_event(
    method: str,
    full_path: str,
    headers: dict[str, str],
    body: str,
) -> dict[str, Any]:
    """Translate an HTTP request into an AWS API Gateway HTTP API v2 payload."""
    parsed = urlsplit(full_path)
    qs_multi = parse_qs(parsed.query, keep_blank_values=True)
    query_params = {k: v[-1] for k, v in qs_multi.items()}

    return {
        "version": "2.0",
        "routeKey": f"{method} {parsed.path}",
        "rawPath": parsed.path,
        "rawQueryString": parsed.query,
        "headers": headers,
        "queryStringParameters": query_params if query_params else None,
        "requestContext": {
            "stage": "$default",
            "http": {
                "method": method,
                "path": parsed.path,
            },
        },
        "body": body,
        "isBase64Encoded": False,
    }


def make_local_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    handler_fn: Callable[[dict[str, Any], Any], dict[str, Any]] | None = None,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer backed by the exact Lambda handler."""
    active_handler = handler_fn or create_handler(
        repo=InMemoryRepository(),
        allowed_origin=os.environ.get("ALLOWED_ORIGIN", "*"),
    )

    class _LambdaRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _dispatch(self, method: str) -> None:
            content_length = int(self.headers.get("Content-Length", "0") or "0")
            raw_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_str = raw_bytes.decode("utf-8", errors="replace")
            headers = {k: v for k, v in self.headers.items()}
            event = build_http_api_v2_event(method, self.path, headers, body_str)
            resp = active_handler(event, None)

            status = int(resp.get("statusCode", 500))
            resp_body = (resp.get("body") or "").encode("utf-8")
            self.send_response(status)
            for hk, hv in (resp.get("headers") or {}).items():
                self.send_header(hk, hv)
            self.send_header("Content-Length", str(len(resp_body)))
            self.end_headers()
            if resp_body:
                self.wfile.write(resp_body)

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._dispatch("PUT")

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._dispatch("OPTIONS")

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Suppress default BaseHTTPRequestHandler stderr logging (handler logs JSON)
            return

    return ThreadingHTTPServer((host, port), _LambdaRequestHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Niyojan local HTTP API v2 server")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    server = make_local_server(host=args.host, port=args.port)
    print(f"Niyojan local backend listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
        sys.exit(0)


if __name__ == "__main__":
    main()
