import os
import json
import time
import datetime
import requests
import envload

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
        raise RuntimeError(f"{what} failed: HTTP {resp.status_code} {resp.text[:300]}")
    return resp.json() if resp.content else {}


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
        if "facebook" not in enabled_platforms(only or ["facebook"]):
            return results
    except Exception as e:
        log_social(title, "facebook-long", False, f"setup crash: {str(e)[:300]}")
        return results
    print("\n=== Posting the long video to facebook ===")
    try:
        detail = post_facebook_video(video_path, title, description)
        results["facebook_long"] = {"ok": True, "detail": detail}
        log_social(title, "facebook-long", True, detail)
        print(f"  facebook (long): OK ({detail})")
    except Exception as e:
        results["facebook_long"] = {"ok": False, "detail": str(e)[:300]}
        log_social(title, "facebook-long", False, str(e)[:300])
        print(f"  facebook (long): FAILED, continuing. {str(e)[:300]}")
    return results


# ------------------------------------------------------------------ Instagram Reels
def post_instagram(video_path: str, caption: str) -> str:
    ig_id = os.environ["IG_USER_ID"]
    token = os.environ.get("IG_ACCESS_TOKEN") or os.environ["FB_PAGE_ACCESS_TOKEN"]
    if token == PLACEHOLDER:
        token = os.environ["FB_PAGE_ACCESS_TOKEN"]
    size = os.path.getsize(video_path)

    # Resumable upload, so the video does not need to be hosted at a public URL.
    container = _check(requests.post(f"{GRAPH}/{ig_id}/media", timeout=60, data={
        "media_type": "REELS", "upload_type": "resumable",
        "caption": caption[:2200], "access_token": token}), "Instagram container")
    container_id, upload_uri = container["id"], container["uri"]

    with open(video_path, "rb") as f:
        _check(requests.post(upload_uri, data=f, timeout=600, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}),
            "Instagram upload")

    for _ in range(40):  # wait up to ~6 min for processing
        st = _check(requests.get(f"{GRAPH}/{container_id}", timeout=30, params={
            "fields": "status_code", "access_token": token}), "Instagram status")
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing ended with {code}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram processing timed out")

    pub = _check(requests.post(f"{GRAPH}/{ig_id}/media_publish", timeout=60, data={
        "creation_id": container_id, "access_token": token}), "Instagram publish")
    return f"instagram_media_id:{pub['id']}"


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
        raise RuntimeError(f"TikTok init error: {init['error']}")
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
    names = only if only else list(PLATFORMS)
    out = []
    for n in names:
        if n not in PLATFORMS:
            print(f"  Unknown platform '{n}' ignored.")
            continue
        needs = PLATFORMS[n][0]
        if all(_is_set(v) for v in needs):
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
        log_social(title, "all", False, f"setup crash: {str(e)[:300]}")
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
            results[name] = {"ok": False, "detail": str(e)[:300]}
            log_social(title, name, False, str(e)[:300])
            print(f"  {name}: FAILED, continuing. {str(e)[:300]}")
    return results
