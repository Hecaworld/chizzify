"""Authenticated browser adapter for publication recovery."""

import re
from pathlib import Path

import jobs
import multi_accounts as A
import publish_lookup as L
import publish_resume as R
import publish_reconcile as C
from recovery_response import sanitize


def rejected(message):
    return {
        "ok": False,
        "detail": message,
        "automatic_retry": False,
        "publication_requested": False,
    }


def safe_video(name):
    """Allow only existing MP4 files inside the video directory."""

    if not isinstance(name, str):
        return None

    if not re.fullmatch(
        r"[A-Za-z0-9._ -]{1,140}\.mp4",
        name
    ):
        return None

    if ".." in name:
        return None

    root = Path(jobs.VIDEOS_DIR).resolve()
    candidate = root / name

    if candidate.is_symlink():
        return None

    path = candidate.resolve()

    if path.parent != root or not path.is_file():
        return None

    return path


def destinations():
    active = A.active()

    if not active:
        return []

    result = []

    for item in A.public(active):
        if not isinstance(item, dict):
            continue

        # Recovery destinations must belong to the active profile.
        # Disabled members remain available for inspection
        # and reconciliation.
        if item.get("member") is not True:
            continue

        destination = item.get("id")
        platform = item.get("platform")

        if (
            not isinstance(destination, str)
            or platform not in A.FIELDS
        ):
            continue

        result.append({
            "id": destination,
            "platform": platform,
            "name": str(
                item.get("name") or destination
            )[:200],
            "enabled": item.get("enabled") is True,
        })

    return result


def options(_body):
    """Return safe video and destination metadata only."""

    try:
        root = Path(jobs.VIDEOS_DIR)
        videos = []

        if root.is_dir():
            for candidate in root.iterdir():
                path = safe_video(candidate.name)

                if path is None:
                    continue

                info = path.stat()

                videos.append({
                    "name": path.name,
                    "size": info.st_size,
                    "modified": info.st_mtime,
                })

        videos.sort(
            key=lambda item: item["modified"],
            reverse=True
        )

        return {
            "ok": True,
            "profile": A.active() or "",
            "videos": videos[:500],
            "destinations": destinations(),
            "automatic_retry": False,
            "publication_requested": False,
        }

    except Exception:
        return rejected(
            "Could not load recovery options."
        )


def operation(body, action):
    """Validate browser inputs before calling recovery services."""

    try:
        if not isinstance(body, dict):
            return rejected("Invalid recovery request.")

        video = safe_video(body.get("video"))

        if video is None:
            return rejected(
                "Select an existing local MP4 video."
            )

        destination = body.get("destination")

        if (
            not isinstance(destination, str)
            or destination not in {
                item["id"] for item in destinations()
            }
        ):
            return rejected(
                "Select a destination in the active profile."
            )

        if action == "inspect":
            result = L.inspect(
                video,
                destination,
                remote=body.get("remote") is True
            )

        elif action == "preview":
            result = R.resume(
                video,
                destination
            )

        elif action == "publish":
            if body.get("confirm") != "PUBLISH":
                return rejected(
                    "Explicit publication confirmation required."
                )

            approval = body.get("approval_id")

            if (
                not isinstance(approval, str)
                or not re.fullmatch(
                    r"[0-9a-f]{64}", approval
                )
            ):
                return rejected(
                    "Valid recovery preview required."
                )

            result = R.resume(
                video,
                destination,
                approved=True,
                approval_id=approval
            )

        elif action == "reconcile-preview":
            result = C.reconcile(
                video,
                destination,
                approved=False
            )

        elif action == "reconcile":
            if body.get("confirm") != "RECONCILE":
                return rejected(
                    "Explicit reconciliation confirmation required."
                )

            approval = body.get("approval_id")

            if (
                not isinstance(approval, str)
                or not re.fullmatch(
                    r"[0-9a-f]{64}", approval
                )
            ):
                return rejected(
                    "Valid reconciliation preview required."
                )

            result = C.reconcile(
                video,
                destination,
                approved=True,
                approval_id=approval
            )

        else:
            return rejected(
                "Unknown recovery operation."
            )

        if not isinstance(result, dict):
            return rejected(
                "Invalid recovery response."
            )

        return sanitize(result)

    except Exception:
        return rejected(
            "Recovery operation failed. "
            "Inspect the publication status before continuing."
        )


def inspect(body):
    return operation(body, "inspect")


def preview(body):
    return operation(body, "preview")


def publish(body):
    return operation(body, "publish")


def reconcile_preview(body):
    return operation(body, "reconcile-preview")


def reconcile(body):
    return operation(body, "reconcile")
