"""lore-check tools: wiki API calls, caching, source tiers, quote verification, input reading.

Deterministic code only, no AI inside. Standard library only; optional extras are imported where used.
"""
import argparse
import bisect
import difflib
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
import time
from pathlib import Path

HERE = Path(__file__).parent


def load_games(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


PRESETS = load_games(HERE / "presets.json")  # hand-tuned tiers for wikis we know; ships with the repo
GAMES_FILE = HERE / "games.json"  # the user's saved list; git-ignored, made by the app's Save
GAMES = load_games(GAMES_FILE)


def ensure_game(key):
    """Make a preset usable for this run without saving it. True if the game is known."""
    if key not in GAMES and key in PRESETS:
        GAMES[key] = dict(PRESETS[key])
    return key in GAMES
UA = "lore-checker/0.1 (+https://github.com/gregman2121/lore-checker)"


class WikiError(Exception):
    pass


class MissingExtra(Exception):
    pass


def _urlget(url, headers):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read()


GET = _urlget  # the default getter; tests swap this (or pass get=) to stay offline


def api(wiki, params, get=None):
    """One MediaWiki API call. Any failure (HTTP status, timeout, API error object) becomes a WikiError."""
    q = {**params, "format": "json", "formatversion": 2, "redirects": 1}
    url = f"{wiki}/api.php?{urllib.parse.urlencode(q)}"
    try:
        data = json.loads((get or GET)(url, {"User-Agent": UA}))
    except urllib.error.HTTPError as e:
        raise WikiError(f"{wiki} answered HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WikiError(f"{wiki} unreachable: {e}") from None
    except ValueError:
        raise WikiError(f"{wiki} sent something that isn't JSON") from None
    if "error" in data:
        err = data["error"]
        raise WikiError(f"{wiki}: {err.get('code')}: {err.get('info')}")
    return data


KEEP_FIRST = {"blockquote", "quote", "headquote"}  # templates whose first parameter is the quoted text
DROP_LINK = re.compile(r"^\s*:?\s*(file|image|category)\s*:", re.I)


def _template(m):
    parts = m.group(1).split("|")
    if parts[0].strip().lower() in KEEP_FIRST and len(parts) > 1:
        return parts[1].strip()
    return ""


def _link(m):
    inner = m.group(1)
    if DROP_LINK.match(inner):
        return ""
    return inner.split("|")[-1]


def _until_stable(pattern, repl, text):
    while True:
        new = pattern.sub(repl, text)
        if new == text:
            return text
        text = new


TEMPLATE = re.compile(r"\{\{([^{}]*)\}\}")
LINK = re.compile(r"\[\[([^\[\]]*)\]\]")


def clean(wikitext):
    """Wiki markup to plain text (regex only). Innermost-first loops handle nested templates and links."""
    t = re.sub(r"<!--.*?-->", "", wikitext, flags=re.S)
    t = re.sub(r"<ref[^>]*/>", "", t)  # self-closing; a name like "ME3/Javik" may hold a slash
    t = re.sub(r"<ref[^>]*>.*?</ref>", "", t, flags=re.S)
    t = _until_stable(TEMPLATE, _template, t)
    t = _until_stable(LINK, _link, t)
    t = re.sub(r"\[https?://\S+ ([^\]]+)\]", r"\1", t)  # [http://x label] -> label
    t = re.sub(r"<[^>]+>", "", t)
    t = t.replace("'''", "").replace("''", "")
    t = re.sub(r"[ \t]+", " ", t)
    return "\n".join(line.strip() for line in t.splitlines()).strip()


HEADING = re.compile(r"^(=+)\s*(.*?)\s*\1\s*$", re.M)


def sections(wikitext):
    """[(heading, cleaned text)], the lead section first with heading ""."""
    out, last, head = [], 0, ""
    for m in HEADING.finditer(wikitext):
        out.append((head, clean(wikitext[last:m.start()])))
        head, last = clean(m.group(2)), m.end()
    out.append((head, clean(wikitext[last:])))
    return out


CACHE = HERE / ".cache"
MAX_AGE = 7 * 86400


def cache_path(game, title):
    """A safe, distinct Windows filename: readable part plus a hash, since replacing characters alone collides."""
    readable = re.sub(r"[^\w\-. ()]", "_", title)[:100].rstrip(" .")
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
    return CACHE / game / f"{readable}-{digest}.json"


def _cached(path, fresh):
    if fresh or not path.exists() or time.time() - path.stat().st_mtime > MAX_AGE:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def page_url(wiki, title):
    path = urllib.parse.quote(title.replace(" ", "_"), safe="/:()'")  # kept out of the f-string for Python 3.10
    return f"{wiki}/wiki/{path}"


def page(game, title, fresh=False, get=None):
    """{"title", "wiki", "url", "sections": [[heading, text], ...]}, from the first wiki that has the page."""
    path = cache_path(game, title)
    hit = _cached(path, fresh)
    if hit:
        return hit
    err = None
    for wiki in GAMES[game]["wikis"]:
        try:
            data = api(wiki, {"action": "parse", "page": title, "prop": "wikitext"}, get)["parse"]
        except WikiError as e:
            err = e
            continue
        real = data["title"]
        return _save(path, {"title": real, "wiki": wiki, "url": page_url(wiki, real),
                            "sections": [list(s) for s in sections(data["wikitext"])]})
    raise err


def search(game, terms, limit=5, get=None):
    """[{"title", "wiki", "snippet"}], each wiki in order."""
    out = []
    for wiki in GAMES[game]["wikis"]:
        hits = api(wiki, {"action": "query", "list": "search", "srsearch": terms, "srwhat": "text",
                          "srlimit": limit}, get)["query"]["search"]
        out += [{"title": h["title"], "wiki": wiki, "snippet": html.unescape(re.sub(r"<[^>]+>", "", h["snippet"]))}
                for h in hits]
    return out


def subpages(game, title, get=None):
    # shortcut: one 500-title batch, no continuation; no ME page has anywhere near that many subpages
    out = []
    for wiki in GAMES[game]["wikis"]:
        out += [p["title"] for p in api(wiki, {"action": "query", "list": "allpages", "apprefix": f"{title}/",
                                               "aplimit": 500}, get)["query"]["allpages"]]
    return out


def _category(game, key, name, get, **extra):
    """Category member titles, cached on disk like pages (tier() needs them on every verify)."""
    if not name:
        return []  # a game added by search has no such category; "Category:" alone is an API error
    path = CACHE / game / f"_{key}.json"
    hit = _cached(path, False)
    if hit is not None:
        return hit
    out = []
    for wiki in GAMES[game]["wikis"]:
        # shortcut: one 500-member batch, no continuation; the ME categories hold 29 and 62
        out += [m["title"] for m in api(wiki, {"action": "query", "list": "categorymembers",
                                               "cmtitle": f"Category:{name}", "cmlimit": 500, **extra},
                                        get)["query"]["categorymembers"]]
    return _save(path, out)


def dialogue_pages(game, get=None):
    return [t for t in _category(game, "dialogue", GAMES[game]["dialogue_category"], get) if "/" in t]


def book_titles(game, get=None):
    return _category(game, "books", GAMES[game]["books_category"], get, cmnamespace=0)


def tier(game, title, section, get=None):
    """in-game > book > speculation > wiki, by the rules in games.json."""
    g = GAMES[game]
    if (g["codex_prefix"] and title.startswith(g["codex_prefix"])) or title in dialogue_pages(game, get):
        return "in-game"
    prefix = g["name"] + ": "
    books = book_titles(game, get)
    if section in books or section in {b.removeprefix(prefix) for b in books}:
        return "book"
    if section in g["speculation_sections"]:
        return "speculation"
    return "wiki"



WIKI_HOSTS = (".fandom.com", ".wiki.gg")  # the only hosts a search or a pasted URL may make us fetch


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_wiki(name, get=None):
    """[{"key", "name", "wiki"}] for a game name or a pasted Fandom / wiki.gg URL. Known games come back without a
    request; otherwise subdomains guessed from the name are asked for their siteinfo (Fandom's own cross-wiki search
    sits behind a bot check)."""
    name = name.strip()
    for key, g in GAMES.items():
        if _squash(name) in (_squash(key), _squash(g["name"])):
            return [{"key": key, "name": g["name"], "wiki": g["wikis"][0]}]
    if "://" in name:
        u = urllib.parse.urlsplit(name)
        host = (u.hostname or "").lower()
        if u.scheme != "https" or not host.endswith(WIKI_HOSTS) or u.port:
            return []
        candidates = [f"https://{host}"]
        for key, g in GAMES.items():
            if candidates[0] in g["wikis"]:
                return [{"key": key, "name": g["name"], "wiki": candidates[0]}]
    else:
        words = re.findall(r"[a-z0-9]+", name.lower())
        if words[:1] == ["the"] and len(words) > 1:
            words = words[1:]
        slugs = dict.fromkeys(["".join(words), "-".join(words)]) if words else {}
        candidates = [f"https://{s}{h}" for s in slugs for h in WIKI_HOSTS]
    out = []
    for wiki in candidates:
        try:
            q = api(wiki, {"action": "query", "meta": "siteinfo", "siprop": "general|statistics"}, get)["query"]
            site = q["general"]["sitename"]
        except (WikiError, KeyError, TypeError):
            continue
        if any(h["name"] == site.removesuffix(" Wiki") and h["articles"] == q.get("statistics", {}).get("articles")
               for h in out):
            continue  # eldenring and elden-ring are often one wiki under two names
        sub, host = wiki.removeprefix("https://").split(".", 1)
        key, label = (sub if host == "fandom.com" else f"{sub}-{host.replace('.', '')}"), site.removesuffix(" Wiki")
        for k, g in PRESETS.items():
            if wiki in g["wikis"]:
                key, label = k, g["name"]  # a deleted preset game comes back under its own key and settings
        out.append({"key": key, "name": label, "wiki": wiki,
                    "articles": (q.get("statistics") or {}).get("articles", 0)})
    return sorted(out, key=lambda h: -h["articles"])  # the busiest wiki is usually the maintained one


def _save_games():
    tmp = GAMES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(GAMES, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(GAMES_FILE)


def add_game(hit):
    """Save a find_wiki() hit to games.json, with the preset's tiers when the wiki has one.
    GAMES changes in place: other modules hold the same dict."""
    preset = PRESETS.get(hit["key"])
    GAMES.setdefault(hit["key"], dict(preset) if preset and hit["wiki"] in preset["wikis"] else {
        "name": hit["name"], "wikis": [hit["wiki"]], "codex_prefix": "", "dialogue_category": "",
        "books_category": "", "speculation_sections": ["Trivia", "Speculation"]})
    _save_games()
    return hit["key"]


def remove_game(key):
    """Drop a game from the saved list. Its cached pages stay until they expire."""
    if GAMES.pop(key, None) is not None:
        _save_games()


MD_LINK = re.compile(r"\[([^\]]+)\]\((https://[^)\s]+)\)")


def _wiki_origin(url):
    """The wiki's https origin if it's a wiki we may fetch, else None. Report text is model output, so a link in it
    must never decide what we fetch."""
    u = urllib.parse.urlsplit(url)
    origin = f"https://{(u.hostname or '').lower()}"
    known = {w for g in (*GAMES.values(), *PRESETS.values()) for w in g["wikis"]}
    ok = u.scheme == "https" and not u.port and (origin.endswith(WIKI_HOSTS) or origin in known)
    return origin if ok else None


def sources_block(text, get=None):
    """A plain-text Sources section for a video description, built from a report's or brief's links: each wiki page
    once, then the wiki's license credit (read from the wiki's own siteinfo)."""
    pages = {}
    for title, url in MD_LINK.findall(text):
        origin = _wiki_origin(url)
        if origin:
            pages.setdefault(origin, {}).setdefault(url, title)
    out = []
    for origin, links in pages.items():
        host = origin.removeprefix("https://")
        try:
            q = api(origin, {"action": "query", "meta": "siteinfo", "siprop": "general|rightsinfo"}, get)["query"]
            name, rights = q["general"]["sitename"], q.get("rightsinfo") or {}
        except (WikiError, KeyError, TypeError):
            name, rights = host, {}
        out.append(f"Sources ({name}, {host}):")
        out += [f"- {title}: {url}" for url, title in links.items()]
        license_ = f", licensed {rights['text']} ({rights['url']})" if rights.get("text") and rights.get("url") else ""
        out += [f"Lore quotes from the {name}{license_}. Thanks to its contributors.", ""]
    return "\n".join(out).strip()

NEAR = 0.85
# every quote mark becomes ' (a report re-quoting "x" as 'x' is still the page's words); dashes become -
FOLD = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
                      "“": "'", "”": "'", "„": "'", "″": "'", '"': "'",
                      "—": "-", "–": "-", "‒": "-", "−": "-", " ": " "})
QUOTE_ENDS = "\"' \t\n"


def _fold(s):
    return s.lower().translate(FOLD)


def norm(s):
    """Text for comparing: markup cleaned, lowercased, one kind of quote and dash, single spaces.
    Quote marks at the ends go too: the script wraps a line in quotes the page doesn't have."""
    return " ".join(_fold(clean(s)).split()).strip(QUOTE_ENDS)


def _words(text):
    spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    return spans, [_fold(text[a:b]) for a, b in spans]


NEGATIONS = {"not", "no", "never", "nor", "none", "nothing", "nobody", "neither", "cannot"}


def _negation_differs(a, b):
    """True when only one side says "not"/"never"/"wasn't": a near match that means the opposite."""
    words = lambda s: set(re.findall(r"[\w']+", s))
    neg = lambda w: w in NEGATIONS or w.endswith("n't")
    return any(neg(w) for w in words(a) ^ words(b))


def verify(game, title, quote, get=None, fresh=False):
    """The guardrail. "exact": the normalized quote is on the page. "near": a window of the page's words
    scores >= NEAR (difflib), and match is the page's real wording. "none": neither."""
    p = page(game, title, fresh, get=get)
    q = norm(quote)
    best = {"result": "none", "score": 0.0, "match": "", "section": "", "tier": "", "url": p["url"],
            "negation_differs": False}
    if not q:
        return best
    n = len(q.split())
    for head, text in p["sections"]:
        spans, folded = _words(text)
        joined = " ".join(folded)
        found = re.search(r"(?<!\w)" + re.escape(q) + r"(?!\w)", joined)  # whole words: "trusts" isn't "distrusts"
        if found:
            at = found.start()
            starts, pos = [], 0
            for w in folded:
                starts.append(pos)
                pos += len(w) + 1
            first = bisect.bisect_right(starts, at) - 1
            last = bisect.bisect_right(starts, at + len(q) - 1) - 1
            return {**best, "result": "exact", "score": 1.0, "match": text[spans[first][0]:spans[last][1]],
                    "section": head, "tier": tier(game, p["title"], head, get)}
        for size in (n - 1, n, n + 1):
            for i in range(max(len(folded) - size + 1, 0) if size > 0 else 0):
                sm = difflib.SequenceMatcher(None, q, " ".join(folded[i:i + size]).strip(QUOTE_ENDS))
                if sm.real_quick_ratio() <= best["score"] or sm.quick_ratio() <= best["score"]:
                    continue
                r = sm.ratio()
                if r > best["score"]:
                    best.update(score=r, match=text[spans[i][0]:spans[i + size - 1][1]], section=head)
    if best["score"] >= NEAR:
        return {**best, "result": "near", "score": round(best["score"], 3),
                "negation_differs": _negation_differs(q, norm(best["match"])),
                "tier": tier(game, p["title"], best["section"], get)}
    return {**best, "score": round(best["score"], 3), "match": "", "section": ""}


YOUTUBE = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/)|youtu\.be/)([\w-]{11})")
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx(path):
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in p.iter(W_NS + "t")) for p in root.iter(W_NS + "p"))


