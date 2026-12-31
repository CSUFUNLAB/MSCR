"""Offline candidate generation and publication on a synthetic catalog."""
from mscr import host
from mscr.candidate import Catalog, checkpoint, generate


class Inventory:
    """An immutable service with two filters and a display-only identifier."""

    items = {
        "1": ("Amber", "red", "small"),
        "2": ("Cedar", "red", "large"),
        "3": ("Indigo", "blue", "large"),
    }

    def query(self, operation, args):
        ids = [
            uid for uid, (_, color, size) in self.items.items()
            if args.get("color", color) == color and args.get("size", size) == size
        ]
        shown = [self.items[uid][0] for uid in ids]
        return {
            "ok": True,
            "ids": ids,
            "view": {"tool": operation, "ok": True, "count": len(ids), "shown": shown},
            "version": host.digest([self.items, operation, args, ids]),
        }


def field(name, values):
    return {
        "kind": "enum",
        "description": name,
        "grammar": "literal",
        "ops": ["equal_to"],
        "values": values,
    }


def answer(stage, frame, request):
    """An offline substitute for two LLM responses, both parsed as JSON."""
    if stage == "a":
        return {"color": "red", "size": None}
    return {"action": "ADD", "edits": {"color": None, "size": "large"}}


def build_example(arm="MSCR", ask=answer):
    """Return the named arguments to host.apply, including a live service."""
    op = "items_search"
    j = {
        "operation": op,
        "question": "User: Find red items.",
        "announcement": "I found several items.",
        "follow": "User: Show only large ones.",
    }
    world = Inventory()
    fields = {
        "color": field("color", ["red", "blue"]),
        "size": field("size", ["small", "large"]),
    }
    labels = {uid: row[0] for uid, row in world.items.items()}
    registry = host.Directory({op: ("name", labels)}, [op])
    catalog = Catalog({op: fields}, registry)
    pair = {"a": {"color": "blue"}, "b": {"color": "blue", "size": "large"}}
    base = checkpoint(j, pair, registry, world.query)
    declaration = host.declaration(op, fields)
    spec = {"a": declaration, "b": declaration}
    pin = host.revision(spec, base["pair"])
    packet = generate(j, base, catalog, ask, world.query, arm=arm)
    return dict(
        j=j, base=base, p=packet, spec=spec, pin=pin, world=world,
        registry=registry, host=host.READ_ONLY,
    )


if __name__ == "__main__":
    example = build_example()
    result = host.apply(**example)
    print("Original filters", example["base"]["pair"])
    print("Proposed filters", example["p"]["pair"])
    print("Physical writes", result["tx"]["ops"])
    print("Published", result["published"])
