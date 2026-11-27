"""Lore Checker desktop app: a 127.0.0.1 page that runs the lore-check skill through headless Claude (claude -p).

Run: pythonw app\\lorecheck_app.py (the desktop shortcut from make-shortcut.ps1 does this).
"""
import datetime as dt
import html
import json
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / ".claude" / "skills" / "lore-check"))
import lorecheck  # noqa: E402
from lorecheck import GAMES  # noqa: E402

import picker  # noqa: E402

HOST, PORT = "127.0.0.1", 4190  # Tee Watch has 4180
TOKEN = secrets.token_urlsafe(16)  # per launch: a web page in another tab can't know it, so it can't POST /check
REPORTS = REPO / "reports"
USAGE = picker.USAGE  # my_config.json can point it at job-finder's file, so both share one budget
JOBS = {}
TIMEOUT = 1800


def claude_exe():
    return shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude.exe")


LORECHECK = "py .claude/skills/lore-check/lorecheck.py"


def build_command(input_path, game, model, topic=None):
    """The headless run may only run lorecheck.py, read inside the repo and write in reports/. No acceptEdits:
    that would auto-approve edits anywhere in the repo, the guardrail's own code included. Script and wiki text
    are untrusted input, so the permissions are what keep a prompt injection from doing harm."""
    task = (f"Use the lore-check skill in research mode: write a lore brief for game {game} on this topic: {topic}. "
            "Write it in reports/. " if topic else
            f"Use the lore-check skill on {input_path} for game {game}. Write the report next to it. ")
    prompt = task + f"Run the tool exactly as `{LORECHECK} <command> ...` from the current directory: no cd, no variables."
    # --setting-sources project: the repo's skill loads, the user's own hooks and plugins stay out of the run
    return [claude_exe(), "-p", prompt, "--model", model,
            "--allowedTools", f"Bash({LORECHECK} *)", "Read(./**)", "Edit(./reports/**)",
            "--permission-mode", "default", "--setting-sources", "project", "--strict-mcp-config",
            "--no-session-persistence", "--output-format", "stream-json", "--verbose"]


def save_usage(stdout):
    """Keep the latest rate_limit_event numbers, the same file format as job-finder's letters.py.
    shortcut: rate_limit_event isn't in the docs (seen in Claude Code 2.1.319); if it vanishes, Auto has no numbers."""
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        windows = ev.get("rate_limit_info", {}).get("unifiedWindows") if ev.get("type") == "rate_limit_event" else None
        if windows:
            USAGE.write_text(json.dumps({**windows, "saved_at": time.time()}), encoding="utf-8")


def last_result(stdout):
    for line in reversed(stdout.splitlines()):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "result":
            return str(ev.get("result") or ev.get("subtype") or "")
    return ""


def new_report(folder, since, pattern="lore-check-*.md"):
    found = [p for p in Path(folder).glob(pattern) if p.stat().st_mtime >= since]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


# ---- progress -------------------------------------------------------------------------------------------------

STAGES = [("read", "Reading the script"), ("check", "Checking claims"), ("write", "Writing the report")]
BRIEF_STAGES = [("read", "Getting started"), ("check", "Collecting facts"), ("write", "Writing the brief")]


def describe(line):
    """One stream-json line -> [(stage, text)] for the tools Claude called in it."""
    try:
        ev = json.loads(line)
    except ValueError:
        return []
    if ev.get("type") != "assistant":
        return []
    out = []
    for part in (ev.get("message") or {}).get("content") or []:
        if part.get("type") != "tool_use":
            continue
        name, args = part.get("name"), part.get("input") or {}
        if name == "Skill":
            out.append(("read", "Loading the lore-check skill"))
        elif name == "Read":
            out.append(("read", f"Reading {Path(str(args.get('file_path', ''))).name}"))
        elif name in ("Edit", "Write"):
            out.append(("write", "Writing the report"))
        elif name == "Bash":
            try:
                words = shlex.split(str(args.get("command", "")))
            except ValueError:
                words = []
            cmd, rest = (words[2], words[3:]) if len(words) > 2 and words[1].endswith("lorecheck.py") else ("", [])
            what = rest[1] if len(rest) > 1 else ""
            out.append({"read": ("read", "Reading the script"),
                        "search": ("check", f"Searching the wiki: {what}"),
                        "page": ("check", f"Reading wiki page: {what}"),
                        "verify": ("check", f"Verifying a quote on {what}"),
                        "dialogue": ("check", "Listing the dialogue pages"),
                        "subpages": ("check", f"Listing subpages of {what}")}.get(cmd, ("check", f"Running {cmd or words[0] if words else 'a command'}")))
    return out


