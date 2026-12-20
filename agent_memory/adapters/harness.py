"""Generate reviewable fragments and handle stdin/stdout hook protocols."""
import json
import math
import shlex
from pathlib import Path

from ..snapshot import snapshot
from ..storage import atomic, lock, read, sha


def emit(cfg):
    b = cfg.budget
    for key, agent in cfg.agents.items():
        kind = agent["harness"]
        folder = cfg.output / key
        if kind == "opencode":
            js = read(Path(__file__).parents[1] / "templates/opencode.js")
            plugin = js.replace("__TIMEOUT__", str(1000 * b["hook_timeout"])).replace(
                "__ARGV__", json.dumps(cfg.command + ["snapshot"]))
            atomic(folder / "agent-memory.js", plugin)
            continue

        def command(*args):
            return dict(type="command", timeout=b["hook_timeout"],
                        command=shlex.join(cfg.command + ["hook", key, *args]))

        if kind == "agy":
            doc = {"agent-memory": {k: [command()] for k in ("SessionStart", "PreInvocation")}}
        else:
            matcher = "startup|resume|compact|clear"
            if kind == "claude":
                count = math.ceil(b["snapshot"] / b["claude_chunk"])
                hooks = [command(str(i)) for i in range(count)]
            else:
                matcher += "|fork"
                hooks = [dict(command(), additionalContextLimit=max(b["codex_limit"], b["snapshot"]))]
            doc = {"hooks": {"SessionStart": [dict(matcher=matcher, hooks=hooks)]}}
        atomic(folder / "hooks.json", json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def checkpoint(event, previous):
    path = Path(event.get("transcriptPath") or ".")
    if path.name == "transcript.jsonl" and path.is_file():
        with path.open("rb") as file:
            for line in file:
                if b"CHECKPOINT" not in line:
                    continue
                try:
                    step = json.loads(line)
                except ValueError:
                    continue
                if isinstance(step, dict) and step.get("type") == "CHECKPOINT":
                    previous = step.get("step_index", -1)
    return previous


def agy(cfg, key, event, text):
    ident = sha(event["conversationId"].encode())
    path = cfg.state / f"agy-{key}-{ident}.json"
    with lock(path.with_suffix(".lock")):
        try:
            prev = json.loads(read(path) or "{}")
        except ValueError:
            prev = {}
        current = dict(checkpoint=checkpoint(event, prev.get("checkpoint", -1)),
                       sig=sha(text.encode()), steps=event.get("initialNumSteps") or 0)
        changed = (event.get("hookEventName") == "SessionStart"
                   or current["sig"] != prev.get("sig")
                   or current["checkpoint"] != prev.get("checkpoint")
                   or ("initialNumSteps" in event and current["steps"] < prev.get("steps", 0)))
        atomic(path, json.dumps(current))
        if not changed:
            return "{}"
        size = cfg.budget["agy_chunk"]
        return json.dumps({"injectSteps": [
            {"systemMessage": {"systemMessage": text[i:i + size]}}
            for i in range(0, len(text), size)
        ]}, ensure_ascii=False)


def handle(cfg, key, event, part=0):
    agent = cfg.agents[key]
    kind = agent["harness"]
    cwd = event.get("cwd")
    if agent.get("cwd") and (not cwd or Path(cwd).resolve() != cfg.path(agent["cwd"])):
        return "{}" if kind == "agy" else ""
    text = snapshot(cfg)
    if kind == "agy":
        return agy(cfg, key, event, text)
    if kind == "claude":
        size = cfg.budget["claude_chunk"]
        chunk = text[part * size:(part + 1) * size]
        label = cfg.text["part"].format(n=part + 1, total=math.ceil(len(text) / size))
        return label + "\n" + chunk if chunk else ""
    if kind == "codex":
        return text
    raise ValueError("use the context plugin")
