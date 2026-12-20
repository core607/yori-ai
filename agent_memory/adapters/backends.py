"""Text-only summary adapters. No redirects or logging of request/response bodies."""
import base64
import http.client
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


class HTTPFailure(RuntimeError):
    pass


def post(url, route, data, timeout, auth=None, local=False):
    u = urlsplit(url)
    loopback = u.hostname in ("127.0.0.1", "::1")
    if not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError("invalid base URL")
    if local and not (loopback and u.scheme == "http" and u.port):
        raise ValueError("OpenCode requires a loopback service")
    if u.scheme != "https" and not (loopback and u.scheme == "http"):
        raise ValueError("use HTTPS for remote endpoints")
    cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    conn = cls(u.hostname, u.port, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = auth
    try:
        conn.request("POST", u.path.rstrip("/") + route, json.dumps(data).encode(), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise HTTPFailure(response.status)
        return json.loads(response.read())
    finally:
        conn.close()


def executable(cfg, value):
    return str(cfg.path(value)) if "/" in value else value


def codex(cfg, prompt):
    opt = cfg.backend
    exe = executable(cfg, opt.get("codex_bin", "codex"))
    with tempfile.TemporaryDirectory(dir=cfg.state) as work:
        output = Path(work) / "out.md"
        command = [exe, "exec", "-m", opt["model"], "-c", 'approval_policy="never"',
                   "-s", "read-only", "--ephemeral", "--skip-git-repo-check",
                   "-C", work, "-o", str(output)]
        if opt.get("effort"):
            command += ["-c", "model_reasoning_effort=" + json.dumps(opt["effort"])]
        env = os.environ.copy()
        if "/" in exe:
            env["PATH"] = str(Path(exe).parent) + os.pathsep + env.get("PATH", "")
        subprocess.run(command + ["-"], cwd=work, input=prompt, encoding="utf-8", env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=opt["timeout"], check=True)
        return output.read_text(encoding="utf-8")


def opencode(cfg, prompt):
    opt = cfg.backend
    if opt.get("warmup", False):
        exe = executable(cfg, opt.get("opencode_bin", "opencode"))
        subprocess.run([exe, "api", "model.list"], cwd=cfg.state, timeout=opt["timeout"],
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    data = dict(prompt=prompt, model=dict(providerID=opt["provider"], id=opt["model"]))
    for attempt in range(2):
        service = json.loads(cfg.path(opt["service_file"]).read_text(encoding="utf-8"))
        auth = base64.b64encode(("opencode:" + service["password"]).encode()).decode()
        try:
            reply = post(service["url"], "/api/experimental/generate/text", data,
                         opt["timeout"], "Basic " + auth, local=True)
            return reply["data"]["text"]
        except HTTPFailure as exc:
            if attempt or exc.args != (404,):
                raise
            time.sleep(3)


def openai(cfg, prompt):
    opt = cfg.backend
    key = os.environ[opt["key_env"]] if opt.get("key_env") else None
    data = dict(model=opt["model"], messages=[dict(role="user", content=prompt)])
    reply = post(opt["base_url"], "/chat/completions", data, opt["timeout"],
                 "Bearer " + key if key else None)
    return reply["choices"][0]["message"]["content"]


BACKENDS = {"codex": codex, "opencode": opencode, "openai": openai}
