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
    account_id = valid_id(credentials.get("IG_USER_ID"))

    if (
        not isinstance(token, str)
        or not token.strip()
        or token.strip() == "12345"
        or not account_id
    ):
        result["detail"] = "Instagram authentication required."
        return result

    if destination != "instagram:" + account_id:
        result["detail"] = "Instagram account mismatch."
        return result

    try:
        response = requests.get(
            f"{publishers.GRAPH}/{container_id}",
            params={
                "fields": "id,status_code",
                "access_token": token,
            },
            timeout=30,
            allow_redirects=False,
        )

        if response.status_code != 200:
            raise publishers.from_response(
                response,
                "Instagram status"
            )

        data = publishers._check(
            response,
            "Instagram status"
        )

        if valid_id(data.get("id")) != container_id:
            result["detail"] = "Remote container identity mismatch."
            return result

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


def verify_instagram_media(destination, media_id):
    """Verify published Instagram media without modifying it."""

    from urllib.parse import urlparse

    result = {
        "ok": False,
        "media_id": None,
        "automatic_retry": False,
        "action": "manual_review",
    }

    media_id = valid_id(media_id)

    if media_id is None:
        result["detail"] = "Invalid media identifier."
        return result

    result["media_id"] = media_id

    try:
        active = A.active()

        if not active:
            result["detail"] = "No active account profile."
            return result

        members = A.load(active).get("destinations", {})

        if destination not in members:
            result["detail"] = (
                "Destination is not in the active profile."
            )
            return result

        account = A.registry().get(destination)

        if not account or account.get("platform") != "instagram":
            result["detail"] = "Instagram destination not found."
            return result

        credentials = account.get("credentials", {})

        token = credentials.get("IG_ACCESS_TOKEN")
        account_id = valid_id(credentials.get("IG_USER_ID"))

        if not token or token == "12345" or not account_id:
            result["detail"] = (
                "Instagram authentication required."
            )
            return result

        if destination != "instagram:" + account_id:
            result["detail"] = "Instagram account mismatch."
            return result

        identity_response = requests.get(
            f"{publishers.GRAPH}/{account_id}",
            params={
                "fields": "id,username",
                "access_token": token,
            },
            timeout=30,
            allow_redirects=False,
        )

        if identity_response.status_code != 200:
            result["detail"] = failure_record(
                publishers.from_response(
                    identity_response,
                    "Instagram status"
                )
            )["detail"]
            return result

        identity = publishers._check(
            identity_response,
            "Instagram status"
        )

        username = identity.get("username")

        if (
            str(identity.get("id")) != account_id
            or not isinstance(username, str)
            or not username
        ):
            result["detail"] = (
                "Instagram account identity could not be verified."
            )
            return result

        response = requests.get(
            f"{publishers.GRAPH}/{media_id}",
            params={
                "fields": (
                    "id,username,media_type,"
                    "media_product_type,permalink,timestamp"
                ),
                "access_token": token,
            },
            timeout=30,
            allow_redirects=False,
        )

        if response.status_code != 200:
            result["detail"] = failure_record(
                publishers.from_response(
                    response,
                    "Instagram status"
                )
            )["detail"]
            return result

        data = publishers._check(
            response,
            "Instagram status"
        )

        owner = data.get("username")
        permalink = data.get("permalink")

        if not isinstance(permalink, str):
            result["detail"] = "Publication permalink missing."
            return result

        parsed = urlparse(permalink)

        verified = (
            str(data.get("id")) == media_id
            and isinstance(owner, str)
            and owner.casefold() == username.casefold()
            and data.get("media_type") == "VIDEO"
            and data.get("media_product_type") == "REELS"
            and parsed.scheme == "https"
            and parsed.hostname in (
                "instagram.com",
                "www.instagram.com"
            )
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
            and parsed.path.startswith("/reel/")
            and len(parsed.path.strip("/").split("/")) == 2
            and not parsed.query
            and not parsed.fragment
        )

        if not verified:
            result["detail"] = (
                "Remote publication identity mismatch."
            )
            return result

        result.update({
            "ok": True,
            "action": "review_reconciliation",
            "remote_verified": True,
            "username": username,
            "permalink": permalink,
            "detail": "Instagram Reel verified remotely.",
        })

    except Exception as exc:
        result["detail"] = failure_record(exc)["detail"]

    return result
