import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import tomllib
import unittest
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from agent_memory import cli, snapshot
from agent_memory.adapters import backends, cc_connect, harness, schedule
from agent_memory.storage import atomic, read
from .base import Case, ROOT


class HarnessTests(Case):
    def setUp(self):
        super().setUp()
        harness.emit(self.cfg)

    def hooks(self, key):
        return json.loads(read(self.cfg.output / key / "hooks.json"))

    def event(self, key):
        return {"cwd": str(self.cfg.path(self.cfg.agents[key]["cwd"]))}

    def test_claude_command_round_trip(self):
        atomic(self.cfg.logs / str(self.cfg.now().date()) / "summary.md", "假" * 50000)
        group = self.hooks("a")["hooks"]["SessionStart"][0]
        self.assertIn("compact", group["matcher"])
        self.assertEqual(len(group["hooks"]), 5)
        pieces = []
        for hook in group["hooks"]:
            output = subprocess.check_output(shlex.split(hook["command"]), text=True,
                                             input=json.dumps(self.event("a")), cwd=self.root)
            piece = output.split("\n", 1)[1]
            self.assertLessEqual(len(piece), 7900)
            pieces.append(piece)
        self.assertEqual("".join(pieces), snapshot.snapshot(self.cfg))
        self.assertEqual(harness.handle(self.cfg, "a", self.event("a"), 8), "")

    def test_codex_scope_limit_and_failure(self):
        group = self.hooks("b")["hooks"]["SessionStart"][0]
        hook = group["hooks"][0]
        self.assertGreaterEqual(hook["additionalContextLimit"], self.cfg.budget["snapshot"])
        self.assertIn("fork", group["matcher"])
        self.assertEqual(harness.handle(self.cfg, "b", {}), "")
        self.assertEqual(harness.handle(self.cfg, "b", self.event("b")), snapshot.snapshot(self.cfg))
        result = subprocess.run(shlex.split(hook["command"]), text=True,
                                input="broken", capture_output=True, cwd=self.root)
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_agy_checkpoint_resume_and_steps(self):
        cfg = self.cfg
        cfg.budget["agy_chunk"] = 50
        self.assertEqual(set(self.hooks("c")["agent-memory"]), {"SessionStart", "PreInvocation"})
        transcript = self.root / "transcript.jsonl"
        event = dict(self.event("c"), conversationId="fake", transcriptPath=str(transcript),
                     initialNumSteps=7, hookEventName="SessionStart")
        self.assertEqual(harness.handle(cfg, "c", {}), "{}")
        def invoke():
            return json.loads(harness.handle(cfg, "c", event))
        steps = invoke()["injectSteps"]
        self.assertGreater(len(steps), 1)
        self.assertEqual("".join(s["systemMessage"]["systemMessage"] for s in steps),
                         snapshot.snapshot(cfg))
        event["hookEventName"] = "PreInvocation"
        self.assertEqual(invoke(), {})
        transcript.write_text('bad CHECKPOINT\n{"type":"CHECKPOINT","step_index":6}\n')
        self.assertTrue(invoke())
        self.assertEqual(invoke(), {})
        event["initialNumSteps"] = 1
        self.assertTrue(invoke())
        cfg.rules.write_text("变化")
        self.assertTrue(invoke())

    def test_plugin_contract(self):
        js = read(self.cfg.output / "d/agent-memory.js")
        self.assertIn('ctx.session.hook("context"', js)
        self.assertNotIn("__ARGV__", js)
        self.assertIn("execFileSync", js)

    @unittest.skipUnless(shutil.which("node"), "optional JS runtime")
    def test_real_plugin_in_mock_context(self):
        js = self.root / "plugin.mjs"
        js.write_text(read(self.cfg.output / "d/agent-memory.js"))
        script = """
import plugin from "./plugin.mjs"
let callback
await plugin.setup({ session: { hook(name, fn) {
  if (name !== "context") throw Error("context")
  callback = fn
} } })
const event = {system: [{text:"base", other:true}]}
await callback(event)
await callback({system: []})
console.log(JSON.stringify(event))
"""
        out = subprocess.check_output(["node", "--input-type=module", "-"], cwd=self.root,
                                      input=script, text=True)
        self.assertEqual(json.loads(out)["system"], [
            {"text": "base\n" + snapshot.snapshot(self.cfg), "other": True}])

    def test_schedule_and_cli(self):
        schedule.emit(self.cfg)
        out = self.cfg.output / "schedule"
        self.assertIn("Asia/Shanghai", read(out / "agent-memory.timer"))
        self.assertIn('"tick"', read(out / "agent-memory.service"))
        self.assertEqual(shlex.split(read(out / "cron").splitlines()[-1])[5:],
                         self.cfg.command + ["tick"])
        for mode in ("init", "index", "build", "render", "tick", "force"):
            subprocess.run([sys.executable, str(ROOT / "memory.py"), "-c", self.file, mode],
                           cwd=self.root, check=True)
        self.assertTrue((self.cfg.output / "recent.md").exists())


