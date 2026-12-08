import os
import io
import sys
import json
import asyncio
import subprocess
import argparse
import re
import time
import random
import shutil
import shlex
import importlib.util
import datetime
import requests
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import envload       # loads project settings (with legacy fallback), sets the working folder, forces UTF-8 output (all operating systems)
envload.init()
import gemini_models   # retries and model fallback when Google's Gemini is busy

import publishers
import multi_accounts as multi
import multi_publish
import quota
import niches
import store
import captions as capstyle      # subtitle style and audio mix (shared with the setup-page preview)

if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
    print("GEMINI_API_KEY is not set. Add it with the keys wizard:  python src/setup_keys.py", file=sys.stderr)

def _make_client():
    """Use the key from chizzify.env explicitly. (If GOOGLE_API_KEY is also exported in the shell, the library would
    silently prefer it over GEMINI_API_KEY, which looks like 'the key I saved is ignored'.)"""
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not envload.configured_value(key):
        key = (os.environ.get("GOOGLE_API_KEY") or "").strip()
    return genai.Client(api_key=key) if envload.configured_value(key) else genai.Client()


# Initialize the Google Gen AI client
client = _make_client()

# First-choice text model. If Google says it is busy (503) or unavailable, gemini_models tries the fallbacks in order.
TEXT_MODEL = gemini_models.model_chain()[0]
GeminiUnavailable = gemini_models.GeminiUnavailable
GeminiKeyError = gemini_models.GeminiKeyError


def gemini_generate(contents, config, waits=gemini_models.WAITS):
    """Every text call goes through here: patient retries on 'busy', then the next model, then a clear error."""
    return gemini_models.call_with_fallback(
        lambda model: client.models.generate_content(model=model, contents=contents, config=config), waits=waits)

# Caption font. Put its .ttf file in the fonts folder (python install.py fetches Lilita One) or set CHIZZIFY_FONT.
FONT_NAME = os.environ.get("CHIZZIFY_FONT", "Lilita One")
# Folder with the caption font file (e.g. LilitaOne-Regular.ttf). Default: ~/chizzify/fonts
FONTS_DIR = os.environ.get("CHIZZIFY_FONTS_DIR", os.path.join(envload.ROOT, "fonts"))

# Strictest Gemini safety filters for sexual, hateful, harassing and dangerous content.
SAFETY_SETTINGS = [
    types.SafetySetting(category=cat, threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE)
    for cat in (
        types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
    )
]

BLOCKED_TERMS = {
    "nude", "naked", "nsfw", "sexy", "erotic", "lingerie", "bikini", "topless", "porn",
    "sex", "adult", "fetish", "explicit", "underwear", "boudoir", "sensual",
}

def is_query_safe(text: str) -> bool:
    words = set(w.strip(".,!?-").lower() for w in text.split())
    return not (words & BLOCKED_TERMS)

def is_image_safe(file_path: str) -> bool:
    """Ask Gemini to moderate the image. Fails CLOSED: any error, block or doubt counts as unsafe."""
    with open(file_path, "rb") as f:
        data = f.read()
    try:
        return _moderate_once(data)
    except GeminiKeyError:
        raise
    except Exception as e:
        print(f"  Moderation check failed ({str(e)[:80]}); treating image as unsafe.")
        return False

def _moderate_once(data: bytes) -> bool:
    resp = gemini_generate(
        contents=[
            types.Part.from_bytes(data=data, mime_type="image/jpeg"),
            "You are a strict content moderator for a video channel for all audiences. "
            "Does this image contain ANY nudity, sexual or suggestive content, lingerie/swimwear "
            "focus, graphic violence, gore, or anything inappropriate for children? "
            'Reply ONLY with JSON: {"safe": true} if it is completely clean, otherwise {"safe": false}.',
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json", temperature=0, safety_settings=SAFETY_SETTINGS
        ),
        waits=(4, 10),      # one picture must not hold up a whole video for minutes
    )
    return json.loads(resp.text).get("safe") is True

class Scene(BaseModel):
    scene_number: int
    spoken_narration: str = Field(description="The text to be read aloud by the text-to-speech engine.")
    visual_prompt: str = Field(description="A highly descriptive, vivid prompt for a vertical 9:16 background image.")
    image_search_query: str = Field(
        description="2-4 word search phrase for a real stock photo that fits this scene's mood "
                    "(landscapes, objects, nature, light, architecture). Concrete and photographable. "
                    "Never include people's names or abstract concepts. Example: 'olive trees sunset'."
    )

class VideoScript(BaseModel):
    title: str = Field(description="Curiosity-driven YouTube title, MAX 60 characters, no hashtags or emojis.")
    topic: str
    youtube_description: str = Field(description="1-2 sentence YouTube description that teases the video and includes natural keywords.")
    tags: list[str] = Field(description="5-8 short YouTube tags, no hashtags.")
    hashtags: list[str] = Field(
        description="8-12 relevant, popular hashtags for Christian faith Shorts, WITHOUT the # symbol, "
                    "single words or short camel-case phrases, no spaces. Mix topic-specific ones "
                    "(book name, theme) with popular faith ones. Must be truthful and relevant to the video.")
    scenes: list[Scene]

MIN_WORDS, MAX_WORDS, TARGET_WORDS = 145, 185, 165   # ~63-80s of narration at ~2.3 words/second
MIN_SCENES, MAX_SCENES = 6, 9
CTA_FALLBACK = (" Like this video, share it with someone who needs to hear this, comment your answer below, "
                "and subscribe right now so you never miss our next video!")

def _count_words(script: dict) -> int:
    return sum(len(sc["spoken_narration"].split()) for sc in script["scenes"])

def _has_cta(text: str) -> bool:
    t = text.lower()
    return all(w in t for w in ("like", "share", "comment", "subscribe"))

CURRENT_KIND = "main"     # set by run_queue: "main", "trends" or "series"


def _niche_for(topic: str) -> tuple[str, str]:
    try:
        return store.niche_for(topic, CURRENT_KIND)
    except Exception:
        return niches.DEFAULT, ""


