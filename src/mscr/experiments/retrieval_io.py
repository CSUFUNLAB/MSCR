"""I/O and model boundaries shared by the two retrieval experiments."""
import csv
import gzip
import hashlib
import json
from pathlib import Path


def require(condition, reason="retrieval evidence mismatch"):
    if not condition:
        raise ValueError(reason)


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def h(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def sig(value):
    return h(dump(value))


def read_private(root, name):
    payload = (Path(root) / (name + ".json.gz")).read_bytes()
    locks = json.loads((Path(root) / "manifest.json").read_bytes())
    require(hashlib.sha256(payload).hexdigest() == locks["files"][name], "private input changed")
    return json.loads(gzip.decompress(payload))


def write_table(folder, name, records):
    if folder is None:
        return
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def request(phase, task_id, stage, system, user, cap, fields=None):
    """Exact original local request. The signature binds the stage through its seed."""
    seed = int(h(f"{phase}|{task_id}|{stage}")[:7], 16)
    request = dict(model="qwen", messages=[dict(role="system", content=system),
                                          dict(role="user", content=user)],
                   temperature=.8, top_p=.95, top_k=20, seed=seed, max_tokens=cap,
                   cache_prompt=False, stream=False)
    if fields:
        schema = dict(type="object", properties={k: dict(type="string") for k in fields},
                      required=fields, additionalProperties=False)
        request["response_format"] = dict(type="json_object", schema=schema)
    return request


class Roles:
    """A cache miss is fatal in replay. Fresh runs explicitly supply a local text function."""

    def __init__(self, phase, cache=None, text=None, allowed=None):
        require((cache is None) != (text is None), "choose either replay or local inference")
        self.phase, self.cache, self.text = phase, cache, text
        self.allowed = allowed
        self.calls = {}

    def __call__(self, task, stage, system, user, cap, fields=None):
        if self.allowed is not None:
            require(stage in self.allowed, "undeclared role for this direction")
        body = request(self.phase, task["id"], stage, system, user, cap, fields)
        key = sig(body)
        if key not in self.calls:
            if self.cache is not None:
                require(key in self.cache, "no exact archived response for " + stage)
                record = self.cache[key]
            else:
                ledger = getattr(getattr(self.text, "__self__", None), "calls", None)
                n = len(ledger) if isinstance(ledger, list) else None
                raw = self.text(system, user, max_tokens=cap, seed=body["seed"], temperature=.8,
                                grammar=json_grammar(fields) if fields else None)
                require(isinstance(raw, str), "model must return a string")
                # LocalModel supplies total tokens. Pure text callbacks may omit usage.
                entry = ledger[-1] if n is not None and len(ledger) == n+1 else {}
                if not isinstance(entry, dict) or entry.get("reply") != raw:
                    entry = {}
                record = dict(reply=raw, finish=entry.get("finish", "unknown"), usage=dict(
                    total_tokens=entry.get("tokens"), completion_tokens=None, prompt_tokens=None))
            self.calls[key] = dict(**record, key=key, request=body)
        return self.calls[key]


def json_grammar(fields):
    """GBNF equivalent for the string-valued records used by the archived roles."""
    keys = " \",\" ws ".join(
        dump(dump(k)) + ' ws ":" ws string ws' for k in fields)
    return ('root ::= "{" ws ' + keys + ' "}" ws\n'
            'ws ::= [ \\t\\n\\r]*\n'
            'string ::= "\\"" ([^"\\\\\\x00-\\x1f] | "\\\\" (["\\\\/bfnrt] | "u" hex hex hex hex))* "\\""\n'
            'hex ::= [0-9a-fA-F]\n')
