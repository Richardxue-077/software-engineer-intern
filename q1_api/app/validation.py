"""CSV checks for an account-application batch.

A bad row is rejected with the file line number and a reason. The rest of the
batch is still imported. The first copy of a case_ref is kept.
"""

import csv
import io
from datetime import datetime

COLUMNS = ("case_ref", "applicant_name", "id_number", "dob", "issue_date", "image_ref")


class CsvFormatError(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def parse_csv(text: str) -> tuple[list[dict], list[dict]]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise CsvFormatError("CSV is empty or has no header")
    fields = [name.strip() for name in reader.fieldnames]
    missing = [column for column in COLUMNS if column not in fields]
    if missing:
        raise CsvFormatError("CSV is missing columns: " + ", ".join(missing))

    accepted: list[dict] = []
    rejected: list[dict] = []
    seen: dict[str, int] = {}
    try:
        rows = list(enumerate(reader, start=2))
    except csv.Error as exc:
        raise CsvFormatError(f"CSV could not be parsed: {exc}") from exc
    for line_number, raw in rows:
        row = {column: (raw.get(column) or "").strip() for column in COLUMNS}
        reason = _row_error(row, seen)
        if reason:
            rejected.append(
                {
                    "row": line_number,
                    "case_ref": row["case_ref"] or None,
                    "reason": reason,
                }
            )
            continue
        seen[row["case_ref"]] = line_number
        accepted.append(row)
    return accepted, rejected


def _valid_date(value: str) -> bool:
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return parsed.strftime("%Y-%m-%d") == value


def _row_error(row: dict, seen: dict[str, int]) -> str | None:
    if not row["case_ref"]:
        return "missing case_ref"
    if not row["applicant_name"]:
        return "missing applicant_name"
    if not row["id_number"]:
        return "missing id_number"
    if not _valid_date(row["dob"]):
        return f"invalid dob '{row['dob']}': expected YYYY-MM-DD"
    if not _valid_date(row["issue_date"]):
        return f"invalid issue_date '{row['issue_date']}': expected YYYY-MM-DD"
    if not row["image_ref"]:
        return "missing image_ref"
    first = seen.get(row["case_ref"])
    if first is not None:
        return f"duplicate case_ref {row['case_ref']} (first accepted on row {first})"
    return None