def _build_script_prompt(topic: str, feedback: str = "", niche: str | None = None, description: str | None = None) -> str:
    if niche is None:
        niche, description = _niche_for(topic)
    description = description or ""
    if niche != niches.DEFAULT:
        return niches.build_short_prompt(niche, topic, description, MIN_SCENES, feedback)
    return _christian_script_prompt(topic, feedback + niches.guidance_block(description))


def _christian_script_prompt(topic: str, feedback: str = "") -> str:
    return f"""You are a top YouTube Shorts scriptwriter. Write a vertical video script about: {topic}

LENGTH: {MIN_SCENES}-8 scenes. The spoken narration across ALL scenes must total 155-175 words
(about 65-75 seconds when read aloud). Count the words carefully.

STRUCTURE
1. Scene 1 is the HOOK, 12-20 words. It must stop the scroll in the first 3 seconds with a shocking fact,
   a bold claim, a surprising contradiction or a provocative question. Never open with a greeting,
   "Welcome", "Today", "In this video" or a generic introduction.
2. Middle scenes deliver real value. Use short, punchy sentences, speak directly to "you", one idea per scene.
   End most scenes with an open loop or a twist that makes people keep watching
   (for example "But here is the part almost nobody tells you...").
3. Around the middle, ask viewers a question and invite them to answer it in the comments.
4. The FINAL scene is the CALL TO ACTION, 30-45 words, with real urgency. It must clearly tell viewers to
   LIKE the video, SHARE it with someone who needs it, COMMENT, and SUBSCRIBE right now so they do not miss
   the next video, which is coming soon. Use the words "like", "share", "comment" and "subscribe".

STYLE: energetic, clear, emotionally engaging, accurate. No false claims or fake statistics. For faith or
sensitive topics stay respectful and reverent. If you cite Scripture, only cite verses you are certain of,
name the reference, and never invent or misquote a verse.
VALUES: everything must reflect Philippians 4:8: true, honest, pure, lovely, of good report, virtuous and
uplifting. Stay positive and encouraging. Avoid controversy, politics, denominational disputes, attacks on
other people or religions, medical advice or promises of healing or wealth, and predictions about dates.
TRADITIONAL READINGS: when the topic connects a book, passage or figure to Jesus through typology or
Christian tradition rather than an explicit statement in that text, present it honestly as how Christians
have traditionally read it (for example "Christians have long seen...", "Many believers read this as...",
"Early Christian writers pointed to...") instead of claiming the original author said it outright.
Where the New Testament itself makes the connection, say so and name the reference. Keep the hook bold and
confident, and keep this framing natural, never apologetic or hedging. Narration is read by a text-to-speech voice, so write plain
spoken sentences only: no emojis, hashtags, markdown, stage directions or scene labels.

IMAGES: for every scene give image_search_query: a 2-4 word phrase for a real stock photo that fits the mood
(landscapes, nature, objects, light, architecture). Each scene's phrase must be different. Never use people's
names or abstract ideas; use things a camera can photograph. Also give a visual_prompt describing the scene.

Also write: a curiosity-driven title of at most 60 characters (no hashtags or emojis; hashtags are added
automatically), a short youtube_description, 5-8 tags, and 8-12 hashtags (without the # symbol) that are
popular in Christian faith content on YouTube Shorts and also truthful for this specific video: mix
topic-specific hashtags (the book of the Bible, the theme, the title of Jesus discussed) with popular faith
hashtags such as christian, biblestudy, jesuschrist, godisgood or fyp. Never use misleading or unrelated tags.
{feedback}"""

def generate_episode_content(topic: str, niche: str | None = None, description: str | None = None) -> dict:
    """Step 1: Ask Gemini for a 60-80 second script with a hook, engagement and a call to action."""
    print(f"[{topic}] Generating fresh script & visual prompts via Gemini...")
    best, feedback = None, ""

    for attempt in range(1, 4):
        try:
            response = gemini_generate(
                contents=_build_script_prompt(topic, feedback, niche, description),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=VideoScript,
                    temperature=0.8,
                    safety_settings=SAFETY_SETTINGS,
                ),
            )
            script = json.loads(response.text)
        except (GeminiUnavailable, GeminiKeyError):
            raise          # already retried patiently across several models; more drafts would not help
        except Exception as e:
            print(f"  Script attempt {attempt} failed: {str(e)[:150]}")
            time.sleep(5)
            continue

        words, n_scenes = _count_words(script), len(script["scenes"])
        cta_ok = _has_cta(script["scenes"][-1]["spoken_narration"])
        print(f"  Draft {attempt}: {n_scenes} scenes, {words} words, call-to-action {'ok' if cta_ok else 'missing'}")

        if best is None or abs(words - TARGET_WORDS) < abs(best[0] - TARGET_WORDS):
            best = (words, script)
        if MIN_WORDS <= words <= MAX_WORDS and MIN_SCENES <= n_scenes <= MAX_SCENES and cta_ok:
            best = (words, script)
            break
        feedback = (f"\nYour previous draft had {words} words and {n_scenes} scenes. "
                    f"Rewrite it with 155-175 total narration words, {MIN_SCENES}-8 scenes, and a final scene "
                    "that clearly says like, share, comment and subscribe.")

    if best is None:
        raise RuntimeError("Gemini did not return a usable script after 3 attempts.")

    script = best[1]
    for i, sc in enumerate(script["scenes"], start=1):
        sc["scene_number"] = i
    if not _has_cta(script["scenes"][-1]["spoken_narration"]):
        script["scenes"][-1]["spoken_narration"] += CTA_FALLBACK  # guarantee the call to action
    return script

