"""Local, explicit OpenAI-compatible llama.cpp transport and deterministic seeds."""
from hashlib import sha256
from urllib.parse import urlsplit
import http.client
import json
import os


def seed(*parts):
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return 10000 + int(sha256(raw).hexdigest()[:10], 16) % 1800000000


def parsed(text):
    try:
        value = json.loads(text.strip())
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return value
    except (ValueError, UnicodeError, OverflowError):
        return None


class LocalModel:
    """Only literal loopback targets. No proxies, redirects or remote fallback."""
    def __init__(self, url, model):
        self.endpoint = u = urlsplit(url)
        if (u.scheme != "http" or u.hostname not in ("127.0.0.1", "::1") or u.username
                or u.password or u.query or u.fragment or u.path.rstrip("/") not in ("", "/v1")):
            raise ValueError("Supply a loopback model origin, e.g. http://127.0.0.1:8080/v1")
        self.model = model
        self.calls = []

    def text(self, system, user, *, seed, max_tokens, grammar=None, temperature=0.8):
        body = dict(model=self.model, messages=[dict(role='system', content=system),
                    dict(role='user', content=user)], seed=seed, temperature=temperature,
                    top_p=.95, top_k=20, max_tokens=max_tokens, cache_prompt=False, stream=False)
        if grammar:
            body["grammar"] = grammar
        payload = json.dumps(body, sort_keys=True, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json"}
        secret = os.getenv("MSCR_LOCAL_TOKEN")
        if secret:
            headers["Authorization"] = "Bearer " + secret
        conn = http.client.HTTPConnection(self.endpoint.hostname, self.endpoint.port, timeout=300)
        try:
            conn.request("POST", "/v1/chat/completions", payload, headers)
            resp = conn.getresponse()
            if resp.status != 200:
                raise RuntimeError(f"Local model returned HTTP {resp.status}")
            data = json.load(resp)
        finally:
            conn.close()
        result = data["choices"][0]
        reply = result["message"]["content"]
        if not isinstance(reply, str):
            raise ValueError("The local provider returned no text")
        self.calls.append(dict(id=sha256(payload).hexdigest(), seed=seed,
                               tokens=int(data["usage"]["total_tokens"]),
                               finish=result["finish_reason"], reply=reply))
        return reply
