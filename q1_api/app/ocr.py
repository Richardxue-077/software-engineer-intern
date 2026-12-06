"""Background OCR.

`POST /process` returns as soon as the worker is started. A case moves to
`ocr_processing` before the call, so a crash leaves a visible, retryable state
instead of a case stuck forever with no status.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from app import config, db

logger = logging.getLogger("app.ocr")

_guard = threading.Lock()
_workers: dict[str, threading.Thread] = {}


def is_running(batch_id: str) -> bool:
    with _guard:
        thread = _workers.get(batch_id)
        return thread is not None and thread.is_alive()


def start(batch_id: str) -> None:
    with _guard:
        current = _workers.get(batch_id)
        if current is not None and current.is_alive():
            return
        thread = threading.Thread(target=_run, args=(batch_id,), name=f"ocr-{batch_id[:8]}", daemon=True)
        _workers[batch_id] = thread
        thread.start()


def join_all(timeout: float = 5) -> None:
    with _guard:
        threads = list(_workers.values())
    for thread in threads:
        thread.join(timeout)


def _run(batch_id: str) -> None:
    try:
        cases = db.claim_ocr_cases(batch_id)
        if not cases:
            return
        workers = min(4, len(cases))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_one, cases))
    finally:
        with _guard:
            if _workers.get(batch_id) is threading.current_thread():
                _workers.pop(batch_id, None)


def _one(case: dict) -> None:
    try:
        kind, fields, reason = parse_image(case["id"], case["image_ref"])
    except Exception as exc:
        logger.exception("ocr worker failed case_ref=%s", case["case_ref"])
        db.save_ocr_failure(case["id"], f"OCR worker failed: {exc}", "transient")
        return
    if kind == "ok":
        db.save_ocr_success(case["id"], fields or {})
        logger.info("ocr case_ref=%s image=%s result=ocr_done", case["case_ref"], case["image_ref"])
        return
    db.save_ocr_failure(case["id"], reason or "OCR failed", kind)
    logger.info(
        "ocr case_ref=%s image=%s result=ocr_failed kind=%s reason=%s",
        case["case_ref"],
        case["image_ref"],
        kind,
        reason,
    )


def parse_image(case_id: str, image_ref: str) -> tuple[str, dict | None, str | None]:
    """Return ('ok', fields, None), or ('permanent'|'transient', None, reason)."""
    timeout = config.ocr_timeout()
    attempts = config.ocr_max_attempts()
    backoff = config.ocr_backoff()
    last_reason = "OCR produced no result"
    for attempt in range(1, attempts + 1):
        try:
            response = httpx.post(
                config.ocr_url(),
                json={"case_id": case_id, "image_ref": image_ref},
                timeout=timeout,
                trust_env=False,
            )
        except httpx.TimeoutException:
            last_reason = f"OCR timed out after {timeout:.1f}s (attempt {attempt} of {attempts})"
            logger.info("ocr timeout case_id=%s attempt=%s", case_id, attempt)
        except httpx.HTTPError as exc:
            last_reason = f"OCR request failed: {exc} (attempt {attempt} of {attempts})"
        else:
            if response.status_code == 200:
                return "ok", response.json(), None
            reason = _error_text(response)
            if response.status_code in (400, 422):
                return "permanent", None, reason
            last_reason = f"OCR HTTP {response.status_code}: {reason} (attempt {attempt} of {attempts})"
        if attempt < attempts:
            time.sleep(backoff * (2 ** (attempt - 1)))
    return "transient", None, f"retries exhausted: {last_reason}"


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text.strip() or "empty response"
    if isinstance(body, dict) and body.get("error"):
        return str(body["error"])
    return response.text.strip() or f"HTTP {response.status_code}"