def generate_fallback_card(scene_num: int, visual_prompt: str, output_dir: str = "temp_assets", size=(1080, 1920)) -> str:
    """Fallback: a plain 9:16 text card made locally with Pillow (used if AI image generation fails)."""
    os.makedirs(output_dir, exist_ok=True)
    file_path = os.path.join(output_dir, f"scene_{scene_num}.jpg")

    print(f"Generating local 9:16 visual asset for Scene {scene_num}...")

    width, height = size
    image = Image.new("RGB", (width, height), color=(15, 23, 42)) # Deep slate background
    draw = ImageDraw.Draw(image)

    margin = 80
    words = visual_prompt.split()
    lines = []
    current_line = []

    for word in words:
        current_line.append(word)
        if len(current_line) >= 8:
            lines.append(" ".join(current_line))
            current_line = []
    if current_line:
        lines.append(" ".join(current_line))

    formatted_text = f"SCENE {scene_num}\n\n" + "\n".join(lines)

    font = None
    for font_path in ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                      "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                      "/Library/Fonts/Arial Bold.ttf",
                      "C:/Windows/Fonts/arialbd.ttf"):
        try:
            font = ImageFont.truetype(font_path, 54)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()

    draw.text((margin, height // 3), formatted_text, fill=(248, 250, 252), font=font)

    image.save(file_path, "JPEG")
    print(f"Saved asset -> {file_path}")
    return file_path

IMAGE_MODELS = [
    m.strip() for m in os.environ.get(
        "GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image,gemini-3.1-flash-image-preview"
    ).split(",") if m.strip()
]
IMAGE_STYLE_SUFFIX = (
    ", vertical 9:16 composition, cinematic, highly detailed, "
    "no text, no letters, no captions, no watermark, no logos"
)

def _fit_to_vertical(img: Image.Image, size=(1080, 1920)) -> Image.Image:
    """Scale to cover 1080x1920, then center-crop, so any returned size/ratio fits the video frame."""
    img = img.convert("RGB")
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - tw) // 2, (img.height - th) // 2
    return img.crop((left, top, left + tw, top + th))

GEMINI_IMAGES_DISABLED = False  # flips to True after a "limit: 0" error, so we don't retry every scene

def generate_ai_image(visual_prompt: str, file_path: str, aspect: str = "9:16", size=(1080, 1920)) -> bool:
    """Generate a real image with Gemini's image models. Returns True on success."""
    global GEMINI_IMAGES_DISABLED
    if GEMINI_IMAGES_DISABLED:
        return False
    for model in IMAGE_MODELS:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=visual_prompt + (IMAGE_STYLE_SUFFIX if aspect == "9:16" else IMAGE_STYLE_SUFFIX.replace("vertical 9:16", "horizontal 16:9")),
                    config=types.GenerateContentConfig(
                        response_modalities=["TEXT", "IMAGE"],
                        image_config=types.ImageConfig(aspect_ratio=aspect),
                        safety_settings=SAFETY_SETTINGS,
                    ),
                )
                for cand in response.candidates or []:
                    parts = (cand.content.parts if cand.content else None) or []
                    for part in parts:
                        if part.inline_data and part.inline_data.data:
                            img = Image.open(io.BytesIO(part.inline_data.data))
                            _fit_to_vertical(img, size).save(file_path, "JPEG", quality=92)
                            if is_image_safe(file_path):
                                return True
                            print(f"  [{model}] image failed moderation; discarding.")
                            os.remove(file_path)
                            return False
                print(f"  [{model}] returned no image (prompt may have been blocked).")
                break  # a blocked prompt won't succeed on retry; try the next model
            except Exception as e:
                msg = str(e)
                if "limit: 0" in msg:
                    print("  Gemini image generation has no quota on this key (free tier, limit: 0). Skipping it.")
                    GEMINI_IMAGES_DISABLED = True
                    return False
                print(f"  [{model}] attempt {attempt + 1} failed: {msg[:200]}")
                time.sleep(4)
    return False

USED_PHOTO_IDS: set = set()

def fetch_stock_photo(query: str, file_path: str, orientation: str = "portrait", size=(1080, 1920)) -> bool:
    """Download a real portrait photo from Pexels (free key: https://www.pexels.com/api/). Returns True on success."""
    api_key = os.environ.get("PEXELS_API_KEY")
    if not api_key or not query.strip():
        return False
    if not is_query_safe(query):
        print(f"  Search phrase '{query}' contains a blocked term; skipping stock photos.")
        return False
    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": api_key},
            params={"query": query, "orientation": orientation, "size": "large", "per_page": 15},
            timeout=30,
        )
        resp.raise_for_status()
        wanted = (lambda p: p["height"] > p["width"]) if orientation == "portrait" else (lambda p: p["width"] > p["height"])
        photos = [p for p in resp.json().get("photos", [])
                  if wanted(p) and p["id"] not in USED_PHOTO_IDS]
        if not photos:
            print(f"  No {orientation} photos found for '{query}'.")
            return False
        random.shuffle(photos)
        for photo in photos[:5]:
            img_resp = requests.get(photo["src"]["original"], timeout=60)
            img_resp.raise_for_status()
            img = Image.open(io.BytesIO(img_resp.content))
            _fit_to_vertical(img, size).save(file_path, "JPEG", quality=92)
            USED_PHOTO_IDS.add(photo["id"])
            if is_image_safe(file_path):
                print(f"  Photo by {photo.get('photographer', 'unknown')} on Pexels ({photo['url']})")
                return True
            print("  Photo rejected by moderation; trying another.")
            os.remove(file_path)
        return False
    except Exception as e:
        print(f"  Pexels download failed: {str(e)[:200]}")
        return False

def generate_scene_asset(scene_num: int, visual_prompt: str, output_dir: str = "temp_assets",
                         search_query: str = "", orientation: str = "portrait") -> str:
    """Step 2a: Scene background. Tries Gemini image generation, then a Pexels stock photo, then a Pillow card."""
    os.makedirs(output_dir, exist_ok=True)
    file_path = os.path.join(output_dir, f"scene_{scene_num}.jpg")

    aspect, size = ("9:16", (1080, 1920)) if orientation == "portrait" else ("16:9", (1920, 1080))
    print(f"Creating image for Scene {scene_num}...")
    if generate_ai_image(visual_prompt, file_path, aspect, size):
        print(f"Saved AI image -> {file_path}")
        return file_path

    if fetch_stock_photo(search_query or " ".join(visual_prompt.split()[:4]), file_path, orientation, size):
        print(f"Saved stock photo ('{search_query}') -> {file_path}")
        return file_path

    print(f"No image source worked for Scene {scene_num}; using fallback text card.")
    return generate_fallback_card(scene_num, visual_prompt, output_dir, size)

