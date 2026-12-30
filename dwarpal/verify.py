"""Check an exported register away from Dwarpal's own database."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from cryptography.exceptions import InvalidSignature

from .audit import GENESIS, _head_message, link
from .keys import public_from_b64


def verify_file(path: Path) -> int:
    doc = json.loads(path.read_text("utf-8"))
    if not doc["entries"]:
        print("This file holds no entries, so there is nothing to check.")
        return 1
    prev = GENESIS
    for i, e in enumerate(doc["entries"], 1):
        if e["seq"] != i or e["prev"] != prev or link(prev, e["body"]) != e["hash"]:
            print(f"BROKEN at entry {i}")
            return 1
        prev = e["hash"]
    head = doc["head"]
    try:
        public_from_b64(doc["public_key"]).verify(base64.b64decode(head["sig"]), _head_message(doc["chain"], head["seq"], head["hash"]))
    except (InvalidSignature, TypeError, KeyError):
        print("BROKEN: the head is not signed by this key")
        return 1
    if head["hash"] != prev or head["seq"] != len(doc["entries"]):
        print("BROKEN: the signed head does not match the entries")
        return 1
    print(f"OK: {len(doc['entries'])} entries, signed by {doc['public_key'][:16]}...")
    return 0
