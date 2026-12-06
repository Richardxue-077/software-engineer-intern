# AI interaction record

## Interaction 1: Service draft

| Field | Description |
|---|---|
| Tool or model | Cursor, Grok |
| Prompt or record | One working session that implemented the take-home from this repository's README: batch import, the review state machine, OCR retries, export delivery, and the Compose files. |
| Affected files | `q1_api/app/`, `q1_api/tests/`, `q3_deploy/`, `REFLECTION.md` |

### Adopted output

The application modules, the pytest suite, the Compose and nginx configuration, `scripts/backup.sh`, `scripts/smoke_test.sh`, and the runbook.

### Changes and rejected output

The mock servers and `data/account_applications.csv` were left unchanged. Timeouts were set from measured parse times (successful OCR under 0.06s, hang delay 600s), not from a generic retry example. The idempotency key is the SHA-256 of the export bytes.
