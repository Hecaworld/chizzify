#!/usr/bin/env python3
"""Makes one video (short, long or both) from a topic and/or your own script. Started by the setup page (Create tab).

    python src/make.py jobs/<id>        reads spec.json there, writes status.json and log.txt
Your own script is used word for word. If you give only a topic, Chizzify writes the script in the chosen niche.
"""
import asyncio
import datetime
import json
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import envload
envload.init()
import books
import jobs
import niches
import quota
import store
import pipeline as P
import publishers
import series
from pydantic import BaseModel, Field


class ScriptMeta(BaseModel):
    title: str = Field(description="Curiosity-driven title, no hashtags or emojis.")
    description: str = Field(description="2-3 sentence video description.")
    tags: list[str] = Field(description="6-10 short tags, no hashtags.")
    hashtags: list[str] = Field(description="6-10 hashtags WITHOUT the # symbol.")
    visual_queries: list[str] = Field(description="One 2-4 word stock-photo search phrase per scene, in order.")


META_PROMPT = """You prepare a video for {channel}.
Topic: {topic}
Here is the narration, split into {n} numbered scenes. Do not change it.
{scenes}
{guidance}
Return JSON only with: "title" (curiosity-driven, at most {tmax} characters, no hashtags or emojis), "description" (2-3 sentences for the video description), "tags" (6-10 short tags), "hashtags" (6-10 without #), and "visual_queries": a list of exactly {n} strings, one per scene in order: a different 2-4 word search phrase for a real {orientation} stock photo that fits that scene (a concrete, photographable thing; never people's names or abstract ideas)."""

FALLBACK_QUERIES = {
    "christian": ["sunrise over hills", "ancient stone road", "open bible candlelight", "desert landscape", "mountain clouds", "calm sea waves", "olive trees sunset"],
    "apologetics": ["open book library", "ancient manuscript", "sunrise over hills", "old stone ruins", "quiet lake morning", "mountain path"],
    "electronics": ["circuit board", "electronic components", "microchip closeup", "multimeter workbench", "resistor capacitor", "low voltage circuit"],
    "sports": ["stadium lights", "running track", "crowd cheering", "football field", "basketball court", "finish line"],
    "politics": ["capitol building", "city skyline", "courthouse columns", "newspaper pages", "town hall meeting", "voting booth"],
    "other": ["city street morning", "sunrise sky", "forest path", "mountain view", "coastline waves", "open road"],
}


class Job:
    def __init__(self, folder: str):
        self.folder = folder
        self.path = os.path.join(folder, "status.json")
        with open(self.path, encoding="utf-8") as f:
            self.data = json.load(f)
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def save(self) -> None:
        with self._lock:
            self.data["updated"] = time.time()
            jobs._write(self.path, self.data)

    def begin(self) -> None:
        self.data["state"], self.data["pid"] = "running", os.getpid()
        self.save()

        def beat():
            while not self._stop.wait(15):
                self.save()
        threading.Thread(target=beat, daemon=True).start()

    def step(self, key: str, status: str, detail: str = "") -> None:
        for s in self.data["steps"]:
            if s["key"] == key:
                s["status"], s["detail"] = status, detail
        self.save()

    def finish(self, state: str, error: str = "", result=None) -> None:
        self._stop.set()
        self.data["state"], self.data["error"] = state, error
        if result is not None:
            self.data["result"] = result
        self.save()


# ----------------------------------------------------------------------------- your own script
def _fallback_queries(niche: str, n: int) -> list[str]:
    pool = FALLBACK_QUERIES.get(niche, FALLBACK_QUERIES["other"])
    return [pool[i % len(pool)] for i in range(n)]


def script_meta(topic: str, chunks: list[dict], niche: str, desc: str, orientation: str, tmax: int) -> dict:
    """Title, description, tags and a picture search for every scene of a script someone else wrote."""
    n = len(chunks)
    prompt = META_PROMPT.format(channel=niches.channel_text(niche, desc), topic=topic or "(no topic given; judge from the narration)", n=n,
                                scenes="\n".join(f"{i}. {c['narration']}" for i, c in enumerate(chunks, 1)),
                                guidance=niches.guidance_block(desc), orientation=orientation, tmax=tmax)
    try:
        meta = series._gen_json(prompt, ScriptMeta, temperature=0.4)
        queries = [str(q).strip() for q in meta.get("visual_queries", [])]
    except Exception as e:
        print(f"  Could not get a title and pictures from Gemini ({str(e)[:120]}); using plain defaults.")
        first = chunks[0]["narration"].split(".")[0][:tmax]
        return {"title": (topic or first)[:tmax], "description": (topic or first), "tags": [], "hashtags": [], "queries": _fallback_queries(niche, n)}
    queries = (queries + _fallback_queries(niche, n))[:n]
    return {"title": meta.get("title", topic)[:tmax], "description": meta.get("description", ""), "tags": meta.get("tags", []),
            "hashtags": meta.get("hashtags", []), "queries": queries}


