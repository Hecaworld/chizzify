#!/usr/bin/env python3
"""
Local keys wizard for Chizzify: Gemini, Pexels, YouTube, Facebook and Instagram.

    python src/setup_keys.py

Opens a page on http://127.0.0.1:8765 (this computer only). Each section links to the page where
you create the key, checks what you paste, and then updates your env file IN PLACE: existing lines
for these keys are replaced where they are, missing ones are appended, and every other line
(comments, other keys, blank lines) is left exactly as it was. A timestamped backup is made first.
Nothing leaves your computer except calls to Meta, Google, Gemini and Pexels.
"""
import argparse
import base64
import datetime
import glob
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import requests

GRAPH_VERSION = "v25.0"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import envload   # same keys-file location rules as every other script
import accounts
import base64
import binascii
import books
import captions
import jobs
import niches
import quota
import store
import install_tick
import setup_controls
import gemini_models
import progress

ENV_FILE = envload.env_path()
ROOT = envload.ROOT   # project folder
REQUIRED_SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts",
                   "instagram_basic", "instagram_content_publish"]
EXPLORER_SCOPES = REQUIRED_SCOPES + ["business_management"]
YT_SCOPE = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/youtube.force-ssl"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"

TAB_KEYS = {
    "accounts": [],
    "keys": ["GEMINI_API_KEY", "PEXELS_API_KEY"],
    "youtube": ["YOUTUBE_API_KEY", "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"],
    "meta": ["META_APP_ID", "META_APP_SECRET", "FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN", "IG_USER_ID", "IG_ACCESS_TOKEN", "META_GRAPH_VERSION"],
    "onboarding": [],
    "schedule": [],
    "topics": [],
    "look": [],
    "create": [],
    "recovery": [],
}
ALL_KEYS = [k for ks in TAB_KEYS.values() for k in ks]
PLAIN_KEYS = {"META_APP_ID", "FB_PAGE_ID", "IG_USER_ID", "META_GRAPH_VERSION"}      # shown in full; everything else is shortened
SINGLE_KEYS = {"GEMINI_API_KEY", "PEXELS_API_KEY", "YOUTUBE_API_KEY"}  # saved one at a time from a card
SETUP_TOKEN = secrets.token_urlsafe(24)   # the page must send this with every request (blocks other websites)

STATE = {"port": 0, "app_id": "", "app_name": "", "app_secret": "", "long_token": "", "pages": {},
         "secrets": set(), "verified": None, "yt": None}
LOCK = threading.Lock()


class UserError(Exception):
    """A problem the person can fix; the message is shown on the page."""

    def __init__(self, message, can_force=False):
        super().__init__(message)
        self.can_force = can_force


# ----------------------------------------------------------------------------- helpers
def scrub(text: str) -> str:
    for s in STATE["secrets"]:
        if s and s in text:
            text = text.replace(s, "***")
    return text


def mask(value: str) -> str:
    return value if len(value) <= 8 else value[:4] + "…" + value[-4:]


def show(key: str, value: str) -> str:
    return value if key in PLAIN_KEYS or not value else mask(value)


def check_value(value: str) -> str:
    value = (value or "").strip()
    if not value:
        raise UserError("Paste the value first.")
    if re.search(r"[\s\"'\\$`]", value):
        raise UserError("That value has spaces or quote characters in it. Copy only the key itself.")
    return value


def graph(path: str, params: dict | None = None) -> dict:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{path.lstrip('/')}"
    try:
        r = requests.get(url, params=params, timeout=30)
    except requests.RequestException as e:
        raise UserError("Could not reach graph.facebook.com: " + scrub(str(e))[:200])
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or "error" in data:
        msg = (data.get("error") or {}).get("message") or f"HTTP {r.status_code}"
        raise UserError(scrub(msg))
    return data


def app_token() -> str:
    return f"{STATE['app_id']}|{STATE['app_secret']}"


def debug_token(token: str) -> dict:
    return graph("debug_token", {"input_token": token, "access_token": app_token()}).get("data", {})


def fetch_pages(user_token: str) -> list[dict]:
    full = "name,id,access_token,instagram_business_account{id,username},connected_instagram_account{id,username}"
    basic = "name,id,access_token,instagram_business_account,connected_instagram_account"
    try:
        first = graph("me/accounts", {"fields": full, "limit": 100, "access_token": user_token})
    except UserError:
        first = graph("me/accounts", {"fields": basic, "limit": 100, "access_token": user_token})
    raw, nxt = list(first.get("data", [])), (first.get("paging") or {}).get("next")
    for _ in range(5):
        if not nxt:
            break
        try:
            more = requests.get(nxt, timeout=30).json()
        except Exception:
            break
        raw += more.get("data", [])
        nxt = (more.get("paging") or {}).get("next")
    pages = []
    for p in raw:
        if not p.get("access_token"):
            continue
        ig = p.get("instagram_business_account") or p.get("connected_instagram_account") or {}
        pages.append({"id": str(p["id"]), "name": p.get("name", ""), "token": p["access_token"],
                      "ig_id": str(ig.get("id", "")), "ig_username": ig.get("username", "")})
    return pages


# ----------------------------------------------------------------------------- env file
# group 1 = leading space and optional "export ", group 2 = key name, group 3 = value
ENV_LINE = re.compile(r"^(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def read_env(path: str) -> dict:
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for ln in f:
                m = ENV_LINE.match(ln.rstrip("\r\n"))
                if m and not ln.lstrip().startswith("#"):
                    out[m.group(2)] = envload.split_value(m.group(3))[0]
    return out


def update_env(path: str, updates: dict, header: str = "") -> str | None:
    """Update-or-append. Lines for keys in `updates` are replaced where they stand (keeping any `export `);
    keys not in the file are appended under `header`; all other lines are untouched. Returns the backup path."""
    lines, backup = [], None
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
        backup = f"{path}.bak-{datetime.datetime.now():%Y%m%d-%H%M%S}"
        shutil.copy2(path, backup)
        os.chmod(backup, 0o600)
        for old in sorted(glob.glob(path + ".bak-*"))[:-10]:   # keep the 10 newest backups
            os.remove(old)
    seen, out = set(), []
    for ln in lines:
        m = ENV_LINE.match(ln)
        if m and m.group(2) in updates and not ln.lstrip().startswith("#"):
            note = envload.split_value(m.group(3))[1]
            out.append(f'{m.group(1)}{m.group(2)}="{updates[m.group(2)]}"' + (f"  {note}" if note else ""))
            seen.add(m.group(2))
        else:
            out.append(ln)
    missing = [k for k in updates if k not in seen]
    if missing:
        if out and out[-1].strip():
            out.append("")
        if header:
            out.append(header)
        out += [f'{k}="{updates[k]}"' for k in missing]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(path, 0o600)
    return backup


def write_env(updates: dict, header: str) -> dict:
    try:
        backup = update_env(ENV_FILE, updates, header)
    except OSError as e:
        raise UserError(f"Could not write {ENV_FILE}: {e}")
    for key, value in updates.items():         # keep this running page in step with the file
        os.environ[key] = value
        envload.FROM_FILE.add(key)
    return {"path": ENV_FILE, "backup": backup, "keys": list(updates)}


def find_client_file() -> str:
    for p in (os.path.join(ROOT, "client_secret.json"), os.path.join(os.getcwd(), "client_secret.json"),
              os.path.join(ROOT, "src", "client_secret.json")):
        if os.path.isfile(p):
            return os.path.normpath(p)
    return ""


def read_client_file(path: str) -> tuple[str, str]:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        block = data.get("installed") or {}
        return block["client_id"], block["client_secret"]
    except (OSError, ValueError, KeyError):
        raise UserError(f"Could not read a client ID and secret from {path}.")


# ----------------------------------------------------------------------------- key checks
def _short(r) -> str:
    try:
        return (r.json().get("error") or {}).get("message", "")[:160] or f"HTTP {r.status_code}"
    except ValueError:
        return f"HTTP {r.status_code}"


def validate_key(name: str, value: str) -> tuple[str, str]:
    """Returns (verdict, note): verdict is 'valid', 'invalid' or 'unknown'."""
    try:
        if name == "GEMINI_API_KEY":
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                             headers={"x-goog-api-key": value}, params={"pageSize": 1}, timeout=20)
            if r.status_code == 200:
                return "valid", "Google accepted the key."
            if r.status_code in (400, 401, 403):
                return "invalid", scrub(_short(r))
        elif name == "PEXELS_API_KEY":
            r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": value},
                             params={"query": "nature", "per_page": 1}, timeout=20)
            if r.status_code == 200:
                return "valid", "Pexels accepted the key."
            if r.status_code in (401, 403):
                return "invalid", "Pexels rejected that key."
        elif name == "YOUTUBE_API_KEY":
            r = requests.get("https://www.googleapis.com/youtube/v3/videos",
                             params={"part": "id", "chart": "mostPopular", "maxResults": 1, "regionCode": "US",
                                     "key": value}, timeout=20)
            if r.status_code == 200:
                return "valid", "Google accepted the key."
            if r.status_code in (400, 403):
                return "invalid", scrub(_short(r)) + " If the message says the API is disabled, enable YouTube Data API v3 first."
        else:
            return "unknown", ""
        return "unknown", f"It could not be checked right now ({scrub(_short(r))})."
    except requests.RequestException as e:
        return "unknown", "It could not be checked right now: " + scrub(str(e))[:120]


# ----------------------------------------------------------------------------- API actions
def preview(key: str, value: str) -> str:
    """What the 'Your env file' panel shows: IDs in full, secrets shortened (first and last 4 characters)."""
    if key in PLAIN_KEYS:
        return value
    return mask(value) if len(value) >= 16 else "••••"


def api_status(_body):
    """Report the effective app configuration.

    The file on disk is read fresh on every call. Values that are only present in the running process
    environment (exported in the shell, or set from the active account profile) are used as a fallback, so the
    panel agrees with what a video job will actually use. Secrets are shortened, never sent in full.
    """
    path = os.path.abspath(ENV_FILE)
    saved = {}
    if os.path.isfile(path):
        try:
            saved = envload.parse(path)
        except (OSError, UnicodeDecodeError):
            saved = {}
    effective, source = dict(saved), {}
    for key in ALL_KEYS:
        if envload.configured_value(effective.get(key)):
            source[key] = "file"
        elif envload.configured_value(os.environ.get(key)):
            effective[key] = os.environ[key]
            source[key] = "environment"
    values = {k: preview(k, effective[k]) for k in ALL_KEYS if envload.configured_value(effective.get(k))}
    return {"ok": True, "env_file": path, "env_exists": os.path.isfile(path),
            "values": values, "source": source,
            "configured": {k: envload.configured_value(effective.get(k)) for k in ALL_KEYS},
            "client_file": find_client_file(),
            "env_client": bool(envload.configured_value(effective.get("YOUTUBE_CLIENT_ID")) and
                               envload.configured_value(effective.get("YOUTUBE_CLIENT_SECRET")))}


def api_key(body):
    name = body.get("name")
    if name not in SINGLE_KEYS:
        raise UserError("Unknown key.")
    value = check_value(body.get("value"))
    STATE["secrets"].add(value)
    verdict, note = validate_key(name, value)
    if verdict == "invalid" and not body.get("force"):
        raise UserError("The service rejected that key: " + note, can_force=True)
    write = write_env({name: value}, "# ---- written by setup_keys.py ----")
    msg = note if verdict == "valid" else (
        "Saved, but it was not confirmed. " + note if verdict == "unknown" else "Saved without a successful check.")
    return {"ok": True, "verdict": verdict, "note": msg, "masked": mask(value), **write}


def api_gemini_check(_body):
    """Asks each text model in the chain one tiny question, so 'it will not generate' becomes a clear answer."""
    from concurrent.futures import ThreadPoolExecutor
    env = read_env(ENV_FILE)
    key = env.get("GEMINI_API_KEY") if envload.configured_value(env.get("GEMINI_API_KEY")) else os.environ.get("GEMINI_API_KEY", "")
    if not envload.configured_value(key):
        raise UserError("No Gemini key is saved yet. Paste it above and click Check and save first.")
    STATE["secrets"].add(key)
    chain = gemini_models.model_chain()

    def ask(model: str) -> dict:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                              json={"contents": [{"parts": [{"text": "Reply with the single word: ready"}]}],
                                    "generationConfig": {"temperature": 0, "maxOutputTokens": 16}}, timeout=20)
        except requests.RequestException as e:
            return {"model": model, "ok": False, "kind": "offline", "detail": "Could not reach Google: " + scrub(str(e))[:120]}
        if r.status_code == 200:
            return {"model": model, "ok": True, "kind": "ok", "detail": "Answered."}
        err = type("Err", (Exception,), {"code": r.status_code})(_short(r))
        kind = gemini_models.classify(err)
        detail = {"busy": "Google says this model is busy right now (temporary).",
                  "missing": "This model is not available to your key.",
                  "zero_quota": "Your key has no free quota for this model.",
                  "key": "Google rejected the key."}.get(kind, scrub(_short(r)))
        return {"model": model, "ok": False, "kind": kind, "detail": detail + (" (" + scrub(_short(r))[:100] + ")" if kind == "busy" else "")}

    with ThreadPoolExecutor(max_workers=len(chain)) as pool:
        results = list(pool.map(ask, chain))
    return {"ok": True, "models": results, "working": [m["model"] for m in results if m["ok"]],
            "key_rejected": any(m["kind"] == "key" for m in results),
            "offline": all(m["kind"] == "offline" for m in results)}


# ---- Meta
def api_app(body):
    app_id, secret = (body.get("app_id") or "").strip(), (body.get("app_secret") or "").strip()
    if not re.fullmatch(r"\d{8,20}", app_id):
        raise UserError("The App ID is a number of 15 or 16 digits. Copy it from App settings, then Basic.")
    if not secret:
        raise UserError("Paste the App secret too (click Show next to it in Meta's Basic settings).")
    secret = check_value(secret)
    with LOCK:
        STATE.update(app_id=app_id, app_secret=secret, long_token="", pages={}, verified=None)
        STATE["secrets"] |= {secret, f"{app_id}|{secret}"}
    try:
        info = graph(app_id, {"fields": "name", "access_token": f"{app_id}|{secret}"})
    except UserError:
        raise UserError("Meta rejected that App ID and secret. Use the main app's values from Basic settings, "
                        "not the Instagram app ID and secret.")
    STATE["app_name"] = info.get("name", app_id)
    return {"ok": True, "name": STATE["app_name"], "app_id": app_id}


def api_exchange(body):
    short = (body.get("token") or "").strip()
    if not STATE["app_id"]:
        raise UserError("Connect your app first (step 1).")
    if not short:
        raise UserError("Paste the token from the Graph API Explorer first.")
    STATE["secrets"].add(short)
    data = graph("oauth/access_token", {"grant_type": "fb_exchange_token", "client_id": STATE["app_id"],
                                        "client_secret": STATE["app_secret"], "fb_exchange_token": short})
    long_token = data.get("access_token")
    if not long_token:
        raise UserError("Meta did not return a long-lived token. Generate a fresh token in the Explorer and try again.")
    STATE["secrets"].add(long_token)
    scopes = set(debug_token(long_token).get("scopes") or [])
    missing = [s for s in REQUIRED_SCOPES if s not in scopes]
    if missing:
        raise UserError("That token is missing: " + ", ".join(missing) + ". Add them in the Explorer, "
                        "click Generate Access Token again, and paste the new token.")
    pages = fetch_pages(long_token)
    if not pages:
        raise UserError("No Pages came back. In the Meta pop-up, tick your Page and Instagram account, generate "
                        "the token again, and make sure business_management is in the list.")
    for p in pages:
        STATE["secrets"].add(p["token"])
    with LOCK:
        STATE["long_token"] = long_token
        STATE["pages"] = {p["id"]: p for p in pages}
        STATE["verified"] = None
    days = round(int(data.get("expires_in") or 0) / 86400)
    return {"ok": True, "days": days or 60,
            "pages": [{"id": p["id"], "name": p["name"], "ig_id": p["ig_id"], "ig_username": p["ig_username"]}
                      for p in pages]}


def meta_updates(page: dict, ig_ok: bool) -> dict:
    vals = {"META_APP_ID": STATE["app_id"], "META_APP_SECRET": STATE["app_secret"],
            "FB_PAGE_ID": page["id"], "FB_PAGE_ACCESS_TOKEN": page["token"],
            "IG_USER_ID": page["ig_id"] if ig_ok else "12345", "META_GRAPH_VERSION": GRAPH_VERSION}
    # Only keep a separate Instagram token in step if the file already has one; otherwise leave that line alone.
    if read_env(ENV_FILE).get("IG_ACCESS_TOKEN", "") not in ("", "12345"):
        vals["IG_ACCESS_TOKEN"] = page["token"]
    return vals


def api_verify(body):
    page = STATE["pages"].get(str(body.get("page_id")))
    if not page:
        raise UserError("Pick one of the Pages from step 3.")
    dbg = debug_token(page["token"])
    scopes = set(dbg.get("scopes") or [])
    missing = [s for s in REQUIRED_SCOPES if s not in scopes]
    checks = []

    def add(label, ok, detail="", blocking=True):
        checks.append({"label": label, "ok": bool(ok), "detail": detail, "blocking": blocking})

    valid = bool(dbg.get("is_valid"))
    add("Token is valid", valid, "" if valid else (dbg.get("error") or {}).get("message", "Meta says this token is not valid."))
    pid = str(dbg.get("profile_id") or "")
    add("Token belongs to this Page", dbg.get("type") == "PAGE" and (not pid or pid == page["id"]), page["name"])
    add("Issued by your app", str(dbg.get("app_id")) == STATE["app_id"], STATE["app_name"])
    exp = dbg.get("expires_at") or 0
    add("Token does not expire", exp == 0, "" if exp == 0 else
        "Expires " + datetime.datetime.fromtimestamp(exp).strftime("%Y-%m-%d"), blocking=False)
    add("Posting permissions granted", not missing,
        ("Missing: " + ", ".join(missing)) if missing else "pages_manage_posts and instagram_content_publish included")
    ig_ok = False
    if page["ig_id"]:
        try:
            info = graph(page["ig_id"], {"fields": "username", "access_token": page["token"]})
            ig_ok = True
            add("Instagram account reachable", True, "@" + info.get("username", page["ig_username"]), blocking=False)
        except UserError as e:
            add("Instagram account reachable", False, str(e), blocking=False)
    else:
        add("Instagram account linked", False,
            "No Instagram account is linked to this Page, so only Facebook will post.", blocking=False)
    can_save = not any(not c["ok"] and c["blocking"] for c in checks)
    STATE["verified"] = {"page_id": page["id"], "ok": can_save, "ig_ok": ig_ok}
    pending = {k: show(k, v) for k, v in meta_updates(page, ig_ok).items()}
    return {"ok": True, "checks": checks, "can_save": can_save, "pending": pending}


def api_save(_body):
    v = STATE.get("verified")
    if not v or not v["ok"]:
        raise UserError("Verify a Page first (step 4).")
    page = STATE["pages"][v["page_id"]]
    values = meta_updates(page, v["ig_ok"])
    if multi.active(): multi.add(values, {"facebook":page["name"],"instagram":page.get("ig_username", "")})
    return {"ok": True, **write_env(values,
                                    "# ---- Facebook + Instagram (Meta), written by setup_keys.py ----")}


# ---- YouTube sign-in (Google OAuth for installed apps, loopback redirect + PKCE)
def api_yt_start(body):
    source = body.get("source") or "manual"
    if source == "file":
        path = find_client_file()
        if not path:
            raise UserError("No client_secret.json was found. Enter the client ID and secret instead.")
        cid, csec = read_client_file(path)
    elif source == "env":
        env = read_env(ENV_FILE)
        cid, csec = env.get("YOUTUBE_CLIENT_ID", ""), env.get("YOUTUBE_CLIENT_SECRET", "")
    else:
        cid, csec = (body.get("client_id") or "").strip(), (body.get("client_secret") or "").strip()
    if not re.fullmatch(r'[A-Za-z0-9._-]+\.apps\.googleusercontent\.com', cid) or not re.fullmatch(r'[A-Za-z0-9_-]+', csec):
        raise UserError("That does not look like an OAuth client. The ID ends in .apps.googleusercontent.com, "
                        "and you also need the client secret.")
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    yt = {"client_id": cid, "client_secret": csec, "state": secrets.token_urlsafe(16), "verifier": verifier,
          "refresh": "", "scope": "", "error": ""}
    with LOCK:
        STATE["yt"] = yt
        STATE["secrets"] |= {csec, verifier}
    url = GOOGLE_AUTH + "?" + urlencode({
        "client_id": cid, "redirect_uri": f"http://127.0.0.1:{STATE['port']}/oauth/google", "response_type": "code",
        "scope": YT_SCOPE, "access_type": "offline", "prompt": "consent select_account", "state": yt["state"],
        "code_challenge": challenge, "code_challenge_method": "S256"})
    return {"ok": True, "auth_url": url}


def finish_google_signin(query: str) -> str:
    """Called when Google sends the browser back to us. Returns the message for the little confirmation page."""
    yt, params = STATE.get("yt"), parse_qs(query)
    state = (params.get("state") or [""])[0]
    if not yt or not yt["state"] or not hmac.compare_digest(state, yt["state"]):
        return "This sign-in did not start from the setup page. Close this tab and start again there."
    yt["state"] = ""
    if "error" in params:
        yt["error"] = "Google said: " + params["error"][0]
        return yt["error"] + ". You can close this tab and read the message on the setup page."
    try:
        r = requests.post(GOOGLE_TOKEN, timeout=30, data={
            "code": (params.get("code") or [""])[0], "client_id": yt["client_id"], "client_secret": yt["client_secret"],
            "redirect_uri": f"http://127.0.0.1:{STATE['port']}/oauth/google", "grant_type": "authorization_code",
            "code_verifier": yt["verifier"]})
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        yt["error"] = "Could not finish the Google sign-in: " + scrub(str(e))[:160]
        return yt["error"]
    if not data.get("refresh_token"):
        yt["error"] = scrub(data.get("error_description") or data.get("error") or "Google did not return a refresh token.")
        return yt["error"] + " Close this tab and try again on the setup page."
    STATE["secrets"].add(data["refresh_token"])
    yt["refresh"], yt["scope"] = data["refresh_token"], data.get("scope", "")
    return "Connected. You can close this tab and go back to the setup page."


def api_yt_status(_body):
    yt = STATE.get("yt")
    if not yt:
        return {"ok": True, "connected": False, "error": ""}
    out = {"ok": True, "connected": bool(yt["refresh"]), "error": yt["error"]}
    if yt["refresh"]:
        granted = yt.get("scope", "")
        out["missing"] = [label for needle, label in (("youtube.upload", "upload videos"), ("youtube.force-ssl", "manage playlists"),
                                                     ("youtube.readonly", "read your channel")) if needle not in granted]
        out["pending"] = {"YOUTUBE_CLIENT_ID": mask(yt["client_id"]), "YOUTUBE_CLIENT_SECRET": mask(yt["client_secret"]),
                          "YOUTUBE_REFRESH_TOKEN": mask(yt["refresh"])}
    return out


def api_yt_save(_body):
    yt = STATE.get("yt")
    if not yt or not yt["refresh"]:
        raise UserError("Sign in with Google first.")
    if "youtube.upload" not in yt["scope"]:
        raise UserError("Google did not grant permission to upload videos. Sign in again and tick the upload permission.")
    channels = api_connect_google_channels({})["channels"]
    if len(channels) != 1:
        raise UserError("Use Accounts & Channels to select your YouTube destination.")
    return api_connect_google_select({"channel_id": channels[0]["id"]})


# ---- guided end-to-end checklist
def installer_url():
    value = os.environ.get("CHIZZIFY_INSTALLER_URL", "")
    parsed = urlparse(value)
    if parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.port:
        return "http://127.0.0.1:" + str(parsed.port) + "/"
    return ""


def api_onboarding(_body):
    env = read_env(ENV_FILE)
    configured, _ = _configured()
    history = jobs.list_jobs(30)
    completed = [j for j in history if j.get("state") == "done" and j.get("result")]
    generated = any(j["result"].get("long") or j["result"].get("short") for j in completed)
    uploaded = any(v.get("ok") for j in completed for k, v in (j["result"].get("upload") or {}).items() if k.startswith("youtube_"))
    timer = install_tick.status()
    sched = store.load_schedule()
    steps = [
        {"title": "Save your Gemini key", "ok": envload.configured_value(env.get("GEMINI_API_KEY")), "tab": "keys", "detail": "Check and save your own key. Pexels is optional but recommended for stock images."},
        {"title": "Connect the intended YouTube channel", "ok": configured["youtube"], "tab": "youtube", "detail": "Use Desktop app OAuth, sign in and save. A trend API key alone cannot upload."},
        {"title": "Choose niche, topic list and creative direction", "ok": os.path.isfile(store.TOPIC_META), "tab": "topics", "detail": "Electronics and other niches are supported. Save series topics and the separate trending niche."},
        {"title": "Save appearance and sound", "ok": os.path.isfile(os.path.join(ROOT, "look.json")), "tab": "look", "detail": "Choose captions, font and audio levels, preview, then save."},
        {"title": "Generate and watch a first video", "ok": generated, "tab": "create", "detail": "Choose your niche and direction. Leave Upload unticked for a local cloud-generated test, then watch it."},
        {"title": "Make a YouTube test upload", "ok": uploaded, "tab": "create", "detail": "Choose YouTube only and private for the first upload. Confirm it in the intended channel. The checklist records API success, not a human playback review."},
        {"title": "Save schedule and start this folder’s timer", "ok": os.path.isfile(store.SCHEDULE_FILE) and any(sched[k]["enabled"] for k in ("series","parenting","trends","discover")) and timer["active"], "tab": "schedule", "detail": "Set local posting times, save, choose a unique suffix and install/start the timer. Automatic startup is available on Linux, macOS and Windows. Before-login operation requires native OS authorization. See STARTUP.md for instructions. Due jobs can run immediately."},
    ]
    return {"ok": True, "steps": steps, "complete": all(s["ok"] for s in steps), "installer_url": installer_url(), "configured": configured}


