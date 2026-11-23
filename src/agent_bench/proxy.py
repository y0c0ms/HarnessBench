"""Per-run logging proxy. Runs on the host, outside the sandbox.

Listens on a unix socket. Every request is forwarded to the configured provider with the REAL key injected
(inbound auth headers from the harness are discarded), and one JSON record per request is written to OUT_DIR:
request body, status, and token usage. The harness never sees the provider key.

    python -m agent_bench.proxy --sock S --out DIR --openai-base URL [--anthropic-base URL] --key-env NAME [--passthrough]
"""
from __future__ import annotations

import argparse
import http.server
import json
import os
import pathlib
import socketserver
import sys
import time
import urllib.error
import urllib.request

SKIP_REQ_HEADERS = ("host", "content-length", "authorization", "x-api-key", "accept-encoding", "connection")
# passthrough mode (direct Anthropic with the harness's own OAuth or key): these auth headers are kept and forwarded
PASSTHROUGH_SKIP_REQ_HEADERS = ("host", "content-length", "accept-encoding", "connection")


def _objects(data: bytes) -> list[dict]:
    text = data.decode("utf-8", "replace")
    objs = []
    if text.lstrip().startswith("{"):
        try:
            objs.append(json.loads(text))
        except Exception:
            pass
    else:
        for line in text.splitlines():
            if line.startswith("data:"):
                try:
                    objs.append(json.loads(line[5:].strip()))
                except Exception:
                    pass
    return [o for o in objs if isinstance(o, dict)]


def parse_usage(data: bytes) -> dict:
    """Total prompt tokens (cached input included), completion tokens, and the cache split.

    OpenAI chat: prompt_tokens already includes cached tokens.
    OpenAI Responses: input_tokens already includes cached tokens (input_tokens_details.cached_tokens is the cached part);
    the usage block sits at top level (plain) or under "response" (the response.completed stream event).
    Anthropic: input_tokens excludes cache reads/writes, so the prompt total is their sum.
    Anthropic streams report input in message_start (often 0) and the final count in message_delta:
    the last non-null value seen wins."""
    openai_prompt = None
    inp = out = cache_read = cache_write = None
    for o in _objects(data):
        for u in (o.get("usage"), (o.get("message") or {}).get("usage"), (o.get("response") or {}).get("usage")):
            if not isinstance(u, dict):
                continue
            if u.get("prompt_tokens") is not None:
                openai_prompt = u["prompt_tokens"]
            if u.get("completion_tokens") is not None:
                out = u["completion_tokens"]
            details = u.get("input_tokens_details")
            if isinstance(details, dict) and u.get("input_tokens") is not None:
                openai_prompt = u["input_tokens"]
                cache_read = details.get("cached_tokens") or 0
            elif u.get("input_tokens") is not None:
                inp = u["input_tokens"]
            if u.get("output_tokens") is not None:
                out = u["output_tokens"]
            if u.get("cache_read_input_tokens") is not None:
                cache_read = u["cache_read_input_tokens"]
            if u.get("cache_creation_input_tokens") is not None:
                cache_write = u["cache_creation_input_tokens"]
    if openai_prompt is not None:
        prompt = openai_prompt
    else:
        prompt = (inp or 0) + (cache_read or 0) + (cache_write or 0)
    return {"prompt": prompt, "completion": out or 0,
            "cache_read": cache_read or 0, "cache_write": cache_write or 0}


def served_model(data: bytes) -> str | None:
    """The model the upstream reports having served, so a run can be matched against the provider's usage ledger.

    OpenAI chat: top-level "model". OpenAI Responses: "response.model" on the response object, plain or inside the
    response.completed stream event. Anthropic: "message.model" in message_start. A gateway may rewrite the model on
    a failover, so the last non-null value wins rather than the first."""
    served = None
    for o in _objects(data):
        for m in (o.get("model"), (o.get("message") or {}).get("model"), (o.get("response") or {}).get("model")):
            if isinstance(m, str) and m:
                served = m
    return served


def stream_truncated(data: bytes, req_body) -> bool:
    """True when a streamed upstream reply stops early: no end marker ([DONE] or message_stop or response.completed),
    or no usage object when the request asked for usage (stream_options.include_usage). Only for a request that was
    streamed to the harness. The harness still receives the reply unchanged."""
    if not (isinstance(req_body, dict) and req_body.get("stream") is True):
        return False
    text = data.decode("utf-8", "replace")
    ended = "data: [DONE]" in text or "message_stop" in text or "response.completed" in text
    if not ended:
        return True
    wants_usage = (req_body.get("stream_options") or {}).get("include_usage") is True
    if wants_usage and not any(isinstance(o.get("usage"), dict) for o in _objects(data)):
        return True
    return False


def join_url(base: str, path: str) -> str:
    """Join a provider base URL and a harness request path without doubling '/v1'."""
    if path.startswith("/v1") and base.endswith("/v1"):
        return base + path[3:]
    return base + path


def nonstream_body(body: bytes) -> bytes:
    """The same request with stream set to false. Codex streams Responses calls, but the gateway's streamed Responses
    route returns a function call as a stream error event, so the proxy asks for the complete response instead."""
    obj = json.loads(body)
    obj["stream"] = False
    return json.dumps(obj).encode()


