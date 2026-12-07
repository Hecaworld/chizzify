"""Subtitle style (position, colour, font, size) and audio mix, in ONE place.

The short video, the long video and the setup-page preview all build their subtitles with build_ass(),
so the preview shows exactly what a real video will look like. Settings live in look.json.
Standard library only (Pillow is used, if present, to draw the preview background and read font names).
"""
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile

import envload

ROOT = envload.ROOT
LOOK_FILE = os.path.join(ROOT, "look.json")
FONTS_DIR = os.environ.get("CHIZZIFY_FONTS_DIR", os.path.join(ROOT, "fonts"))
CANVAS = {"short": (1080, 1920), "long": (1920, 1080)}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
FONT_NAME_OK = re.compile(r"^[A-Za-z0-9 ._()\-]{1,60}$")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


_FONT = os.environ.get("CHIZZIFY_FONT", "Lilita One")
DEFAULT_STYLES = {
    "short": {"enabled": True, "font": _FONT, "size": _env_int("CHIZZIFY_CAPTION_SIZE", 130), "position": 50,
              "color_text": "#FFFFFF", "color_active": "#FF3B30", "color_outline": "#000000", "outline": 10,
              "words": 2, "max_lines": 1, "highlight": True, "glow": True, "pop": True, "uppercase": True, "bold": False},
    "long": {"enabled": True, "font": _FONT, "size": 62, "position": 88,
             "color_text": "#FFFFFF", "color_active": "#FFD54A", "color_outline": "#000000", "outline": 6,
             "words": 7, "max_lines": 2, "highlight": True, "glow": False, "pop": False, "uppercase": False, "bold": False},
}
DEFAULT_AUDIO = {"bgm_enabled": True, "bgm_volume_short": 12, "bgm_volume_long": 8, "voice_volume": 100}


# ----------------------------------------------------------------------------- settings
def _num(value, lo, hi, name):
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number.")
    if not lo <= v <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}.")
    return v


def validate_style(data: dict, fmt: str) -> dict:
    base = DEFAULT_STYLES[fmt]
    d = {**base, **(data or {})}
    out = {"enabled": bool(d["enabled"]), "highlight": bool(d["highlight"]), "glow": bool(d["glow"]), "pop": bool(d["pop"]),
           "uppercase": bool(d["uppercase"]), "bold": bool(d["bold"])}
    font = str(d["font"]).strip()
    if not FONT_NAME_OK.match(font):
        raise ValueError("The font name may only use letters, numbers, spaces and - _ . ( ).")
    out["font"] = font
    out["size"] = _num(d["size"], 20, 260 if fmt == "short" else 160, "Size")
    out["position"] = _num(d["position"], 3, 97, "Position")
    out["outline"] = _num(d["outline"], 0, 20, "Outline width")
    out["words"] = _num(d["words"], 1, 10, "Words at a time")
    out["max_lines"] = _num(d["max_lines"], 1, 3, "Lines")
    for key, label in (("color_text", "Text colour"), ("color_active", "Highlight colour"), ("color_outline", "Outline colour")):
        if not HEX.match(str(d[key])):
            raise ValueError(f"{label} must look like #FFFFFF.")
        out[key] = str(d[key]).upper()
    return out


def validate_audio(data: dict) -> dict:
    d = {**DEFAULT_AUDIO, **(data or {})}
    return {"bgm_enabled": bool(d["bgm_enabled"]), "bgm_volume_short": _num(d["bgm_volume_short"], 0, 60, "Music volume (short)"),
            "bgm_volume_long": _num(d["bgm_volume_long"], 0, 60, "Music volume (long)"),
            "voice_volume": _num(d["voice_volume"], 40, 160, "Voice volume")}


def default_look() -> dict:
    return {"short": dict(DEFAULT_STYLES["short"]), "long": dict(DEFAULT_STYLES["long"]), "audio": dict(DEFAULT_AUDIO)}


def load_look() -> dict:
    try:
        with open(LOOK_FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    out = default_look()
    for fmt in ("short", "long"):
        try:
            out[fmt] = validate_style(raw.get(fmt, {}), fmt)
        except ValueError:
            pass
    try:
        out["audio"] = validate_audio(raw.get("audio", {}))
    except ValueError:
        pass
    return out


def save_look(data: dict) -> dict:
    clean = {"short": validate_style(data.get("short", {}), "short"), "long": validate_style(data.get("long", {}), "long"),
             "audio": validate_audio(data.get("audio", {}))}
    tmp = LOOK_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2)
    os.replace(tmp, LOOK_FILE)
    return clean


