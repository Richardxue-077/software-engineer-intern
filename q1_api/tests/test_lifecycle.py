import time

from tests.helpers import upload

ONE = (
    "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
    "APPL-1,Ada Lovelace,TEST-ID-1,1990-01-01,2020-01-01,id_scan_1.jpg\n"
    "APPL-2,Grace Hopper,TEST-ID-2,1991-02-02,2021-02-02,id_badscan_2.jpg\n"
)


def _wait(client, batch_id: str, timeout: float = 10):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/batches/{batch_id}").json()
        counts = last["status_counts"]
        if counts["pending"] == 0 and counts["ocr_processing"] == 0 and not last["processing"]:
            return last
        time.sleep(0.02)
    raise AssertionError(last)


def _approve_both(client, case_id: str):
    first = client.post(f"/api/cases/{case_id}/review", json={"stage": 1, "decision": "approve"})
    assert first.status_code == 200, first.text
    second = client.post(f"/api/cases/{case_id}/review", json={"stage": 2, "decision": "approve"})
    assert second.status_code == 200, second.text


def test_process_returns_before_ocr_finishes(client):
    created = upload(client, ONE)
    batch_id = created.json()["id"]
    client.platform.ocr_delay = 0.8
    started = time.perf_counter()
    response = client.post(f"/api/batches/{batch_id}/process")
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    assert elapsed < 0.5
    assert response.json()["processing"] is True
    client.platform.ocr_delay = 0
    body = _wait(client, batch_id)
    assert body["status_counts"]["ocr_done"] == 1
    assert body["status_counts"]["ocr_failed"] == 1


def test_full_lifecycle_and_second_export_is_empty(client):
    created = upload(client, ONE)
    batch_id = created.json()["id"]
    assert client.post(f"/api/batches/{batch_id}/process").status_code == 200
    _wait(client, batch_id)

    cases = client.get(f"/api/batches/{batch_id}/cases", params={"page_size": 20}).json()["cases"]
    by_ref = {case["case_ref"]: case for case in cases}
    assert by_ref["APPL-1"]["status"] == "ocr_done"
    assert by_ref["APPL-1"]["ocr"]["full_name"] == "Parsed id_scan_1.jpg"
    assert by_ref["APPL-2"]["status"] == "ocr_failed"
    assert "scan quality" in by_ref["APPL-2"]["failure_reason"]
    assert by_ref["APPL-2"]["failure_kind"] == "permanent"
    assert client.platform.ocr_calls.count("id_badscan_2.jpg") == 1
    assert client.platform.ocr_calls.count("id_scan_1.jpg") >= 2

    failed = client.post(
        f"/api/cases/{by_ref['APPL-2']['id']}/review",
        json={"stage": 1, "decision": "approve"},
    )
    assert failed.status_code == 409

    _approve_both(client, by_ref["APPL-1"]["id"])
    exported = client.post(f"/api/batches/{batch_id}/export")
    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["exported_count"] == 1
    assert body["idempotency_key"] == body["sha256"]
    assert body["delivery"]["delivery_id"] == "DLV-0001"
    assert "deduplicated" not in body["delivery"]
    assert len(client.platform.deliveries) == 1

    again = client.post(f"/api/batches/{batch_id}/export")
    assert again.status_code == 200
    assert again.json()["exported_count"] == 0
    assert len(client.platform.deliveries) == 1

    done = client.get(f"/api/batches/{batch_id}/cases", params={"status": "exported"}).json()
    assert done["total"] == 1
    assert "APPL-1" in done["cases"][0]["case_ref"]


def test_interrupted_ocr_can_be_processed_again(client):
    text = (
        "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
        "APPL-9,Lin,TEST-ID-9,1992-03-03,2022-03-03,id_scan_9.jpg\n"
    )
    first = upload(client, text).json()
    second = upload(client, text).json()

    assert client.post(f"/api/batches/{first['id']}/process").status_code == 200
    clean = _wait(client, first["id"])
    assert clean["status_counts"]["ocr_done"] == 1
    clean_case = client.get(f"/api/batches/{first['id']}/cases").json()["cases"][0]

    from app import db

    stuck = client.get(f"/api/batches/{second['id']}/cases").json()["cases"][0]
    with db.connect() as conn:
        conn.execute(
            "UPDATE cases SET status = 'ocr_processing' WHERE id = ?",
            (stuck["id"],),
        )
        conn.commit()

    assert client.post(f"/api/batches/{second['id']}/process").status_code == 200
    recovered = _wait(client, second["id"])
    assert recovered["status_counts"]["ocr_done"] == 1
    recovered_case = client.get(f"/api/batches/{second['id']}/cases").json()["cases"][0]
    assert recovered_case["ocr"] == clean_case["ocr"]
    assert recovered_case["status"] == clean_case["status"]


def test_two_exports_use_different_keys(client):
    text = (
        "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
        "APPL-A,Ann,TEST-ID-A,1990-01-01,2020-01-01,id_a.jpg\n"
        "APPL-B,Ben,TEST-ID-B,1990-01-01,2020-01-01,id_b.jpg\n"
    )
    batch_id = upload(client, text).json()["id"]
    client.post(f"/api/batches/{batch_id}/process")
    _wait(client, batch_id)
    cases = client.get(f"/api/batches/{batch_id}/cases", params={"page_size": 10}).json()["cases"]
    _approve_both(client, cases[0]["id"])
    first = client.post(f"/api/batches/{batch_id}/export").json()
    _approve_both(client, cases[1]["id"])
    second = client.post(f"/api/batches/{batch_id}/export").json()
    assert first["exported_count"] == 1
    assert second["exported_count"] == 1
    assert first["idempotency_key"] != second["idempotency_key"]
    assert len(client.platform.deliveries) == 2