def note(job, stage, text):
    """Record one step on a job: what the page shows while it runs."""
    job["stage"] = stage
    job["steps"] = (job["steps"] + [text])[-6:]
    if stage == "check" and text.startswith(("Searching", "Reading wiki", "Verifying", "Listing")):
        job["lookups"] += 1
    m = re.match(r"Claim (\d+)/(\d+)", text)
    if m:
        job["progress"] = (int(m.group(1)), int(m.group(2)))


def gemini_say(job):
    def say(msg):
        stage = "write" if msg.startswith("Writing") else "read" if msg.startswith("Reading") else "check"
        note(job, stage, msg)
    return say


# ---- running a check ------------------------------------------------------------------------------------------

def stream_run(cmd, on_line, timeout=TIMEOUT):
    """Run claude and hand each output line to on_line as it arrives. stderr is merged into stdout so a full pipe
    can't hang the run; non-JSON lines are the error text."""
    p = subprocess.Popen(cmd, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    out, err = [], []
    try:
        for line in p.stdout:
            (out if line.lstrip().startswith("{") else err).append(line)
            on_line(line)
        p.wait()
    finally:
        timer.cancel()
    return SimpleNamespace(returncode=p.returncode, stdout="".join(out), stderr="".join(err))


def run_claude(input_path, game, model, run=None, on_line=lambda line: None, topic=None):
    """One skill run: a script check, or a research brief when `topic` is set. Returns the report's text, or raises
    RuntimeError with the reason. `run` is for tests: a subprocess.run-style callable whose output is replayed
    through on_line afterwards."""
    since = time.time() - 1
    cmd = build_command(input_path, game, model, topic)
    started = time.monotonic()
    try:
        if run is None:
            r = stream_run(cmd, on_line)
        else:
            r = run(cmd, cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in (r.stdout or "").splitlines():
                on_line(line)
    except FileNotFoundError as e:
        raise RuntimeError(f"Couldn't start claude ({e}). Is Claude Code installed and on PATH?") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("claude ran for 30 minutes without finishing.") from None
    save_usage(r.stdout or "")
    report = new_report(REPORTS, since, "lore-brief-*.md") if topic else new_report(Path(input_path).parent, since)
    if r.returncode != 0 or not report:
        if run is None and time.monotonic() - started >= TIMEOUT:
            raise RuntimeError("claude ran for 30 minutes without finishing.")
        why = (r.stderr or "").strip() or last_result(r.stdout or "") or f"exit code {r.returncode}"
        raise RuntimeError(f"claude {model} wrote no report: {why[:500]}")
    return report.read_text(encoding="utf-8")


ENGINES = ["auto", "opus", "sonnet", "haiku", "gemini"]


def default_gemini(input_path, game, say=lambda m: None):
    import gemini_engine  # imported here so the Claude path never needs it
    return gemini_engine.gemini_check(str(input_path), game, say=say).read_text(encoding="utf-8")


DEFAULT_GEMINI = default_gemini


def start_job(input_path, game, engine="auto", run=None, gemini=None, topic=None):
    """Run a check, or a research brief when `topic` is set, in the background. Auto picks the model from the usage
    numbers; a failed Claude check falls back to Gemini, and the job's engine line says which ran and why. Briefs
    are Claude only: the Gemini engine has no research mode."""
    gemini = gemini or DEFAULT_GEMINI
    job_id = uuid.uuid4().hex[:8]
    job = JOBS[job_id] = {"state": "running", "report": None, "error": None, "engine": engine,
                          "input": f"Brief: {topic}" if topic else Path(input_path).name, "topic": topic,
                          "game": GAMES.get(game, {}).get("name", game), "stage": "read", "steps": [],
                          "lookups": 0, "progress": None, "started": time.time(), "finished": None}

    def done(report):
        try:  # the description block is a nicety: a wiki hiccup must not cost the report
            job["sources"] = lorecheck.sources_block(report)
        except Exception:
            job["sources"] = ""
        job.update(state="done", report=report)

    def on_line(line):
        for stage, text in describe(line):
            note(job, stage, text)

    def work():
        try:
            if engine == "auto":
                model, why = picker.pick_model(picker.read_usage(USAGE))
                why = f"auto: {why}"
            else:
                model, why = engine, "picked"
            if model == "gemini" and topic:
                raise RuntimeError(f"Research briefs need Claude, and the engine came out as Gemini ({why}). "
                                   "Pick Opus, Sonnet or Haiku and try again.")
            if model == "gemini":
                job["engine"] = f"gemini ({why})"
                return done(gemini(input_path, game, say=gemini_say(job)))
            job["engine"] = f"claude {model} ({why})"
            try:
                return done(run_claude(input_path, game, model, run, on_line, topic))
            except Exception as e:
                if topic:
                    raise
                claude_error = str(e) or type(e).__name__
            job["engine"] = f"gemini (fallback: {claude_error[:200]})"
            job.update(lookups=0, steps=[], stage="read")
            try:
                done(gemini(input_path, game, say=gemini_say(job)))
            except Exception as e:
                raise RuntimeError(f"{e}\n\nGemini ran because Claude failed first: {claude_error}") from None
        except Exception as e:  # anything at all: the page must show it, never hang on "checking"
            job.update(state="error", error=str(e) or type(e).__name__)
        finally:
            job["finished"] = time.time()
    threading.Thread(target=work, daemon=True).start()
    return job_id


# ---- report rendering -----------------------------------------------------------------------------------------

LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
VERDICTS = [("contradicted", "bad"), ("context different", "warn"), ("couldn't verify", "warn"),
            ("couldn’t verify", "warn"), ("confirmed", "ok")]


def inline(text):
    """Escaped markdown inline: links, bold, code. Escaping comes first, so wiki or script text can't add tags."""
    s = html.escape(text)
    s = LINK.sub(lambda m: f'<a href="{m.group(2)}" target="_blank" rel="noopener">{m.group(1)}</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"<em>\1</em>", s)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", s)


def cell(text):
    low = text.lower().replace("*", "")
    for word, kind in VERDICTS:
        if low.strip().startswith(word):
            return f'<span class="badge {kind}">{inline(text.replace("**", ""))}</span>'
    return inline(text)


def render_report(text):
    """The skill's markdown report as HTML: headings, paragraphs, bullet lists and tables."""
    out, rows, items, para = [], [], [], []

    def flush():
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
            items.clear()
        if rows:
            head, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            out.append('<div class="table"><table><thead><tr>' + "".join(f"<th>{inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r)
                                                          + "</tr>" for r in body) + "</tbody></table></div>")
            rows.clear()
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"(#{1,4})\s+(.*)", s)
        if s.startswith("|") and s.endswith("|") and len(s) > 1:
            if para or items:
                flush()
            rows.append([c.strip() for c in s[1:-1].split("|")])
            continue
        if rows:
            flush()
        if m:
            flush()
            level = min(len(m.group(1)) + 1, 4)
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
        elif re.match(r"[-*]\s+", s):
            if para:
                flush()
            items.append(re.sub(r"^[-*]\s+", "", s))
        elif not s:
            flush()
        else:
            if items:
                flush()
            para.append(s)
    flush()
    return "\n".join(out)


# ---- pages ----------------------------------------------------------------------------------------------------

STYLE = """
:root{--bg:#0f1115;--card:#171a21;--line:#262b35;--text:#e6e8ec;--muted:#9aa3b2;--accent:#f5a524;--accent-ink:#1a1204;
--ok:#3ccf91;--warn:#f5a524;--bad:#ff6b6b;--field:#0f1218;--radius:14px}
@media (prefers-color-scheme: light){:root{--bg:#f6f7f9;--card:#fff;--line:#e4e7ec;--text:#15181e;--muted:#5d6675;
--field:#fff;--accent:#d98a00;--accent-ink:#fff}}
*{box-sizing:border-box}html{color-scheme:dark light}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 "Segoe UI Variable","Segoe UI",system-ui,sans-serif}
main{max-width:64rem;margin:0 auto;padding:2rem 1rem 4rem}
header{display:flex;align-items:center;gap:.75rem;margin-bottom:1.5rem}
.logo{width:36px;height:36px;border-radius:10px;background:var(--accent);color:var(--accent-ink);display:grid;
place-items:center;font-weight:800;font-size:18px}
header h1{font-size:1.35rem;margin:0}header p{margin:0;color:var(--muted);font-size:.9rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:1.25rem 1.4rem;margin-bottom:1rem}
.card h2{font-size:1rem;margin:0 0 .9rem;display:flex;align-items:center;gap:.55rem}
.num{width:22px;height:22px;border-radius:50%;background:var(--line);display:grid;place-items:center;font-size:.75rem}
.row{display:flex;gap:.6rem;flex-wrap:wrap}
input[type=search],textarea{width:100%;background:var(--field);color:var(--text);border:1px solid var(--line);
border-radius:10px;padding:.65rem .8rem;font:inherit}
input[type=search]{flex:1;min-width:14rem}
textarea{min-height:15rem;font:13.5px/1.5 Consolas,"Cascadia Mono",monospace;resize:vertical}
input:focus,textarea:focus{outline:2px solid var(--accent);outline-offset:-1px;border-color:transparent}
button,.btn{background:var(--accent);color:var(--accent-ink);border:0;border-radius:10px;padding:.65rem 1.2rem;
font:inherit;font-weight:600;line-height:1;cursor:pointer;text-decoration:none;display:inline-block}
button.ghost{background:transparent;color:var(--text);border:1px solid var(--line)}
button:hover,.btn:hover{filter:brightness(1.08)}
.choices{display:grid;grid-template-columns:repeat(auto-fill,minmax(14rem,1fr));gap:.6rem;margin-top:.9rem}
.choice{position:relative}.choice input{position:absolute;opacity:0}
.choice label{display:block;border:1px solid var(--line);border-radius:12px;padding:.7rem .9rem;cursor:pointer;height:100%}
.choice label b{display:block;padding-right:3.2rem}
.mini{position:absolute;top:.5rem;right:.5rem;padding:.3rem .6rem;font-size:.8rem;background:transparent;
color:var(--muted);border:1px solid var(--line);border-radius:8px}
.mini:hover{color:var(--text);border-color:var(--accent)}.choice label span{color:var(--muted);font-size:.82rem}
.choice input:checked+label{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.choice input:focus-visible+label{outline:2px solid var(--accent)}
.pills{display:flex;flex-wrap:wrap;gap:.4rem}.pills .choice label{padding:.4rem .9rem;border-radius:999px}
.hint{color:var(--muted);font-size:.85rem;margin:.5rem 0 0}
.drop{display:flex;align-items:center;gap:.8rem;margin-top:.7rem;color:var(--muted);font-size:.9rem}
.actions{display:flex;justify-content:flex-end;margin-top:.5rem}
.stages{display:flex;gap:.5rem;margin:.2rem 0 1.1rem;flex-wrap:wrap}
.stage{flex:1;min-width:9rem;border:1px solid var(--line);border-radius:10px;padding:.55rem .75rem;color:var(--muted);font-size:.88rem}
.stage.now{border-color:var(--accent);color:var(--text)}.stage.done{color:var(--ok)}
.stage.done::before{content:"\\2713  "}.stage.now::before{content:"\\25CF  ";color:var(--accent)}
.bar{height:8px;border-radius:99px;background:var(--line);overflow:hidden}
.bar i{display:block;height:100%;background:var(--accent);border-radius:99px;transition:width .4s}
.bar.busy i{width:35%;animation:slide 1.4s ease-in-out infinite}
@keyframes slide{0%{margin-left:-35%}100%{margin-left:100%}}
@media (prefers-reduced-motion: reduce){.bar.busy i{animation:none;width:100%;opacity:.5}}
.meta{display:flex;gap:1.2rem;flex-wrap:wrap;color:var(--muted);font-size:.85rem;margin:.7rem 0}
.log{list-style:none;padding:0;margin:.4rem 0 0;font:13px/1.6 Consolas,monospace;color:var(--muted)}
.log li:last-child{color:var(--text)}
.report h2{font-size:1.2rem;margin:1.6rem 0 .6rem}.report h2:first-child{margin-top:0}
.report h3{font-size:1.05rem;margin:1.4rem 0 .5rem}
.table{overflow-x:auto;border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{text-align:left;vertical-align:top;padding:.55rem .7rem;border-bottom:1px solid var(--line)}
th{background:var(--field);font-weight:600;white-space:nowrap}tr:last-child td{border-bottom:0}
a{color:var(--accent)}code{background:var(--field);border:1px solid var(--line);border-radius:5px;padding:0 .3rem;font-size:.9em}
.badge{display:inline-block;border-radius:999px;padding:.1rem .55rem;font-size:.8rem;font-weight:600;white-space:nowrap}
.badge.ok{background:color-mix(in srgb,var(--ok) 18%,transparent);color:var(--ok)}
.badge.warn{background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}
.badge.bad{background:color-mix(in srgb,var(--bad) 18%,transparent);color:var(--bad)}
pre.error{white-space:pre-wrap;background:var(--field);border:1px solid var(--bad);border-radius:10px;padding:1rem}
.muted{color:var(--muted)}
"""


def page_html(title, body, refresh=False, subtitle="Fact-check lore scripts against the game's wiki"):
    meta = '<meta http-equiv="refresh" content="2">' if refresh else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,">{meta}'
            f"<title>{html.escape(title)}</title><style>{STYLE}</style></head><body><main>"
            f'<header><div class="logo" aria-hidden="true">L</div><div><h1>{html.escape(title)}</h1>'
            f"<p>{html.escape(subtitle)}</p></div></header>{body}</main></body></html>")


def game_choices(query):
    """Radio cards: the saved games, plus wikis found for the search. Returns (html, message)."""
    hits, msg = [], ""
    if query:
        try:
            hits = lorecheck.find_wiki(query)
        except Exception as e:  # a search must never break the page
            msg = f"Search failed: {e}"
        else:
            if not hits:
                msg = (f"No Fandom or wiki.gg wiki found for “{query}”. Try another spelling, "
                       "or paste the wiki's address (https://something.fandom.com).")
    found = [h for h in hits if h["key"] not in GAMES]
    picked = (hits[0]["key"] if hits and hits[0]["key"] in GAMES else hits[0]["wiki"]) if hits else next(iter(GAMES), "")
    cards = []
    for key, g in GAMES.items():
        host = urllib.parse.urlsplit(g["wikis"][0]).hostname
        cards.append((key, g["name"], f"{host} · saved", "/delete", "×", f"Remove {g['name']} from the list"))
    for h in found:
        size = f"{h['articles']:,} articles · " if h.get("articles") else ""
        cards.append((h["wiki"], h["name"], f"{size}{urllib.parse.urlsplit(h['wiki']).hostname}", "/save", "Save",
                      f"Save {h['name']} to the list"))
    # the card buttons belong to the "manage" form, so pressing Enter in the check form can never trigger one
    out = "".join(
        f'<div class="choice"><input type="radio" name="game" id="g{i}" value="{html.escape(v)}"'
        f'{" checked" if v == picked else ""}><label for="g{i}"><b>{html.escape(n)}</b>'
        f'<span>{html.escape(d)}</span></label><button class="mini" form="manage" formaction="{act}" name="target" '
        f'value="{html.escape(v)}" title="{html.escape(tip)}" aria-label="{html.escape(tip)}">{btn}</button></div>'
        for i, (v, n, d, act, btn, tip) in enumerate(cards))
    if not cards:
        msg = msg or "No saved games yet. Search for one above."
    return out, msg


def form_html(query=""):
    cards, msg = game_choices(query.strip())
    engines = "".join(
        f'<div class="choice"><input type="radio" name="engine" id="e{e}" value="{e}"{" checked" if e == "auto" else ""}>'
        f'<label for="e{e}">{e.capitalize()}</label></div>' for e in ENGINES)
    note_html = f'<p class="hint">{html.escape(msg)}</p>' if msg else ""
    return page_html("Lore Checker", f"""
<form id="find" method="get" action="/"></form>
<form id="manage" method="post" action="/save" enctype="multipart/form-data">
<input type="hidden" name="token" value="{TOKEN}"></form>
<form method="post" action="/check" enctype="multipart/form-data">
<input type="hidden" name="token" value="{TOKEN}">
<section class="card"><h2><span class="num">1</span>Pick the game</h2>
<div class="row"><input type="search" name="q" form="find" value="{html.escape(query)}"
 placeholder="Search any game: Elden Ring, Hollow Knight, The Witcher…" aria-label="Search for a game">
<button type="submit" form="find" class="ghost">Find wiki</button></div>{note_html}
<div class="choices">{cards}</div></section>
<section class="card"><h2><span class="num">2</span>Check a script, or research a topic</h2>
<textarea name="text" aria-label="Script text" placeholder="Paste the script here…"></textarea>
<div class="drop"><span>or upload a file</span><input type="file" name="file" accept=".md,.txt,.docx,.pdf"
 aria-label="Script file"></div>
<p class="hint" style="margin-top:1.1rem">Writing a new script? Leave the box empty and ask for a research brief:
the wiki's facts on one topic, each with a verified quote.</p>
<input type="search" name="topic" maxlength="200" aria-label="Research topic" style="margin-top:.5rem"
 placeholder="Topic for a research brief, e.g. the fall of Thessia"></section>
<section class="card"><h2><span class="num">3</span>Engine</h2>
<div class="pills">{engines}</div>
<p class="hint">Auto picks Opus, Haiku or Gemini from your weekly Claude usage. If Claude fails, Gemini takes over.
Research briefs need Claude.</p>
</section>
<div class="actions"><button type="submit">Go</button></div></form>""")


def sources_html(job):
    """The Sources block for the video description, ready to copy."""
    text = job.get("sources") or ""
    if not text:
        return ""
    rows = min(text.count("\n") + 2, 16)
    return ('<section class="card"><h2>Video description: sources</h2>'
            f'<textarea id="sources" readonly rows="{rows}" style="min-height:0">{html.escape(text)}</textarea>'
            '<div class="actions"><button type="button" class="ghost" onclick="navigator.clipboard.writeText('
            "document.getElementById('sources').value);this.textContent='Copied'\">Copy</button></div></section>")


def elapsed(job):
    secs = int((job["finished"] or time.time()) - job["started"])
    return f"{secs // 60}:{secs % 60:02d}"


def progress_html(job):
    labels = BRIEF_STAGES if job.get("topic") else STAGES
    order = [s for s, _ in labels]
    now = order.index(job["stage"]) if job["stage"] in order else 0
    stages = "".join(f'<div class="stage {"done" if i < now else "now" if i == now else ""}">{label}</div>'
                     for i, (_, label) in enumerate(labels))
    if job["progress"]:
        n, total = job["progress"]
        bar = f'<div class="bar"><i style="width:{round(100 * n / max(total, 1))}%"></i></div>'
        count = f"<span>Claim {n} of {total}</span>"
    else:
        bar, count = '<div class="bar busy"><i></i></div>', f"<span>{job['lookups']} wiki lookups</span>"
    log = "".join(f"<li>{html.escape(s)}</li>" for s in job["steps"]) or "<li>Starting…</li>"
    return (f'<section class="card"><div class="stages">{stages}</div>{bar}<div class="meta">{count}'
            f"<span>{elapsed(job)} elapsed</span><span>{html.escape(job['engine'])}</span></div>"
            f'<ul class="log" aria-live="polite">{log}</ul></section>'
            '<p class="hint">A check takes from about a minute to several, depending on script length. This page updates by itself.</p>')


class Handler(BaseHTTPRequestHandler):
    def send(self, code, text, ctype="text/html; charset=utf-8", headers=()):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def local_host(self):
        return self.headers.get("Host") in (f"{HOST}:{PORT}", f"localhost:{PORT}", f"{HOST}:{self.server.server_port}")

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/":
            if not self.local_host():
                return self.send(403, "wrong host", "text/plain")  # a rebinding page can't trigger wiki searches
            return self.send(200, form_html(urllib.parse.parse_qs(url.query).get("q", [""])[0][:200]))
        m = re.fullmatch(r"/job/(\w+)", url.path)
        job = JOBS.get(m.group(1)) if m else None
        if not job:
            return self.send(404, page_html("Not found", '<p><a href="/">Back</a></p>'))
        sub, brief = f"{job['game']} · {job['input']}", bool(job.get("topic"))
        if job["state"] == "running":
            return self.send(200, page_html("Researching…" if brief else "Checking the lore…", progress_html(job),
                                            refresh=True, subtitle=sub))
        if job["state"] == "error":
            return self.send(200, page_html("The run failed", f'<section class="card"><p class="muted">'
                                            f"{html.escape(job['engine'])}</p><pre class=\"error\">"
                                            f"{html.escape(job['error'])}</pre></section>"
                                            '<a class="btn" href="/">Try again</a>', subtitle=sub))
        return self.send(200, page_html("Lore brief" if brief else "Lore check report",
                                        f'<p class="muted">{html.escape(job["engine"])} · '
                                        f'took {elapsed(job)}</p><section class="card report">'
                                        f"{render_report(job['report'])}</section>{sources_html(job)}"
                                        '<a class="btn" href="/">Check another</a>', subtitle=sub))

    def do_POST(self):
        if self.path not in ("/check", "/save", "/delete"):
            return self.send(404, "not found", "text/plain")
        if not self.local_host():
            return self.send(403, "wrong host", "text/plain")  # blocks DNS-rebinding pages
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        fields, upload = parse_form(self.headers.get("Content-Type", ""), body)
        if not secrets.compare_digest(fields.get("token", ""), TOKEN):
            return self.send(403, "Reload the Lore Checker page and try again.", "text/plain")
        target = fields.get("target", "")
        if self.path == "/delete":
            lorecheck.remove_game(target)
            return self.send(303, "", headers=[("Location", "/")])
        if self.path == "/save":
            hits = lorecheck.find_wiki(target) if target.startswith("https://") else []
            if not hits:
                return self.send(400, page_html("Couldn't save that wiki", '<p><a href="/">Back</a></p>'))
            lorecheck.add_game(hits[0])
            return self.send(303, "", headers=[("Location", "/")])
        game = fields.get("game", "")
        if game not in GAMES and game.startswith("https://"):
            hits = lorecheck.find_wiki(game)  # checks the host again and asks the wiki for its name
            game = lorecheck.add_game(hits[0]) if hits else ""
        if game not in GAMES:
            return self.send(400, page_html("Unknown game", '<p><a href="/">Back</a></p>'))
        REPORTS.mkdir(exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
        engine = fields.get("engine", "auto")
        engine = engine if engine in ENGINES else "auto"
        topic = " ".join(fields.get("topic", "").split())[:200]  # one line: it goes into the prompt
        if topic and not upload and not fields.get("text", "").strip():
            job_id = start_job(None, game, engine, topic=topic)
            return self.send(303, "", headers=[("Location", f"/job/{job_id}")])
        if upload:
            dest = REPORTS / f"{stamp}-{safe_name(upload[0])}"
            dest.write_bytes(upload[1])
        elif fields.get("text", "").strip():
            dest = REPORTS / f"{stamp}.md"
            dest.write_text(fields["text"].replace("\r\n", "\n"), encoding="utf-8")  # browsers send CRLF
        else:
            return self.send(400, page_html("Nothing to check", '<p>Paste text, choose a file, or type a research '
                                            'topic. <a href="/">Back</a></p>'))
        job_id = start_job(dest, game, engine)
        self.send(303, "", headers=[("Location", f"/job/{job_id}")])

    def log_message(self, *args):
        pass  # pythonw has no console


def safe_name(name):
    return re.sub(r"[^\w\-. ]", "_", Path(name).name).strip(" .") or "input.md"


def parse_form(ctype, body):
    msg = BytesParser(policy=email_policy).parsebytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
    fields, upload = {}, None
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        data = part.get_payload(decode=True) or b""
        if part.get_filename():
            if data:
                upload = (part.get_filename(), data)
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, upload


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    webbrowser.open(f"http://{HOST}:{PORT}/")
    server.serve_forever()


if __name__ == "__main__":
    main()
