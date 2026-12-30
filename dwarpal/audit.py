"""The register: a hash-chained, signed audit log.

Each entry's hash covers the previous hash, so changing one entry breaks every
entry after it. Someone who can write to the database could recompute all the
hashes, so the newest hash is also signed with Dwarpal's key, and each signed
head is appended to an anchor file kept outside the database. That catches a
full rewrite and a deleted tail too.

On a host whose disk does not last there is no anchor file. The signed head
still catches the same three attacks, but an insider who saved an old signed
head could cut the log back to it.

Limit, stated plainly: someone who holds the signing key and can edit both the
database and the anchor file can still forge history. Sending the heads to an
outside witness would close that gap.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .canon import canon
from .store import Store

GENESIS = "0" * 64


def link(prev: str, body: str) -> str:
    return hashlib.sha256(f"{prev}\n{body}".encode()).hexdigest()


def _head_message(chain: str, seq: int, head: str) -> bytes:
    return canon({"chain": chain, "seq": seq, "hash": head}).encode()


class Audit:
    def __init__(self, store: Store, key: Ed25519PrivateKey, anchors: Path | None) -> None:
        self._store, self._key, self._anchors = store, key, anchors
        self._mu = threading.RLock()  # a check never sees a half-written entry
        if anchors:
            anchors.mkdir(parents=True, exist_ok=True)

    def forget_anchor(self, chain: str) -> None:
        if self._anchors:
            self._anchor_file(chain).unlink(missing_ok=True)

    def _anchor_file(self, chain: str) -> Path:
        assert self._anchors
        return self._anchors / f"{hashlib.sha256(chain.encode()).hexdigest()[:24]}.jsonl"

    def append(self, chain: str, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        with self._mu, self._store.tx() as db:
            db.lock_chain(chain)
            row = db.execute("SELECT seq, hash FROM audit WHERE chain=? ORDER BY seq DESC LIMIT 1", (chain,)).fetchone()
            seq, prev = (row[0] + 1, row[1]) if row else (1, GENESIS)
            at = datetime.fromtimestamp(time.time(), timezone.utc).isoformat(timespec="milliseconds")
            body = canon({"seq": seq, "at": at, "kind": kind, **data})
            h = link(prev, body)
            sig = base64.b64encode(self._key.sign(_head_message(chain, seq, h))).decode()
            db.execute("INSERT INTO audit (chain, seq, body, prev, hash) VALUES (?,?,?,?,?)", (chain, seq, body, prev, h))
            db.execute("DELETE FROM heads WHERE chain=?", (chain,))
            db.execute("INSERT INTO heads (chain, seq, hash, sig) VALUES (?,?,?,?)", (chain, seq, h, sig))
            if self._anchors:
                with self._anchor_file(chain).open("a", encoding="utf-8") as f:
                    f.write(canon({"seq": seq, "hash": h, "sig": sig}) + "\n")
        return {"seq": seq, "body": body, "prev": prev, "hash": h}

    def rows(self, chain: str) -> list[dict[str, Any]]:
        return self._read(chain)[0]

    def head(self, chain: str) -> dict[str, Any] | None:
        return self._read(chain)[1]

    def _read(self, chain: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """The entries and the head from one moment, even while another server writes."""
        with self._store.tx() as db:
            db.lock_chain(chain)
            got = db.execute("SELECT seq, body, prev, hash FROM audit WHERE chain=? ORDER BY seq", (chain,)).fetchall()
            row = db.execute("SELECT seq, hash, sig FROM heads WHERE chain=?", (chain,)).fetchone()
        return ([{"seq": s, "body": b, "prev": p, "hash": h} for s, b, p, h in got],
                {"seq": row[0], "hash": row[1], "sig": row[2]} if row else None)

    def _signed(self, chain: str, head: dict[str, Any]) -> bool:
        try:
            self._key.public_key().verify(base64.b64decode(head["sig"]), _head_message(chain, head["seq"], head["hash"]))
            return True
        except (InvalidSignature, ValueError, KeyError, TypeError):
            return False

    def _last_anchor(self, chain: str) -> dict[str, Any] | None:
        try:
            last = self._anchor_file(chain).read_text("utf-8").strip().splitlines()[-1]
            return json.loads(last)
        except (OSError, IndexError, ValueError):
            return None

    def verify(self, chain: str) -> dict[str, Any]:
        with self._mu:
            return self._verify(chain)

    def _verify(self, chain: str) -> dict[str, Any]:
        (rows, head), prev = self._read(chain), GENESIS
        for i, r in enumerate(rows, 1):
            if r["seq"] != i:
                return _bad(len(rows), i, "missing", f"Entry {i} is missing from the log.")
            if r["prev"] != prev or link(prev, r["body"]) != r["hash"]:
                return _bad(len(rows), i, "edited", f"Entry {i} was changed after it was written.")
            prev = r["hash"]
        anchor = self._last_anchor(chain) if self._anchors else head
        if not rows and not head and not anchor:
            return {"ok": True, "entries": 0, "why": "The log is empty."}
        if not head or not self._signed(chain, head):
            return _bad(len(rows), len(rows), "signature", "The newest entry does not carry Dwarpal's signature.")
        if not anchor or not self._signed(chain, anchor):
            return _bad(len(rows), len(rows), "anchor", "The anchor file outside the database is missing or was edited.")
        if head["hash"] != prev or anchor["hash"] != prev:
            n = max(head["seq"], anchor["seq"])
            if n > len(rows):
                return _bad(len(rows), len(rows) + 1, "cut", f"The log was cut short: {n} entries were signed, {len(rows)} are left.")
            return _bad(len(rows), 1, "rewritten", "The hashes were recomputed, but the signed head does not match them.")
        return {"ok": True, "entries": len(rows), "why": f"All {len(rows)} entries match, and the head is signed."}


def _bad(n: int, seq: int, code: str, why: str) -> dict[str, Any]:
    return {"ok": False, "entries": n, "broken_at": seq, "code": code, "why": why}