# ---- local setup controls
def api_timer_get(_body):
    return {"ok": True, "timer": install_tick.status(), "action": setup_controls.snapshot()}


def api_timer_save(body):
    try:
        setup_controls.save_timer(body.get("suffix", "1.5"), body.get("os"))
        return api_timer_get({})
    except (ValueError, OSError) as e:
        raise UserError(str(e))


def api_timer_action(body):
    try:
        return {"ok": True, "action": setup_controls.start(body.get("action"), body.get("os"))}
    except ValueError as e:
        raise UserError(str(e))


# ---- schedule and topic lists
def _schedule_payload() -> dict:
    sched, state = store.load_schedule(), store.load_scheduler_state()
    return {"ok": True, "schedule": sched, "estimate": store.estimate(sched), "quota": quota.status(),
            "last_tick": state.get("last_tick"), "today": state.get("ran", {}), "limits": store.LIMITS,
            "saved": os.path.exists(store.SCHEDULE_FILE), "margin": quota.margin(),
            "custom": [{"id": k, "label": store.TOPIC_LISTS[k]["label"]} for k in store.custom_ids()]}


def api_progress(_body):
    return progress.snapshot()


def api_schedule_get(_body):
    return _schedule_payload()


def api_schedule_save(body):
    data = dict(body.get("schedule") or {})
    current = store.load_schedule()
    for cid in store.custom_ids():                     # a page that does not mention a list must not switch it off
        data.setdefault(cid, current.get(cid))
    try:
        clean = store.validate_schedule(data)
    except ValueError as e:
        raise UserError(str(e))
    est = store.estimate(clean)
    if not est["fits"]:
        raise UserError(f"That plan needs {est['units']:,} YouTube uploads a day, and the limit is {est['limit']:,}. "
                        f"The plan also requests {est['searches']} searches (limit {est['search_limit']}). Lower the number of posts or searches.")
    store.save_schedule(clean)
    return _schedule_payload()


def _lists_payload() -> dict:
    return {"ok": True, "lists": [store.topic_status(k) for k in ("series", "parenting", "trends", "main", *store.custom_ids())]}


def _niche_payload() -> dict:
    niche, desc = store.get_default_niche("trends")
    return {"niche_options": niches.options(), "trends_niche": {"niche": niche, "description": desc}, "min_other": niches.MIN_OTHER_DESCRIPTION}


def api_topics_get(_body):
    store.ensure_default_series_list()
    return {**_lists_payload(), **_niche_payload()}


def api_topics_save(body):
    try:
        result = store.save_topic_list(str(body.get("kind")), str(body.get("text") or ""), str(body.get("mode") or "replace"),
                                       str(body.get("niche") or niches.DEFAULT), str(body.get("description") or ""))
        if body.get("apply_all") in (True, "true", 1):      # also give the topics already in the list this niche
            store.set_topic_niche([t for t, _ in store.read_list(str(body.get("kind")))],
                                  str(body.get("niche") or niches.DEFAULT), str(body.get("description") or ""), str(body.get("kind")))
            result["applied_all"] = True
    except ValueError as e:
        raise UserError(str(e))
    return {**_lists_payload(), **_niche_payload(), "saved": result}


def api_topics_default(_body):
    result = store.save_topic_list("series", books.default_list_text(), "replace", niches.DEFAULT, "")
    return {**_lists_payload(), **_niche_payload(), "saved": result}


def api_lists_create(body):
    try:
        made = store.create_list(str(body.get("name") or ""), str(body.get("niche") or niches.DEFAULT),
                                 str(body.get("description") or ""), str(body.get("text") or ""))
    except ValueError as e:
        raise UserError(str(e))
    made["scheduled"], made["schedule_error"] = None, ""
    plan = body.get("schedule")
    if isinstance(plan, dict) and plan.get("enabled"):          # posting times chosen in the same form
        try:
            current = store.load_schedule()
            current[made["id"]] = {"enabled": True, "times": list(plan.get("times") or []), "platforms": None}
            clean = store.validate_schedule(current)
            est = store.estimate(clean)
            if not est["fits"]:
                raise ValueError(f"That plan needs {est['units']:,} YouTube uploads a day and the limit is {est['limit']:,}.")
            store.save_schedule(clean)
            made["scheduled"] = clean[made["id"]]["times"]
        except ValueError as e:
            made["schedule_error"] = str(e)
    return {**_lists_payload(), **_niche_payload(), "created": made}


def api_lists_delete(body):
    try:
        gone = store.delete_list(str(body.get("kind") or ""))
    except ValueError as e:
        raise UserError(str(e))
    return {**_lists_payload(), **_niche_payload(), "deleted": gone}


def api_topics_items(body):
    kind = str(body.get("kind") or "series")
    try:
        items = store.list_items(kind)
    except ValueError as e:
        raise UserError(str(e))
    niche, desc = store.niche_for(items[-1]["topic"], kind) if items else store.get_default_niche(kind)
    defaults = {"niche": niche, "description": desc}
    return {"ok": True, "kind": kind, "items": items, "label": store.TOPIC_LISTS[kind]["label"], "defaults": defaults}


def api_topics_remove(body):
    try:
        result = store.remove_topic(str(body.get("kind") or ""), str(body.get("topic") or ""))
    except ValueError as e:
        raise UserError(str(e))
    return {**_lists_payload(), **_niche_payload(), "saved": result}


def api_trends_niche(body):
    try:
        niche, desc = store.set_default_niche("trends", str(body.get("niche") or niches.DEFAULT), str(body.get("description") or ""))
    except ValueError as e:
        raise UserError(str(e))
    return {"ok": True, **_niche_payload(), "label": niches.get(niche)["label"]}


# ---- look and sound
def _look_payload() -> dict:
    return {"ok": True, "look": captions.load_look(), "defaults": captions.default_look(), "fonts": captions.list_fonts(),
            "has_bgm": os.path.exists(captions.bgm_path()), "has_voice": captions.find_sample_voice() is not None,
            "has_ffmpeg": bool(shutil.which("ffmpeg"))}


def api_look_get(_body):
    return _look_payload()


def api_look_save(body):
    try:
        captions.save_look(body.get("look") or {})
    except ValueError as e:
        raise UserError(str(e))
    return _look_payload()


def api_look_preview(body):
    fmt = body.get("fmt")
    if fmt not in ("short", "long"):
        raise UserError("Unknown video type.")
    try:
        jpg = captions.render_preview(fmt, body.get("style") or {})
    except (ValueError, RuntimeError) as e:
        raise UserError(str(e))
    return {"ok": True, "image": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()}


def api_audio_preview(body):
    fmt = body.get("fmt") if body.get("fmt") in ("short", "long") else "short"
    try:
        mp3 = captions.render_mix_preview(body.get("audio") or {}, fmt)
    except (ValueError, RuntimeError) as e:
        raise UserError(str(e))
    return {"ok": True, "audio": "data:audio/mpeg;base64," + base64.b64encode(mp3).decode()}


def _decode(body) -> bytes:
    try:
        return base64.b64decode(str(body.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise UserError("That file could not be read. Try again.")


def api_font_upload(body):
    before = {f["file"] for f in captions.list_fonts()}
    try:
        name = captions.save_font(str(body.get("filename") or "font.ttf"), _decode(body))
    except ValueError as e:
        raise UserError(str(e))
    fonts = captions.list_fonts()
    family = next((f["family"] for f in fonts if f["file"] == name and f["file"] not in before), name)
    return {**_look_payload(), "family": family}


def api_bgm_upload(body):
    try:
        captions.save_bgm(_decode(body))
    except ValueError as e:
        raise UserError(str(e))
    return _look_payload()


# ---- make a video by hand
def _configured() -> tuple[dict, str]:
    env = read_env(ENV_FILE)
    ok = lambda k: envload.configured_value(env.get(k))
    selected = multi.selected()
    if selected is not None:
        return ({p:any(r['platform']==p for _,r in selected) for p in multi.FIELDS}, env.get('YOUTUBE_PRIVACY','private'))
    yt = ok("YOUTUBE_REFRESH_TOKEN") and ((ok("YOUTUBE_CLIENT_ID") and ok("YOUTUBE_CLIENT_SECRET")) or os.path.exists(os.path.join(ROOT, "client_secret.json")))
    return ({"youtube": yt, "facebook": ok("FB_PAGE_ID") and ok("FB_PAGE_ACCESS_TOKEN"), "instagram": ok("IG_USER_ID") and ok("FB_PAGE_ACCESS_TOKEN")},
            env.get("YOUTUBE_PRIVACY", "private"))


def api_make_options(_body):
    configured, privacy = _configured()
    return {"ok": True, "niche_options": niches.options(), "min_other": niches.MIN_OTHER_DESCRIPTION, "configured": configured,
            "privacy": privacy, "quota": quota.status(), "busy": store.run_lock_holder(), "jobs": jobs.list_jobs(),
            "limits": {"long_min": jobs.MIN_LONG_WORDS, "short_min": jobs.MIN_SHORT_WORDS, "short_max": jobs.MAX_SHORT_WORDS}}


def api_make_start(body):
    configured, privacy = _configured()
    raw = dict(body)
    if raw.get("privacy") not in jobs.PRIVACY:
        raw["privacy"] = privacy
    try:
        spec = jobs.validate_spec(raw, configured)
    except ValueError as e:
        raise UserError(str(e))
    job_id = jobs.new_job(spec)
    try:
        jobs.start(job_id)
    except OSError as e:
        raise UserError(f"Could not start the video job: {e}")
    return {"ok": True, "id": job_id}


def api_make_status(body):
    try:
        st = jobs.read_status(str(body.get("id") or ""))
    except ValueError as e:
        raise UserError(str(e))
    return {"ok": True, **st, "log": jobs.log_tail(st["id"])}


def api_make_cancel(body):
    try:
        st = jobs.cancel(str(body.get("id") or ""))
    except ValueError as e:
        raise UserError(str(e))
    return {"ok": True, **st, "log": jobs.log_tail(st["id"])}


ROUTE_LIMITS = {"/api/make/start": 100_000, "/api/topics/save": 300_000, "/api/fonts/upload": 12_000_000, "/api/bgm/upload": 35_000_000}


# ---- Direct publishing-account sign-in (first-time developer setup stays in its own tabs)
def api_google_developer_save(body):
    cid = str(body.get('client_id') or '').strip()
    secret = str(body.get('client_secret') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9._-]+\.apps\.googleusercontent\.com', cid) or not re.fullmatch(r'[A-Za-z0-9_-]+', secret):
        raise UserError('Import a valid Desktop OAuth client JSON.')
    write_env({'GOOGLE_DESKTOP_CLIENT_ID': cid, 'GOOGLE_DESKTOP_CLIENT_SECRET': secret}, '# ---- Standalone Google developer configuration ----')
    STATE['secrets'].add(secret)
    return {'ok': True}


def api_standalone_status(_body):
    cfg = read_env(ENV_FILE)
    return {'ok': True, 'google': all(envload.configured_value(cfg.get(k)) for k in ('GOOGLE_DESKTOP_CLIENT_ID','GOOGLE_DESKTOP_CLIENT_SECRET')) or all(envload.configured_value(cfg.get(k)) for k in ('YOUTUBE_CLIENT_ID','YOUTUBE_CLIENT_SECRET')) or bool(find_client_file()),
            'meta': all(envload.configured_value(cfg.get(k)) for k in ('META_APP_ID','META_APP_SECRET')),
            'meta_redirect': f'http://localhost:{STATE["port"]}/oauth/meta'}


def api_connect_google(_body):
    cfg = read_env(ENV_FILE)
    if all(envload.configured_value(cfg.get(k)) for k in ('GOOGLE_DESKTOP_CLIENT_ID', 'GOOGLE_DESKTOP_CLIENT_SECRET')):
        return api_yt_start({'source':'manual', 'client_id':cfg['GOOGLE_DESKTOP_CLIENT_ID'], 'client_secret':cfg['GOOGLE_DESKTOP_CLIENT_SECRET']})
    if all(envload.configured_value(cfg.get(k)) for k in ('YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET')):
        return api_yt_start({'source': 'env'})
    if find_client_file():
        return api_yt_start({'source': 'file'})
    raise UserError('One-time Google setup required. Import your Desktop OAuth JSON under Developer setup.')


def api_connect_google_channels(_body):
    yt = STATE.get('yt')
    if not yt or not yt.get('refresh'):
        raise UserError('Sign in with Google first.')
    if 'youtube.upload' not in yt.get('scope', ''):
        raise UserError('YouTube upload permission was not granted. Reconnect and allow upload access.')
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        credentials = Credentials(token=None, refresh_token=yt['refresh'],
            token_uri=GOOGLE_TOKEN, client_id=yt['client_id'], client_secret=yt['client_secret'])
        credentials.refresh(Request())
        response = requests.get('https://www.googleapis.com/youtube/v3/channels',
            params={'part':'snippet','mine':'true','maxResults':50},
            headers={'Authorization':'Bearer ' + credentials.token}, timeout=30)
        response.raise_for_status()
        items = response.json().get('items', [])
    except Exception as exc:
        raise UserError('Unable to load YouTube channels: ' + scrub(str(exc))[:180])
    return {'ok': True, 'channels': [{'id':x['id'], 'name':x.get('snippet',{}).get('title',x['id'])} for x in items]}


def api_connect_google_select(body):
    channel = str(body.get('channel_id') or '')
    channels = api_connect_google_channels({})['channels']
    selected = next((c for c in channels if c['id'] == channel), None)
    if not selected:
        raise UserError('Select an authorized YouTube channel.')
    yt = STATE['yt']
    values = {'YOUTUBE_CLIENT_ID': yt['client_id'], 'YOUTUBE_CLIENT_SECRET': yt['client_secret'],
              'YOUTUBE_REFRESH_TOKEN': yt['refresh'], 'YOUTUBE_CHANNEL_ID': channel}
    multi.add(values, {'youtube':selected['name']})
    synced = True
    saved = write_env(values, '# ---- Selected YouTube channel ----')
    STATE['selected_youtube_name'] = selected['name']
    return {'ok': True, 'name': selected['name'], 'profile_updated': synced, **saved}


def _meta_app_config():
    cfg = read_env(ENV_FILE)
    app_id = cfg.get('META_APP_ID') or cfg.get('FB_APP_ID') or ''
    secret = cfg.get('META_APP_SECRET') or cfg.get('FB_APP_SECRET') or ''
    if not envload.configured_value(app_id) or not envload.configured_value(secret):
        raise UserError('One-time Meta setup required. Open Facebook and Instagram setup and save META_APP_ID and META_APP_SECRET in chizzify.env. Afterwards, account sign-in uses these automatically.')
    if not re.fullmatch(r'\d{8,25}', app_id):
        raise UserError('Invalid Meta App ID in chizzify.env.')
    return app_id, secret


def api_meta_developer_save(body):
    app_id = str(body.get('app_id') or '').strip()
    app_secret = str(body.get('app_secret') or '').strip()
    if not re.fullmatch(r'\d{8,25}', app_id) or not re.fullmatch(r'[a-zA-Z0-9]{16,128}', app_secret):
        raise UserError('Enter a valid Meta App ID and App Secret.')
    write_env({'META_APP_ID':app_id, 'META_APP_SECRET':app_secret}, '# ---- Meta OAuth developer app (private) ----')
    STATE['secrets'].add(app_secret)
    return {'ok': True}


def api_connect_meta(_body):
    app_id, secret = _meta_app_config()
    state = secrets.token_urlsafe(32)
    with LOCK:
        STATE['meta_oauth'] = {'state': state, 'app_id': app_id, 'secret': secret, 'pages': [], 'error': '', 'ready': False}
        STATE['secrets'].add(secret)
    redirect = f'http://localhost:{STATE["port"]}/oauth/meta'
    url = 'https://www.facebook.com/' + GRAPH_VERSION + '/dialog/oauth?' + urlencode({
        'client_id': app_id, 'redirect_uri': redirect, 'state': state,
        'scope': ','.join(REQUIRED_SCOPES), 'response_type': 'code', 'auth_type': 'rerequest'})
    return {'ok': True, 'auth_url': url}


def finish_meta_signin(query):
    flow, params = STATE.get('meta_oauth'), parse_qs(query)
    if not flow or not flow.get('state') or not hmac.compare_digest((params.get('state') or [''])[0], flow.get('state') or ''):
        return 'Invalid or expired Facebook sign-in. Start again from Accounts & Channels.'
    flow['state'] = ''
    if params.get('error'):
        flow['error'] = params.get('error_description', params['error'])[0]
        return 'Facebook sign-in was cancelled or denied. Return to Chizzify.'
    code = (params.get('code') or [''])[0]
    if not code:
        flow['error'] = 'Facebook did not return an authorization code.'
        return flow['error']
    try:
        redirect = f'http://localhost:{STATE["port"]}/oauth/meta'
        data = graph('oauth/access_token', {'client_id':flow['app_id'], 'client_secret':flow['secret'],
            'redirect_uri':redirect, 'code':code})
        short = data['access_token']
        STATE['secrets'].add(short)
        extended = graph('oauth/access_token', {'grant_type':'fb_exchange_token',
            'client_id':flow['app_id'], 'client_secret':flow['secret'], 'fb_exchange_token':short})
        long_token = extended['access_token']
        STATE['secrets'].add(long_token)
        pages = fetch_pages(long_token)
        flow['pages'] = pages
        flow['ready'] = True
        STATE['secrets'].update([short, long_token] + [x['token'] for x in pages])
    except (UserError, KeyError, requests.RequestException) as exc:
        flow['error'] = scrub(str(exc))[:220]
        return 'Facebook connection failed: ' + flow['error']
    return 'Facebook connected. Return to Chizzify and select your Page.'


def api_connect_meta_pages(_body):
    flow = STATE.get('meta_oauth') or {}
    return {'ok': True, 'ready': bool(flow.get('ready')), 'error': flow.get('error',''),
            'pages': [{'id':p['id'], 'name':p['name'], 'ig_id':p['ig_id'], 'ig_username':p['ig_username']}
                      for p in flow.get('pages',[])]}


def api_connect_meta_select(body):
    flow = STATE.get('meta_oauth') or {}
    page = next((p for p in flow.get('pages',[]) if p['id'] == str(body.get('page_id') or '')), None)
    if not page:
        raise UserError('Select a Facebook Page from the connected account.')
    updates = {'FB_PAGE_ID':page['id'], 'FB_PAGE_ACCESS_TOKEN':page['token'],
               'IG_USER_ID':page['ig_id'] or '12345', 'IG_ACCESS_TOKEN':page['token'] if page['ig_id'] else '12345',
               'META_GRAPH_VERSION':GRAPH_VERSION}
    multi.add(updates, {'facebook':page['name'],'instagram':page['ig_username']})
    synced = True
    write_env(updates, '# ---- Connected Facebook Page and Instagram account ----')
    STATE['selected_facebook_name'] = page['name']
    STATE['selected_instagram_name'] = page['ig_username']
    return {'ok': True, 'name':page['name'], 'instagram':page['ig_username'], 'profile_updated':synced}


# ---- Local account manager (never changes schedules or timers)
import multi_accounts as multi
import recovery_web

def api_destination_change(body):
    try: multi.change(body["name"],body["id"],body["action"])
    except (ValueError, KeyError, OSError) as exc: raise UserError(str(exc))
    return api_accounts_list({})

def api_accounts_list(_body):
    accounts.ensure_store()
    marker = accounts.STORE / 'active_profile'
    active = marker.read_text(encoding='utf-8').strip() if marker.exists() else ''
    profiles = []
    for file in sorted(accounts.STORE.glob('*.json')):
        try:
            data = json.loads(file.read_text(encoding='utf-8'))
            profiles.append({'name': file.stem, 'youtube': data.get('youtube_name') or '',
                             'facebook': data.get('facebook_name') or data.get('facebook_page') or '',
                             'instagram': data.get('instagram_name') or '', 'active': file.stem == active, 'destinations': multi.public(file.stem)})
        except (ValueError, OSError):
            continue
    return {'ok': True, 'profiles': profiles, 'active': active}


def api_accounts_save(body):
    name = str(body.get('name') or '').strip()
    try:
        path = accounts.profile_path(name)
    except ValueError as exc:
        raise UserError(str(exc))
    if path.exists() and not body.get('overwrite'):
        raise UserError('That profile already exists. Choose a new name or confirm replacement.')
    source = multi.active()
    if source:
        data = multi.load(source)
        multi.atomic(path, data)
        accounts.select_active(name)
        return api_accounts_list({})
    config = accounts.read_env()
    if not any(envload.configured_value(config.get(k)) for k in ('YOUTUBE_REFRESH_TOKEN', 'FB_PAGE_ACCESS_TOKEN')):
        raise UserError('Connect Google or Facebook first, then save this profile.')
    old = {}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            pass
    # Keep existing display names when replacing a profile; no network request required.
    data = {'credentials': {k: config.get(k, '12345') for k in accounts.KEYS},
            'youtube_name': str(STATE.get('selected_youtube_name') or body.get('youtube_name') or old.get('youtube_name') or config.get('YOUTUBE_CHANNEL_ID') or ''),
            'facebook_page': config.get('FB_PAGE_ID', ''),
            'facebook_name': STATE.get('selected_facebook_name') or old.get('facebook_name') or '',
            'instagram_name': str(STATE.get('selected_instagram_name') or body.get('instagram_name') or old.get('instagram_name') or '')}
    temp = path.with_suffix('.json.tmp')
    with open(temp, 'w', encoding='utf-8') as f:
        json.dump(data, f)
    os.chmod(temp, 0o600)
    os.replace(temp, path)
    accounts.select_active(name)
    return api_accounts_list({})


def api_accounts_use(body):
    name = str(body.get('name') or '')
    try:
        path = accounts.profile_path(name)
        data = json.loads(path.read_text(encoding='utf-8'))
        values = data['credentials']
        if not isinstance(values, dict):
            raise ValueError('Invalid profile')
        accounts.write_env(values)
        accounts.select_active(name)
        for key in accounts.KEYS:
            os.environ[key] = values.get(key, '12345')
    except (ValueError, KeyError, OSError) as exc:
        raise UserError('Unable to switch profile: ' + str(exc))
    return api_accounts_list({})


def api_accounts_delete(body):
    name = str(body.get('name') or '')
    try:
        path = accounts.profile_path(name)
        marker = accounts.STORE / 'active_profile'
        if marker.exists() and marker.read_text(encoding='utf-8').strip() == name:
            raise UserError('Switch to another profile before disconnecting the active one.')
        path.unlink()
    except (ValueError, OSError) as exc:
        raise UserError('Unable to disconnect profile: ' + str(exc))
    return api_accounts_list({})


ROUTES = {
    ("POST", "/api/recovery/options"): recovery_web.options,
    ("POST", "/api/recovery/inspect"): recovery_web.inspect,
    ("POST", "/api/recovery/preview"): recovery_web.preview,
    ("POST", "/api/recovery/publish"): recovery_web.publish,
    ("POST", "/api/recovery/reconcile-preview"): recovery_web.reconcile_preview,
    ("POST", "/api/recovery/reconcile"): recovery_web.reconcile,
    ('POST','/api/accounts/destination'): api_destination_change, ('GET','/api/standalone/status'): api_standalone_status, ('POST','/api/connect/google/developer'): api_google_developer_save, ('POST','/api/connect/google'): api_connect_google,
          ('GET','/api/connect/google/channels'): api_connect_google_channels,
          ('POST','/api/connect/google/select'): api_connect_google_select,
          ('POST','/api/connect/meta'): api_connect_meta,
          ('POST','/api/connect/meta/developer'): api_meta_developer_save,
          ('GET','/api/connect/meta/pages'): api_connect_meta_pages,
          ('POST','/api/connect/meta/select'): api_connect_meta_select,
          ("GET", "/api/accounts"): api_accounts_list, ("POST", "/api/accounts/save"): api_accounts_save,
          ("POST", "/api/accounts/use"): api_accounts_use, ("POST", "/api/accounts/delete"): api_accounts_delete,
          ("GET", "/api/onboarding"): api_onboarding, ("GET", "/api/timer"): api_timer_get, ("POST", "/api/timer"): api_timer_save,
          ("POST", "/api/timer/action"): api_timer_action, ("GET", "/api/schedule"): api_schedule_get, ("POST", "/api/schedule"): api_schedule_save,
          ("GET", "/api/topics"): api_topics_get, ("POST", "/api/topics/save"): api_topics_save,
          ("POST", "/api/topics/default"): api_topics_default, ("POST", "/api/niches/trends"): api_trends_niche,
          ("POST", "/api/lists/create"): api_lists_create, ("POST", "/api/lists/delete"): api_lists_delete,
          ("GET", "/api/topics/items"): api_topics_items, ("GET", "/api/progress"): api_progress, ("POST", "/api/topics/remove"): api_topics_remove,
          ("POST", "/api/gemini/check"): api_gemini_check,
          ("GET", "/api/look"): api_look_get, ("POST", "/api/look"): api_look_save, ("POST", "/api/look/preview"): api_look_preview,
          ("POST", "/api/audio/preview"): api_audio_preview, ("POST", "/api/fonts/upload"): api_font_upload,
          ("POST", "/api/bgm/upload"): api_bgm_upload,
          ("GET", "/api/make/options"): api_make_options, ("POST", "/api/make/start"): api_make_start,
          ("GET", "/api/make/status"): api_make_status, ("POST", "/api/make/cancel"): api_make_cancel,
          ("GET", "/api/status"): api_status, ("POST", "/api/key"): api_key,
          ("POST", "/api/app"): api_app, ("POST", "/api/exchange"): api_exchange,
          ("POST", "/api/verify"): api_verify, ("POST", "/api/save"): api_save,
          ("POST", "/api/yt/start"): api_yt_start, ("GET", "/api/yt/status"): api_yt_status,
          ("POST", "/api/yt/save"): api_yt_save}


# ----------------------------------------------------------------------------- server
CALLBACK_PAGE = (
    "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>Chizzify</title><style>"
    ":root{--bg:#E8ECF1;--surface:#fff;--ink:#16202B;--muted:#586575;--line:#C9D1DB;--accent:#1B47D6}"
    "@media(prefers-color-scheme:dark){:root{--bg:#0E141B;--surface:#161F29;--ink:#E5ECF4;--muted:#93A1B2;--line:#2A3746;--accent:#7C9DFF}}"
    "body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);font:17px/1.55 system-ui,sans-serif}"
    "main{max-width:30rem;margin:24px;padding:28px;background:var(--surface);border:1px solid var(--line);border-top:4px solid var(--accent);"
    "border-radius:14px;box-shadow:0 20px 65px #0003}h1{font:600 1.35rem/1.3 Georgia,serif;margin:0 0 10px}p{margin:0 0 10px}.m{color:var(--muted);font-size:.92rem}"
    "</style><body><main><h1>Chizzify</h1><p>__MSG__</p><p class=m>You can close this tab and go back to the Chizzify Studio page.</p></main>"
    "<script>setTimeout(function(){try{window.close()}catch(e){}},2500)</script></body></html>")


class Handler(BaseHTTPRequestHandler):
    server_version = "ChizzifySetup"

    def log_message(self, *args):   # keep tokens out of the terminal
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "img-src 'self' data:; media-src 'self' data:; "
                         "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: str, download: bool = False):
        """Streams a finished video, with Range support so the player can seek."""
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            try:
                start = int(a) if a else max(0, size - int(b))
                end = min(int(b), size - 1) if (a and b) else size - 1
                code = 206 if 0 <= start <= end else 200
            except ValueError:
                start, end, code = 0, size - 1, 200
            if code == 200:
                start, end = 0, size - 1
        self.send_response(code)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(path)}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _handle(self, method):
        if not self._host_ok():
            return self._send(403, json.dumps({"ok": False, "error": "Forbidden host."}))
        STATE["port"] = self.server.server_address[1]
        parsed = urlparse(self.path)
        path = parsed.path
        if method == "GET" and path == "/":
            html = (PAGE.replace("__SETUP_TOKEN__", json.dumps(SETUP_TOKEN))
                        .replace("__ENV_PATH__", json.dumps(ENV_FILE))
                        .replace("__SCOPES__", json.dumps(EXPLORER_SCOPES))
                        .replace("__TAB_KEYS__", json.dumps(TAB_KEYS))
                        .replace("__INSTALLER_URL__", json.dumps(installer_url())))
            return self._send(200, html, "text/html; charset=utf-8")
        if method == "GET" and path == "/oauth/meta":
            msg = finish_meta_signin(parsed.query)
            safe = msg.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            return self._send(200, CALLBACK_PAGE.replace("__MSG__", safe), "text/html; charset=utf-8")
        if method == "GET" and path == "/oauth/google":
            msg = finish_google_signin(parsed.query)
            safe = msg.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            return self._send(200, CALLBACK_PAGE.replace("__MSG__", safe), "text/html; charset=utf-8")
        if method == "GET" and path.startswith("/media/"):
            q = parse_qs(parsed.query)
            if not hmac.compare_digest((q.get("t") or [""])[0], SETUP_TOKEN):
                return self._send(403, json.dumps({"ok": False, "error": "Reload the page and try again."}))
            file = jobs.media_path(unquote(path[len("/media/"):]))
            if not file:
                return self._send(404, json.dumps({"ok": False, "error": "Not found."}))
            return self._send_file(file, download=bool(q.get("download")))
        fn = ROUTES.get((method, path))
        if not fn:
            return self._send(404, json.dumps({"ok": False, "error": "Not found."}))
        if not hmac.compare_digest(self.headers.get("X-Setup-Token", ""), SETUP_TOKEN):
            return self._send(403, json.dumps({"ok": False, "error": "Reload the page and try again."}))
        # Recovery operations require authenticated, same-origin requests.
        if path.startswith("/api/recovery/"):
            origin = self.headers.get("Origin", "")
            expected_origin = "http://" + self.headers.get("Host", "")

            if origin and origin != expected_origin:
                return self._send(403, json.dumps({
                    "ok": False,
                    "error": "Forbidden request origin."
                }))

            if self.headers.get("Sec-Fetch-Site", "") == "cross-site":
                return self._send(403, json.dumps({
                    "ok": False,
                    "error": "Cross-site recovery request rejected."
                }))

            if method == "POST":
                content_type = self.headers.get(
                    "Content-Type", ""
                ).split(";", 1)[0].strip().lower()

                if content_type != "application/json":
                    return self._send(415, json.dumps({
                        "ok": False,
                        "error": "JSON request required."
                    }))

        body = {k: v[0] for k, v in parse_qs(parsed.query).items()} if method == "GET" else {}
        if method == "POST":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0 or n > ROUTE_LIMITS.get(path, 20000):
                    raise ValueError
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._send(400, json.dumps({"ok": False, "error": "Bad request."}))
        try:
            return self._send(200, json.dumps(fn(body)))
        except UserError as e:
            return self._send(400, json.dumps({"ok": False, "error": str(e), "can_force": e.can_force}))
        except Exception as e:   # never leak a secret in a stack trace
            if path.startswith("/api/recovery/"):
                return self._send(500, json.dumps({
                    "ok": False,
                    "error": "Recovery operation failed. Inspect the publication status before continuing."
                }))
            return self._send(500, json.dumps({"ok": False, "error": "Unexpected error: " + scrub(str(e))[:200]}))

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def serve(port: int, open_browser: bool = True) -> None:
    os.environ["CHIZZIFY_ENV_FILE"] = ENV_FILE          # jobs started from the page read the same keys file
    envload.init(chdir=False)                           # so limits such as YOUTUBE_DAILY_QUOTA apply here too
    server = None
    for p in range(port, port + 10):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    if server is None:
        sys.exit(f"Ports {port}-{port + 9} are all busy. Close the other program or use --port.")
    STATE["port"] = server.server_address[1]
    url = f"http://127.0.0.1:{STATE['port']}/"
    ready = os.environ.get("CHIZZIFY_READY_FILE")
    if ready:
        with open(ready + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"url": url}, f)
        os.replace(ready + ".tmp", ready)
    print(f"Keys wizard running at {url}\nValues will be written to {ENV_FILE}\nPress Ctrl+C when you are done.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


# ----------------------------------------------------------------------------- the page
PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chizzify setup</title>
<style>
:root{
  --bg:#E8ECF1; --surface:#FFFFFF; --ink:#16202B; --muted:#586575; --line:#C9D1DB;
  --accent:#1B47D6; --accent-ink:#FFFFFF; --ok:#16794E; --bad:#B02E28; --warn:#9A6408; --mark:#FFE9A6;
  --code-bg:#121C28; --code-ink:#D6E2F0; --code-dim:#7E91A6; --code-key:#8FB4FF; --code-new:#7FE0AE;
  --serif:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
}
@media (prefers-color-scheme:dark){
  :root{--bg:#0E141B; --surface:#161F29; --ink:#E5ECF4; --muted:#93A1B2; --line:#2A3746;
    --accent:#7C9DFF; --accent-ink:#0A1220; --ok:#4FC38B; --bad:#FF8B82; --warn:#E3A93E; --mark:#4B4012;
    --code-bg:#0A1017}
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 var(--sans)}
.wrap{max-width:1100px;margin:0 auto;padding:40px 24px 72px}
h1{font:600 2rem/1.15 var(--serif);margin:0 0 10px;letter-spacing:-.01em}
.lede{margin:0 0 24px;color:var(--muted);max-width:64ch}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:40px;align-items:start}
@media (max-width:880px){.grid{grid-template-columns:1fr}.ledger{position:static!important}}

.tabs{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 28px;border-bottom:2px solid var(--line)}
.tabs button{background:none;border:0;padding:10px 16px;margin-bottom:-2px;border-bottom:3px solid transparent;
  color:var(--muted);font:600 .98rem var(--sans);cursor:pointer}
.tabs button[aria-selected=true]{color:var(--ink);border-bottom-color:var(--accent)}
.panel[hidden]{display:none}

.block{padding:4px 0 26px;margin-bottom:26px;border-bottom:1px solid var(--line);max-width:64ch}
.block:last-child{border-bottom:0}
.block h2{font:600 1.3rem/1.3 var(--serif);margin:0 0 4px}
.block p{margin:0 0 12px}
.block ol{margin:0 0 14px;padding-left:20px}
.block li{margin-bottom:6px}
.why{color:var(--muted)}
.cur{font:.85rem var(--mono);color:var(--muted);margin:0 0 12px}
.hint{color:var(--muted);font-size:.9rem}

.steps{list-style:none;margin:0;padding:0}
.step{position:relative;display:grid;grid-template-columns:40px 1fr;gap:0 16px;padding-bottom:28px}
.step:last-child{padding-bottom:0}
.step::before{content:"";position:absolute;left:19px;top:40px;bottom:0;width:2px;background:var(--line)}
.step:last-child::before{display:none}
.marker{width:40px;height:40px;border-radius:50%;display:grid;place-items:center;font:600 1rem var(--serif);
  background:var(--surface);border:2px solid var(--line);color:var(--muted)}
.step.active .marker{border-color:var(--accent);color:var(--accent)}
.step.done .marker{background:var(--ok);border-color:var(--ok);color:var(--surface);font-size:0}
.step.done .marker::after{content:"";width:12px;height:7px;border-left:3px solid currentColor;border-bottom:3px solid currentColor;
  transform:rotate(-45deg) translate(1px,-1px)}
.step.locked{opacity:.55}
.head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px;min-height:40px}
.step h2{font:600 1.3rem/40px var(--serif);margin:0}
.summary{display:none;color:var(--muted);font-size:.95rem}
.step.done .summary{display:inline}
.change{display:none}
.step.done .change{display:inline}
.step .body{display:none;padding:6px 0 4px;max-width:64ch}
.step.active .body{display:block}
.step .body p{margin:0 0 14px}
.step .body ol{margin:0 0 16px;padding-left:20px}
.step .body li{margin-bottom:8px}

