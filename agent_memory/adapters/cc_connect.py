"""Translate cc-connect environment events; never call back into the transport."""
import json
import os
import shlex
import subprocess

from .. import chat
from ..storage import atomic


def emit(cfg):
    if not cfg.source:
        return
    command = json.dumps(shlex.join(cfg.command + ["cc-connect"]), ensure_ascii=False)
    entries = [
        f'[[hooks]]\nevent = "{event}"\ntype = "command"\ncommand = {command}\n'
        f'async = true\ntimeout = {cfg.budget["hook_timeout"]}\n'
        for event in ("message.received", "message.sent")
    ]
    atomic(cfg.output / "cc-connect.toml", "\n".join(entries))


def route(cfg, env):
    src = cfg.source
    project = env.get("CC_HOOK_PROJECT", "")
    channel = src["default_channel"]
    for rule in src.get("routes", []):
        if rule.get("suffix") and project.endswith(rule["suffix"]):
            channel = rule["channel"]
            project = project.removesuffix(rule["suffix"])
            break
    for rule in src.get("routes", []):
        ids = os.environ.get(rule.get("ids_env", ""), "").split(",")
        if any(uid and uid != "*" and (uid == env.get("CC_HOOK_USER_ID") or
               uid in env.get("CC_HOOK_SESSION_KEY", "")) for uid in map(str.strip, ids)):
            channel = rule["channel"]
            break
    key = src.get("projects", {}).get(project, project)
    return channel, cfg.agents[key]["name"]


def trigger(cfg):
    # In particular, do not pass the raw message or routing identifiers to the CLI.
    exclude = {r.get("ids_env") for r in cfg.source.get("routes", [])}
    env = {k: v for k, v in os.environ.items() if not k.startswith("CC_HOOK_") and k not in exclude}
    subprocess.Popen(cfg.command + ["force"], env=env, cwd=cfg.file.parent, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def receive(cfg, env):
    event, body = env.get("CC_HOOK_EVENT"), env.get("CC_HOOK_CONTENT", "")
    if event not in ("message.received", "message.sent") or not body.strip():
        return
    channel, agent = route(cfg, env)
    inbound = event == "message.received"
    command = body.split()[0].lower() if inbound else ""
    fresh = command in cfg.source.get("new_commands", ["/new"])
    chat.append(cfg, channel, cfg.source["user"] if inbound else agent, body, fresh=fresh)
    if cfg.source.get("force", False) and (fresh or command in cfg.source.get("switch_commands", [])):
        trigger(cfg)


def primer(cfg, channel):
    today = cfg.now().date()
    path = chat.latest(cfg, channel, today)
    if not path:
        return ""
    return cfg.text["primer"].format(summary=cfg.logs / str(today) / "summary.md", segment=path)
