"""Find what is trending in the Christian-faith niche and queue ORIGINAL topics for the pipeline.

    python src/discover_topics.py             # discover and append new topics to trend_topics.txt
    python src/discover_topics.py --dry-run   # show what it would add, change nothing

How it works
1. YouTube Data API: searches recent, high-view Shorts for each niche search phrase in niches.txt
   (about 100 quota units per search) and reads their titles and hashtags.
2. Gemini turns those signals into NEW topic ideas with fresh angles. It never copies another
   creator's title or script.
3. Every idea must pass a strict values filter (Philippians 4:8) before it is queued.
4. Accepted ideas are appended to trend_topics.txt as:  topic | hashtag, hashtag, ...
"""
import os
import re
import sys
import json
import time
import random
import argparse
import datetime
from collections import Counter

from pydantic import BaseModel, Field
from google.genai import types
from googleapiclient.discovery import build

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import envload
envload.init()
import niches
import quota
import store
import pipeline as P  # reuses the Gemini client, safety settings and queue helpers

TREND_FILE = "trend_topics.txt"
TREND_STATE = "trends_state.json"
NICHES_FILE = "niches.txt"
MAX_PENDING = int(os.environ.get("TREND_MAX_PENDING", "4"))   # skip discovery while this many unused topics wait

NICHE_DESCRIPTION = (
    "Positivity from the Bible, Bible stories, salvation through Christ, the healing miracles and miracles "
    "of Christ, the holy and righteous acts of Christian believers, the Christian faith, and Jesus."
)
VALUES = (
    "Philippians 4:8 - whatever is true, honest, pure, lovely, of good report, virtuous and praiseworthy. "
    "Topics must be uplifting, biblically grounded and respectful."
)


class TopicIdea(BaseModel):
    topic: str = Field(description="One-line topic for a 60-80 second video, naming the specific story, event, passage, "
                                   "question or truth it is about.")
    hashtags: list[str] = Field(description="3-5 hashtags WITHOUT the # symbol, relevant to this topic, "
                                            "preferring ones seen in the trend data.")


class TopicBatch(BaseModel):
    topics: list[TopicIdea]


CHANNEL = "a Christian faith YouTube Shorts channel"
TOPIC_RULE = "a specific Bible story, passage, miracle, act of faith or truth about Jesus or the Christian faith"
CHRISTIAN_EXTRA_RULES = ("- Scripture must be accurate; do not invent stories or verses.\n"
                         "- Uplifting and positive only. No politics, controversy, denominational disputes, attacks on others,\n"
                         "  medical or healing promises for today, prosperity promises, or end-times date predictions.\n")
EXTRA_RULES = CHRISTIAN_EXTRA_RULES
CHRISTIAN_CHANNEL = CHANNEL
CHRISTIAN_TOPIC_RULE = TOPIC_RULE


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


# ----------------------------------------------------------------- trend signals

def search_trending(youtube, query: str, days: int = 14, region: str = "US", max_results: int = 10) -> list[dict]:
    after = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    quota.record(1, "search", "searches")
    resp = youtube.search().list(
        part="id", q=query, type="video", videoDuration="short", order="viewCount",
        publishedAfter=after, regionCode=region, relevanceLanguage="en",
        safeSearch="strict", maxResults=max_results,
    ).execute()
    ids = [i["id"]["videoId"] for i in resp.get("items", [])]
    if not ids:
        return []
    quota.record(1, "list", "other")
    details = youtube.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
    out = []
    for v in details.get("items", []):
        sn = v["snippet"]
        text = f"{sn.get('title', '')} {sn.get('description', '')}"
        out.append({
            "title": sn.get("title", ""),
            "views": int(v.get("statistics", {}).get("viewCount", 0)),
            "hashtags": [h.lower() for h in re.findall(r"#(\w+)", text)] + [t.lower().replace(" ", "") for t in sn.get("tags", [])[:8]],
        })
    return out


def gather_signals(queries: list[str], region: str) -> tuple[list[dict], Counter]:
    api_key = os.environ.get("YOUTUBE_API_KEY")
    if not api_key:
        print("YOUTUBE_API_KEY is not set: no trend data, proposing evergreen topics only.")
        return [], Counter()
    youtube = build("youtube", "v3", developerKey=api_key)
    videos = []
    for q in queries:
        if not (quota.can_spend(1, "searches") and quota.can_spend(1, "other")):
            print("  Quota guard: not enough YouTube quota left today for a trend search. Skipping.")
            break
        try:
            found = search_trending(youtube, q, region=region)
            print(f"  '{q}': {len(found)} recent popular Shorts")
            videos += found
        except Exception as e:
            print(f"  Search failed for '{q}': {str(e)[:150]}")
    videos.sort(key=lambda v: v["views"], reverse=True)
    tags = Counter(h for v in videos for h in v["hashtags"] if 3 <= len(h) <= 25)
    return videos[:25], tags


# ----------------------------------------------------------------- Gemini steps

def propose_topics(signals: list[dict], tags: Counter, avoid: list[str], n: int) -> list[TopicIdea]:
    trend_block = "\n".join(f"- {v['title']} ({v['views']:,} views)" for v in signals) or "(no trend data available)"
    tag_block = ", ".join(f"{t}" for t, _ in tags.most_common(25)) or "(none)"
    prompt = f"""You plan content for {CHANNEL}.
Channel niche: {NICHE_DESCRIPTION}
Values every topic must meet: {VALUES}

Recent popular videos in this niche (use them only as signals of what people want to watch):
{trend_block}

Popular hashtags seen: {tag_block}

Propose {n} NEW, ORIGINAL video topics inspired by what is resonating. Rules:
- Each topic is {TOPIC_RULE}.
- Use fresh angles. Never copy or closely paraphrase any title above.
{EXTRA_RULES}- Do not repeat these existing topics: {json.dumps(avoid[-60:])}
Give 3-5 relevant hashtags (without #) per topic, preferring the popular ones above when relevant."""
    resp = P.gemini_generate(
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json", response_schema=TopicBatch,
            temperature=0.9, safety_settings=P.SAFETY_SETTINGS),
    )
    return [TopicIdea(**t) for t in json.loads(resp.text)["topics"]]


