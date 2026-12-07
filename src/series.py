#!/usr/bin/env python3
"""The Story Behind series: every post is ONE long video plus ONE short teaser made from the same topic.

  Long video  (about 7-10 minutes, landscape)  ->  YouTube and Facebook
  Short video (60-90 seconds, vertical)        ->  YouTube, Facebook (Reel) and Instagram (Reel)

    python src/series.py run                 make and publish the next topic in series_topics.txt
    python src/series.py run --count 2       the next two topics
    python src/series.py run --topic "Jude" --no-upload     one topic, only on this computer
    python src/series.py test                same as run --no-upload for the next topic
    python src/series.py status              progress through the list

A post uses TWO YouTube uploads, two upload requests. The quota guard refuses to start one it cannot finish.
"""
import argparse
import asyncio
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import envload
envload.init()
import books
import niches
import quota
import store
import pipeline as P
import publishers
from google.genai import types
from pydantic import BaseModel, Field

SERIES_STATE = "series_state.json"
LONG_DIR, SHORT_DIR = os.path.join("temp_assets", "long"), os.path.join("temp_assets", "short")
LONG_FPS, PAUSE_SECONDS = 24, 0.7
SECTIONS = ["Hook", "Author", "Background", "Audience", "Culture and setting", "Theme and structure", "Main message",
            "Application and blessing"]
CHAPTER_LABELS = {"Hook": "Introduction", "Author": "The author", "Background": "Why it was written",
                  "Audience": "Who it was written to", "Culture and setting": "The world of the book",
                  "Theme and structure": "Theme and structure", "Main message": "The main message",
                  "Application and blessing": "Application and blessing"}
TEASER_MIN, TEASER_MAX, TEASER_SECONDS = 150, 250, 72.0
TEASER_CTA_FALLBACK = (" Watch the full video on our channel, the link is in the description. "
                       "Like this video and subscribe so you never miss the next one.")


class LongScene(BaseModel):
    section: str = Field(description="The part of the story this scene belongs to, using the part names given in the prompt.")
    narration: str = Field(description="30 to 70 words of plain spoken narration for this scene. No [PAUSE] or [VISUAL] markers, no stage directions, no headings.")
    visual_query: str = Field(description="2-4 word search phrase for a real stock photo that directly fits this scene and its niche (components, devices, people, places or objects). Concrete and photographable; never people's names or abstract ideas; different for every scene.")
    pause: bool = Field(description="True when the narrator should take a breath after this scene.")


class LongScript(BaseModel):
    title: str = Field(description="Curiosity-driven YouTube title, MAX 70 characters, no hashtags or emojis.")
    description: str = Field(description="2-3 sentence YouTube description that teases the video and includes natural keywords.")
    tags: list[str] = Field(description="6-10 short YouTube tags, no hashtags.")
    hashtags: list[str] = Field(description="6-10 relevant hashtags WITHOUT the # symbol, no spaces. Truthful and relevant.")
    scenes: list[LongScene]


# ----------------------------------------------------------------------------- script generation
def _gen_json(prompt: str, schema, temperature: float = 0.8) -> dict:
    resp = P.gemini_generate(
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=schema,
                                           temperature=temperature, safety_settings=P.SAFETY_SETTINGS))
    return json.loads(resp.text)


def _strip_markers(text: str) -> str:
    return " ".join(re.sub(r"\[[^\]]*\]", " ", text).split())


def long_word_count(script: dict) -> int:
    return sum(len(sc["narration"].split()) for sc in script["scenes"])


def _normalise_sections(scenes: list[dict], sections: list[str] | None) -> None:
    """Fixed part names (Christian book, apologetics, sports...) are matched; free labels ('Other') are kept as written."""
    last = sections[0] if sections else "Story"
    for sc in scenes:
        raw = " ".join(str(sc.get("section", "")).split())
        if sections:
            match = next((x for x in sections if x.lower() == raw.lower()), None)
            sc["section"] = match or last
        else:
            sc["section"] = raw[:40] or last
        last = sc["section"]


