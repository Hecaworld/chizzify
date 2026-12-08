"""Strict response schemas for browser publication recovery."""

import re
from urllib.parse import urlsplit


ACTIONS = {
    "completed",
    "manual_review",
    "verify_media",
    "verify_publication",
    "verify_ready_container",
    "inspect_container",
    "review_restart",
    "review_publish",
    "review_reconciliation",
    "reconcile_publication",
    "wait_processing",
    "destination_disabled",
    "approval_required",
    "attempt_busy",
}

STATUSES = {
    "IN_PROGRESS",
    "FINISHED",
    "ERROR",
    "EXPIRED",
    "PUBLISHED",
}

PLATFORMS = {
    "youtube",
    "facebook",
    "instagram",
}

BOOLEAN_FIELDS = {
    "ok",
    "changed",
    "automatic_retry",
    "publication_requested",
    "publication_successful",
    "remote_verified",
}

TEXT_FIELDS = {
    "detail",
    "message",
}


def safe_permalink(value):
    if not isinstance(value, str):
        return False

    try:
        parsed = urlsplit(value)

        return (
            parsed.scheme == "https"
            and parsed.netloc in (
                "instagram.com",
                "www.instagram.com"
            )
            and re.fullmatch(
                r"/reel/[A-Za-z0-9_-]+/?",
                parsed.path
            ) is not None
            and not parsed.query
            and not parsed.fragment
        )

    except ValueError:
        return False


def clean_fields(data, nested=False):
    if not isinstance(data, dict):
        return {}

    result = {}

    for key, value in data.items():

        if key in BOOLEAN_FIELDS:
            if type(value) is bool:
                result[key] = value

        elif key in TEXT_FIELDS:
            if isinstance(value, str):
                result[key] = value[:500]

        elif key == "action":
            if isinstance(value, str) and value in ACTIONS:
                result[key] = value

        elif key == "status_code":
            if isinstance(value, str) and value in STATUSES:
                result[key] = value

        elif key == "platform":
            if isinstance(value, str) and value in PLATFORMS:
                result[key] = value

        elif key in ("container_id", "media_id"):
            if (
                isinstance(value, str)
                and re.fullmatch(r"[0-9]{1,32}", value)
            ):
                result[key] = value

        elif key == "destination":
            if (
                isinstance(value, str)
                and re.fullmatch(
                    r"(youtube|facebook|instagram):[A-Za-z0-9_-]{1,128}",
                    value
                )
            ):
                result[key] = value

        elif key == "approval_id" and not nested:
            if (
                isinstance(value, str)
                and re.fullmatch(r"[0-9a-f]{64}", value)
            ):
                result[key] = value

        elif key == "permalink":
            if safe_permalink(value):
                result[key] = value

        elif key in ("recovery", "remote") and not nested:
            if isinstance(value, dict):
                result[key] = clean_fields(
                    value,
                    nested=True
                )

    return result


def sanitize(data):
    result = clean_fields(data)

    if type(result.get("ok")) is not bool:
        return {
            "ok": False,
            "detail": "Invalid recovery response.",
            "automatic_retry": False,
        }

    if "automatic_retry" in result:
        result["automatic_retry"] = False

    for key in ("recovery", "remote"):
        if key in result:
            if "automatic_retry" in result[key]:
                result[key]["automatic_retry"] = False

    return result
