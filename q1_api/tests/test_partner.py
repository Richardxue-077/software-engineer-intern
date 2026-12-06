from tests.helpers import set_status, upload

KEY = "partner-secret"
HEADERS = {"X-API-Key": KEY}
ONE = (
    "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
    "APPL-1,Ada Lovelace,TEST-ID-1,1990-01-01,2020-01-01,id_scan_1.jpg\n"
)


def _use_key(monkeypatch, limit="30"):
    monkeypatch.setenv("PARTNER_API_KEY", KEY)
    monkeypatch.setenv("PARTNER_RATE_LIMIT", limit)
    from app import partner

    partner.reset_limits()


def test_partner_key_and_status_shape(client, monkeypatch):
    _use_key(monkeypatch)
    batch_id = upload(client, ONE).json()["id"]

    assert client.get(f"/external/batches/{batch_id}").status_code == 401
    assert client.get(f"/external/batches/{batch_id}", headers={"X-API-Key": "wrong"}).status_code == 401

    status = client.get(f"/external/batches/{batch_id}", headers=HEADERS)
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["accepted_count"] == 1
    assert body["status_counts"]["pending"] == 1
    assert body["exports"] == []
    assert "rejections" not in body
    assert "Ada Lovelace" not in status.text
    assert "TEST-ID-1" not in status.text

    blocked = client.post(f"/external/batches/{batch_id}/process", headers=HEADERS)
    assert blocked.status_code == 404


def test_partner_rate_limit(client, monkeypatch):
    _use_key(monkeypatch, limit="2")
    batch_id = upload(client, ONE).json()["id"]
    assert client.get(f"/external/batches/{batch_id}", headers=HEADERS).status_code == 200
    assert client.get(f"/external/batches/{batch_id}", headers=HEADERS).status_code == 200
    blocked = client.get(f"/external/batches/{batch_id}", headers=HEADERS)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "60"


def test_partner_can_download_its_export(client, monkeypatch):
    _use_key(monkeypatch)
    created = upload(client, ONE)
    batch_id = created.json()["id"]
    case_id = client.get(f"/api/batches/{batch_id}/cases").json()["cases"][0]["id"]
    set_status(case_id, "ocr_done")
    assert client.post(f"/api/cases/{case_id}/review", json={"stage": 1, "decision": "approve"}).status_code == 200
    assert client.post(f"/api/cases/{case_id}/review", json={"stage": 2, "decision": "approve"}).status_code == 200
    exported = client.post(f"/api/batches/{batch_id}/export")
    assert exported.status_code == 200, exported.text
    export_id = exported.json()["export_id"]

    status = client.get(f"/external/batches/{batch_id}", headers=HEADERS)
    assert status.json()["exports"][0]["id"] == export_id
    assert "Ada Lovelace" not in status.text

    downloaded = client.get(f"/external/batches/{batch_id}/exports/{export_id}", headers=HEADERS)
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"].startswith("text/csv")
    assert "APPL-1" in downloaded.text
    assert "Ada Lovelace" in downloaded.text

    other_batch = client.get(f"/external/batches/someone-else/exports/{export_id}", headers=HEADERS)
    assert other_batch.status_code == 404
