"""Niches: who a channel is for and how its stories are told. Standard library only.

Christian faith is the primary (default) niche. Each niche supplies the voice, the parts of the story, the
rules to follow, the hashtags, and what the trend search looks for. 'Other' lets the owner describe a niche
and how each story should be developed in their own words."""

DEFAULT = "christian"
ORDER = ["christian", "apologetics", "sports", "politics", "electronics", "other"]
MIN_OTHER_DESCRIPTION = 20
MAX_DESCRIPTION = 1000

UNIVERSAL_RULES = ("Never include sexual content, graphic violence, hate, harassment or instructions for harm. Do not invent facts, "
                   "statistics, quotes, studies or events; if you are not sure of something, leave it out or say it is uncertain. "
                   "Do not defame real people. Do not present medical, legal or financial advice as fact.")

CHRISTIAN_VALUES = ("everything must reflect Philippians 4:8: true, honest, pure, lovely, of good report, virtuous and uplifting. "
                    "Stay positive and encouraging. Avoid controversy, politics, denominational disputes, attacks on other people or religions, "
                    "medical advice or promises of healing or wealth, and predictions about dates. Never invent or misquote a verse; only quote "
                    "verses you are certain of and name the reference.")
CHRISTIAN_DISCOVERY_VALUES = ("Philippians 4:8 - whatever is true, honest, pure, lovely, of good report, virtuous and praiseworthy. "
                              "Topics must be uplifting, biblically grounded and respectful.")