label{display:block;font-weight:600;font-size:.92rem;margin:14px 0 6px}
input[type=text],input[type=password],textarea{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:6px;
  background:var(--surface);color:var(--ink);font:.92rem var(--mono)}
textarea{min-height:92px;resize:vertical}
.row{display:flex;gap:8px}.row input{flex:1}
:focus-visible{outline:3px solid var(--accent);outline-offset:2px}

.btn,a.btn{display:inline-block;padding:10px 16px;border-radius:6px;border:1px solid var(--accent);background:var(--accent);
  color:var(--accent-ink);font:600 .95rem var(--sans);cursor:pointer;text-decoration:none}
.btn.ghost,a.btn.ghost{background:transparent;color:var(--accent)}
.btn:disabled{opacity:.5;cursor:default}
.link{background:none;border:0;padding:0;color:var(--accent);font:inherit;text-decoration:underline;cursor:pointer}
.links{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 4px}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:14px;align-items:center}
.err{color:var(--bad);margin-top:10px;font-weight:600;min-height:1em}
.status{color:var(--muted);font-size:.92rem}
.good{color:var(--ok);font-weight:600}
details{margin:14px 0 0}
summary{cursor:pointer;color:var(--accent);font-weight:600}
.src{display:flex;gap:8px;align-items:flex-start;margin:8px 0;font-weight:400}
.src input{margin-top:6px}

.perms{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 10px}
.perms code{background:var(--mark);color:#1d1a0c;padding:2px 8px;border-radius:4px;font:.85rem var(--mono)}
@media (prefers-color-scheme:dark){.perms code{color:#FFE9A6}}

.pages{display:grid;gap:10px;margin:8px 0 4px}
.page{display:grid;grid-template-columns:24px 1fr;gap:4px 10px;padding:12px 14px;border:1px solid var(--line);
  border-radius:8px;background:var(--surface);cursor:pointer;font-weight:400;margin:0}

#acc-list{gap:16px}
.profile-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.profile-stat,.destination-row{background:color-mix(in srgb,var(--surface) 85%,var(--accent));border-radius:8px;padding:12px}
.profile-stat strong{display:block;color:var(--ok);font-size:1.2rem;margin:4px 0}
.destination-group{display:grid;gap:10px;padding:12px 0;border-bottom:1px solid var(--line)}
.destination-group:last-child{border-bottom:0}
.destination-row{display:flex;align-items:center;gap:10px}
.destination-tools{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap}
.destination-tools .btn{padding:5px 10px;font-size:.8rem}
.profile-switch{position:relative;flex:none;width:44px;height:25px;border:0;border-radius:99px;background:#536071;cursor:pointer;padding:0}
.profile-switch:after{content:'';position:absolute;left:3px;top:3px;width:19px;height:19px;border-radius:50%;background:white;transition:transform .15s}
.profile-switch[aria-checked=true]{background:#309b76}.profile-switch[aria-checked=true]:after{transform:translateX(19px)}
.profile-switch:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.profile-pick{width:17px;height:17px;flex:none;accent-color:var(--accent);cursor:pointer}
.profile-card button:disabled,#acc-remove-profiles:disabled{opacity:.4;cursor:not-allowed}

.profile-card{min-width:0;padding:18px;border:1px solid var(--line);border-radius:14px;background:var(--surface);display:grid;gap:14px}
.profile-card.is-active{border-color:var(--ok)}
.profile-head{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.profile-avatar,.profile-icon{display:grid;place-items:center;flex:none;width:38px;height:38px;border-radius:10px;font-weight:700;color:white}
.profile-avatar{background:var(--accent);color:#111827;font-size:1.1rem}
.profile-identity{flex:1;min-width:0;overflow-wrap:anywhere}
.profile-identity strong{display:block;font-size:1.1rem}
.profile-label{display:block;color:var(--muted);font-size:.82rem}
.profile-state{font-size:.8rem;font-weight:600;border-radius:99px;padding:4px 10px;border:1px solid var(--line);color:var(--muted)}
.is-active .profile-state{color:var(--ok);border-color:var(--ok)}
.profile-platforms{display:grid;gap:12px;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:14px 0}
.profile-platform{display:flex;align-items:center;gap:12px;min-width:0}
.profile-platform-info{flex:1;min-width:0;overflow-wrap:anywhere}
.profile-platform-info strong{display:block;font-size:.95rem}
.profile-icon.yt{background:#d90000}.profile-icon.fb{background:#1877f2}.profile-icon.ig{background:#b83280}
.profile-selected{color:var(--ok);font-size:.85rem}.profile-unselected{color:var(--muted);font-size:.85rem}
.profile-card .actions{display:flex;flex-wrap:wrap;gap:8px;margin:0}
.profile-footer{color:var(--muted);font-size:.85rem;margin:0}
@media(max-width:480px){.profile-card{padding:12px}.profile-card .actions button{flex:1 1 100%}}

.page:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.page input{margin-top:5px}
.page .nm{font-weight:600}
.page .meta{color:var(--muted);font-size:.88rem}
.chip{display:inline-block;margin-left:8px;padding:1px 8px;border-radius:99px;font-size:.8rem;font-weight:600;
  background:color-mix(in srgb,var(--ok) 18%,transparent);color:var(--ok)}
.chip.none{background:color-mix(in srgb,var(--muted) 18%,transparent);color:var(--muted)}

.checks{list-style:none;margin:6px 0 4px;padding:0}
.checks li{display:grid;grid-template-columns:22px 1fr;gap:0 8px;padding:7px 0;border-bottom:1px solid var(--line)}
.checks .ic{font-weight:700}.checks .ok{color:var(--ok)}.checks .bad{color:var(--bad)}.checks .warn{color:var(--warn)}
.checks .dt{display:block;color:var(--muted);font-size:.88rem}
.done-box{margin-top:18px;padding:16px;border:1px solid var(--ok);border-radius:8px;background:var(--surface)}
.done-box h3{margin:0 0 6px;font:600 1.05rem var(--serif)}
pre{margin:10px 0;padding:12px;border-radius:6px;background:var(--code-bg);color:var(--code-ink);font:.85rem/1.5 var(--mono);overflow:auto}

.grid.single{grid-template-columns:minmax(0,1fr)}
.log{background:var(--code-bg);color:var(--code-ink);font:.76rem/1.45 var(--mono);padding:10px;border-radius:6px;max-height:210px;overflow:auto;white-space:pre-wrap;word-break:break-word;margin:8px 0}
.vids{display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start;margin-top:10px}
.vids video{border-radius:8px;background:#000;display:block}.vids .vs video{width:210px}.vids .vl video{width:100%;max-width:380px}
.vids figcaption{max-width:380px}
.lookgrid{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:28px;align-items:start}
@media (max-width:980px){.lookgrid{grid-template-columns:1fr}.lookprev{position:static!important}}
.lookprev{position:sticky;top:16px;display:grid;gap:14px}
.lookprev figure{margin:0}.lookprev img{display:block;max-width:100%;border:1px solid var(--line);border-radius:8px;background:var(--code-bg)}
#pv-short{width:240px}#pv-long{width:100%}
figcaption{color:var(--muted);font-size:.85rem;margin-top:4px}
.seg{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 14px}.seg label{margin:0;padding:8px 14px;border:1px solid var(--line);border-radius:99px;font-weight:600;cursor:pointer;display:flex;gap:8px;align-items:center}
.seg label:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.colors{display:flex;flex-wrap:wrap;gap:16px;margin:12px 0 4px}.colors label{margin:0;display:flex;gap:8px;align-items:center;font-weight:600;font-size:.9rem}
input[type=color]{width:44px;height:30px;padding:0;border:1px solid var(--line);border-radius:6px;background:var(--surface)}
input[type=range]{width:100%;max-width:420px}
textarea.small{min-height:70px}
.check{display:flex;gap:8px;align-items:center;font-weight:600;margin:12px 0 4px}
.check input{margin:0}
select,input[type=time]{padding:8px 10px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);font:.95rem var(--sans)}
.times{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 2px}
.times label{margin:0;font-weight:400;display:flex;align-items:center;gap:6px;font-size:.9rem}
.bar{height:14px;border-radius:7px;background:var(--line);overflow:hidden;margin:6px 0 8px;max-width:420px}
#q-fill{height:100%;width:0;background:var(--ok)}
#q-fill.warn{background:var(--warn)}#q-fill.bad{background:var(--bad)}
.counts{color:var(--muted);font-size:.92rem;margin:0 0 6px}
.ledger{position:sticky;top:24px;background:var(--code-bg);color:var(--code-ink);border-radius:10px;padding:18px 18px 14px}
.ledger h3{margin:0 0 4px;font:600 1.05rem var(--serif);color:#fff}
.ledger .where{margin:0 0 14px;color:var(--code-dim);font-size:.85rem;word-break:break-all}
.ln{font:.82rem/1.5 var(--mono);padding:5px 0;border-top:1px solid #243242;word-break:break-all}
.ln .k{color:var(--code-key)}
.ln .v{color:var(--code-ink)}
.ln.empty .v{color:var(--code-dim);font-style:italic}
.ln .tag{display:block;font:.72rem var(--sans);color:var(--code-dim);margin-top:1px}
.ln.new .tag{color:var(--code-new)}
.ledger .note{margin:12px 0 0;font-size:.8rem;color:var(--code-dim)}

/* Chizzify themed modals: every message, confirmation, error and sign-in step uses these (never the browser's own boxes) */
.chizzify-dialog{padding:0;border:1px solid var(--line);border-radius:14px;background:var(--surface);color:var(--ink);
  width:min(540px,calc(100vw - 32px));max-height:calc(100vh - 40px);box-shadow:0 24px 70px #0006;overflow:hidden}
.chizzify-dialog[open]{display:flex;flex-direction:column}
.chizzify-dialog.wide{width:min(720px,calc(100vw - 32px))}
.chizzify-dialog::backdrop{background:rgba(8,14,22,.62);backdrop-filter:blur(2px)}
.dlg-box{padding:22px 26px 20px;border-top:5px solid var(--accent);overflow:auto;min-height:0}
.chizzify-dialog.success .dlg-box{border-top-color:var(--ok)}
.chizzify-dialog.error .dlg-box{border-top-color:var(--bad)}
.chizzify-dialog.warn .dlg-box{border-top-color:var(--warn)}
.dlg-head{display:flex;gap:12px;align-items:center;margin:0 0 12px}
.dlg-ic{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font:700 1.05rem var(--sans);
  background:color-mix(in srgb,var(--accent) 16%,transparent);color:var(--accent)}
.chizzify-dialog.success .dlg-ic{background:color-mix(in srgb,var(--ok) 18%,transparent);color:var(--ok)}
.chizzify-dialog.error .dlg-ic{background:color-mix(in srgb,var(--bad) 18%,transparent);color:var(--bad)}
.chizzify-dialog.warn .dlg-ic{background:color-mix(in srgb,var(--warn) 20%,transparent);color:var(--warn)}
.chizzify-dialog h2{font:600 1.3rem/1.3 var(--serif);margin:0}
.dlg-msg{margin:0 0 14px;white-space:pre-wrap;overflow-wrap:anywhere}
.dlg-body{margin:0 0 14px}
.dlg-body a{color:var(--accent)}
.dlg-body ul{list-style:none;margin:0;padding:0}
.dlg-body li{display:grid;grid-template-columns:24px 1fr;gap:0 8px;padding:7px 0;border-bottom:1px solid var(--line)}
.dlg-body li:last-child{border-bottom:0}
.dlg-body .dt{display:block;color:var(--muted);font-size:.88rem}
.dlg-detail{margin:0 0 14px;padding:10px 12px;border-radius:6px;background:var(--code-bg);color:var(--code-ink);font:.8rem/1.45 var(--mono);
  max-height:220px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.dlg-choices{display:grid;gap:8px;margin:0 0 14px}
.dlg-choices .btn{text-align:left;display:block;width:100%}
.dlg-actions{display:flex;flex-wrap:wrap;gap:10px;justify-content:flex-end;margin-top:6px}
.btn.danger{background:var(--bad);border-color:var(--bad);color:#fff}
.spin{display:inline-block;width:18px;height:18px;border-radius:50%;border:3px solid color-mix(in srgb,var(--accent) 25%,transparent);
  border-top-color:var(--accent);animation:spin .9s linear infinite;vertical-align:-3px;margin-right:8px}
@keyframes spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.spin{animation:none}}
.sched-row{display:grid;grid-template-columns:minmax(0,64ch) minmax(290px,1fr);gap:36px;align-items:start}
.sched-row>.block{max-width:none}
@media (max-width:900px){.sched-row{grid-template-columns:1fr;gap:0}}
.progcol{position:sticky;top:14px}
@media (max-width:900px){.progcol{position:static;margin-bottom:26px}}
.prog{border:1px solid var(--line);border-left:5px solid var(--line);border-radius:12px;background:var(--surface);padding:14px 16px;margin-bottom:12px}
.prog.running{border-left-color:var(--accent)}.prog.ok{border-left-color:var(--ok)}.prog.failed{border-left-color:var(--bad)}.prog.stale{border-left-color:var(--warn)}
.prog h3{font:600 1.02rem/1.3 var(--serif);margin:0 0 4px}
.prog .ptopic{margin:0 0 8px;font-weight:600;overflow-wrap:anywhere}
.prog .pmeta{margin:0 0 8px;color:var(--muted);font-size:.9rem}
.prog .pnote{margin:8px 0 0;font-size:.9rem;color:var(--warn)}
.prog .perr{margin:10px 0 0;padding:9px 11px;border-radius:8px;background:color-mix(in srgb,var(--bad) 12%,transparent);color:var(--bad);font-size:.9rem;overflow-wrap:anywhere}
.psteps{list-style:none;margin:0;padding:0}
.psteps li{display:grid;grid-template-columns:22px 1fr;gap:0 8px;padding:5px 0;border-bottom:1px solid var(--line);font-size:.93rem}
.psteps li:last-child{border-bottom:0}
.psteps .pd{display:block;color:var(--muted);font-size:.84rem}
.psteps li.pending{color:var(--muted)}
.psteps .spin{width:14px;height:14px;border-width:2px;margin:2px 0 0}
.chip.waiting{background:color-mix(in srgb,var(--accent) 16%,transparent);color:var(--accent)}
.chip.posted{background:color-mix(in srgb,var(--ok) 18%,transparent);color:var(--ok)}
.chip.failed{background:color-mix(in srgb,var(--bad) 18%,transparent);color:var(--bad)}
.titems{border:1px solid var(--line);border-radius:8px;max-height:380px;overflow:auto;background:var(--surface)}
.titem{display:grid;grid-template-columns:1fr auto;gap:2px 12px;align-items:center;padding:9px 12px;border-bottom:1px solid var(--line)}
.titem:last-child{border-bottom:0}
.titem .tt{overflow-wrap:anywhere}.titem .tm{grid-column:1;color:var(--muted);font-size:.84rem}
.titem .btn{grid-column:2;grid-row:1 / span 2;padding:6px 12px;font-size:.88rem}
details.block>summary{font:600 1.15rem var(--serif);color:var(--ink)}

/* RECOVERY_STUDIO_UI_V2 */

#panel-recovery .recovery-subtitle {
  color: var(--muted);
  font-size: 14px;
  margin-bottom: 22px;
}

#panel-recovery .recovery-action-card {
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: 14px;
  padding: 22px;
  margin: 0 0 16px;
}

#panel-recovery .recovery-card-header {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 20px;
}

#panel-recovery .recovery-symbol {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  flex-shrink: 0;
  background: rgba(100,140,230,.15);
  color: var(--accent);
  border-radius: 12px;
  font-size: 24px;
  font-weight: 600;
}

#panel-recovery .recovery-card-header h4 {
  margin: 0 0 5px;
  color: var(--ink);
  font-size: 16px;
  font-weight: 650;
}

#panel-recovery .recovery-card-header p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.5;
}

#panel-recovery .recovery-button-grid {
  display: grid !important;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin: 12px 0;
}

#panel-recovery .recovery-button-grid .btn {
  display: flex !important;
  align-items: center;
  justify-content: center;
  width: 100% !important;
  min-width: 0 !important;
  min-height: 48px;
  margin: 0 !important;
  padding: 12px 14px;
  border-radius: 9px;
  box-sizing: border-box;
  white-space: normal;
  text-align: center;
  font-size: 14px;
  line-height: 1.4;
  font-weight: 600;
}

#panel-recovery .recovery-button-grid .btn:disabled {
  background: var(--bg) !important;
  border: 1px solid var(--line) !important;
  color: var(--muted) !important;
  opacity: .8 !important;
  cursor: not-allowed;
  box-shadow: none !important;
  transform: none !important;
}

#panel-recovery .recovery-notice {
  background: rgba(100,140,230,.07);
  border: 1px solid rgba(100,140,230,.22);
  border-radius: 10px;
  padding: 16px 18px;
  margin-top: 20px;
}

#panel-recovery .recovery-notice strong {
  font-size: 14px;
  color: var(--ink);
}

#panel-recovery .recovery-notice p {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.5;
  color: var(--muted);
}