def load_style(fmt: str) -> dict:
    return load_look()[fmt]


# ----------------------------------------------------------------------------- ASS subtitles
def hex_to_ass(color: str, alpha: int | None = None) -> str:
    """'#RRGGBB' -> ASS '&HBBGGRR&' (override tags) or '&HAABBGGRR&' when an alpha is given (style lines)."""
    r, g, b = color[1:3], color[3:5], color[5:7]
    return (f"&H{b}{g}{r}&" if alpha is None else f"&H{alpha:02X}{b}{g}{r}&").upper()


def _ass_time(ticks: float) -> str:
    """100-nanosecond ticks -> ASS h:mm:ss.cc (integer centiseconds, no rounding bugs)."""
    total_cs = int(round(ticks / 100000))
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    seconds, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{cs:02d}"


def chars_per_line(style: dict, canvas: tuple[int, int]) -> int:
    """How many characters fit on one line at this size (0.53 em per capital letter, 0.48 for mixed case)."""
    per_char = 0.53 * (1.0 if style["uppercase"] else 0.9) * style["size"]
    return max(8, int(0.9 * canvas[0] / per_char))


def _group(items: list[dict], style: dict, canvas: tuple[int, int]) -> list[list[dict]]:
    limit = chars_per_line(style, canvas) * style["max_lines"]
    groups, cur = [], []
    for it in items:
        too_long = len(" ".join(x["text"] for x in cur + [it])) > limit
        if cur and (len(cur) >= style["words"] or too_long):
            groups.append(cur)
            cur = []
        cur.append(it)
    if cur:
        groups.append(cur)
    return groups


def _break_index(words: list[str], per_line: int, max_lines: int) -> int | None:
    """Index of the word that starts line 2, or None if everything fits on one line."""
    total = len(" ".join(words))
    if max_lines < 2 or total <= per_line or len(words) < 2:
        return None
    best, best_gap = 1, 10 ** 9
    for i in range(1, len(words)):
        gap = abs(len(" ".join(words[:i])) - len(" ".join(words[i:])))
        if gap < best_gap:
            best, best_gap = i, gap
    return best


