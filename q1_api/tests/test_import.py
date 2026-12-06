from pathlib import Path

from tests.helpers import SAMPLE, upload


def test_sample_csv_rejects_bad_rows_and_keeps_the_rest(client):
    response = client.post("/api/batches", data={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["accepted_count"] == 43
    assert body["rejected_count"] == 7
    assert body["status_counts"]["pending"] == 43

    reasons = {item["case_ref"]: item for item in body["rejections"]}
    assert "invalid dob '1975-13-12'" in reasons["APPL-2026-0005"]["reason"]
    assert reasons["APPL-2026-0005"]["row"] == 6
    assert reasons["APPL-2026-0012"]["reason"] == "missing applicant_name"
    assert reasons["APPL-2026-0012"]["row"] == 13
    assert "first accepted on row 8" in reasons["APPL-2026-0007"]["reason"]
    assert "invalid dob '32/01/1980'" in reasons["APPL-2026-0018"]["reason"]
    assert "invalid dob 'unknown'" in reasons["APPL-2026-0027"]["reason"]
    assert reasons["APPL-2026-0040"]["reason"] == "missing applicant_name"
    assert "first accepted on row 32" in reasons["APPL-2026-0031"]["reason"]

    listed = client.get(f"/api/batches/{body['id']}")
    assert listed.status_code == 200
    assert listed.json()["rejected_count"] == 7


def test_invalid_row_is_a_rejection_not_a_server_error(client):
    text = (
        "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
        "APPL-1,Ada,TEST-ID-1,1990-01-01,2020-01-01,id_scan_1.jpg\n"
        "APPL-2,Bea,TEST-ID-2,1990-13-01,2020-01-01,id_scan_2.jpg\n"
        "APPL-1,Ada Again,TEST-ID-1,1991-01-01,2021-01-01,id_scan_1b.jpg\n"
        ",No Ref,TEST-ID-3,1992-01-01,2021-01-01,id_scan_3.jpg\n"
    )
    response = upload(client, text)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["accepted_count"] == 1
    assert body["rejected_count"] == 3
    assert [item["row"] for item in body["rejections"]] == [3, 4, 5]


def test_oversized_field_returns_400(client):
    text = (
        "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
        "APPL-BIG,Ada,TEST-ID-1,1990-01-01,2020-01-01," + ("x" * 200000) + "\n"
    )
    response = upload(client, text)
    assert response.status_code == 400
    assert "could not be parsed" in response.json()["detail"]


def test_missing_columns_return_400(client):
    response = upload(client, "case_ref,applicant_name\nA,B\n")
    assert response.status_code == 400
    assert "missing columns" in response.json()["detail"]


def test_batch_cases_filter_and_paginate(client):
    text = "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n" + "\n".join(
        f"APPL-{i:04d},Name {i},TEST-ID-{i},1990-01-01,2020-01-01,id_{i}.jpg" for i in range(1, 6)
    )
    created = upload(client, text)
    assert created.status_code == 201
    batch_id = created.json()["id"]

    page = client.get(f"/api/batches/{batch_id}/cases", params={"page": 1, "page_size": 2})
    assert page.status_code == 200
    payload = page.json()
    assert payload["total"] == 5
    assert len(payload["cases"]) == 2
    assert payload["cases"][0]["case_ref"] == "APPL-0001"

    pending = client.get(f"/api/batches/{batch_id}/cases", params={"status": "pending", "page_size": 100})
    assert pending.json()["total"] == 5

    missing = client.get("/api/batches/does-not-exist")
    assert missing.status_code == 404