class ServiceOutage(Exception):
    """An outside service (such as the voice service) is down. It is not the topic's fault, so it must NOT count
    as a failure against the topic."""


class QuotaBlocked(ServiceOutage):
    """Today's YouTube quota cannot cover another upload. Not the topic's fault; it is retried after the reset."""


# Voice settings (all optional, set in your settings file):
#   CHIZZIFY_VOICE   narrator voice for the Microsoft service, e.g. en-US-AndrewNeural
#   TTS_FALLBACK     auto (default) | kokoro | espeak | command | none   what to use if the Microsoft voice is down
#                    auto = Kokoro if it is installed, otherwise none
#   KOKORO_VOICE     voice for the Kokoro fallback (default am_liam)
#   TTS_COMMAND      for TTS_FALLBACK=command: a program plus arguments that reads text on stdin and writes a WAV file.
#                    Put {out} where the WAV path goes; if there is no {out}, "--output_file <path>" is added at the end.
VOICE_NAME = os.environ.get("CHIZZIFY_VOICE", "en-US-AndrewNeural")
TTS_FALLBACK = os.environ.get("TTS_FALLBACK", "auto").strip().lower() or "auto"
TTS_COMMAND = os.environ.get("TTS_COMMAND", "").strip()
KOKORO_VOICE = os.environ.get("KOKORO_VOICE", "am_liam")
KOKORO_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kokoro_tts.py")
VOICE_ENGINE = "edge"     # "edge" (Microsoft) or "local" (fallback); decided once per run by preflight_voice()


class _EdgeVoiceFailed(Exception):
    pass


def fallback_engine() -> str:
    """Which local voice will be used if the Microsoft voice is down: kokoro, espeak, command or none."""
    if TTS_FALLBACK == "auto":      # Kokoro if it is installed, otherwise no fallback (never a robotic voice by surprise)
        return "kokoro" if importlib.util.find_spec("kokoro") else "none"
    return TTS_FALLBACK


def fallback_ready() -> bool:
    engine = fallback_engine()
    if engine == "kokoro":
        return importlib.util.find_spec("kokoro") is not None
    if engine == "espeak":
        return bool(shutil.which("espeak-ng") or shutil.which("espeak"))
    if engine == "command":
        return bool(TTS_COMMAND)
    return False


def _run_voice(args: list, text: str, timeout: int) -> None:
    try:
        subprocess.run(args, input=text, text=True, encoding="utf-8", check=True, capture_output=True, timeout=timeout)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"Fallback voice failed: {(e.stderr or str(e))[-300:]}") from e
    except FileNotFoundError as e:
        raise ServiceOutage(f"Fallback voice program not found: {e}") from e


def estimate_word_boundaries(text: str, duration_s: float) -> list[dict]:
    """Voices without word timing: spread the real audio length over the words by length, with a longer
    pause after punctuation. Same shape (100-nanosecond ticks) as the Microsoft word-boundary events."""
    words = text.split()
    if not words or duration_s <= 0:
        return []
    weights = [len(w) + (5 if w[-1] in ".!?" else 2 if w[-1] in ",;:" else 0) for w in words]
    total, t, out = float(sum(weights)), 0.0, []
    for w, wt in zip(words, weights):
        d = duration_s * wt / total
        out.append({"text": w, "offset": int(t * 1e7), "duration": int(d * 1e7)})
        t += d
    return out


async def _edge_voice(text: str, audio_path: str, rate: str, attempts: int = 3) -> list[dict]:
    last = None
    for attempt in range(attempts):
        try:
            # edge-tts 7.x defaults to SentenceBoundary, which never emits WordBoundary events;
            # ask for WordBoundary so captions follow the real speech.
            communicate = edge_tts.Communicate(text, VOICE_NAME, rate=rate, boundary="WordBoundary")
            boundaries = []
            with open(audio_path, "wb") as f_audio:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f_audio.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        boundaries.append({"text": chunk["text"], "offset": chunk["offset"],
                                           "duration": chunk["duration"]})
            if os.path.getsize(audio_path) > 0:
                return boundaries
            last = RuntimeError("no audio received")
        except Exception as e:
            last = e
        if attempt < attempts - 1:
            await asyncio.sleep(3 * (attempt + 1))
    raise _EdgeVoiceFailed(str(last)[:200])


def _local_voice(text: str, audio_path: str, rate: str) -> list[dict]:
    """Fallback voice that runs on this computer. Slower speech/speed from `rate` is applied with ffmpeg."""
    wav = audio_path + ".wav"
    engine = fallback_engine()
    if engine == "espeak":
        exe = shutil.which("espeak-ng") or shutil.which("espeak")
        if not exe:
            raise ServiceOutage("TTS_FALLBACK=espeak but espeak-ng is not installed.")
        _run_voice([exe, "-v", "en-us", "-s", "160", "-w", wav, "--stdin"], text, 300)
    elif engine == "kokoro":
        _run_voice([sys.executable, KOKORO_SCRIPT, "--output_file", wav, "--voice", KOKORO_VOICE], text, 900)
    elif engine == "command" and TTS_COMMAND:
        parts = [p.strip('"') for p in shlex.split(TTS_COMMAND, posix=(os.name != "nt"))]
        if any("{out}" in p for p in parts):
            parts = [p.replace("{out}", wav) for p in parts]
        else:
            parts += ["--output_file", wav]
        _run_voice(parts, text, 900)
    else:
        raise ServiceOutage("No fallback voice is configured.")

    try:
        pct = int(rate.replace("%", "").replace("+", "") or 0)
    except ValueError:
        pct = 0
    factor = max(0.5, min(2.0, 1 + pct / 100))
    af = f"atempo={factor:.3f}" if abs(factor - 1) > 0.01 else "anull"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", wav, "-af", af,
                    "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k", audio_path], check=True)
    os.remove(wav)
    return estimate_word_boundaries(text, get_duration(audio_path))


