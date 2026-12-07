"""The 66 books of the Bible in order, with the categories used for the 'Story Behind' series.
Standard library only."""
import re

_CATEGORIES = [
    ("Law", ["Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy"]),
    ("History", ["Joshua", "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings", "1 Chronicles", "2 Chronicles",
                 "Ezra", "Nehemiah", "Esther"]),
    ("Wisdom and Poetry", ["Job", "Psalms", "Proverbs", "Ecclesiastes", "Song of Solomon"]),
    ("Major Prophets", ["Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Daniel"]),
    ("Minor Prophets", ["Hosea", "Joel", "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai",
                        "Zechariah", "Malachi"]),
    ("Gospels and Acts", ["Matthew", "Mark", "Luke", "John", "Acts"]),
    ("Epistles", ["Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians", "Philippians", "Colossians",
                  "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews", "James",
                  "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude"]),
    ("Revelation", ["Revelation"]),
]
BOOKS = [(name, cat) for cat, names in _CATEGORIES for name in names]      # canonical order, 66 entries
TOTAL = len(BOOKS)
SHORT_BOOKS = {"Obadiah", "Philemon", "2 John", "3 John", "Jude"}              # about 4 to 6 minutes
LONG_BOOKS = {"Genesis", "Psalms", "Isaiah", "Matthew", "Romans"}              # about 10 to 12 minutes

_ALIASES = {"psalm": "Psalms", "songs of solomon": "Song of Solomon", "song of songs": "Song of Solomon",
            "song of solomon": "Song of Solomon", "revelations": "Revelation", "the revelation": "Revelation",
            "acts of the apostles": "Acts"}
_ORD = {"i": "1", "1st": "1", "first": "1", "ii": "2", "2nd": "2", "second": "2", "iii": "3", "3rd": "3", "third": "3"}


def _clean(text: str) -> str:
    t = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    t = re.sub(r"\b(the story behind|story behind|the book of|book of|the)\b", " ", t)
    t = " ".join(t.split())
    parts = t.split(" ", 1)
    if len(parts) == 2 and parts[0] in _ORD:
        t = _ORD[parts[0]] + " " + parts[1]
    return _ALIASES.get(t, t)


_LOOKUP = {name.lower(): (i + 1, name, cat) for i, (name, cat) in enumerate(BOOKS)}


def find_book(topic: str):
    """Returns (number, name, category) if the topic is one of the 66 books, otherwise None."""
    key = _clean(topic)
    hit = _LOOKUP.get(key.lower()) or _LOOKUP.get(_ALIASES.get(key, key).lower())
    return hit


def next_book(number: int):
    return BOOKS[number][0] if 0 < number < TOTAL else None


def word_target(name: str) -> int:
    """Spoken words for the long video: about 150 words a minute."""
    if name in SHORT_BOOKS:
        return 650
    if name in LONG_BOOKS:
        return 1500
    return 1100


def default_list_text() -> str:
    lines = ["# The Story Behind each book of the Bible, in order. One topic per line: topic | hashtag, hashtag"]
    for name, cat in BOOKS:
        tag = re.sub(r"[^A-Za-z0-9]", "", name)
        lines.append(f"{name} | {tag}, BibleStudy, {re.sub(r'[^A-Za-z0-9]', '', cat)}")
    return "\n".join(lines) + "\n"