def responses_sse(resp: dict) -> bytes:
    """A complete Responses object re-emitted as the server-sent events a streamed call produces. The output items are
    the upstream's own, unchanged. Only the delivery differs: each item arrives whole, with no incremental deltas."""
    out, seq = [], 0

    def emit(name: str, **data):
        nonlocal seq
        seq += 1
        payload = {"type": name, "sequence_number": seq, **data}
        out.append(f"event: {name}\ndata: {json.dumps(payload)}\n\n")

    shell = {k: v for k, v in resp.items() if k != "output"}
    emit("response.created", response={**shell, "status": "in_progress", "output": []})
    emit("response.in_progress", response={**shell, "status": "in_progress", "output": []})
    for i, item in enumerate(resp.get("output") or []):
        kind, item_id = item.get("type"), item.get("id")
        started = {**item, "status": "in_progress"}
        if kind == "message":
            started["content"] = []
        if kind == "function_call":
            started["arguments"] = ""
        emit("response.output_item.added", output_index=i, item=started)
        if kind == "message":
            for j, part in enumerate(item.get("content") or []):
                if part.get("type") != "output_text":
                    continue
                text = part.get("text", "")
                emit("response.content_part.added", item_id=item_id, output_index=i, content_index=j,
                     part={"type": "output_text", "text": "", "annotations": []})
                if text:
                    emit("response.output_text.delta", item_id=item_id, output_index=i, content_index=j, delta=text)
                emit("response.output_text.done", item_id=item_id, output_index=i, content_index=j, text=text)
                emit("response.content_part.done", item_id=item_id, output_index=i, content_index=j, part=part)
        if kind == "function_call":
            args = item.get("arguments", "")
            if args:
                emit("response.function_call_arguments.delta", item_id=item_id, output_index=i, delta=args)
            emit("response.function_call_arguments.done", item_id=item_id, output_index=i, arguments=args)
        emit("response.output_item.done", output_index=i, item=item)
    emit("response.completed", response=resp)
    return "".join(out).encode()


def make_handler(out_dir: pathlib.Path, openai_base: str, anthropic_base: str | None, key: str | None,
                  passthrough: bool = False):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def _forward(self):
            n = int(self.headers.get("content-length", 0) or 0)
            body = self.rfile.read(n) if n else b""
            try:
                req_body = json.loads(body) if body else None
            except Exception:
                req_body = {"raw": body.decode("utf-8", "replace")[:2000]}
            wants_stream = self.path.endswith("/responses") and isinstance(req_body, dict) and req_body.get("stream") is True
            if wants_stream:
                body = nonstream_body(body)
            is_anthropic = self.path.startswith("/v1/messages")
            if is_anthropic or passthrough:
                if not anthropic_base:
                    self._reply(404, b'{"error":"no anthropic upstream configured"}', "application/json")
                    return
                upstream = join_url(anthropic_base, self.path)
            else:
                upstream = join_url(openai_base, self.path)
            req = urllib.request.Request(upstream, data=body or None, method=self.command)
            skip = PASSTHROUGH_SKIP_REQ_HEADERS if passthrough else SKIP_REQ_HEADERS
            for k, v in self.headers.items():
                if k.lower() not in skip:
                    req.add_header(k, v)
            if not passthrough:
                if is_anthropic:
                    req.add_header("x-api-key", key)
                else:
                    req.add_header("Authorization", f"Bearer {key}")
            try:
                t_start = time.time()
                r = urllib.request.urlopen(req, timeout=900)
                t_first = time.time()   # the upstream's response headers are in: its first byte
                code, data = r.status, r.read()
                ct = r.headers.get("content-type", "application/json")
            except urllib.error.HTTPError as e:
                code, data, ct = e.code, e.read(), "application/json"
            except Exception as e:  # upstream unreachable: the harness gets a clean error, the record shows it
                code, data, ct = 502, json.dumps({"error": f"upstream: {e}"}).encode(), "application/json"
            response_error = None
            if code != 200:
                response_error = data[:500].decode("utf-8", "replace")
            else:
                try:
                    obj = json.loads(data)
                    if isinstance(obj, dict) and "error" in obj:   # some gateways return errors with HTTP 200
                        response_error = json.dumps(obj["error"])[:500]
                except Exception:
                    pass
            rec = {"path": self.path, "t": time.time(), "status": code,
                   "user_agent": self.headers.get("user-agent", ""), "body": req_body,
                   "response_error": response_error,
                   "served_model": served_model(data),
                   "usage": parse_usage(data) if code == 200 else {"prompt": 0, "completion": 0},
                   "t_start": t_start if code == 200 else None, "t_first_byte": t_first if code == 200 else None,
                   "truncated": stream_truncated(data, req_body) if code == 200 and not wants_stream else False}
            (out_dir / f"{time.time_ns()}.json").write_text(json.dumps(rec))
            if wants_stream and code == 200:
                try:
                    obj = json.loads(data)
                except ValueError:
                    obj = None
                if isinstance(obj, dict) and obj.get("object") == "response":
                    data, ct = responses_sse(obj), "text/event-stream"
            self._reply(code, data, ct)

        def _reply(self, code, data, ct):
            self.send_response(code)
            self.send_header("content-type", ct)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = _forward
        do_GET = _forward

        def log_message(self, *a):
            pass

    return Handler


class UnixThreadingServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--openai-base", required=True)
    ap.add_argument("--anthropic-base", default=None)
    ap.add_argument("--key-env", default=None)
    ap.add_argument("--passthrough", action="store_true",
                    help="forward the harness's own Authorization and x-api-key to the Anthropic upstream unchanged")
    a = ap.parse_args(argv)
    key = None
    if not a.passthrough:
        if not a.key_env:
            ap.error("--key-env is required unless --passthrough is given")
        key = os.environ.get(a.key_env)
        if not key:
            print(f"environment variable {a.key_env} is not set", file=sys.stderr)
            return 2
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if os.path.exists(a.sock):
        os.unlink(a.sock)
    handler = make_handler(out, a.openai_base.rstrip("/"), (a.anthropic_base or None) and a.anthropic_base.rstrip("/"), key,
                           a.passthrough)
    UnixThreadingServer(a.sock, handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
