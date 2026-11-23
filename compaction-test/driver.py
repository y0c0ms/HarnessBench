"""Compaction test driver: one arm, one seed, one repetition.

  python3 driver.py --arm B --seed 7 --rep 1 [--reserve 16384 --keep 6000]

What it does:
  1. Makes a run directory with a fresh workspace (gen.py), a private HOME, an agent dir and a spidair config for the arm.
  2. Starts a capture proxy in this process (127.0.0.1, forwards to api.anthropic.com with the Authorization header of
     the Pi child unchanged). It writes the exact request bytes and the timing of every request. It never writes headers.
  3. Starts the spidair launcher (frozen HEAD snapshot of the arm) in RPC mode, one session, cwd = workspace.
  4. Sends the 20 steps as prompts, one at a time. Before each prompt it waits until get_state reports idle. A rejected
     prompt is retried. After agent_settled it saves the last assistant text (replies/) and runs the grader for that step.
  5. Runs the final grader, saves session stats, closes stdin, and removes the copied credential and the private HOME.

Arms (see REPORT.md):
  A  Pi default compaction, summary by the session model (baseline only). compaction-guard removed from the snapshot.
  B  pi-vcc (no model call) with spidair's compaction-guard, as shipped.
  C  pi-tuck alone (blocked in the shipped allowlist; unblocked in the arm snapshot only), compaction-guard on.
  D  no compaction, contextWindow 1,000,000.
"""
import argparse
import hashlib
import http.server
import json
import os
import pathlib
import re
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/home/yocoms/projects/agent-harness-bench/src")
from agent_bench.proxy import parse_usage, served_model  # noqa: E402  (stdlib-only helpers from the bench)

CT = pathlib.Path("/home/yocoms/projects/agent-harness-bench/compaction-test")
SNAP = CT / "snap"
OWNER_AUTH = pathlib.Path.home() / ".config/spidair/agent/auth.json"  # copied with cp only, never read here
MODEL = "claude-haiku-5-5"
UPSTREAM = "https://api.anthropic.com"
HOP = {"host", "content-length", "accept-encoding", "connection"}
BASE_TOOLS = "read,bash,edit,write"
STOP_RE = re.compile(rb'"stop_reason":\s*"([a-z_]+)"')

ARMS = {
    "A": {"snap": "arm-a", "contextWindow": 48000, "compaction": False, "cut": False, "enabled": True,
          "tools": BASE_TOOLS, "note": "Pi default compaction (session model summary), baseline only"},
    "B": {"snap": "base", "contextWindow": 48000, "compaction": True, "cut": False, "enabled": True,
          "tools": BASE_TOOLS + ",vcc_recall", "note": "pi-vcc + compaction-guard (shipped)"},
    "C": {"snap": "arm-c", "contextWindow": 48000, "compaction": False, "cut": True, "enabled": True,
          "tools": BASE_TOOLS + ",tuck_recall", "note": "pi-tuck alone + compaction-guard"},
    "D": {"snap": "base", "contextWindow": 1000000, "compaction": False, "cut": False, "enabled": False,
          "tools": BASE_TOOLS, "note": "no compaction, 1M window"},
}


def prepare_snapshots():
    """arm-a: HEAD minus compaction-guard. arm-c: HEAD with pi-tuck unblocked in the allowlist. Both share node_modules."""
    base = SNAP / "base"
    a = SNAP / "arm-a"
    if not a.exists():
        subprocess.run(["rsync", "-a", "--exclude", "node_modules", f"{base}/", f"{a}/"], check=True)
        (a / "node_modules").symlink_to(base / "node_modules")
        shutil.rmtree(a / "extensions" / "compaction-guard")
    c = SNAP / "arm-c"
    if not c.exists():
        subprocess.run(["rsync", "-a", "--exclude", "node_modules", f"{base}/", f"{c}/"], check=True)
        (c / "node_modules").symlink_to(base / "node_modules")
        allow = json.loads((c / "config" / "packages.allow.json").read_text())
        for p in allow["packages"]:
            if p["name"] == "pi-tuck":
                p.pop("blocked", None)
        (c / "config" / "packages.allow.json").write_text(json.dumps(allow, indent=2) + "\n")


def spidair_config(arm_cfg):
    base = json.loads((SNAP / "base" / "config" / "spidair.config.json").read_text())
    base["packages"] = {
        "safety": True, "redaction": True, "questions": False, "vision": False,
        "compaction": arm_cfg["compaction"], "compaction-cut": arm_cfg["cut"],
        "web": False, "mcp": False, "code-intel": False, "permissions": False, "voice": False,
    }
    return base


