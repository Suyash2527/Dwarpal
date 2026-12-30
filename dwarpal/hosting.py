"""Settings for running on a host such as Vercel, where servers come and go.

There, two requests from one visitor may reach two different servers, and a
server's disk is thrown away with it. So with DWARPAL_HOSTED=1 everything that
must last lives in PostgreSQL, and every key comes from one secret.
On a laptop nothing here applies: state stays in memory and in `.data`.
"""

from __future__ import annotations

import hashlib
import hmac
import os

RUN_SECONDS = 240  # Vercel's Hobby plan ends a request after 300
# A working server renews its hold on a workspace. If it dies, others wait this long.
LEASE_SECONDS = float(os.environ.get("DWARPAL_LEASE_SECONDS", "45"))


def hosted() -> bool:
    return os.environ.get("DWARPAL_HOSTED") == "1"


def derive(purpose: str) -> bytes | None:
    """32 bytes for one purpose, the same on every server. None without a secret."""
    secret = os.environ.get("DWARPAL_SECRET", "")
    return hmac.new(secret.encode(), f"dwarpal {purpose}".encode(), hashlib.sha256).digest() if secret else None


def check() -> None:
    """Refuse to start half-configured, instead of losing or mixing up data later."""
    if not hosted():
        return
    if len(os.environ.get("DWARPAL_SECRET", "")) < 32:
        raise SystemExit("DWARPAL_HOSTED=1 needs DWARPAL_SECRET: a random text of at least 32 characters.")
    if not os.environ.get("DATABASE_URL", "").startswith(("postgres://", "postgresql://")):
        raise SystemExit("DWARPAL_HOSTED=1 needs DATABASE_URL: the address of a PostgreSQL database.")
    if not _site():
        raise SystemExit("DWARPAL_HOSTED=1 needs DWARPAL_PUBLIC_URL: the address visitors use, such as https://dwarpal.example.com.")


def _site() -> str:
    if url := os.environ.get("DWARPAL_PUBLIC_URL"):
        return url.rstrip("/")
    name = os.environ.get("VERCEL_URL" if os.environ.get("VERCEL_ENV") == "preview" else "VERCEL_PROJECT_PRODUCTION_URL")
    return f"https://{name}" if name else ""


def public_url(port: int) -> str:
    """The address visitors use. Passkeys and the origin check depend on it."""
    return _site() or f"http://localhost:{port}"
