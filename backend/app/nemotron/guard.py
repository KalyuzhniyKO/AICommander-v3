"""Single-upstream spend guard for the private OmniRoute Nemotron profile."""

import contextlib
import hashlib
import http.client
import http.server
import json
import os
import secrets
import socket
import threading
import time
from decimal import Decimal

from .profile import MODEL, D, check, policy_gate, private, provider

CANON = "nvidia/nemotron-3.5-super-vl-20261015:free"
LOCK = threading.Lock()


def event(kind, **kwargs):
    with (D / "events.jsonl").open("a") as f:
        f.write(json.dumps(dict(time=int(time.time()), event=kind, **kwargs)) + "\n")
        f.flush()
        os.fsync(f.fileno())


# Leave 25s of the bridge's 85s budget for SDK startup and returning the result.
GUARD_SECONDS = 60


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("Nemotron deadline exhausted")
    return left


def interrupt(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass  # Already closed by the response reader.


def request(path, body=None, *, credential=None, deadline):
    # An inactivity timeout alone does not bound a slowly streaming response.
    end = deadline if body else min(deadline, time.monotonic() + 9)
    c = http.client.HTTPSConnection("openrouter.ai", timeout=remaining(end))
    timer = None
    try:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if credential is not None:
            h["Authorization"] = "Bearer " + credential
        c.connect()
        c.sock.settimeout(remaining(end))
        timer = threading.Timer(remaining(end), interrupt, args=(c.sock,))
        timer.daemon = True
        timer.start()
        remaining(end)
        c.request("POST" if body else "GET", "/api/v1/" + path, body=body, headers=h)
        r = c.getresponse()
        payload = r.read(2097153)
        remaining(end)
        check(len(payload) <= 2097152)
        if body and r.status == 429:
            from email.utils import parsedate_to_datetime

            retry = r.getheader("Retry-After", "60")
            until = (
                time.time() + int(retry)
                if retry.isdigit()
                else parsedate_to_datetime(retry).timestamp()
            )
            event("rate_limited", retry_until=max(time.time() + 60, until))
        return r.status, payload
    finally:
        if timer is not None:
            timer.cancel()
        c.close()


def get(path, credential=None, *, deadline):
    code, b = request(path, credential=credential, deadline=deadline)
    check(code == 200)
    return json.loads(b)["data"]


def price(p):
    check(p.get("prompt") == "0" and p.get("completion") == "0")
    check(all(Decimal(str(v)) == 0 for v in p.values()))


def history():
    log = D / "events.jsonl"
    check(log.is_file() and not log.is_symlink())
    with log.open(encoding="utf-8") as events:
        for line in events:
            entry = json.loads(line)
            check(isinstance(entry, dict) and type(entry.get("time")) is int)
            yield entry


def recent_free_success(max_age=43200):
    # Only the final adjacent pair counts. A later refusal invalidates old proof.
    from collections import deque

    if (D / "unresolved").exists():
        return False
    pair = deque(history(), maxlen=2)
    if len(pair) != 2:
        return False
    send, result = pair
    now = int(time.time())
    return (
        send.get("event") == "dispatch"
        and result.get("event") == "response"
        and 0 <= now - result["time"] < max_age
        and 0 <= result["time"] - send["time"] <= GUARD_SECONDS
        and type(result.get("status")) is int
        and result["status"] == 200
        and all(
            result.get(k) is True for k in ("nvidia", "model_ok", "verified", "zero")
        )
        and type(result.get("input_tokens")) is int
        and 0 < result["input_tokens"] <= 65536
        and type(send.get("output_limit")) is int
        and type(result.get("output_tokens")) is int
        and 0 < result["output_tokens"] <= send["output_limit"] <= 2048
    )


def _metadata(deadline, minimum_requests):
    if deadline is None:
        deadline = time.monotonic() + GUARD_SECONDS
    credential = private(D / "openrouter.key")
    check(len(credential) >= 8 and credential.isascii() and credential.isprintable())
    k = get("key", credential, deadline=deadline)
    from datetime import datetime

    check(
        datetime.fromisoformat(k["expires_at"].replace("Z", "+00:00")).timestamp()
        > time.time() + 90
    )
    check(
        all(
            type(k.get(field)) in (int, float)
            for field in ("limit", "usage", "byok_usage")
        )
    )
    check(
        k.get("limit") == 0
        and k.get("include_byok_in_limit") is True
        and k.get("is_free_tier") is True
    )
    check(k.get("usage") == k.get("byok_usage") == 0)
    q = k.get("free_model_daily_requests")
    check(
        type(q) == dict
        and all(type(q.get(x)) == int for x in ("limit", "used", "remaining"))
    )
    check(
        q["limit"] == 50 and 0 <= q["used"] <= 50 and q["remaining"] == 50 - q["used"]
    )
    check(1 <= minimum_requests <= q["remaining"])
    m = get("models/user", credential, deadline=deadline)
    check(len(m) == 1 and m[0]["id"] == MODEL)
    price(m[0]["pricing"])
    e = get("models/" + MODEL + "/endpoints", deadline=deadline)["endpoints"]
    check(
        len(e) == 1
        and e[0]["tag"] == "nvidia"
        and e[0]["model_id"] in (MODEL, CANON)
        and type(e[0].get("status")) is int
        and (
            e[0]["status"] == 0
            or (
                e[0]["status"] == -2
                and all(
                    type(e[0].get(k)) in (int, float) and 0 < e[0][k] <= 100
                    for k in ("uptime_last_5m", "uptime_last_30m")
                )
            )
        )
    )
    check(
        {"structured_outputs", "response_format", "max_tokens"}
        <= set(e[0]["supported_parameters"])
    )
    price(e[0]["pricing"])
    check(e[0]["max_prompt_tokens"] >= 65536 and e[0]["max_completion_tokens"] >= 2048)
    return credential, e[0]["status"], q["remaining"]


def verify(deadline=None, *, minimum_requests=1):
    credential, status, _ = _metadata(deadline, minimum_requests)
    check(status == 0 or recent_free_success())
    return credential


def prepare(d):
    check(d.get("model") == MODEL and type(d.get("messages")) is list and d["messages"])
    check(
        not any(
            d.get(k)
            for k in (
                "tools",
                "plugins",
                "models",
                "functions",
                "web_search_options",
                "provider",
                "preset",
                "transforms",
                "route",
            )
        )
    )
    check(d.get("n", 1) == 1 and d.get("best_of", 1) == 1)
    check(type(d.get("stream", False)) is bool)
    check(
        all(
            m.get("role") in ("user", "system", "assistant", "developer")
            and (
                isinstance(m.get("content"), str)
                or (
                    isinstance(m.get("content"), list)
                    and all(
                        i.get("type") == "text" and isinstance(i.get("text"), str)
                        for i in m["content"]
                    )
                )
            )
            for m in d["messages"]
        )
    )
    lim = d.get("max_tokens", d.get("max_completion_tokens", 768))
    check(type(lim) == int and 1 <= lim <= 2048)
    fmt = d.get("response_format") or {}
    spec = fmt.get("json_schema", {})
    schema = spec.get("schema", {})
    reviewer = (
        fmt.get("type") == "json_schema"
        and spec.get("strict") is True
        and set(schema.get("required", [])) == {"verdict", "findings"}
        and set(schema.get("properties", {})) == {"verdict", "findings"}
        and schema.get("additionalProperties") is False
        and schema["properties"]["verdict"].get("enum") == ["approve", "revise"]
    )
    role_schema = (
        fmt.get("type") == "json_schema"
        and spec.get("name") == "role_artifact"
        and spec.get("strict") is True
        and schema.get("additionalProperties") is False
        and schema.get("type") == "object"
        and set(schema.get("properties", {})) == set(schema.get("required", []))
        and set(schema.get("required", []))
        in ({"steps"}, {"objective", "acceptance_criteria"}, {"components"})
    )
    if not (reviewer or role_schema):
        lim = min(768, lim)
    o = {
        k: d[k]
        for k in (
            "messages",
            "temperature",
            "top_p",
            "response_format",
            "stop",
            "seed",
            "stream",
        )
        if k in d
    }
    o.update(
        model=MODEL,
        max_tokens=lim,
        provider={
            "only": ["nvidia"],
            "allow_fallbacks": False,
            "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0, "image": 0},
        },
    )
    if role_schema or reviewer:
        o["reasoning"] = {"enabled": False}
    if o.get("stream"):
        o["stream_options"] = {"include_usage": True}
    b = json.dumps(o, ensure_ascii=False, allow_nan=False).encode()
    check(len(b) <= 49152)
    return b


@contextlib.contextmanager
def _serial(deadline):
    # Serialize the timer and HTTP processes, including history and quota checks.
    if os.name != "posix":
        yield
        return
    import fcntl

    with (D / "dispatch.lock").open("a") as stream:
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(min(0.1, remaining(deadline)))
        yield


def refresh_evidence(candidate, before_probe):
    """Timer only. A private candidate never authorizes arbitrary HTTP traffic."""
    check(os.environ.get("AICOMMANDER_NEMOTRON_AUTO_PROBE") == "1")
    deadline = time.monotonic() + GUARD_SECONDS
    with _serial(deadline):
        credential, status, available = _metadata(deadline, 1)
        if status == 0 or recent_free_success(11 * 3600):
            return False
        now = int(time.time())
        probes = 0
        local = 0
        latest = 0
        for entry in history():
            check(entry["time"] <= now)
            if entry["event"] != "dispatch":
                continue
            today = entry["time"] >= now - now % 86400
            local += today
            if entry.get("probe") is True:
                probes += today
                latest = max(latest, entry["time"])
        if (
            available < 2
            or local >= 49
            or probes >= 3
            or (latest and now - latest < 3600)
        ):
            check(recent_free_success())
            return False
        check(not (D / "unresolved").exists())
        policy_gate(candidate)
        before_probe()
        d = dict(
            model=MODEL,
            messages=[dict(role="user", content="Reply with OK only.")],
            max_tokens=128,
        )
        payload = json.loads(prepare(d))
        payload["reasoning"] = {"enabled": False}
        code, _ = _send(
            d, json.dumps(payload).encode(), deadline, credential, candidate=candidate
        )
        check(code == 200 and recent_free_success())
        return True


def dispatch(d, deadline=None):
    if deadline is None:
        deadline = time.monotonic() + GUARD_SECONDS
    b = prepare(d)
    if not (D / "enabled").is_file():
        event(
            "blocked_dry_run",
            schema="response_format" in d,
            stream=bool(d.get("stream")),
        )
        return 403, {"error": {"message": "Guard closed"}}
    with _serial(deadline):
        check(not (D / "unresolved").exists())
        policy_gate()
        credential = verify(deadline)
        return _send(d, b, deadline, credential)


def _send(d, b, deadline, credential, *, candidate=None):
    lock = D / "unresolved"
    check(not lock.exists())
    digest = hashlib.sha256(b).hexdigest()
    now = int(time.time())
    recent = []
    for e in history():
        check(e.get("retry_until", 0) <= now)
        if e["event"] == "dispatch" and e["time"] >= min(now - now % 86400, now - 60):
            recent.append(e)
    check(
        sum(x["time"] >= now - now % 86400 for x in recent) < 50
        and sum(x["time"] >= now - 60 for x in recent) < 20
    )
    if candidate is None:
        policy_gate()
    else:
        policy_gate(candidate)
    check((D / "enabled").is_file() and credential == private(D / "openrouter.key"))
    remaining(deadline)
    with lock.open("x") as f:
        f.write(digest)
    event(
        "dispatch",
        digest=digest,
        probe=candidate is not None,
        output_limit=json.loads(b)["max_tokens"],
        schema="response_format" in d,
        stream=bool(d.get("stream")),
    )
    status, raw = request(
        "chat/completions", b, credential=credential, deadline=deadline
    )
    if status != 200:
        event("upstream_refusal", status=status)
        # Explicit 429 with recorded cooldown only. No automatic replay.
        if status == 429:
            lock.unlink()
        return (status if status in (400, 401, 402, 403, 404, 422, 429) else 502), {
            "error": {"message": "OpenRouter declined the fixed free route"}
        }
    if d.get("stream"):
        rows = [
            json.loads(line[5:].strip())
            for line in raw.splitlines()
            if line.startswith(b"data:") and line[5:].strip() != b"[DONE]"
        ]
    else:
        rows = [json.loads(raw)]
    check(rows and all(not x.get("error") for x in rows))
    if d.get("stream"):
        check(raw.rstrip().endswith(b"data: [DONE]"))
    names = {x.get("model") for x in rows if x.get("model")}
    providers = {x["provider"].lower() for x in rows if x.get("provider")}
    usage = next(x["usage"] for x in reversed(rows) if x.get("usage"))
    good = (
        bool(names)
        and names <= {MODEL, CANON}
        and providers == {"nvidia"}
        and type(usage.get("cost")) in (float, int)
        and usage.get("cost") == 0
    )
    pi, po = usage.get("prompt_tokens"), usage.get("completion_tokens")
    good = (
        good
        and type(pi) == type(po) == int
        and 0 <= pi <= 65536
        and 0 <= po <= json.loads(b)["max_tokens"]
    )
    if candidate is not None:
        # A usage-only or malformed response must not refresh availability.
        choices = rows[0].get("choices")
        good = (
            good
            and pi > 0
            and po > 0
            and isinstance(choices, list)
            and len(choices) == 1
            and isinstance(choices[0], dict)
            and choices[0].get("finish_reason") == "stop"
            and isinstance(choices[0].get("message"), dict)
            and isinstance(choices[0]["message"].get("content"), str)
            and bool(choices[0]["message"]["content"].strip())
        )
    event(
        "response",
        status=status,
        model_ok=bool(names) and names <= {MODEL, CANON},
        nvidia=providers == {"nvidia"},
        zero=usage.get("cost") == 0,
        input_tokens=pi if type(pi) is int else None,
        output_tokens=po if type(po) is int else None,
        verified=good,
    )
    check(good)
    lock.unlink()
    return 200, raw


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def send(self, status, obj):
        raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(status)
        self.send_header(
            "Content-Type",
            "text/event-stream"
            if raw.lstrip().startswith((b"data:", b":"))
            else "application/json",
        )
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        deadline = time.monotonic() + GUARD_SECONDS
        try:
            authorized = self.path == "/v1/chat/completions" and secrets.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + provider()["apiKey"]
            )
        except Exception:
            authorized = False
        if not authorized:
            return self.send(403, {"error": {"message": "Not authorized"}})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            check(0 < n <= 65536 and not self.headers.get("Transfer-Encoding"))
            self.connection.settimeout(5)
            data = json.loads(self.rfile.read(n))
            check(LOCK.acquire(timeout=remaining(deadline)))
            try:
                remaining(deadline)
                code, obj = dispatch(data, deadline)
            finally:
                LOCK.release()
        except Exception as e:
            event("blocked", reason=type(e).__name__)
            code, obj = 403, {"error": {"message": "Fixed free route unavailable"}}
        self.send(code, obj)


if __name__ == "__main__":
    os.umask(0o077)
    check(len(private(D / "openrouter.key")) >= 16)
    provider()
    http.server.ThreadingHTTPServer(("127.0.0.1", 24353), Handler).serve_forever()