def topic_passes_values(topic: str) -> bool:
    """Second-pass moderation. Fails CLOSED: any error or doubt means the topic is rejected."""
    for attempt in range(3):
        try:
            resp = P.gemini_generate(
                contents=(
                    f'Video topic: "{topic}"\n'
                    f"Values: {VALUES}\n"
                    "Approve ONLY if the topic is clearly uplifting, biblically grounded, truthful, respectful and "
                    "suitable for all ages, and contains NONE of: politics, controversy, denominational disputes, "
                    "attacks on people or religions, sexual content, violence focus, medical or healing promises "
                    "for today, prosperity promises, end-times date predictions, or unverifiable claims. "
                    'Reply ONLY with JSON: {"ok": true} or {"ok": false}.'),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", temperature=0, safety_settings=P.SAFETY_SETTINGS),
            )
            return json.loads(resp.text).get("ok") is True
        except Exception as e:
            if isinstance(e, P.GeminiKeyError):
                raise
            return False      # busy models were already retried inside gemini_generate; fail closed
    return False


# ----------------------------------------------------------------- queue handling

def known_topics() -> set:
    seen = set()
    for f in ("topics.txt", TREND_FILE):
        if os.path.exists(f):
            seen |= {norm(t) for t in P.read_topics(f)}
    for f in ("topics_state.json", TREND_STATE):
        if os.path.exists(f):
            seen |= {norm(d["topic"]) for d in P.load_state(f)["done"]}
    return seen


def pending_count() -> int:
    if not os.path.exists(TREND_FILE):
        return 0
    done = {d["topic"] for d in P.load_state(TREND_STATE)["done"]}
    return sum(1 for t in P.read_topics(TREND_FILE) if t not in done)


def main() -> None:
    ap = argparse.ArgumentParser(description="Discover trending Christian-niche topics and queue them.")
    ap.add_argument("--count", type=int, default=int(os.environ.get("TREND_TOPICS_PER_RUN", "4")),
                    help="How many new topics to propose per run.")
    ap.add_argument("--max-queries", type=int, default=int(os.environ.get("TREND_QUERIES", "1")),
                    help="Trend searches per run (one search-bucket request each).")
    ap.add_argument("--region", default=os.environ.get("TREND_REGION", "US"))
    ap.add_argument("--dry-run", action="store_true", help="Print the result without writing anything.")
    args = ap.parse_args()

    if not args.dry_run and pending_count() >= MAX_PENDING:
        print(f"Queue already has {pending_count()} unused topics (limit {MAX_PENDING}). Skipping discovery.")
        return

    global NICHE_DESCRIPTION, VALUES, CHANNEL, TOPIC_RULE, EXTRA_RULES
    niche, owner_desc = store.get_default_niche("trends")
    cfg = niches.discovery(niche, owner_desc)
    NICHE_DESCRIPTION, VALUES = cfg["description"], cfg["values"]
    if niche == niches.DEFAULT:
        CHANNEL, TOPIC_RULE, EXTRA_RULES = CHRISTIAN_CHANNEL, CHRISTIAN_TOPIC_RULE, CHRISTIAN_EXTRA_RULES
    else:
        CHANNEL, TOPIC_RULE = cfg["channel"], cfg["topic_rule"]
        EXTRA_RULES = ("- Facts must be accurate; do not invent events, quotes or statistics.\n"
                       "- Follow the values above, and keep every topic respectful and suitable for a general audience.\n")
    print(f"Trend niche: {niches.get(niche)['label']}")
    phrases = (P.read_topics(NICHES_FILE) if os.path.exists(NICHES_FILE) else [NICHE_DESCRIPTION]) if niche == niches.DEFAULT else (cfg["queries"] or [NICHE_DESCRIPTION[:80]])
    queries = random.sample(phrases, min(args.max_queries, len(phrases)))
    print("Looking for trends...")
    signals, tags = gather_signals(queries, args.region)

    seen = known_topics()
    ideas = propose_topics(signals, tags, avoid=sorted(seen), n=args.count)
    print(f"Gemini proposed {len(ideas)} topics.")

    accepted = []
    for idea in ideas:
        topic = " ".join(idea.topic.replace("|", " ").split())
        if not topic or norm(topic) in seen:
            continue
        if not topic_passes_values(topic):
            print(f"  Rejected by values filter: {topic}")
            continue
        seen.add(norm(topic))
        hashtags = [re.sub(r"[^A-Za-z0-9_]", "", h) for h in idea.hashtags][:5]
        accepted.append((topic, [h for h in hashtags if h]))
        print(f"  Accepted: {topic}  [{', '.join(accepted[-1][1])}]")

    if args.dry_run:
        print("Dry run: nothing written.")
        return
    if accepted:
        store.set_topic_niche([t for t, _ in accepted], niche, owner_desc, "trends")       # each topic keeps the niche it was found for
        with open(TREND_FILE, "a", encoding="utf-8") as f:
            if f.tell() == 0:
                f.write("# Auto-discovered topics (written by discover_topics.py). Edit or delete lines freely.\n")
            for topic, tags_ in accepted:
                f.write(f"{topic} | {', '.join(tags_)}\n")
    print(f"Added {len(accepted)} topics to {TREND_FILE}.")


if __name__ == "__main__":
    main()
