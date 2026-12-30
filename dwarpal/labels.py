"""Labels: where a value came from, and who may see it.

Every value Dwarpal handles carries a Label. Combining two values joins their
labels, so a sentence built from a customer record and an email is both
"confidential to these readers" and "shaped by untrusted text". The policy
engine decides on labels, never on what a model says about the data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

USER = "user"  # typed by the person the agent works for
TRUSTED = "trusted"  # systems the company runs: CRM, vendor master, finance files
UNTRUSTED = "untrusted"  # anything an outsider can write: email, web pages, uploads
MODEL = "model"  # made up by the model; seen in no known source


@dataclass(frozen=True)
class Label:
    sources: frozenset[str] = frozenset()
    origins: frozenset[str] = frozenset()  # e.g. "read_email:e-204"
    readers: frozenset[str] | None = None  # None means anyone may read it
    classes: frozenset[str] = frozenset()  # "pan", "aadhaar", "card", ...

    def join(self, other: "Label") -> "Label":
        if self.readers is None:
            readers = other.readers
        elif other.readers is None:
            readers = self.readers
        else:
            readers = meet_readers(self.readers, other.readers)
        return Label(
            self.sources | other.sources,
            self.origins | other.origins,
            readers,
            self.classes | other.classes,
        )

    @property
    def untrusted(self) -> bool:
        return UNTRUSTED in self.sources

    def as_dict(self) -> dict[str, Any]:
        return {
            "sources": sorted(self.sources),
            "origins": sorted(self.origins),
            "readers": None if self.readers is None else sorted(self.readers),
            "classes": sorted(self.classes),
        }


def meet_readers(a: frozenset[str], b: frozenset[str]) -> frozenset[str]:
    """Readers allowed by both sets. An entry is an address or an "@domain"."""
    return frozenset({r for r in a if may_read(r, b)} | {r for r in b if may_read(r, a)})


def may_read(reader: str, readers: Iterable[str] | None) -> bool:
    if readers is None or reader in readers:
        return True
    return "@" in reader and "@" + reader.rsplit("@", 1)[1] in readers


def join_all(labels: Iterable[Label]) -> Label:
    out = Label()
    for label in labels:
        out = out.join(label)
    return out


FROM_USER = Label(sources=frozenset({USER}), origins=frozenset({"request"}))


@dataclass(frozen=True)
class Val:
    """A value with its label. Strict mode computes only on these."""

    value: Any
    label: Label
