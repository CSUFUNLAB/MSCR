"""Migrate the private parameter-submission cohort from trusted research files."""
import argparse
from hashlib import sha256
from pathlib import Path

from export_comparisons import read, bridge, digest
from export_dialogue import REPO, require, write_archive


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def responses(root, key, choices, links):
    calls, orders = {}, {}
    for method, packet in choices.items():
        order = []
        for bill in packet.get("all_bills", packet["bills"]):
            rid = bill["id"]
            order.append((bill["role"], bill.get("kind", "act"), rid))
            if rid in calls:
                continue
            if method == "MSCR":
                source = (root / links[rid]["file"]).resolve()
                require(source.is_relative_to(root) and sha(source) == links[rid]["sha"],
                        "candidate call digest mismatch")
            else:
                source = root / "phase55/extend/run/calls/qwen" / key / (rid + ".json")
            saved = read(source)
            q = saved["request"]
            require(saved["id"] == rid and q["model"] == "qwen" and q["seed"] == bill["seed"]
                    and saved["usage"]["total_tokens"] == bill["tokens"], "invalid model usage")
            system, user = [m["content"] for m in q["messages"]]
            calls[rid] = dict(seed=bill["seed"], tokens=bill["tokens"], reply=saved["reply"],
                              finish=saved["finish"],
                              prompt=digest([system, user, q.get("grammar"), q["max_tokens"]]))
        orders[method] = order
    return dict(calls=calls, order=orders, model="qwen")


def extract(root, out):
    require(not out.is_relative_to(REPO), "choose a private directory outside the project")
    d = root / "phase55/extend"
    tasks = read(d / "data/tasks.json")
    interfaces = read(d / "data/interfaces.json")
    hidden = read(d / "data/reference.json")
    keys = {k for k, spec in interfaces.items() if spec["mode"] == "参数提交"}
    labels = read(d / "data/identifiers.json")
    archive = root / "phase59/run/extra"
    checksums = read(archive / "seal.json")["keys"]
    previous = read(root / "phase57/common/extra/manifest.json")["orig"]
    outputs = {}
    done = set()

    def batches():
        for file, hid in sorted(previous.items()):
            path = d / "run/sealed" / file
            require(sha(path) == hid, "baseline archive mismatch")
            items = read(path)["items"]
            subset = sorted(keys.intersection(items))
            if not subset:
                continue
            directives = bridge(d / "run/controllers" / path.stem, subset)
            for key in subset:
                require(key not in done, "duplicate parameter window")
                done.add(key)
                checkpoint = items[key]["initial"]
                path = archive / "sealed" / (key + ".json")
                require(sha(path) == checksums[key], "proposal archive digest mismatch")
                original = read(path)
                run = original["records"]["both"]
                require(original["kind"] == "parameter_ack" and original["initial"] == digest(checkpoint),
                        "checkpoint mismatch")
                choices = dict(items[key]["choices"], MSCR=run["p"])
                links = {edge["id"]: edge for edge in original["sources"]}
                require(len(choices) == 9, "incomplete comparison")
                info = responses(root, key, choices, links)
                info["bridge"] = directives[key]
                outputs[key] = {}
                for name, packet in choices.items():
                    tx = (run if name == "MSCR" else items[key])["tr"]["rows"][name]
                    outputs[key][name] = digest([packet["pair"], packet["invalid"], tx["committed"],
                                                 tx["all_calls"], tx["all_tokens"]])
                spec = interfaces[key]
                require(not spec["rows"] and not spec["display"], "expected argument acknowledgements")
                yield dict(key=key, public=tasks[key], model="qwen", initial=checkpoint,
                           dataset=labels[key]["source"], revision=digest([key, spec]), fields=spec["fields"],
                           responses=info)
        require(done == keys, "missing checkpoints")

    write_archive(out / "parameters.jsonl.gz", batches())
    write_archive(out / "parameter_checks.json.gz", [outputs])
    write_archive(out / "parameter_reference.json.gz", [{k: hidden[k] for k in sorted(keys)}])
    print(len(done), "parameter windows exported")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    options = cli.parse_args()
    extract(options.archive.resolve(), options.output.resolve())
