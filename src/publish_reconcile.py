"""Controlled reconciliation of verified publishing attempts."""

import hashlib
import hmac
import json
import re

from datetime import datetime, timezone

import multi_accounts as A
import publish_lookup as L
import publish_verify as V

from publish_recovery import assess
from publish_lock import attempt_lock, AttemptBusy


def fingerprint(value):
    """Generate a deterministic context fingerprint."""

    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False
    ).encode("utf-8")

    return hashlib.sha256(encoded).hexdigest()


def account_context(destination):
    """Capture the active profile and destination configuration."""

    profile = A.active()

    if not profile:
        raise ValueError("No active account profile.")

    members = A.load(profile).get("destinations", {})

    if destination not in members:
        raise ValueError("Destination is not in the active profile.")

    account = A.registry().get(destination)

    if not isinstance(account, dict):
        raise ValueError("Destination not found.")

    if account.get("platform") != "instagram":
        raise ValueError("Invalid reconciliation destination.")

    return {
        "profile": profile,
        "destination": destination,
        "enabled": members[destination] is True,
        "account_fingerprint": fingerprint(account),
    }


def reconcile(
    video,
    destination,
    approved=False,
    approval_id=None
):
    """Reconcile a trusted publication checkpoint.

    Never uploads, creates containers or publishes media.
    """

    result = {
        "ok": False,
        "changed": False,
        "automatic_retry": False,
        "publication_requested": False,
    }

    try:
        context = L.locate(video, destination)
        marker = context["marker"]
        with attempt_lock(marker):
            original = L.read_record(marker)

            if original["ok"]:
                result.update({
                    "ok": True,
                    "action": "completed",
                    "detail": (
                        "Publication already recorded as successful."
                    ),
                })
                return result

            if context["platform"] != "instagram":
                result["detail"] = (
                    "Automatic reconciliation is not supported "
                    "for this platform."
                )
                return result

            recovery = assess(original, context["platform"])

            if recovery["action"] != "verify_media":
                result["detail"] = (
                    "No trusted published-media checkpoint. "
                    "Manual review required."
                )
                return result

            media_id = recovery.get("media_id")
            container_id = recovery.get("container_id")

            if not media_id or not container_id:
                result["detail"] = (
                    "Incomplete publication checkpoint."
                )
                return result

            account = account_context(destination)

            verification = V.verify_instagram_media(
                destination,
                media_id
            )

            if (
                verification.get("ok") is not True
                or verification.get("remote_verified") is not True
                or verification.get("media_id") != media_id
                or not verification.get("permalink")
            ):
                result["detail"] = (
                    "Remote media verification unsuccessful. "
                    "Publication record unchanged."
                )
                return result

            approval_context = {
                "operation": "reconcile",
                "account": account,
                "video_hash": context["video_hash"],
                "record": original,
                "container_id": container_id,
                "media_id": media_id,
                "permalink": verification["permalink"],
            }

            expected_approval = fingerprint(
                approval_context
            )

            if account_context(destination) != account:
                result["detail"] = (
                    "Account context changed. "
                    "Request a fresh reconciliation preview."
                )
                return result

            result.update({
                "ok": True,
                "approval_id": expected_approval,
                "action": "review_reconciliation",
                "destination": destination,
                "media_id": media_id,
                "container_id": container_id,
                "permalink": verification["permalink"],
                "remote_verified": True,
                "detail": (
                    "Publication verified. "
                    "Explicit approval required to reconcile."
                ),
            })

            if approved is not True:
                return result

            if (
                not isinstance(approval_id, str)
                or not re.fullmatch(
                    r"[0-9a-f]{64}", approval_id
                )
                or not hmac.compare_digest(
                    approval_id,
                    expected_approval
                )
            ):
                result.pop("approval_id", None)

                result.update({
                    "ok": False,
                    "changed": False,
                    "action": "approval_required",
                    "detail": (
                        "Reconciliation approval is missing "
                        "or no longer valid. "
                        "Request a fresh preview."
                    ),
                })
                return result

            # Recheck the video, destination and attempt record
            # immediately before updating local storage.
            current = L.locate(video, destination)

            if (
                current["marker"] != marker
                or current["video_hash"] != context["video_hash"]
                or current["platform"] != context["platform"]
                or L.read_record(marker) != original
                or account_context(destination) != account
            ):
                result.update({
                    "ok": False,
                    "detail": (
                        "Publication context changed. "
                        "Reconciliation cancelled."
                    ),
                })
                return result

            updated = {
                "ok": True,
                "detail": f"instagram_media_id:{media_id}",
                "permalink": verification["permalink"],
                "remote_verified": True,
                "reconciled": True,
                "reconciliation_method": (
                    "verified_publication_checkpoint"
                ),
                "reconciled_at": (
                    datetime.now(timezone.utc).isoformat()
                ),
                "progress": {
                    "stage": "published",
                    "container_id": container_id,
                    "media_id": media_id,
                },
                "original_attempt": original,
            }

            result.pop("approval_id", None)

            A.atomic(marker, updated)

            if L.read_record(marker) != updated:
                result.update({
                    "ok": False,
                    "action": "manual_review",
                    "detail": (
                        "Saved reconciliation could not be verified. "
                        "Inspect the record before continuing."
                    ),
                })
                return result

            result.update({
                "ok": True,
                "changed": True,
                "action": "completed",
                "detail": (
                    "Publication reconciled successfully."
                ),
            })

            return result

    except AttemptBusy:
        result.update({
            "ok": False,
            "changed": False,
            "action": "attempt_busy",
            "detail": (
                "Publication attempt is currently busy. "
                "Check its status later."
            ),
        })
        return result

    except Exception:
        result.update({
            "ok": False,
            "action": "manual_review",
            "detail": (
                "Reconciliation could not be completed. "
                "Inspect the saved record before continuing."
            ),
        })

        return result