NICHES = {
    "christian": {
        "label": "Christian faith",
        "blurb": "Bible books, passages and teaching. The primary niche.",
        "role": "a gifted Bible teacher and storyteller",
        "channel": "a Christian faith YouTube channel",
        "parts": [("Hook", "Open with a vivid scene, question or surprising truth that draws the viewer in."),
                  ("Scripture", "The passage or verses at the heart of the topic, quoted accurately with references."),
                  ("Context", "The historical and cultural background that helps it come alive."),
                  ("Meaning", "What it really says, why it matters, and how it points to Jesus Christ."),
                  ("Illustration", "A story or picture that makes it real."),
                  ("Application", "How it speaks to the viewer's life today (fear, family, purpose, hope)."),
                  ("Prayer and blessing", "A short, heartfelt prayer or blessing, and one reflection question.")],
        "style": ["Tone: warm, pastoral, hopeful, and conversational, like a trusted mentor speaking to a friend.",
                  "Use simple language, short sentences, and vivid imagery. Avoid heavy jargon.",
                  "Be faithful to Scripture and historically accurate. Where scholars differ, say so gently.",
                  "Include 2-3 key Scripture quotes with references."],
        "values": CHRISTIAN_VALUES,
        "cta": "tell viewers to watch the full story on the channel (the link is in the description), and to like and subscribe",
        "closing": "If this blessed you, like, share and subscribe.",
        "tags": ["shorts", "viral", "faith", "bible", "Christ", "Jesus"],
        "long_tags": ["BibleStudy", "Bible", "Jesus"],
        "queries": ["bible stories shorts", "jesus miracles shorts", "christian faith encouragement shorts"],
        "discover": ("Positivity from the Bible, Bible stories, salvation through Christ, the healing miracles and miracles "
                     "of Christ, the holy and righteous acts of Christian believers, the Christian faith, and Jesus."),
        "discover_values": CHRISTIAN_DISCOVERY_VALUES,
        "topic_rule": "a specific Bible story, passage, miracle, act of faith or truth about Jesus or the Christian faith",
    },
    "apologetics": {
        "label": "Christian apologetics",
        "blurb": "A respectful, reasoned defense of the faith: questions, objections and evidence.",
        "role": "a gracious Christian apologist and teacher",
        "channel": "a Christian apologetics YouTube channel that gives respectful, reasoned answers to questions about God, Jesus, the Bible and the faith",
        "parts": [("The question", "Open with the real question or objection people ask, in a way that makes the viewer want the answer."),
                  ("Why it matters", "Why an honest person would care about it."),
                  ("The objection, fairly stated", "State the objection in its strongest, fairest form."),
                  ("The response", "The two or three strongest points from Scripture, history, reason and evidence."),
                  ("Follow-up questions", "The most common next questions, answered briefly."),
                  ("Where honest people differ", "What remains debated, with humility."),
                  ("Why it points to Christ", "Bring it back to Jesus, with a gentle invitation and a short blessing.")],
        "style": ["Tone: calm, confident and kind, answering 'with gentleness and respect' (1 Peter 3:15). Never mocking or sarcastic.",
                  "Use simple language and clear logic, one idea at a time. Explain any technical term.",
                  "Include 2-3 Scripture quotes with references where they truly bear on the point."],
        "values": ("be truthful and fair: represent opposing views accurately and charitably, never attack or mock people, do not invent statistics, "
                   "quotes, scholars, manuscripts or archaeological finds, and say so when scholars differ or the evidence is limited. "
                   "Reflect Philippians 4:8. Avoid politics and denominational disputes unless the topic is about them."),
        "cta": "tell viewers the full answer is on the channel (the link is in the description), and to like and subscribe",
        "closing": "If this helped you, like, share and subscribe.",
        "tags": ["shorts", "apologetics", "christian", "faith", "bible", "Jesus"],
        "long_tags": ["Apologetics", "ChristianFaith", "Jesus"],
        "queries": ["christian apologetics shorts", "is the bible reliable", "evidence for the resurrection shorts"],
        "discover": ("Christian apologetics: respectful, reasoned answers to common questions and objections about God, Jesus, "
                     "the Bible and the Christian faith."),
        "discover_values": "Topics must be respectful, truthful and reasoned. No mockery, no attacks on people or other religions, no unverifiable claims.",
        "topic_rule": "a specific question, objection or claim about God, Jesus, the Bible or the Christian faith, with a reasoned answer",
    },
    "sports": {
        "label": "Sports",
        "blurb": "Great games, comebacks, rivalries and athletes' journeys.",
        "role": "a gripping sports storyteller",
        "channel": "a sports storytelling YouTube channel",
        "parts": [("The moment", "Open with the most dramatic moment, or a surprising fact."),
                  ("The stakes", "What was on the line, and for whom."),
                  ("The build-up", "How the people and teams got there."),
                  ("The turning point", "The play, decision or moment that changed everything."),
                  ("What it meant", "The result and its impact."),
                  ("The takeaway", "The lesson or the feeling the viewer should keep.")],
        "style": ["Tone: energetic and vivid, like a great commentator telling a friend a story.",
                  "Short sentences, plain words, strong verbs."],
        "values": ("only state facts you are confident are true; use 'about' or 'roughly' for numbers you are unsure of; never invent quotes, "
                   "scores or statistics; be respectful to athletes, teams and fans; do not promote gambling."),
        "cta": "tell viewers to watch the full story on the channel (the link is in the description), and to like and subscribe",
        "closing": "If you enjoyed this, like, share and subscribe.",
        "tags": ["shorts", "viral", "sports"],
        "long_tags": ["Sports", "SportsStory"],
        "queries": ["greatest sports moments shorts", "sports comeback stories shorts", "underdog sports stories shorts"],
        "discover": "Sports stories: great games, comebacks, rivalries and athletes' journeys.",
        "discover_values": "Topics must be true and verifiable, respectful to people, with no gambling promotion and no rumours about real people.",
        "topic_rule": "a specific game, moment, athlete or rivalry with a real story behind it",
    },
    "politics": {
        "label": "Politics",
        "blurb": "Fair, factual explainers on public affairs and the history behind issues.",
        "role": "a calm, fair-minded explainer of politics and public affairs",
        "channel": "a politics and public-affairs explainer YouTube channel",
        "parts": [("The question", "Open with the question or surprising fact that makes the topic matter."),
                  ("Background", "How we got here, in plain words."),
                  ("What happened", "The key facts, in order."),
                  ("The main viewpoints", "The strongest reasoning of each main side, stated fairly."),
                  ("What is at stake", "Who is affected and how."),
                  ("What is still unknown", "What is disputed or not yet clear.")],
        "style": ["Tone: calm, clear and neutral. Explain terms. No insults or sarcasm."],
        "values": ("be accurate and fair; present the main viewpoints in their best form; do not endorse or attack any candidate, party or person; "
                   "do not make claims about elections, voting or ballots that you cannot support; separate facts from opinions and say when "
                   "something is disputed."),
        "cta": "tell viewers to watch the full explainer on the channel (the link is in the description), and to like and subscribe",
        "closing": "If this was useful, like, share and subscribe.",
        "tags": ["shorts", "news", "politics", "explained"],
        "long_tags": ["Politics", "Explained"],
        "queries": ["politics explained shorts", "how government works shorts", "history of political movements shorts"],
        "discover": "Politics and public affairs explained fairly: how institutions work, the history behind issues, and the main viewpoints.",
        "discover_values": "Topics must be fair, accurate and non-partisan, with no unverified claims, no election misinformation and no attacks on people.",
        "topic_rule": "a specific issue, event, institution or question in public affairs, explained fairly",
    },
    "other": {
        "label": "Other (describe it)",
        "blurb": "Anything else. You describe the niche and how each story should be told.",
        "role": "a skilled storyteller",
        "channel": "a YouTube channel",
        "parts": None,
        "style": ["Tone: clear, engaging and conversational. Simple language, short sentences, vivid imagery."],
        "values": "be truthful and respectful, and suitable for a general audience.",
        "cta": "tell viewers to watch the full video on the channel (the link is in the description), and to like and subscribe",
        "closing": "If you enjoyed this, like, share and subscribe.",
        "tags": ["shorts", "viral"],
        "long_tags": [],
        "queries": [],
        "discover": "",
        "discover_values": "Topics must be truthful, respectful and suitable for all ages, with no hate, harassment, sexual content, graphic violence or unverifiable claims.",
        "topic_rule": "a specific, concrete story or question that fits the channel description",
    },
}


