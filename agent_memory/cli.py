import argparse
import json
import os
import sys
from datetime import date
from functools import partial

from . import digest, knowledge, snapshot
from .adapters import backends, cc_connect, harness, schedule
from .config import Config


def parser():
    p = argparse.ArgumentParser(prog="agent-memory")
    p.add_argument("-c", "--config", required=True)
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("init", "index", "snapshot", "build", "render", "tick", "force", "cc-connect"):
        sub.add_parser(name)
    sub.add_parser("primer").add_argument("channel")
    hook = sub.add_parser("hook")
    hook.add_argument("key")
    hook.add_argument("part", type=int, nargs="?", default=0)
    day = sub.add_parser("day")
    day.add_argument("date", type=date.fromisoformat)
    day.add_argument("--final", action="store_true")
    sub.add_parser("week").add_argument("date", type=date.fromisoformat)
    return p


def dispatch(cfg, args):
    action = args.action
    if action == "init":
        knowledge.initialize(cfg)
    elif action == "index":
        knowledge.index(cfg)
    elif action == "snapshot":
        sys.stdout.write(snapshot.snapshot(cfg))
    elif action == "build":
        snapshot.build(cfg)
    elif action == "render":
        harness.emit(cfg)
        cc_connect.emit(cfg)
        schedule.emit(cfg)
    elif action == "hook":
        sys.stdout.write(harness.handle(cfg, args.key, json.load(sys.stdin), args.part))
    elif action == "cc-connect":
        cc_connect.receive(cfg, os.environ)
    elif action == "primer":
        print(cc_connect.primer(cfg, args.channel))
    else:
        generate = partial(backends.BACKENDS[cfg.backend["kind"]], cfg)
        if action == "day":
            digest.dayjob(cfg, generate, args.date, final=args.final)
        elif action == "week":
            digest.weekjob(cfg, generate, args.date)
        else:
            ok = digest.tick(cfg, generate, force=action == "force")
            knowledge.index(cfg)
            snapshot.build(cfg)
            return int(not ok)
    return 0


def main():
    os.umask(0o077)
    args = parser().parse_args()
    try:
        return dispatch(Config(args.config), args)
    except Exception as exc:
        # External programs, failed JSON/YAML parsers and HTTP errors may include data.
        print(f"agent-memory: {args.action}: {type(exc).__name__}", file=sys.stderr)
        return 0 if args.action in ("hook", "cc-connect") else 1
