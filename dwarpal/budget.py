"""What the live model may cost.

A run first sets money aside in the database, and gives back what it did not
use when it ends. Setting it aside first means two visitors who arrive at the
same moment cannot both spend the last of the day's money. If a server dies
halfway, the money stays set aside, so a crash can never cause overspending.

The daily total is the real protection. The per-visitor and per-address limits
only share it out: a visitor can clear a cookie, and a whole hall of judges may
sit behind one address.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from typing import Any

from .hosting import derive, hosted
from .store import Db, Store

# Dollars for a million tokens: input, output.
PRICES = {"claude-sonnet-5": (2.0, 10.0), "claude-haiku-5": (0.5, 2.5), "claude-opus-5": (5.0, 25.0), "claude-opus-4": (5.0, 25.0)}
DEAREST = (10.0, 50.0)  # used for a model that is not in the list


def free() -> bool:
    """Is the real agent the free one? Then calls are counted, not money."""
    return bool(os.environ.get("GROQ_API_KEY")) and not os.environ.get("ANTHROPIC_API_KEY")


def _dollars(name: str, usual: str) -> int:
    return int(float(os.environ.get(name, usual)) * 1e6)


class OverBudget(Exception):
    pass


def cost(model: str, usage: Any) -> int:
    """Millionths of a dollar for one answer. Rounds against us, never for us."""
    if tries := getattr(usage, "iterations", None):  # a refused try and its fallback are billed one by one
        return sum(_cost(getattr(t, "model", None) or model, t) for t in tries)
    return _cost(model, usage)


def _cost(model: str, usage: Any) -> int:
    inp, out = next((p for name, p in PRICES.items() if model.startswith(name)), DEAREST)
    n = lambda k: getattr(usage, k, 0) or 0  # noqa: E731
    return int(n("input_tokens") * inp + n("cache_creation_input_tokens") * inp * 1.25
               + n("cache_read_input_tokens") * inp * 0.1 + n("output_tokens") * out) + 1


@dataclass
class Meter:
    """Counts what one run spends and stops it before it passes its share."""

    limit: int  # millionths of a dollar, or calls for a free model
    free: bool = False
    spent: int = 0
    calls: int = 0

    def add(self, response: Any) -> None:
        self.calls += 1
        self.spent += cost(response.model, response.usage)

    def tick(self) -> None:
        """One call to a free model."""
        self.calls += 1
        self.spent += 1

    def unknown(self) -> None:
        """An answer got lost on the way. It may still be billed, so the whole share counts as spent."""
        self.spent = max(self.spent, self.limit)

    def check(self) -> None:
        if self.free:
            if self.spent >= self.limit:
                raise OverBudget("This run used all the AI calls one run may make, so it was stopped.")
            return
        # Leave a third of the share for the answer that is about to be asked for.
        if self.spent > self.limit * 2 // 3:
            raise OverBudget("This run reached its spending limit, so it was stopped.")


@dataclass
class Budget:
    store: Store
    daily: int = field(default_factory=lambda: int(os.environ.get("DWARPAL_DAILY_CALLS", "95")) if free() else _dollars("DWARPAL_DAILY_USD", "2"))
    per_run: int = field(default_factory=lambda: int(os.environ.get("DWARPAL_RUN_CALLS", "10")) if free() else _dollars("DWARPAL_RUN_USD", "0.30"))
    per_visitor: int = field(default_factory=lambda: int(os.environ.get("DWARPAL_VISITOR_RUNS", "5" if free() else "10")))
    per_address: int = field(default_factory=lambda: int(os.environ.get("DWARPAL_ADDRESS_RUNS", "60")))
    # On a laptop the key and the bill are your own, so limits are off unless you ask for one.
    on: bool = field(default_factory=lambda: hosted() or "DWARPAL_DAILY_USD" in os.environ)
    free: bool = field(default_factory=free)

    @property
    def _pot(self) -> str:
        return "calls" if self.free else "all"  # calls and dollars must never be added up together

    @staticmethod
    def _day() -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    @staticmethod
    def _address(ip: str) -> str:
        # Stored as a keyed hash, so the table does not list who visited.
        return "a:" + hashlib.sha256((derive("address") or b"local") + ip.encode()).hexdigest()[:24]

    @staticmethod
    def _get(db: Db, day: str, scope: str) -> tuple[int, int]:
        row = db.execute("SELECT micros, runs FROM spend WHERE day=? AND scope=?", (day, scope)).fetchone()
        return (row[0], row[1]) if row else (0, 0)

    @staticmethod
    def _add(db: Db, day: str, scope: str, micros: int, runs: int) -> None:
        db.execute("INSERT INTO spend (day, scope, micros, runs) VALUES (?,?,?,?) ON CONFLICT (day, scope) "
                   "DO UPDATE SET micros = spend.micros + excluded.micros, runs = spend.runs + excluded.runs", (day, scope, micros, runs))

    def reserve(self, visitor: str, ip: str) -> tuple[str, Meter]:
        day, scopes = self._day(), [("v:" + visitor, self.per_visitor), (self._address(ip), self.per_address)]
        if not self.on:
            return "", Meter(self.per_run * 10, self.free)
        with self.store.tx() as db:
            db.lock_chain("budget")
            if self._get(db, day, self._pot)[0] + self.per_run > self.daily:
                raise OverBudget("Today's real AI runs are used up. They start again at midnight UTC.")
            if any(self._get(db, day, s)[1] >= most for s, most in scopes):
                raise OverBudget("You have used all your live runs for today.")
            self._add(db, day, self._pot, self.per_run, 1)
            for s, _ in scopes:
                self._add(db, day, s, 0, 1)
        return day, Meter(self.per_run, self.free)

    def settle(self, day: str, meter: Meter) -> None:
        if day:
            with self.store.tx() as db:
                db.lock_chain("budget")
                self._add(db, day, self._pot, meter.spent - self.per_run, 0)

    def give_back(self, day: str, visitor: str, ip: str) -> None:
        """The run never started, so it does not count."""
        if day:
            with self.store.tx() as db:
                db.lock_chain("budget")
                self._add(db, day, self._pot, -self.per_run, -1)
                for scope in ("v:" + visitor, self._address(ip)):
                    self._add(db, day, scope, 0, -1)

    def left(self, visitor: str) -> int | None:
        """Live runs this visitor may still start today, or None without limits."""
        if not self.on:
            return None
        day = self._day()
        with self.store.tx() as db:
            spent, runs = self._get(db, day, self._pot)[0], self._get(db, day, "v:" + visitor)[1]
        return max(0, min(self.per_visitor - runs, (self.daily - spent) // self.per_run))
