from tests.helpers import set_status, upload

VALID = (
    "case_ref,applicant_name,id_number,dob,issue_date,image_ref\n"
    "APPL-1,Ada Lovelace,TEST-ID-1,1990-01-01,2020-01-01,id_scan_1.jpg\n"
    "APPL-2,Grace Hopper,TEST-ID-2,1991-02-02,2021-02-02,id_badscan_2.jpg\n"
)


def _import_two(client):
    response = upload(client, VALID)
    assert response.status_code == 201, response.text
    batch_id = response.json()["id"]
    cases = client.get(f"/api/batches/{batch_id}/cases", params={"page_size": 20}).json()["cases"]
    by_ref = {case["case_ref"]: case for case in cases}
    return by_ref["APPL-1"], by_ref["APPL-2"]


def test_successful_review_lifecycle(client):
    first, _second = _import_two(client)
    set_status(first["id"], "ocr_done")

    stage1 = client.post(f"/api/cases/{first['id']}/review", json={"stage": 1, "decision": "approve"})
    assert stage1.status_code == 200, stage1.text
    assert stage1.json()["status"] == "stage1_approved"
    assert stage1.json()["stage1_decision"] == "approve"

    stage2 = client.post(f"/api/cases/{first['id']}/review", json={"stage": 2, "decision": "approve"})
    assert stage2.status_code == 200, stage2.text
    assert stage2.json()["status"] == "stage2_approved"
    assert stage2.json()["stage2_decision"] == "approve"


def test_stage_two_before_stage_one_is_409(client):
    first, _second = _import_two(client)
    set_status(first["id"], "ocr_done")
    response = client.post(f"/api/cases/{first['id']}/review", json={"stage": 2, "decision": "approve"})
    assert response.status_code == 409
    assert "stage 1" in response.json()["detail"]


def test_review_of_ocr_failure_is_409(client):
    _first, second = _import_two(client)
    set_status(second["id"], "ocr_failed")
    response = client.post(f"/api/cases/{second['id']}/review", json={"stage": 1, "decision": "approve"})
    assert response.status_code == 409
    assert "OCR failed" in response.json()["detail"]


def test_repeating_stage_one_is_409(client):
    first, _second = _import_two(client)
    set_status(first["id"], "ocr_done")
    ok = client.post(f"/api/cases/{first['id']}/review", json={"stage": 1, "decision": "approve"})
    assert ok.status_code == 200
    again = client.post(f"/api/cases/{first['id']}/review", json={"stage": 1, "decision": "reject"})
    assert again.status_code == 409
    assert "already been decided" in again.json()["detail"]


def test_rejection_is_terminal(client):
    first, _second = _import_two(client)
    set_status(first["id"], "ocr_done")
    rejected = client.post(f"/api/cases/{first['id']}/review", json={"stage": 1, "decision": "reject"})
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "stage1_rejected"
    later = client.post(f"/api/cases/{first['id']}/review", json={"stage": 2, "decision": "approve"})
    assert later.status_code == 409
    assert "terminal" in later.json()["detail"]


def test_review_before_ocr_is_409(client):
    first, _second = _import_two(client)
    response = client.post(f"/api/cases/{first['id']}/review", json={"stage": 1, "decision": "approve"})
    assert response.status_code == 409
    assert "OCR has not completed" in response.json()["detail"]
