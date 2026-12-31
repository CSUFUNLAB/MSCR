"""Adapter to the three pinned controller projects. They never invoke a provider."""
import json
import os
from pathlib import Path
import subprocess
import sys


class Controllers:
    def __init__(self, root):
        worker = Path(__file__).with_name("upstream_worker.py")
        env = {k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP", "TMPDIR", "WINDIR")
               if k in os.environ}
        self.p = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8",
                                   str(worker), str(Path(root).resolve())],
                                  env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, encoding="utf-8")
        if self.p.stdout.readline().strip() != "READY":
            self.close()
            raise RuntimeError("Controller startup failed. Check pinned sources.")

    def __call__(self, record):
        self.p.stdin.write(json.dumps(record, sort_keys=True) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("Controller worker stopped")
        result = json.loads(line)
        if result["key"] != record["key"]:
            raise ValueError("Incorrect controller response")
        return result

    def close(self):
        self.p.stdin.close()
        self.p.stdout.close()
        self.p.wait(timeout=20)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
