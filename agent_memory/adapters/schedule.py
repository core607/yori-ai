import json
import shlex
from pathlib import Path

from ..storage import atomic, read


def emit(cfg):
    minutes = cfg.schedule.get("minutes", 10)
    if minutes not in range(1, 60):
        raise ValueError("schedule.minutes")
    cmd = cfg.command + ["tick"]
    if any("\n" in word or "\r" in word for word in cmd):
        raise ValueError("invalid command path")
    systemd = " ".join(json.dumps(x, ensure_ascii=False) for x in cmd)
    systemd = systemd.replace("%", "%%").replace("$", "$$")
    cron = shlex.join(cmd).replace("%", r"\%")
    for name in ("agent-memory.service", "agent-memory.timer", "cron"):
        template = read(Path(__file__).parents[1] / "templates" / (name + ".in"))
        text = template.replace("@MINUTES@", str(minutes)).replace("@ZONE@", str(cfg.zone))
        atomic(cfg.output / "schedule" / name,
               text.replace("@EXEC@", cron if name == "cron" else systemd))