def custom_long_script(topic: str, text: str, niche: str, desc: str) -> dict:
    chunks = jobs.split_script(text, 45, 70)
    if not chunks:
        raise RuntimeError("The long script has no usable text.")
    meta = script_meta(topic, chunks, niche, desc, "landscape", 70)
    scenes = [{"section": "Story", "narration": c["narration"], "visual_query": " ".join(c["visual"].split()[:6]) or meta["queries"][i],
               "pause": c["pause"]} for i, c in enumerate(chunks)]
    return {"title": meta["title"], "description": meta["description"], "tags": meta["tags"], "hashtags": meta["hashtags"], "scenes": scenes}


def custom_short_script(topic: str, text: str, niche: str, desc: str) -> dict:
    chunks = jobs.split_script(text, 30, 45)
    if not chunks:
        raise RuntimeError("The short script has no usable text.")
    meta = script_meta(topic, chunks, niche, desc, "portrait", 60)
    scenes = []
    for i, c in enumerate(chunks, 1):
        q = " ".join(c["visual"].split()[:6]) or meta["queries"][i - 1]
        scenes.append({"scene_number": i, "spoken_narration": c["narration"], "visual_prompt": q, "image_search_query": q})
    return {"title": meta["title"], "topic": topic, "youtube_description": meta["description"], "tags": meta["tags"] or ["video"],
            "hashtags": meta["hashtags"], "scenes": scenes}


# ----------------------------------------------------------------------------- publishing (each piece on its own)
def publish_manual(long_path, short_path, long_meta, short_meta, privacy, platforms) -> dict:
    import multi_accounts as multi, multi_publish
    if multi.selected(platforms) is not None:
        res = {}
        for label,path,meta in [('long',long_path,long_meta),('short',short_path,short_meta)]:
            if path:
                got=multi_publish.dispatch(path,meta['title'],meta['description'],meta['tags'],meta.get('hashtags',[]),privacy,platforms,short=label=='short')
                res.update({k+'_'+label:v for k,v in got.items()})
        return res
    up, res = quota.UNITS["youtube_upload"], {}
    yt = "youtube" in platforms
    social = [p for p in platforms if p in ("facebook", "instagram")]

    def youtube(key, path, meta, short, desc):
        if not quota.can_spend(up):
            res[key] = {"ok": False, "detail": "quota guard: not enough YouTube quota left today"}
            return None
        try:
            url = P.upload_to_youtube(path, title=meta["title"], description=desc, tags=meta["tags"], privacy=privacy, short=short)
            res[key] = {"ok": True, "detail": url}
            return url
        except Exception as e:
            print(f"!! {key} failed: {str(e)[:200]}")
            res[key] = {"ok": False, "detail": str(e)[:300]}
            return None

    yt_long = yt_short = None
    if long_path:
        if yt:
            yt_long = youtube("youtube_long", long_path, long_meta, False, long_meta["description"])
        if "facebook" in social:
            desc = long_meta["plain"] + (f"\n\nWatch on YouTube: {yt_long}" if yt_long else "")
            try:
                res.update(publishers.cross_post_long(long_path, long_meta["title"], desc, only=["facebook"]))
            except Exception as e:
                publishers.log_social(long_meta["title"], "facebook-long", False, f"crash: {str(e)[:300]}")
    if short_path:
        link = f"\n\nFull video: {yt_long}" if yt_long else ""
        if yt:
            yt_short = youtube("youtube_short", short_path, short_meta, True, short_meta["description"] + link + "\n\n" + " ".join(short_meta["hashtags"]))
        if social:
            try:
                got = publishers.cross_post(short_path, title=short_meta["clean_title"], description=short_meta["description"] + link,
                                            hashtags=short_meta["hashtags"], youtube_url=yt_short or yt_long, only=social)
                res.update({f"{k}_short": v for k, v in got.items()})
            except Exception as e:
                publishers.log_social(short_meta["clean_title"], "all-short", False, f"crash: {str(e)[:300]}")
    return res


# ----------------------------------------------------------------------------- the job
async def render(job: Job, long_script, short_script, long_path, short_path) -> tuple[dict | None, dict | None]:
    await P.preflight_voice()
    long_info = short_info = None
    if long_script:
        job.step("long", "running", f"{len(long_script['scenes'])} scenes")
        long_info = await series.render_long(long_script, long_path)
        job.step("long", "done", f"{long_info['seconds'] / 60:.1f} minutes")
    if short_script:
        job.step("short", "running", f"{len(short_script['scenes'])} scenes")
        short_info = await series.render_short(short_script, short_path)
        job.step("short", "done", f"{short_info['seconds']:.0f} seconds")
    return long_info, short_info


