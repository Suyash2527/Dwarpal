"""Short-lived tokens. The agent never holds a credential.

For each allowed call Dwarpal signs a token that names one tool, one exact set
of arguments and one workspace, lives for 30 seconds and works once. The tool
server checks it and refuses everything else, so an agent (or malware) that
reaches the tool server directly gets nothing.
"""

from __future__ import annotations

import secrets
import time
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .canon import digest

ISSUER = "dwarpal"
LIFETIME = 30
META_KEY = "dwarpal/token"


class TokenError(Exception):
    pass


def mint(key: Ed25519PrivateKey, audience: str, tool: str, args: dict[str, Any], now: float | None = None) -> str:
    t = int(now if now is not None else time.time())
    claims = {
        "iss": ISSUER, "aud": audience, "iat": t, "exp": t + LIFETIME, "jti": secrets.token_urlsafe(12),
        "tool": tool, "args": digest(args),
    }
    return jwt.encode(claims, key, algorithm="EdDSA")


class Verifier:
    """Used inside the tool server."""

    def __init__(self, public: Ed25519PublicKey, audience: str) -> None:
        self._public, self._audience = public, audience
        self._used: dict[str, int] = {}

    def check(self, token: Any, tool: str, args: dict[str, Any]) -> None:
        if not isinstance(token, str):
            raise TokenError("no Dwarpal token")
        try:
            claims = jwt.decode(
                token, self._public, algorithms=["EdDSA"], audience=self._audience, issuer=ISSUER,
                options={"require": ["exp", "iat", "jti", "aud", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise TokenError(f"token refused: {exc}") from exc
        if claims.get("tool") != tool or claims.get("args") != digest(args):
            raise TokenError("token was issued for a different call")
        now = int(time.time())
        self._used = {j: e for j, e in self._used.items() if e > now}
        if claims["jti"] in self._used:
            raise TokenError("token was already used")
        self._used[claims["jti"]] = claims["exp"]
