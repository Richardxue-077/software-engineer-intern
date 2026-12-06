"""In-process stand-ins for the OCR and account-opening mocks.

The real mocks inject random failures. These are deterministic so the suite
does not depend on a seed or a long hang.
"""

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakePlatform:
    def __init__(self):
        self.ocr_delay = 0.0
        self.ocr_calls: list[str] = []
        self.deliveries: list[dict] = []
        self._keys: dict[str, dict] = {}
        self._key_attempts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        assert self._httpd is not None
        return self._httpd.server_address[1]

    def start(self) -> None:
        platform = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                if self.path == "/ocr/parse":
                    self._ocr(raw)
                    return
                if self.path == "/ingest":
                    self._ingest(raw)
                    return
                self._send(404, {"error": "not found"})

            def _ocr(self, raw: bytes):
                if platform.ocr_delay:
                    time.sleep(platform.ocr_delay)
                try:
                    body = json.loads(raw)
                    image = str(body["image_ref"])
                except Exception:
                    self._send(400, {"error": "need JSON body {case_id, image_ref}"})
                    return
                with platform._lock:
                    platform.ocr_calls.append(image)
                    seen = platform.ocr_calls.count(image)
                if "badscan" in image.lower():
                    self._send(
                        422,
                        {"error": f"cannot read identity-card fields from '{image}' (scan quality)"},
                    )
                    return
                if seen == 1:
                    self._send(500, {"error": "internal OCR engine error (transient)"})
                    return
                self._send(
                    200,
                    {
                        "id_number": "TEST-ID-100001",
                        "full_name": f"Parsed {image}",
                        "dob": "1990-01-01",
                        "issue_date": "2020-01-01",
                        "confidence": 0.95,
                    },
                )

            def _ingest(self, raw: bytes):
                key = self.headers.get("Idempotency-Key")
                if not key:
                    self._send(400, {"error": "missing Idempotency-Key header"})
                    return
                with platform._lock:
                    existing = platform._keys.get(key)
                    if existing is not None:
                        existing["attempts"] += 1
                        self._send(200, {**existing, "deduplicated": True})
                        return
                    platform._key_attempts[key] = platform._key_attempts.get(key, 0) + 1
                    if platform._key_attempts[key] == 1:
                        self._send(500, {"error": "ingestion temporarily unavailable"})
                        return
                    record = {
                        "delivery_id": f"DLV-{len(platform.deliveries) + 1:04d}",
                        "idempotency_key": key,
                        "file_name": self.headers.get("X-File-Name", "unnamed"),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "ingested_at": int(time.time()),
                        "attempts": 1,
                    }
                    platform._keys[key] = record
                    platform.deliveries.append(record)
                self._send(200, record)

            def _send(self, code: int, payload: dict):
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