async def preflight_voice() -> None:
    """Check the voice service BEFORE spending Gemini/Pexels calls on a video. Picks the voice engine for the run."""
    global VOICE_ENGINE
    VOICE_ENGINE = "edge"
    probe = os.path.join("temp_assets", "_voice_probe.mp3")
    os.makedirs("temp_assets", exist_ok=True)
    try:
        await _edge_voice("Voice check.", probe, "+0%", attempts=2)
        return
    except _EdgeVoiceFailed as e:
        reason = str(e)
    finally:
        if os.path.exists(probe):
            os.remove(probe)
    if fallback_ready():
        VOICE_ENGINE = "local"
        print(f"!! Microsoft voice service unavailable ({reason[:90]}). Using the local fallback voice "
              f"(engine: {fallback_engine()}) for this video.")
        return
    raise ServiceOutage(
        f"The Microsoft voice service is rejecting requests ({reason[:120]}). This is an outage on their side, "
        "not a problem with your topic, so nothing was counted against it. The run will be retried at the next slot. "
        "To keep posting during outages, install the backup voice (see the setup guide: Kokoro).")


async def synthesize_voice(text: str, audio_path: str, rate: str) -> list[dict]:
    if VOICE_ENGINE == "local":
        return _local_voice(text, audio_path, rate)
    return await _edge_voice(text, audio_path, rate)


async def generate_scene_audio_and_captions(scene_num: int, text: str, output_dir: str = "temp_assets",
                                            rate: str = "+0%", fmt: str = "short") -> tuple[str, str]:
    """Step 2b: Generate voiceover audio and precise karaoke subtitles with Spring Pop animation using edge-tts."""
    os.makedirs(output_dir, exist_ok=True)
    audio_path = os.path.join(output_dir, f"scene_{scene_num}.mp3")
    ass_path = os.path.join(output_dir, f"scene_{scene_num}.ass")

    print(f"Generating voiceover audio & karaoke captions for Scene {scene_num}...")
    word_boundaries = await synthesize_voice(text, audio_path, rate)

    if not word_boundaries:
        word_boundaries = estimate_word_boundaries(text, get_duration(audio_path))
    with open(ass_path, "w", encoding="utf-8") as f_ass:
        f_ass.write(capstyle.build_ass(word_boundaries, capstyle.load_style(fmt), capstyle.CANVAS[fmt]))

    print(f"Saved captions -> {ass_path}")
    return audio_path, ass_path

def get_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)

def assemble_video_with_ffmpeg(num_scenes: int, output_dir: str = "temp_assets", final_output: str = "output.mp4",
                               size=(1080, 1920), captions: bool = True, fps: int = 30):
    fmt = "long" if size[0] > size[1] else "short"
    look = capstyle.load_look()
    captions = captions and look[fmt]["enabled"]          # subtitles are on unless switched off in the setup page
    """Step 3: Fast-render scene clips with burned-in subtitles, then stitch and mix BGM."""
    print("\n=== Assembling Final Video with Burned-in Subtitles & BGM ===")

    list_file_path = os.path.join(output_dir, "concat_list.txt")
    scene_videos = []

    for i in range(1, num_scenes + 1):
        img_path = os.path.join(output_dir, f"scene_{i}.jpg")
        audio_path = os.path.join(output_dir, f"scene_{i}.mp3")
        ass_path = os.path.join(output_dir, f"scene_{i}.ass")
        scene_mp4 = os.path.join(output_dir, f"scene_{i}.mp4")

        escaped_ass_path = ass_path.replace("\\", "/").replace(":", "\\:")
        try:
            fonts_dir = os.path.relpath(FONTS_DIR)
        except ValueError:          # Windows: different drive
            fonts_dir = FONTS_DIR
        fonts_dir = os.path.normpath(fonts_dir).replace("\\", "/").replace(":", "\\:")
        fontopt = f":fontsdir='{fonts_dir}'" if os.path.isdir(FONTS_DIR) else ""
        duration = get_duration(audio_path)

        # Slow left-right drift over a slightly enlarged photo keeps still images feeling alive.
        pan = f"t/{duration:.3f}" if i % 2 else f"(1-t/{duration:.3f})"
        w, h = size
        sw, sh = int(round(w * 1.15 / 2)) * 2, int(round(h * 1.15 / 2)) * 2      # 1242x2208 for 1080x1920
        vf = f"[0:v]scale={sw}:{sh},crop={w}:{h}:x='(iw-ow)*{pan}':y='(ih-oh)/2'"
        vf += f",subtitles='{escaped_ass_path}'{fontopt}[v]" if captions else "[v]"
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-loop", "1", "-framerate", str(fps), "-i", img_path,
            "-i", audio_path,
            "-filter_complex", vf,
            "-map", "[v]",
            "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast",
            "-c:a", "aac", "-profile:a", "aac_low",
            "-ar", "48000", "-ac", "2",
            "-b:a", "192k",
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-t", f"{duration:.3f}",
            scene_mp4
        ]

        print(f"Rendering Scene {i} clip" + (" with animated subtitles..." if captions else "..."))
        subprocess.run(cmd, check=True)
        scene_videos.append(scene_mp4)

    with open(list_file_path, "w") as f:
        for sv in scene_videos:
            f.write(f"file '{os.path.basename(sv)}'\n")

    temp_merged = os.path.join(output_dir, "merged_temp.mp4")
    concat_cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat",
        "-safe", "0",
        "-i", list_file_path,
        "-c", "copy",
        "-movflags", "+faststart",
        temp_merged
    ]
    print(f"Stitching scenes together...")
    subprocess.run(concat_cmd, check=True)

    audio = look["audio"]
    voice, music = audio["voice_volume"], audio["bgm_volume_" + fmt] if audio["bgm_enabled"] else 0
    bgm_file = capstyle.bgm_path()
    if os.path.exists(bgm_file) and music > 0:
        print(f"Mixing background music into the final video (voice {voice}%, music {music}%)...")
        bgm_cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", temp_merged,
            "-stream_loop", "-1", "-i", bgm_file,
            "-filter_complex", capstyle.mix_filter(voice, music),
            "-map", "0:v",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-profile:a", "aac_low",
            "-ar", "48000", "-ac", "2",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-shortest",
            final_output
        ]
        subprocess.run(bgm_cmd, check=True)
    elif voice != 100:
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", temp_merged, "-af", f"volume={voice / 100:.3f}",
                        "-c:v", "copy", "-c:a", "aac",
                        "-profile:a", "aac_low",
                        "-ar", "48000", "-ac", "2",
                        "-b:a", "192k",
                        "-movflags", "+faststart",
                        final_output], check=True)
    else:
        os.replace(temp_merged, final_output)

    print(f"Success! Final video generated: {final_output}")

YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/youtube.force-ssl"]

class YouTubeAuthError(ServiceOutage):
    """The saved YouTube sign-in cannot be used. Nothing is wrong with the topic, so it is never counted as a failed topic."""


def _explain_refresh_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "invalid_grant" in low:
        return ("Google says the saved YouTube sign-in has expired or was revoked (invalid_grant). If your Google Cloud app is still in "
                "'Testing', Google expires the sign-in after 7 days: publish the app (Google Auth platform, Audience, Publish app), then "
                "sign in again under Accounts & Channels. Reconnect the same channel to update the active profile, or save and select a new profile.")
    if "invalid_scope" in low:
        return ("Google rejected the permissions in the saved YouTube sign-in (invalid_scope). Sign in with Google again under "
                "Accounts & Channels and leave every permission box ticked. " + text[:120])
    if "invalid_client" in low or "unauthorized_client" in low:
        return ("Google does not accept the YouTube client ID or secret saved in chizzify.env (" + text[:100] +
                "). Re-enter them under Setup, YouTube, or sign in again under Accounts & Channels.")
    return "Could not refresh the YouTube sign-in: " + text[:200]


def _granted_scopes(access_token: str):
    """The permissions Google says this sign-in really has, or None if Google could not be asked."""
    try:
        r = requests.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": access_token}, timeout=10)
        return set((r.json().get("scope") or "").split()) if r.status_code == 200 else None
    except Exception:
        return None


def get_youtube_service():
    """Build an authenticated YouTube client from a long-lived refresh token (works headless in CI)."""
    # Resolve Chizzify's persisted configuration even when invoked directly or
    # from a job spawned with a minimal environment.
    import envload
    envload.init()
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    # Local fallback: read client id/secret from client_secret.json
    if (not client_id or not client_secret) and os.path.exists("client_secret.json"):
        with open("client_secret.json") as f:
            installed = json.load(f)["installed"]
        client_id = client_id or installed["client_id"]
        client_secret = client_secret or installed["client_secret"]

    if not all(envload.configured_value(v) for v in (client_id, client_secret, refresh_token)):
        raise YouTubeAuthError(
            "YouTube is not connected yet. Open the setup page, Accounts & Channels, and sign in with Google "
            "(or fill in YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET and YOUTUBE_REFRESH_TOKEN)."
        )

    # No scope list here on purpose: asking Google for permissions the sign-in was not granted makes the refresh fail with
    # invalid_scope, even though the token itself is fine. Without a list Google uses exactly what was granted.
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    try:
        creds.refresh(Request())
    except Exception as exc:                       # RefreshError and network errors alike
        raise YouTubeAuthError(_explain_refresh_error(exc)) from exc
    granted = _granted_scopes(creds.token)
    if granted is not None:
        if not any(s.endswith("/youtube.upload") or s.endswith("/auth/youtube") for s in granted):
            raise YouTubeAuthError("The saved YouTube sign-in does not include permission to upload videos. Sign in with Google again "
                                   "under Accounts & Channels and leave every permission box ticked.")
        if not any(s.endswith("/youtube.force-ssl") or s.endswith("/auth/youtube") for s in granted):
            print("  Note: this YouTube sign-in cannot manage playlists, so videos will upload but will not be added to playlists. "
                  "Sign in again and tick every permission box to fix that.")
    youtube = build("youtube", "v3", credentials=creds)
    expected = os.environ.get("YOUTUBE_CHANNEL_ID", "").strip()
    if expected and expected != "12345":
        actual = youtube.channels().list(part="id", mine=True).execute().get("items", [])
        if {c["id"] for c in actual} != {expected}:
            raise YouTubeAuthError("Connected Google account does not own the selected YouTube channel. Reconnect the selected account before uploading.")
    return youtube

def upload_to_youtube(video_path: str, title: str, description: str, tags: list[str] | None = None,
                      privacy: str = "private", category_id: str = "27", short: bool = True) -> str:
    """Step 4: Upload the finished video to YouTube (resumable upload with retries). Returns the video URL."""
    print("\n=== Uploading to YouTube ===")
    youtube = get_youtube_service()

    if short and "#shorts" not in title.lower():
        title = f"{title[:90]} #Shorts"
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags or [],
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    quota.record(1, "upload attempt")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response, attempt = None, 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"Upload progress: {int(status.progress() * 100)}%")
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and attempt < 8:
                attempt += 1
                wait = random.random() * (2 ** attempt)
                print(f"Transient error {e.resp.status}, retrying in {wait:.1f}s...")
                time.sleep(wait)
            else:
                raise  # 400/401/403 (quota, auth, unverified project) should fail loudly
        except (ConnectionError, TimeoutError) as e:
            if attempt >= 8:
                raise
            attempt += 1
            time.sleep(random.random() * (2 ** attempt))

    url = f"https://www.youtube.com/watch?v={response['id']}"
    print(f"Success! Uploaded: {url} (privacy: {privacy})")
    return url

MIN_SECONDS, MAX_SECONDS, TARGET_SECONDS = 60.0, 80.0, 70.0
CTA_DESCRIPTION = "\U0001F44D Like, \U0001F501 Share, \U0001F4AC Comment and \U0001F514 Subscribe so you never miss our next video!"