#panel-recovery .recovery-security {
  font-size: 12px;
  color: var(--muted);
  margin: 18px 0 4px;
  text-align: center;
}

#panel-recovery #recovery-status {
  padding: 12px 16px;
  margin-top: 16px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface);
  font-size: 14px;
}

@media (max-width: 600px) {
  #panel-recovery .recovery-button-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  #panel-recovery .recovery-action-card {
    padding: 16px;
  }
}

</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Chizzify Studio</h1>
    <p><a href="#accounts" id="accounts-shortcut" class="btn">Manage Accounts &amp; Channels</a></p>
    <p><a id="system-installer" hidden>System installation and repair</a></p>
    <p class="lede">Keys, posting schedule and topic lists in one place. The key sections check what you paste and update your env file in place; other lines are never touched, and a backup is made first.</p>
  </header>

  <div class="tabs" role="tablist" aria-label="Setup sections">
    <button role="tab" id="tab-accounts" data-tab="accounts" aria-selected="false" aria-controls="panel-accounts">🔑 Accounts &amp; Channels</button>
    <button role="tab" id="tab-onboarding" data-tab="onboarding" aria-selected="true" aria-controls="panel-onboarding">Setup progress</button>
    <button role="tab" id="tab-keys" data-tab="keys" aria-selected="false" aria-controls="panel-keys">Gemini and Pexels</button>
    <button role="tab" id="tab-youtube" data-tab="youtube" aria-selected="false" aria-controls="panel-youtube">YouTube</button>
    <button role="tab" id="tab-meta" data-tab="meta" aria-selected="false" aria-controls="panel-meta">Facebook and Instagram</button>
    <button role="tab" id="tab-schedule" data-tab="schedule" aria-selected="false" aria-controls="panel-schedule">Schedule</button>
    <button role="tab" id="tab-topics" data-tab="topics" aria-selected="false" aria-controls="panel-topics">Topics</button>
    <button role="tab" id="tab-look" data-tab="look" aria-selected="false" aria-controls="panel-look">Look and sound</button>
    <button role="tab" id="tab-create" data-tab="create" aria-selected="false" aria-controls="panel-create">Create a video</button>
    <button role="tab" id="tab-recovery"
      data-tab="recovery" aria-selected="false"
      aria-controls="panel-recovery">Publication Recovery</button>
  </div>

  <div class="grid" id="grid">
    <div>
      <section class="panel" id="panel-accounts" role="tabpanel" aria-labelledby="tab-accounts" hidden>
        <div class="block"><h2>Accounts &amp; Channels</h2>
          <p>Connect your publishing accounts once, then select the profile to use for future uploads. No terminal commands needed.</p>
          <div class="actions"><button class="btn" type="button" id="acc-google">Connect Google / YouTube</button>
            <button class="btn ghost" type="button" id="acc-meta">Connect Facebook / Instagram</button></div>
          <p class="status">Sign in through your browser, choose a destination below, then save a profile. Developer API setup is only needed once per installation.</p>
          <div id="acc-google-choose" hidden><h3>Select YouTube channel</h3><div id="acc-google-options"></div></div>
          <div id="acc-meta-choose" hidden><h3>Select Facebook Page / Instagram account</h3><div id="acc-meta-options"></div></div>
          <p class="status" id="acc-connect-status" role="status"></p>
          <p id="standalone-status" class="status"></p><details id="standalone-setup"><summary>One-time developer OAuth setup</summary><p>Import your Google Desktop OAuth JSON once:</p><input type="file" id="standalone-google-file" accept=".json"><p>Meta redirect for this session: <code id="standalone-redirect"></code></p><p>GitHub installers configure their own OAuth apps once. Google uses the YouTube setup tab. Meta requires META_APP_ID and META_APP_SECRET in chizzify.env and a valid Facebook Login redirect URI matching http://localhost:8765/oauth/meta (use the actual local port if different). Meta may require HTTPS or an approved redirect domain depending on app configuration.</p><button type="button" class="btn ghost" id="acc-setup-google">Google developer setup</button>
          <p><label for="acc-meta-app-id">Meta App ID</label><input id="acc-meta-app-id" autocomplete="off" placeholder="Your Meta App ID"></p>
          <p><label for="acc-meta-app-secret">Meta App Secret</label><input id="acc-meta-app-secret" type="password" autocomplete="new-password" placeholder="Your Meta App Secret"></p>
          <button type="button" class="btn ghost" id="acc-meta-developer-save">Save Meta OAuth app once</button>
          <button type="button" class="btn ghost" id="acc-setup-meta">Advanced Meta setup</button></details>
          <label for="acc-name">Save current connected accounts as a profile</label>
          <div class="row"><input id="acc-name" type="text" maxlength="48" placeholder="e.g. personal or ministry" autocomplete="off">
            <button class="btn" type="button" id="acc-save">Save profile</button></div>
          <p class="status">Profile names: letters, numbers, underscores and hyphens. Saving a profile never starts an upload.</p>
          <h3>Saved profiles</h3><div class="actions"><button id="acc-remove-profiles" class="btn ghost" type="button" disabled>Remove selected profiles</button></div><div id="acc-list" class="pages" aria-live="polite"></div>
          <p id="acc-msg" role="status"></p><div class="err" id="acc-err" role="alert"></div>
        </div>
      </section>
      <section class="panel" id="panel-onboarding" role="tabpanel" aria-labelledby="tab-onboarding">
        <div class="block"><h2>Finish your channel setup</h2>
        <p>Follow the steps below in order. The system installer handles software installation; these controls handle accounts, content, a real generation/upload test and automatic posting.</p>
        <p id="onboarding-state" role="status"></p><div id="onboarding-steps"></div>
        <button id="onboarding-refresh" class="btn ghost" type="button">Refresh setup progress</button>
        <p>Facebook and Instagram are optional. Open their tab to connect them after YouTube works. Their posts are public, even when YouTube is private. Platform account creation, sign-ins, keys and approval still require your input.</p>
        <div class="err" id="onboarding-error" role="alert"></div></div>
      </section>
      <section class="panel" id="panel-keys" role="tabpanel" aria-labelledby="tab-keys" hidden>
        <div id="cards-keys"></div>
      </section>

      <section class="panel" id="panel-youtube" role="tabpanel" aria-labelledby="tab-youtube" hidden>
        <div id="cards-youtube"></div>
        <div class="block" id="yt-oauth">
          <h2>Permission to upload to your channel</h2>
          <p class="why">Creates the refresh token the pipeline uses to post videos. You sign in once in a Google tab and this page picks up the result.</p>
          <ol>
            <li>Create an OAuth client of type <strong>Desktop app</strong>, or reuse the one you already have.</li>
            <li>On the <strong>Branding</strong> page fill in the app name, your support and contact emails, and a home page and privacy policy link (if Google requires them for your app’s publishing configuration). Then on the <strong>Audience</strong> page click <strong>Publish app</strong>. It stays greyed out until Branding is complete. Google can expire the token after 7 days while the app is in Testing.</li>
            <li>Choose the client below and click <strong>Sign in with Google</strong>.</li>
          </ol>
          <div class="links">
            <a class="btn ghost" href="https://console.cloud.google.com/auth/clients" target="_blank" rel="noopener noreferrer">Open OAuth clients</a>
            <a class="btn ghost" href="https://console.cloud.google.com/auth/branding" target="_blank" rel="noopener noreferrer">Open Branding page</a>
            <a class="btn ghost" href="https://console.cloud.google.com/auth/audience" target="_blank" rel="noopener noreferrer">Open Audience page</a>
          </div>
          <div id="yt-sources"></div>
          <details id="yt-manual">
            <summary>Enter a client by hand</summary>
            <label for="yt-file">Load a downloaded client_secret.json</label>
            <input id="yt-file" type="file" accept=".json,application/json">
            <label for="yt-cid">Client ID</label>
            <input id="yt-cid" type="text" autocomplete="off" spellcheck="false" placeholder="1234-abc.apps.googleusercontent.com">
            <label for="yt-csec">Client secret</label>
            <input id="yt-csec" type="password" autocomplete="off" spellcheck="false">
          </details>
          <div class="actions">
            <button class="btn" type="button" id="yt-signin">Sign in with Google</button>
            <span class="status" id="yt-wait"></span>
          </div>
          <p class="hint" id="yt-link-row" hidden>Nothing opened? <a id="yt-link" href="#" target="_blank" rel="noopener noreferrer">Open the Google sign-in page</a>. Google may warn that the app is unverified: choose Advanced, then continue, since it is your own app.</p>
          <div class="actions"><button class="btn" type="button" id="yt-save" disabled>Save to env file</button></div>
          <div class="err" id="yt-err" role="alert"></div>
        </div>
      </section>

      <section class="panel" id="panel-meta" role="tabpanel" aria-labelledby="tab-meta" hidden>
        <ol class="steps">
          <li class="step active" id="step1">
            <div class="marker" aria-hidden="true">1</div>
            <div>
              <div class="head"><h2>Connect your Meta app</h2><span class="summary" id="sum1"></span><button class="link change" type="button" data-change="1">Change</button></div>
              <div class="body">
                <p>Meta only shows the App ID and secret inside its dashboard, so this is the one place you copy by hand.</p>
                <ol>
                  <li>Open your app, then <strong>App settings</strong>, then <strong>Basic</strong>.</li>
                  <li>Copy the <strong>App ID</strong>. Click <strong>Show</strong> next to <strong>App secret</strong> and copy that too.</li>
                </ol>
                <a class="btn ghost" href="https://developers.facebook.com/apps/" target="_blank" rel="noopener noreferrer">Open Meta app dashboard</a>
                <label for="app-id">App ID</label>
                <input id="app-id" type="text" inputmode="numeric" autocomplete="off" spellcheck="false">
                <label for="app-secret">App secret</label>
                <div class="row"><input id="app-secret" type="password" autocomplete="off" spellcheck="false"><button class="btn ghost" type="button" id="toggle-secret">Show</button></div>
                <p class="hint">Use the main app's values, not the Instagram app ID and secret. The secret is kept in memory while this page runs and is never saved.</p>
                <div class="actions"><button class="btn" type="button" id="check-app">Check app</button></div>
                <div class="err" id="err1" role="alert"></div>
              </div>
            </div>
          </li>

          <li class="step locked" id="step2">
            <div class="marker" aria-hidden="true">2</div>
            <div>
              <div class="head"><h2>Get a login token</h2><span class="summary" id="sum2"></span><button class="link change" type="button" data-change="2">Change</button></div>
              <div class="body">
                <ol>
                  <li>Open the Graph API Explorer. Under <strong>Meta App</strong> choose <strong id="app-name">your app</strong>, and under <strong>User or Page</strong> choose <strong>Get User Access Token</strong>.</li>
                  <li>Add these permissions:
                    <div class="perms" id="perms"></div>
                    <button class="link" type="button" id="copy-perms">Copy the list</button>
                  </li>
                  <li>Click <strong>Generate Access Token</strong>, approve your Page and Instagram account, then copy the token and paste it below.</li>
                </ol>
                <a class="btn ghost" href="https://developers.facebook.com/tools/explorer/" target="_blank" rel="noopener noreferrer">Open Graph API Explorer</a>
                <label for="short-token">Token from the Explorer</label>
                <textarea id="short-token" autocomplete="off" spellcheck="false"></textarea>
                <p class="hint">It expires in about an hour, so continue right away. This page swaps it for a 60-day token and loads your Pages.</p>
                <div class="actions"><button class="btn" type="button" id="go-exchange">Load my Pages</button><span class="status" id="status2"></span></div>
                <div class="err" id="err2" role="alert"></div>
              </div>
            </div>
          </li>

          <li class="step locked" id="step3">
            <div class="marker" aria-hidden="true">3</div>
            <div>
              <div class="head"><h2>Choose where to post</h2><span class="summary" id="sum3"></span><button class="link change" type="button" data-change="3">Change</button></div>
              <div class="body">
                <p>Facebook posts go to the Page you pick. Instagram posts go to the account linked to that Page.</p>
                <div class="pages" id="pages" role="radiogroup" aria-label="Pages"></div>
                <div class="actions"><button class="btn" type="button" id="go-verify">Check this Page</button></div>
                <div class="err" id="err3" role="alert"></div>
              </div>
            </div>
          </li>

          <li class="step locked" id="step4">
            <div class="marker" aria-hidden="true">4</div>
            <div>
              <div class="head"><h2>Check and save</h2><span class="summary" id="sum4"></span></div>
              <div class="body">
                <ul class="checks" id="checks"></ul>
                <div class="actions"><button class="btn" type="button" id="go-save">Save to env file</button></div>
                <div class="err" id="err4" role="alert"></div>
              </div>
            </div>
          </li>
        </ol>
      </section>


      <section class="panel" id="panel-schedule" role="tabpanel" aria-labelledby="tab-schedule" hidden>
        <div class="sched-row"><div class="block">
          <h2>Story Behind series: long video plus short</h2>
          <p class="why">Each post makes one long video for YouTube and Facebook, and one short for YouTube, Facebook and Instagram. That is <strong>two YouTube uploads per post</strong>.</p>
          <label class="check"><input type="checkbox" id="s-series-on"> Post the series</label>
          <label for="s-series-n">Posts per day</label>
          <select id="s-series-n"><option value="1">1</option><option value="2">2</option></select>
          <div id="s-series-times" class="times"></div>
        </div>
        <aside class="progcol" aria-label="Live progress"><div class="prog" id="prog-series"></div></aside></div>
        <div class="sched-row"><div class="block">
          <h2>Parental Advice series: long video plus short</h2>
          <p class="why">Independent parenting topics, posting times and progress. Upload topics under Topics → Parental Advice.</p>
          <label class="check"><input type="checkbox" id="s-parenting-on"> Post Parental Advice</label>
          <label for="s-parenting-n">Posts per day</label>
          <select id="s-parenting-n"><option value="1">1</option><option value="2">2</option></select>
          <div id="s-parenting-times" class="times"></div>
        </div>
        <aside class="progcol" aria-label="Live progress"><div class="prog" id="prog-parenting"></div></aside></div>
        <div id="s-custom"></div>
        <div class="sched-row"><div class="block">
          <h2>Trending topics: short videos</h2>
          <p class="why">One short per slot, posted to every platform you have set up.</p>
          <label class="check"><input type="checkbox" id="s-trends-on"> Post trending topics</label>
          <label for="s-trends-n">Videos per day</label>
          <select id="s-trends-n"><option>1</option><option>2</option><option>3</option><option>4</option></select>
          <div id="s-trends-times" class="times"></div>
          <label class="check"><input type="checkbox" id="s-disc-on"> Look for new trending topics once a day at</label>
          <input type="time" id="s-disc-time" value="12:00">
        </div>
        <aside class="progcol" aria-label="Live progress"><div class="prog" id="prog-trends"></div><div class="prog" id="prog-discover"></div></aside></div>
        <div class="block">
          <h2>If the computer was off</h2>
          <label for="s-catch">Still post a missed time if it is less than this late</label>
          <select id="s-catch"><option value="60">1 hour</option><option value="120">2 hours</option><option value="180">3 hours</option><option value="360">6 hours</option></select>
        </div>
        <div class="block" id="quota-box">
          <h2>YouTube quota</h2>
          <div class="bar" aria-hidden="true"><div id="q-fill"></div></div>
          <p id="q-text"></p>
          <p class="hint" id="q-warn"></p>
        </div>
        <div class="actions"><button class="btn" type="button" id="s-save">Save schedule</button><span class="status" id="s-status"></span></div>
        <div class="err" id="s-err" role="alert"></div>
        <div class="block" style="margin-top:22px">
          <h2>Automatic posting — this installation only</h2>
          <p>First save your posting schedule above. Then save a timer suffix and click Install and start timer. Other timers are never replaced or stopped. For another channel, extract a separate folder and choose a different suffix, such as 1.5_electronics.</p>
          <label for="timer-os">Operating system</label>
          <select id="timer-os"><option value="Windows">Windows</option><option value="Darwin">macOS</option><option value="Linux">Linux</option></select>
          <label for="timer-suffix">Timer suffix</label>
          <input id="timer-suffix" value="1.5" maxlength="48" autocomplete="off">
          <p class="hint" id="timer-name"></p>
          <div class="actions">
            <button class="btn" id="timer-save" type="button">Save timer settings</button>
            <button class="btn" id="timer-install" type="button">Install and start timer</button>
            <button class="btn ghost" id="timer-check" type="button">Check timer</button>
            <button class="btn ghost" id="timer-doctor" type="button">Check installation</button>
            <button class="btn ghost" id="timer-tick" type="button">Check saved schedule now</button>
            <button class="btn ghost" id="timer-remove" type="button">Remove this folder’s timer</button>
          </div>
          <p class="hint">The computer must be awake and online. Automatic startup is supported on Linux, Windows and macOS. Before-login startup requires native operating-system authorization. Linux uses systemd and user lingering. These buttons control this computer only; choosing another OS does not configure a remote computer. Initial Python and FFmpeg installation still happens outside this page.</p>

          <div style="margin:20px 0;padding:18px;border:1px solid var(--line);border-radius:14px">
            <h2>Automatic Startup</h2>
            <p class="hint">
              Run Chizzify in the background without keeping
              a browser or terminal open.
            </p>

            <p id="startup-status" role="status">
              Checking startup configuration...
            </p>

            <p id="startup-ownership" class="hint"></p>
            <p id="startup-mode" class="hint"></p>
            <p id="startup-detail" class="hint"></p>
            <p id="startup-suspension" class="hint"></p>
            <p id="startup-platform-guide" class="hint"></p>

            <div class="actions">
              <button class="btn" type="button"
                id="timer-enable-boot" disabled>
                Enable boot startup
              </button>

              <button class="btn ghost" type="button"
                id="timer-disable-boot" disabled>
                Disable startup
              </button>

              <button class="btn ghost" type="button"
                id="timer-export-windows-boot" hidden disabled>
                Prepare Windows boot startup
              </button>

              <button class="btn ghost" type="button"
                id="timer-export-macos-boot" hidden disabled>
                Prepare macOS boot startup
              </button>

              <button class="btn ghost" type="button"
                id="startup-refresh">
                Refresh startup status
              </button>
            </div>

            <p class="hint" style="margin-top:12px">
              Install this folder's timer first.
              Linux pre-login startup may require permission
              to enable user lingering.
              Enabling startup can run due saved jobs.
              Disabling startup preserves your schedules,
              account settings and timer configuration.
              A running job may finish normally.
            </p>
          </div>

          <p id="timer-state" role="status"></p>
          <pre id="timer-output" style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:25rem;overflow:auto" aria-live="polite"></pre>
          <div id="timer-error" class="err" role="alert"></div>
        </div>
        <div class="block" style="margin-top:22px">
          <h2>Recent schedule activity</h2>
          <p id="s-health"></p>
          <ul class="checks" id="s-today"></ul>
        </div>
      </section>

      <section class="panel" id="panel-topics" role="tabpanel" aria-labelledby="tab-topics" hidden>
        <div id="topic-cards"></div>
        <div class="block">
          <h2>Trending topics niche</h2>
          <p class="why">The daily trend search and the short videos it creates follow this niche.</p>
          <select id="tr-niche"></select>
          <label for="tr-desc" id="tr-desc-label">Extra guidance (optional)</label>
          <textarea id="tr-desc" class="small" spellcheck="true"></textarea>
          <div class="actions"><button class="btn" type="button" id="tr-save">Save trending niche</button></div>
        </div>
        <div class="block" id="new-list-box">
          <h2>Create a new list</h2>
          <p class="why">Start a completely separate list of your own, for any subject: its own name, its own niche, its own progress and its own posting times. It is independent of the Story Behind series and Parental Advice.</p>
          <label for="n-name">Name of the new list</label>
          <input id="n-name" type="text" maxlength="40" autocomplete="off" placeholder="For example: Marriage Advice">
          <label for="n-niche">Niche for this list</label>
          <select id="n-niche"></select>
          <p class="hint" id="n-niche-blurb"></p>
          <label for="n-desc" id="n-desc-label">Extra guidance (optional)</label>
          <textarea id="n-desc" class="small" spellcheck="true"></textarea>
          <label for="n-text">First topics (optional, one per line)</label>
          <textarea id="n-text" rows="4" spellcheck="false" placeholder="You can leave this empty and add topics later with Add topics"></textarea>
          <label class="check"><input type="checkbox" id="n-post"> Post from this list automatically</label>
          <div id="n-post-box" hidden>
            <p class="hint">Each post is a long video plus a short, so it uses two YouTube uploads. The automatic-posting timer on the Schedule tab must be installed for this to run by itself.</p>
            <label for="n-n">Posts per day</label>
            <select id="n-n"><option value="1">1</option><option value="2">2</option></select>
            <div id="n-times" class="times"></div>
          </div>
          <div class="actions"><button class="btn" type="button" id="n-save">Create list</button></div>
        </div>
        <div class="block" id="add-box">
          <h2>Add topics</h2>
          <p class="why">Type or paste new topics, one per line. They are added to the end of the list you choose; everything already in the list stays exactly as it is, and duplicates are skipped. Add hashtags after a bar, like <code>Genesis | Genesis, BibleStudy</code>. Lines starting with # are ignored.</p>
          <label for="a-kind">Add to which list</label>
          <select id="a-kind"><option value="series">Story Behind series (series_topics.txt)</option><option value="parenting">Parental Advice (parenting_topics.txt)</option><option value="main">Older main list (topics.txt)</option></select>
          <label for="a-text">Topics to add</label>
          <textarea id="a-text" rows="6" spellcheck="false" placeholder="One topic per line"></textarea>
          <label for="a-file">Or load them from a text file</label>
          <input id="a-file" type="file" accept=".txt,text/plain">
          <label for="a-niche">Niche for these topics</label>
          <select id="a-niche"></select>
          <p class="hint" id="a-niche-blurb"></p>
          <label for="a-desc" id="a-desc-label">Extra guidance (optional)</label>
          <textarea id="a-desc" class="small" spellcheck="true"></textarea>
          <label class="check"><input type="checkbox" id="a-apply"> Also use this niche for the topics already in this list</label>
          <p class="hint">Tick this if the list was loaded without a niche, so older topics would otherwise be written as Christian faith.</p>
          <div class="actions"><button class="btn" type="button" id="a-save">Add topics</button></div>
        </div>
        <div class="block" id="view-box">
          <h2>See and tidy a list</h2>
          <p class="why">Every topic with its progress. Remove one you do not want; a backup of the list is made first.</p>
          <label for="v-kind">Which list</label>
          <select id="v-kind"><option value="series">Story Behind series</option><option value="parenting">Parental Advice</option><option value="main">Older main list</option><option value="trends">Trending topics (read only)</option></select>
          <div id="v-items" class="titems" style="margin-top:12px"></div>
          <div class="actions"><button class="btn ghost" type="button" id="v-delete" hidden>Delete this list</button></div>
        </div>
        <details class="block" id="replace-box">
          <summary>Replace a whole list</summary>
          <p class="why" style="margin-top:10px">This throws away the current list and uses what you paste or load instead. Topics that already posted are still remembered and skipped. Your old list is backed up first.</p>
          <label for="t-kind">Which list</label>
          <select id="t-kind"><option value="series">Story Behind series (series_topics.txt)</option><option value="parenting">Parental Advice (parenting_topics.txt)</option><option value="main">Older main list (topics.txt)</option></select>
          <label for="t-niche">Niche for these topics</label>
          <select id="t-niche"></select>
          <p class="hint" id="t-niche-blurb"></p>
          <label for="t-desc" id="t-desc-label">Extra guidance (optional)</label>
          <textarea id="t-desc" class="small" spellcheck="true"></textarea>
          <label for="t-file">Choose a text file</label>
          <input id="t-file" type="file" accept=".txt,text/plain">
          <label for="t-text">Or paste topics here</label>
          <textarea id="t-text" spellcheck="false"></textarea>
          <div class="actions"><button class="btn" type="button" id="t-save">Replace the list</button>
            <button class="btn ghost" type="button" id="t-default">Use the built-in 66 books</button></div>
        </div>
      </section>


      <section class="panel" id="panel-look" role="tabpanel" aria-labelledby="tab-look" hidden>
        <p class="why" style="max-width:70ch">Choose how the subtitles look and how loud the music is. The pictures on the right are drawn by the same engine that makes your videos, so what you see is what you get. Nothing is generated until a video is made.</p>
        <div class="lookgrid">
          <div class="lookctl">
            <div class="seg" role="radiogroup" aria-label="Video type">
              <label><input type="radio" name="l-fmt" value="short" checked> Short video (vertical)</label>
              <label><input type="radio" name="l-fmt" value="long"> Long video (landscape)</label>
            </div>
            <div class="block">
              <label class="check"><input type="checkbox" id="l-enabled"> Show subtitles on this video type</label>
              <label for="l-position">Where they appear: <span id="l-position-v"></span>% from the top</label>
              <input type="range" id="l-position" min="3" max="97">
              <div class="actions" style="margin-top:6px"><button class="btn ghost" type="button" data-pos="12">Top</button><button class="btn ghost" type="button" data-pos="50">Middle</button><button class="btn ghost" type="button" data-pos="88">Bottom</button></div>
              <label for="l-font">Font</label>
              <div class="row"><select id="l-font"></select><input id="l-font-custom" type="text" placeholder="Font name" hidden></div>
              <div class="actions" style="margin-top:6px"><label class="btn ghost" for="l-font-file" style="margin:0">Add a font file (.ttf, .otf)</label><input id="l-font-file" type="file" accept=".ttf,.otf" hidden><span class="status" id="l-font-status"></span></div>
              <label for="l-size">Size: <span id="l-size-v"></span></label>
              <input type="range" id="l-size" min="20" max="260">
              <div class="colors">
                <label>Text<input type="color" id="l-color-text"></label>
                <label>Spoken word<input type="color" id="l-color-active"></label>
                <label>Outline<input type="color" id="l-color-outline"></label>
              </div>
              <label for="l-outline">Outline width: <span id="l-outline-v"></span></label>
              <input type="range" id="l-outline" min="0" max="20">
              <label for="l-words">Words on screen at a time: <span id="l-words-v"></span></label>
              <input type="range" id="l-words" min="1" max="10">
              <label for="l-lines">Lines allowed</label>
              <select id="l-lines"><option>1</option><option>2</option><option>3</option></select>
              <label class="check"><input type="checkbox" id="l-highlight"> Highlight the word being spoken</label>
              <label class="check"><input type="checkbox" id="l-glow"> Glow on the spoken word</label>
              <label class="check"><input type="checkbox" id="l-pop"> Pop animation on each word</label>
              <label class="check"><input type="checkbox" id="l-uppercase"> CAPITAL LETTERS</label>
              <label class="check"><input type="checkbox" id="l-bold"> Bold</label>
              <div class="actions"><button class="btn ghost" type="button" id="l-reset">Reset this video type to the defaults</button></div>
            </div>
            <div class="block">
              <h2>Music and voice</h2>
              <label class="check"><input type="checkbox" id="l-bgm-on"> Play background music</label>
              <label for="l-bgm-short">Music loudness, short video: <span id="l-bgm-short-v"></span>% of the voice</label>
              <input type="range" id="l-bgm-short" min="0" max="60">
              <label for="l-bgm-long">Music loudness, long video: <span id="l-bgm-long-v"></span>% of the voice</label>
              <input type="range" id="l-bgm-long" min="0" max="60">
              <label for="l-voice">Voice loudness: <span id="l-voice-v"></span>%</label>
              <input type="range" id="l-voice" min="40" max="160">
              <div class="actions"><label class="btn ghost" for="l-bgm-file" style="margin:0">Choose a music file (.mp3)</label><input id="l-bgm-file" type="file" accept=".mp3,audio/mpeg" hidden>
                <button class="btn ghost" type="button" id="l-mix">Hear the mix</button><span class="status" id="l-audio-status"></span></div>
              <audio id="l-audio" controls hidden></audio>
              <p class="hint" id="l-audio-hint"></p>
            </div>
            <div class="actions"><button class="btn" type="button" id="l-save">Save look and sound</button><span class="status" id="l-status"></span></div>
            <div class="err" id="l-err" role="alert"></div>
          </div>
          <div class="lookprev">
            <figure><img id="pv-short" alt="Preview of the short video subtitles"><figcaption>Short video, 9:16</figcaption></figure>
            <figure><img id="pv-long" alt="Preview of the long video subtitles"><figcaption>Long video, 16:9</figcaption></figure>
            <p class="hint" id="pv-msg"></p>
          </div>
        </div>
      </section>



      <section class="panel" id="panel-recovery"
        role="tabpanel" aria-labelledby="tab-recovery" hidden>

        <div class="block">
          <h2>Publication Recovery Center</h2>
          <p>Inspect existing publication attempts without
             uploading another video.</p>
          <p>Automatic retries are disabled.</p>

          <button class="btn ghost" type="button"
            id="recovery-refresh">Refresh videos and accounts</button>

          <p id="recovery-profile"></p>
        </div>

        <div class="block">
          <h3>Select a video and destination</h3>

          <label for="recovery-video">Local video</label>
          <select id="recovery-video"></select>

          <label for="recovery-destination">
            Publication destination
          </label>
          <select id="recovery-destination"></select>

          <p id="recovery-selection"></p>
        </div>

        <div class="block">
          <h3>Publication status</h3>

          <div class="recovery-button-grid"><button class="btn" type="button"
            id="recovery-inspect">Inspect local record</button>

          <button class="btn ghost" type="button"
            id="recovery-remote">Verify remote status</button></div>

          <p id="recovery-status" role="status"
            aria-live="polite">Select a video and destination.</p>

          <div id="recovery-result"></div>
        </div>


        <div class="block recovery-studio">

          <h3>Recovery actions</h3>
          <p class="recovery-subtitle">
            Safely recover or reconcile existing publications.
          </p>

          <div class="recovery-action-card">
            <div class="recovery-card-header">
              <span class="recovery-symbol">&#8593;</span>
              <div>
                <h4>Recover publication</h4>
                <p>Resume an existing Instagram container.</p>
              </div>
            </div>

            <div class="recovery-button-grid">
              <button class="btn ghost" type="button"
                id="recovery-preview" disabled>
                Preview recovery
              </button>

              <button class="btn" type="button"
                id="recovery-publish" disabled>
                Approve publication
              </button>
            </div>
          </div>

          <div class="recovery-action-card">
            <div class="recovery-card-header">
              <span class="recovery-symbol">&#10003;</span>
              <div>
                <h4>Reconcile publication</h4>
                <p>Repair a verified local publication record.</p>
              </div>
            </div>

            <div class="recovery-button-grid">
              <button class="btn ghost" type="button"
                id="recovery-reconcile-preview" disabled>
                Verify published media
              </button>

              <button class="btn" type="button"
                id="recovery-reconcile" disabled>
                Reconcile record
              </button>
            </div>
          </div>

          <div class="recovery-notice">
            <strong>Recovery status</strong>
            <p id="recovery-approval" role="status"
              aria-live="polite">
              Inspect a publication record first.
            </p>
          </div>

          <div class="recovery-security">
            &#10003; Automatic retries disabled
            &nbsp; &middot; &nbsp;
            Explicit approval required
          </div>

        </div>


      </section>

      <section class="panel" id="panel-create" role="tabpanel" aria-labelledby="tab-create" hidden>
        <p class="why" style="max-width:72ch">Make a video right now: type a topic, paste your own script, or both. Your script is used word for word; with only a topic, Chizzify writes the script in the niche you choose. Tick Short, Long or both, and choose whether to upload or only generate.</p>
        <div class="lookgrid">
          <div>
            <div class="block">
              <h2>What to make</h2>
              <label class="check"><input type="checkbox" id="m-long" checked> Long video (landscape)</label>
              <label class="check"><input type="checkbox" id="m-short" checked> Short video (vertical)</label>
            </div>
            <div class="block">
              <h2>Topic and script</h2>
              <label for="m-niche">Niche</label>
              <select id="m-niche"></select>
              <p class="hint" id="m-niche-blurb"></p>
              <label for="m-desc" id="m-desc-label">Extra guidance (optional)</label>
              <textarea id="m-desc" class="small" spellcheck="true"></textarea>
              <label for="m-topic">Topic</label>
              <input id="m-topic" type="text" maxlength="300" placeholder="For example: Is the resurrection historical?">
              <label for="m-title">Title (optional)</label>
              <input id="m-title" type="text" maxlength="100" placeholder="Leave empty and Chizzify suggests one">
              <label for="m-script-long">Script for the long video (optional) <span class="hint" id="m-count-long"></span></label>
              <textarea id="m-script-long" rows="9" spellcheck="true"></textarea>
              <label for="m-script-short">Script for the short video (optional) <span class="hint" id="m-count-short"></span></label>
              <textarea id="m-script-short" rows="5" spellcheck="true"></textarea>
              <p class="hint">Blank lines separate scenes. You may add <code>[PAUSE]</code> where the narrator should breathe and <code>[VISUAL: a desert road at dawn]</code> to choose a picture. Without a short script, the short is a teaser written from the long script (or from the topic).</p>
            </div>
            <div class="block">
              <h2>After it is made</h2>
              <label class="check"><input type="checkbox" id="m-upload"> Upload and post when it is finished (leave unticked to only generate)</label>
              <div id="m-upload-opts" hidden>
                <label for="m-privacy">YouTube privacy</label>
                <select id="m-privacy"><option value="private">Private</option><option value="unlisted">Unlisted</option><option value="public">Public</option></select>
                <label class="check"><input type="checkbox" id="m-p-youtube"> YouTube</label>
                <label class="check"><input type="checkbox" id="m-p-facebook"> Facebook</label>
                <label class="check"><input type="checkbox" id="m-p-instagram"> Instagram (short only)</label>
                <p class="hint" id="m-quota"></p>
                <p class="hint">Facebook and Instagram posts are public straight away.</p>
              </div>
            </div>
            <div class="actions"><button class="btn" type="button" id="m-go">Make the video(s)</button><button class="btn ghost" type="button" id="m-stop" hidden>Stop</button><span class="status" id="m-status"></span></div>
            <div class="err" id="m-err" role="alert"></div>
          </div>
          <div class="lookprev">
            <div class="block" style="margin:0">
              <h2>Progress</h2>
              <p class="hint" id="m-idle">Nothing is running.</p>
              <ul class="checks" id="m-steps"></ul>
              <pre class="log" id="m-log" hidden></pre>
              <div id="m-result"></div>
            </div>
            <div class="block" style="margin:0">
              <h2>Recent</h2>
              <ul class="checks" id="m-history"></ul>
            </div>
          </div>
        </div>
      </section>

      <div class="done-box" id="done-box" hidden>
        <h3>Saved</h3>
        <p id="saved-msg"></p>
        <p>You can stop this program with Ctrl+C in the terminal, then carry on with the next step in the guide. Your scheduled jobs pick up the new keys the next time they run.</p>
      </div>
    </div>

    <aside class="ledger" id="aside" aria-label="Values in your env file">
      <h3>Your env file</h3>
      <p class="where" id="where"></p>
      <div id="ledger"></div>
      <p class="note">Values are shortened here. The full values go straight into the file.</p>
    </aside>
  </div>
