"""Model-independent incremental checkpoints and immutable weekly archives."""
import json
import re
import sys
from datetime import timedelta

from . import chat
from .storage import atomic, lock, read, sha

DAY = timedelta(days=1)
META = re.compile(r"^<!-- (?:agent-memory|cc-digest) (.+) -->$", re.M)


def marks(data):
    return {name: [len(raw), sha(raw)] for name, raw in data.items()}


def previous(cfg, day):
    text = read(cfg.logs / str(day) / "summary.md")
    if not (m := META.search(text)):
        return {}, text
    return json.loads(m[1]), text[m.end():].strip()


def delta(data, seen):
    rebuild = not seen or any(
        k not in data or n < 0 or n > len(data[k]) or sha(data[k][:n]) != checksum
        for k, (n, checksum) in seen.items()
    )
    return rebuild, {k: b[0 if rebuild else seen.get(k, [0])[0]:].decode()
                     for k, b in data.items()}


def summarize(cfg, generate, mode, label, material, sources):
    limit = cfg.budget["response"]
    instructions = cfg.text["digest"].format(
        language=cfg.language, headings=" / ".join("## " + h for h in cfg.headings),
        task=cfg.text[mode].format(date=label), limit=limit,
    )
    reply = generate(instructions + cfg.mask(material)).strip()
    reply = re.sub(r"^\x60{3}(?:markdown|md)?\s*|\s*\x60{3}$", "", reply).strip()
    if not reply or len(reply) > limit or re.search(r"<!--\s*(agent-memory|cc-digest)", reply):
        raise ValueError("invalid digest")
    reply = re.sub(r"(\d+(?:\.\d+)?)\s*万\s*(?=tokens?\b)",
                   lambda m: f"{float(m[1]) * 10:g}k ", reply, flags=re.I)
    reply = cfg.mask(reply)
    parts = re.split(r"^## ([^\n]+?)[ \t]*$", reply, flags=re.M)
    if parts[1::2] != cfg.headings or not all(p.strip() for p in parts[2::2]):
        raise ValueError("digest headings")
    if not any(re.search(r"(?<![a-zA-Z0-9_-])" + re.escape(name) + r"(?![a-zA-Z0-9_])", reply)
               for name in sources):
        raise ValueError("missing citation")
    if mode != "week" and not re.search(r"(?<!\d)(?:[01]\d|2[0-3]):[0-5]\d(?!\d)", reply):
        raise ValueError("missing time")
    return reply


def dayjob(cfg, generate, day, *, final=False):
    path = cfg.logs / str(day) / "summary.md"
    with lock(cfg.state / f"{day}.lock", wait=False):
        with lock(cfg.logs / ".lock", shared=True):
            data = chat.capture(cfg, day)
        if not data:
            return False
        state, old = previous(cfg, day)
        current, seen = marks(data), state.get("files", {})
        if current == seen and old and (state.get("final") or not final):
            return False
        rebuild, changes = delta(data, seen if old else {})
        if rebuild:
            old = ""
        raw = "\n".join(f"【{day}/{k}】\n{v}" for k, v in changes.items() if v.strip())
        if not raw and not final:
            return False
        body = summarize(cfg, generate, "final" if final else "increment", day,
                         old + "\n" + raw if final else raw,
                         data if final else [k for k, v in changes.items() if v.strip()])
        if old and not final:
            body = old + "\n\n---\n\n" + body
        meta = json.dumps(dict(files=current, final=final), separators=(",", ":"))
        text = f"# {day}\n<!-- agent-memory {meta} -->\n\n{body}\n"
        with lock(cfg.logs / ".lock"):
            if final and marks(chat.capture(cfg, day)) != current:
                return False
            atomic(path, text, cfg.state / f"{day}-summary.md.prev")
        return True


def week_parts(cfg, monday):
    parts = {}
    for n in range(7):
        day = monday + n * DAY
        data = chat.capture(cfg, day)
        if not data:
            continue
        state, body = previous(cfg, day)
        if not body or not state.get("final") or state.get("files") != marks(data):
            return {}
        parts[f"{day}/summary.md"] = body
    return parts


def weekjob(cfg, generate, monday, today=None):
    if monday.weekday() or monday + 7 * DAY > (today or cfg.now().date()):
        raise ValueError("week must be complete and start on Monday")
    name = monday.strftime("%G-W%V")
    path = cfg.logs / "weekly" / f"{name}.md"
    with lock(cfg.state / f"{name}.lock", wait=False):
        if path.exists():
            return False
        with lock(cfg.logs / ".lock", shared=True):
            parts = week_parts(cfg, monday)
        if not parts:
            return False
        body = summarize(cfg, generate, "week", name,
                         "\n".join(f"【{k}】\n{v}" for k, v in parts.items()), parts)
        with lock(cfg.logs / ".lock"):
            if path.exists() or week_parts(cfg, monday) != parts:
                return False
            atomic(path, f"# {name} ({monday} – {monday + 6 * DAY})\n\n{body}\n")
        return True


def tick(cfg, generate, *, force=False, now=None):
    now = now or cfg.now()
    today = now.date()
    cutoff = today if now.hour >= cfg.budget["final_hour"] else today - DAY
    days = [d for d in chat.dates(cfg) if cfg.start <= d <= today]
    latest = max((t for d in days if d >= today - DAY and (t := chat.last_event(cfg, d))),
                 default=None)
    idle = latest is None or now.timestamp() - latest.timestamp() >= cfg.budget["idle_minutes"] * 60
    errors = []

    def run(job, label, **kwargs):
        try:
            job(cfg, generate, label, **kwargs)
        except BlockingIOError:
            pass  # Another worker already covers this date.
        except Exception as exc:
            errors.append(label)
            print(label, type(exc).__name__, file=sys.stderr)

    for d in reversed(days):
        if d < cutoff or idle or force:
            run(dayjob, d, final=d < cutoff)
    for mon in sorted({d - d.weekday() * DAY for d in days}):
        if mon + 7 * DAY <= cutoff:
            run(weekjob, mon, today=today)
    return not errors
