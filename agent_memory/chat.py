"""Channel-neutral, append-only Markdown segments."""
import re
from datetime import date, datetime, time

from .storage import lock

SEGMENT = re.compile(r"([A-Za-z0-9_]+)-(\d+)\.md")
STAMP = re.compile(r"^\[(\d\d:\d\d:\d\d)\] [A-Za-z0-9_]+ [^\n：]+：$", re.M)


def dates(cfg):
    if not cfg.logs.exists():
        return []
    return sorted(date.fromisoformat(p.name) for p in cfg.logs.iterdir()
                  if re.fullmatch(r"\d{4}-\d\d-\d\d", p.name) and p.is_dir())


def segments(cfg, day):
    for path in sorted((cfg.logs / str(day)).glob("*.md")):
        if (m := SEGMENT.fullmatch(path.name)):
            yield m[1], int(m[2]), path


def latest(cfg, channel, today):
    for day in reversed(dates(cfg)):
        if day <= today:
            entries = [(n, p) for c, n, p in segments(cfg, day) if c == channel]
            if entries:
                return max(entries)[1]
    return None


def append(cfg, channel, speaker, body, *, fresh=False, when=None):
    if not re.fullmatch("[A-Za-z0-9_]+", channel) or re.search(r"[\r\n：]", speaker):
        raise ValueError("invalid speaker or channel")
    if not body.strip() or not speaker.strip():
        raise ValueError("empty message")
    with lock(cfg.logs / ".lock"):
        now = (when or cfg.now()).astimezone(cfg.zone)
        day = now.date()
        folder = cfg.logs / str(day)
        folder.mkdir(exist_ok=True)
        prev = latest(cfg, channel, day)
        header, number = "", 1
        if prev and prev.parent == folder:
            number = int(SEGMENT.fullmatch(prev.name)[2]) + int(fresh)
        elif prev:
            header = cfg.text["continue"].format(previous=prev.relative_to(cfg.logs))
        if fresh:
            header = cfg.text["fresh"]
        path = folder / f"{channel}-{number}.md"
        with path.open("a", encoding="utf-8") as out:
            if header:
                out.write(header + "\n\n")
            out.write(f"[{now:%H:%M:%S}] {channel} {speaker}：\n{body.rstrip()}\n\n")
        return path


def capture(cfg, day):
    """Caller must hold the shared log lock for a consistent view."""
    return {p.name: p.read_bytes() for _, _, p in segments(cfg, day)}


def last_event(cfg, day):
    with lock(cfg.logs / ".lock", shared=True):
        stamps = [datetime.combine(day, time.fromisoformat(s), cfg.zone)
                  for raw in capture(cfg, day).values() for s in STAMP.findall(raw.decode())]
        return max(stamps, default=None)
