"""SQLite storage.

Each call opens its own connection. The OCR worker and request handlers can
therefore run together without sharing one connection across threads.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from app.config import database_path

STATUSES = (
    "pending",
    "ocr_processing",
    "ocr_done",
    "ocr_failed",
    "stage1_approved",
    "stage1_rejected",
    "stage2_approved",
    "stage2_rejected",
    "exported",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    source_name TEXT NOT NULL,
    accepted_count INTEGER NOT NULL,
    rejected_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rejections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    row_number INTEGER NOT NULL,
    case_ref TEXT,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    case_ref TEXT NOT NULL,
    applicant_name TEXT NOT NULL,
    id_number TEXT NOT NULL,
    dob TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    image_ref TEXT NOT NULL,
    status TEXT NOT NULL,
    ocr_id_number TEXT,
    ocr_full_name TEXT,
    ocr_dob TEXT,
    ocr_issue_date TEXT,
    ocr_confidence REAL,
    failure_reason TEXT,
    failure_kind TEXT,
    stage1_decision TEXT,
    stage2_decision TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (batch_id, case_ref)
);

CREATE TABLE IF NOT EXISTS exports (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    csv_text TEXT NOT NULL,
    delivery_json TEXT,
    created_at TEXT NOT NULL
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def connect():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        yield conn
    finally:
        conn.close()


def init() -> None:
    with connect() as conn:
        conn.executescript(_SCHEMA)
        conn.commit()


def ping() -> None:
    with connect() as conn:
        conn.execute("SELECT 1").fetchone()


def insert_batch(batch_id: str, source_name: str, accepted: list[dict], rejected: list[dict]) -> None:
    now = utc_now()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO batches (id, created_at, source_name, accepted_count, rejected_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (batch_id, now, source_name, len(accepted), len(rejected)),
        )
        conn.executemany(
            """
            INSERT INTO rejections (batch_id, row_number, case_ref, reason)
            VALUES (?, ?, ?, ?)
            """,
            [(batch_id, item["row"], item["case_ref"], item["reason"]) for item in rejected],
        )
        conn.executemany(
            """
            INSERT INTO cases (
                id, batch_id, case_ref, applicant_name, id_number, dob, issue_date,
                image_ref, status, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            [
                (
                    item["id"],
                    batch_id,
                    item["case_ref"],
                    item["applicant_name"],
                    item["id_number"],
                    item["dob"],
                    item["issue_date"],
                    item["image_ref"],
                    now,
                )
                for item in accepted
            ],
        )
        conn.commit()


def batch_view(batch_id: str) -> dict | None:
    with connect() as conn:
        batch = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if batch is None:
            return None
        counts = {status: 0 for status in STATUSES}
        for row in conn.execute(
            "SELECT status, COUNT(*) AS n FROM cases WHERE batch_id = ? GROUP BY status",
            (batch_id,),
        ):
            counts[row["status"]] = row["n"]
        rejections = [
            {"row": row["row_number"], "case_ref": row["case_ref"], "reason": row["reason"]}
            for row in conn.execute(
                """
                SELECT row_number, case_ref, reason
                FROM rejections WHERE batch_id = ? ORDER BY row_number
                """,
                (batch_id,),
            )
        ]
    return {
        "id": batch["id"],
        "created_at": batch["created_at"],
        "source_name": batch["source_name"],
        "accepted_count": batch["accepted_count"],
        "rejected_count": batch["rejected_count"],
        "rejections": rejections,
        "status_counts": counts,
    }


def list_cases(batch_id: str, status: str | None, page: int, page_size: int) -> tuple[list[dict], int]:
    where = "WHERE batch_id = ?"
    params: list = [batch_id]
    if status is not None:
        where += " AND status = ?"
        params.append(status)
    offset = (page - 1) * page_size
    with connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) AS n FROM cases {where}", params).fetchone()["n"]
        rows = conn.execute(
            f"""
            SELECT * FROM cases {where}
            ORDER BY case_ref
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()
    return [_case_view(row) for row in rows], total


def get_case(case_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if row is None:
        return None
    return _case_view(row)


def claim_ocr_cases(batch_id: str) -> list[dict]:
    """Pick up new cases and any case left in ocr_processing by a dead worker.

    Permanent OCR failures stay put. A transient failure can be tried again.
    """
    now = utc_now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE cases
            SET status = 'ocr_processing', updated_at = ?
            WHERE batch_id = ?
              AND (
                    status = 'pending'
                 OR status = 'ocr_processing'
                 OR (status = 'ocr_failed' AND IFNULL(failure_kind, '') != 'permanent')
              )
            """,
            (now, batch_id),
        )
        rows = conn.execute(
            """
            SELECT * FROM cases
            WHERE batch_id = ? AND status = 'ocr_processing'
            ORDER BY case_ref
            """,
            (batch_id,),
        ).fetchall()
        conn.commit()
    return [_case_view(row) for row in rows]