def produce(spec: dict, job: Job) -> dict:
    niche, desc = niches.normalize(spec["niche"], spec["description"])
    topic, want_long, want_short = spec["topic"], spec["formats"]["long"], spec["formats"]["short"]
    info = books.find_book(topic) if (niche == "christian" and topic) else None
    print(f"=== Make: {topic or spec['title'] or 'your script'} [{niches.get(niche)['label']}] long={want_long} short={want_short} upload={spec['upload']} ===")

    job.step("scripts", "running")
    long_script = short_script = None
    needs_long_text = want_long or (want_short and not spec["script_short"] and spec["script_long"])
    if needs_long_text:
        if spec["script_long"]:
            print("Using your long script.")
            long_script = custom_long_script(topic, spec["script_long"], niche, desc)
        else:
            print("Writing the long script ...")
            long_script, _ = series.gen_long_script(topic, info, niche, desc)
    if want_short:
        if spec["script_short"]:
            print("Using your short script.")
            short_script = custom_short_script(topic, spec["script_short"], niche, desc)
        elif long_script is not None:
            print("Writing the teaser from the long script ...")
            short_script = series.gen_teaser(topic or long_script["title"], info, long_script, niche, desc)
        else:
            print("Writing the short script ...")
            short_script = P.generate_episode_content(topic, niche, desc)
    if spec["title"]:
        if long_script:
            long_script["title"] = spec["title"][:100]
        if short_script:
            short_script["title"] = spec["title"][:60]
    wl = series.long_word_count(long_script) if long_script else 0
    ws = P._count_words(short_script) if short_script else 0
    job.step("scripts", "done", " and ".join(x for x in ([f"long {wl} words"] if wl else []) + ([f"short {ws} words"] if ws else [])))

    os.makedirs("videos", exist_ok=True)
    stem = f"manual_{datetime.datetime.now():%Y%m%d-%H%M%S}_{P.slugify(topic or (long_script or short_script)['title'])}"
    long_path = os.path.join("videos", stem + "_long.mp4") if long_script and want_long else None
    short_path = os.path.join("videos", stem + "_short.mp4") if short_script else None
    long_info, short_info = asyncio.run(render(job, long_script if long_path else None, short_script, long_path, short_path))

    long_meta = series.make_long_meta(long_script, info, long_info["chapters"] if long_info else [], niche) if long_path else None
    short_meta = series.make_short_meta(short_script, info, niche) if short_path else None
    if spec["title"]:
        if long_meta:
            long_meta["title"] = spec["title"][:100]
    result = {"long": long_path and os.path.basename(long_path), "short": short_path and os.path.basename(short_path),
              "long_title": long_meta and long_meta["title"], "short_title": short_meta and short_meta["title"],
              "long_chapters": (long_info or {}).get("chapters", []), "upload": None}
    if spec["upload"]:
        job.step("upload", "running", ", ".join(spec["platforms"]))
        result["upload"] = publish_manual(long_path, short_path, long_meta, short_meta, spec["privacy"], spec["platforms"])
        failed = [k for k, v in result["upload"].items() if not v["ok"]]
        youtube_results = [v for k, v in result["upload"].items() if k.startswith(("youtube_","youtube:"))]
        principal_ok = bool(result["upload"]) and not failed
        job.step("upload", "done" if principal_ok else "failed",
                 ("YouTube complete; other destinations failed: " if principal_ok and failed else "Failed: ") + ", ".join(failed)
                 if failed else f"{len(result['upload'])} posted")
        if not principal_ok:
            print("One or more destinations failed or were skipped. See per-destination results.")
    print("=== Make complete ===")
    return result


def main(folder: str) -> int:
    job = Job(folder)
    with open(os.path.join(folder, "spec.json"), encoding="utf-8") as f:
        spec = json.load(f)
    if not store.acquire_run_lock("manual"):
        job.finish("failed", "Another video job is running. Wait for it to finish, then try again.")
        return 1
    try:
        job.begin()
        result = produce(spec, job)
        job.finish("done", result=result)
        return 0
    except P.ServiceOutage as e:
        print(f"!! {e}")
        job.finish("failed", str(e)[:400])
        return 3
    except (P.GeminiUnavailable, P.GeminiKeyError) as e:
        print(f"!! {e}")
        job.finish("failed", str(e)[:700])
        return 3
    except Exception as e:
        traceback.print_exc()
        job.finish("failed", f"{type(e).__name__}: {str(e)[:300]}")
        return 1
    finally:
        store.release_run_lock()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(os.path.abspath(sys.argv[1])))