</div>

<script>
(() => {
const TOKEN = __SETUP_TOKEN__;
const INSTALLER_URL = __INSTALLER_URL__;
const ENV_PATH = __ENV_PATH__;
const SCOPES = __SCOPES__;
const TAB_KEYS = __TAB_KEYS__;
const $ = (id) => document.getElementById(id);
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
let inFile = {}, info = {}, activeTab = "onboarding", selectedPage = "", ytSource = "manual", ytPoll = null;
const pending = {};

// ---- Themed modals. Every message, confirmation, error and sign-in step goes through these.
// The browser's own alert/confirm/prompt boxes are never used.
const ICONS = {info: "i", success: "\u2713", error: "!", warn: "!", busy: ""};
function modal(opts) {
  const o = Object.assign({kind: "info", title: "", message: "", body: null, detail: "", buttons: [{label: "OK", value: true, primary: true}],
                           dismissible: true, cancelValue: null, wide: false}, opts);
  const dialog = document.createElement("dialog");
  dialog.setAttribute("aria-modal", "true");
  let closed = false, resolveFn;
  const promise = new Promise((r) => { resolveFn = r; });
  const handle = {
    promise, el: dialog,
    close(value) { if (closed) return; closed = true; resolveFn(value); try { dialog.close(); } catch (e) {} },
    update(patch) { Object.assign(o, patch); render(); },
  };
  function render() {
    dialog.className = "chizzify-dialog " + o.kind + (o.wide ? " wide" : "");
    dialog.setAttribute("aria-labelledby", "dlg-title"); dialog.setAttribute("aria-describedby", "dlg-msg");
    const box = el("div", {class: "dlg-box"});
    const ic = o.kind === "busy" ? el("span", {class: "dlg-ic"}, el("span", {class: "spin", style: "margin:0"})) : el("span", {class: "dlg-ic", "aria-hidden": "true", text: ICONS[o.kind] || "i"});
    box.append(el("div", {class: "dlg-head"}, ic, el("h2", {id: "dlg-title", text: o.title})));
    if (o.message) box.append(el("p", {class: "dlg-msg", id: "dlg-msg", text: o.message}));
    if (o.body) box.append(el("div", {class: "dlg-body"}, o.body));
    if (o.detail) box.append(el("pre", {class: "dlg-detail", text: o.detail}));
    const actions = el("div", {class: "dlg-actions"});
    o.buttons.forEach((b) => {
      const btn = el("button", {type: "button", class: "btn" + (b.primary ? "" : " ghost") + (b.danger ? " danger" : ""), text: b.label});
      if (b.danger && !b.primary) btn.className = "btn ghost";
      btn.addEventListener("click", async () => {
        if (b.onClick) { btn.disabled = true; try { await b.onClick(handle); } finally { btn.disabled = false; } if (b.keepOpen) return; }
        handle.close(b.value);
      });
      actions.append(btn);
    });
    if (o.buttons.length) box.append(actions);
    dialog.replaceChildren(box);
    const first = o.buttons.find((b) => b.focus) || o.buttons.find((b) => b.primary) || o.buttons[0];
    const target = first ? [...actions.children][o.buttons.indexOf(first)] : null;
    if (target) setTimeout(() => target.focus(), 0);
  }
  render();
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); if (o.dismissible) handle.close(o.cancelValue); });
  dialog.addEventListener("click", (e) => { if (e.target === dialog && o.dismissible) handle.close(o.cancelValue); });
  dialog.addEventListener("close", () => { if (!closed) { closed = true; resolveFn(o.cancelValue); } dialog.remove(); });
  document.body.append(dialog);
  dialog.showModal();
  return handle;
}

// A yes/no question. Resolves true or false.
function confirmModal(message, title = "Please confirm", opts = {}) {
  return modal({kind: opts.danger ? "warn" : "info", title, message, cancelValue: false,
    buttons: [{label: opts.cancel || "Cancel", value: false, focus: !!opts.danger},
              {label: opts.confirm || "Confirm", value: true, primary: true, danger: !!opts.danger}]}).promise;
}
// A message with one OK button. kind: success | info | warn | error
function notify(title, message, kind = "success", extra = {}) {
  return modal(Object.assign({kind, title, message}, extra)).promise;
}
function showError(err, title = "That did not work") {
  const message = (err && err.message) ? err.message : String(err || "Something went wrong.");
  return notify(title, message, "error");
}
// A list of choices; resolves with the chosen value, or null.
function choiceModal(title, message, options, kind = "info") {
  const list = el("div", {class: "dlg-choices"});
  const h = modal({kind, title, message, body: list, cancelValue: null, buttons: [{label: "Cancel", value: null}]});
  options.forEach((o) => list.append(el("button", {type: "button", class: "btn ghost", text: o.label, onclick: () => h.close(o.value)})));
  return h.promise;
}
// A list of ticks and crosses (for check results).
function checkList(rows) {
  const ul = el("ul");
  rows.forEach((r) => ul.append(el("li", {}, el("span", {class: "ic " + (r.ok ? "ok" : (r.warn ? "warn" : "bad")), style: "font-weight:700", text: r.ok ? "\u2713" : (r.warn ? "!" : "\u2715")}),
    el("div", {}, el("div", {text: r.label}), r.detail ? el("span", {class: "dt", text: r.detail}) : ""))));
  return ul;
}
// Sign-in at another website (Google, Meta) cannot be shown inside this page, so it opens in a new tab that
// you start with a real click here (which also avoids pop-up blockers). This dialog waits and closes by itself.
function signInModal({title, intro, url, openLabel, poll, timeoutMs = 10 * 60 * 1000}) {
  return new Promise((resolve) => {
    let timer = null, opened = false, finished = false;
    const stop = () => { clearInterval(timer); timer = null; };
    const link = el("a", {href: url, target: "_blank", rel: "noopener noreferrer", text: "open the sign-in page"});
    const hint = el("p", {class: "hint", hidden: ""}, "Nothing opened? Your browser may have blocked it: ", link, ".");
    const h = modal({title, message: intro, body: hint, cancelValue: null, dismissible: false,
      buttons: [{label: "Cancel", value: null, onClick: () => { finished = true; stop(); }},
                {label: openLabel || "Open sign-in", primary: true, keepOpen: true, onClick: (hd) => {
                  const w = window.open(url, "_blank", "noopener,noreferrer");
                  if (!w) hint.hidden = false;
                  if (opened) return;
                  opened = true;
                  hd.update({kind: "busy", message: "Waiting for you to finish in the new tab. This box closes by itself when it is done.\n\nGoogle or Meta may warn that the app is unverified. It is your own app: choose Advanced, then continue.",
                             buttons: [{label: "Cancel", value: null, onClick: () => { finished = true; stop(); }}]});
                  const started = Date.now();
                  timer = setInterval(async () => {
                    if (finished) return stop();
                    if (Date.now() - started > timeoutMs) { finished = true; stop(); hd.close({error: "Sign-in timed out. Click the button again to retry."}); return; }
                    try {
                      const r = await poll();
                      if (r) { finished = true; stop(); hd.close(r); }
                    } catch (e) { finished = true; stop(); hd.close({error: e.message}); }
                  }, 1500);
                }}]});
    h.promise.then((v) => { finished = true; stop(); resolve(v); });
  });
}

const KEYCARDS = [
  {tab: "keys", name: "GEMINI_API_KEY", title: "Gemini API key",
   why: "Writes your video scripts and checks that images are safe.",
   how: "Sign in, click Create API key, and copy the key.",
   links: [["Open Google AI Studio keys", "https://aistudio.google.com/apikey"]]},
  {tab: "keys", name: "PEXELS_API_KEY", title: "Pexels API key",
   why: "Supplies the stock photos behind each scene.",
   how: "Sign in or sign up (it is free), request an API key, and copy it.",
   links: [["Open the Pexels API page", "https://www.pexels.com/api/"]]},
  {tab: "youtube", name: "YOUTUBE_API_KEY", title: "YouTube API key",
   why: "Finds trending topics. It cannot upload anything.",
   how: "Enable YouTube Data API v3 in your Google Cloud project, then create an API key and copy it.",
   links: [["Enable YouTube Data API v3", "https://console.cloud.google.com/apis/library/youtube.googleapis.com"],
           ["Create an API key", "https://console.cloud.google.com/apis/credentials"]]},
];

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n[k] = v;
    else n.setAttribute(k, v);
  }
  kids.flat().forEach((c) => n.append(c));
  return n;
}

