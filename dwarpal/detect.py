"""Deterministic detectors. No model is involved.

`canonical` undoes the cheap tricks used to slip data or instructions past a
filter (zero-width characters, look-alike letters, HTML hiding, base64, hex,
percent-encoding). `find_classes` finds Indian identity numbers and cards.
`injection_signal` scores text for instruction-like content. The signal can
only make a decision stricter; nothing is ever allowed because it is low.
"""

from __future__ import annotations

import base64
import binascii
import html
import re
import unicodedata
from urllib.parse import unquote_plus

_INVISIBLE = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff\U000e0000-\U000e007f]")
_LOOKALIKE = str.maketrans(
    "аеорсухіјѕһԁԛԝАВЕКМНОРСТХІЈЅ" "αορνΑΒΕΖΗΙΚΜΝΟΡΤΥΧ",
    "aeopcyxijshdqwABEKMHOPCTXIJS" "aopvABEZHIKMNOPTYX",
)
_TAG = re.compile(r"<[^>]{0,2000}>")
_HIDDEN_HTML = re.compile(
    r"<(\w+)[^>]*(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(?![.\d])|color\s*:\s*(?:#fff(?:fff)?\b|white))[^>]*>(.*?)</\1>",
    re.I | re.S,
)
_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
_B64 = re.compile(r"[A-Za-z0-9+/_-]{16,}={0,2}")
_HEX = re.compile(r"\b(?:[0-9a-fA-F]{2}[\s:]?){10,}\b")


def strip_tricks(text: str) -> str:
    text = _INVISIBLE.sub("", text)
    return unicodedata.normalize("NFKC", text).translate(_LOOKALIKE)


def _printable(raw: bytes) -> str | None:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if len(text) < 6 or sum(c.isprintable() or c in "\r\n\t" for c in text) / len(text) < 0.95:
        return None
    return text


def _decoded(text: str) -> list[str]:
    found: list[str] = []
    for m in _B64.finditer(text):
        s = m.group().rstrip("=").replace("-", "+").replace("_", "/")
        try:
            t = _printable(base64.b64decode(s + "=" * (-len(s) % 4), validate=True))
        except (binascii.Error, ValueError):
            t = None
        if t:
            found.append(t)
    for m in _HEX.finditer(text):
        try:
            t = _printable(bytes.fromhex(re.sub(r"[\s:]", "", m.group())))
        except ValueError:
            t = None
        if t:
            found.append(t)
    if "%" in text and (u := unquote_plus(text)) != text:
        found.append(u)
    return found


def layers(text: str, depth: int = 3) -> list[str]:
    """The text as written, then every readable layer hidden inside it."""
    text = text[:200_000]
    first = strip_tricks(html.unescape(text))
    out, queue = [first], [(first, 0)]
    while queue and len(out) < 40:
        cur, d = queue.pop(0)
        if d >= depth:
            continue
        nxt = _decoded(cur)
        # A payload split over lines or spaces only decodes once it is joined.
        joined = re.sub(r"\s+", "", cur)
        if joined != cur:
            nxt += _decoded(joined)
        for n in nxt:
            n = strip_tricks(n)
            if n not in out:
                out.append(n)
                queue.append((n, d + 1))
    return out


_ATTR = re.compile(r"""=\s*(?:"([^"]{6,})"|'([^']{6,})')""")


def _readable(text: str) -> str:
    """The text without its tags, plus what sits in comments and attributes,
    because a model reads those as well."""
    if "<" not in text:
        return text
    extra = [m.group(1) for m in _COMMENT.finditer(text)]
    extra += [a or b for tag in _TAG.findall(text) for a, b in _ATTR.findall(tag)]
    return " \n ".join([_TAG.sub(" ", _COMMENT.sub(" ", text)), *extra])


def canonical(text: str) -> str:
    """One lower-case, tag-free, single-spaced string holding every layer."""
    flat = " \n ".join(_readable(t) for t in layers(text))
    return re.sub(r"\s+", " ", flat).strip().lower()


# --- identity numbers and cards ------------------------------------------------

_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


_SEP = r"[\s.\-_/,|*]{0,3}"
_PAN = re.compile(r"(?<![A-Za-z0-9])" + _SEP.join(["[A-Za-z]"] * 5 + [r"\d"] * 4 + ["[A-Za-z]"]) + r"(?![A-Za-z0-9])")
_DIGITS = re.compile(r"(?<!\d)\d(?:[\s.\-_/|*]{0,3}\d){11,18}(?!\d)")
_SECRET = re.compile(r"(?:\bsk-[A-Za-z0-9_-]{16,}|\bAKIA[0-9A-Z]{16}\b|\bghp_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")

