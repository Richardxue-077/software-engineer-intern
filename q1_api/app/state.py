"""Review transitions.

Every decision goes through `next_status`. Routes do not invent their own rules.
"""


class InvalidTransition(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


# (stage, decision) -> (status the case must already be in, status it moves to)
RULES = {
    (1, "approve"): ("ocr_done", "stage1_approved"),
    (1, "reject"): ("ocr_done", "stage1_rejected"),
    (2, "approve"): ("stage1_approved", "stage2_approved"),
    (2, "reject"): ("stage1_approved", "stage2_rejected"),
}


def next_status(status: str, stage: int, decision: str) -> str:
    if stage not in (1, 2) or decision not in ("approve", "reject"):
        raise InvalidTransition("stage must be 1 or 2 and decision must be approve or reject")
    required, nxt = RULES[(stage, decision)]
    if status == required:
        return nxt
    raise InvalidTransition(_reason(status, stage))


def _reason(status: str, stage: int) -> str:
    if status in ("pending", "ocr_processing"):
        return "OCR has not completed for this case"
    if status == "ocr_failed":
        return "cannot review a case whose OCR failed"
    if status in ("stage1_rejected", "stage2_rejected"):
        return "a rejection is terminal and cannot be reviewed again"
    if status == "exported":
        return "an exported case cannot be reviewed"
    if stage == 2 and status == "ocr_done":
        return "stage 2 review requires stage 1 approval"
    if stage == 1 and status in ("stage1_approved", "stage2_approved"):
        return "stage 1 has already been decided"
    if stage == 2 and status == "stage2_approved":
        return "stage 2 has already been decided"
    return f"cannot apply stage {stage} while the case is {status}"
