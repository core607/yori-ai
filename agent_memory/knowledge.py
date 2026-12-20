import re
from datetime import date

import yaml

from .storage import atomic, lock, read


def initialize(cfg):
    """Seed private files on explicit request; never replace an existing file."""
    files = {
        cfg.rules: cfg.text["rules"],
        cfg.common: cfg.text["common"].format(knowledge=cfg.knowledge, logs=cfg.logs),
    }
    for agent in cfg.agents.values():
        files[cfg.path(agent["persona"])] = cfg.text["persona"].format(name=agent["name"])
    for name in ("now", "todo"):
        header = yaml.safe_dump(dict(description=cfg.text[name], read_when=cfg.text["when"],
                                     updated=cfg.now().date()), allow_unicode=True)
        files[cfg.knowledge / f"{name}.md"] = f"---\n{header}---\n\n{cfg.text['empty']}"
    cfg.logs.mkdir(parents=True, exist_ok=True)
    for path, body in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as out:
                out.write(body.strip() + "\n")
        except FileExistsError:
            pass


def index(cfg):
    with lock(cfg.state / "index.lock"):
        target = cfg.knowledge / "index.md"
        rows = []
        for path in sorted(cfg.knowledge.rglob("*.md")):
            if path == target:
                continue
            m = re.fullmatch(r"---\n(.*?)\n---\n(.+)", read(path), re.S)
            if not m or not m[2].strip():
                raise ValueError("front matter or body")
            info = yaml.safe_load(m[1])
            day = date.fromisoformat(str(info["updated"]))
            fields = [info[k] for k in ("description", "read_when")]
            if not all(isinstance(v, str) and v.strip() and "\n" not in v for v in fields):
                raise ValueError("description/read_when")
            rows.append(f"- {path.relative_to(cfg.knowledge)}：{fields[0]}｜{fields[1]}（{day}）")
        if not rows:
            raise ValueError("empty knowledge")
        atomic(target, cfg.text["index"] + "\n\n" + "\n".join(rows) + "\n",
               cfg.state / "index.md.prev")
