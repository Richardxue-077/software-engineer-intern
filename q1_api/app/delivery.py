"""Export approved cases and hand the file to account opening.

The idempotency key is the SHA-256 of the CSV bytes. A retry sends the same
bytes and the same key, so a lost response cannot open the accounts twice.
A later export has different rows, a different hash, and a different key.
"""

import logging
import time

import httpx

from app import config, db

logger = logging.getLogger("app.delivery")


def export_batch(batch_id: str) -> dict:
    created = db.create_export(batch_id)
    results = []
    for export in db.undelivered_exports(batch_id):
        receipt, error = deliver(export)
        if receipt is not None:
            db.save_receipt(export["id"], receipt)
        results.append({"export": export, "receipt": receipt, "error": error})

    chosen = _choose(created, results)
    if chosen is None:
        return {
            "batch_id": batch_id,
            "exported_count": 0,
            "export_id": None,
            "filename": None,
            "sha256": None,
            "idempotency_key": None,
            "delivery": None,
        }
    export = chosen["export"]
    receipt = chosen["receipt"]
    exported_count = created["exported_count"] if created and created["id"] == export["id"] else 0
    return {
        "batch_id": batch_id,
        "exported_count": exported_count,
        "export_id": export["id"],
        "filename": export["filename"],
        "sha256": export["sha256"],
        "idempotency_key": export["idempotency_key"],
        "delivery": receipt if receipt is not None else {"error": chosen["error"]},
    }


def deliver(export: dict) -> tuple[dict | None, str | None]:
    body = export["csv_text"].encode()
    key = export["idempotency_key"]
    timeout = config.onboarding_timeout()
    attempts = config.onboarding_max_attempts()
    backoff = config.onboarding_backoff()
    last_error = "delivery produced no result"
    for attempt in range(1, attempts + 1):
        try:
            response = httpx.post(
                config.onboarding_url(),
                content=body,
                headers={
                    "Idempotency-Key": key,
                    "X-File-Name": export["filename"],
                    "Content-Type": "text/csv",
                },
                timeout=timeout,
                trust_env=False,
            )
        except httpx.TimeoutException:
            # The service may already have stored the file and then delayed the receipt.
            last_error = (
                f"delivery timed out after {timeout:.1f}s; "
                "the same idempotency key will be reused"
            )
            logger.info("delivery timeout key=%s attempt=%s", key, attempt)
        except httpx.HTTPError as exc:
            last_error = f"delivery request failed: {exc}"
        else:
            if response.status_code == 200:
                receipt = response.json()
                logger.info(
                    "delivery key=%s delivery_id=%s deduplicated=%s",
                    key,
                    receipt.get("delivery_id"),
                    receipt.get("deduplicated", False),
                )
                return receipt, None
            if response.status_code != 500:
                return None, f"account-opening HTTP {response.status_code}: {response.text}"
            last_error = f"account-opening HTTP 500 (attempt {attempt} of {attempts})"
            logger.info("delivery http 500 key=%s attempt=%s", key, attempt)
        if attempt < attempts:
            time.sleep(backoff * (2 ** (attempt - 1)))
    return None, f"retries exhausted: {last_error}"


def _choose(created: dict | None, results: list[dict]) -> dict | None:
    if created is not None:
        for item in results:
            if item["export"]["id"] == created["id"]:
                return item
    if results:
        return results[-1]
    return None
