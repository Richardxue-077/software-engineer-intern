"""Securities account identity verification: API entry point.

Keep the ASGI entry point importable as `app.main:app` from q1_api/.
"""

import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import db, delivery, ocr, partner
from app.state import InvalidTransition, next_status
from app.validation import CsvFormatError, parse_csv


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    db.init()
    yield


app = FastAPI(title="Securities Account Identity Verification", lifespan=lifespan)
app.include_router(partner.router)


class ReviewIn(BaseModel):
    stage: int
    decision: str


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/ready")
def ready():
    try:
        db.ping()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return {"status": "ready"}


@app.post("/api/batches", status_code=201)
async def create_batch(
    file: UploadFile | None = File(default=None),
    path: str | None = Form(default=None),
):
    """Import a CSV. Staff upload the file; `path` is for a file already on this machine."""
    source_name, text = await _read_csv(file, path)
    try:
        accepted, rejected = parse_csv(text)
    except CsvFormatError as exc:
        raise HTTPException(status_code=400, detail=exc.reason) from exc

    batch_id = uuid4().hex
    rows = [{**row, "id": uuid4().hex} for row in accepted]
    db.insert_batch(batch_id, source_name, rows, rejected)
    return _view(batch_id)


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str):
    view = _view(batch_id)
    if view is None:
        raise HTTPException(status_code=404, detail="batch not found")
    return view


@app.post("/api/batches/{batch_id}/process")
def process_batch(batch_id: str):
    if db.batch_view(batch_id) is None:
        raise HTTPException(status_code=404, detail="batch not found")
    ocr.start(batch_id)
    return _view(batch_id)


@app.post("/api/batches/{batch_id}/export")
def export_batch(batch_id: str):
    if db.batch_view(batch_id) is None:
        raise HTTPException(status_code=404, detail="batch not found")
    return delivery.export_batch(batch_id)


@app.get("/api/batches/{batch_id}/cases")
def get_cases(
    batch_id: str,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
):
    if db.batch_view(batch_id) is None:
        raise HTTPException(status_code=404, detail="batch not found")
    if page < 1 or page_size < 1 or page_size > 100:
        raise HTTPException(
            status_code=400,
            detail="page must be >= 1 and page_size must be between 1 and 100",
        )
    if status is not None and status not in db.STATUSES:
        raise HTTPException(status_code=400, detail=f"unknown status '{status}'")
    cases, total = db.list_cases(batch_id, status, page, page_size)
    return {
        "batch_id": batch_id,
        "status": status,
        "page": page,
        "page_size": page_size,
        "total": total,
        "cases": cases,
    }


@app.post("/api/cases/{case_id}/review")
def review_case(case_id: str, body: ReviewIn):
    case = db.get_case(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    try:
        new_status = next_status(case["status"], body.stage, body.decision)
    except InvalidTransition as exc:
        raise HTTPException(status_code=409, detail=exc.reason) from exc
    saved = db.apply_review(case_id, body.stage, body.decision, new_status)
    if not saved:
        raise HTTPException(status_code=409, detail="the case changed before this decision was saved")
    return db.get_case(case_id)


def _view(batch_id: str) -> dict | None:
    view = db.batch_view(batch_id)
    if view is None:
        return None
    view["processing"] = ocr.is_running(batch_id)
    return view


async def _read_csv(file: UploadFile | None, path: str | None) -> tuple[str, str]:
    raw = b""
    if file is not None:
        raw = await file.read()
    if file is not None and (file.filename or raw):
        try:
            return file.filename or "upload.csv", raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="CSV must be UTF-8") from exc
    cleaned = (path or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=400,
            detail="provide a multipart CSV in 'file', or a server path in 'path'",
        )
    from pathlib import Path

    csv_path = Path(cleaned)
    if not csv_path.is_file():
        raise HTTPException(status_code=400, detail=f"CSV path not found: {cleaned}")
    try:
        return csv_path.name, csv_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"cannot read CSV path: {exc}") from exc
