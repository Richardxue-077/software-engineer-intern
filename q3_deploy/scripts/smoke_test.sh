#!/usr/bin/env bash
# One batch through nginx: upload, OCR, both reviews, export, delivery.
set -euo pipefail
BASE="${BASE:-http://localhost:8080}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CSV="$ROOT/data/account_applications.csv"

if command -v python3 >/dev/null 2>&1; then
  PY=(python3)
elif command -v py >/dev/null 2>&1; then
  PY=(py -3)
else
  PY=(python)
fi

echo "waiting for ${BASE}/api/ready"
ready=""
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do
  if ready="$(curl -fsS "${BASE}/api/ready" 2>/dev/null)"; then
    break
  fi
  sleep 2
done
if [[ -z "${ready}" ]]; then
  echo "API did not become ready" >&2
  exit 1
fi
echo "${ready}"

echo "upload ${CSV}"
upload="$(curl -fsS -F "file=@${CSV};type=text/csv" "${BASE}/api/batches")"
echo "${upload}"
batch="$(printf '%s' "${upload}" | "${PY[@]}" -c "import json,sys; print(json.load(sys.stdin)['id'])")"
echo "batch ${batch}"

echo "process"
curl -fsS -X POST "${BASE}/api/batches/${batch}/process"
echo

BASE="${BASE}" BATCH="${batch}" "${PY[@]}" - <<'PY'
import json, os, sys, time, urllib.request

base = os.environ["BASE"]
batch = os.environ["BATCH"]

def get(url):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.load(resp)

def post(url, payload=None):
    data = b"" if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.load(resp)

deadline = time.time() + 240
snapshot = None
while time.time() < deadline:
    snapshot = get(base + "/api/batches/" + batch)
    counts = snapshot["status_counts"]
    print("counts", json.dumps(counts), "processing", snapshot["processing"], flush=True)
    if counts["pending"] == 0 and counts["ocr_processing"] == 0 and not snapshot["processing"]:
        break
    time.sleep(1)
else:
    sys.exit("OCR did not finish")

if snapshot["status_counts"]["ocr_done"] < 1:
    sys.exit("no case reached ocr_done")

cases = []
page = 1
while True:
    payload = get(base + "/api/batches/" + batch + "/cases?page=%s&page_size=100" % page)
    cases.extend(payload["cases"])
    if len(cases) >= payload["total"]:
        break
    page += 1

approved = 0
for case in cases:
    if case["status"] != "ocr_done":
        continue
    for stage in (1, 2):
        reviewed = post(
            base + "/api/cases/" + case["id"] + "/review",
            {"stage": stage, "decision": "approve"},
        )
        print(case["case_ref"], "stage", stage, reviewed["status"], flush=True)
    approved += 1

if approved < 1:
    sys.exit("nothing to approve")

exported = post(base + "/api/batches/" + batch + "/export")
print(json.dumps(exported, indent=2))
delivery = exported.get("delivery") or {}
if not delivery.get("delivery_id"):
    sys.exit("export was not delivered")

final = get(base + "/api/batches/" + batch)
print("final counts", json.dumps(final["status_counts"]))
print("smoke ok", delivery["delivery_id"], "cases", exported["exported_count"])
PY