CORE_HASHTAGS = ["shorts", "viral", "faith", "bible", "Christ", "Jesus"]   # always first, in this order
TITLE_LIMIT = 99          # total title length, hashtags included
MAX_TOTAL_HASHTAGS = 15   # YouTube ignores ALL hashtags if a video has more than 15

def normalize_hashtags(words: list[str]) -> list[str]:
    """Clean, '#'-prefix and de-duplicate (case-insensitive), keeping order."""
    seen, out = set(), []
    for w in words:
        w = re.sub(r"[^A-Za-z0-9_]", "", w or "")
        if w and w.lower() not in seen:
            seen.add(w.lower())
            out.append("#" + w)
    return out

def build_title(base: str, hashtags: list[str], limit: int = TITLE_LIMIT) -> tuple[str, list[str]]:
    """Base title + as many hashtags (in priority order) as fit within `limit` characters."""
    base = " ".join(base.replace("#", "").split())
    if len(base) > 60:
        base = base[:60].rsplit(" ", 1)[0].rstrip(" ,:;-")
    title, used = base, []
    for tag in hashtags:
        if len(title) + 1 + len(tag) <= limit:
            title += " " + tag
            used.append(tag)
    return title, used

def plan_title_and_hashtags(script: dict, core: list[str] | None = None) -> tuple[str, list[str], list[str]]:
    """Returns (title, hashtags_in_title, extra_hashtags_for_description), at most 15 hashtags in total."""
    ordered = normalize_hashtags((core or CORE_HASHTAGS) + script.get("hashtags", []))
    title, in_title = build_title(script["title"], ordered)
    extra = [t for t in ordered if t not in in_title][: max(0, MAX_TOTAL_HASHTAGS - len(in_title))]
    return title, in_title, extra

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "video"

async def _synthesize_loop(scenes: list, rate: str, output_dir: str = "temp_assets", fmt: str = "short") -> float:
    total = 0.0
    for scene in scenes:
        audio_path, _ = await generate_scene_audio_and_captions(
            scene["scene_number"], scene["spoken_narration"], output_dir=output_dir, rate=rate, fmt=fmt)
        total += get_duration(audio_path)
    return total

async def synthesize_all(scenes: list, rate: str = "+0%", output_dir: str = "temp_assets", fmt: str = "short") -> float:
    """Generate voiceover + captions for every scene. Returns total narration length in seconds."""
    global VOICE_ENGINE
    try:
        return await _synthesize_loop(scenes, rate, output_dir, fmt)
    except _EdgeVoiceFailed as e:
        if not fallback_ready():
            raise ServiceOutage(f"The Microsoft voice service stopped responding mid-video ({e}). "
                                "Nothing was counted against the topic; it will be retried.") from e
        print("!! Microsoft voice failed mid-video; redoing the whole video with the fallback voice.")
        VOICE_ENGINE = "local"
        return await _synthesize_loop(scenes, rate, output_dir, fmt)

async def run_chizzify_pipeline(topic: str, upload: bool = False, privacy: str = "private",
                                extra_hashtags: list | None = None,
                                platforms: list[str] | None = None) -> dict:
    print(f"=== Chizzify Pipeline Started: {topic} ===")
    if upload and multi.selected() is None and not quota.can_spend(quota.UNITS["youtube_upload"]):
        raise QuotaBlocked(f"YouTube quota guard: {quota.used_today()} uploads used today, not enough left for another upload. Retrying after the reset.")
    if upload and multi.selected(platforms) == []: raise ServiceOutage("No enabled publishing destinations")
    await preflight_voice()
    script_data = generate_episode_content(topic)
    scenes = script_data["scenes"]
    # Trending hashtags found by the discovery job go right after the always-on core hashtags
    script_data["hashtags"] = list(extra_hashtags or []) + list(script_data.get("hashtags", []))
    print(f"Title: {script_data['title']}\n")

    for scene in scenes:
        print(f"--- Scene {scene['scene_number']} ---")
        print(f"Narration: {scene['spoken_narration']}")
        generate_scene_asset(scene["scene_number"], scene["visual_prompt"],
                             search_query=scene.get("image_search_query", ""))
        print("-" * 40)

    total = await synthesize_all(scenes)
    print(f"\nNarration length: {total:.1f}s (target {MIN_SECONDS:.0f}-{MAX_SECONDS:.0f}s)")

    if not (MIN_SECONDS <= total <= MAX_SECONDS):
        # Nudge the speaking speed (within natural limits) to land inside the target window.
        pct = max(-12, min(18, round((total / TARGET_SECONDS - 1) * 100)))
        if abs(pct) >= 3:
            print(f"Adjusting voice speed by {pct:+d}% to fit the target length...")
            total = await synthesize_all(scenes, rate=f"{pct:+d}%")
            print(f"New narration length: {total:.1f}s")
        if not (MIN_SECONDS <= total <= MAX_SECONDS):
            print("Warning: length is still outside the 60-80s target.")

    final_output = "output.mp4"
    assemble_video_with_ffmpeg(len(scenes), final_output=final_output)

    os.makedirs("videos", exist_ok=True)
    archive = os.path.join("videos", f"{datetime.date.today()}_{slugify(script_data['title'])}.mp4")
    shutil.copy(final_output, archive)
    print(f"\n=== Video generated successfully! (saved copy: {archive}) ===")

    title, title_tags, extra_tags = plan_title_and_hashtags(script_data, niches.core_hashtags(_niche_for(topic)[0]))
    print(f"YouTube title ({len(title)} chars): {title}")

    url = None
    social = {}
    if upload:
        description = (
            f"{script_data['youtube_description']}\n\n{CTA_DESCRIPTION}\n\n"
            + " ".join(extra_tags)
        ).strip()
        # Hidden metadata tags: the script's tags plus every hashtag word (kept under YouTube's 500-char cap)
        tag_pool = script_data["tags"] + [t.lstrip("#") for t in title_tags + extra_tags]
        tags, tag_chars = [], 0
        for t in dict.fromkeys(x.strip() for x in tag_pool if x.strip()):
            if tag_chars + len(t) + 1 > 450:
                break
            tags.append(t)
            tag_chars += len(t) + 1
        if multi.selected(platforms) is not None:
            social = multi_publish.dispatch(archive,title,description,tags,title_tags+extra_tags,privacy,platforms)
            url = next((v['detail'] for k,v in social.items() if k.startswith('youtube:') and v['ok']),None)
            return {"title":title,"video":archive,"url":url,"social":social}
        url = upload_to_youtube(final_output, title=title, description=description, tags=tags, privacy=privacy)

        # Other platforms. YouTube already succeeded, so nothing here may raise into the queue:
        # a failure is logged to logs/social_posts.log and the topic is still marked done (no re-upload).
        try:
            social = publishers.cross_post(
                final_output,
                title=script_data["title"],                      # clean title, no "#Shorts"
                description=script_data["youtube_description"],
                hashtags=title_tags + extra_tags,
                youtube_url=url,
                only=platforms,
            )
        except Exception as e:
            print(f"!! Social posting crashed unexpectedly (YouTube is done, not retrying): {e}")
            publishers.log_social(script_data["title"], "all", False, f"crash: {str(e)[:300]}")
    print("=== Chizzify Pipeline Complete ===")
    return {"title": title, "video": archive, "url": url, "social": social}

