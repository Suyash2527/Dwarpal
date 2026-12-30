"""A passkey in software, so approvals can be tested without a device.
It does what a real authenticator does: ES256 key, user-verified flag, counter."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
from typing import Any

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class SoftPasskey:
    def __init__(self, origin: str = "http://localhost:8787", rp_id: str = "localhost", verified: bool = True) -> None:
        self.origin, self.rp_id = origin, rp_id
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(32)
        self.count = 0
        self.flags = 0x01 | (0x04 if verified else 0)

    def _auth_data(self, extra: bytes = b"", flags: int = 0) -> bytes:
        self.count += 1
        return hashlib.sha256(self.rp_id.encode()).digest() + bytes([self.flags | flags]) + struct.pack(">I", self.count) + extra

    def _client(self, kind: str, challenge: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

    def create(self, options: dict[str, Any]) -> dict[str, Any]:
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        data = self._auth_data(b"\0" * 16 + struct.pack(">H", len(self.id)) + self.id + cose, flags=0x40)
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "response": {"clientDataJSON": b64(self._client("webauthn.create", options["challenge"])), "attestationObject": b64(att)}}

    def get(self, options: dict[str, Any]) -> dict[str, Any]:
        data, client = self._auth_data(), self._client("webauthn.get", options["challenge"])
        sig = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
                "response": {"clientDataJSON": b64(client), "authenticatorData": b64(data), "signature": b64(sig)}}
