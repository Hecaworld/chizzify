"""How Chizzify talks to Gemini when Google is busy. Standard library only.

Google's text models sometimes answer "503 UNAVAILABLE: This model is currently experiencing high demand" or
"429 RESOURCE_EXHAUSTED". These are temporary and say nothing about your key. Instead of giving up after a few
quick tries, every text call goes through `call_with_fallback`, which

  * waits a little longer after each busy answer and tries the same model again,
  * then moves on to the next model in the chain,
  * skips models your key cannot use (not found / zero quota) without waiting,
  * stops straight away, with a clear message, when the key itself is rejected.

Settings (all optional, in chizzify.env):
    GEMINI_TEXT_MODEL="gemini-3.5-flash-lite"           first choice
    GEMINI_TEXT_FALLBACKS="gemini-2.5-flash,gemini-2.5-flash-lite,gemini-flash-latest"   comma list, tried in order
"""
import os
import random
import re
import time

DEFAULT_PRIMARY = "gemini-3.5-flash-lite"
DEFAULT_FALLBACKS = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest")
WAITS = (5, 12, 25)          # seconds to wait between tries of the same model (so 4 tries per model)


class GeminiUnavailable(RuntimeError):
    """Every model in the chain was busy, rate-limited or unavailable."""


class GeminiKeyError(RuntimeError):
    """Google rejected the API key itself (invalid, expired, restricted or disabled)."""


def model_chain() -> list[str]:
    primary = (os.environ.get("GEMINI_TEXT_MODEL") or DEFAULT_PRIMARY).strip()
    raw = os.environ.get("GEMINI_TEXT_FALLBACKS")
    fallbacks = DEFAULT_FALLBACKS if raw is None else tuple(x for x in re.split(r"[,\s]+", raw) if x)
    chain: list[str] = []
    for name in (primary, *fallbacks):
        name = name.strip().removeprefix("models/")
        if name and name not in chain:
            chain.append(name)
    return chain


def _status(exc: BaseException) -> int | None:
    for attr in ("code", "status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def classify(exc: BaseException) -> str:
    """'busy' (wait and retry), 'zero_quota' or 'missing' (skip this model), 'key' (stop), or 'other' (a real bug)."""
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    code = _status(exc)
    if any(s in low for s in ("api key not valid", "api_key_invalid", "api key expired", "api key was reported",
                              "api keys are not supported", "key has been disabled")) or code == 401:
        return "key"
    if code == 404 or "not_found" in low or "is not found" in low or "not supported for generatecontent" in low:
        return "missing"
    if code == 429 and re.search(r"limit:\s*0\b", low):
        return "zero_quota"
    if code in (429, 500, 502, 503, 504) or any(s in low for s in (
            "unavailable", "resource_exhausted", "deadline_exceeded", "high demand", "overloaded", "try again later",
            "timed out", "timeout", "connecterror", "connection reset", "connection aborted", "remoteprotocolerror",
            "temporarily", "internal error")):
        return "busy"
    if code == 403:
        return "key" if ("api key" in low or ("permission_denied" in low and "model" not in low)) else "missing"
    return "other"


def call_with_fallback(fn, *, chain: list[str] | None = None, waits=WAITS, log=print, sleep=time.sleep):
    """Calls fn(model_name) until one model answers. Returns whatever fn returns."""
    models = chain or model_chain()
    tried: list[str] = []
    last = ""
    for index, model in enumerate(models):
        for attempt in range(len(waits) + 1):
            try:
                return fn(model)
            except Exception as exc:                       # noqa: BLE001 - classified below
                kind = classify(exc)
                last = str(exc).replace("\n", " ")[:220]
                if kind == "key":
                    raise GeminiKeyError(
                        "Google rejected your Gemini API key (" + last[:140] + "). Open Setup, Gemini and Pexels, "
                        "and paste a fresh key.") from exc
                if kind == "other":
                    raise
                if kind in ("missing", "zero_quota"):
                    log(f"  Gemini model {model} is not available to this key ({'no free quota' if kind == 'zero_quota' else 'not found'}); trying the next one.")
                    break
                if attempt < len(waits):
                    delay = waits[attempt] + random.random() * 3
                    log(f"  Gemini is busy on {model} (try {attempt + 1} of {len(waits) + 1}); waiting {delay:.0f}s. {last[:90]}")
                    sleep(delay)
                    continue
                log(f"  {model} is still busy after {len(waits) + 1} tries." + ("  Switching model." if index + 1 < len(models) else ""))
        tried.append(model)
    raise GeminiUnavailable(
        "Gemini is too busy right now: Google reported high demand or unavailability on every model it tried "
        f"({', '.join(tried) or ', '.join(models)}). Nothing is wrong with your key. Wait a few minutes and make the video again. "
        "Last message from Google: " + (last[:120] or "none"))