# ---------------------------------------------------------------- topic queue

STATE_FILE = "topics_state.json"
MAX_FAILURES = 3

def read_topic_entries(path: str) -> list[tuple[str, list[str]]]:
    """One topic per line, optionally 'topic | tag1, tag2'. Blank lines and lines starting with # are ignored."""
    entries = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            topic, _, tags = ln.partition("|")
            entries.append((topic.strip(), [t.strip().lstrip("#") for t in tags.split(",") if t.strip()]))
    return entries

def read_topics(path: str) -> list[str]:
    return [t for t, _ in read_topic_entries(path)]

def load_state(path: str = STATE_FILE) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"done": [], "failures": {}}

def save_state(state: dict, path: str = STATE_FILE) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

async def run_queue(topics_file: str, count: int, max_per_day: int, upload: bool, privacy: str,
                    state_file: str = STATE_FILE, platforms: list[str] | None = None) -> None:
    entries = read_topic_entries(topics_file)
    state = load_state(state_file)
    today = str(datetime.date.today())

    if max_per_day:
        made_today = sum(1 for d in state["done"] if d.get("date") == today)
        if made_today >= max_per_day:
            print(f"Daily limit reached ({made_today}/{max_per_day} uploaded today). Nothing to do.")
            return
        count = min(count, max_per_day - made_today)

    done_topics = {d["topic"] for d in state["done"]}
    pending = [(t, tags) for t, tags in entries
               if t not in done_topics and state["failures"].get(t, 0) < MAX_FAILURES]
    print(f"{len(entries)} topics in file, {len(pending)} pending. Running up to {count} now.")
    if not pending:
        print("No pending topics. Add more lines to the topics file.")
        return
    if not upload:
        print("Note: without --upload, topics are NOT marked as done (so test runs don't use them up).")

    if upload and multi.selected() is None:     # check the YouTube sign-in BEFORE spending minutes making a video
        try:
            get_youtube_service()
        except (ServiceOutage, GeminiUnavailable, GeminiKeyError) as e:
            print(f"!! Not started: {e}")
            sys.exit(3)

    global CURRENT_KIND
    CURRENT_KIND = store.kind_for_file(topics_file)
    for topic, tags in pending[:count]:
        try:
            result = await run_chizzify_pipeline(topic, upload=upload, privacy=privacy,
                                                 extra_hashtags=tags, platforms=platforms)
            if upload:
                state["done"].append({"topic": topic, "date": today, "url": result["url"],
                                      "title": result["title"], "social": result.get("social", {})})
                state["failures"].pop(topic, None)
                save_state(state, state_file)
        except (ServiceOutage, GeminiUnavailable, GeminiKeyError) as e:
            print(f"!! Service outage, topic NOT counted as failed: {topic}\n   {str(e)[:400]}")
            break
        except Exception as e:
            state["failures"][topic] = state["failures"].get(topic, 0) + 1
            save_state(state, state_file)
            print(f"!! Topic failed ({state['failures'][topic]}/{MAX_FAILURES}): {topic}\n   {str(e)[:300]}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Chizzify Autonomous YouTube Automation Pipeline")
    parser.add_argument("--topic", type=str, default=None,
                        help="Run a single topic right now (ignores the topics file and daily limit).")
    parser.add_argument("--topics-file", type=str, default=None,
                        help="Text file with one topic per line; runs the next pending topic(s).")
    parser.add_argument("--state-file", type=str, default=STATE_FILE,
                        help="Where finished topics and daily counts are tracked (separate file per job).")
    parser.add_argument("--count", type=int, default=1, help="How many pending topics to run (with --topics-file).")
    parser.add_argument("--max-per-day", type=int, default=0,
                        help="Stop after this many uploads per day (0 = no limit). Used for scheduled runs.")
    parser.add_argument("--upload", action="store_true", help="Upload the finished video(s) to YouTube.")
    parser.add_argument(
        "--privacy", choices=["private", "unlisted", "public"],
        default=os.environ.get("YOUTUBE_PRIVACY", "private"),
        help="YouTube privacy status for uploaded videos.",
    )
    parser.add_argument("--platforms", type=str, default=None,
                        help="Comma-separated subset of: facebook,instagram,tiktok,x (default: all configured).")
    args = parser.parse_args()

    platforms = [p.strip().lower() for p in args.platforms.split(",") if p.strip()] if args.platforms else None

    if args.topics_file and not args.topic:
        asyncio.run(run_queue(args.topics_file, args.count, args.max_per_day, args.upload, args.privacy,
                              state_file=args.state_file, platforms=platforms))
    else:
        topic = args.topic or "The physics of how deep-sea creatures survive crushing pressure"
        try:
            asyncio.run(run_chizzify_pipeline(topic, upload=args.upload, privacy=args.privacy,
                                              platforms=platforms))
        except (ServiceOutage, GeminiUnavailable, GeminiKeyError) as e:
            print(f"!! Service outage: {e}")
            sys.exit(3)