def build_ass(word_boundaries: list[dict], style: dict, canvas: tuple[int, int]) -> str:
    """Karaoke-style subtitles in the given style. word_boundaries: [{text, offset, duration}] in 100-ns ticks."""
    w, h = canvas
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{style['font']},{style['size']},{hex_to_ass(style['color_text'], 0)},{hex_to_ass(style['color_text'], 0)},"
        f"{hex_to_ass(style['color_outline'], 0)},&H80000000,{-1 if style['bold'] else 0},0,0,0,100,100,1,0,1,{style['outline']},3,5,60,60,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    if not style["enabled"]:
        return header
    items = []
    for wd in word_boundaries:
        t = re.sub(r"[{}\\]", "", wd["text"]).strip()
        t = t.upper() if style["uppercase"] else t
        if t:
            items.append({"text": t, "offset": wd["offset"], "duration": wd["duration"]})

    place = "{\\an5\\pos(%d,%d)}" % (w // 2, int(round(h * style["position"] / 100)))
    pop = r"\fscx72\fscy72\t(0,90,\fscx112\fscy112)\t(90,170,\fscx100\fscy100)" if style["pop"] else ""
    active, idle = hex_to_ass(style["color_active"]), hex_to_ass(style["color_text"])
    per_line = chars_per_line(style, canvas)
    groups, events = _group(items, style, canvas), []

    def join(parts: list[str], brk: int | None) -> str:
        out = ""
        for i, p in enumerate(parts):
            out += (("\\N" if i == brk else " ") if i else "") + p
        return out

    for gi, grp in enumerate(groups):
        grp_end = grp[-1]["offset"] + grp[-1]["duration"]
        end_tick = grp_end + int(0.35e7)                      # hold the last word briefly, not through long pauses
        if gi + 1 < len(groups):
            end_tick = min(end_tick, groups[gi + 1][0]["offset"])
        end_tick = max(end_tick, grp_end)
        brk = _break_index([g["text"] for g in grp], per_line, style["max_lines"])

        if not style["highlight"]:                            # one steady line per chunk
            s, e = _ass_time(grp[0]["offset"]), _ass_time(max(end_tick, grp[0]["offset"] + int(0.1e7)))
            text = join([g["text"] for g in grp], brk)
            events.append(f"Dialogue: 1,{s},{e},Default,,0,0,0,,{place}{{\\1c{idle}}}{text}")
            continue

        for ai, act in enumerate(grp):
            start = act["offset"]
            stop = grp[ai + 1]["offset"] if ai + 1 < len(grp) else end_tick
            stop = max(stop, start + int(0.08e7))
            glow_parts, main_parts = [], []
            for wi, wd in enumerate(grp):
                if wi == ai:
                    glow_parts.append("{\\1c" + active + "\\3c" + active + "\\bord12\\blur14\\3a&H30&\\shad0" + pop + "}" + wd["text"])
                    main_parts.append("{\\1c" + active + pop + "}" + wd["text"])
                else:
                    glow_parts.append("{\\1a&HFF&\\3a&HFF&\\shad0\\fscx100\\fscy100}" + wd["text"])
                    main_parts.append("{\\1c" + idle + "\\fscx100\\fscy100}" + wd["text"])
            s, e = _ass_time(start), _ass_time(stop)
            if style["glow"]:
                events.append(f"Dialogue: 0,{s},{e},Default,,0,0,0,,{place}" + join(glow_parts, brk))
            events.append(f"Dialogue: 1,{s},{e},Default,,0,0,0,,{place}" + join(main_parts, brk))
    return header + "\n".join(events) + "\n"


# ----------------------------------------------------------------------------- audio mix
def mix_filter(voice_percent: int, bgm_percent: int) -> str:
    """Voice and music at the stated levels. amix halves its inputs, so the final volume=2 restores them."""
    return (f"[0:a]volume={voice_percent / 100:.3f}[voice];[1:a]volume={bgm_percent / 100:.3f}[bgm];"
            "[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0[mix];[mix]volume=2[aout]")


def bgm_path() -> str:
    return os.path.join(ROOT, "bgm.mp3")


# ----------------------------------------------------------------------------- fonts
def list_fonts() -> list[dict]:
    """Fonts in the fonts folder: [{file, family, style}]."""
    out = []
    if not os.path.isdir(FONTS_DIR):
        return out
    try:
        from PIL import ImageFont
    except ImportError:
        ImageFont = None
    for f in sorted(os.listdir(FONTS_DIR)):
        if not f.lower().endswith((".ttf", ".otf")):
            continue
        family, style = os.path.splitext(f)[0], ""
        if ImageFont:
            try:
                family, style = ImageFont.truetype(os.path.join(FONTS_DIR, f), 20).getname()
            except Exception:
                continue
        out.append({"file": f, "family": family, "style": style})
    return out


def save_font(filename: str, data: bytes) -> str:
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("That font file is larger than 8 MB.")
    if data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        raise ValueError("That is not a .ttf or .otf font file.")
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(filename))[:80] or "font.ttf"
    if not stem.lower().endswith((".ttf", ".otf")):
        stem += ".otf" if data[:4] == b"OTTO" else ".ttf"
    os.makedirs(FONTS_DIR, exist_ok=True)
    path = os.path.join(FONTS_DIR, stem)
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(FONTS_DIR, f"{os.path.splitext(stem)[0]}-{n}{os.path.splitext(stem)[1]}")
    with open(path, "wb") as f:
        f.write(data)
    return os.path.basename(path)


def save_bgm(data: bytes) -> None:
    if len(data) > 25 * 1024 * 1024:
        raise ValueError("That music file is larger than 25 MB.")
    if not (data[:3] == b"ID3" or (len(data) > 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)):
        raise ValueError("Please choose an .mp3 file.")
    if os.path.exists(bgm_path()):
        shutil.copy2(bgm_path(), bgm_path() + ".bak")
    with open(bgm_path(), "wb") as f:
        f.write(data)


# ----------------------------------------------------------------------------- previews (use the real renderer)
SAMPLES = {"short": ["Peter", "refuses", "to", "deny", "Jesus", "even", "now"],
           "long": ["He", "asked", "them,", "who", "do", "you", "say", "that", "I", "am?"]}


