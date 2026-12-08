import os
import json
import time
import datetime
import requests
import envload
from publish_errors import PublishingError, from_response, failure_record
from publish_progress import checkpoint

GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v25.0")
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
TIKTOK_TOKEN_FILE = "tiktok_token.json"
SOCIAL_LOG = os.path.join("logs", "social_posts.log")

# Any env var still set to this placeholder is treated as "not configured".
PLACEHOLDER = "12345"


def log_social(topic_title: str, platform: str, ok: bool, detail: str) -> None:
    """Append one JSON line per attempt to logs/social_posts.log."""
    try:
        os.makedirs("logs", exist_ok=True)
        line = {"time": datetime.datetime.now().isoformat(timespec="seconds"),
                "title": topic_title, "platform": platform, "ok": ok, "detail": detail}
        with open(SOCIAL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"  (could not write social log: {e})")


def _check(resp: requests.Response, what: str) -> dict:
    if not resp.ok:
        raise from_response(resp, what)

    if not resp.content:
        return {}

    try:
        data = resp.json()
    except ValueError:
        raise PublishingError(
            what, http_status=resp.status_code
        ) from None

    if not isinstance(data, dict):
        raise PublishingError(
            what, http_status=resp.status_code
        )

    error = data.get("error")

    if error:
        tiktok_success = (
            what.startswith("TikTok ")
            and isinstance(error, dict)
            and error.get("code") == "ok"
        )

        if not tiktok_success:
            raise from_response(resp, what)

    return data


# ------------------------------------------------------------------ Facebook Reels
def post_facebook(video_path: str, caption: str) -> str:
    page_id = os.environ["FB_PAGE_ID"]
    token = os.environ["FB_PAGE_ACCESS_TOKEN"]
    size = os.path.getsize(video_path)

    start = _check(requests.post(f"{GRAPH}/{page_id}/video_reels",
                                 data={"upload_phase": "start", "access_token": token}, timeout=60),
                   "Facebook start")
    video_id, upload_url = start["video_id"], start["upload_url"]

    with open(video_path, "rb") as f:
        _check(requests.post(upload_url, data=f, timeout=600, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}),
            "Facebook upload")

    _check(requests.post(f"{GRAPH}/{page_id}/video_reels", timeout=60, data={
        "upload_phase": "finish", "video_id": video_id, "video_state": "PUBLISHED",
        "description": caption[:2000], "access_token": token}), "Facebook finish")
    return f"https://www.facebook.com/reel/{video_id}"


# ------------------------------------------------------------------ Facebook long video (landscape, not a Reel)
def post_facebook_video(video_path: str, title: str, description: str) -> str:
    """A regular Page video, for the long-form episode. Reels are for the short vertical one."""
    page_id = os.environ["FB_PAGE_ID"]
    token = os.environ["FB_PAGE_ACCESS_TOKEN"]
    with open(video_path, "rb") as f:
        resp = requests.post(f"https://graph-video.facebook.com/{GRAPH_VERSION}/{page_id}/videos", timeout=3600,
                             data={"title": title[:255], "description": description[:5000], "published": "true",
                                   "access_token": token},
                             files={"source": (os.path.basename(video_path), f, "video/mp4")})
    data = _check(resp, "Facebook video")
    return f"https://www.facebook.com/watch/?v={data.get('id', '')}"


def cross_post_long(video_path: str, title: str, description: str, only: list[str] | None = None) -> dict:
    """Long-form video: Facebook only (YouTube is uploaded by the caller). NEVER raises."""
    results = {}
    try:
        if "facebook" not in enabled_platforms(["facebook"] if only is None else only):
            return results
    except Exception as e:
        log_social(title, "facebook-long", False, f"setup crash: {failure_record(e)['detail']}")
        return results
    print("\n=== Posting the long video to facebook ===")
    try:
        detail = post_facebook_video(video_path, title, description)
        results["facebook_long"] = {"ok": True, "detail": detail}
        log_social(title, "facebook-long", True, detail)
        print(f"  facebook (long): OK ({detail})")
    except Exception as e:
        results["facebook_long"] = {"ok": False, "detail": failure_record(e)['detail']}
        log_social(title, "facebook-long", False, failure_record(e)["detail"])
        print(f"  facebook (long): FAILED, continuing. {failure_record(e)['detail']}")
    return results


# ------------------------------------------------------------------ Instagram Reels
def _instagram_check(response, stage):
    """Require a successful Instagram HTTP response."""
    if response.status_code != 200:
        raise from_response(response, stage)

    return _check(response, stage)