NICHES["electronics"] = {
    "label": "Electronics & technology",
    "blurb": "Components, circuits, gadgets, repairs and clear technology explainers.",
    "role": "a careful electronics educator and technology storyteller",
    "channel": "an electronics and technology education YouTube channel",
    "parts": [("The question", "Open with a concrete problem or surprising observation."),
              ("How it works", "Explain the principle in plain language, defining technical terms."),
              ("Example", "Use a realistic low-voltage example and explain component roles."),
              ("Common mistakes", "Explain limitations, trade-offs and common misunderstandings."),
              ("Takeaway", "Summarize the useful lesson and invite a related question.")],
    "style": ["Clear, practical and friendly. Explain jargon; distinguish illustrations from measurements."],
    "values": "Do not invent specifications, measurements, tests or product experience. Distinguish facts from estimates. Avoid unsafe mains-voltage, battery or high-voltage instructions; use safe low-voltage conceptual examples.",
    "cta": "invite viewers to watch the full explanation, like and subscribe",
    "closing": "If this helped you understand it, like, share and subscribe.",
    "tags": ["shorts", "electronics", "technology"],
    "long_tags": ["Electronics", "Technology", "Explained"],
    "queries": ["electronics explained shorts", "how circuits work", "electronic components explained"],
    "discover": "Electronics and technology: components, circuits, gadgets, troubleshooting concepts and how devices work.",
    "discover_values": "Accurate explanations, no invented specifications or test results, no unsafe electrical instructions.",
    "topic_rule": "a concrete component, circuit concept, device or technology question with a clear explanation",
}


def get(niche: str) -> dict:
    return NICHES.get(niche) or NICHES[DEFAULT]


