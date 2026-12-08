"""Controlled recovery of existing Instagram media containers."""

from datetime import datetime, timezone

import hashlib
import hmac
import json

import requests
import publishers
import multi_accounts as A
import publish_lookup as L
import publish_verify as V

from publish_lock import attempt_lock, AttemptBusy
from publish_recovery import assess
from publish_progress import valid_id
from publish_errors import failure_record


def resume(
    video,
    destination,
    approved=False,
    approval_id=None,
):
    """Publish a trusted, ready container only with explicit approval."""

    result = {
        "ok": False,
        "changed": False,
        "automatic_retry": False,
        "publication_requested": False,
        "action": "manual_review",
    }

    def stop(message, action="manual_review"):
        result.update({
            "detail": message,
            "action": action,
        })
        return result

    try:
        context = L.locate(video, destination)
        marker = context["marker"]

        with attempt_lock(marker):
            original = L.read_record(marker)

            if original["ok"]:
                result["ok"] = True
                return stop(
                    "Publication already completed.",
                    "completed"
                )

            if context["platform"] != "instagram":
                return stop(
                    "Container recovery supports Instagram only."
                )

            recovery = assess(original, "instagram")

            if recovery["action"] not in (
                "inspect_container",
                "verify_ready_container",
            ):
                return stop(
                    "Checkpoint does not permit publication.",
                    recovery["action"]
                )

            # Reject ambiguous or previously requested publications,
            # even if another checkpoint appears recoverable.
            for field in ("progress", "manual_recovery"):
                saved = original.get(field, {})

                if not isinstance(saved, dict):
                    return stop("Invalid recovery checkpoint.")

                if (
                    saved.get("stage") in (
                        "publish_requested",
                        "published",
                        "published_pending_verification",
                    )
                    or saved.get("media_id")
                ):
                    return stop(
                        "Previous publication requires verification.",
                        "verify_publication"
                    )

            container_id = valid_id(
                recovery.get("container_id")
            )

            if not container_id:
                return stop("Trusted container ID missing.")

            active = A.active()

            if not active:
                return stop("No active account profile.")

            members = A.load(active).get(
                "destinations", {}
            )

            if members.get(destination) is not True:
                return stop(
                    "Enable the destination before recovery.",
                    "destination_disabled"
                )

            account = A.registry().get(destination, {})

            credentials = account.get("credentials", {})

            account_id = valid_id(
                credentials.get("IG_USER_ID")
            )

            token = credentials.get("IG_ACCESS_TOKEN")

            if (
                account.get("platform") != "instagram"
                or not account_id
                or destination != "instagram:" + account_id
                or not isinstance(token, str)
                or not token.strip()
                or token == "12345"
            ):
                return stop(
                    "Instagram account authentication required."
                )

            remote = V.verify_instagram(
                destination,
                container_id
            )

            if (
                remote.get("ok") is not True
                or remote.get("container_id") != container_id
            ):
                return stop(
                    "Remote container could not be verified."
                )

            status = remote.get("status_code")

            result.update({
                "destination": destination,
                "container_id": container_id,
                "status_code": status,
            })

            if status != "FINISHED":
                return stop(
                    "Container is not eligible for publication.",
                    remote.get("action", "manual_review")
                )

            approval_context = {
                "profile": active,
                "destination": destination,
                "video_hash": context["video_hash"],
                "container_id": container_id,
                "record": original,
                "account_fingerprint": hashlib.sha256(
                    json.dumps(
                        account,
                        sort_keys=True,
                        separators=(",", ":")
                    ).encode("utf-8")
                ).hexdigest(),
            }

            expected_approval = hashlib.sha256(
                json.dumps(
                    approval_context,
                    sort_keys=True,
                    separators=(",", ":")
                ).encode("utf-8")
            ).hexdigest()

            if approved is not True:
                result["approval_id"] = expected_approval
                result["ok"] = True

                return stop(
                    "Container ready. Explicit approval required.",
                    "review_publish"
                )

            if (
                not isinstance(approval_id, str)
                or len(approval_id) != 64
                or not approval_id.isascii()
                or not hmac.compare_digest(
                    approval_id,
                    expected_approval
                )
            ):
                return stop(
                    "Approval missing or outdated. Review again.",
                    "approval_required"
                )

            # Ensure the original video and account context
            # have not changed during verification.
            current = L.locate(video, destination)

            if (
                current["marker"] != marker
                or current["video_hash"] != context["video_hash"]
                or current["platform"] != "instagram"
                or L.read_record(marker) != original
                or A.active() != active
                or A.registry().get(destination) != account
                or A.load(active).get(
                    "destinations", {}
                ).get(destination) is not True
            ):
                return stop(
                    "Publication context changed. Recovery cancelled."
                )

            # Persist publication intent BEFORE the remote request.
            pending = {
                **original,
                "manual_recovery": {
                    "stage": "publish_requested",
                    "container_id": container_id,
                    "automatic_retry": False,
                    "updated_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                },
            }

            pending["recovery"] = assess(
                pending, "instagram"
            )

            A.atomic(marker, pending)

            if L.read_record(marker) != pending:
                return stop(
                    "Publication intent could not be verified."
                )

            result["changed"] = True
            result["publication_requested"] = True

            response = requests.post(
                f"{publishers.GRAPH}/{account_id}/media_publish",
                data={
                    "creation_id": container_id,
                    "access_token": token,
                },
                timeout=60,
                allow_redirects=False,
            )

            if response.status_code != 200:
                raise publishers.from_response(
                    response,
                    "Instagram publish"
                )

            data = publishers._check(
                response,
                "Instagram publish"
            )

            media_id = valid_id(data.get("id"))

            if not media_id:
                return stop(
                    "Publication response is ambiguous.",
                    "verify_publication"
                )

            pending["manual_recovery"].update({
                "stage": "published_pending_verification",
                "media_id": media_id,
                "updated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            })

            pending["recovery"] = assess(
                pending, "instagram"
            )

            A.atomic(marker, pending)

            result.update({
                "ok": True,
                "media_id": media_id,
            })

            return stop(
                "Publication accepted. Verify and reconcile.",
                "verify_media"
            )

    except AttemptBusy:
        return stop(
            "Publication attempt is currently busy.",
            "attempt_busy"
        )

    except Exception as exc:
        error = failure_record(exc)

        return stop(
            error["detail"],
            "verify_publication"
            if result["publication_requested"]
            else "manual_review"
        )