def _instagram_upload_uri(value):
    """Accept only the trusted HTTPS resumable upload host."""
    from urllib.parse import urlsplit

    if not isinstance(value, str) or not value:
        raise PublishingError("Instagram container")

    if any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise PublishingError("Instagram container")

    if chr(92) in value:
        raise PublishingError("Instagram container")

    try:
        parsed = urlsplit(value)

        trusted = (
            parsed.scheme == "https"
            and parsed.hostname == "rupload.facebook.com"
            and parsed.netloc.lower() == "rupload.facebook.com"
            and parsed.username is None
            and parsed.password is None
            and parsed.port is None
            and bool(parsed.path.strip("/"))
            and not parsed.fragment
        )
    except ValueError:
        trusted = False

    if not trusted:
        raise PublishingError("Instagram container")

    return value


def post_instagram(video_path: str, caption: str) -> str:
    from publish_progress import valid_id

    ig_id = valid_id(os.environ["IG_USER_ID"])

    token = (
        os.environ.get("IG_ACCESS_TOKEN")
        or os.environ["FB_PAGE_ACCESS_TOKEN"]
    )

    if token == PLACEHOLDER:
        token = os.environ["FB_PAGE_ACCESS_TOKEN"]

    if not ig_id or not token or token == PLACEHOLDER:
        raise PublishingError("Instagram container")

    size = os.path.getsize(video_path)

    if size <= 0:
        raise PublishingError("Instagram upload")

    container = _instagram_check(
        requests.post(
            f"{GRAPH}/{ig_id}/media",
            timeout=60,
            allow_redirects=False,
            data={
                "media_type": "REELS",
                "upload_type": "resumable",
                "caption": caption[:2200],
                "access_token": token,
            },
        ),
        "Instagram container",
    )

    container_id = valid_id(container.get("id"))

    if not container_id:
        raise PublishingError("Instagram container")

    checkpoint(
        "container_created",
        container_id=container_id,
    )

    upload_uri = _instagram_upload_uri(
        container.get("uri")
    )

    with open(video_path, "rb") as f:
        uploaded = _instagram_check(
            requests.post(
                upload_uri,
                data=f,
                timeout=600,
                allow_redirects=False,
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(size),
                },
            ),
            "Instagram upload",
        )

    if uploaded.get("success") is not True:
        raise PublishingError(
            "Instagram upload",
            http_status=200,
        )

    checkpoint(
        "video_uploaded",
        container_id=container_id,
    )

    for _ in range(40):
        status = _instagram_check(
            requests.get(
                f"{GRAPH}/{container_id}",
                timeout=30,
                allow_redirects=False,
                params={
                    "fields": "status_code",
                    "access_token": token,
                },
            ),
            "Instagram status",
        )

        code = status.get("status_code")

        checkpoint(
            "processing",
            container_id=container_id,
            status_code=code,
        )

        if code == "FINISHED":
            checkpoint(
                "ready_to_publish",
                container_id=container_id,
                status_code=code,
            )
            break

        if code != "IN_PROGRESS":
            raise PublishingError("Instagram processing")

        time.sleep(10)

    else:
        raise PublishingError("Instagram processing")

    checkpoint(
        "publish_requested",
        container_id=container_id,
    )

    published = _instagram_check(
        requests.post(
            f"{GRAPH}/{ig_id}/media_publish",
            timeout=60,
            allow_redirects=False,
            data={
                "creation_id": container_id,
                "access_token": token,
            },
        ),
        "Instagram publish",
    )

    media_id = valid_id(published.get("id"))

    if not media_id:
        raise PublishingError(
            "Instagram publish",
            http_status=200,
        )

    checkpoint(
        "published",
        container_id=container_id,
        media_id=media_id,
    )

    return f"instagram_media_id:{media_id}"


# ------------------------------------------------------------------ TikTok
def _tiktok_access_token() -> str:
    """Refresh the access token and persist the (possibly rotated) refresh token."""
    refresh = None
    if os.path.exists(TIKTOK_TOKEN_FILE):
        with open(TIKTOK_TOKEN_FILE) as f:
            refresh = json.load(f).get("refresh_token")
    refresh = refresh or os.environ["TIKTOK_REFRESH_TOKEN"]

    data = _check(requests.post("https://open.tiktokapis.com/v2/oauth/token/", timeout=30, data={
        "client_key": os.environ["TIKTOK_CLIENT_KEY"],
        "client_secret": os.environ["TIKTOK_CLIENT_SECRET"],
        "grant_type": "refresh_token", "refresh_token": refresh}), "TikTok token refresh")
    if "access_token" not in data:
        raise RuntimeError(f"TikTok token refresh rejected: {str(data)[:200]}")
    with open(TIKTOK_TOKEN_FILE, "w") as f:
        json.dump({"refresh_token": data.get("refresh_token", refresh)}, f)
    return data["access_token"]