def gen_long_script(topic: str, info, niche: str, description: str) -> tuple[dict, list | None]:
    name = info[1] if info else topic
    target = books.word_target(name) if info else 1100
    lo, hi = int(target * 0.88), int(target * 1.18)
    book = (info[0], info[1], info[2], books.TOTAL) if info else None
    best, feedback, sections = None, "", None
    for attempt in range(1, 4):
        prompt, sections = niches.build_long_prompt(niche, topic, description, target, lo, hi, feedback, book)
        try:
            script = _gen_json(prompt, LongScript)
        except (P.GeminiUnavailable, P.GeminiKeyError):
            raise          # Gemini was already retried patiently across models; more drafts would not help
        except Exception as e:
            print(f"  Long script attempt {attempt} failed: {str(e)[:150]}")
            time.sleep(5)
            continue
        for sc in script["scenes"]:
            sc["narration"] = _strip_markers(sc["narration"])
        script["scenes"] = [sc for sc in script["scenes"] if sc["narration"]]
        words, n = long_word_count(script), len(script["scenes"])
        print(f"  Long draft {attempt}: {n} scenes, {words} words (target {lo}-{hi})")
        if best is None or abs(words - target) < abs(best[0] - target):
            best = (words, script)
        if lo <= words <= hi and n >= 10:
            best = (words, script)
            break
        feedback = (f"\nYour previous draft had {words} words in {n} scenes. Rewrite it with between {lo} and {hi} words in total, "
                    "in at least 12 scenes.")
    if best is None:
        raise RuntimeError("Gemini did not return a usable long script after 3 attempts.")
    script = best[1]
    _normalise_sections(script["scenes"], sections)
    return script, sections


def gen_teaser(topic: str, info, long_script: dict, niche: str, description: str) -> dict:
    name = info[1] if info else topic
    series_line = f" (Book {info[0]} of {books.TOTAL})" if info else ""
    opening = " ".join(sc["narration"] for sc in long_script["scenes"][:3])[:900]
    summary = long_script.get("description", "")[:500]
    best, feedback = None, ""
    for attempt in range(1, 4):
        prompt = niches.build_teaser_prompt(niche, description, name, series_line, TEASER_MIN, TEASER_MAX, long_script["title"], summary, opening, feedback)
        try:
            script = _gen_json(prompt, P.VideoScript)
        except (P.GeminiUnavailable, P.GeminiKeyError):
            raise          # Gemini was already retried patiently across models; more drafts would not help
        except Exception as e:
            print(f"  Teaser attempt {attempt} failed: {str(e)[:150]}")
            time.sleep(5)
            continue
        words, n = P._count_words(script), len(script["scenes"])
        cta = all(w in script["scenes"][-1]["spoken_narration"].lower() for w in ("full", "subscribe"))
        print(f"  Teaser draft {attempt}: {n} scenes, {words} words, call-to-action {'ok' if cta else 'missing'}")
        if best is None or abs(words - 200) < abs(best[0] - 200):
            best = (words, script)
        if TEASER_MIN <= words <= TEASER_MAX and 5 <= n <= 9 and cta:
            best = (words, script)
            break
        feedback = (f"\nYour previous draft had {words} words and {n} scenes. Rewrite it with {TEASER_MIN}-{TEASER_MAX} words, 6-8 scenes, "
                    "and a final scene that says the full video is on the channel and asks viewers to like and subscribe.")
    if best is None:
        raise RuntimeError("Gemini did not return a usable teaser after 3 attempts.")
    script = best[1]
    for i, sc in enumerate(script["scenes"], 1):
        sc["scene_number"] = i
    if not all(w in script["scenes"][-1]["spoken_narration"].lower() for w in ("full", "subscribe")):
        script["scenes"][-1]["spoken_narration"] += TEASER_CTA_FALLBACK
    return script


# ----------------------------------------------------------------------------- rendering
def pad_audio(path: str, seconds: float) -> None:
    """Adds a breath of silence after a scene (the [PAUSE] cue)."""
    tmp = path + ".pad.mp3"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", path, "-af", f"apad=pad_dur={seconds}",
                    "-c:a", "libmp3lame", "-b:a", "128k", tmp], check=True)
    os.replace(tmp, path)