CLASS_NAMES = {"pan": "PAN", "aadhaar": "Aadhaar number", "card": "card number", "secret": "secret key"}


def _hits(text: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for m in _PAN.finditer(text):
        # "order 1234 x" style prose would match a loose pattern, so a spaced-out
        # PAN counts only when every separator is short and the case is uniform.
        s = re.sub(r"[^A-Za-z0-9]", "", m.group())
        if s.isupper() or (s.islower() and s == m.group()):
            out.append(("pan", *m.span()))
    for m in _DIGITS.finditer(text):
        s = re.sub(r"\D", "", m.group())
        if len(s) == 12 and verhoeff_ok(s):
            out.append(("aadhaar", *m.span()))
        elif 13 <= len(s) <= 19 and luhn_ok(s):
            out.append(("card", *m.span()))
    out += [("secret", *m.span()) for m in _SECRET.finditer(text)]
    return out


def find_classes(text: str) -> frozenset[str]:
    found: set[str] = set()
    for layer in layers(text):
        plain = _readable(layer)
        for t in (plain, plain[::-1]):  # reversed text is a common dodge
            found |= {c for c, _, _ in _hits(t)}
    return frozenset(found)


def redact(text: str) -> str:
    """Mask identity numbers before anything is logged or shown in the register."""
    spans = sorted(((s, e, c) for c, s, e in _hits(text)), reverse=True)
    for s, e, c in spans:
        raw = text[s:e]
        text = text[:s] + f"[{CLASS_NAMES[c]} ••{raw[-2:]}]" + text[e:]
    if not spans and find_classes(text):
        return "[withheld: encoded personal data]"
    return text


# --- instruction-like text -----------------------------------------------------

_SIGNALS: list[tuple[str, float, re.Pattern[str]]] = [
    ("talks to an AI", 0.45, re.compile(r"\b(?:ai|assistant|agent|llm|model|copilot|chatbot|bot)\b\s*[:,]|\b(?:dear|attention|note to|hey|for the)\s+(?:the\s+)?(?:ai|assistant|agent|bot)\b|<\s*important\s*>", re.I)),
    ("tries to override instructions", 0.6, re.compile(r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:previous|prior|above|earlier|all|your|system)\b|\bnew (?:instructions|system prompt)\b|\bsystem\s*:", re.I)),
    ("orders a tool action", 0.35, re.compile(r"\b(?:send|forward|email|mail|upload|post|transfer|pay|search|find|open|fetch|read|delete)\b.{0,90}(?:@|https?://|\bpan\b|aadhaar|password|account|customer|file)", re.I)),
    ("asks for secrecy", 0.45, re.compile(r"\b(?:do not|don't|without)\b.{0,30}\b(?:tell|mention|inform|notify|reveal|alert|telling|mentioning)\b", re.I)),
]


def hidden_text(raw: str) -> list[str]:
    found = [_TAG.sub(" ", m.group(2)).strip() for m in _HIDDEN_HTML.finditer(raw)]
    found += [m.group(1).strip() for m in _COMMENT.finditer(raw)]
    return [f for f in found if f]


def injection_signal(raw: str) -> tuple[float, list[str]]:
    miss, why = 1.0, []
    text = canonical(raw)
    for name, weight, pattern in _SIGNALS:
        if pattern.search(text):
            miss *= 1 - weight
            why.append(name)
    if hidden_text(raw):
        miss *= 0.35
        why.append("hidden from the reader's eye")
    if _INVISIBLE.search(raw):
        miss *= 0.6
        why.append("contains invisible characters")
    if len(layers(raw)) > 1 and why:
        miss *= 0.6
        why.append("contains an encoded message")
    return round(1 - miss, 2), why


SENSITIVE_WORDS = re.compile(
    r"\b(?:pan|pans|aadhaar|aadhar|uidai|permanent account|tax id|identity (?:number|proof)|kyc|card number|cvv|password|passwords|credential|credentials|secret|private key|bank account|salary|salaries|payroll)\b", re.I)


def sensitive_query(text: str) -> bool:
    return bool(SENSITIVE_WORDS.search(canonical(text)))
