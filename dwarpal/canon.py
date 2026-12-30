"""One way to turn a value into bytes, so hashes and signatures agree."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canon(value).encode()).hexdigest()