def save_ocr_success(case_id: str, fields: dict) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE cases
            SET status = 'ocr_done',
                ocr_id_number = ?,
                ocr_full_name = ?,
                ocr_dob = ?,
                ocr_issue_date = ?,
                ocr_confidence = ?,
                failure_reason = NULL,
                failure_kind = NULL,
                updated_at = ?
            WHERE id = ? AND status = 'ocr_processing'
            """,
            (
                fields.get("id_number"),
                fields.get("full_name"),
                fields.get("dob"),
                fields.get("issue_date"),
                fields.get("confidence"),
                utc_now(),
                case_id,
            ),
        )
        conn.commit()


def save_ocr_failure(case_id: str, reason: str, kind: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE cases
            SET status = 'ocr_failed',
                failure_reason = ?,
                failure_kind = ?,
                updated_at = ?
            WHERE id = ? AND status = 'ocr_processing'
            """,
            (reason, kind, utc_now(), case_id),
        )
        conn.commit()


def create_export(batch_id: str) -> dict | None:
    """Write one CSV of the current stage2_approved cases and mark them exported."""
    import csv
    import hashlib
    import io
    from uuid import uuid4

    columns = (
        "case_ref",
        "applicant_name",
        "id_number",
        "dob",
        "issue_date",
        "image_ref",
        "ocr_id_number",
        "ocr_full_name",
        "ocr_dob",
        "ocr_issue_date",
        "ocr_confidence",
    )
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """
            SELECT * FROM cases
            WHERE batch_id = ? AND status = 'stage2_approved'
            ORDER BY case_ref
            """,
            (batch_id,),
        ).fetchall()
        if not rows:
            conn.rollback()
            return None
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: "" if row[column] is None else row[column] for column in columns})
        csv_text = buffer.getvalue()
        digest = hashlib.sha256(csv_text.encode()).hexdigest()
        export_id = uuid4().hex
        filename = f"export-{digest[:12]}.csv"
        now = utc_now()
        conn.execute(
            """
            INSERT INTO exports (id, batch_id, filename, sha256, idempotency_key, csv_text, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (export_id, batch_id, filename, digest, digest, csv_text, now),
        )
        conn.execute(
            """
            UPDATE cases
            SET status = 'exported', updated_at = ?
            WHERE batch_id = ? AND status = 'stage2_approved'
            """,
            (now, batch_id),
        )
        conn.commit()
    return {
        "id": export_id,
        "batch_id": batch_id,
        "filename": filename,
        "sha256": digest,
        "idempotency_key": digest,
        "csv_text": csv_text,
        "exported_count": len(rows),
    }


def undelivered_exports(batch_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM exports
            WHERE batch_id = ? AND delivery_json IS NULL
            ORDER BY created_at
            """,
            (batch_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_exports(batch_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, filename, sha256, created_at
            FROM exports WHERE batch_id = ? ORDER BY created_at
            """,
            (batch_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_export(export_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
    return dict(row) if row else None


def save_receipt(export_id: str, receipt: dict) -> None:
    import json

    with connect() as conn:
        conn.execute(
            "UPDATE exports SET delivery_json = ? WHERE id = ?",
            (json.dumps(receipt), export_id),
        )
        conn.commit()


def apply_review(case_id: str, stage: int, decision: str, new_status: str) -> bool:
    """Save a decision only if the case is still in the status the rule expected."""
    column = "stage1_decision" if stage == 1 else "stage2_decision"
    expected = "ocr_done" if stage == 1 else "stage1_approved"
    with connect() as conn:
        updated = conn.execute(
            f"""
            UPDATE cases
            SET status = ?, {column} = ?, updated_at = ?
            WHERE id = ? AND status = ?
            """,
            (new_status, decision, utc_now(), case_id, expected),
        )
        conn.commit()
        return updated.rowcount == 1


def _case_view(row: sqlite3.Row) -> dict:
    ocr = None
    if row["ocr_id_number"] is not None:
        ocr = {
            "id_number": row["ocr_id_number"],
            "full_name": row["ocr_full_name"],
            "dob": row["ocr_dob"],
            "issue_date": row["ocr_issue_date"],
            "confidence": row["ocr_confidence"],
        }
    return {
        "id": row["id"],
        "batch_id": row["batch_id"],
        "case_ref": row["case_ref"],
        "applicant_name": row["applicant_name"],
        "id_number": row["id_number"],
        "dob": row["dob"],
        "issue_date": row["issue_date"],
        "image_ref": row["image_ref"],
        "status": row["status"],
        "failure_reason": row["failure_reason"],
        "failure_kind": row["failure_kind"],
        "ocr": ocr,
        "stage1_decision": row["stage1_decision"],
        "stage2_decision": row["stage2_decision"],
        "updated_at": row["updated_at"],
    }