def normalize(niche: str | None, description: str = "") -> tuple[str, str]:
    """Returns a valid (niche, description); raises ValueError when 'other' has no real description."""
    niche = niche if niche in NICHES else DEFAULT
    desc = " ".join(str(description or "").split())[:MAX_DESCRIPTION]
    if niche == "other" and len(desc) < MIN_OTHER_DESCRIPTION:
        raise ValueError("For 'Other', describe the niche in at least a sentence: who it is for, the tone, and how each story should be developed.")
    return niche, desc


def options() -> list[dict]:
    return [{"id": k, "label": NICHES[k]["label"], "blurb": NICHES[k]["blurb"]} for k in ORDER]


def guidance_block(description: str) -> str:
    if not description:
        return ""
    return ("\nCHANNEL OWNER'S GUIDANCE (follow it for audience, tone and how the story is developed; the rules below still apply):\n"
            f"<<<\n{description}\n>>>\n")


def channel_text(niche: str, description: str) -> str:
    n = get(niche)
    if niche == "other":
        return f"a YouTube channel described by its owner as: {description}"
    return n["channel"]


def core_hashtags(niche: str) -> list[str]:
    return list(get(niche)["tags"])


def long_hashtags(niche: str) -> list[str]:
    return list(get(niche)["long_tags"])


def closing_cta(niche: str) -> str:
    return get(niche)["closing"]


def sections_of(niche: str):
    parts = get(niche)["parts"]
    return [p[0] for p in parts] if parts else None


# ----------------------------------------------------------------------------- prompts
SECTION_OPENING = '''OUTPUT FORMAT: return JSON only. Split the script into scenes of 30 to 70 words each, in order, following the parts above. {section_rule} Narration is read by a text-to-speech voice: plain spoken sentences, no markdown, no emojis, no [PAUSE] or [VISUAL] markers. Where the narrator should breathe, set "pause" to true. For every scene give "visual_query": a different 2-4 word stock-photo search phrase for a real photograph that directly illustrates the scene’s subject, such as its devices, components, objects or setting. Also give a title (max 70 characters), a short description, tags and hashtags.'''

def build_long_prompt(niche: str, topic: str, description: str, words: int, lo: int, hi: int, feedback: str = "", book=None) -> tuple[str, list | None]:
    """Returns (prompt, sections). `book` is (number, name, category, total) for a Story Behind book video."""
    n = get(niche)
    if niche == "christian" and book:
        return _book_prompt(book, words, lo, hi, feedback, description), BOOK_SECTIONS
    parts = n["parts"]
    if parts:
        numbered = "\n".join(f"{i}. {label.upper()}: {text}" for i, (label, text) in enumerate(parts, 1))
        section_rule = f'Put the part in "section" (exactly one of: {", ".join(p[0] for p in parts)}).'
        sections = [p[0] for p in parts]
    else:
        numbered = ("Develop the story the way the owner's guidance describes. If it does not say, use: a gripping hook, the background, "
                    "the key moments in order, why it matters, and a closing thought.")
        section_rule = 'Put a short 1-3 word label for the part of the story in "section"; scenes in the same part share the same label.'
        sections = None
    prompt = (f'You are {n["role"]}, creating a narration-ready script for a video for {channel_text(niche, description)}.\n\n'
              f'Write an engaging script of about {words} words (no fewer than {lo} and no more than {hi}) about: {topic}\n'
              f'Tell it as a natural, flowing story (not a dry list) that covers these parts in order:\n{numbered}\n\n'
              "STYLE GUIDELINES:\n" + "\n".join("- " + s for s in n["style"]) + "\n"
              + guidance_block(description if niche != "christian" or description else "")
              + f'\nRULES: {n["values"]} {UNIVERSAL_RULES}\n\n'
              + SECTION_OPENING.format(section_rule=section_rule) + (f"\n{feedback}" if feedback else ""))
    return prompt, sections


