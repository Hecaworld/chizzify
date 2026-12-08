"""Safe publication record lookup and recovery inspection."""

import hashlib
import json

from pathlib import Path

import multi_accounts as A

from publish_recovery import assess


def locate(video, destination):
    """Locate an existing attempt for a known profile destination."""

    active = A.active()

    if not active:
        raise ValueError("No active account profile.")

    members = A.load(active).get("destinations", {})

    if destination not in members:
        raise ValueError(
            "Destination is not in the active profile."
        )

    account = A.registry().get(destination)

    if not isinstance(account, dict):
        raise ValueError("Destination not found.")

    platform = account.get("platform")

    if platform not in A.FIELDS:
        raise ValueError("Unsupported publishing platform.")

    video = Path(video).expanduser().resolve()

    if not video.is_file():
        raise ValueError("Original video not found.")

    digest = hashlib.sha256()

    with video.open("rb") as stream:
        for block in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            digest.update(block)

    marker_id = hashlib.sha256(
        (digest.hexdigest() + destination).encode()
    ).hexdigest()

    marker = (
        A.accounts.STORE / "attempts"
        / (marker_id + ".json")
    )

    return {
        "video": video,
        "destination": destination,
        "platform": platform,
        "marker": marker,
        "video_hash": digest.hexdigest(),
    }


def read_record(marker):
    """Read an existing record without changing it."""

    marker = Path(marker)

    if not marker.is_file():
        raise ValueError("No existing publication attempt.")

    try:
        record = json.loads(marker.read_text())
    except (OSError, ValueError):
        raise ValueError(
            "Publication record unreadable. Manual review required."
        ) from None

    if (
        not isinstance(record, dict)
        or not isinstance(record.get("ok"), bool)
        or not isinstance(record.get("detail"), str)
    ):
        raise ValueError(
            "Invalid publication record. Manual review required."
        )

    return record


def inspect(video, destination, remote=False):
    """Inspect recovery status without uploading or publishing."""

    result = {
        "ok": False,
        "automatic_retry": False,
        "publication_requested": False,
    }

    try:
        context = locate(video, destination)
        record = read_record(context["marker"])
    except ValueError as exc:
        known_messages = {
            "No active account profile.",
            "Destination is not in the active profile.",
            "Destination not found.",
            "Unsupported publishing platform.",
            "Original video not found.",
            "No existing publication attempt.",
            "Publication record unreadable. Manual review required.",
            "Invalid publication record. Manual review required.",
        }

        message = str(exc)

        result["detail"] = (
            message if message in known_messages
            else "Publication lookup failed. Manual review required."
        )

        return result
    except Exception:
        result["detail"] = (
            "Publication lookup failed. Manual review required."
        )
        return result

    recovery = assess(
        record,
        context["platform"]
    )

    result.update({
        "ok": True,
        "destination": destination,
        "platform": context["platform"],
        "publication_successful": record["ok"],
        "recovery": recovery,
    })

    if record["ok"]:
        result["detail"] = (
            "Publication already recorded as successful."
        )
        return result

    if remote and context["platform"] == "instagram":
        import publish_verify as V

        try:
            action = recovery["action"]

            if action == "verify_media" and recovery.get("media_id"):
                result["remote"] = V.verify_instagram_media(
                    destination,
                    recovery["media_id"]
                )

            elif recovery.get("container_id") and action in (
                "inspect_container",
                "verify_ready_container",
                "verify_publication",
            ):
                result["remote"] = V.verify_instagram(
                    destination,
                    recovery["container_id"]
                )

        except Exception:
            result["remote"] = {
                "ok": False,
                "detail": "Remote verification failed.",
                "automatic_retry": False,
            }

    result["detail"] = recovery["message"]

    return result
