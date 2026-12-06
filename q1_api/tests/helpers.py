from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "account_applications.csv"


def upload(client: TestClient, text: str, name: str = "apps.csv"):
    return client.post(
        "/api/batches",
        files={"file": (name, text.encode(), "text/csv")},
    )


def set_status(case_id: str, status: str) -> None:
    """Stand in for OCR until the processing endpoint exists."""
    from app import db

    with db.connect() as conn:
        conn.execute(
            "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
            (status, db.utc_now(), case_id),
        )
        conn.commit()
