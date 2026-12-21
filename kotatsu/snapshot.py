"""All budgets count Unicode code points, including labels and the footer."""
from datetime import timedelta

from .digest import META
from .storage import atomic, lock, read, sha


def material(cfg, path):
    try:
        return cfg.mask(META.sub("", read(path)).strip())
    except (OSError, UnicodeError):
        return ""


def fit(body, size, cut):
    if len(body) <= size:
        return body
    if size <= len(cut):
        return cut[:size]
    space = size - len(cut)
    head = (space * 3 + 3) // 4
    return body[:head] + cut + body[len(body) - (space - head):]


def knowledge(cfg):
    return "\n".join(f"【knowledge/{name}.md】\n{body}\n"
                     for name in ("now", "todo", "index")
                     if (body := material(cfg, cfg.knowledge / f"{name}.md")))


def history(cfg, today):
    b = cfg.budget
    for offset in range(b["days"]):
        yield cfg.logs / str(today - timedelta(days=offset)) / "summary.md", b["day_weight"]
    for offset in range(1, b["weeks"] + 1):
        week = (today - timedelta(weeks=offset)).strftime("%G-W%V")
        yield cfg.logs / "weekly" / f"{week}.md", b["week_weight"]


def allocate(items, room, minimum):
    # Weighted water filling: spend short entries' unused quota on longer ones.
    weights = sum(w for _, _, w in items)
    sizes = [min(minimum, len(body)) for _, body, _ in items]
    room -= sum(sizes)
    for i in sorted(range(len(items)), key=lambda i: (len(items[i][1]) - sizes[i]) / items[i][2]):
        _, body, weight = items[i]
        extra = min(len(body) - sizes[i], room * weight // weights)
        sizes[i] += extra
        room -= extra
        weights -= weight
    return sizes


def snapshot(cfg, today=None):
    cut = cfg.text["cut"]
    footer = "【" + cfg.text["end"] + "·"
    room = cfg.budget["snapshot"] - len(footer) - len("0000000000】\n")
    prefix = material(cfg, cfg.rules) + "\n\n" + cfg.text["warning"] + "\n"
    if room < len(prefix) + len(cut) + 2:
        raise ValueError("snapshot too small for rules and warning")
    intro = knowledge(cfg)
    room -= len(prefix) + 1
    items = []
    minimum = len(cut) + 2
    for path, weight in history(cfg, today or cfg.now().date()):
        if entry := material(cfg, path):
            label = f"\n【chatlog/{path.relative_to(cfg.logs)}】\n"
            items.append((label, entry, weight))

    # Drop oldest, lowest-priority labels first. Reserve a visible omission notice.
    notice = ""
    required = sum(len(label) + 1 + min(len(entry), minimum) for label, entry, _ in items)
    while items and len(intro) + required + len(notice) > room:
        label, entry, _ = items.pop()
        required -= len(label) + 1 + min(len(entry), minimum)
        notice = cut + "\n"
    if len(intro) > room:
        notice = ""  # The introduction itself will carry the truncation marker.
    intro = fit(intro, room - len(notice), cut)
    body = prefix + intro + "\n"
    room -= len(intro) + len(notice)
    room -= sum(len(label) + 1 for label, _, _ in items)
    for (label, entry, _), size in zip(items, allocate(items, room, minimum)):
        body += label + fit(entry, size, cut) + "\n"
    body += notice
    return body + footer + sha(body.encode())[:10] + "】\n"


def compose(cfg, agent):
    parts = [read(path).strip() for path in (cfg.rules, cfg.path(agent["persona"]), cfg.common)]
    if not all(parts):
        raise ValueError("empty rules, persona or common")
    base = cfg.mask("\n\n".join(parts)) + "\n"
    if agent["harness"] != "agy":
        return base
    tail = "\n" + cfg.text["fallback"].format(recent=cfg.output / "recent.md") + "\n"
    size = cfg.budget["agy_static"] - len(base) - len(tail)
    if size < 0:
        raise ValueError("agy static budget too small")
    return base + fit(knowledge(cfg), size, cfg.text["cut"]) + tail


def build(cfg):
    with lock(cfg.state / "build.lock"):
        files = {cfg.output / "recent.md": snapshot(cfg)}
        for key, agent in cfg.agents.items():
            files[cfg.output / key / "prompt.md"] = compose(cfg, agent)
        for path, text in files.items():
            atomic(path, text, path.with_suffix(".md.prev"))
