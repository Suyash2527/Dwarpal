"""Tool pinning. A tool is approved once, by fingerprint, and the list is signed.

The fingerprint covers everything the model reads about a tool: name, title,
description, input schema and annotations. If a server changes any of it later
(a "rug pull"), the tool stops working until a person approves it again.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .canon import canon, digest


def fingerprint(tool: dict[str, Any]) -> str:
    return digest({k: tool.get(k) for k in ("name", "title", "description", "inputSchema", "annotations")})


class Pins:
    def __init__(self, path: Path, key: Ed25519PrivateKey) -> None:
        self._path, self._key = path, key

    def approve(self, tools: list[dict[str, Any]]) -> None:
        body = {"tools": {t["name"]: {"sha256": fingerprint(t), "description": t.get("description") or ""} for t in tools}}
        sig = base64.b64encode(self._key.sign(canon(body).encode())).decode()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({**body, "signature": sig}, indent=2, ensure_ascii=False), "utf-8")

    def load(self) -> dict[str, dict[str, str]]:
        """The approved tools, or nothing at all if the file was edited by hand."""
        try:
            doc = json.loads(self._path.read_text("utf-8"))
            sig = base64.b64decode(doc.pop("signature"))
            self._key.public_key().verify(sig, canon(doc).encode())
            return doc["tools"]
        except (OSError, ValueError, KeyError, InvalidSignature):
            return {}

    def status(self, tool: dict[str, Any] | None) -> str:
        if tool is None:
            return "unknown"
        pin = self.load().get(tool["name"])
        if pin is None:
            return "unknown"
        return "ok" if pin["sha256"] == fingerprint(tool) else "changed"