class SourceTests(Case):
    def test_generated_cc_toml(self):
        cc_connect.emit(self.cfg)
        entries = tomllib.loads(read(self.cfg.output / "cc-connect.toml"))["hooks"]
        self.assertEqual([h["event"] for h in entries], ["message.received", "message.sent"])
        env = dict(CC_HOOK_EVENT="message.received", CC_HOOK_PROJECT="project-d",
                   CC_HOOK_CONTENT="example from hook")
        subprocess.run(shlex.split(entries[0]["command"]), env=env, cwd=self.root, check=True)
        path = self.cfg.logs / str(self.cfg.now().date()) / "alpha-1.md"
        self.assertIn("example from hook", read(path))

    def test_cc_switch_and_primer(self):
        cfg = self.cfg
        event = dict(CC_HOOK_PROJECT="project-a-secondary", CC_HOOK_CONTENT="hello",
                     CC_HOOK_EVENT="message.received")
        with patch.object(cc_connect.subprocess, "Popen") as spawn:
            cc_connect.receive(cfg, event)
            event.update(CC_HOOK_EVENT="message.sent", CC_HOOK_CONTENT="/new")
            cc_connect.receive(cfg, event)
            spawn.assert_not_called()
            event.update(CC_HOOK_EVENT="message.received")
            with patch.dict(os.environ, event):
                cc_connect.receive(cfg, event)
            self.assertNotIn("CC_HOOK_CONTENT", spawn.call_args.kwargs["env"])
            event.update(CC_HOOK_CONTENT="/use b")
            cc_connect.receive(cfg, event)
            self.assertEqual(spawn.call_count, 2)
            self.assertEqual(spawn.call_args.args[0][-1], "force")
        folder = cfg.logs / str(cfg.now().date())
        self.assertIn("User：", read(folder / "beta-1.md"))
        self.assertIn("Assistant A：", read(folder / "beta-1.md"))
        self.assertIn("新段", read(folder / "beta-2.md"))
        self.assertIn("beta-2.md", cc_connect.primer(cfg, "beta"))
        self.assertEqual(cc_connect.primer(cfg, "alpha"), "")
        event.update(CC_HOOK_PROJECT="project-b", CC_HOOK_SESSION_KEY="src:demo")
        with patch.dict(os.environ, {"SECONDARY_IDS": "demo"}):
            self.assertEqual(cc_connect.route(cfg, event), ("beta", "Assistant B"))


class BackendTests(Case):
    def test_codex_fake_program(self):
        fake = self.root / "fake-cli"
        fake.write_text("""#!/usr/bin/env python3
import sys, pathlib
args = sys.argv[1:]
assert args[:3] == ["exec", "-m", "example-model"]
assert "--ephemeral" in args and "read-only" in args and args[-1] == "-"
assert pathlib.Path.cwd() == pathlib.Path(args[args.index("-C")+1])
assert sys.stdin.read() == "example input"
pathlib.Path(args[args.index("-o")+1]).write_text("example output")
""")
        fake.chmod(0o700)
        self.cfg.backend["codex_bin"] = str(fake)
        self.assertEqual(backends.codex(self.cfg, "example input"), "example output")
        self.assertFalse(list(self.cfg.state.rglob("out.md")))

    def test_http_adapters_loopback(self):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, data, self.headers["Authorization"].split()[0]))
                if self.path == "/v1/chat/completions":
                    obj = {"choices": [{"message": {"content": "openai result"}}]}
                else:
                    obj = {"data": {"text": "opencode result"}}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.timeout = 3
            url = f"http://127.0.0.1:{server.server_port}"
            opt = self.cfg.backend
            opt.update(base_url=url + "/v1", warmup=False, key_env="DEMO_ONLY")
            atomic(self.cfg.path(opt["service_file"]), json.dumps(dict(url=url, password="fake")))
            for fn, expected in [(backends.openai, "openai"), (backends.opencode, "opencode")]:
                worker = threading.Thread(target=server.handle_request)
                worker.start()
                with patch.dict(os.environ, {"DEMO_ONLY": "dummy"}):
                    self.assertEqual(fn(self.cfg, "input"), expected + " result")
                worker.join()
        self.assertEqual(requests[0][0], "/v1/chat/completions")
        self.assertEqual(requests[0][1]["messages"][0]["content"], "input")
        self.assertEqual(requests[0][2], "Bearer")
        self.assertEqual(requests[1][0], "/api/experimental/generate/text")
        self.assertEqual(requests[1][1]["model"]["providerID"], "example-provider")
        self.assertEqual(requests[1][2], "Basic")

    def test_reject_insecure_urls(self):
        for local in (True, False):
            with self.assertRaises(ValueError):
                backends.post("http://example.invalid", "/", {}, 1, local=local)

    def test_cli_hides_provider_error(self):
        err = io.StringIO()
        with patch.object(sys, "argv", ["memory", "-c", str(self.file), "tick"]), \
             patch.object(cli, "dispatch", side_effect=RuntimeError("PRIVATE-789")), \
             redirect_stderr(err):
            self.assertEqual(cli.main(), 1)
        self.assertNotIn("PRIVATE-789", err.getvalue())

    def test_cli_end_to_end_offline(self):
        # A fake model drives the whole CLI from raw bytes through the weekly gate.
        fake = self.root / "codex-stub"
        fake.write_text("""#!/usr/bin/env python3
import pathlib, sys
prompt = sys.stdin.read()
assert "PRIVATE-42" not in prompt
ref = "2001-01-01/summary.md" if "2001-W01" in prompt else "alpha-1.md 11:30"
pathlib.Path(sys.argv[sys.argv.index("-o")+1]).write_text(
    "## 话题\\n" + ref + "\\n## 新事实\\nexample\\n## 待办变化\\nnone")
""")
        fake.chmod(0o700)
        self.file.write_text(read(self.file).replace('codex_bin = "codex"',
                                                     'codex_bin = "./codex-stub"'))
        raw = self.cfg.logs / "2001-01-01/alpha-1.md"
        atomic(raw, "[11:30:00] alpha User：\nPRIVATE-42\n\n")
        for mode in (["day", "2001-01-01"], ["tick"]):
            subprocess.run(self.cfg.command + mode, check=True, cwd=self.root)
        self.assertIn('"final":true', read(raw.parent / "summary.md"))
        self.assertIn("2001-01-01/summary.md", read(self.cfg.logs / "weekly/2001-W01.md"))
        self.assertTrue((self.cfg.output / "recent.md").is_file())
