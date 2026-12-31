"""Versioned SQLite FTS5 adapter for mscr.search, built from caller-supplied data."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3

_STOP = frozenset((
    "a an the and or is in of on for to at from with as by what where when was "
    "why how this that are it if which about more most has have he she than its "
    "his her does do did can be find information official website search web source keywords"
).split())


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sig(value):
    return hashlib.sha256(_dump(value).encode("utf8")).hexdigest()


def delta(task):
    return sorted(k for k, v in task["patch"].items() if task["old"].get(k) != v)


def target_versions(task, scope):
    live = {**task["old"], **{k: task["patch"][k] for k in scope}}
    return {
        k: sig(live[k]) if k in live else "absent"
        for k in sorted(task["old"].keys() | task["patch"].keys())
    }


def initialize(db: sqlite3.Connection, task: dict) -> None:
    """Seed a fresh local database and attach triggers only after initialization."""
    db.executescript("""
        CREATE TABLE immutable(h TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE binding(idx INTEGER PRIMARY KEY, k TEXT UNIQUE, ver TEXT NOT NULL);
        CREATE TABLE log(num INTEGER PRIMARY KEY,k TEXT,before TEXT,after TEXT);
        CREATE TABLE protected(k TEXT PRIMARY KEY,v TEXT);
        CREATE VIRTUAL TABLE search USING fts5(title,body,tokenize='unicode61');
    """)
    db.executemany("INSERT INTO protected VALUES(?,?)", sorted(task["protected"].items()))
    for doc in [*task["old"].values(), *task["patch"].values()]:
        db.execute("INSERT OR IGNORE INTO immutable VALUES(?,?)", (sig(doc), _dump(doc)))
    for idx, (key, version) in enumerate(target_versions(task, []).items(), 1):
        db.execute("INSERT INTO binding VALUES(?,?,?)", (idx, key, version))
        if key in task["old"]:
            doc = task["old"][key]
            db.execute("INSERT INTO search(rowid,title,body) VALUES(?,?,?)",
                       (idx, doc["title"], doc["text"]))
    db.executescript("""
        CREATE TRIGGER update_cache AFTER UPDATE OF ver ON binding BEGIN
          INSERT INTO log(k,before,after) VALUES(new.k,old.ver,new.ver);
          DELETE FROM search WHERE rowid=new.idx;
          INSERT INTO search(rowid,title,body)
            SELECT new.idx,json_extract(body,'$.title'),json_extract(body,'$.text')
              FROM immutable WHERE h=new.ver;
        END;
        CREATE TRIGGER update_protected AFTER UPDATE ON protected BEGIN
          INSERT INTO log(k,before,after) VALUES('protected/'||new.k,old.v,new.v);
        END;
    """)
    db.commit()


def state(db):
    return sig([list(db.execute(sql)) for sql in (
        "SELECT * FROM binding ORDER BY idx",
        "SELECT * FROM log ORDER BY num",
        "SELECT * FROM protected ORDER BY k",
        "SELECT rowid,* FROM search ORDER BY rowid",
        "SELECT * FROM immutable ORDER BY h",
    )])


def materialize(db, task, scope):
    if not set(scope) <= task["patch"].keys() or len(set(scope)) != len(scope):
        raise ValueError("invalid document scope")
    for k in scope:
        db.execute("UPDATE binding SET ver=? WHERE k=?", (sig(task["patch"][k]), k))


def receipt(db, task, scope, order):
    events = list(db.execute("SELECT k,before,after FROM log ORDER BY num"))
    if [k for k, _, _ in events] != list(order):
        raise RuntimeError("unexpected binding write")
    if dict(db.execute("SELECT k,ver FROM binding")) != target_versions(task, scope):
        raise RuntimeError("unexpected version after materialization")
    return events


def find(db, query, count, skip=()):
    """Match the archived reader's tokenization, ranking and presentation order."""
    tokens = list(dict.fromkeys(
        token for token in re.findall("[a-z0-9]+", query.lower())
        if token not in _STOP and (len(token) > 1 or token.isdigit())
    ))[:20]
    if not tokens:
        return []
    raw = " OR ".join('"' + token + '"' for token in tokens)
    rows = db.execute("""
        SELECT binding.k,binding.ver,immutable.body FROM search
        JOIN binding ON search.rowid=binding.idx JOIN immutable ON immutable.h=binding.ver
        WHERE search MATCH ? ORDER BY bm25(search),binding.k
    """, (raw,)).fetchall()
    result = []
    for key, version, body in rows:
        if key in skip:
            continue
        if hashlib.sha256(body.encode("utf8")).hexdigest() != version:
            raise RuntimeError("immutable document does not match its version")
        result.append(dict(key=key, v=version, doc=json.loads(body)))
        if len(result) == count:
            break
    return sorted(result, key=lambda row: row["key"])


def fingerprint(documents):
    return [[row["key"], row["v"]] for row in documents]
