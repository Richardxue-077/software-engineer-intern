# Implementation reflection

## 1. Design decisions

| Decision | Rationale |
|---|---|
| Database | SQLite. `python -m pytest q1_api/` has to pass on a clean checkout with no database server. The file is set with `DATABASE_PATH` (default `q1_api/var/app.db`, `/data/app.db` in Compose) and the volume keeps it across restarts. WAL mode lets `backup.sh` copy a consistent snapshot while the API is writing. The workload is one batch of about 50 rows, so a document database would not change the design. |
| Background OCR processing | `POST /api/batches/{id}/process` starts one daemon thread for that batch and returns the current counts. The thread claims every `pending` case, anything left in `ocr_processing`, and any `ocr_failed` case whose `failure_kind` is not `permanent`, then parses with up to four workers. A case is set to `ocr_processing` before the HTTP call. If the process dies, those rows stay `ocr_processing` and the next `POST /process` claims them. A second call does nothing while the thread is still alive. |
| Review state machine | `app/state.py` owns the only transition table. `pending` and `ocr_processing` are not reviewable. Stage 1 requires `ocr_done`. Stage 2 requires `stage1_approved`. A rejection is terminal. The `UPDATE` also checks the current status, so two overlapping decisions cannot both succeed. |
| Delivery idempotency key | SHA-256 of the CSV bytes, stored on the export row. A retry sends those same bytes and the same key, so the account-opening service returns the original receipt (`deduplicated: true`) instead of opening the accounts again. Another export has different rows, a different hash, and a different key. The filename is `export-<first 12 hex chars>.csv` and is only a label. |

## 2. Mock observations and retry configuration

Measured with the default seed (`OCR_SEED=42`), default rates (`OCR_FAIL_RATE=0.20`, `OCR_HANG_RATE=0.10`, `OCR_HANG_SECONDS=600`), and 120 sequential `POST /ocr/parse` calls. The client timeout was 2 seconds. Outcomes were counted from `GET /debug/requests`, which the mock writes before it sleeps.

| Item | Measurement or decision |
|---|---|
| Observed OCR failure rates | 120 attempts: `ok` 77 (64.2%), `error_500` 23 (19.2%), `hang` 20 (16.7%). The client saw 77× HTTP 200, 23× HTTP 500, and 20 timeouts. Configured rates are 20% and 10%; the hang count is higher than 10% on this sample of 120. Successful calls took 0.012s minimum, 0.031s median, 0.059s maximum. |
| OCR timeout | 2 seconds. A normal parse finished in well under 0.1s. A hang sleeps for 600s, so 2s classifies that attempt as unknown and frees the worker. It will not expire a successful parse. |
| Retry limit | 8 attempts. The wait between attempts starts at 0.2s and doubles. About 36% of attempts were transient (500 or hang). The chance all 8 are transient is roughly 0.36^8 ≈ 0.0003, so a readable image almost always reaches `ocr_done` in one run. HTTP 422 is not retried. |
| Exhausted retries | Status `ocr_failed`, `failure_kind` `transient`, `failure_reason` starting with `retries exhausted`. Staff list them with `GET /api/batches/{id}/cases?status=ocr_failed`. The next action is `POST /api/batches/{id}/process`. A reason containing `scan quality` is `permanent` and is left alone; the image has to be replaced. On the sample file this was 5 of 43 accepted rows (`id_badscan_*.jpg`). A clean run finished at `ocr_done` 38, `ocr_failed` 5. |

Account-opening delivery uses a 5s timeout, 6 attempts, and a 0.3s backoff that doubles. The mock delays a lost receipt for 120s after it has already stored the file, so the short timeout is what makes the retry happen.

## 3. Verification evidence

Commands below were run on the host against `mock_ocr/server.py`, `mock_onboarding/server.py`, and `uvicorn app.main:app`. Docker is not installed on this machine, so `docker compose up` was not part of this run. See section 5.

### OCR recovery

The API was stopped while a batch was in progress:

```text
killed_at {"ocr_processing": 42, "ocr_done": 1, "ocr_failed": 0, "pending": 0}
after_restart {"ocr_processing": 42, "ocr_done": 1, "ocr_failed": 0, "pending": 0}
final {"ocr_done": 38, "ocr_failed": 5, "ocr_processing": 0, "pending": 0}
```

After the second `POST /process`, every `badscan` image was `ocr_failed` and every other accepted image was `ocr_done`. That is the same split as a clean run of `data/account_applications.csv` (38 and 5).

`GET /debug/requests` on that run (68 attempts): `ok` 39, `error_500` 14, `hang` 10, `unreadable` 5. The extra `ok` is one case whose first successful response was in flight when the process was killed, so it was parsed again. The stored fields still come from the image hash, which the mock keeps stable. Excerpt:

```text
{"seq": 3, "case_id": "ea9dfefff8ed44289a5753b524af9432", "image_ref": "id_scan_0001.jpg", "outcome": "hang"}
{"seq": 8, "case_id": "ea9dfefff8ed44289a5753b524af9432", "image_ref": "id_scan_0001.jpg", "outcome": "error_500"}
```

The same case then completed on a later attempt. Nothing was left in `ocr_processing`.

### Account-opening submission

A direct call that hit the lost-response path, then a retry with the same key and different bytes:

```text
ingest 0 timeout
lost_retry 200 {"delivery_id": "DLV-0001", "idempotency_key": "measure-key-0", "file_name": "m-0.csv", "sha256": "4439b06430e64fcba9419e4bb8685d5171e271538bc58c37509f8a45ec5f5a98", "attempts": 2, "deduplicated": true}
deliveries_before_api 1
```

`GET /debug/deliveries` had one row. The retry did not add a second ingestion, and the stored hash is the first body, not the different bytes sent on the retry.

One export from the API, after both review stages on a single `ocr_done` case:

```text
idempotency_key = a57789c3e431bf514e0f627a35b8f8f37f6482d1d4c7ef376275f0e9a513af38
delivery.sha256 = a57789c3e431bf514e0f627a35b8f8f37f6482d1d4c7ef376275f0e9a513af38
delivery.delivery_id = DLV-0001
GET /debug/deliveries length = 1, attempts = 1
```

### Backup retention

`sqlite3.Connection.backup` was run against the database while the API process was still serving. The copy contained 43 case rows (the accepted rows of the sample).

The retention step used by `scripts/backup.sh` (keep the seven newest `app-*.db` files), with eight files present:

```text
backup_before 8 ['app-20261200T000000.db', 'app-20261201T000001.db', 'app-20261202T000002.db', 'app-20261203T000003.db', 'app-20261204T000004.db', 'app-20261205T000005.db', 'app-20261206T000006.db', 'app-20261207T000007.db']
backup_after 7 ['app-20261201T000001.db', 'app-20261202T000002.db', 'app-20261203T000003.db', 'app-20261204T000004.db', 'app-20261205T000005.db', 'app-20261206T000006.db', 'app-20261207T000007.db']
```

The oldest file was removed.

## 4. AI-generated code requiring further review

An AI assistant drafted the application and the deployment files in one working session. The parts to be able to walk through are `app/state.py` (the transition table), `app/ocr.py` (timeout, retry, and `ocr_processing`), and `app/delivery.py` (why the idempotency key is the CSV hash). The decisions are the ones in the sections above.

## 5. Incomplete work and next steps

`docker compose up --build` and `bash scripts/smoke_test.sh` were not executed here: Docker is not installed on this machine. The batch path those scripts drive (upload, OCR, both reviews, export, one delivery) was run against local processes instead. Backup retention was run on a directory of timestamped files with the same seven-file rule as `scripts/backup.sh`, not via `docker compose exec`.

With another day I would install Docker, run the smoke test through nginx on port 8080, and confirm a restore from `backups/` brings the same batch back after `docker compose stop api`.