class Proxy:
    def __init__(self, cap_dir: pathlib.Path):
        self.cap = cap_dir
        self.lock = threading.Lock()
        self.n = 0
        self.step = 0  # set by the driver, copied into every record

    def make_handler(self):
        proxy = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def _forward(self):
                length = int(self.headers.get("content-length", 0) or 0)
                body = self.rfile.read(length) if length else b""
                with proxy.lock:
                    proxy.n += 1
                    n = proxy.n
                    step = proxy.step
                t_start = time.time()
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                req = urllib.request.Request(UPSTREAM + self.path, data=body or None, method=self.command, headers=headers)
                try:
                    r = urllib.request.urlopen(req, timeout=900)
                    code, data, ctype = r.status, r.read(), r.headers.get("content-type", "application/json")
                except urllib.error.HTTPError as e:
                    code, data, ctype = e.code, e.read(), e.headers.get("content-type", "application/json")
                except Exception as e:  # upstream failure is recorded, the child sees a clean error
                    code, data, ctype = 502, json.dumps({"error": f"upstream: {type(e).__name__}"}).encode(), "application/json"
                t_end = time.time()
                try:
                    req_obj = json.loads(body) if body else None
                except ValueError:
                    req_obj = None
                stops = STOP_RE.findall(data) if code == 200 else []
                meta = {
                    "n": n, "step": step, "path": self.path, "t_start": t_start, "t_end": t_end, "status": code,
                    "body_bytes": len(body), "body_sha256": hashlib.sha256(body).hexdigest(),
                    "usage": parse_usage(data) if code == 200 else None,
                    "served_model": served_model(data) if code == 200 else None,
                    "stop_reason": stops[-1].decode() if stops else None,
                    "response_error": None if code == 200 else data[:300].decode("utf-8", "replace"),
                    "model": req_obj.get("model") if isinstance(req_obj, dict) else None,
                    "max_tokens": req_obj.get("max_tokens") if isinstance(req_obj, dict) else None,
                    "n_messages": len(req_obj.get("messages", [])) if isinstance(req_obj, dict) else None,
                    "n_tools": len(req_obj.get("tools", [])) if isinstance(req_obj, dict) else None,
                }
                stem = f"req-{n:05d}"
                (proxy.cap / f"{stem}.body.json").write_bytes(body)
                (proxy.cap / f"{stem}.meta.json").write_text(json.dumps(meta, indent=1))
                self.send_response(code)
                self.send_header("content-type", ctype)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = _forward
            do_GET = _forward

            def log_message(self, *a):  # never log request lines or headers
                pass

        return H

    def start(self):
        class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
        self.srv = S(("127.0.0.1", 0), self.make_handler())
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.srv.server_address[1]}"

    def stop(self):
        self.srv.shutdown()


