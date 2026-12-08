"""Safe publishing checkpoints scoped to the current dispatch."""

import re

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone


_CALLBACK = ContextVar(
    "publishing_checkpoint_callback",
    default=None
)

STAGES = (
    "started",
    "container_created",
    "video_uploaded",
    "processing",
    "ready_to_publish",
    "publish_requested",
    "published",
)


@contextmanager
def tracking(callback):
    """Associate checkpoints with the current publishing attempt."""

    token = _CALLBACK.set(callback)

    try:
        yield
    finally:
        _CALLBACK.reset(token)


def valid_id(value):
    """Accept numeric remote media identifiers only."""

    if isinstance(value, bool):
        return None

    if not isinstance(value, (str, int)):
        return None

    value = str(value)

    if re.fullmatch(r"[0-9]{1,32}", value):
        return value

    return None


def checkpoint(
    stage,
    container_id=None,
    media_id=None,
    status_code=None,
):
    """Report approved checkpoint fields only."""

    if stage not in STAGES:
        raise ValueError("Invalid publishing checkpoint stage.")

    event = {
        "stage": stage,
        "updated_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    if container_id is not None:
        value = valid_id(container_id)

        if value is None:
            raise ValueError("Invalid remote container ID.")

        event["container_id"] = value

    if media_id is not None:
        value = valid_id(media_id)

        if value is None:
            raise ValueError("Invalid remote media ID.")

        event["media_id"] = value

    if status_code in (
        "IN_PROGRESS",
        "FINISHED",
        "ERROR",
        "EXPIRED",
        "PUBLISHED",
    ):
        event["status_code"] = status_code

    callback = _CALLBACK.get()

    if callback is not None:
        callback(event)

    return event
