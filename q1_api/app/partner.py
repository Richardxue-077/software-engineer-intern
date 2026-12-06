"""Partner API. Separate from the staff routes under /api.

A caller with this key can read batch progress and download an export.
It cannot import a batch, review a case, or start OCR.
"""

import hashlib
import hmac
import threading
import time

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response

from app import config, db, ocr

router = APIRouter(prefix="/external", tags=["external"])

_guard = threading.Lock()
_hits: dict[str, list[float]] = {}


def reset_limits() -> None:
    with _guard:
        _hits.clear()


def _authorized(provided: str | None) -> None:
    expected = config.partner_api_key()
    if not provided or not expected or not _same_secret(provided, expected):
        raise HTTPException(status_code=401, detail="invalid API key")
    _limit(provided)


def _same_secret(provided: str, expected: str) -> bool:
    # Hash both sides so compare_digest does not reject different lengths.
    left = hashlib.sha256(provided.encode()).digest()
    right = hashlib.sha256(expected.encode()).digest()
    return hmac.compare_digest(left, right)


def _limit(key: str) -> None:
    now = time.monotonic()
    window = config.partner_rate_window()
    allowed = config.partner_rate_limit()
    with _guard:
        recent = [stamp for stamp in _hits.get(key, []) if now - stamp < window]
        if len(recent) >= allowed:
            raise HTTPException(
                status_code=429,
                detail="rate limit exceeded",
                headers={"Retry-After": str(int(window))},
            )
        recent.append(now)
        _hits[key] = recent


@router.get("/batches/{batch_id}")
def batch_status(batch_id: str, x_api_key: str | None = Header(default=None)):
    _authorized(x_api_key)
    view = db.batch_view(batch_id)
    if view is None:
        raise HTTPException(status_code=404, detail="batch not found")
    return {
        "id": view["id"],
        "created_at": view["created_at"],
        "accepted_count": view["accepted_count"],
        "rejected_count": view["rejected_count"],
        "status_counts": view["status_counts"],
        "processing": ocr.is_running(batch_id),
        "exports": db.list_exports(batch_id),
    }


@router.get("/batches/{batch_id}/exports/{export_id}")
def download_export(
    batch_id: str,
    export_id: str,
    x_api_key: str | None = Header(default=None),
):
    _authorized(x_api_key)
    export = db.get_export(export_id)
    if export is None or export["batch_id"] != batch_id:
        raise HTTPException(status_code=404, detail="export not found")
    filename = export["filename"]
    return Response(
        content=export["csv_text"],
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