async function api(path, body) {
  const r = await fetch(path, {method: body === undefined ? "GET" : "POST",
    headers: {"X-Setup-Token": TOKEN, "Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body)});
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (!r.ok || data.ok === false) {
    const err = new Error(data.error || "Request failed (" + r.status + ")");
    err.data = data; throw err;
  }
  return data;
}

// Runs a button's action. While it works the button is disabled; if it fails, the reason appears in a themed modal.
async function run(btn, _unused, fn) {
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Working…";
  try { await fn(); } catch (e) { await showError(e); }
  finally { btn.disabled = false; btn.textContent = label; }
}

function copy(text, btn) {
  const done = () => { const o = btn.textContent; btn.textContent = "Copied"; setTimeout(() => btn.textContent = o, 1400); };
  if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, () => {});
}

function renderLedger() {
  const box = $("ledger"); if (!box) return; box.textContent = "";
  const pend = pending[activeTab] || {};
  (TAB_KEYS[activeTab] || []).forEach((k) => {
    const fresh = pend[k] !== undefined, cur = inFile[k];
    const row = el("div", {class: "ln" + (fresh ? " new" : "") + (!fresh && cur === undefined ? " empty" : "")});
    const value = fresh ? pend[k] : cur;
    const fromEnv = !fresh && cur !== undefined && info.source && info.source[k] === "environment";
    row.append(el("span", {class: "k", text: k}), "=",
      el("span", {class: "v", text: value !== undefined ? '"' + value + '"' : "not set"}),
      el("span", {class: "tag", text: fresh ? "will be written" : (cur !== undefined ? (fromEnv ? "set in this computer\u2019s environment, not in the file" : "currently in file") : "")}));
    box.appendChild(row);
  });
}

async function refreshStatus() {
  const d = await api("/api/status");
  inFile = d.values || {}; info = d;
  KEYCARDS.forEach((c) => {
    const cur = $("cur-" + c.name);
    if (cur) cur.textContent = d.configured && d.configured[c.name] ? "Configured in " + d.env_file :
      (d.env_exists ? "Not configured in: " + d.env_file : "Configuration file missing: " + d.env_file);
  });
  renderYtSources();
  renderLedger();
}

function showTab(name) {
  activeTab = name;
  const wide = name === "accounts" || name === "onboarding" || name === "schedule" || name === "topics" || name === "look" || name === "create" || name === "recovery";
  $("aside").hidden = wide; $("grid").classList.toggle("single", wide);
  if (name !== "schedule") stopProgress();
  if (["keys", "youtube", "meta"].includes(name)) refreshStatus().catch(() => {});
  if (name === "accounts") loadAccounts().catch(showError);
  if (name === "onboarding") loadOnboarding().catch(showError);
  if (name === "schedule") loadSchedule().then(startProgress).catch(showError);
  if (name === "topics") loadTopics().catch(showError);
  if (name === "look") loadLook().catch(showError);
  if (name === "create") loadMake().catch(showError);
  if (name === "recovery") loadRecovery().catch(showError);
  document.querySelectorAll("[role=tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== "panel-" + name; });
  $("done-box").hidden = true;
  renderLedger();
}
document.querySelectorAll("[role=tab]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

function showSaved(d) {
  const file = d.path || ENV_PATH;
  return notify("Saved", "Updated " + d.keys.join(", ") + " in\n" + file +
    (d.backup ? "\n\nYour previous file is backed up as " + d.backup.split("/").pop().split("\\").pop() + "." : "") +
    "\n\nVideos you make from this page and scheduled jobs use the new value the next time they start.");
}

// ---- guided setup progress
async function loadOnboarding() {
  const d = await api("/api/onboarding"), list = $("onboarding-steps"); list.textContent = "";
  $("onboarding-state").textContent = d.complete ? "All checklist steps have recorded success. Review your videos and keep the computer awake and online." : "Completed " + d.steps.filter((s) => s.ok).length + " of " + d.steps.length + " setup steps.";
  d.steps.forEach((s, i) => {
    const btn = el("button", {class: "btn ghost", type: "button", text: "Open " + s.tab});
    btn.onclick = () => showTab(s.tab);
    list.appendChild(el("div", {class: "block"}, el("h3", {text: (s.ok ? "✓ " : (i + 1) + ". ") + s.title}), el("p", {text: s.detail}), btn));
  });
}
$("onboarding-refresh").onclick = () => run($("onboarding-refresh"), null, loadOnboarding);
if (INSTALLER_URL) { $("system-installer").href = INSTALLER_URL; $("system-installer").hidden = false; }

// ---- single key cards
KEYCARDS.forEach((c) => {
  const input = el("input", {type: "password", id: "in-" + c.name, autocomplete: "off", spellcheck: "false"});
  const status = el("div", {class: "status"});
  const save = el("button", {class: "btn", type: "button"}, "Check and save");
  const go = (force) => run(save, null, async () => {
    status.textContent = "";
    let d;
    try {
      d = await api("/api/key", {name: c.name, value: input.value.trim(), force: !!force});
    } catch (e) {
      if (e.data && e.data.can_force) {
        const again = await modal({kind: "warn", title: "That key was not accepted", message: e.message + "\n\nIf you are sure it is right, you can save it anyway.",
          cancelValue: false, buttons: [{label: "Cancel", value: false, focus: true}, {label: "Save anyway", value: true, primary: true}]}).promise;
        if (again) return go(true);
        return;
      }
      throw e;
    }
    input.value = "";
    await refreshStatus();
    const saved = await showSaved(d);
    status.textContent = d.note || "";
    status.className = "status" + (d.verdict === "valid" ? " good" : "");
    return saved;
  });
  save.onclick = () => go(false);
  const buttons = [save];
  if (c.name === "GEMINI_API_KEY") {
    const test = el("button", {class: "btn ghost", type: "button"}, "Test script writing");
    test.onclick = () => run(test, null, async () => {
      const busy = modal({kind: "busy", title: "Asking Gemini\u2026", message: "Sending one tiny question to each text model. This takes a few seconds.", dismissible: false, buttons: []});
      let d;
      try { d = await api("/api/gemini/check", {}); } finally { busy.close(null); }
      const rows = d.models.map((m) => ({label: m.model, ok: m.ok, warn: !m.ok && m.kind === "busy", detail: m.detail}));
      if (d.working.length) await notify("Gemini is answering", "Your key works and script writing is available (first working model: " + d.working[0] + "). " +
        (d.models[0].ok ? "" : "Your first-choice model is busy or unavailable, so Chizzify will use the next working one automatically."), "success", {body: checkList(rows), wide: true});
      else if (d.offline) await notify("Could not reach Google", "This computer could not connect to Google. Check your internet connection (and any firewall or VPN), then try again.", "error", {body: checkList(rows), wide: true});
      else if (d.key_rejected) await notify("Google rejected the key", "Paste a fresh key from Google AI Studio and click Check and save.", "error", {body: checkList(rows), wide: true});
      else await notify("Gemini is busy right now", "Google is not answering on any model at the moment. This is temporary and is not a problem with your key. Chizzify now waits and retries by itself, so try again in a few minutes.", "warn", {body: checkList(rows), wide: true});
    });
    buttons.push(test);
  }
  const block = el("div", {class: "block"},
    el("h2", {text: c.title}), el("p", {class: "why", text: c.why}),
    el("p", {id: "cur-" + c.name, class: "cur"}),
    el("p", {text: c.how}),
    el("div", {class: "links"}, c.links.map(([t, u]) => el("a", {class: "btn ghost", href: u, target: "_blank", rel: "noopener noreferrer"}, t))),
    el("label", {for: "in-" + c.name}, "Paste the key"), input,
    el("div", {class: "actions"}, buttons, status));
  $("cards-" + c.tab).appendChild(block);
});

// ---- YouTube sign-in
function renderYtSources() {
  const box = $("yt-sources"); box.textContent = "";
  const opts = [];
  if (info.client_file) opts.push(["file", "Use the client in " + info.client_file]);
  if (info.env_client) opts.push(["env", "Use the client already saved in your env file"]);
  opts.push(["manual", "Use the client I enter below"]);
  if (!opts.some((o) => o[0] === ytSource)) ytSource = opts[0][0];
  opts.forEach(([val, text]) => {
    const r = el("input", {type: "radio", name: "ytsrc", value: val});
    r.checked = val === ytSource;
    r.onchange = () => { ytSource = val; if (val === "manual") $("yt-manual").open = true; };
    box.appendChild(el("label", {class: "src"}, r, el("span", {text})));
  });
}
$("yt-file").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  const rd = new FileReader();
  rd.onload = () => {
    try {
      const j = JSON.parse(rd.result), b = j.installed;
      if (!b) throw new Error("Use a Desktop app OAuth JSON");
      $("yt-cid").value = b.client_id || ""; $("yt-csec").value = b.client_secret || "";
      ytSource = "manual"; renderYtSources();
      if (j.web) notify("Web application client", "This is a Web application client. Create a Desktop app client instead, or sign-in will fail.", "warn");
    } catch (x) { showError(new Error("That file is not a valid client_secret.json."), "Could not read the file"); }
  };
  rd.readAsText(f);
};
$("yt-signin").onclick = () => run($("yt-signin"), null, async () => {
  $("yt-save").disabled = true; delete pending.youtube; renderLedger(); $("yt-wait").textContent = "";
  const body = ytSource === "manual" ? {source: "manual", client_id: $("yt-cid").value.trim(), client_secret: $("yt-csec").value.trim()} : {source: ytSource};
  const d = await api("/api/yt/start", body);
  const r = await signInModal({title: "Sign in with Google", url: d.auth_url, openLabel: "Open Google sign-in",
    intro: "Google sign-in opens in a new tab. Approve access to your YouTube channel there, then come back: this box will notice and close by itself.",
    poll: async () => { const s2 = await api("/api/yt/status"); return s2.error ? {error: s2.error} : (s2.connected ? {done: true, pending: s2.pending, missing: s2.missing || []} : null); }});
  if (!r) return;
  if (r.error) { await showError(new Error(r.error), "Google sign-in did not finish"); return; }
  pending.youtube = r.pending; $("yt-save").disabled = false; renderLedger();
  $("yt-wait").textContent = "Connected to Google."; $("yt-wait").className = "status good";
  if (r.missing && r.missing.length) await notify("Some permissions were not granted", "Google connected, but these permissions were left unticked: " + r.missing.join(", ") + ".\n\n" +
    (r.missing.includes("upload videos") ? "Without the upload permission nothing can be posted. Sign in again and leave every box ticked." : "Uploading will work, but videos will not be added to playlists. Sign in again and leave every box ticked to fix that."), "warn");
  else await notify("Connected to Google", "Sign-in worked. The new values are shown in the panel on the right but are not saved yet. Click Save to env file to keep them.");
});
$("yt-save").onclick = () => run($("yt-save"), null, async () => {
  const d = await api("/api/yt/save", {});
  delete pending.youtube; await refreshStatus();
  $("yt-save").disabled = true; $("yt-wait").textContent = "";
  await showSaved(d);
});

// ---- Meta wizard
const steps = [...document.querySelectorAll(".step")];
function setStep(n) {
  steps.forEach((s, i) => {
    s.classList.toggle("done", i + 1 < n); s.classList.toggle("active", i + 1 === n); s.classList.toggle("locked", i + 1 > n);
  });
  steps[n - 1].scrollIntoView({block: "nearest", behavior: calm ? "auto" : "smooth"});
}
$("toggle-secret").onclick = () => {
  const f = $("app-secret"), sh = f.type === "password";
  f.type = sh ? "text" : "password"; $("toggle-secret").textContent = sh ? "Hide" : "Show";
};
$("check-app").onclick = () => run($("check-app"), $("err1"), async () => {
  const d = await api("/api/app", {app_id: $("app-id").value.trim(), app_secret: $("app-secret").value.trim()});
  $("sum1").textContent = d.name + " (" + d.app_id + ")"; $("app-name").textContent = d.name;
  $("app-secret").value = ""; setStep(2);
});
SCOPES.forEach((s) => $("perms").appendChild(el("code", {text: s})));
$("copy-perms").onclick = () => { copy(SCOPES.join(","), $("copy-perms")); };
$("go-exchange").onclick = () => run($("go-exchange"), $("err2"), async () => {
  $("status2").textContent = "Swapping for a long-lived token and loading your Pages…";
  try {
    const d = await api("/api/exchange", {token: $("short-token").value.trim()});
    $("short-token").value = ""; renderPages(d.pages);
    $("sum2").textContent = d.pages.length + (d.pages.length === 1 ? " Page" : " Pages") + " found, token lasts " + d.days + " days";
    setStep(3);
  } finally { $("status2").textContent = ""; }
});
function renderPages(pages) {
  const box = $("pages"); box.textContent = "";
  const withIg = pages.filter((p) => p.ig_id);
  selectedPage = withIg.length === 1 ? withIg[0].id : (pages.length === 1 ? pages[0].id : "");
  pages.forEach((p) => {
    const r = el("input", {type: "radio", name: "page", value: p.id});
    r.checked = p.id === selectedPage; r.onchange = () => { selectedPage = p.id; };
    const chip = el("span", {class: "chip" + (p.ig_id ? "" : " none"),
      text: p.ig_id ? "Instagram " + (p.ig_username ? "@" + p.ig_username : "linked") : "No Instagram linked"});
    box.appendChild(el("label", {class: "page"}, r,
      el("div", {}, el("div", {class: "nm"}, el("span", {class: "pn", text: p.name}), chip),
                    el("div", {class: "meta", text: "Page ID " + p.id}))));
  });
}
$("go-verify").onclick = () => run($("go-verify"), $("err3"), async () => {
  if (!selectedPage) throw new Error("Choose a Facebook Page first.");
  const d = await api("/api/verify", {page_id: selectedPage});
  const ul = $("checks"); ul.textContent = "";
  d.checks.forEach((c) => {
    const cls = c.ok ? "ok" : (c.blocking ? "bad" : "warn");
    const tx = el("div", {text: c.label});
    if (c.detail) tx.appendChild(el("span", {class: "dt", text: c.detail}));
    ul.appendChild(el("li", {}, el("span", {class: "ic " + cls, text: c.ok ? "✓" : (c.blocking ? "✕" : "!")}), tx));
  });
  $("go-save").disabled = !d.can_save;
  $("sum3").textContent = document.querySelector(".page input:checked").closest(".page").querySelector(".pn").textContent;
  pending.meta = d.pending; renderLedger(); setStep(4);
});
$("go-save").onclick = () => run($("go-save"), $("err4"), async () => {
  const d = await api("/api/save", {});
  $("sum4").textContent = "Saved"; $("go-save").disabled = true;
  delete pending.meta; await refreshStatus(); await showSaved(d);
});
document.querySelectorAll("[data-change]").forEach((b) => b.addEventListener("click", () => setStep(+b.dataset.change)));


// ---- schedule
const UP = 1, DEFAULT_TIMES = {series: ["09:00", "18:00"], trends: ["15:00", "21:00", "12:30", "23:30"]};
let schedInfo = null;
function timeBoxes(boxId, times, n, fallback) {
  const box = $(boxId); box.textContent = "";
  for (let i = 0; i < n; i++) {
    const inp = el("input", {type: "time", value: times[i] || fallback[i] || "09:00", "aria-label": "Time " + (i + 1)});
    inp.oninput = updateQuota;
    box.appendChild(el("label", {}, "Time " + (i + 1), inp));
  }
}
const timesOf = (boxId) => [...$(boxId).querySelectorAll("input")].map((i) => i.value).filter(Boolean);
let customSched = [];
function renderCustomSched(list, s) {
  customSched = list; const box = $("s-custom"); box.textContent = "";
  list.forEach((c) => {
    const cur = s[c.id] || {enabled: false, times: ["20:00"]};
    const on = el("input", {type: "checkbox", id: "s-c-" + c.id + "-on"}); on.checked = !!cur.enabled; on.onchange = updateQuota;
    const n = el("select", {id: "s-c-" + c.id + "-n"}, el("option", {value: "1", text: "1"}), el("option", {value: "2", text: "2"}));
    const times = el("div", {id: "s-c-" + c.id + "-times", class: "times"});
    const cnt = Math.max(1, Math.min(2, cur.times.length || 1)); n.value = String(cnt);
    n.onchange = () => { timeBoxes("s-c-" + c.id + "-times", timesOf("s-c-" + c.id + "-times"), +n.value, ["20:00", "22:00"]); updateQuota(); };
    box.appendChild(el("div", {class: "sched-row"},
      el("div", {class: "block"}, el("h2", {text: c.label + ": long video plus short"}),
        el("p", {class: "why", text: "Your own list. Independent topics, posting times and progress. Add topics under Topics."}),
        el("label", {class: "check"}, on, " Post " + c.label), el("label", {for: n.id, text: "Posts per day"}), n, times),
      el("aside", {class: "progcol", "aria-label": "Live progress"}, el("div", {class: "prog", id: "prog-" + c.id}))));
    timeBoxes("s-c-" + c.id + "-times", cur.times, cnt, ["20:00", "22:00"]);
  });
}
function readSchedule() {
  const custom = {};
  customSched.forEach((c) => { custom[c.id] = {enabled: $("s-c-" + c.id + "-on").checked, times: timesOf("s-c-" + c.id + "-times"), platforms: null}; });
  return {...custom, series: {enabled: $("s-series-on").checked, times: timesOf("s-series-times"), platforms: null},
          parenting: {enabled: $("s-parenting-on").checked, times: timesOf("s-parenting-times"), platforms: null},
          trends: {enabled: $("s-trends-on").checked, times: timesOf("s-trends-times"), max_per_day: +$("s-trends-n").value},
          discover: {enabled: $("s-disc-on").checked, times: $("s-disc-time").value ? [$("s-disc-time").value] : []},
          catchup_minutes: +$("s-catch").value};
}
function updateQuota() {
  if (!schedInfo) return;
  const s = readSchedule(), lim = schedInfo.quota.limit;
  const series = s.series.enabled ? new Set(s.series.times).size : 0;
  const trends = s.trends.enabled ? Math.min(new Set(s.trends.times).size, s.trends.max_per_day) : 0;
  const searches = s.discover.enabled ? schedInfo.estimate.queries_per_run : 0;
  const parenting = s.parenting.enabled ? new Set(s.parenting.times).size : 0;
  const own = customSched.reduce((n, c) => n + (s[c.id].enabled ? new Set(s[c.id].times).size : 0), 0);
  const uploads = (series + parenting + own) * 2 + trends, pct = lim ? Math.min(100, Math.round(100 * uploads / lim)) : 100;
  const fits = uploads <= lim && searches <= schedInfo.quota.search_limit && searches <= schedInfo.quota.other_limit;
  $("q-fill").style.width = pct + "%"; $("q-fill").className = fits ? "" : "bad";
  $("q-text").textContent = uploads + " uploads / " + lim + " per day; " + searches + " searches / " + schedInfo.quota.search_limit + " per day (separate limits).";
  $("q-warn").textContent = fits ? "Local estimate only. Google Cloud Console includes retries, other apps and other channel folders sharing this project." : "This plan exceeds a configured daily limit.";
  $("s-save").disabled = !fits;
}
async function loadSchedule() {
  const d = await api("/api/schedule"); schedInfo = d; const s = d.schedule;
  $("s-series-on").checked = s.series.enabled;
  const sn = Math.max(1, Math.min(2, s.series.times.length || 2)); $("s-series-n").value = String(sn);
  timeBoxes("s-series-times", s.series.times, sn, DEFAULT_TIMES.series);
  $("s-parenting-on").checked = s.parenting.enabled;
  const pn = Math.max(1, Math.min(2, s.parenting.times.length || 1)); $("s-parenting-n").value = String(pn);
  timeBoxes("s-parenting-times", s.parenting.times, pn, ["19:00", "21:00"]);
  $("s-trends-on").checked = s.trends.enabled;
  const tn = Math.max(1, Math.min(4, s.trends.times.length || 2)); $("s-trends-n").value = String(tn);
  timeBoxes("s-trends-times", s.trends.times, tn, DEFAULT_TIMES.trends);
  renderCustomSched(d.custom || [], s);
  $("s-disc-on").checked = s.discover.enabled; $("s-disc-time").value = s.discover.times[0] || "12:00";
  $("s-catch").value = String(s.catchup_minutes);
  renderHealth(d); updateQuota(); await loadTimer();
  $("s-status").textContent = d.saved ? "" : "Nothing is scheduled yet. Tick the jobs you want, then click Save schedule.";
}
function renderHealth(d) {
  const h = $("s-health"), ul = $("s-today"); ul.textContent = "";
  if (!d.last_tick) h.textContent = "No schedule check recorded yet. Use the timer controls above to install and check this installation’s timer.";
  else {
    const mins = Math.round((Date.now() - new Date(d.last_tick).getTime()) / 60000);
    h.textContent = mins > 15 ? "The last check was " + mins + " minutes ago, so check the timer using the controls above." : "The last schedule check was " + (mins < 1 ? "under a minute" : mins + " minutes") + " ago.";
  }
  Object.keys(d.today).forEach((job) => Object.entries(d.today[job]).forEach(([t, r]) => {
    const cls = r.status === "ok" ? "ok" : (r.status === "running" ? "warn" : "bad");
    ul.appendChild(el("li", {}, el("span", {class: "ic " + cls, text: r.status === "ok" ? "\u2713" : (r.status === "running" ? "\u2026" : "!")}),
      el("div", {text: job + " " + t + ": " + r.status + (r.detail ? " (" + r.detail + ")" : "")})));
  }));
}
$("s-series-n").onchange = () => { timeBoxes("s-series-times", timesOf("s-series-times"), +$("s-series-n").value, DEFAULT_TIMES.series); updateQuota(); };
$("s-parenting-n").onchange = () => { timeBoxes("s-parenting-times", timesOf("s-parenting-times"), +$("s-parenting-n").value, ["19:00", "21:00"]); updateQuota(); };
$("s-trends-n").onchange = () => { timeBoxes("s-trends-times", timesOf("s-trends-times"), +$("s-trends-n").value, DEFAULT_TIMES.trends); updateQuota(); };
["s-series-on", "s-parenting-on", "s-trends-on", "s-disc-on", "s-disc-time", "s-catch"].forEach((id) => { $(id).onchange = updateQuota; });
$("s-save").onclick = () => run($("s-save"), $("s-err"), async () => {
  const d = await api("/api/schedule", {schedule: readSchedule()});
  schedInfo = d; renderHealth(d);
  await notify("Schedule saved", "The scheduler uses it at its next check, within 5 minutes.\n\nRemember: the automatic-posting timer further down must be installed for anything to post by itself.");
});

// ---- live progress beside each schedule block
let progTimer = null; const progSeen = {};
const PROG_LABELS = {series: "Story Behind series", parenting: "Parental Advice", trends: "Trending topics", discover: "Finding new trends"};
const progLabel = (job) => PROG_LABELS[job] || ((customSched.find((c) => c.id === job) || {}).label) || job;
function renderProg(j) {
  const box = $("prog-" + j.job); if (!box) return;
  const running = j.state === "running", stale = j.state === "stale", finished = j.state === "finished";
  const cls = running ? "running" : (stale ? "stale" : (finished ? (j.ok ? "ok" : "failed") : ""));
  box.className = "prog " + cls; box.textContent = "";
  box.appendChild(el("h3", {text: progLabel(j.job) + (running ? ": working now" : (stale ? ": may have stopped" : (finished ? (j.ok ? ": last run finished" : ": last run failed") : "")))}));
  if (j.state === "idle") {
    box.appendChild(el("p", {class: "pmeta", text: j.enabled ? "Waiting. Next run: " + (j.next || "not set") + "." : "Switched off. Tick it on the left and save to start posting."}));
    if (j.last) box.appendChild(el("p", {class: "pmeta", text: "Last scheduled run (" + j.last.slot + "): " + j.last.status + (j.last.detail ? ", " + j.last.detail : "")}));
    return;
  }
  if (j.topic) box.appendChild(el("p", {class: "ptopic", text: j.topic}));
  if (j.started) box.appendChild(el("p", {class: "pmeta", text: "Started " + j.started.slice(11, 16) + (stale ? ". Nothing has been written for " + Math.round(j.age_seconds / 60) + " minutes." : "")}));
  if (j.steps.length) {
    const ul = el("ul", {class: "psteps"});
    j.steps.forEach((st) => {
      const ic = st.state === "done" ? el("span", {class: "ic ok", text: "\u2713"}) : st.state === "error" ? el("span", {class: "ic bad", text: "\u2715"})
        : st.state === "active" ? el("span", {class: "spin", "aria-label": "in progress"}) : el("span", {class: "ic", text: "\u2022", style: "color:var(--muted)"});
      ul.appendChild(el("li", {class: st.state}, ic, el("div", {}, st.label, st.detail ? el("span", {class: "pd", text: st.detail}) : "")));
    });
    box.appendChild(ul);
  } else if (j.last_line) box.appendChild(el("p", {class: "pmeta", text: j.last_line}));
  if (j.note && running) box.appendChild(el("p", {class: "pnote", text: j.note}));
  if (j.error) box.appendChild(el("div", {class: "perr", text: j.error}));
  if (finished && j.code && !j.error) box.appendChild(el("div", {class: "perr", text: "The run stopped with an error (code " + j.code + "). See the log in the logs folder."}));
}
async function pollProgress() {
  const d = await api("/api/progress");
  Object.values(d.jobs).forEach((j) => {
    renderProg(j);
    const before = progSeen[j.job]; progSeen[j.job] = j.state;
    if (before === "running" && j.state === "finished") {       // a run you were watching has just ended: say how, in a modal
      if (j.ok) notify(progLabel(j.job) + ": post finished", (j.topic ? "\u201c" + j.topic + "\u201d" : "The run") + " was made and published.");
      else notify(progLabel(j.job) + ": the post did not go out", (j.error || "The run stopped with an error.") + "\n\nThe videos that were made are kept in the videos folder.", "error");
    }
  });
  return Object.values(d.jobs).some((j) => j.state === "running");
}
function startProgress() {
  stopProgress();
  const loop = async () => {
    let busy = false;
    try { busy = await pollProgress(); } catch (e) { /* the page keeps working; try again */ }
    progTimer = setTimeout(loop, busy ? 2000 : 8000);
  };
  loop();
}
function stopProgress() { clearTimeout(progTimer); progTimer = null; }

// ---- timer controls (long-running actions are polled, not tied to a browser request)
let timerPoll = null, savedTimer = null, timerWatch = "", timerBusy = null;
const TIMER_TITLES = {
      "enable-boot": "Enabling automatic startup...",
      "disable-boot": "Disabling automatic startup...",
      "export-windows-boot": "Preparing Windows boot configuration...",
      "export-macos-boot": "Preparing macOS boot configuration...",
      install: "Installing the timer\u2026", check: "Checking the timer\u2026", doctor: "Checking the installation\u2026", tick: "Checking the saved schedule\u2026", remove: "Removing the timer\u2026"};
const timerButtons = [
      "timer-save", "timer-install", "timer-check",
      "timer-doctor", "timer-tick", "timer-remove",
      "timer-enable-boot", "timer-disable-boot",
      "timer-export-windows-boot",
      "timer-export-macos-boot",
      "startup-refresh"
    ];
function timerDirty() {
  return !savedTimer || $("timer-os").value !== savedTimer.detected_os || $("timer-suffix").value.trim() !== savedTimer.suffix;
}
async function loadTimer() {
  const d = await api("/api/timer"), t = d.timer, a = d.action;
  if (!savedTimer) { $("timer-os").value = t.detected_os; $("timer-suffix").value = t.suffix; }
  savedTimer = t;
  $("timer-name").textContent = "Saved timer name: " + t.name + ". Detected OS: " + (t.detected_os === "Darwin" ? "macOS" : t.detected_os);
  $("timer-state").textContent = a.state === "running" ? "Working: " + a.action + ". You can keep this page open." :
    (t.owned && t.scheduling_paused ?
      "Scheduling is suspended. " +
      (t.active ? "Timer is active. " : "Timer is inactive. ") :
      (t.active ? "Timer is registered and active. " : "Timer is not active. ")) + (a.state === "done" ? (a.ok ? "Last action succeeded." : "Last action failed. Read the details below.") : t.detail);
  $("timer-output").textContent = a.output || t.detail;
  timerButtons.forEach((id) => {
    $(id).disabled = a.state === "running";
  });

  const startupModes = {
    boot: "Before user login",
    login: "After user login",
    disabled: "Disabled",
    not_installed: "Not installed",
    other_installation: "Another installation",
    unverified: "Unverified",
    unknown: "Unknown"
  };

  $("startup-status").textContent =
    "Automatic startup: " +
    (t.startup_enabled === true ? "Enabled" :
     t.startup_enabled === false ? "Disabled" :
     "Not verified");

  $("startup-ownership").textContent =
    "Timer ownership: " +
    (t.owned === true ? "This installation" :
     t.ownership === "other_installation" ?
     "Another installation" : "Not verified");

  $("startup-mode").textContent =
    "Startup mode: " +
    (startupModes[t.startup_mode] || "Unknown");

  $("startup-detail").textContent =
    t.startup_detail || "Startup information unavailable.";

  const isLinux = t.detected_os === "Linux";
  const isMac = t.detected_os === "Darwin";
  const isWindows = t.detected_os === "Windows";

  const canManageBoot =
    a.state !== "running" &&
    (isLinux || isMac || isWindows) &&
    t.owned === true &&
    !timerDirty();

  const startupReady =
    t.startup_enabled === true &&
    t.active === true &&
    t.scheduling_paused !== true &&
    (!isLinux || t.before_login === true);

  $("timer-enable-boot").textContent =
    isLinux ? "Enable boot startup" :
    "Enable automatic startup";

  $("timer-enable-boot").disabled =
    !canManageBoot || startupReady;

  $("timer-disable-boot").disabled =
    !canManageBoot ||
    (t.startup_enabled === false &&
     t.scheduling_paused === true);

  $("startup-suspension").textContent =
    t.scheduling_paused === true ?
    "Scheduled jobs: Suspended. Saved schedules are preserved." :
    "Scheduled jobs: Not suspended.";

  $("timer-export-windows-boot").hidden = !isWindows;
  $("timer-export-macos-boot").hidden = !isMac;

  $("timer-export-windows-boot").disabled =
    !canManageBoot || !isWindows ||
    t.before_login === true;

  $("timer-export-macos-boot").disabled =
    !canManageBoot || !isMac ||
    t.before_login === true;

  $("startup-platform-guide").textContent =
    isLinux ?
    "Linux supports startup before login through systemd user lingering." :
    isMac ?
    "macOS supports login startup. Before-login startup requires separate administrator authorization and verification." :
    isWindows ?
    "Windows supports login startup. Before-login startup requires native Task Scheduler authorization." :
    "Automatic startup is unavailable on this operating system.";


  $("timer-os").disabled = $("timer-suffix").disabled = a.state === "running";
  if (a.state === "done" && timerWatch) {          // an action started from this page has finished: tell the person in a modal
    const what = timerWatch; timerWatch = "";
    if (timerBusy) { timerBusy.close(null); timerBusy = null; }
    const text = (a.output || "").trim();
    notify(a.ok ? "Done" : "That did not succeed", a.ok ? "The " + what + " action finished." : "The " + what + " action reported a problem. Details are below and in the box under the buttons.",
      a.ok ? "success" : "error", {detail: text.slice(-1800), wide: true});
  }
  if (a.state === "running" && !timerPoll) timerPoll = setInterval(() => loadTimer().catch((e) => { clearInterval(timerPoll); timerPoll = null; showError(e); }), 2000);
  if (a.state !== "running" && timerPoll) { clearInterval(timerPoll); timerPoll = null; }
}
$("timer-save").onclick = () => run($("timer-save"), $("timer-error"), async () => {
  await api("/api/timer", {os: $("timer-os").value, suffix: $("timer-suffix").value});
  await loadTimer();
  await notify("Timer settings saved", "Click Install and start timer when you are ready.");
});
[
  "install", "check", "doctor", "tick", "remove",
  "enable-boot", "disable-boot",
  "export-windows-boot", "export-macos-boot"
].forEach((action) => {
  $("timer-" + action).onclick = () => run($("timer-" + action), $("timer-error"), async () => {
    if (timerDirty()) throw new Error("Save timer settings first. The selected OS must match this computer.");
    if (action === "remove" && !await confirmModal("Remove only this folder’s timer? Other timers will keep running.")) return;
    if (action === "tick" && !await confirmModal("Check the saved schedule now? Due jobs may generate and upload videos to your configured accounts.")) return;

    if (action === "enable-boot") {
      const linux = savedTimer.detected_os === "Linux";

      const message = linux ?
        "Enable Chizzify startup before login? " +
        "This may enable user lingering for your OS account. " :
        "Enable the configured automatic startup mode for this installation? ";

      if (!await confirmModal(
        message +
        "Due saved jobs may generate and publish videos."
      )) return;
    }

    if (
      action === "export-windows-boot" ||
      action === "export-macos-boot"
    ) {
      if (!await confirmModal(
        "Prepare a boot startup configuration for this installation? " +
        "This exports a local configuration file only. " +
        "Native operating system authorization is required before activation."
      )) return;
    }

    if (action === "disable-boot") {
      if (!await confirmModal(
        "Disable automatic startup for this installation? " +
        "Saved schedules and settings will be preserved. " +
        "A running job may finish normally."
      )) return;
    }

    timerWatch = action;
    const busy = modal({kind: "busy", title: TIMER_TITLES[action] || "Working\u2026", message: "This can take a little while. You can keep this page open.", dismissible: false, buttons: []});
    timerBusy = busy;
    try { await api("/api/timer/action", {os: $("timer-os").value, action}); await loadTimer(); }
    catch (e) { timerWatch = ""; timerBusy = null; busy.close(null); throw e; }
  });
});

$("startup-refresh").onclick = () =>
  run($("startup-refresh"), $("timer-error"), loadTimer);

// ---- topic lists
let nicheInfo = {options: [], min: 20};
function fillNicheSelect(sel, current) {
  sel.textContent = "";
  nicheInfo.options.forEach((o) => sel.appendChild(el("option", {value: o.id, text: o.label})));
  sel.value = current;
}
function nicheHints(selId, blurbId, labelId) {
  const id = $(selId).value, o = nicheInfo.options.find((x) => x.id === id) || {};
  if (blurbId) $(blurbId).textContent = o.blurb || "";
  $(labelId).textContent = id === "other" ? "Describe the niche (required): who it is for, the tone, and how each story should be developed" : "Extra guidance (optional)";
}
let topicDefaults = {};
async function loadTopics() {
  const d = await api("/api/topics"); renderLists(d.lists);
  nicheInfo = {options: d.niche_options, min: d.min_other};
  fillNicheSelect($("a-niche"), $("a-niche").value || "christian");
  fillNicheSelect($("t-niche"), $("t-niche").value || "christian");
  fillNicheSelect($("n-niche"), $("n-niche").value || "other");
  nicheHints("a-niche", "a-niche-blurb", "a-desc-label"); nicheHints("t-niche", "t-niche-blurb", "t-desc-label"); nicheHints("n-niche", "n-niche-blurb", "n-desc-label");
  fillNicheSelect($("tr-niche"), d.trends_niche.niche); $("tr-desc").value = d.trends_niche.description; nicheHints("tr-niche", null, "tr-desc-label");
  await loadItems();
}
async function loadItems() {
  const kind = $("v-kind").value, d = await api("/api/topics/items?kind=" + encodeURIComponent(kind));
  const box = $("v-items"); box.textContent = "";
  topicDefaults[kind] = d.defaults || null;
  if (!d.items.length) { box.appendChild(el("div", {class: "titem"}, el("div", {class: "hint", text: "This list is empty."}))); return; }
  d.items.forEach((it) => {
    const row = el("div", {class: "titem"}, el("div", {class: "tt"}, it.topic, el("span", {class: "chip " + it.status, text: it.status})),
      el("div", {class: "tm", text: (it.tags.length ? "#" + it.tags.join(" #") + " · " : "") + ((nicheInfo.options.find((o) => o.id === it.niche) || {}).label || it.niche)}));
    if (kind !== "trends") {
      const rm = el("button", {type: "button", class: "btn ghost", text: "Remove"});
      rm.onclick = () => run(rm, null, async () => {
        if (!await confirmModal("Remove this topic from the list?\n\n" + it.topic + "\n\nA backup of the list is made first.", "Remove topic", {danger: true, confirm: "Remove"})) return;
        const r = await api("/api/topics/remove", {kind, topic: it.topic}); renderLists(r.lists); await loadItems();
      });
      row.appendChild(rm);
    }
    box.appendChild(row);
  });
}
$("v-kind").onchange = () => { $("v-delete").hidden = !(allLists.find((l) => l.kind === $("v-kind").value) || {}).custom; loadItems().catch(showError); };
// choosing a list pre-fills the niche last used there, so adding to it is one paste and one click
$("a-kind").onchange = async () => {
  try {
    const d = await api("/api/topics/items?kind=" + encodeURIComponent($("a-kind").value));
    if (d.defaults) { $("a-niche").value = d.defaults.niche; $("a-desc").value = d.defaults.description || ""; nicheHints("a-niche", "a-niche-blurb", "a-desc-label"); }
  } catch (e) { /* the form still works without the pre-fill */ }
};
$("a-niche").onchange = () => nicheHints("a-niche", "a-niche-blurb", "a-desc-label");
$("n-niche").onchange = () => nicheHints("n-niche", "n-niche-blurb", "n-desc-label");
$("t-niche").onchange = () => nicheHints("t-niche", "t-niche-blurb", "t-desc-label");
$("tr-niche").onchange = () => nicheHints("tr-niche", null, "tr-desc-label");
$("tr-save").onclick = () => run($("tr-save"), null, async () => {
  const d = await api("/api/niches/trends", {niche: $("tr-niche").value, description: $("tr-desc").value});
  await notify("Saved", "Trend topics will follow: " + d.label + ".");
});
let allLists = [];
const listLabel = (kind) => ((allLists.find((l) => l.kind === kind) || {}).label) || kind;
// The three pickers always offer every list, including the ones you created yourself.
function fillListSelects(lists) {
  const fill = (id, kinds) => {
    const sel = $(id), keep = sel.value; sel.textContent = "";
    lists.filter((l) => kinds.includes(l.kind) || (l.custom && kinds.includes("custom"))).forEach((l) =>
      sel.appendChild(el("option", {value: l.kind, text: l.custom ? l.label + " (your list)" : l.label + " (" + l.file + ")"})));
    if ([...sel.options].some((o) => o.value === keep)) sel.value = keep;
  };
  fill("a-kind", ["series", "parenting", "main", "custom"]); fill("t-kind", ["series", "parenting", "main", "custom"]);
  fill("v-kind", ["series", "parenting", "main", "trends", "custom"]);
  $("v-delete").hidden = !(lists.find((l) => l.kind === $("v-kind").value) || {}).custom;
}
function renderLists(lists) {
  allLists = lists; fillListSelects(lists);
  const box = $("topic-cards"); box.textContent = "";
  lists.forEach((l) => {
    box.appendChild(el("div", {class: "block"}, el("h2", {text: l.label}),
      el("p", {class: "counts", text: l.exists ? (l.total + " topics: " + l.done + " posted, " + l.pending + " waiting, " + l.failed + " failed. File: " + l.file) : "No list yet (" + l.file + ")."}),
      Object.keys(l.niches || {}).length ? el("p", {class: "hint", text: "Waiting by niche: " + Object.entries(l.niches).map(([k, v]) => ((nicheInfo.options.find((o) => o.id === k) || {}).label || k) + " " + v).join(", ")}) : "",
      l.next.length ? el("p", {text: "Next: " + l.next.join(", ")}) : el("p", {class: "hint", text: l.kind === "trends" ? "Filled automatically by the daily trend search." : "Nothing waiting."})));
  });
}
function readFileInto(input, target) {
  input.onchange = (e) => {
    const f = e.target.files[0]; if (!f) return;
    const rd = new FileReader();
    rd.onload = () => { target.value = String(rd.result); notify("File loaded", f.name + " is now in the box. Check it, then click the button to save.", "info"); };
    rd.readAsText(f);
  };
}
readFileInto($("a-file"), $("a-text")); readFileInto($("t-file"), $("t-text"));
const KIND_LABELS = new Proxy({}, {get: (_t, kind) => listLabel(kind)});

const newTimes = () => timeBoxes("n-times", timesOf("n-times"), +$("n-n").value, ["20:00", "22:00"]);
$("n-post").onchange = () => { $("n-post-box").hidden = !$("n-post").checked; if ($("n-post").checked) newTimes(); };
$("n-n").onchange = newTimes;
$("n-save").onclick = () => run($("n-save"), null, async () => {
  const name = $("n-name").value.trim();
  if (name.length < 2) throw new Error("Give the new list a name first, for example Marriage Advice.");
  if ($("n-niche").value === "other" && $("n-desc").value.trim().length < nicheInfo.min) throw new Error("For Other, describe the niche in at least a sentence: who it is for, the tone, and how each story should be developed.");
  const post = $("n-post").checked, times = post ? timesOf("n-times") : [];
  if (post && !times.length) throw new Error("Choose a time to post, or untick Post from this list automatically.");
  const d = await api("/api/lists/create", {name, niche: $("n-niche").value, description: $("n-desc").value, text: $("n-text").value,
                                            schedule: {enabled: post, times}});
  renderLists(d.lists); const c = d.created;
  $("n-name").value = ""; $("n-desc").value = ""; $("n-text").value = ""; $("n-post").checked = false; $("n-post-box").hidden = true;
  $("a-kind").value = c.id; $("v-kind").value = c.id; $("v-delete").hidden = false;
  await loadItems();
  await notify("List created", "\u201c" + c.name + "\u201d is ready" + (c.added ? " with " + c.added + " topic" + (c.added === 1 ? "" : "s") : ", and it is empty for now") + ".\n\n" +
    (c.added ? "" : "Add topics to it with Add topics below. ") +
    (c.scheduled ? "It will post at " + c.scheduled.join(" and ") + " each day. Make sure the automatic-posting timer is installed on the Schedule tab." :
     c.schedule_error ? "It was created, but the posting schedule could not be saved: " + c.schedule_error + "\nSet it on the Schedule tab." :
     "To post from it automatically, open the Schedule tab and switch it on."), c.schedule_error ? "warn" : "success");
});
$("v-delete").onclick = () => run($("v-delete"), null, async () => {
  const kind = $("v-kind").value, name = listLabel(kind);
  if (!await confirmModal("Delete the list \u201c" + name + "\u201d?\n\nIt stops posting and disappears from the page. Its topic file is kept in topic_lists/backups, and videos already made are not touched.", "Delete list", {danger: true, confirm: "Delete list"})) return;
  const d = await api("/api/lists/delete", {kind}); renderLists(d.lists);
  await loadItems(); await notify("List deleted", "\u201c" + d.deleted.deleted + "\u201d was removed." + (d.deleted.backup ? "\nA copy of its topics is in " + d.deleted.backup + "." : ""));
});
$("a-save").onclick = () => run($("a-save"), null, async () => {
  if ($("a-niche").value === "other" && $("a-desc").value.trim().length < nicheInfo.min) throw new Error("For Other, describe the niche in at least a sentence: who it is for, the tone, and how each story should be developed.");
  if (!$("a-text").value.trim()) throw new Error("Type or paste at least one topic first.");
  const kind = $("a-kind").value;
  const d = await api("/api/topics/save", {kind, mode: "append", text: $("a-text").value, niche: $("a-niche").value, description: $("a-desc").value, apply_all: $("a-apply").checked});
  renderLists(d.lists); const r = d.saved;
  $("a-text").value = ""; $("a-file").value = "";
  let msg = r.added ? "Added " + r.added + " new topic" + (r.added === 1 ? "" : "s") + " to " + KIND_LABELS[kind] + "." : "Nothing new was added.";
  if (r.duplicates) msg += "\n" + r.duplicates + " already in the list, so skipped.";
  if (r.already_posted) msg += "\n" + r.already_posted + " of the new ones were posted before and will be skipped when posting.";
  msg += "\nThe list now has " + r.total + " topics.";
  if (r.applied_all) msg += "\nThe chosen niche now applies to every topic in this list.";
  if (r.added_topics && r.added_topics.length) msg += "\n\nAdded:\n\u2022 " + r.added_topics.join("\n\u2022 ");
  await notify(r.added ? "Topics added" : "No new topics", msg, r.added ? "success" : "warn");
  $("v-kind").value = kind; await loadItems();
});
$("t-save").onclick = () => run($("t-save"), null, async () => {
  if ($("t-niche").value === "other" && $("t-desc").value.trim().length < nicheInfo.min) throw new Error("For Other, describe the niche in at least a sentence: who it is for, the tone, and how each story should be developed.");
  if (!$("t-text").value.trim()) throw new Error("Paste or load the new list first.");
  const kind = $("t-kind").value;
  if (!await confirmModal("Replace the whole " + KIND_LABELS[kind] + " list with what you pasted?\n\nThe current list is backed up first. If you only want to add topics, use Add topics above instead.", "Replace list", {danger: true, confirm: "Replace the list"})) return;
  const d = await api("/api/topics/save", {kind, mode: "replace", text: $("t-text").value, niche: $("t-niche").value, description: $("t-desc").value});
  renderLists(d.lists); const r = d.saved;
  $("t-text").value = ""; $("t-file").value = "";
  await notify("List replaced", KIND_LABELS[kind] + " now has " + r.total + " topics (" + r.duplicates + " duplicates skipped)." + (r.backup ? "\nThe old list was backed up." : ""));
  $("v-kind").value = kind; await loadItems();
});
$("t-default").onclick = () => run($("t-default"), null, async () => {
  if (!await confirmModal("Replace the Story Behind series list with the 66 books? Your current list is backed up first.", "Use the 66 books", {danger: true, confirm: "Replace"})) return;
  const d = await api("/api/topics/default", {}); renderLists(d.lists);
  await notify("Done", "The series list is now the 66 books (" + d.saved.total + " topics).");
  await loadItems();
});

// ---- look and sound
let look = null, lookInfo = null, curFmt = "short", pvTimer = null, pvSeq = {short: 0, long: 0};
const LK = {enabled: "l-enabled", position: "l-position", size: "l-size", outline: "l-outline", words: "l-words", color_text: "l-color-text",
            color_active: "l-color-active", color_outline: "l-color-outline", max_lines: "l-lines", highlight: "l-highlight", glow: "l-glow",
            pop: "l-pop", uppercase: "l-uppercase", bold: "l-bold"};
function fontOptions(current) {
  const sel = $("l-font"); sel.textContent = "";
  const fams = [...new Set(lookInfo.fonts.map((f) => f.family))];
  fams.forEach((f) => sel.appendChild(el("option", {value: f, text: f})));
  if (current && !fams.includes(current)) sel.appendChild(el("option", {value: current, text: current + " (not in the fonts folder)"}));
  sel.appendChild(el("option", {value: "__other", text: "Type a font name..."}));
  sel.value = current || (fams[0] || "__other");
  $("l-font-custom").hidden = sel.value !== "__other";
}
function fillControls() {
  const s = look[curFmt];
  Object.entries(LK).forEach(([k, id]) => { const n = $(id); if (n.type === "checkbox") n.checked = !!s[k]; else n.value = String(s[k]); });
  $("l-size").min = 20; $("l-size").max = curFmt === "short" ? 260 : 160;
  fontOptions(s.font);
  ["position", "size", "outline", "words"].forEach((k) => { $("l-" + k + "-v").textContent = s[k]; });
  const a = look.audio;
  $("l-bgm-on").checked = a.bgm_enabled; $("l-bgm-short").value = a.bgm_volume_short; $("l-bgm-long").value = a.bgm_volume_long; $("l-voice").value = a.voice_volume;
  $("l-bgm-short-v").textContent = a.bgm_volume_short; $("l-bgm-long-v").textContent = a.bgm_volume_long; $("l-voice-v").textContent = a.voice_volume;
}
function readControls() {
  const s = look[curFmt];
  Object.entries(LK).forEach(([k, id]) => { const n = $(id); s[k] = n.type === "checkbox" ? n.checked : (n.type === "range" || id === "l-lines" ? +n.value : n.value); });
  const f = $("l-font").value; s.font = f === "__other" ? ($("l-font-custom").value.trim() || s.font) : f;
  $("l-font-custom").hidden = f !== "__other";
  ["position", "size", "outline", "words"].forEach((k) => { $("l-" + k + "-v").textContent = s[k]; });
  const a = look.audio;
  a.bgm_enabled = $("l-bgm-on").checked; a.bgm_volume_short = +$("l-bgm-short").value; a.bgm_volume_long = +$("l-bgm-long").value; a.voice_volume = +$("l-voice").value;
  $("l-bgm-short-v").textContent = a.bgm_volume_short; $("l-bgm-long-v").textContent = a.bgm_volume_long; $("l-voice-v").textContent = a.voice_volume;
}
async function drawPreview(fmt) {
  if (!lookInfo.has_ffmpeg) { $("pv-msg").textContent = "Previews need ffmpeg, which was not found. Install it and reload."; return; }
  const seq = ++pvSeq[fmt];
  try {
    const d = await api("/api/look/preview", {fmt, style: look[fmt]});
    if (seq === pvSeq[fmt]) { $("pv-" + fmt).src = d.image; $("pv-msg").textContent = ""; }
  } catch (e) { $("pv-msg").textContent = e.message; }
}
function schedulePreview(fmt) { clearTimeout(pvTimer); pvTimer = setTimeout(() => drawPreview(fmt), 350); }
async function loadLook() {
  const d = await api("/api/look"); lookInfo = d; look = JSON.parse(JSON.stringify(d.look));
  fillControls();
  $("l-audio-hint").textContent = d.has_bgm ? "" : "No music file yet. Choose an .mp3 to use background music.";
  drawPreview("short"); drawPreview("long");
}
document.querySelectorAll('input[name="l-fmt"]').forEach((r) => r.addEventListener("change", () => { curFmt = r.value; fillControls(); }));
Object.values(LK).concat(["l-font", "l-font-custom"]).forEach((id) => { $(id).addEventListener("input", () => { readControls(); schedulePreview(curFmt); }); });
["l-bgm-on", "l-bgm-short", "l-bgm-long", "l-voice"].forEach((id) => $(id).addEventListener("input", readControls));
document.querySelectorAll("[data-pos]").forEach((b) => b.addEventListener("click", () => { $("l-position").value = b.dataset.pos; readControls(); schedulePreview(curFmt); }));
$("l-reset").onclick = () => { look[curFmt] = JSON.parse(JSON.stringify(lookInfo.defaults[curFmt])); fillControls(); schedulePreview(curFmt); };
function toBase64(buf) { let s = ""; const b = new Uint8Array(buf); for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768)); return btoa(s); }
$("l-font-file").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return; $("l-font-status").textContent = "Adding " + f.name + "...";
  const rd = new FileReader();
  rd.onload = async () => {
    try {
      const d = await api("/api/fonts/upload", {filename: f.name, data: toBase64(rd.result)});
      lookInfo.fonts = d.fonts; look[curFmt].font = d.family; fillControls(); schedulePreview(curFmt); $("l-font-status").textContent = "";
      notify("Font added", "Selected: " + d.family + ". Click Save look and sound to keep it.");
    } catch (err) { $("l-font-status").textContent = ""; showError(err, "Could not add the font"); }
  };
  rd.readAsArrayBuffer(f); e.target.value = "";
};
$("l-bgm-file").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return; $("l-audio-status").textContent = "Adding " + f.name + "...";
  const rd = new FileReader();
  rd.onload = async () => {
    try { const d = await api("/api/bgm/upload", {data: toBase64(rd.result)}); lookInfo.has_bgm = d.has_bgm; $("l-audio-hint").textContent = ""; $("l-audio-status").textContent = ""; notify("Music added", "The old file was kept as bgm.mp3.bak."); }
    catch (err) { $("l-audio-status").textContent = ""; showError(err, "Could not add the music"); }
  };
  rd.readAsArrayBuffer(f); e.target.value = "";
};
$("l-mix").onclick = () => run($("l-mix"), $("l-err"), async () => {
  readControls(); const d = await api("/api/audio/preview", {audio: look.audio, fmt: curFmt});
  const a = $("l-audio"); a.hidden = false; a.src = d.audio; a.play().catch(() => {});
  $("l-audio-status").textContent = "Playing the " + curFmt + " mix.";
});
$("l-save").onclick = () => run($("l-save"), null, async () => {
  readControls(); const d = await api("/api/look", {look}); lookInfo = d; look = JSON.parse(JSON.stringify(d.look));
  await notify("Look and sound saved", "The next video you make uses this look.");
});