class Rpc:
    def __init__(self, proc, events_path: pathlib.Path):
        self.proc = proc
        self.events = []
        self.responses = {}
        self.cv = threading.Condition()
        self.f = events_path.open("w", encoding="utf-8")
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        for raw in self.proc.stdout:
            line = raw.rstrip(b"\r\n")
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            rec["_t"] = time.time()
            with self.cv:
                if rec.get("type") == "response":
                    self.responses[rec.get("id")] = rec
                else:
                    self.events.append(rec)
                    self.f.write(json.dumps(rec) + "\n")
                    self.f.flush()
                self.cv.notify_all()

    def send(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def wait_response(self, rid, timeout):
        end = time.time() + timeout
        with self.cv:
            while rid not in self.responses:
                left = end - time.time()
                if left <= 0:
                    raise TimeoutError(f"no response for {rid}")
                self.cv.wait(left)
            return self.responses[rid]

    def request(self, obj, timeout=120):
        self.send(obj)
        return self.wait_response(obj["id"], timeout)

    def wait_settled(self, start_index, timeout):
        end = time.time() + timeout
        with self.cv:
            while True:
                for ev in self.events[start_index:]:
                    if ev.get("type") == "agent_settled":
                        return ev
                left = end - time.time()
                if left <= 0:
                    raise TimeoutError("agent_settled not seen")
                self.cv.wait(left)

    def wait_idle(self, tag, timeout=600):
        end = time.time() + timeout
        while time.time() < end:
            st = self.request({"id": f"idle-{tag}-{time.time_ns()}", "type": "get_state"}).get("data") or {}
            if not st.get("isStreaming") and not st.get("isCompacting"):
                return
            time.sleep(1)
        raise TimeoutError("agent did not go idle")


def run(args):
    arm = ARMS[args.arm]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = CT / "runs" / f"{args.arm}-s{args.seed}-r{args.rep}-{stamp}"
    ws = run_dir / "workspace"
    home = run_dir / "home"
    agent = run_dir / "agent"
    cap = run_dir / "captures"
    for d in (ws, home, agent, cap, run_dir / "sessions", run_dir / "replies", run_dir / "steps"):
        d.mkdir(parents=True, exist_ok=True)
    spec_path = run_dir / "spec.json"
    subprocess.run([sys.executable, str(CT / "gen.py"), str(args.seed), str(ws), str(spec_path)], check=True)
    spec = json.loads(spec_path.read_text())
    steps = spec["steps"]
    prepare_snapshots()
    snap_root = SNAP / arm["snap"]

    proxy = Proxy(cap)
    base_url = proxy.start()
    # the credential is copied, not read: cp into the run's private agent dir, removed in the finally block
    auth_copy = agent / "auth.json"
    shutil.copyfile(OWNER_AUTH, auth_copy)
    auth_copy.chmod(0o600)
    (agent / "models.json").write_text(json.dumps({"providers": {"anthropic": {
        "baseUrl": base_url,
        "modelOverrides": {MODEL: {"contextWindow": arm["contextWindow"], "reasoning": True}},
    }}}, indent=2))
    settings = {"compaction": {"enabled": arm["enabled"], "reserveTokens": args.reserve, "keepRecentTokens": args.keep}}
    (agent / "settings.json").write_text(json.dumps(settings, indent=2))
    (run_dir / "spidair.config.json").write_text(json.dumps(spidair_config(arm), indent=2))

    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("HERDR_", "ANTHROPIC_")) and k != "OMNIROUTE_API_KEY"}
    env.update({
        "HOME": str(home), "SPIDAIR_AGENT_DIR": str(agent), "SPIDAIR_KEEP_MODELS": "1",
        "SPIDAIR_CONFIG": str(run_dir / "spidair.config.json"),
        "PI_SKIP_VERSION_CHECK": "1", "PI_TELEMETRY": "0",
    })
    cmd = [
        "nice", "-n", "10", "node", str(snap_root / "bin" / "spidair.mjs"), "--mode", "rpc",
        "--session-dir", str(run_dir / "sessions"), "--provider", "anthropic", "--model", MODEL,
        "--thinking", "low", "--tools", arm["tools"],
    ]
    stderr_f = (run_dir / "stderr.log").open("w")
    proc = subprocess.Popen(cmd, cwd=str(ws), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr_f)
    rpc = Rpc(proc, run_dir / "events.jsonl")
    meta = {"arm": args.arm, "note": arm["note"], "seed": args.seed, "rep": args.rep, "reserve": args.reserve,
            "keep": args.keep, "contextWindow": arm["contextWindow"], "snapshot": str(snap_root), "run_dir": str(run_dir),
            "tools": arm["tools"], "start": time.time(), "steps": []}
    results = {"meta": meta}
    try:
        st = rpc.request({"id": "init", "type": "get_state"}, 180)
        meta["state_success"] = st.get("success")
        for k, text in enumerate(steps, start=1):
            rpc.wait_idle(f"s{k}")
            proxy.step = k
            with rpc.cv:
                start_index = len(rpc.events)
            t0 = time.time()
            pr = None
            for attempt in range(10):
                pr = rpc.request({"id": f"p{k}-{attempt}", "type": "prompt", "message": text}, 120)
                if pr.get("success"):
                    break
                time.sleep(3)
            ev = rpc.wait_settled(start_index, 1800)
            t1 = time.time()
            txt = (rpc.request({"id": f"t{k}", "type": "get_last_assistant_text"}, 60).get("data") or {}).get("text") or ""
            (run_dir / "replies" / f"step-{k:02d}.txt").write_text(txt, encoding="utf-8")
            graded = subprocess.run([sys.executable, str(CT / "grader.py"), "run", "--ws", str(ws), "--spec", str(spec_path),
                                     "--step", str(k), "--reply", str(run_dir / "replies" / f"step-{k:02d}.txt"),
                                     "--out", str(run_dir / "steps" / f"step-{k:02d}.json")],
                                    capture_output=True, text=True, timeout=900)
            res = json.loads((run_dir / "steps" / f"step-{k:02d}.json").read_text()) if graded.returncode == 0 else []
            rec = {"step": k, "t0": t0, "t1": t1, "wall": t1 - t0, "prompt_ok": pr.get("success"),
                   "prompt_attempts": attempt + 1, "disposition": (pr.get("data") or {}).get("disposition"),
                   "aborted": ev.get("aborted"), "checks": res,
                   "passed": sum(1 for r in res if r["pass"]), "total": len(res)}
            meta["steps"].append(rec)
            print(f"[{args.arm} s{args.seed} r{args.rep}] step {k:2d} wall {rec['wall']:6.1f}s "
                  f"checks {rec['passed']}/{rec['total']}", flush=True)
        results["session_stats"] = rpc.request({"id": "stats", "type": "get_session_stats"}, 60).get("data")
        results["final_state"] = rpc.request({"id": "state2", "type": "get_state"}, 60).get("data")
        fin = subprocess.run([sys.executable, str(CT / "grader.py"), "final", "--ws", str(ws), "--spec", str(spec_path),
                              "--out", str(run_dir / "final.json")], capture_output=True, text=True, timeout=1800)
        results["final"] = json.loads((run_dir / "final.json").read_text()) if fin.returncode == 0 else {"error": fin.stderr[-500:]}
    finally:
        try:
            proc.stdin.close()
            proc.wait(timeout=120)
        except Exception:
            proc.kill()
        stderr_f.close()
        proxy.stop()
        meta["end"] = time.time()
        (run_dir / "result.json").write_text(json.dumps(results, indent=2, default=str))
        # remove the copied credential and the private HOME: nothing of the owner's login stays in the run
        auth_copy.unlink(missing_ok=True)
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(agent / "pkg", ignore_errors=True)
    print(f"DONE {run_dir}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True, choices=list(ARMS))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--reserve", type=int, default=16384)
    ap.add_argument("--keep", type=int, default=6000)
    run(ap.parse_args())