def _pdf(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise MissingExtra("PDF support is off: pip install pypdf") from None
    return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)


def _youtube(video_id):
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        raise MissingExtra("YouTube support is off: pip install youtube-transcript-api") from None
    return "\n".join(s.text for s in YouTubeTranscriptApi().fetch(video_id))


def read_input(src):
    """A file (.md/.txt/.docx/.pdf) or YouTube link as text with numbered lines: "   1  line"."""
    yt = YOUTUBE.search(src)
    if yt:
        text = _youtube(yt.group(1))
    else:
        ext = Path(src).suffix.lower()
        if ext == ".docx":
            text = _docx(src)
        elif ext == ".pdf":
            text = _pdf(src)
        else:
            text = Path(src).read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError(f"nothing to check: {src} has no text")
    return "\n".join(f"{n:>4}  {line}" for n, line in enumerate(text.splitlines(), 1))


HEDGE = re.compile(r"it is believed|suggest|possibl|theor|speculat|may have|might", re.I)


def grep(game, p, words, get=None):
    """Sentences of a page that contain every word, each with its section, tier, hedged flag and the sentences
    just before and after it (the one before often holds the reaction or the condition that changes the meaning)."""
    want = [_fold(w) for w in words.split()]
    out = []
    for head, text in p["sections"]:
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
        for i, sent in enumerate(sents):
            if all(w in _fold(sent) for w in want):
                out.append({"section": head, "tier": tier(game, p["title"], head, get),
                            "hedged": bool(HEDGE.search(sent)), "text": sent,
                            "before": sents[i - 1] if i else "", "after": sents[i + 1] if i + 1 < len(sents) else ""})
    return out


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--fresh", action="store_true", default=argparse.SUPPRESS, help="ignore the 7-day cache")
    ap = argparse.ArgumentParser(prog="lorecheck", parents=[common], description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("games", parents=[common], help="list known games")
    sub.add_parser("find", parents=[common], help="find a game's wiki by name or Fandom/wiki.gg URL").add_argument("name")
    sub.add_parser("sources", parents=[common], help="a report's wiki links as a video-description Sources block"
                   ).add_argument("report")
    sub.add_parser("read", parents=[common], help="file or YouTube link as numbered text").add_argument("src")
    s = sub.add_parser("search", parents=[common], help="wiki search")
    s.add_argument("game"), s.add_argument("terms")
    s = sub.add_parser("page", parents=[common], help="a page's text, or only matching sentences")
    s.add_argument("game"), s.add_argument("title"), s.add_argument("--grep", metavar="WORDS")
    s = sub.add_parser("subpages", parents=[common], help="a page's subpages")
    s.add_argument("game"), s.add_argument("title")
    sub.add_parser("dialogue", parents=[common], help="the game's dialogue pages").add_argument("game")
    s = sub.add_parser("tier", parents=[common], help="source tier of a page section")
    s.add_argument("game"), s.add_argument("title"), s.add_argument("section")
    s = sub.add_parser("verify", parents=[common], help="exit 0 exact, 2 near, 1 none")
    s.add_argument("game"), s.add_argument("title"), s.add_argument("quote")
    a = ap.parse_args(argv)
    fresh = getattr(a, "fresh", False)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    def show(x):
        print(json.dumps(x, ensure_ascii=False, indent=1))
    try:
        if getattr(a, "game", None) is not None and not ensure_game(a.game):
            raise WikiError(f"unknown game {a.game!r}; known: {', '.join(GAMES)}")
        if a.cmd == "games":
            show({k: {"name": g["name"], "wikis": g["wikis"]} for k, g in GAMES.items()})
        elif a.cmd == "find":
            hits = find_wiki(a.name)
            if not hits:
                raise WikiError(f"no Fandom or wiki.gg wiki found for {a.name!r}; try the wiki's https URL, or add other MediaWiki sites to games.json by hand")
            show(hits)  # saving is the app's job: the headless run must not be able to change games.json
        elif a.cmd == "sources":
            print(sources_block(Path(a.report).read_text(encoding="utf-8")))
        elif a.cmd == "read":
            print(read_input(a.src))
        elif a.cmd == "search":
            show(search(a.game, a.terms))
        elif a.cmd == "page":
            p = page(a.game, a.title, fresh)
            show(grep(a.game, p, a.grep) if a.grep else p)
        elif a.cmd == "subpages":
            show(subpages(a.game, a.title))
        elif a.cmd == "dialogue":
            show(dialogue_pages(a.game))
        elif a.cmd == "tier":
            show(tier(a.game, a.title, a.section))
        elif a.cmd == "verify":
            r = verify(a.game, a.title, a.quote, fresh=fresh)
            show(r)
            return {"exact": 0, "near": 2}.get(r["result"], 1)
    except (WikiError, MissingExtra, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