def _ff(path: str) -> str:
    return path.replace("\\", "/").replace(":", "\\:")


def _background(path: str, size: tuple[int, int]) -> None:
    w, h = size
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x3a4a6a:s={w}x{h}",
                        "-frames:v", "1", path], check=True)
        return
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / (h - 1)
        c = (int(31 + (181 - 31) * t), int(42 + (131 - 42) * t), int(68 + (90 - 68) * t))
        for x in range(w):
            px[x, y] = c
    d = ImageDraw.Draw(img)
    d.ellipse([w * 0.58, h * 0.10, w * 0.58 + min(w, h) * 0.30, h * 0.10 + min(w, h) * 0.30], fill=(255, 236, 190))   # a bright sun
    d.polygon([(0, h * 0.78), (w * 0.35, h * 0.55), (w * 0.7, h * 0.74), (w, h * 0.6), (w, h), (0, h)], fill=(30, 36, 44))   # dark hills
    img.save(path)


def render_preview(fmt: str, style: dict, scale_width: int | None = None) -> bytes:
    """A JPEG of one frame, drawn by the same subtitle engine the videos use."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg was not found, so previews are unavailable. Install ffmpeg first.")
    style = validate_style(style, fmt)
    canvas = CANVAS[fmt]
    words = SAMPLES[fmt]
    step = int(0.4e7)
    boundaries = [{"text": t, "offset": i * step, "duration": int(0.36e7)} for i, t in enumerate(words)]
    ass = build_ass(boundaries, style, canvas)
    groups = _group([{"text": (t.upper() if style["uppercase"] else t), "offset": b["offset"], "duration": b["duration"]}
                     for t, b in zip(words, boundaries)], style, canvas)
    k = min(len(groups[0]) - 1, 1 if fmt == "short" else 2) if groups else 0
    at = (boundaries[k]["offset"] + int(0.3e7)) / 1e7                    # after the pop animation has finished
    with tempfile.TemporaryDirectory() as tmp:
        bg, ass_path, out = os.path.join(tmp, "bg.png"), os.path.join(tmp, "p.ass"), os.path.join(tmp, "p.jpg")
        _background(bg, canvas)
        with open(ass_path, "w", encoding="utf-8") as f:
            f.write(ass)
        sw = scale_width or (360 if fmt == "short" else 800)
        flt = f"subtitles='{_ff(ass_path)}'" + (f":fontsdir='{_ff(os.path.abspath(FONTS_DIR))}'" if os.path.isdir(FONTS_DIR) else "") + f",scale={sw}:-2"
        r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", bg, "-vf", flt,
                            "-ss", f"{at:.2f}", "-frames:v", "1", "-q:v", "4", out], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            raise RuntimeError("The preview could not be drawn: " + (r.stderr or "")[-200:])
        with open(out, "rb") as f:
            return f.read()


def find_sample_voice() -> str | None:
    """The newest scene voice-over from an earlier run, used to hear the music mix."""
    best, best_t = None, 0.0
    for sub in ("temp_assets", os.path.join("temp_assets", "short"), os.path.join("temp_assets", "long")):
        p = os.path.join(ROOT, sub, "scene_1.mp3")
        if os.path.exists(p) and os.path.getmtime(p) > best_t:
            best, best_t = p, os.path.getmtime(p)
    return best


def render_mix_preview(audio: dict, fmt: str) -> bytes:
    audio = validate_audio(audio)
    voice = find_sample_voice()
    if not voice:
        raise RuntimeError("There is no voice to mix with yet. Make a test video first (python chizzify.py test), then try again.")
    if not os.path.exists(bgm_path()):
        raise RuntimeError("There is no music file yet. Upload an .mp3 first.")
    vol = audio["bgm_volume_" + fmt] if audio["bgm_enabled"] else 0
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "mix.mp3")
        r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", voice, "-stream_loop", "-1", "-i", bgm_path(),
                            "-t", "8", "-filter_complex", mix_filter(audio["voice_volume"], vol), "-map", "[aout]",
                            "-c:a", "libmp3lame", "-b:a", "96k", out], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            raise RuntimeError("The mix could not be made: " + (r.stderr or "")[-200:])
        with open(out, "rb") as f:
            return f.read()