def fmt_ts(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def chapters_for(scenes: list[dict], durations: list[float]) -> list[tuple[str, str]]:
    """YouTube chapters: the first is 00:00, there are at least three, and each lasts 10 seconds or more."""
    marks, t, last = [], 0.0, None
    for sc, d in zip(scenes, durations):
        if sc["section"] != last:
            marks.append([t, CHAPTER_LABELS.get(sc["section"], sc["section"])])
            last = sc["section"]
        t += d
    merged = []
    for i, (start, label) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else t
        if merged and end - start < 10:
            continue                                   # too short for its own chapter: it stays inside the previous one
        merged.append([start, label])
    if merged:
        merged[0][0] = 0.0
    return [(fmt_ts(s), label) for s, label in merged] if len(merged) >= 3 else []


async def render_long(script: dict, out_path: str, work: str = LONG_DIR) -> dict:
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    scenes = script["scenes"]
    for i, sc in enumerate(scenes, 1):
        P.generate_scene_asset(i, f"{sc['visual_query']}, cinematic wide-format photograph of the subject", output_dir=work,
                               search_query=sc["visual_query"], orientation="landscape")
    spoken = [{"scene_number": i, "spoken_narration": sc["narration"]} for i, sc in enumerate(scenes, 1)]
    await P.synthesize_all(spoken, "+0%", work, "long")
    for i, sc in enumerate(scenes, 1):
        if sc.get("pause"):
            pad_audio(os.path.join(work, f"scene_{i}.mp3"), PAUSE_SECONDS)
    durations = [P.get_duration(os.path.join(work, f"scene_{i}.mp3")) for i in range(1, len(scenes) + 1)]
    P.assemble_video_with_ffmpeg(len(scenes), output_dir=work, final_output=out_path, size=(1920, 1080), captions=True, fps=LONG_FPS)
    total = sum(durations)
    print(f"Long video: {total / 60:.1f} minutes")
    return {"seconds": total, "chapters": chapters_for(scenes, durations)}


async def render_short(script: dict, out_path: str, work: str = SHORT_DIR) -> dict:
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    scenes = script["scenes"]
    for sc in scenes:
        P.generate_scene_asset(sc["scene_number"], sc["visual_prompt"], output_dir=work,
                               search_query=sc.get("image_search_query", ""), orientation="portrait")
    total = await P.synthesize_all(scenes, "+0%", work)
    if not (55 <= total <= 90):
        pct = max(-12, min(18, round((total / TEASER_SECONDS - 1) * 100)))
        if abs(pct) >= 3:
            print(f"Adjusting teaser voice speed by {pct:+d}% ...")
            total = await P.synthesize_all(scenes, f"{pct:+d}%", work)
    P.assemble_video_with_ffmpeg(len(scenes), output_dir=work, final_output=out_path)
    print(f"Short video: {total:.0f} seconds")
    return {"seconds": total}


async def render_both(long_script, short_script, long_path, short_path) -> tuple[dict, dict]:
    await P.preflight_voice()                       # decides Microsoft voice or the backup once for both videos
    long_info = await render_long(long_script, long_path)
    short_info = await render_short(short_script, short_path)
    return long_info, short_info


# ----------------------------------------------------------------------------- titles and descriptions
def tag_of(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", text)


def make_long_meta(script: dict, info, chapters: list[tuple[str, str]], niche: str = niches.DEFAULT) -> dict:
    base = " ".join(script["title"].replace("#", "").split())
    if len(base) > 70:                                  # cut at a word boundary, never mid-word
        base = base[:70].rsplit(" ", 1)[0]
    base = base.rstrip(" ,:;-|")
    title = f"{base} | Book {info[0]} of {books.TOTAL}" if info else base
    if len(title) > 100:
        title = base
    hashes = P.normalize_hashtags(niches.long_hashtags(niche) + ([tag_of(info[1]), tag_of(info[2])] if info else []) + script.get("hashtags", []))[:12]
    parts = [script["description"].strip()]
    if chapters:
        parts.append("Chapters:\n" + "\n".join(f"{ts} {label}" for ts, label in chapters))
    nxt = books.next_book(info[0]) if info else None
    parts.append(niches.closing_cta(niche) + (f" Next in the series: Book {info[0] + 1} of {books.TOTAL}, {nxt}." if nxt else ""))
    plain = "\n\n".join(parts)
    tags = list(dict.fromkeys(t.strip() for t in script.get("tags", []) + ([info[1] + " Bible study", info[1]] if info else []) if t.strip()))
    kept, used = [], 0
    for t in tags:
        if used + len(t) + 1 > 450:
            break
        kept.append(t)
        used += len(t) + 1
    return {"title": title, "plain": plain, "description": plain + "\n\n" + " ".join(hashes), "tags": kept, "hashtags": hashes}


def make_short_meta(script: dict, info, niche: str = niches.DEFAULT) -> dict:
    extra = ((["BibleStudy", tag_of(info[1])] if info else ["BibleStudy"]) if niche == "christian" else niches.long_hashtags(niche))
    script["hashtags"] = extra + list(script.get("hashtags", []))
    title, in_title, extra_tags = P.plan_title_and_hashtags(script, niches.core_hashtags(niche))
    tag_pool = script["tags"] + [t.lstrip("#") for t in in_title + extra_tags]
    kept, used = [], 0
    for t in dict.fromkeys(x.strip() for x in tag_pool if x.strip()):
        if used + len(t) + 1 > 450:
            break
        kept.append(t)
        used += len(t) + 1
    return {"title": title, "clean_title": script["title"], "description": script["youtube_description"], "tags": kept,
            "hashtags": in_title + extra_tags}


# ----------------------------------------------------------------------------- publishing
def publish(long_path, short_path, long_meta, short_meta, privacy, platforms, series_title="Story Behind") -> dict:
    """YouTube long first (its failure fails the post), then everything else, each isolated and logged."""
    import multi_accounts as multi, multi_publish
    if multi.selected(platforms) is not None:
        res={}
        for label,path,meta in [('long',long_path,long_meta),('short',short_path,short_meta)]:
            got=multi_publish.dispatch(path,meta['title'],meta['description'],meta['tags'],meta.get('hashtags',[]),privacy,platforms,short=label=='short',series_title=series_title+(' - Shorts' if label=='short' else ''))
            res.update({k+'_'+label:v for k,v in got.items()})
        return res
    up, res = quota.UNITS["youtube_upload"], {}
    if not quota.can_spend(up):
        raise P.QuotaBlocked("YouTube quota guard: not enough quota left for the long video.")
    yt_long = P.upload_to_youtube(long_path, title=long_meta["title"], description=long_meta["description"], tags=long_meta["tags"],
                                  privacy=privacy, short=False)
    res["youtube_long"] = {"ok": True, "detail": yt_long}
    try:
        from youtube_playlists import add_to_series_playlist
        res["long_playlist"] = add_to_series_playlist(yt_long, series_title)
    except Exception as exc:
        print(f"!! Playlist assignment pending: {exc}")

    try:
        res.update(publishers.cross_post_long(long_path, long_meta["title"], f"{long_meta['plain']}\n\nWatch on YouTube: {yt_long}", only=platforms))
    except Exception as e:
        print(f"!! Facebook long video crashed unexpectedly: {e}")
        publishers.log_social(long_meta["title"], "facebook-long", False, f"crash: {str(e)[:300]}")

    short_desc = f"{short_meta['description']}\n\nFull story: {yt_long}\n\n" + " ".join(short_meta["hashtags"])
    yt_short = None
    if quota.can_spend(up):
        try:
            yt_short = P.upload_to_youtube(short_path, title=short_meta["title"], description=short_desc, tags=short_meta["tags"], privacy=privacy, short=True)
            res["youtube_short"] = {"ok": True, "detail": yt_short}
            try:
                from youtube_playlists import add_to_series_playlist
                res["short_playlist"] = add_to_series_playlist(yt_short, series_title + " - Shorts")
            except Exception as exc:
                print(f"!! Short playlist assignment pending: {exc}")
            print("Related Video field must be set in YouTube Studio; the Data API does not expose it.")
        except Exception as e:
            print(f"!! YouTube short failed: {str(e)[:200]}")
            res["youtube_short"] = {"ok": False, "detail": str(e)[:300]}
    else:
        res["youtube_short"] = {"ok": False, "detail": "quota guard: not enough quota left today"}
        print("!! Quota guard: the short will not go to YouTube today; Facebook and Instagram still get it.")

    try:
        social = publishers.cross_post(short_path, title=short_meta["clean_title"], description=f"{short_meta['description']}\n\nFull story on YouTube: {yt_long}",
                                       hashtags=short_meta["hashtags"], youtube_url=yt_short or yt_long, only=platforms)
        res.update({f"{k}_short": v for k, v in social.items()})
    except Exception as e:
        print(f"!! Short-video social posting crashed unexpectedly: {e}")
        publishers.log_social(short_meta["clean_title"], "all-short", False, f"crash: {str(e)[:300]}")
    return res


# ----------------------------------------------------------------------------- one post, and the queue
def run_series_post(topic: str, upload: bool = True, privacy: str | None = None, platforms: list[str] | None = None,
                    niche: str | None = None, description: str | None = None, series_title: str = "Story Behind") -> dict:
    if niche is None:
        niche, description = store.niche_for(topic, "series")
    niche, description = niches.normalize(niche, description or "")
    info = books.find_book(topic) if niche == "christian" else None
    label = niches.get(niche)["label"]
    print(f"=== Story post: {topic} [{label}]" + (f" (Book {info[0]} of {books.TOTAL}, {info[2]})" if info else "") + " ===")
    privacy = privacy or os.environ.get("YOUTUBE_PRIVACY", "private")
    import multi_accounts as multi
    if upload and multi.selected(platforms) == []: raise P.ServiceOutage("No enabled publishing destinations")
    if upload and multi.selected() is None and not quota.can_spend(2 * quota.UNITS["youtube_upload"]):
        raise P.QuotaBlocked(f"YouTube quota guard: {quota.used_today()} uploads used today, not enough for a long and a short upload (two upload requests). Retrying after the reset.")
    print("Writing the long script ...")
    long_script, _sections = gen_long_script(topic, info, niche, description)
    print("Writing the teaser ...")
    short_script = gen_teaser(topic, info, long_script, niche, description)

    os.makedirs("videos", exist_ok=True)
    stem = f"{datetime.date.today()}_{P.slugify(topic)}"
    long_path, short_path = os.path.join("videos", stem + "_long.mp4"), os.path.join("videos", stem + "_short.mp4")
    long_info, short_info = asyncio.run(render_both(long_script, short_script, long_path, short_path))
    long_meta = make_long_meta(long_script, info, long_info["chapters"], niche)
    short_meta = make_short_meta(short_script, info, niche)
    print(f"\nLong:  {long_meta['title']}\nShort: {short_meta['title']}")
    result = {"title": long_meta["title"], "long": long_path, "short": short_path, "results": {}}
    if upload:
        result["results"] = publish(long_path, short_path, long_meta, short_meta, privacy, platforms, series_title)
    print("=== Story Behind post complete ===")
    return result


PROBLEM = {"kind": "", "text": ""}        # why the last run_next made nothing: "outage" (try later) or "failed" (a topic failed)


def run_next(count: int = 1, upload: bool = True, privacy: str | None = None, platforms: list[str] | None = None, series_kind: str = "series") -> int:
    PROBLEM.update(kind="", text="")
    if series_kind == "series":
        store.ensure_default_series_list()
    info = store.TOPIC_LISTS[series_kind]
    entries = P.read_topic_entries(info["file"])
    state_file = info["state"]
    state = P.load_state(state_file)
    done = {d["topic"] for d in state["done"]}
    pending = [(t, tags) for t, tags in entries if t not in done and state["failures"].get(t, 0) < P.MAX_FAILURES]
    print(f"{len(entries)} topics in the series list, {len(pending)} pending. Running up to {count} now.")
    if not pending:
        print("No pending topics. Upload a new list in the setup page (Topics tab).")
        return 0
    if platforms is None:
        platforms = store.load_schedule()[series_kind].get("platforms")
    import multi_accounts as multi
    if upload and multi.selected() is None:     # check the YouTube sign-in BEFORE spending minutes making two videos
        try:
            P.get_youtube_service()
        except (P.ServiceOutage, P.GeminiUnavailable, P.GeminiKeyError) as e:
            print(f"!! Not started: {e}")
            PROBLEM.update(kind="outage", text=str(e))
            return 0
    made = 0
    for topic, tags in pending[:count]:
        try:
            if info.get("custom"):                 # your own list: its niche (or the topic's own) and its name as the playlist
                n, dsc = store.niche_for(topic, series_kind)
                opts = dict(niche=n, description=dsc, series_title=info["label"])
            elif series_kind == "parenting":
                stored = store.has_topic_niche(topic, "parenting")        # a niche you saved for the topic wins over the built-in one
                n, dsc = store.niche_for(topic, "parenting") if stored else ("other",
                    "Parenting and child development. Warm, compassionate, practical stories for caregivers. "
                    "Use a relatable family situation, emotional insight, and an actionable takeaway.")
                opts = dict(niche=n, description=dsc, series_title="Parental Advice")
            else:
                opts = dict(niche=None, description=None, series_title="Story Behind")
            result = run_series_post(topic, upload=upload, privacy=privacy, platforms=platforms, **opts)
            made += 1
            if upload:
                r = result["results"]
                state["done"].append({"topic": topic, "date": str(datetime.date.today()), "url": next((v["detail"] for k,v in r.items() if (k=="youtube_long" or (k.startswith("youtube:") and k.endswith("_long"))) and v.get("ok")), None),
                                      "title": result["title"], "short_url": (r.get("youtube_short") or {}).get("detail"),
                                      "social": {k: v for k, v in r.items() if k != "youtube_long"}})
                state["failures"].pop(topic, None)
                P.save_state(state, state_file)
        except (P.ServiceOutage, P.GeminiUnavailable, P.GeminiKeyError) as e:
            print(f"!! Not counted as a failure, topic kept for later: {topic}\n   {str(e)[:400]}")
            PROBLEM.update(kind="outage", text=str(e))
            break
        except Exception as e:
            state["failures"][topic] = state["failures"].get(topic, 0) + 1
            P.save_state(state, state_file)
            print(f"!! Topic failed ({state['failures'][topic]}/{P.MAX_FAILURES}): {topic}\n   {str(e)[:300]}")
            PROBLEM.update(kind="failed", text=str(e))
    return made


def main() -> int:
    ap = argparse.ArgumentParser(description="The Story Behind series: a long video and a short teaser per post.")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="make and publish the next topic(s)")
    r.add_argument("--count", type=int, default=1)
    r.add_argument("--series", default="series", help="series, parenting, or the id of a list you created (c_...)")
    r.add_argument("--topic", default=None, help="one topic only (not recorded in the list's progress)")
    r.add_argument("--no-upload", action="store_true")
    r.add_argument("--privacy", choices=["private", "unlisted", "public"], default=None)
    r.add_argument("--platforms", default=None, help="comma list of facebook,instagram,tiktok,x")
    t = sub.add_parser("test", help="make both videos here and upload nothing")
    t.add_argument("--topic", default=None)
    sub.add_parser("status", help="progress through the series list")
    a = ap.parse_args()
    if a.cmd == "status":
        s = store.topic_status("series")
        print(f"{s['label']}: {s['total']} topics, {s['done']} done, {s['pending']} pending, {s['failed']} failed. Next: {', '.join(s['next']) or '-'}")
        print(f"Quota today: {quota.status()}")
        return 0
    if a.cmd in ("run", "test"):
        no_upload = a.cmd == "test" or a.no_upload
        plats = [p.strip().lower() for p in a.platforms.split(",")] if getattr(a, "platforms", None) else None
        if a.topic:
            run_series_post(a.topic, upload=not no_upload, privacy=getattr(a, "privacy", None), platforms=plats)
            return 0
        if a.cmd == "test":
            store.ensure_default_series_list()
            st = store.topic_status("series")
            run_series_post(st["next"][0] if st["next"] else "Jude", upload=False)
            return 0
        made = run_next(a.count, upload=not no_upload, privacy=a.privacy, platforms=plats, series_kind=a.series)
        # A run that made nothing because something went wrong must not look like success to the scheduler.
        return 3 if PROBLEM["kind"] == "outage" and not made else (1 if PROBLEM["kind"] == "failed" and not made else 0)
    ap.print_help()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except P.ServiceOutage as e:
        print(f"!! {e}")
        sys.exit(3)