def build_teaser_prompt(niche: str, description: str, name: str, series_line: str, lo: int, hi: int, long_title: str,
                        summary: str, opening: str, feedback: str = "") -> str:
    n = get(niche)
    return (f"You write short-form video scripts for {channel_text(niche, description)}.\n"
            f'Write a 60 to 90 second teaser ({lo} to {hi} words in total across 6 to 8 scenes) for Reels, TikTok and YouTube Shorts about "{name}"{series_line}. '
            "It points viewers to the full video on the channel.\n" + guidance_block(description) + "\n"
            "Source material from the full video (stay consistent with it and invent nothing new):\n"
            f"Title: {long_title}\nSummary: {summary}\nOpening of the full script: {opening}\n\n"
            "Rules:\n"
            "- Scene 1 is the HOOK, 12-20 words: a shocking fact, a bold claim, a surprising contradiction or a provocative question. Never start with a greeting or \"Today\".\n"
            "- Middle scenes: one vivid, accurate detail per scene. Short, punchy sentences, speak to \"you\". End most scenes with an open loop that makes people keep watching.\n"
            f"- The FINAL scene is the CALL TO ACTION, 25-40 words: {n['cta']}. Use the words \"full\", \"like\" and \"subscribe\".\n"
            "- Plain spoken sentences only: no emojis, hashtags, markdown, stage directions or scene labels.\n"
            f"- Rules: {n['values']} {UNIVERSAL_RULES}\n"
            "For every scene give image_search_query (2-4 words, a real photographable thing, different each scene, no people's names) and a visual_prompt.\n"
            "Also write a curiosity-driven title of at most 60 characters (no hashtags or emojis), a short youtube_description, 5-8 tags and 8-12 hashtags (without #).\n"
            + feedback)


def build_short_prompt(niche: str, topic: str, description: str, min_scenes: int, feedback: str = "") -> str:
    """The standalone short (trending topics and the older list) for a non-default niche."""
    n = get(niche)
    return (f"You are a top YouTube Shorts scriptwriter for {channel_text(niche, description)}. Write a vertical video script about: {topic}\n\n"
            f"LENGTH: {min_scenes}-8 scenes. The spoken narration across ALL scenes must total 155-175 words (about 65-75 seconds when read aloud). Count the words carefully.\n\n"
            "STRUCTURE\n"
            "1. Scene 1 is the HOOK, 12-20 words. It must stop the scroll in the first 3 seconds with a shocking fact, a bold claim, a surprising contradiction or a provocative question. "
            "Never open with a greeting, \"Welcome\", \"Today\", \"In this video\" or a generic introduction.\n"
            "2. Middle scenes deliver real value. Short, punchy sentences, speak directly to \"you\", one idea per scene. End most scenes with an open loop or a twist that keeps people watching.\n"
            "3. Around the middle, ask viewers a question and invite them to answer it in the comments.\n"
            "4. The FINAL scene is the CALL TO ACTION, 30-45 words, with real urgency. It must clearly tell viewers to LIKE the video, SHARE it with someone who needs it, COMMENT, and SUBSCRIBE "
            "right now so they do not miss the next video. Use the words \"like\", \"share\", \"comment\" and \"subscribe\".\n\n"
            "STYLE:\n" + "\n".join("- " + s for s in n["style"]) + "\n- Energetic, clear, emotionally engaging, accurate.\n"
            + guidance_block(description)
            + f"RULES: {n['values']} {UNIVERSAL_RULES}\n"
            "Narration is read by a text-to-speech voice, so write plain spoken sentences only: no emojis, hashtags, markdown, stage directions or scene labels.\n\n"
            "IMAGES: for every scene give image_search_query: a 2-4 word phrase for a real stock photo that directly illustrates the subject and niche (for example circuit boards and components for electronics, or relevant people, objects and settings). "
            "Each scene's phrase must be different. Never use people's names or abstract ideas. Also give a visual_prompt describing the scene.\n\n"
            "Also write: a curiosity-driven title of at most 60 characters (no hashtags or emojis), a short youtube_description, 5-8 tags, and 8-12 hashtags (without the # symbol) that are popular "
            "for this niche and truthful for this video. Never use misleading or unrelated tags.\n" + feedback)


