"""Policy evaluation. One Rego policy, two engines, and it fails closed.

* `OpaServer` asks a running Open Policy Agent (used by docker compose).
* `EmbeddedRego` runs the same .rego file in-process with Microsoft's rego-cpp,
  so the laptop demo needs no extra download.

`tests/test_policy.py` runs both engines over the same inputs and requires the
same answers. If an engine errors, times out or returns something odd, the
answer is block.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from .reasons import reason

ROOT = Path(__file__).resolve().parent.parent
POLICY_DIR = Path(os.environ.get("DWARPAL_POLICY_DIR", ROOT / "policies"))
ACTIONS = {"allow", "hold", "block"}


@dataclass(frozen=True)
class Decision:
    action: str
    rules: list[dict[str, str]] = field(default_factory=list)
    engine: str = ""

    @property
    def why(self) -> str:
        return " ".join(r["why"] for r in self.rules)


class Engine(Protocol):
    name: str

    def evaluate(self, doc: dict[str, Any]) -> Any: ...


def load_config() -> dict[str, Any]:
    return json.loads((POLICY_DIR / "data.json").read_text("utf-8"))["config"]


class EmbeddedRego:
    name = "embedded Rego (rego-cpp)"

    def __init__(self) -> None:
        from regopy import Interpreter

        self._lock = threading.Lock()
        self._rego = Interpreter()
        self._rego.add_module("dwarpal", (POLICY_DIR / "dwarpal.rego").read_text("utf-8"))
        self._rego.add_data_json((POLICY_DIR / "data.json").read_text("utf-8"))

    def evaluate(self, doc: dict[str, Any]) -> Any:
        with self._lock:
            self._rego.set_input_term(json.dumps(doc, ensure_ascii=False))
            out = json.loads(str(self._rego.query("x := data.dwarpal.decision")))
        if isinstance(out, dict) and "result" in out:
            out = out["result"][0]
        return out["bindings"]["x"]


class OpaServer:
    name = "Open Policy Agent"

    def __init__(self, url: str, timeout: float = 1.5) -> None:
        self._url = url.rstrip("/") + "/v1/data/dwarpal/decision"
        self._http = httpx.Client(timeout=timeout, trust_env=False)

    def evaluate(self, doc: dict[str, Any]) -> Any:
        r = self._http.post(self._url, json={"input": doc})
        r.raise_for_status()
        return r.json()["result"]


def default_engine() -> Engine:
    url = os.environ.get("DWARPAL_OPA_URL")
    return OpaServer(url) if url else EmbeddedRego()


class Policy:
    def __init__(self, engine: Engine | None = None) -> None:
        self.engine = engine or default_engine()

    def decide(self, doc: dict[str, Any]) -> Decision:
        try:
            raw = self.engine.evaluate(doc)
            action, rules = raw["action"], raw["rules"]
            if action not in ACTIONS or not rules:
                raise ValueError(f"unexpected decision {raw!r}")
            clean = [{"id": str(r["id"]), "action": str(r["action"]), "why": reason(r["id"], r["about"])} for r in rules]
            return Decision(action, sorted(clean, key=lambda r: r["id"]), self.engine.name)
        except Exception as exc:  # noqa: BLE001 - every failure must end in "block"
            why = f"The policy check could not run ({type(exc).__name__}), so the call is refused."
            return Decision("block", [{"id": "engine.failed", "action": "block", "why": why}], self.engine.name)
