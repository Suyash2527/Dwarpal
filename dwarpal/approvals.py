"""Held calls and the passkeys that release them.

The browser signs a challenge that is the hash of the exact held call, so an
approval cannot be reused for another call, edited arguments or a second run.
The private key stays in the person's device (Windows Hello, Touch ID, a phone
or a security key); a message or an email saying "approved" does nothing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any

from webauthn import (
    generate_authentication_options, generate_registration_options, options_to_json,
    verify_authentication_response, verify_registration_response,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement, UserVerificationRequirement,
)

from .canon import canon, digest
from .detect import redact
from .store import Store

LIFETIME = 600


class ApprovalError(Exception):
    pass


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Approvals:
    def __init__(self, store: Store, rp_id: str = "localhost", origins: list[str] | None = None) -> None:
        self._store, self.rp_id = store, rp_id
        self.origins = origins or ["http://localhost:8787"]

    # -- passkeys --------------------------------------------------------------

    def _keys(self, chain: str) -> list[tuple[str, str, int]]:
        with self._store.tx() as db:
            return [tuple(r) for r in db.execute("SELECT cred_id, public_key, sign_count FROM passkeys WHERE chain=?", (chain,)).fetchall()]

    def has_passkey(self, chain: str) -> bool:
        return bool(self._keys(chain))

    def enrol_options(self, chain: str) -> dict[str, Any]:
        # The first passkey in a workspace is trusted on first use. After that,
        # nobody (an agent included) can quietly add a second approver.
        if self.has_passkey(chain):
            raise ApprovalError("This workspace already has its approver.")
        opts = generate_registration_options(
            rp_id=self.rp_id, rp_name="Dwarpal", user_name="approver", user_display_name="Dwarpal approver",
            user_id=hashlib.sha256(chain.encode()).digest(),
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED, user_verification=UserVerificationRequirement.REQUIRED),
        )
        with self._store.tx() as db:
            db.execute("INSERT INTO enrolments (chain, challenge, expires) VALUES (?,?,?) ON CONFLICT (chain) "
                       "DO UPDATE SET challenge = excluded.challenge, expires = excluded.expires", (chain, _b64(opts.challenge), time.time() + 300))
        return json.loads(options_to_json(opts))

    def enrol(self, chain: str, credential: dict[str, Any]) -> str:
        with self._store.tx() as db:  # read once, then gone
            row = db.execute("DELETE FROM enrolments WHERE chain=? RETURNING challenge, expires", (chain,)).fetchone()
        challenge, until = (_unb64(row[0]), row[1]) if row else (b"", 0.0)
        if not challenge or time.time() > until or self.has_passkey(chain):
            raise ApprovalError("Start again: this enrolment has expired.")
        try:
            v = verify_registration_response(
                credential=credential, expected_challenge=challenge, expected_rp_id=self.rp_id,
                expected_origin=self.origins, require_user_verification=True)
        except Exception as exc:  # noqa: BLE001
            raise ApprovalError(f"The passkey was not accepted: {exc}") from exc
        with self._store.tx() as db:
            db.execute("INSERT INTO passkeys (chain, cred_id, public_key, sign_count) VALUES (?,?,?,?)",
                       (chain, _b64(v.credential_id), _b64(v.credential_public_key), v.sign_count))
        return _b64(v.credential_id)

    # -- held calls --------------------------------------------------------------

    def open(self, chain: str, call: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        d = digest({"tool": call["tool"], "args": call["args"], "chain": chain})
        nonce = secrets.token_hex(16)
        held = {
            "id": "H-" + secrets.token_hex(3).upper(), "chain": chain, "call": call, "digest": d, "status": "waiting",
            "challenge": _b64(hashlib.sha256(f"{d}:{nonce}".encode()).digest()), "created": now, "expires": now + LIFETIME,
        }
        with self._store.tx() as db:
            db.execute("INSERT INTO approvals (id, chain, call, digest, challenge, status, created, expires) VALUES (?,?,?,?,?,?,?,?)",
                       (held["id"], chain, canon(call), d, held["challenge"], "waiting", now, held["expires"]))
        return held

    def get(self, chain: str, id_: str) -> dict[str, Any]:
        with self._store.tx() as db:
            r = db.execute("SELECT id, call, digest, challenge, status, created, expires FROM approvals WHERE id=? AND chain=?", (id_, chain)).fetchone()
        if r is None:
            raise ApprovalError("There is no such request.")
        return {"id": r[0], "chain": chain, "call": json.loads(r[1]), "digest": r[2], "challenge": r[3], "status": r[4], "created": r[5], "expires": r[6]}

    def list(self, chain: str) -> list[dict[str, Any]]:
        with self._store.tx() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM approvals WHERE chain=? ORDER BY created", (chain,)).fetchall()]
        return [self.public(self.get(chain, i)) for i in ids]

    @staticmethod
    def public(held: dict[str, Any]) -> dict[str, Any]:
        c = held["call"]
        status = "expired" if held["status"] == "waiting" and time.time() > held["expires"] else held["status"]
        return {"id": held["id"], "status": status, "tool": c["tool"], "args": {k: redact(str(v)) for k, v in c["args"].items()},
                "why": c["why"], "entry": c["entry"], "agent": c["agent"], "digest": held["digest"], "expires": held["expires"]}

    def _close(self, chain: str, id_: str, status: str) -> None:
        """Move a request out of "waiting" once. A second attempt changes nothing."""
        with self._store.tx() as db:
            n = db.execute("UPDATE approvals SET status=? WHERE id=? AND chain=? AND status='waiting' AND expires>?", (status, id_, chain, time.time())).rowcount
        if n != 1:
            raise ApprovalError("This request is already decided or has expired.")

    def deny(self, chain: str, id_: str) -> dict[str, Any]:
        self._close(chain, id_, "denied")
        return self.get(chain, id_)

    def approve_options(self, chain: str, id_: str) -> dict[str, Any]:
        held = self.get(chain, id_)
        if held["status"] != "waiting" or time.time() > held["expires"]:
            raise ApprovalError("This request is already decided or has expired.")
        keys = self._keys(chain)
        if not keys:
            raise ApprovalError("Set up a passkey first.")
        opts = generate_authentication_options(
            rp_id=self.rp_id, challenge=_unb64(held["challenge"]), user_verification=UserVerificationRequirement.REQUIRED,
            allow_credentials=[PublicKeyCredentialDescriptor(id=_unb64(k[0])) for k in keys])
        return json.loads(options_to_json(opts))

    def approve(self, chain: str, id_: str, credential: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        held = self.get(chain, id_)
        cred_id = str(credential.get("id", "")).rstrip("=")
        key = next((k for k in self._keys(chain) if k[0].rstrip("=") == cred_id), None)
        if key is None:
            raise ApprovalError("That passkey is not the approver for this workspace.")
        try:
            v = verify_authentication_response(
                credential=credential, expected_challenge=_unb64(held["challenge"]), expected_rp_id=self.rp_id,
                expected_origin=self.origins, credential_public_key=_unb64(key[1]), credential_current_sign_count=key[2],
                require_user_verification=True)
        except Exception as exc:  # noqa: BLE001
            raise ApprovalError(f"The passkey signature was not accepted: {exc}") from exc
        self._close(chain, id_, "approved")
        with self._store.tx() as db:
            db.execute("UPDATE passkeys SET sign_count=? WHERE chain=? AND cred_id=?", (v.new_sign_count, chain, key[0]))
        # Kept in the register, so anyone can re-check later that a person signed this call.
        proof = {"credential": key[0], "public_key": key[1], "challenge": held["challenge"], "response": credential.get("response", {})}
        return held, proof