def discovery(niche: str, description: str) -> dict:
    n = get(niche)
    desc = description if niche == "other" else (n["discover"] + (f" Owner's guidance: {description}" if description else ""))
    queries = list(n["queries"]) or ([description[:80]] if description else [])
    return {"description": desc, "values": n["discover_values"], "queries": queries, "channel": channel_text(niche, description),
            "topic_rule": n["topic_rule"]}


def _book_prompt(book, words, lo, hi, feedback, description):
    number, name, category, total = book
    series_line = (f'\nSERIES: this is Book {number} of {total} in a series that walks through the whole Bible ({category}). '
                   f'You may say "Book {number} of {total}" once, in the opening.\n')
    return BOOK_TEMPLATE.format(subject=f"the book of {name}", name=name, words=words, lo=lo, hi=hi, series_line=series_line,
                                adapt_line=guidance_block(description), sections=", ".join(BOOK_SECTIONS), feedback=feedback)


BOOK_SECTIONS = ["Hook", "Author", "Background", "Audience", "Culture and setting", "Theme and structure", "Main message", "Application and blessing"]
BOOK_TEMPLATE = """You are a gifted Bible teacher and storyteller creating a script for a faith-building video on {subject}.

Write a warm, engaging, narration-ready script of about {words} words (no fewer than {lo} and no more than {hi}) that tells "The Story Behind {name}." Cover these elements in a natural, flowing story (not a dry list):

1. HOOK (first 20 seconds): Open with a vivid scene, question, or surprising fact that draws the viewer in.

2. AUTHOR: Who wrote it, their background, their personal story, and any scholarly views on authorship, stated respectfully.

3. BACKGROUND TO THE WRITING: When, where, and why it was written. What was happening in the author's life and in the nation or church at the time?

4. AUDIENCE: Who it was first written to, what they were facing (struggles, temptations, hopes), and why they needed this message.

5. CULTURE AND SETTING: Political, religious, social, and daily-life details of the time that help the book come alive (rulers, customs, language, geography).

6. THEME AND STRUCTURE: The central theme and a simple overview of how the book unfolds, with one or two key passages.

7. MAIN MESSAGE: The core truth God is communicating, and how the book points to Jesus Christ.

8. APPLICATION AND BLESSING: Show how this message speaks to the viewer's life today (fear, family, purpose, hope, etc.). Close with a short, heartfelt prayer or blessing over the viewer, speaking life, peace, and encouragement.

STYLE GUIDELINES:
- Tone: warm, pastoral, hopeful, and conversational, like a trusted mentor speaking to a friend.
- Use simple language, short sentences, and vivid imagery. Avoid heavy jargon.
- Be faithful to Scripture and historically accurate. Where scholars differ, say so gently.
- Include 2-3 key Scripture quotes with references.
- End with a call to reflect, such as one reflection question, and a blessing.
{series_line}{adapt_line}
VALUES: everything must reflect Philippians 4:8: true, honest, pure, lovely, of good report, virtuous and uplifting. Never invent or misquote a verse; only quote verses you are certain of and name the reference. Avoid politics, denominational disputes, attacks on other people or religions, medical or prosperity promises, and predictions about dates.

OUTPUT FORMAT: return JSON only. Split the script into scenes of 30 to 70 words each, in order, following the eight elements above. Put the element in "section" (exactly one of: {sections}). Narration is read by a text-to-speech voice: plain spoken sentences, no markdown, no emojis, no [PAUSE] or [VISUAL] markers. Where the narrator should breathe, set "pause" to true. For every scene give "visual_query": a different 2-4 word stock-photo search phrase for a real photograph that directly illustrates the scene’s subject, such as its devices, components, objects or setting. Also give a title (max 70 characters), a short description, tags and hashtags.
{feedback}"""
