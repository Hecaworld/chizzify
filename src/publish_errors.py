"""Safe, structured publishing errors without credential exposure."""

import re


SAFE_STAGES = {
    "Facebook start",
    "Facebook upload",
    "Facebook finish",
    "Facebook video",
    "Instagram container",
    "Instagram upload",
    "Instagram status",
    "Instagram processing",
    "Instagram publish",
    "TikTok token refresh",
    "TikTok init",
    "TikTok upload",
    "YouTube upload",
}


def safe_number(value):
    """Accept numeric API codes only."""
    if isinstance(value, bool):
        return None

    if isinstance(value, int):
        return value

    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)

    return None


class PublishingError(RuntimeError):
    """Structured error containing only approved diagnostic fields."""

    def __init__(
        self,
        stage,
        http_status=None,
        api_code=None,
        api_subcode=None,
    ):
        self.stage = (
            stage if stage in SAFE_STAGES
            else "Publishing operation"
        )

        self.http_status = safe_number(http_status)
        self.api_code = safe_number(api_code)
        self.api_subcode = safe_number(api_subcode)

        if self.api_code == 190 or self.http_status == 401:
            self.category = "authentication"
            self.explanation = (
                "Authentication rejected. Reconnect the account."
            )

        elif self.api_code in (10, 200, 294) or self.http_status == 403:
            self.category = "permission"
            self.explanation = (
                "Permission denied. Review account permissions."
            )

        elif self.api_code in (4, 17, 32, 613) or self.http_status == 429:
            self.category = "rate_limit"
            self.explanation = (
                "API rate limit reached. Check platform limits."
            )

        elif self.http_status is not None and self.http_status >= 500:
            self.category = "service_error"
            self.explanation = (
                "Remote service error. Verify remote status."
            )

        elif self.http_status == 400:
            self.category = "request_rejected"
            self.explanation = (
                "API rejected the request. Review configuration."
            )

        else:
            self.category = "unknown"
            self.explanation = (
                "Publishing operation failed. Verify remote status."
            )

        super().__init__(self.safe_message())

    def safe_message(self):
        parts = [self.stage]

        if self.http_status is not None:
            parts.append(f"HTTP {self.http_status}")

        if self.api_code is not None:
            parts.append(f"API code {self.api_code}")

        if self.api_subcode is not None:
            parts.append(f"Subcode {self.api_subcode}")

        parts.append(self.explanation)

        return " | ".join(parts)

    def as_record(self):
        return {
            "ok": False,
            "detail": self.safe_message(),
            "stage": self.stage,
            "category": self.category,
            "http_status": self.http_status,
            "api_code": self.api_code,
            "api_subcode": self.api_subcode,
            "retry_allowed": False,
            "requires_verification": True,
            **(
                {"diagnostic_source": self.diagnostic_source}
                if hasattr(self, "diagnostic_source")
                else {}
            ),
        }


def from_response(response, stage):
    """Extract approved fields without retaining raw API responses."""

    try:
        data = response.json()
    except Exception:
        data = {}

    if not isinstance(data, dict):
        data = {}

    error = data.get("error", {})

    if not isinstance(error, dict):
        error = {}

    code = safe_number(error.get("code"))
    subcode = safe_number(error.get("error_subcode"))

    debug = data.get("debug_info")

    upload_diagnostic = (
        stage == "Instagram upload"
        and "debug_info" in data
    )

    if upload_diagnostic and isinstance(debug, dict):

        if code is None:
            for field in ("code", "error_code"):
                code = safe_number(debug.get(field))
                if code is not None:
                    break

        if subcode is None:
            for field in ("error_subcode", "subcode"):
                subcode = safe_number(debug.get(field))
                if subcode is not None:
                    break

    result = PublishingError(
        stage=stage,
        http_status=response.status_code,
        api_code=code,
        api_subcode=subcode,
    )

    if upload_diagnostic:
        result.diagnostic_source = "upload_server"

        if result.category in ("unknown", "request_rejected"):
            result.category = "upload_server_rejection"
            result.explanation = (
                "Instagram upload server returned diagnostic "
                "information. Verify the remote container "
                "before attempting recovery."
            )

        result.args = (result.safe_message(),)

    return result


def failure_record(exc):
    """Convert an exception into a safe persistent record."""

    if isinstance(exc, PublishingError):
        return exc.as_record()

    return {
        "ok": False,
        "detail": (
            "Unexpected publishing error; "
            "verify remote status before retry"
        ),
        "category": "unknown",
        "retry_allowed": False,
        "requires_verification": True,
    }
