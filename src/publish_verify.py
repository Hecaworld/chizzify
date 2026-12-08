"""Read-only Instagram publishing recovery verification."""

import requests

import multi_accounts as A
import publishers

from publish_progress import valid_id
from publish_errors import failure_record


STATUS_ACTIONS = {
    "FINISHED": "review_publish",
    "IN_PROGRESS": "wait_processing",
    "PUBLISHED": "reconcile_publication",
    "ERROR": "review_restart",
    "EXPIRED": "review_restart",
}


def verify_instagram(destination, container_id):
    """Inspect a remote container without publishing or retrying."""

    result = {
        "ok": False,
        "container_id": None,
        "status_code": None,
        "action": "manual_review",
        "automatic_retry": False,
    }

    container_id = valid_id(container_id)

    if container_id is None:
        result["detail"] = "Invalid container identifier."
        return result

    result["container_id"] = container_id

    active = A.active()

    if not active:
        result["detail"] = "No active account profile."
        return result

    members = A.load(active).get("destinations", {})

    if destination not in members:
        result["detail"] = "Destination is not in the active profile."
        return result

    account = A.registry().get(destination)

    if not account or account.get("platform") != "instagram":
        result["detail"] = "Instagram destination not found."
        return result

    credentials = account.get("credentials", {})
    token = credentials.get("IG_ACCESS_TOKEN")

    if not token or token == "12345":
        result["detail"] = "Instagram authentication required."
        return result

    try:
        response = requests.get(
            f"{publishers.GRAPH}/{container_id}",
            params={
                "fields": "status_code",
                "access_token": token,
            },
            timeout=30,
            allow_redirects=False,
        )

        data = publishers._check(
            response,
            "Instagram status"
        )

    except Exception as exc:
        error = failure_record(exc)
        result["detail"] = error["detail"]
        result["category"] = error.get("category")
        return result

    status = data.get("status_code")

    if not isinstance(status, str) or status not in STATUS_ACTIONS:
        result["detail"] = "Unrecognized remote container status."
        return result

    result.update({
        "ok": True,
        "status_code": status,
        "action": STATUS_ACTIONS[status],
        "detail": "Remote container status retrieved.",
    })

    return result
