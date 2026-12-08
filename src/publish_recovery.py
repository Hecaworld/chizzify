"""Conservative recovery assessment for publishing attempts."""

from publish_progress import valid_id


def assess(record, platform="instagram"):
    """Recommend a recovery action without modifying or publishing."""

    def decision(action, message, container=None, media=None):
        return {
            "action": action,
            "message": message,
            "container_id": container,
            "media_id": media,
            "automatic_retry": False,
        }

    if not isinstance(record, dict):
        return decision(
            "manual_review",
            "Invalid attempt record. Verify remote status."
        )

    if (
        not isinstance(record.get("ok"), bool)
        or not isinstance(record.get("detail"), str)
    ):
        return decision(
            "manual_review",
            "Incomplete attempt record. Verify remote status."
        )

    if record["ok"]:
        return decision(
            "completed",
            "Publishing already recorded as successful."
        )

    if platform != "instagram":
        return decision(
            "manual_review",
            "Verify remote publishing status before retrying."
        )

    # A manual recovery may have progressed beyond the
    # original failed container. Never ignore that checkpoint.
    if "manual_recovery" in record:
        manual = record["manual_recovery"]

        if not isinstance(manual, dict):
            return decision(
                "manual_review",
                "Invalid manual recovery checkpoint. Do not retry."
            )

        stage = manual.get("stage")
        container = valid_id(manual.get("container_id"))
        media = valid_id(manual.get("media_id"))

        if (
            stage in ("published", "published_pending_verification")
            and container
            and media
        ):
            return decision(
                "verify_media",
                "Verify the recovered publication and reconcile.",
                container,
                media
            )

        if stage == "publish_requested" and container:
            return decision(
                "verify_publication",
                "Recovery publication may have succeeded. Do not retry.",
                container
            )

        if stage == "ready_to_publish" and container and not media:
            return decision(
                "verify_ready_container",
                "Verify the recovery container before publication.",
                container
            )

        return decision(
            "manual_review",
            "Incomplete manual recovery checkpoint. Do not retry."
        )

    progress = record.get("progress")

    if not isinstance(progress, dict):
        return decision(
            "manual_review",
            "No reliable publishing checkpoint available."
        )

    stage = progress.get("stage")
    container = valid_id(progress.get("container_id"))
    media = valid_id(progress.get("media_id"))

    if stage == "published" and media:
        return decision(
            "verify_media",
            "Verify the published media and reconcile the record.",
            container,
            media
        )

    if stage == "publish_requested":
        return decision(
            "verify_publication",
            "Publication may have succeeded. Do not upload again.",
            container
        )

    if stage == "ready_to_publish" and container:
        return decision(
            "verify_ready_container",
            "Verify remote container before approving publication.",
            container
        )

    if stage in (
        "container_created",
        "video_uploaded",
        "processing",
    ) and container:
        return decision(
            "inspect_container",
            "Inspect remote container and processing status.",
            container
        )

    if stage == "started" and not container and not media:
        return decision(
            "review_restart",
            "Review the interrupted attempt before restarting."
        )

    return decision(
        "manual_review",
        "Checkpoint is incomplete or inconsistent."
    )
