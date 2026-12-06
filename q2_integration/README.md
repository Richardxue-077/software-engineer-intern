# Module 2: OCR integration and export delivery

Add OCR, export, and delivery modules to `q1_api/app/`. Register the new endpoints on the existing `app.main:app` application. Keep the [fixed repository layout](../README.md#2-fixed-structure-and-naming).

Read the [Module 2 requirements](../README.md#4-module-2-ocr-integration-and-export-delivery), [OCR contract](../mock_ocr/README.md), and [account-opening contract](../mock_onboarding/README.md) before implementing the clients.

## Run without Docker

Start each service in a separate terminal from the repository root:

```bash
python3 mock_ocr/server.py
```

```bash
python3 mock_onboarding/server.py
```

```bash
cd q1_api
uvicorn app.main:app --reload
```

Configure the API with environment variables. The defaults point at the local mocks:

| Variable | Default | Purpose |
|---|---|---|
| `OCR_URL` | `http://127.0.0.1:9100/ocr/parse` | OCR parse endpoint |
| `ONBOARDING_URL` | `http://127.0.0.1:9200/ingest` | Account-opening ingestion endpoint |
| `OCR_TIMEOUT_SECONDS` | `2` | Per-attempt OCR timeout. A hang (default 600s) becomes a retry. |
| `OCR_MAX_ATTEMPTS` | `8` | Bound on OCR attempts for one case |
| `OCR_BACKOFF_SECONDS` | `0.2` | Base delay; each retry doubles it |
| `ONBOARDING_TIMEOUT_SECONDS` | `5` | Per-attempt delivery timeout. A lost receipt (default 120s) is retried with the same key. |
| `ONBOARDING_MAX_ATTEMPTS` | `6` | Bound on delivery attempts for one export |
| `ONBOARDING_BACKOFF_SECONDS` | `0.3` | Base delay for a delivery retry |
| `DATABASE_PATH` | `q1_api/var/app.db` | SQLite file |

Inside Compose these are set in `q3_deploy/.env` so the API reaches `mock_ocr` and `mock_onboarding` by service name.

Verify one batch through import, background OCR, both review stages, export, and submission to the account-opening service. Record retry and recovery evidence in [REFLECTION.md](../REFLECTION.md).