def post_tiktok(video_path: str, title: str) -> str:
    token = _tiktok_access_token()
    size = os.path.getsize(video_path)
    if size > 64 * 1024 * 1024:
        raise RuntimeError("Video over 64MB; add chunked upload for TikTok.")

    init = _check(requests.post(
        "https://open.tiktokapis.com/v2/post/publish/video/init/", timeout=60,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
        json={
            "post_info": {
                "title": title[:2200],
                # Unaudited apps are restricted to SELF_ONLY. Change after TikTok approves your app.
                "privacy_level": os.environ.get("TIKTOK_PRIVACY", "SELF_ONLY"),
                "disable_duet": False, "disable_comment": False, "disable_stitch": False,
            },
            "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                            "chunk_size": size, "total_chunk_count": 1},
        }), "TikTok init")
    if init.get("error", {}).get("code", "ok") != "ok":
        raise PublishingError("TikTok init")
    publish_id, upload_url = init["data"]["publish_id"], init["data"]["upload_url"]

    with open(video_path, "rb") as f:
        _check(requests.put(upload_url, data=f, timeout=600, headers={
            "Content-Type": "video/mp4", "Content-Length": str(size),
            "Content-Range": f"bytes 0-{size - 1}/{size}"}), "TikTok upload")
    return f"tiktok_publish_id:{publish_id}"


# ------------------------------------------------------------------ X (Twitter)
def post_x(video_path: str, text: str) -> str:
    import tweepy  # pip install tweepy
    ck, cs = os.environ["X_API_KEY"], os.environ["X_API_SECRET"]
    at, ats = os.environ["X_ACCESS_TOKEN"], os.environ["X_ACCESS_SECRET"]

    api = tweepy.API(tweepy.OAuth1UserHandler(ck, cs, at, ats))
    media = api.media_upload(video_path, media_category="tweet_video",
                             chunked=True, wait_for_async_finalize=True)
    client = tweepy.Client(consumer_key=ck, consumer_secret=cs, access_token=at, access_token_secret=ats)
    resp = client.create_tweet(text=text, media_ids=[media.media_id])
    return f"https://x.com/i/status/{resp.data['id']}"


# ------------------------------------------------------------------ registry
def _x_text(title: str, url: str | None, hashtags: list[str]) -> str:
    tags = " ".join(hashtags[:3])
    text = f"{title}\n\n{tags}".strip()
    return text[:280]


PLATFORMS = {
    # name: (required env vars, function)
    "facebook":  (("FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN"), post_facebook),
    "instagram": (("IG_USER_ID", "FB_PAGE_ACCESS_TOKEN"), post_instagram),
    "tiktok":    (("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"), post_tiktok),
    "x":         (("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"), post_x),
}


def _is_set(var: str) -> bool:
    val = (os.environ.get(var) or "").strip()
    return envload.configured_value(val)


def enabled_platforms(only: list[str] | None = None) -> list[str]:
    """A platform is enabled when all its env vars are set to something other than the 12345 placeholder."""
    names = only if only is not None else list(PLATFORMS)
    out = []
    for n in names:
        if n not in PLATFORMS:
            print(f"  Unknown platform '{n}' ignored.")
            continue
        needs = PLATFORMS[n][0]
        if n == "instagram":
            configured = (
                _is_set("IG_USER_ID")
                and (
                    _is_set("IG_ACCESS_TOKEN")
                    or _is_set("FB_PAGE_ACCESS_TOKEN")
                )
            )
        else:
            configured = all(_is_set(v) for v in needs)

        if configured:
            out.append(n)
        elif only:
            print(f"  Platform '{n}' requested but its keys are missing or still 12345; skipping.")
    return out


def cross_post(video_path: str, title: str, description: str, hashtags: list[str],
               youtube_url: str | None, only: list[str] | None = None) -> dict:
    """Post to every configured platform. NEVER raises: returns {platform: {'ok': bool, 'detail': str}}."""
    results = {}
    try:
        tag_str = " ".join(hashtags[:15])
        long_caption = f"{title}\n\n{description}\n\n{tag_str}".strip()
        short_caption = f"{title} {' '.join(hashtags[:8])}".strip()
        platforms = enabled_platforms(only)
    except Exception as e:
        log_social(title, "all", False, f"setup crash: {failure_record(e)['detail']}")
        return results

    for name in platforms:
        print(f"\n=== Posting to {name} ===")
        try:
            if name in ("facebook", "instagram"):
                detail = PLATFORMS[name][1](video_path, long_caption)
            elif name == "tiktok":
                detail = PLATFORMS[name][1](video_path, short_caption)
            elif name == "x":
                detail = PLATFORMS[name][1](video_path, _x_text(title, youtube_url, hashtags))
            else:
                continue
            results[name] = {"ok": True, "detail": detail}
            log_social(title, name, True, detail)
            print(f"  {name}: OK ({detail})")
        except Exception as e:
            results[name] = {"ok": False, "detail": failure_record(e)['detail']}
            log_social(title, name, False, failure_record(e)["detail"])
            print(f"  {name}: FAILED, continuing. {failure_record(e)['detail']}")
    return results