// ---- create a video
let makeInfo = null, pollTimer = null, curJob = null;
const mwords = (t) => t.replace(/\[[^\]]*\]/g, " ").split(/\s+/).filter(Boolean).length;
function countHints() {
  const wl = mwords($("m-script-long").value), ws = mwords($("m-script-short").value);
  $("m-count-long").textContent = wl ? "(" + wl + " words, about " + (wl / 150).toFixed(1) + " minutes)" : "";
  $("m-count-short").textContent = ws ? "(" + ws + " words, about " + Math.round(ws / 2.5) + " seconds)" : "";
}
function uploadHints() {
  const on = $("m-upload").checked; $("m-upload-opts").hidden = !on;
  if (!on || !makeInfo) return;
  const n = ($("m-long").checked ? 1 : 0) + ($("m-short").checked ? 1 : 0), q = makeInfo.quota;
  $("m-quota").textContent = $("m-p-youtube").checked
    ? "YouTube will use " + n.toLocaleString() + " upload request(s). Estimated remaining today: " + q.remaining.toLocaleString() + " (room for " + q.uploads_left + " upload" + (q.uploads_left === 1 ? "" : "s") + ")."
    : "";
}
async function loadMake() {
  const d = await api("/api/make/options"); makeInfo = d;
  nicheInfo = {options: d.niche_options, min: d.min_other};
  fillNicheSelect($("m-niche"), $("m-niche").value || "christian"); nicheHints("m-niche", "m-niche-blurb", "m-desc-label");
  ["youtube", "facebook", "instagram"].forEach((p) => {
    const box = $("m-p-" + p); box.disabled = !d.configured[p]; if (!d.configured[p]) box.checked = false;
    box.parentElement.title = d.configured[p] ? "" : "Not set up yet. Add its keys on the keys tabs.";
  });
  if (!$("m-privacy").dataset.set) { $("m-privacy").value = d.privacy; $("m-privacy").dataset.set = "1"; }
  if (!$("m-upload").dataset.set) { ["youtube", "facebook", "instagram"].forEach((p) => { if (d.configured[p]) $("m-p-" + p).checked = true; }); $("m-upload").dataset.set = "1"; }
  uploadHints(); countHints(); renderHistory(d.jobs);
  const running = d.jobs.find((j) => j.state === "running" || j.state === "queued");
  if (running && curJob !== running.id) trackJob(running.id);
  else if (!curJob && d.busy === "scheduler") $("m-idle").textContent = "A scheduled video is being made right now. You can start yours when it finishes.";
}
$("m-niche").onchange = () => nicheHints("m-niche", "m-niche-blurb", "m-desc-label");
["m-script-long", "m-script-short"].forEach((id) => $(id).addEventListener("input", countHints));
["m-upload", "m-long", "m-short", "m-p-youtube"].forEach((id) => $(id).addEventListener("change", uploadHints));
function stepIcon(status) { return {done: ["ok", "\u2713"], running: ["warn", "\u2026"], failed: ["bad", "\u2715"], pending: ["", "\u2022"]}[status] || ["", "\u2022"]; }
function renderJob(st) {
  $("m-idle").hidden = true;
  const ul = $("m-steps"); ul.textContent = "";
  st.steps.forEach((s) => { const [cls, ic] = stepIcon(s.status);
    ul.appendChild(el("li", {}, el("span", {class: "ic " + cls, text: ic}), el("div", {text: s.label + (s.detail ? ": " + s.detail : "")}))); });
  const log = $("m-log"); log.hidden = !st.log.length; log.textContent = st.log.join("\n"); log.scrollTop = log.scrollHeight;
  const res = $("m-result"); res.textContent = "";
  if (st.state === "failed" || st.state === "cancelled") res.appendChild(el("p", {class: "err", text: st.error || "Failed."}));  // stays as a record in the panel; the modal announces it once
  if (st.state === "done" && st.result) {
    const r = st.result, vids = el("div", {class: "vids"});
    [["long", "vl", "Long video"], ["short", "vs", "Short video"]].forEach(([k, cls, label]) => {
      if (!r[k]) return;
      const url = "/media/" + encodeURIComponent(r[k]) + "?t=" + encodeURIComponent(TOKEN);
      vids.appendChild(el("figure", {class: cls, style: "margin:0"}, el("video", {controls: "", preload: "metadata", src: url}),
        el("figcaption", {}, label + ": " + (r[k + "_title"] || ""), " ", el("a", {href: url + "&download=1", text: "Download"}))));
    });
    res.appendChild(vids);
    if (r.long_chapters && r.long_chapters.length) res.appendChild(el("p", {class: "hint", text: "Chapters: " + r.long_chapters.map((c) => c[0] + " " + c[1]).join(", ")}));
    res.appendChild(el("p", {class: "hint", text: "Saved in the videos folder: " + [r.long, r.short].filter(Boolean).join(", ")}));
    if (r.upload) {
      const ul2 = el("ul", {class: "checks"});
      Object.entries(r.upload).forEach(([k, v]) => ul2.appendChild(el("li", {}, el("span", {class: "ic " + (v.ok ? "ok" : "bad"), text: v.ok ? "\u2713" : "\u2715"}),
        el("div", {text: k.replace(/_/g, " ") + ": " + v.detail}))));
      res.appendChild(ul2);
    }
  }
  const active = st.state === "running" || st.state === "queued";
  $("m-stop").hidden = !active; $("m-go").disabled = active;
}
function renderHistory(list) {
  const ul = $("m-history"); ul.textContent = "";
  if (!list.length) ul.appendChild(el("li", {}, el("span", {class: "ic", text: "-"}), el("div", {class: "hint", text: "Nothing made from this page yet."})));
  list.forEach((j) => { const cls = j.state === "done" ? "ok" : (j.state === "running" || j.state === "queued" ? "warn" : "bad");
    const row = el("li", {}, el("span", {class: "ic " + cls, text: j.state === "done" ? "\u2713" : (cls === "warn" ? "\u2026" : "\u2715")}),
      el("div", {}, j.title + " (" + j.formats.join(" + ") + (j.upload ? ", uploaded" : ", generated only") + ")"));
    row.style.cursor = "pointer"; row.onclick = () => trackJob(j.id); ul.appendChild(row); });
}
const announced = new Set();
async function trackJob(id) {
  curJob = id; clearTimeout(pollTimer);
  let sawActive = false;
  const tick = async () => {
    try {
      const st = await api("/api/make/status?id=" + encodeURIComponent(id)); renderJob(st);
      if (st.state === "running" || st.state === "queued") { sawActive = true; pollTimer = setTimeout(tick, 2000); }
      else {
        $("m-go").disabled = false; $("m-stop").hidden = true;
        api("/api/make/options").then((d) => { makeInfo = d; renderHistory(d.jobs); uploadHints(); });
        if (sawActive && !announced.has(id)) {      // tell the person once, in a modal, how this video ended
          announced.add(id);
          if (st.state === "done") notify("Your video is ready", "It is saved in the videos folder and shown in the Progress panel." + (st.result && st.result.upload ? "\n\nUpload results are listed there too." : ""));
          else if (st.state === "failed") notify("The video could not be made", st.error || "It failed.", "error", {detail: (st.log || []).slice(-8).join("\n")});
        }
      }
    } catch (e) { showError(e); }
  };
  tick();
}
$("m-go").onclick = () => run($("m-go"), null, async () => {
  const body = {topic: $("m-topic").value, title: $("m-title").value, script_long: $("m-script-long").value, script_short: $("m-script-short").value,
    formats: {long: $("m-long").checked, short: $("m-short").checked}, niche: $("m-niche").value, description: $("m-desc").value,
    upload: $("m-upload").checked, privacy: $("m-privacy").value,
    platforms: ["youtube", "facebook", "instagram"].filter((p) => $("m-p-" + p).checked)};
  if (body.niche === "other" && body.description.trim().length < nicheInfo.min) throw new Error("For Other, describe the niche in at least a sentence: who it is for, the tone, and how each story should be developed.");
  const d = await api("/api/make/start", body); trackJob(d.id);
});
$("m-stop").onclick = () => run($("m-stop"), $("m-err"), async () => {
  if (!curJob || !await confirmModal("Stop this video? Anything already made is kept in the videos folder.", "Stop the video", {danger: true, confirm: "Stop it", cancel: "Keep going"})) return;
  renderJob(await api("/api/make/cancel", {id: curJob}));
});

