# Operations runbook

Run deployment commands from `q3_deploy/` unless a step says otherwise.

## Start the system

1. Copy the example environment: `cp .env.example .env`. The API talks to `mock_ocr` and `mock_onboarding` by Compose service name. Do not commit `.env`.
2. `docker compose up --build`
3. Readiness: `curl -fsS http://localhost:8080/api/ready`. Expected body: `{"status":"ready"}`. This is true only when SQLite answers. `GET /api/health` means the process is up and does not check the database.
4. In another terminal: `bash scripts/smoke_test.sh`. Expected: the script prints `smoke ok`, a delivery id, and the number of exported cases.

## Read logs

`docker compose logs --tail=100 api mock_ocr mock_onboarding nginx`

Add `-f` to follow. OCR lines are logged by `app.ocr` with `case_ref` and `result`. Delivery lines are logged by `app.delivery` with the idempotency key and `delivery_id`. SQLite has no separate service; its errors appear in the `api` log.

## Diagnose OCR failures

1. `curl -fsS http://localhost:9100/online`. Expected: `{"online": true}`.
2. `docker compose logs --tail=100 mock_ocr api`
3. Failed cases: `curl -fsS "http://localhost:8080/api/batches/<batch_id>/cases?status=ocr_failed&page_size=100"`. Read `failure_reason`.
4. If the OCR process is down, `docker compose restart mock_ocr`, then `POST /api/batches/<batch_id>/process`. A `transient` failure (timeout or retries exhausted) is picked up by that call. A reason containing `scan quality` is permanent: the scan has to be replaced and imported again. Calling OCR on the same `badscan` file fails the same way.

## Restore a backup

1. `bash scripts/backup.sh` writes `backups/app-<UTC-ish timestamp>.db` and deletes older files until seven remain.
2. Stop writers: `docker compose stop api`
3. Load the chosen file. Replace the filename below.

```bash
docker compose run --rm --no-deps -v "./backups:/backups:ro" api python -c "
import os, sqlite3
src = sqlite3.connect('file:/backups/app-20261206T120000.db?mode=ro&immutable=1', uri=True)
dst = sqlite3.connect(os.environ['DATABASE_PATH'])
with dst:
    src.backup(dst)
src.close()
dst.close()
"
```

4. `docker compose start api`, then `curl -fsS http://localhost:8080/api/ready`. Expected: `{"status":"ready"}`. `GET /api/batches/<id>` shows the batches stored in that file.
