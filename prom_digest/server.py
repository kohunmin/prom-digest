from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .config import load_config
from .formatter import format_snapshot
from .snapshot import collect_snapshot


def serve(config_path: str, host: str, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/v1/snapshot":
                self._send_json(404, {"error": "not found"})
                return
            try:
                body = self.rfile.read(int(self.headers.get("content-length", "0") or 0))
                request = json.loads(body.decode("utf-8") or "{}")
                config = load_config(
                    config_path,
                    {
                        "service": request.get("service"),
                        "env": request.get("env"),
                        "window": request.get("window"),
                        "step": request.get("step"),
                        "profile": request.get("profile"),
                        "compression": request.get("compression"),
                        "token_budget": request.get("token_budget"),
                    },
                )
                snapshot = collect_snapshot(config)
                response_format = str(request.get("format") or "json").lower()
                if response_format in {"yaml", "prompt"}:
                    payload: dict[str, Any] = {
                        "status": snapshot["llm_metric_snapshot"]["executive_summary"]["status"],
                        "snapshot": format_snapshot(snapshot, response_format),
                    }
                else:
                    payload = {
                        "status": snapshot["llm_metric_snapshot"]["executive_summary"]["status"],
                        "snapshot": snapshot["llm_metric_snapshot"],
                    }
                self._send_json(200, payload)
            except Exception as exc:  # pragma: no cover - server integration path
                self._send_json(500, {"error": str(exc)})

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"prom-digest serving on http://{host}:{port}")
    httpd.serve_forever()