// ---- Accounts & Channels
async function loadAccounts() {
  const setup = await api('/api/standalone/status');
  $('standalone-status').textContent = 'Google developer setup: ' + (setup.google ? 'configured' : 'required') + ' · Meta: ' + (setup.meta ? 'configured' : 'required');
  $('standalone-redirect').textContent = setup.meta_redirect;

  const d = await api('/api/accounts');
  const list = $('acc-list'); list.replaceChildren();
  $('acc-msg').textContent = d.active ? 'Active publishing profile: ' + d.active : 'No active profile selected.';
  if (!d.profiles.length) list.append(el('p', {class:'status', text:'No saved profiles yet. Connect an account above, then save it.'}));
  const selectedProfiles = new Set();
  const removeProfiles = $('acc-remove-profiles');
  removeProfiles.disabled = true;
  removeProfiles.onclick = async () => {
    const names = [...selectedProfiles];
    if (!names.length || !await confirmModal('Remove selected profiles?\n\n'+names.join('\n')+'\n\nThis does not revoke Google or Meta access.', 'Remove profiles', {danger:true,confirm:'Remove'})) return;
    await run(removeProfiles,null,async()=>{try {for(const name of names) await api('/api/accounts/delete',{name});} finally {await loadAccounts();}});
    removeProfiles.disabled = true;
  };
  for (const p of d.profiles) {
    const card = el('article', {class:'profile-card' + (p.active ? ' is-active' : '')});
    const pick = el('input',{type:'checkbox',class:'profile-pick','aria-label':'Select profile '+p.name+' for removal'});
    pick.disabled = p.active; if(p.active) pick.title='Switch profiles before removing this profile';
    pick.onchange=()=>{if(pick.checked) selectedProfiles.add(p.name); else selectedProfiles.delete(p.name); removeProfiles.disabled=!selectedProfiles.size;};
    const head = el('div',{class:'profile-head'},pick,
      el('span',{class:'profile-avatar',text:(p.name||'?').slice(0,1).toUpperCase()}),
      el('div',{class:'profile-identity'},el('strong',{text:p.name}),el('span',{class:'profile-label',text:'Multi-channel publishing profile'})),
      el('span',{class:'profile-state',text:p.active?'✓ Active':'Inactive'}));
    const summary=el('div',{class:'profile-summary'}), platforms=el('div',{class:'profile-platforms'});
    const selected=new Map();
    const remove=el('button',{class:'btn ghost',type:'button',text:'Remove selected accounts'}); remove.disabled=true;
    let busy=false;
    async function change(items,action){
      if(busy)return; busy=true;
      card.querySelectorAll('button,input').forEach(n=>n.disabled=true);
      try {for(const item of items) await api('/api/accounts/destination',{name:p.name,id:item.id,action});}
      catch(e){await showError(e);} finally {await loadAccounts();}
    }
    remove.onclick=async()=>{const items=[...selected.values()];if(items.length && await confirmModal('Remove selected accounts from '+p.name+'?\n\n'+items.map(x=>x.name).join('\n'),'Remove accounts',{danger:true,confirm:'Remove'})) await change(items,'remove');};
    for(const [label,kind,cls,symbol] of [['YouTube','youtube','yt','▶'],['Facebook','facebook','fb','f'],['Instagram','instagram','ig','◎']]){
      const rows=(p.destinations||[]).filter(x=>x.platform===kind), members=rows.filter(x=>x.member);
      summary.append(el('div',{class:'profile-stat'},el('span',{class:'profile-label',text:label}),el('strong',{text:members.filter(x=>x.enabled).length+' / '+members.length}),el('span',{class:'profile-label',text:'Enabled'})));
      const group=el('section',{class:'destination-group'},el('div',{class:'profile-platform'},el('span',{class:'profile-icon '+cls,text:symbol}),el('strong',{class:'profile-platform-info',text:label}),el('span',{class:'profile-label',text:members.length+' accounts'})));
      for(const item of rows){
        const check=el('input',{type:'checkbox',class:'profile-pick','aria-label':'Select '+item.name+' for removal'});check.disabled=!item.member;
        check.onchange=()=>{if(check.checked)selected.set(item.id,item);else selected.delete(item.id);remove.disabled=!selected.size;};
        const toggle=el('button',{type:'button',class:'profile-switch',role:'switch','aria-checked':String(item.enabled),'aria-label':'Publishing for '+item.name});
        toggle.onclick=()=>change([item],item.enabled?'disable':'enable');
        group.append(el('div',{class:'destination-row'},check,el('div',{class:'profile-platform-info'},el('strong',{text:item.name}),el('span',{class:item.enabled?'profile-selected':'profile-unselected',text:item.enabled?'Publishing enabled':item.member?'Publishing disabled':'Available · switch on to add'})),toggle));
      }
      const on=el('button',{class:'btn ghost',type:'button',text:'Enable all'}),off=el('button',{class:'btn ghost',type:'button',text:'Disable all'});
      on.disabled=!members.some(x=>!x.enabled);off.disabled=!members.some(x=>x.enabled);
      on.onclick=()=>change(members.filter(x=>!x.enabled),'enable');off.onclick=()=>change(members.filter(x=>x.enabled),'disable');
      if(!rows.length)group.append(el('p',{class:'status',text:'No connected accounts'}));
      group.append(el('div',{class:'destination-tools'},on,off));platforms.append(group);
    }
    card.append(head,summary,platforms,el('div',{class:'destination-tools'},remove));
    if(p.active)card.append(el('p',{class:'profile-footer',text:'✓ Currently selected for future uploads'}));
    else {const use=el('button',{class:'btn',type:'button',text:'Use this profile'});use.onclick=()=>run(use,null,async()=>{await api('/api/accounts/use',{name:p.name});await loadAccounts();await refreshStatus();});card.append(use);}
    list.append(card);
  }
}
$('accounts-shortcut').onclick = (e) => { e.preventDefault(); showTab('accounts'); };
let accPoll = null;
function stopAccPoll() { if (accPoll) clearInterval(accPoll); accPoll = null; }
function connectMessage(message) { $('acc-connect-status').textContent = message; }
$('standalone-google-file').onchange = async (e) => {
  try {
    const j = JSON.parse(await e.target.files[0].text());
    if (!j.installed) throw new Error('Download a Desktop app OAuth client JSON, not a Web client.');
    await api('/api/connect/google/developer', j.installed);
    await loadAccounts(); await notify('Google configured', 'Click Connect Google / YouTube to authorize your channel.');
  } catch (err) { await showError(err, 'Google developer setup failed'); }
  finally { e.target.value = ''; }
};
$('acc-setup-google').onclick = () => showTab('youtube');
$('acc-setup-meta').onclick = () => showTab('meta');
$('acc-meta-developer-save').onclick = () => run($('acc-meta-developer-save'), null, async () => {
  await api('/api/connect/meta/developer', {app_id:$('acc-meta-app-id').value, app_secret:$('acc-meta-app-secret').value});
  $('acc-meta-app-secret').value = ''; await loadAccounts(); await notify('Meta app saved', 'Now click Connect Facebook / Instagram.');
});
$('acc-google').onclick = () => run($('acc-google'), null, async () => {
  stopAccPoll();
  const r = await api('/api/connect/google', {});
  const res = await signInModal({title: 'Connect Google / YouTube', url: r.auth_url, openLabel: 'Open Google sign-in',
    intro: 'Google sign-in opens in a new tab. Choose your account and approve access, then come back: this box closes by itself.',
    poll: async () => { const st = await api('/api/yt/status'); return st.error ? {error: st.error} : (st.connected ? {done: true, missing: st.missing || []} : null); }});
  if (!res) return;
  if (res.error) { await showError(new Error(res.error), 'Google sign-in did not finish'); return; }
  if (res.missing && res.missing.includes('upload videos')) { await notify('Upload permission missing', 'Google connected, but the permission to upload videos was left unticked, so nothing could be posted. Click Connect again and leave every box ticked.', 'error'); return; }
  const d = await api('/api/connect/google/channels');
  if (!d.channels.length) { await notify('No YouTube channels found', 'No YouTube channels were found for that Google account.', 'warn'); return; }
  const id = await choiceModal('Choose your YouTube channel', 'Uploads will go to the channel you pick.', d.channels.map((ch) => ({label: ch.name, value: ch.id})));
  if (!id) return;
  const ch = d.channels.find((x) => x.id === id);
  const saved = await api('/api/connect/google/select', {channel_id: id});
  if (saved.profile_updated) { await loadAccounts(); connectMessage('YouTube saved: ' + ch.name + '. Active profile updated.'); await notify('YouTube saved', 'Your active profile now includes this channel.'); return; }
  connectMessage('YouTube connected: ' + ch.name + '. Save a named profile below.');
  await notify('YouTube connected', ch.name + ' is connected.\n\nSave a named profile below to keep it.');
});
$('acc-meta').onclick = () => run($('acc-meta'), null, async () => {
  stopAccPoll();
  const r = await api('/api/connect/meta', {});
  const res = await signInModal({title: 'Connect Facebook / Instagram', url: r.auth_url, openLabel: 'Open Facebook sign-in',
    intro: 'Facebook sign-in opens in a new tab. Approve access to your Page, then come back: this box closes by itself.',
    poll: async () => { const st = await api('/api/connect/meta/pages'); return st.error ? {error: st.error} : (st.ready ? {done: true, pages: st.pages} : null); }});
  if (!res) return;
  if (res.error) { await showError(new Error(res.error), 'Facebook sign-in did not finish'); return; }
  if (!res.pages.length) { await notify('No Pages returned', 'Check Page access and the Meta app permissions, then try again.', 'warn'); return; }
  const id = await choiceModal('Choose your Facebook Page', 'Posts go to this Page; Instagram posts go to the account linked to it.',
    res.pages.map((pg) => ({label: pg.name + (pg.ig_username ? ' \u00b7 Instagram @' + pg.ig_username : ''), value: pg.id})));
  if (!id) return;
  const pg = res.pages.find((x) => x.id === id);
  const saved = await api('/api/connect/meta/select', {page_id: id});
  if (saved.profile_updated) { await loadAccounts(); connectMessage('Facebook / Instagram reconnected. Active profile updated.'); return; }
  connectMessage('Facebook connected: ' + pg.name + '. Save a named profile below.');
  await notify('Facebook connected', pg.name + ' is connected.\n\nSave a named profile below to keep it.');
});
$('acc-save').onclick = () => run($('acc-save'), $('acc-err'), async () => {
  const name = $('acc-name').value.trim();
  if (!/^[a-zA-Z0-9_-]{1,48}$/.test(name)) throw new Error('Enter a profile name using letters, numbers, _ or -.');
  let overwrite = false;
  const current = await api('/api/accounts');
  if (current.profiles.some(p => p.name === name)) {
    if (!await confirmModal('Replace saved profile "' + name + '" with the currently connected accounts?')) return;
    overwrite = true;
  }
  await api('/api/accounts/save', {name, overwrite});
  await loadAccounts();
  await notify('Profile saved', 'Profile "' + name + '" is saved. It never starts an upload by itself.');
});


// ---- publication recovery (read-only interface)

let recoveryBusy = false;
let recoveryDestinations = [];
let recoveryInspection = null;
let recoveryApproval = null;

function invalidateRecoveryApproval() {
  recoveryApproval = null;
  $("recovery-approval").textContent =
    "No active recovery approval.";
}

function recoveryContext() {
  return JSON.stringify({
    ...recoverySelection(),
    profile: $("recovery-profile").textContent
  });
}

function recoverySelection() {
  return {
    video: $("recovery-video").value,
    destination: $("recovery-destination").value
  };
}

function recoveryClear() {
  recoveryInspection = null;
  invalidateRecoveryApproval();
  $("recovery-result").textContent = "";
  $("recovery-status").textContent =
    "Inspect the selected publication record.";

  const selected = recoveryDestinations.find(
    d => d.id === $("recovery-destination").value
  );

  $("recovery-selection").textContent = selected
    ? selected.platform + " - " + selected.name +
      (selected.enabled ? " (enabled)" : " (disabled)")
    : "No destination selected.";

  recoveryControls();
}

function recoveryControls() {
  const selection = recoverySelection();
  const ready = Boolean(
    selection.video && selection.destination
  );

  $("recovery-inspect").disabled =
    recoveryBusy || !ready;

  $("recovery-remote").disabled =
    recoveryBusy || !ready;

  const selected = recoveryDestinations.find(
    d => d.id === selection.destination
  );

  const inspected = recoveryInspection &&
    recoveryInspection.context === recoveryContext();

  const action = inspected
    ? recoveryInspection.action : "";

  const instagram = ready && selected &&
    selected.platform === "instagram";

  const approval = recoveryApproval &&
    recoveryApproval.context === recoveryContext()
    ? recoveryApproval : null;

  $("recovery-preview").disabled =
    recoveryBusy || !instagram || !selected.enabled ||
    !["inspect_container", "verify_ready_container"].includes(action);

  $("recovery-publish").disabled =
    recoveryBusy || !instagram || !selected.enabled ||
    !approval || approval.kind !== "publish";

  $("recovery-reconcile-preview").disabled =
    recoveryBusy || !instagram || action !== "verify_media";

  $("recovery-reconcile").disabled =
    recoveryBusy || !instagram ||
    !approval || approval.kind !== "reconcile";

  $("recovery-refresh").disabled = recoveryBusy;
  $("recovery-video").disabled = recoveryBusy;
  $("recovery-destination").disabled = recoveryBusy;
}

async function recoveryTask(fn) {
  if (recoveryBusy) return;

  recoveryBusy = true;
  recoveryControls();

  try {
    await fn();
  } catch (e) {
    recoveryInspection = null;
    invalidateRecoveryApproval();
    $("recovery-status").textContent =
      (e.data && e.data.detail)
        || "Recovery request failed. Refresh and inspect again.";

    $("recovery-result").textContent = "";
  } finally {
    recoveryBusy = false;
    recoveryControls();
  }
}

async function loadRecovery() {
  await recoveryTask(async () => {
    const old = recoverySelection();
    recoveryInspection = null;
    invalidateRecoveryApproval();

    $("recovery-status").textContent =
      "Loading local videos and destinations...";

    $("recovery-result").textContent = "";

    const data = await api(
      "/api/recovery/options", {}
    );

    $("recovery-profile").textContent =
      "Active profile: " +
      (data.profile || "No active profile");

    const videos = $("recovery-video");
    const destinations = $("recovery-destination");

    videos.textContent = "";
    destinations.textContent = "";

    recoveryDestinations = data.destinations || [];

    videos.appendChild(
      new Option("Select a video", "")
    );

    destinations.appendChild(
      new Option("Select a destination", "")
    );

    (data.videos || []).forEach(v => {
      const size = (v.size / 1048576).toFixed(1);

      videos.appendChild(
        new Option(
          v.name + " (" + size + " MB)",
          v.name
        )
      );
    });

    recoveryDestinations.forEach(d => {
      destinations.appendChild(
        new Option(
          d.platform.toUpperCase() + " - " + d.name +
          (d.enabled ? "" : " (disabled)"),
          d.id
        )
      );
    });

    videos.value = old.video;
    destinations.value = old.destination;

    if (!videos.value) videos.selectedIndex = 0;
    if (!destinations.value) destinations.selectedIndex = 0;

    recoveryClear();

    if (!(data.videos || []).length) {
      $("recovery-status").textContent =
        "No eligible local MP4 videos found.";
    } else if (!recoveryDestinations.length) {
      $("recovery-status").textContent =
        "No destinations in the active account profile.";
    }
  });
}

function renderRecovery(data) {
  const result = $("recovery-result");
  result.textContent = "";

  const add = (label, value) => {
    if (value === undefined || value === null) return;

    const line = document.createElement("p");
    const heading = document.createElement("strong");

    heading.textContent = label + ": ";
    line.appendChild(heading);
    line.appendChild(
      document.createTextNode(String(value))
    );

    result.appendChild(line);
  };

  const recovery = data.recovery || {};
  const remote = data.remote || {};

  add("Platform", data.platform);
  add("Action", data.action);
  add("Container ID", data.container_id);
  add("Media ID", data.media_id);
  add("Container status", data.status_code);
  add("Verified permalink", data.permalink);

  if (data.publication_requested === true) {
    add("Publication request", "Submitted; verify before continuing.");
  }

  if (data.remote_verified === true) {
    add("Remote verification", "Verified");
  }

  if (typeof data.publication_successful === "boolean") {
    add(
      "Local publication record",
      data.publication_successful
        ? "Successful"
        : "Not confirmed"
    );
  }

  add("Recovery action", recovery.action);
  add("Recommendation", recovery.message);
  add("Container ID", recovery.container_id);
  add("Media ID", recovery.media_id);

  add("Remote status", remote.status_code);
  add("Remote action", remote.action);
  add("Remote verification", remote.detail);
  add("Verified permalink", remote.permalink);

  $("recovery-status").textContent =
    data.detail || "Inspection completed.";
}

async function inspectRecovery(remote) {
  await recoveryTask(async () => {
    const selection = recoverySelection();
    recoveryInspection = null;
    invalidateRecoveryApproval();

    if (!selection.video || !selection.destination) {
      throw new Error("Select a video and destination.");
    }

    $("recovery-result").textContent = "";

    $("recovery-status").textContent = remote
      ? "Checking remote publication status..."
      : "Inspecting local publication record...";

    const data = await api(
      "/api/recovery/inspect",
      {...selection, remote}
    );

    renderRecovery(data);

    if (data.ok === true &&
        data.publication_successful === false &&
        data.recovery) {
      recoveryInspection = {
        context: recoveryContext(),
        action: data.recovery.action
      };
    }
  });
}

$("recovery-refresh").onclick = loadRecovery;

$("recovery-video").onchange = recoveryClear;

$("recovery-destination").onchange = recoveryClear;

$("recovery-inspect").onclick =
  () => inspectRecovery(false);

$("recovery-remote").onclick =
  () => inspectRecovery(true);

recoveryControls();



// ---- controlled recovery actions

async function previewRecovery(kind) {
  await recoveryTask(async () => {
    invalidateRecoveryApproval();

    const selection = recoverySelection();
    const context = recoveryContext();

    $("recovery-status").textContent =
      "Verifying existing publication checkpoint...";

    const endpoint = kind === "publish"
      ? "/api/recovery/preview"
      : "/api/recovery/reconcile-preview";

    const data = await api(endpoint, selection);

    renderRecovery(data);

    if (data.ok !== true ||
        data.destination !== selection.destination ||
        context !== recoveryContext()) {
      return;
    }

    if (kind === "publish" &&
        data.action === "review_publish" &&
        data.status_code === "FINISHED" &&
        /^[0-9a-f]{64}$/.test(data.approval_id || "") &&
        /^[0-9]{1,32}$/.test(data.container_id || "")) {

      recoveryApproval = {
        kind,
        context,
        approvalId: data.approval_id,
        containerId: data.container_id
      };

      $("recovery-approval").textContent =
        "Container verified. Review and approve publication.";

    } else if (
        kind === "reconcile" &&
        data.action === "review_reconciliation" &&
        data.remote_verified === true &&
        /^[0-9a-f]{64}$/.test(data.approval_id || "") &&
        /^[0-9]{1,32}$/.test(data.media_id || "") &&
        data.permalink) {

      recoveryApproval = {
        kind,
        context,
        approvalId: data.approval_id,
        mediaId: data.media_id,
        permalink: data.permalink
      };

      $("recovery-approval").textContent =
        "Published media verified. Approve local reconciliation.";
    }
  });
}

async function approveRecovery(kind) {
  await recoveryTask(async () => {
    const approval = recoveryApproval;
    const selection = recoverySelection();

    if (!approval ||
        approval.kind !== kind ||
        approval.context !== recoveryContext()) {
      invalidateRecoveryApproval();
      return;
    }

    // Approval is single-use in the browser.
    invalidateRecoveryApproval();

    const publishing = kind === "publish";

    const message = [
      "Video: " + selection.video,
      "Destination: " + selection.destination,
      publishing
        ? "Container: " + approval.containerId
        : "Media: " + approval.mediaId,
      publishing
        ? "This will request publication on Instagram."
        : "This updates the local publication record only.",
      publishing
        ? "The Reel may become publicly visible."
        : "No new video will be uploaded or published."
    ].join("\n\n");

    const dialog = modal({
      title: publishing
        ? "Approve Instagram publication"
        : "Approve publication reconciliation",
      message,
      cancelValue: false,
      buttons: [
        {label: "Cancel", value: false},
        {
          label: publishing
            ? "Publish on Instagram"
            : "Reconcile local record",
          value: true,
          primary: true
        }
      ]
    });

    const approved = await dialog.promise;

    if (approved !== true) {
      $("recovery-approval").textContent =
        "Cancelled. Preview again before approving.";
      return;
    }

    if (approval.context !== recoveryContext()) {
      $("recovery-approval").textContent =
        "Selection changed. Preview again.";
      return;
    }

    recoveryInspection = null;

    $("recovery-status").textContent = publishing
      ? "Submitting approved publication..."
      : "Verifying and reconciling publication...";

    const body = publishing
      ? {
          ...selection,
          approval_id: approval.approvalId,
          confirm: "PUBLISH"
        }
      : {
          ...selection,
          approval_id: approval.approvalId,
          confirm: "RECONCILE"
        };

    const endpoint = publishing
      ? "/api/recovery/publish"
      : "/api/recovery/reconcile";

    const data = await api(endpoint, body);

    renderRecovery(data);

    $("recovery-approval").textContent =
      "Operation finished. Inspect the record again.";
  });
}

$("recovery-preview").onclick =
  () => previewRecovery("publish");

$("recovery-publish").onclick =
  () => approveRecovery("publish");

$("recovery-reconcile-preview").onclick =
  () => previewRecovery("reconcile");

$("recovery-reconcile").onclick =
  () => approveRecovery("reconcile");


// ---- start
$("where").textContent = ENV_PATH;
// Load the saved values first and independently, so one slow or failing tab can never leave the panel saying "not set".
refreshStatus().catch((e) => showError(e, "Could not read your settings"));
try { showTab("accounts"); } catch (e) { console.error(e); }
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Local keys wizard for Chizzify.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--env-file", default=ENV_FILE, help="Env file to update (default: project chizzify.env; legacy home fallback)")
    ap.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically.")
    args = ap.parse_args()
    ENV_FILE = os.path.expanduser(args.env_file)
    serve(args.port, open_browser=not args.no_browser)
